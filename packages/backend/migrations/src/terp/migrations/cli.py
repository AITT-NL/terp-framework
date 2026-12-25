"""The ``terp migrate`` command line (also the standalone ``terp-migrate`` script).

Thin argument parsing over :mod:`terp.migrations.orchestrate` and the boot guard;
``terp.cli`` delegates its ``migrate`` subcommand here so the unified UX is
``terp migrate upgrade`` while the heavy Alembic dependency stays out of the kernel.
"""

from __future__ import annotations

import argparse
import json
import pathlib
import sys
from collections.abc import Callable, Sequence

from sqlalchemy import Connection, create_engine
from sqlalchemy.engine import make_url

from terp.core import get_settings
from terp.core.migrations import MigrationDiscoveryError
from terp.migrations.errors import MigrationError
from terp.migrations.guard import assert_migrations_current
from terp.migrations.orchestrate import (
    adopt_schemas,
    downgrade,
    grant_runtime_role,
    graph,
    heads,
    make,
    merge_heads,
    migration_status,
    stamp,
    upgrade,
    upgrade_sql,
)
from terp.migrations.roles import check_roles

#: What :func:`migrate_main` calls once an upgrade reached every head. It gets the app root, the
#: dialect's name and a connection in a transaction of its own, or ``None`` for ``--sql``. It
#: returns the text to print: what it did, or for ``--sql`` the end of the script. A
#: :class:`MigrationError` is printed on standard error. The upgrade is done by then, so it
#: stays done and the exit code stays 0.
AtHead = Callable[[pathlib.Path | None, str, Connection | None], str]


# The commands whose ANSWER is about the database itself: applying, recording or
# reporting persistent state. The rest of the CLI works on the script tree (`merge`,
# `heads`) or emits SQL for someone else to run (`upgrade --sql`), and stays usable
# without a database to point at.
#
# `make` is in the set *conditionally* (see `_needs_a_live_database`): authoring a
# revision is a script-tree job, but AUTOGENERATING one diffs the live database and is
# the very first command a new module author runs. Leaving it out meant the documented
# workflow — `terp new module x` then `terp migrate make x` — failed out of the box on
# the default in-memory URL, in a raw Alembic traceback that never said DATABASE_URL.
_STATEFUL_COMMANDS = frozenset(
    {
        "upgrade",
        "downgrade",
        "stamp",
        "status",
        "check",
        "adopt-schemas",
        "grant-runtime",
        "check-roles",
    }
)


def _needs_a_live_database(command: str, args: argparse.Namespace) -> bool:
    """Whether *command*, as invoked, reads or writes a database that must outlive it."""
    if command == "upgrade" and args.sql:
        return False  # emits SQL for someone else to run
    if command == "make":
        return not args.no_autogenerate  # autogenerate diffs the live database
    return command in _STATEFUL_COMMANDS


def _is_in_memory(database_url: str) -> bool:
    """Whether *database_url* names a database that dies with this process."""
    url = make_url(database_url)
    if url.get_backend_name() != "sqlite":
        return False
    if url.query.get("mode") == "memory":
        return True
    return url.database in (None, "", ":memory:")


def _refuse_in_memory(
    database_url: str, *, explicit: bool, command: str, label: str | None = None
) -> None:
    """Fail closed on an in-memory database, which no stateful migration command can mean.

    Without a configured ``DATABASE_URL`` the settings default is in-memory SQLite, so
    ``terp migrate upgrade`` used to print ``upgraded: [...]`` against a database that
    ceased to exist when the process did — and ``terp migrate check``, one line later
    in the same shell, reported the app behind its code. Both outputs were true and the
    pair was actively misleading, which is worse than either failure alone.

    Diagnosis is not enough for ``make``: every module author meets this once per
    module, and the answer is always the same throwaway file database. So ``make``
    gets the exact commands to paste, not just the reason it stopped.
    """
    if not _is_in_memory(database_url):
        return
    source = "--database-url" if explicit else "DATABASE_URL"
    lines = [
        f"{source} points at an in-memory SQLite database ({database_url!r}), which "
        "exists only for the lifetime of this process: an upgrade applied here is "
        "discarded on exit, and nothing can ever be reported current against it.",
    ]
    if command == "make":
        target = label or "<name>"
        lines.append(
            "Autogenerate needs a database at head to diff against. A throwaway file "
            "database is enough — run these two, then delete the file:\n"
            '  DATABASE_URL="sqlite:///./.migrate-scratch.db" terp migrate upgrade\n'
            f'  DATABASE_URL="sqlite:///./.migrate-scratch.db" terp migrate make {target}\n'
            "(PowerShell: $env:DATABASE_URL='sqlite:///./.migrate-scratch.db')\n"
            "Point it at your real Postgres URL instead when the new revision must "
            "diff against real schema, or pass --no-autogenerate to author an empty "
            "revision by hand."
        )
    else:
        lines.append(
            "Point it at a database that outlives the command — a local file "
            "(DATABASE_URL=sqlite:///./app.db) or the Postgres URL from your environment."
        )
    print("\n".join(lines), file=sys.stderr)
    raise SystemExit(2)


def _resolve_app_root(value: str | None) -> pathlib.Path | None:
    """The app package dir holding ``modules/`` (default ``./app`` when present).

    An *explicit* ``--app-root`` that is not a directory fails closed: a typo must not
    silently degrade ``check`` / ``upgrade`` to installed capabilities only, skipping
    every app module. The *implicit* default ``./app`` being absent is fine and means
    "target installed capabilities only".
    """
    if value is None:
        default = pathlib.Path("app")
        return default if default.is_dir() else None
    candidate = pathlib.Path(value)
    if not candidate.is_dir():
        raise MigrationError(
            f"--app-root {value!r} is not a directory; pass the app package directory "
            "that holds modules/, or omit --app-root to target installed capabilities only"
        )
    return candidate


def _add_common(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--database-url",
        default=None,
        help="Database URL (default: settings.DATABASE_URL)",
    )
    parser.add_argument(
        "--app-root",
        default=None,
        help="App package dir holding modules/ (default: ./app when present)",
    )
    parser.add_argument(
        "--package", default="app", help="App import package (default: app)"
    )
    parser.add_argument(
        "--schema-layout",
        default=None,
        choices=("flat", "per-module"),
        help="Physical table layout (default: settings.DB_SCHEMA_LAYOUT; ADR 0070)",
    )


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="terp migrate", description="Run Terp's per-package migrations."
    )
    sub = parser.add_subparsers(dest="migrate_command", required=True)

    upgrade_parser = sub.add_parser("upgrade", help="Upgrade every package to head")
    upgrade_parser.add_argument("--revision", default="head")
    upgrade_parser.add_argument(
        "--sql",
        action="store_true",
        help="Render the upgrade as offline SQL on stdout instead of executing it "
        "(DBA-reviewable; nothing connects; flat layout only)",
    )
    _add_common(upgrade_parser)

    downgrade_parser = sub.add_parser(
        "downgrade", help="Downgrade every package (base/-N), or one with --label"
    )
    downgrade_parser.add_argument("--revision", default="base")
    downgrade_parser.add_argument(
        "--label",
        default=None,
        help="Downgrade only this package (then --revision may be any of its revisions)",
    )
    _add_common(downgrade_parser)

    make_parser = sub.add_parser("make", help="Author a new revision for one package")
    make_parser.add_argument("label", help="Package label (capability or app module)")
    make_parser.add_argument(
        "-m",
        "--message",
        default=None,
        help="Revision message (default: 'update <label>')",
    )
    make_parser.add_argument("--no-autogenerate", action="store_true")
    _add_common(make_parser)

    status_parser = sub.add_parser("status", help="Show current-vs-head per package")
    _add_common(status_parser)

    check_parser = sub.add_parser(
        "check",
        help="Exit 0 only at this code's heads or inside its schema window (the rollback check)",
    )
    _add_common(check_parser)

    stamp_parser = sub.add_parser(
        "stamp", help="Baseline an existing DB: record head without running DDL"
    )
    stamp_parser.add_argument("--revision", default="head")
    _add_common(stamp_parser)

    heads_parser = sub.add_parser(
        "heads", help="Show head revision(s) per package (more than one = diverged)"
    )
    _add_common(heads_parser)

    graph_parser = sub.add_parser(
        "graph",
        help="Print each history's revisions and their parents as Alembic loads them, as "
        "one JSON object, opening no database",
    )
    _add_common(graph_parser)

    merge_parser = sub.add_parser(
        "merge", help="Merge a package's multiple heads back into one"
    )
    merge_parser.add_argument("label", help="Package label (capability or app module)")
    merge_parser.add_argument("-m", "--message", required=True)
    _add_common(merge_parser)

    adopt_parser = sub.add_parser(
        "adopt-schemas",
        help="Move an existing flat database's tables into per-module schemas (ADR 0070)",
    )
    _add_common(adopt_parser)

    grant_parser = sub.add_parser(
        "grant-runtime",
        help="Grant least-privilege DML to an existing runtime login role, and revoke "
        "EXECUTE from PUBLIC on the functions, procedures, aggregates and window functions "
        "in the app's schemas (ADR 0071)",
    )
    grant_parser.add_argument(
        "role", help="Existing PostgreSQL login role the app connects as"
    )
    grant_parser.add_argument(
        "--owner-role",
        default=None,
        help="Role that runs `terp migrate` (ALTER DEFAULT PRIVILEGES FOR ROLE), "
        "when the grant is executed by a different admin role",
    )
    _add_common(grant_parser)

    roles_parser = sub.add_parser(
        "check-roles",
        help="Check a database's runtime and owner roles against ADR 0071 before anything "
        "is backed up or migrated; reads the catalog as the owner and changes nothing",
    )
    roles_parser.add_argument("role", help="The runtime login role the app connects as")
    roles_parser.add_argument(
        "--owner-role",
        required=True,
        help="The role that owns the app's schemas and runs `terp migrate`",
    )
    _add_common(roles_parser)

    return parser


def migrate_main(argv: Sequence[str] | None = None, *, at_head: AtHead | None = None) -> None:
    """Entry point for ``terp migrate`` / the ``terp-migrate`` console script.

    ``terp migrate`` passes *at_head*, which records what the control plane says about the
    database's own rules (ADR 0268). This package knows neither the control plane nor a
    capability, so ``terp-migrate`` on its own records nothing.

    A declared history that cannot be resolved or read is the operator's to fix, and
    its message says how — a mistyped entry point, two packages claiming one label, a
    revision past the Windows path limit. It is printed as the answer and exits 2,
    like every other refusal here, rather than arriving at the bottom of a traceback.
    """
    try:
        _migrate(argv, at_head)
    except MigrationDiscoveryError as exc:
        print(str(exc), file=sys.stderr)
        raise SystemExit(2) from exc


def _say_at_head(
    at_head: AtHead | None, database_url: str, app_root: pathlib.Path | None, args: argparse.Namespace
) -> None:
    """Call *at_head* after an upgrade to head and print its answer (see :data:`AtHead`)."""
    if at_head is None or args.revision != "head":
        return
    dialect = make_url(database_url).get_backend_name()
    try:
        if args.sql:
            said = at_head(app_root, dialect, None)
        else:
            engine = create_engine(database_url, hide_parameters=True)
            try:
                with engine.begin() as connection:
                    said = at_head(app_root, dialect, connection)
            finally:
                engine.dispose()
    except MigrationError as exc:
        print(str(exc), file=sys.stderr)
        return
    if said:
        print(said)


def _migrate(argv: Sequence[str] | None, at_head: AtHead | None) -> None:
    args = _build_parser().parse_args(argv)
    database_url = args.database_url or get_settings().DATABASE_URL
    command = args.migrate_command or "check"
    if _needs_a_live_database(command, args):
        _refuse_in_memory(
            database_url,
            explicit=args.database_url is not None,
            command=command,
            label=getattr(args, "label", None),
        )
    try:
        app_root = _resolve_app_root(args.app_root)
    except MigrationError as exc:
        print(str(exc), file=sys.stderr)
        raise SystemExit(2) from exc

    if args.migrate_command == "upgrade":
        if args.sql:
            try:
                script = upgrade_sql(
                    database_url,
                    app_root,
                    package=args.package,
                    revision=args.revision,
                    schema_layout=args.schema_layout,
                )
            except MigrationError as exc:
                print(str(exc), file=sys.stderr)
                raise SystemExit(1) from exc
            print(script, end="")
            _say_at_head(at_head, database_url, app_root, args)
            return
        try:
            applied = upgrade(
                database_url,
                app_root,
                package=args.package,
                revision=args.revision,
                schema_layout=args.schema_layout,
            )
        except MigrationError as exc:
            # The migration step's refusal is the deploy's answer: a database outside
            # the window, an expand-only revision off the list. Printed, exit 1.
            print(str(exc), file=sys.stderr)
            raise SystemExit(1) from exc
        print(f"upgraded: {applied}")
        _say_at_head(at_head, database_url, app_root, args)
        return
    if args.migrate_command == "downgrade":
        reverted = downgrade(
            database_url,
            app_root,
            package=args.package,
            revision=args.revision,
            label=args.label,
            schema_layout=args.schema_layout,
        )
        print(f"downgraded: {reverted}")
        return
    if args.migrate_command == "make":
        try:
            tree = make(
                args.label,
                args.message or f"update {args.label}",
                database_url,
                app_root,
                package=args.package,
                autogenerate=not args.no_autogenerate,
                schema_layout=args.schema_layout,
            )
        except MigrationError as exc:
            # `make` is the first command a new module author runs; a typed failure
            # here is directive, so print it and stop rather than raising a traceback
            # the author has to read Alembic to interpret.
            print(str(exc), file=sys.stderr)
            raise SystemExit(1) from exc
        print(f"created revision for {tree.label} in {tree.versions_path}")
        return
    if args.migrate_command == "adopt-schemas":
        try:
            moved = adopt_schemas(database_url, app_root, package=args.package)
        except MigrationError as exc:
            print(str(exc), file=sys.stderr)
            raise SystemExit(1) from exc
        for label, tables in moved.items():
            print(f"  {label:<16} -> {tables}")
        print(f"adopted: {sorted(moved)}")
        return
    if args.migrate_command == "grant-runtime":
        try:
            schemas = grant_runtime_role(
                database_url,
                args.role,
                app_root,
                package=args.package,
                schema_layout=args.schema_layout,
                owner_role=args.owner_role,
            )
        except MigrationError as exc:
            print(str(exc), file=sys.stderr)
            raise SystemExit(1) from exc
        print(
            f"granted runtime DML to {args.role!r}, and revoked EXECUTE from PUBLIC, "
            f"on: {schemas}"
        )
        return
    if args.migrate_command == "check-roles":
        _check_roles(database_url, app_root, args)
        return
    if args.migrate_command == "status":
        _print_status(database_url, app_root, args.package)
        return
    if args.migrate_command == "stamp":
        stamped = stamp(
            database_url,
            app_root,
            package=args.package,
            revision=args.revision,
            schema_layout=args.schema_layout,
        )
        print(f"stamped: {stamped}")
        return
    if args.migrate_command == "heads":
        _print_heads(database_url, app_root, args.package)
        return
    if args.migrate_command == "graph":
        try:
            loaded = graph(database_url, app_root, package=args.package)
        except MigrationError as exc:
            print(str(exc), file=sys.stderr)
            raise SystemExit(2) from exc
        print(json.dumps(loaded, sort_keys=True, separators=(",", ":")))
        return
    if args.migrate_command == "merge":
        tree = merge_heads(
            args.label, args.message, database_url, app_root, package=args.package
        )
        print(f"merged heads for {tree.label} in {tree.versions_path}")
        return
    _check(database_url, app_root, args.package)


#: Every line ``check-roles`` prints begins with this, so a deploy tool that runs it through a
#: container engine tells the command's own answer from the engine's (ADR 0071).
CHECK_ROLES_MARK = "check-roles: "

#: ``check-roles`` exits 3 when the roles do not hold: an exit no container engine gives for
#: a failure of its own, and argparse's 2 stays a usage error (ADR 0071).
ROLES_DO_NOT_HOLD = 3


def _marked(text: str) -> str:
    """Each line of *text* behind :data:`CHECK_ROLES_MARK`, said once."""
    return "\n".join(
        CHECK_ROLES_MARK
        + line.removeprefix(CHECK_ROLES_MARK).removeprefix("check-roles ")
        for line in text.splitlines()
    )


def _check_roles(
    database_url: str, app_root: pathlib.Path | None, args: argparse.Namespace
) -> None:
    """Exit 0 when the two roles hold, 3 when they do not, 1 when it could not check them.

    Every line begins with :data:`CHECK_ROLES_MARK`: the one line on standard output when
    the roles hold; on standard error, one line per failure (exit 3), or the one line that
    says why it could not check, such as a connection that fails (exit 1). argparse's usage
    error stays 2. A deploy reports what this prints as its refusal. Nothing in it is a value
    of the connection: the roles, the schemas and the database are named, never the URL.
    """
    try:
        found = check_roles(
            database_url,
            args.role,
            app_root,
            owner_role=args.owner_role,
            package=args.package,
            schema_layout=args.schema_layout,
        )
    except MigrationError as exc:
        print(_marked(str(exc)), file=sys.stderr)
        raise SystemExit(1) from exc
    if found.failures:
        print(_marked("\n".join(found.failures)), file=sys.stderr)
        raise SystemExit(ROLES_DO_NOT_HOLD)
    pending = f"; not created yet: {list(found.pending)}" if found.pending else ""
    print(
        f"{CHECK_ROLES_MARK}the runtime role {args.role!r} and the owner role "
        f"{args.owner_role!r} hold on {list(found.schemas)}{pending}"
    )


def _print_status(
    database_url: str, app_root: pathlib.Path | None, package: str
) -> None:
    engine = create_engine(database_url, hide_parameters=True)
    try:
        rows = migration_status(engine, app_root, package=package)
    finally:
        engine.dispose()
    for row in rows:
        marker = "ok" if row.is_current else "PENDING"
        print(f"  {row.label:<16} {marker:<8} current={row.current} head={row.head}")


def _print_heads(
    database_url: str, app_root: pathlib.Path | None, package: str
) -> None:
    for label, revs in heads(database_url, app_root, package=package).items():
        marker = "ok" if len(revs) <= 1 else "MULTIPLE HEADS"
        print(f"  {label:<16} {marker:<14} {revs}")


def _check(database_url: str, app_root: pathlib.Path | None, package: str) -> None:
    """The boot guard, read-only: the rollback check of ADR 0185 decision 6.

    It exits 0 only when the database is at this code's heads or inside its schema
    window, so run from a rollback target's own image against the live database, exit 0
    classifies the rollback restore-free and anything else restore-based. It opens an
    engine and calls the guard; it writes nothing.
    """
    engine = create_engine(database_url, hide_parameters=True)
    try:
        assert_migrations_current(engine, app_root, package=package)
    except MigrationError as exc:
        print(str(exc), file=sys.stderr)
        raise SystemExit(1) from exc
    finally:
        engine.dispose()
    print("migrations current")


__all__ = ["AtHead", "migrate_main"]
