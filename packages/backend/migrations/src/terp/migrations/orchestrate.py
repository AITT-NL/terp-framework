"""Orchestrate Alembic across every discovered package's independent history.

``terp migrate upgrade`` runs each package's ``upgrade head`` in turn (ordered so a
package referenced by a cross-module foreign key is created before the package that
references it); ``downgrade`` reverses that order; ``make`` authors a new revision for
one package; ``stamp``
baselines an existing database; ``heads`` / ``merge_heads`` surface and resolve a
package whose own history diverged; and :func:`migration_status` reports, per package,
where the database sits versus the code head. Each package is a plain, *linear*
Alembic history with its own version table — there is no shared multi-branch graph, so
packages never branch across one another; the only divergence is *within* a single
package (two developers off one head), resolved by ``merge_heads`` (ADR 0027).
"""

from __future__ import annotations

import io
import pathlib
import re
from dataclasses import dataclass
from typing import Any

from alembic import command
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from alembic.util import CommandError
from sqlalchemy import Engine, create_engine, text
from sqlalchemy.pool import NullPool

from terp.core import get_settings
from terp.core.migrations import (
    MigrationTree,
    resolve_all_migration_trees,
    resolve_migration_target,
    resolve_migration_trees,
)
from terp.migrations._config import alembic_config_for
from terp.migrations._runtime import (
    _import_model_module,
    assert_no_homeless_tables,
    assert_no_split_table_ownership,
    order_trees_by_dependencies,
    owned_table_names,
)
from terp.migrations.database_log import shorten_database_log
from terp.migrations.errors import (
    DatabaseBehindForAutogenerateError,
    MigrationError,
    RetiredMigrationsError,
)
from terp.migrations.window import (
    CodeHistory,
    Window,
    delete_record_rows,
    ensure_record_table,
    heads_digest,
    histories_of,
    judge_window,
    read_retired_migrations,
)


def _effective_layout(schema_layout: str | None) -> str:
    """The layout to apply: an explicit override, else ``settings.DB_SCHEMA_LAYOUT``."""
    return schema_layout if schema_layout is not None else get_settings().DB_SCHEMA_LAYOUT


def database_search_path_statements(
    database: str,
    labels: list[str],
    *,
    current: list[str] | None = None,
    schemas: set[str] | None = None,
) -> list[str]:
    """The DDL routing an app's *connections* under the per-module layout (ADR 0070).

    ``CREATE SCHEMA`` per package, then ``ALTER DATABASE … SET search_path`` — the
    database itself serves every future connection (the app engine, ``psql``, a BI
    tool) a search_path that resolves each package's unqualified table names, so
    ``terp.core`` needs no knowledge of the layout at all (layer-0 stays clean;
    ADR 0070). ``public`` stays last for shared objects and the pinned
    ``alembic_version_*`` tables.

    The path only grows (ADR 0185 decision 4): given the database's *current* setting
    and the *schemas* that exist, it is the union of that setting and *labels*, ``public``
    last, and nothing is emitted when no label is missing. A rollback to a release whose
    labels the newer release's path already holds writes nothing and drops no schema,
    and a restore into a clean database, which carries no database-level setting, is
    routed again by the next ``migrate``, pending or not.
    """
    present = schemas if schemas is not None else set()
    statements = [
        f'CREATE SCHEMA IF NOT EXISTS "{label}"' for label in labels if label not in present
    ]
    kept = [entry for entry in (current or []) if entry != "public"]
    missing = [label for label in labels if label not in kept]
    if current is not None and not missing and "public" in current:
        return statements
    joined = ", ".join(f'"{entry}"' for entry in [*kept, *missing, "public"])
    statements.append(f'ALTER DATABASE "{database}" SET search_path TO {joined}')
    return statements


def _database_search_path(connection: Any) -> list[str] | None:
    """The database-level ``search_path`` setting, entry by entry, or ``None`` unset."""
    row = connection.exec_driver_sql(
        "SELECT s.setconfig FROM pg_db_role_setting s"
        " JOIN pg_database d ON d.oid = s.setdatabase"
        " WHERE d.datname = current_database() AND s.setrole = 0"
    ).first()
    for entry in (row[0] or []) if row is not None else []:
        name, _, value = str(entry).partition("=")
        if name == "search_path":
            return [part.strip().strip('"') for part in value.split(",") if part.strip()]
    return None


def ensure_database_search_path(
    database_url: str,
    app_root: str | pathlib.Path | None = None,
    *,
    package: str = "app",
) -> list[str]:
    """Create every missing package schema and grow the database search_path (ADR 0070).

    Runs on the per-module layout path of :func:`upgrade` / :func:`adopt_schemas`;
    idempotent, and silent when nothing is missing, so re-running an upgrade (or a
    rollback's ``migrate``) writes nothing. Returns the labels routed.
    """
    labels = [
        tree.label for tree in resolve_all_migration_trees(app_root, package=package)
    ]
    engine = create_engine(
        database_url, hide_parameters=True, poolclass=NullPool, isolation_level="AUTOCOMMIT"
    )
    try:
        with engine.connect() as connection:
            if connection.dialect.name != "postgresql":
                raise MigrationError(
                    "schema layout 'per-module' requires PostgreSQL; got dialect "
                    f"{connection.dialect.name!r} (ADR 0070)"
                )
            database = engine.url.database or ""
            schemas = {
                row[0]
                for row in connection.exec_driver_sql("SELECT nspname FROM pg_namespace")
            }
            for statement in database_search_path_statements(
                database,
                labels,
                current=_database_search_path(connection),
                schemas=schemas,
            ):
                connection.exec_driver_sql(statement)
    finally:
        engine.dispose()
    return labels


def adopt_schemas(
    database_url: str,
    app_root: str | pathlib.Path | None = None,
    *,
    package: str = "app",
) -> dict[str, list[str]]:
    """Move an existing *flat* database's tables into per-module schemas (one-time).

    The brownfield half of ADR 0070 (the ``stamp`` analogue for layout): each
    package's owned tables still sitting in ``public`` are ``ALTER TABLE … SET
    SCHEMA``-moved into the package's schema — data, indexes, and constraints move
    with the table; the ``alembic_version_*`` tables deliberately stay in ``public``.
    **All-or-nothing:** every move runs in one transaction, so a mid-run failure
    (lock timeout, permissions) rolls the whole adoption back instead of leaving a
    half-mixed layout. Idempotent: a table already moved (or not yet created) is
    skipped. Finishes by pinning the database-level search_path so existing
    connections' unqualified queries keep resolving. Returns ``{label: [moved…]}``.
    """
    trees = resolve_all_migration_trees(app_root, package=package)
    for tree in trees:
        _import_model_module(tree.models_module, required=False)
    engine = create_engine(database_url, hide_parameters=True, poolclass=NullPool)
    moved: dict[str, list[str]] = {}
    try:
        with engine.begin() as connection:
            if connection.dialect.name != "postgresql":
                raise MigrationError(
                    "adopt-schemas requires PostgreSQL; got dialect "
                    f"{connection.dialect.name!r} (ADR 0070)"
                )
            rows = connection.exec_driver_sql(
                "SELECT table_name FROM information_schema.tables "
                "WHERE table_schema = 'public'"
            )
            in_public = {row[0] for row in rows}
            for tree in trees:
                connection.exec_driver_sql(f'CREATE SCHEMA IF NOT EXISTS "{tree.label}"')
                movable = sorted(owned_table_names(tree.import_path) & in_public)
                for table in movable:
                    connection.exec_driver_sql(
                        f'ALTER TABLE "public"."{table}" SET SCHEMA "{tree.label}"'
                    )
                if movable:
                    moved[tree.label] = movable
    finally:
        engine.dispose()
    ensure_database_search_path(database_url, app_root, package=package)
    return moved


_ROLE_NAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def _refuse_role_names_that_are_not_plain(*names: tuple[str | None, str]) -> None:
    """Refuse each ``(name, kind)`` whose name is not a plain identifier, before connecting.

    The whole name must match, so ``fullmatch``: a pattern's ``$`` also matches before a
    trailing newline, which would let ``"terp_rt\\n"`` through.
    """
    for name, kind in names:
        if name is not None and not _ROLE_NAME_RE.fullmatch(name):
            raise MigrationError(
                f"{kind} name {name!r} is not a plain identifier "
                "([A-Za-z_][A-Za-z0-9_]*); pick a simple role name"
            )


def _runtime_schemas(
    schema_layout: str | None, app_root: str | pathlib.Path | None, package: str
) -> tuple[list[str], list[str]]:
    """The schemas the runtime role writes and reads under the layout (ADR 0070 / 0071).

    Under ``per-module`` every package schema is written and ``public`` only read; under
    ``flat`` every table lives in ``public``, which is written.
    """
    if _effective_layout(schema_layout) == "per-module":
        labels = [
            tree.label for tree in resolve_all_migration_trees(app_root, package=package)
        ]
        return labels, ["public"]
    return ["public"], []


def runtime_grant_statements(
    database: str,
    role: str,
    *,
    write_schemas: list[str],
    read_schemas: list[str],
    owner_role: str | None = None,
) -> list[str]:
    """The least-privilege grant set for an app *runtime* role (ADR 0071).

    The runtime role gets exactly the DML the audited service layer needs —
    SELECT/INSERT/UPDATE/DELETE plus sequence usage — on the *write* schemas, and
    read-only SELECT on the *read* schemas. ``ALTER DEFAULT PRIVILEGES`` extends the
    same grants to tables created later; pass *owner_role* (the role that runs
    ``terp migrate``) to scope those defaults with ``FOR ROLE`` when the grantor is
    a different (e.g. DBA) role — PostgreSQL applies default privileges only to
    objects created by the named role, so without it the defaults cover only the
    executing role's future tables. No CREATE, no ownership, no DDL: a compromised
    app process cannot alter, drop, or create a table — the database itself refuses.

    The last statement takes away the ``EXECUTE`` PostgreSQL gives PUBLIC on every new
    routine: a function, procedure, aggregate or window function, which ``ON FUNCTIONS``
    covers alike. It is the global default, written without ``IN SCHEMA``, because a
    default given per schema adds to the global one and cannot take back what the global
    one grants; *owner_role* scopes it as it scopes the table defaults.
    :func:`grant_runtime_role` revokes the routines that already exist by name.

    Deliberately **not** module-to-module isolation: one runtime role holds DML on
    every write schema, because audit and outbox rows ride the business write's
    single session (ADR 0007 / 0045) — cross-module DML stays code-enforced
    (``no_cross_module_imports``, service-only writes), never database-enforced.
    """
    for_owner = f'FOR ROLE "{owner_role}" ' if owner_role else ""
    statements = [f'GRANT CONNECT ON DATABASE "{database}" TO "{role}"']
    for schema in [*write_schemas, *read_schemas]:
        statements.append(f'GRANT USAGE ON SCHEMA "{schema}" TO "{role}"')
    for schema in write_schemas:
        statements.extend(
            [
                f'GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA "{schema}" '
                f'TO "{role}"',
                f'GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA "{schema}" TO "{role}"',
                f'ALTER DEFAULT PRIVILEGES {for_owner}IN SCHEMA "{schema}" '
                f'GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO "{role}"',
                f'ALTER DEFAULT PRIVILEGES {for_owner}IN SCHEMA "{schema}" '
                f'GRANT USAGE, SELECT ON SEQUENCES TO "{role}"',
            ]
        )
    for schema in read_schemas:
        statements.extend(
            [
                f'GRANT SELECT ON ALL TABLES IN SCHEMA "{schema}" TO "{role}"',
                f'ALTER DEFAULT PRIVILEGES {for_owner}IN SCHEMA "{schema}" '
                f'GRANT SELECT ON TABLES TO "{role}"',
            ]
        )
    statements.append(
        f"ALTER DEFAULT PRIVILEGES {for_owner}REVOKE EXECUTE ON FUNCTIONS FROM PUBLIC"
    )
    return statements


def _routines_public_may_execute(
    connection: Any, schemas: list[str]
) -> list[tuple[str, str, str]]:
    """Each routine in *schemas* PUBLIC may execute (ADR 0071).

    Every kind of routine: function, procedure, aggregate and window function. An
    aggregate counts as much as a function, because PostgreSQL checks ``EXECUTE`` on its
    state and final functions against its owner, not its caller, so a ``SECURITY
    DEFINER`` state function is reachable through any aggregate PUBLIC may execute.
    ``FUNCTION`` names all but a procedure in ``REVOKE``.

    As ``(statement, routine, owner)``, where *statement* is the ``REVOKE`` that takes it
    from PUBLIC. PostgreSQL renders both the statement and the routine: ``regprocedure``
    quotes every name, and under the search_path :func:`grant_runtime_role` pins, it
    qualifies every name with its schema too. Python composes no name or signature into
    a statement.

    A member of an extension is left to the extension's own script, which decides what
    PUBLIC may call.
    """
    rows = connection.execute(
        text(
            "SELECT format('REVOKE EXECUTE ON %s %s FROM PUBLIC',"
            " CASE p.prokind WHEN 'p' THEN 'PROCEDURE' ELSE 'FUNCTION' END,"
            " p.oid::regprocedure), p.oid::regprocedure::text, pg_get_userbyid(p.proowner)"
            " FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace"
            " WHERE n.nspname = ANY(:schemas) AND p.prokind IN ('f', 'p', 'a', 'w')"
            " AND has_function_privilege('public', p.oid, 'EXECUTE')"
            " AND NOT EXISTS (SELECT 1 FROM pg_depend d"
            " WHERE d.classid = 'pg_proc'::regclass AND d.objid = p.oid AND d.deptype = 'e')"
            " ORDER BY 2"
        ),
        {"schemas": schemas},
    )
    return [(row[0], row[1], row[2]) for row in rows]


def grant_runtime_role(
    database_url: str,
    role: str,
    app_root: str | pathlib.Path | None = None,
    *,
    package: str = "app",
    schema_layout: str | None = None,
    owner_role: str | None = None,
) -> list[str]:
    """Grant least-privilege DML to an *existing* runtime login role (ADR 0071).

    The Tier-2 privilege split: migrations run as the owning (DDL-capable) role;
    the app connects as *role*, which this grants exactly the DML surface and
    nothing else. Terp never creates the login or touches its password — the
    operator provisions credentials; this command only shapes privileges, so no
    secret ever rides an argv or a SQL literal in our logs.

    Run it as the same role that runs ``terp migrate`` — or pass *owner_role* to
    name that role explicitly (``ALTER DEFAULT PRIVILEGES FOR ROLE``), so tables
    created by future upgrades are covered no matter which admin ran the grant.

    Layout-aware: under ``per-module`` the package schemas are writable and
    ``public`` becomes **read-only** — the app can read the ``alembic_version_*``
    tables (the boot guard) but can no longer tamper with migration state. Under
    ``flat`` every table lives in ``public``, so ``public`` is the write surface
    (and version-table tampering remains possible — one more reason to adopt the
    layout). Run it *after* ``upgrade`` / ``adopt-schemas``: granting on a schema
    that does not exist yet fails loudly rather than silently skipping.

    It also takes ``EXECUTE`` from PUBLIC on every function, procedure, aggregate and
    window function in those schemas: on the routines made later through the owner's
    default (see :func:`runtime_grant_statements`), and on the ones that exist by name.
    A ``SECURITY DEFINER`` function runs as its owner, so one PUBLIC may execute, or an
    aggregate over one, would reach further than these grants. A trigger keeps firing, because PostgreSQL checks
    ``EXECUTE`` on a trigger's function when the trigger is created (what that function
    calls is checked as usual, as the role whose statement fired it). A ``REVOKE`` from a
    role that may not revoke is only a warning, so the catalog is read again afterwards,
    and a routine PUBLIC may still execute is refused with a :class:`MigrationError`
    that names it and its owner. Everything runs in one transaction, so a refusal or a
    failed statement leaves nothing changed.
    """
    _refuse_role_names_that_are_not_plain((role, "runtime role"), (owner_role, "owner role"))
    write_schemas, read_schemas = _runtime_schemas(schema_layout, app_root, package)
    engine = create_engine(database_url, hide_parameters=True, poolclass=NullPool)
    try:
        with engine.begin() as connection:
            if connection.dialect.name != "postgresql":
                raise MigrationError(
                    "grant-runtime requires PostgreSQL; got dialect "
                    f"{connection.dialect.name!r} (ADR 0071)"
                )
            database = engine.url.database or ""
            # For this transaction only: every routine the catalog renders comes back
            # schema-qualified, whatever search_path the database or the role carries.
            connection.exec_driver_sql("SET LOCAL search_path TO pg_catalog")
            for statement in runtime_grant_statements(
                database,
                role,
                write_schemas=write_schemas,
                read_schemas=read_schemas,
                owner_role=owner_role,
            ):
                connection.exec_driver_sql(statement)
            schemas = [*write_schemas, *read_schemas]
            for statement, _, _ in _routines_public_may_execute(connection, schemas):
                connection.exec_driver_sql(statement)
            kept = _routines_public_may_execute(connection, schemas)
            if kept:
                named = ", ".join(f"{routine} (owner {owner})" for _, routine, owner in kept[:5])
                more = f" and {len(kept) - 5} more" if len(kept) > 5 else ""
                raise MigrationError(
                    "grant-runtime revoked EXECUTE from PUBLIC, and PUBLIC may still execute "
                    f"{named}{more}: PostgreSQL lets only a routine's owner, a member of its "
                    "owning role or a superuser revoke what the owner granted, and answers "
                    "anyone else's REVOKE with a warning. Run grant-runtime as that owner, or "
                    "make the migration owner the routine's owner (ALTER ROUTINE ... OWNER "
                    "TO), then run it again; nothing was changed (ADR 0071)"
                )
    finally:
        engine.dispose()
    return [*write_schemas, *read_schemas]


def _code_histories(
    database_url: str, app_root: str | pathlib.Path | None, package: str
) -> list[CodeHistory]:
    """Each runnable package history as the code defines it: heads and revisions."""
    return histories_of(
        resolve_migration_trees(app_root, package=package),
        database_url,
        lambda tree, url: alembic_config_for(tree, url, app_root=app_root, package=package),
    )


def run_digest(histories: list[CodeHistory]) -> str:
    """The heads digest a run of this code writes as ``applied_by`` (ADR 0185 decision 2)."""
    return heads_digest({history.label: history.heads for history in histories})


def _refuse_retired_labels_still_defined(
    retired: tuple[str, ...], app_root: str | pathlib.Path | None, package: str
) -> None:
    defined = {tree.label for tree in resolve_all_migration_trees(app_root, package=package)}
    still = sorted(defined & set(retired))
    if still:
        raise RetiredMigrationsError(
            f"RETIRED_MIGRATIONS retires {still}, which this code still defines: a package "
            "that is removed is retired in the same release, and one that comes back takes "
            "a new label, so its old rows can never be read as its new history"
        )


def window_of(
    database_url: str,
    app_root: str | pathlib.Path | None = None,
    *,
    package: str = "app",
    histories: list[CodeHistory] | None = None,
) -> Window:
    """Judge the database against this code's schema window (ADR 0185 decision 3).

    The one judgment the boot guard, the ``migrate`` preflight and ``terp migrate
    check`` share, so the three cannot disagree. Raises :class:`OrphanedRevisionsError`
    for a database outside the window and :class:`RetiredMigrationsError` for a retired
    list that cannot be read or retires a package the code still defines.
    """
    retired = read_retired_migrations(app_root)
    _refuse_retired_labels_still_defined(retired, app_root, package)
    if histories is None:
        histories = _code_histories(database_url, app_root, package)
    engine = create_engine(database_url, hide_parameters=True, poolclass=NullPool)
    try:
        with engine.connect() as connection:
            return judge_window(connection, histories, run_digest(histories), retired=retired)
    finally:
        engine.dispose()


def _ensure_record(database_url: str) -> None:
    """Create the window record before the run, when it is missing (and only then)."""
    engine = create_engine(database_url, hide_parameters=True, poolclass=NullPool)
    try:
        with engine.begin() as connection:
            ensure_record_table(connection)
    finally:
        engine.dispose()


def upgrade(
    database_url: str,
    app_root: str | pathlib.Path | None = None,
    *,
    package: str = "app",
    revision: str = "head",
    schema_layout: str | None = None,
) -> list[str]:
    """Upgrade every discovered package to *revision* (default its head). Returns labels.

    The preflight is the boot guard's own window check (ADR 0185): a database outside
    the window is refused before any DDL, and a package ahead inside it is left alone,
    so a rollback's ``migrate`` finds nothing to apply and runs no DDL. A package
    already at its head is not run at all. Every revision applied is recorded in the
    window record, in the same transaction as its version-table update.

    Before the first revision, the server's log of the app's database gets the short form of
    the app's own (ADR 0275), where nobody chose another and this role may.
    """
    layout = _effective_layout(schema_layout)
    if layout == "per-module":
        ensure_database_search_path(database_url, app_root, package=package)
    histories = _code_histories(database_url, app_root, package)
    window = window_of(database_url, app_root, package=package, histories=histories)
    _ensure_record(database_url)
    shorten_database_log(database_url)
    digest = run_digest(histories)
    heads = {history.label: set(history.heads) for history in histories}
    applied: list[str] = []
    for tree in order_trees_by_dependencies(
        resolve_migration_trees(app_root, package=package)
    ):
        if tree.label in window.ahead:
            continue
        at = window.current.get(tree.label)
        if revision == "head" and at and set(at) == heads.get(tree.label):
            applied.append(tree.label)
            continue
        config = alembic_config_for(
            tree,
            database_url,
            app_root=app_root,
            package=package,
            schema_layout=layout,
        )
        config.set_main_option("terp_applied_by", digest)
        command.upgrade(config, revision)
        applied.append(tree.label)
    return applied


def upgrade_sql(
    database_url: str,
    app_root: str | pathlib.Path | None = None,
    *,
    package: str = "app",
    revision: str = "head",
    schema_layout: str | None = None,
) -> str:
    """Render ``upgrade`` as an offline SQL script (Alembic ``--sql`` mode); connect nothing.

    For DBA-gated deployments where the migration runner may not touch production:
    each package's history is rendered in the same FK-dependency order ``upgrade``
    applies it, under a per-package header comment, with the
    ``alembic_version_<label>`` bookkeeping statements included — so a database the
    DBA builds from the script still reports *current* to ``status`` and the boot
    guard. The URL supplies only the dialect; no connection is ever opened. Flat
    layout only: the per-module layout routes DDL through session state
    (``search_path``) that a static script cannot carry faithfully, so it fails
    closed rather than render SQL that would land tables in the wrong schema
    (ADR 0072). Target a server dialect: SQLite is not renderable offline once a
    history carries an ALTER (batch mode needs live reflection — Alembic's own
    loud ``CommandError``), and the DBA workflow this serves is a server database.
    """
    layout = _effective_layout(schema_layout)
    if layout == "per-module":
        raise MigrationError(
            "offline SQL (--sql) supports the flat layout only; a per-module "
            "database migrates online (`terp migrate upgrade`) so the layout's "
            "session state routes each package's DDL (ADR 0072)"
        )
    chunks: list[str] = []
    for tree in order_trees_by_dependencies(
        resolve_migration_trees(app_root, package=package)
    ):
        buffer = io.StringIO()
        config = alembic_config_for(
            tree,
            database_url,
            app_root=app_root,
            package=package,
            schema_layout=layout,
        )
        config.output_buffer = buffer
        command.upgrade(config, revision, sql=True)
        chunks.append(f"-- terp migrate: {tree.label}\n{buffer.getvalue()}")
    return "\n".join(chunks)


def downgrade(
    database_url: str,
    app_root: str | pathlib.Path | None = None,
    *,
    package: str = "app",
    revision: str = "base",
    label: str | None = None,
    schema_layout: str | None = None,
) -> list[str]:
    """Downgrade to *revision*: one package when *label* is given, else every package.

    A concrete revision hash exists in only one package's history, so the all-package
    form accepts only globally-meaningful targets — ``base`` or a relative ``-N`` — and
    rejects a package-specific hash (which would fail for, or be wrongly applied to,
    the others). Pass *label* to downgrade a single package to any of its own
    revisions. Packages are reversed for a safe teardown order.
    """
    layout = _effective_layout(schema_layout)
    if label is not None:
        tree = resolve_migration_target(label, app_root, package=package)
        command.downgrade(
            alembic_config_for(
                tree,
                database_url,
                app_root=app_root,
                package=package,
                schema_layout=layout,
            ),
            revision,
        )
        return [tree.label]
    if not _is_global_revision(revision):
        raise MigrationError(
            f"downgrade revision {revision!r} is package-specific; pass label=... to "
            "target one package, or use 'base' or a relative '-N' (which apply to every "
            "package)"
        )
    reverted: list[str] = []
    ordered = order_trees_by_dependencies(
        resolve_migration_trees(app_root, package=package)
    )
    for tree in reversed(ordered):
        command.downgrade(
            alembic_config_for(
                tree,
                database_url,
                app_root=app_root,
                package=package,
                schema_layout=layout,
            ),
            revision,
        )
        reverted.append(tree.label)
    return reverted


def _is_global_revision(revision: str) -> bool:
    """A downgrade target meaningful for every package: ``base`` or relative ``-N``."""
    return revision == "base" or (revision.startswith("-") and revision[1:].isdigit())


def make(
    label: str,
    message: str,
    database_url: str,
    app_root: str | pathlib.Path | None = None,
    *,
    package: str = "app",
    autogenerate: bool = True,
    schema_layout: str | None = None,
) -> MigrationTree:
    """Author a new revision for the package *label* (autogenerated by default).

    Creates the package's ``versions/`` directory on the first revision, then runs
    Alembic ``revision`` against *database_url* (autogenerate diffs the live database
    against the package's owned tables). If authoring that first revision fails after
    the directory was created, the now-empty directory is removed again, so a failed
    ``make`` never leaves an empty ``versions/`` behind — which would otherwise be
    mistaken for an (empty, falsely "current") runnable history.
    """
    tree = resolve_migration_target(label, app_root, package=package)
    if autogenerate:
        resolved_root = str(app_root) if app_root is not None else None
        assert_no_homeless_tables(tree, resolved_root, package)
        assert_no_split_table_ownership(resolved_root, package)
    versions = tree.versions_path
    created = [path for path in (versions.parent, versions) if not path.exists()]
    versions.mkdir(parents=True, exist_ok=True)
    try:
        command.revision(
            alembic_config_for(
                tree,
                database_url,
                app_root=app_root,
                package=package,
                schema_layout=_effective_layout(schema_layout),
            ),
            message=message,
            autogenerate=autogenerate,
        )
    except CommandError as exc:
        for path in reversed(created):
            if path.is_dir() and not any(path.iterdir()):
                path.rmdir()
        if "not up to date" in str(exc):
            raise DatabaseBehindForAutogenerateError(label, database_url) from exc
        raise
    except BaseException:
        for path in reversed(created):
            if path.is_dir() and not any(path.iterdir()):
                path.rmdir()
        raise
    return tree


def stamp(
    database_url: str,
    app_root: str | pathlib.Path | None = None,
    *,
    package: str = "app",
    revision: str = "head",
    schema_layout: str | None = None,
) -> list[str]:
    """Stamp every package's version table to *revision* without running any DDL.

    The brownfield-adoption seam: when a database already has the schema (e.g. built by
    an earlier ``create_all`` or a hand-rolled deploy), stamping records each package's
    history at *revision* (default its head) so the ``alembic_version_<label>`` tables
    exist and a later ``upgrade`` applies only genuinely new migrations — no existing
    table is recreated, no data is dropped.
    """
    layout = _effective_layout(schema_layout)
    stamped: list[str] = []
    for tree in resolve_migration_trees(app_root, package=package):
        config = alembic_config_for(
            tree,
            database_url,
            app_root=app_root,
            package=package,
            schema_layout=layout,
        )
        command.stamp(config, revision)
        _clear_record_above(database_url, tree, ScriptDirectory.from_config(config))
        stamped.append(tree.label)
    return stamped


def _clear_record_above(database_url: str, tree: MigrationTree, script: ScriptDirectory) -> None:
    """Delete *tree*'s record rows above what its version table now holds (ADR 0185).

    A stamp writes no row, so a stamped database never opens a window; and clearing the
    rows above the stamped revision means a revision applied again after a recovery
    stamp meets no stale row.
    """
    engine = create_engine(database_url, hide_parameters=True, poolclass=NullPool)
    try:
        with engine.begin() as connection:
            context = MigrationContext.configure(
                connection, opts={"version_table": tree.version_table}
            )
            keep: set[str] = set()
            for head in context.get_current_heads():
                keep.update(rev.revision for rev in script.iterate_revisions(head, "base"))
            delete_record_rows(connection, tree.label, keep=keep)
    finally:
        engine.dispose()


def heads(
    database_url: str,
    app_root: str | pathlib.Path | None = None,
    *,
    package: str = "app",
) -> dict[str, list[str]]:
    """Per-package head revisions; more than one means that package's history diverged."""
    result: dict[str, list[str]] = {}
    for tree in resolve_migration_trees(app_root, package=package):
        script = ScriptDirectory.from_config(
            alembic_config_for(tree, database_url, app_root=app_root, package=package)
        )
        result[tree.label] = list(script.get_heads())
    return result


def graph(
    database_url: str,
    app_root: str | pathlib.Path | None = None,
    *,
    package: str = "app",
) -> dict[str, dict[str, list[str]]]:
    """Each history's revisions and their parents, as Alembic loads them, opening no database.

    A deploy tool can run it in the release's own image before anything changes, and compare
    Alembic's own load with a static reading of the same revision files, such as a list of
    migrations the release records: where the two disagree, the release would not migrate as
    listed. Parents are in the order ``down_revision`` gives them, a base's ``[]``; a history
    with no revision file is left out, because Alembic loads no tree for it.
    """
    result: dict[str, dict[str, list[str]]] = {}
    for tree in resolve_migration_trees(app_root, package=package):
        script = ScriptDirectory.from_config(
            alembic_config_for(tree, database_url, app_root=app_root, package=package)
        )
        try:
            result[tree.label] = {
                revision.revision: _parents(revision.down_revision)
                for revision in script.walk_revisions()
            }
        except KeyError as exc:
            raise MigrationError(
                f"the {tree.label} migration history names the parent revision "
                f"{exc.args[0]!r}, which is none of its revisions: restore that revision, or "
                "point its child's down_revision at one that exists, then run "
                "`terp migrate graph` again"
            ) from exc
        except CommandError as exc:
            raise MigrationError(
                f"the {tree.label} migration history cannot be loaded as Alembic loads it "
                f"({exc}): fix the revisions it names, then run `terp migrate graph` again"
            ) from exc
    return result


def _parents(down: str | tuple[str, ...] | list[str] | None) -> list[str]:
    """A revision's ``down_revision`` as a list: ``[]`` for a base, one id, or a merge's ids."""
    if down is None:
        return []
    if isinstance(down, str):
        return [down]
    return list(down)


def merge_heads(
    label: str,
    message: str,
    database_url: str,
    app_root: str | pathlib.Path | None = None,
    *,
    package: str = "app",
) -> MigrationTree:
    """Merge package *label*'s multiple heads into one, restoring a single linear head.

    Independent per-package histories remove cross-package branching, but two
    developers authoring on divergent branches still produce *within*-package multiple
    heads. This is the first-class remedy: a merge revision is written into the
    package's own ``versions/`` so ``upgrade`` resolves again — without the consumer
    having to rebuild the Alembic config to run ``alembic merge`` by hand.
    """
    tree = resolve_migration_target(label, app_root, package=package)
    config = alembic_config_for(tree, database_url, app_root=app_root, package=package)
    revisions = list(ScriptDirectory.from_config(config).get_heads())
    if len(revisions) < 2:
        raise MigrationError(
            f"package {label!r} has {len(revisions)} head(s); merge needs at least two"
        )
    command.merge(config, revisions=revisions, message=message)
    return tree


@dataclass(frozen=True)
class MigrationStatus:
    """Where one package's database history sits versus its code head."""

    label: str
    current: str | None
    head: str | None

    @property
    def is_current(self) -> bool:
        """True when the database is at the package's code head (nothing pending)."""
        return self.current == self.head


def migration_status(
    engine: Engine,
    app_root: str | pathlib.Path | None = None,
    *,
    package: str = "app",
) -> list[MigrationStatus]:
    """Per-package current-vs-head status, read through *engine* (no schema change)."""
    database_url = engine.url.render_as_string(hide_password=False)
    rows: list[MigrationStatus] = []
    for tree in resolve_migration_trees(app_root, package=package):
        script = ScriptDirectory.from_config(
            alembic_config_for(tree, database_url, app_root=app_root, package=package)
        )
        head = script.get_current_head()
        with engine.connect() as connection:
            context = MigrationContext.configure(
                connection, opts={"version_table": tree.version_table}
            )
            current = context.get_current_revision()
        rows.append(MigrationStatus(label=tree.label, current=current, head=head))
    return rows


def _revision_is_unknown(script: ScriptDirectory, revision: str) -> bool:
    """True when *revision* is not a revision this package's history still defines."""
    try:
        return script.get_revision(revision) is None
    except CommandError:
        return True


def orphaned_revisions(
    database_url: str,
    app_root: str | pathlib.Path | None = None,
    *,
    package: str = "app",
) -> dict[str, tuple[str, ...]]:
    """Per-package revisions the database has applied that the code no longer defines.

    Empty for every healthy database, including an empty one (nothing applied yet)
    and one merely behind head (the applied revision is still in the history — that
    is :class:`PendingMigrationsError` territory, not this).
    """
    engine = create_engine(database_url, hide_parameters=True, poolclass=NullPool)
    orphaned: dict[str, tuple[str, ...]] = {}
    try:
        for tree in resolve_migration_trees(app_root, package=package):
            script = ScriptDirectory.from_config(
                alembic_config_for(tree, database_url, app_root=app_root, package=package)
            )
            with engine.connect() as connection:
                context = MigrationContext.configure(
                    connection, opts={"version_table": tree.version_table}
                )
                applied = context.get_current_heads()
            unknown = tuple(rev for rev in applied if _revision_is_unknown(script, rev))
            if unknown:
                orphaned[tree.label] = unknown
    finally:
        engine.dispose()
    return orphaned


def assert_no_orphaned_revisions(
    database_url: str,
    app_root: str | pathlib.Path | None = None,
    *,
    package: str = "app",
) -> None:
    """Raise :class:`OrphanedRevisionsError` if the database is outside the schema window.

    The preflight on every ``upgrade`` and the first refusal of the boot guard. A
    revision the code does not define is admitted only inside the window the record
    proves (ADR 0185 decision 3); anything else is history the code lost, which without
    this surfaces as a bare Alembic ``Can't locate revision identified by '…'`` from
    deep inside a container log, with no statement of what happened or how to recover.
    """
    window_of(database_url, app_root, package=package)


__all__ = [
    "MigrationStatus",
    "adopt_schemas",
    "assert_no_orphaned_revisions",
    "database_search_path_statements",
    "downgrade",
    "ensure_database_search_path",
    "grant_runtime_role",
    "heads",
    "make",
    "merge_heads",
    "migration_status",
    "orphaned_revisions",
    "run_digest",
    "runtime_grant_statements",
    "stamp",
    "upgrade",
    "upgrade_sql",
    "window_of",
]
