"""``terp inspect schema`` — the Schema Graph (ownership / traits / fail-visible alarms).

Proves the "never skip a model" contract: every mapped table is attributed to its
owning migration tree, kernel traits are reported, and anything the framework
cannot account for — an unowned model, a non-BaseTable app model, a raw Table,
or a ``table=True`` class that never reached the metadata — is alarmed, never
silently dropped. The example app is the canonical all-green fixture.
"""

from __future__ import annotations

import datetime
import decimal
import enum
import functools
import json
import pathlib
import subprocess
import sys
import types

import pytest
import sqlalchemy as sa

_REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]
_CLI_SRC = _REPO_ROOT / "packages" / "backend" / "cli" / "src"
sys.path.insert(0, str(_CLI_SRC))

from terp.cli import main
from terp.cli.schema import (
    build_schema_graph,
    render_schema_graph,
    scan_declared_table_models,
)
from terp.core.migrations import MigrationTree

_EXAMPLE = _REPO_ROOT / "apps" / "example"


def _example_graph() -> dict:
    """Run the real CLI in a SUBPROCESS: importing every installed capability's
    models pollutes the process-global SQLModel metadata (later tests create_all
    over it), so the example graph is built out of process, like the Studio does."""
    script = (
        "import sys; sys.path.insert(0, r'" + str(_EXAMPLE) + "'); "
        "from terp.cli import main; "
        "main(['inspect', 'schema', '--app-root', r'" + str(_EXAMPLE) + "', "
        "'--format', 'json'])"
    )
    result = subprocess.run(  # fixed argv, no shell
        [sys.executable, "-c", script],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
    )
    return json.loads(result.stdout)


def test_schema_graph_covers_every_example_model_with_zero_alarms() -> None:
    # The completeness guard: the app modules AND the installed capability
    # tables are attributed, and no alarm channel fires on the canonical app.
    graph = _example_graph()
    assert set(graph) == {
        "rule_examples",
        "tables",
        "unowned_tables",
        "non_canonical_models",
        "unmapped_tables",
        "unimported_models",
    }
    by_name = {table["name"]: table for table in graph["tables"]}
    assert {"note", "task", "project", "journal", "sales_quote"} <= set(by_name)
    assert {"identity_user", "access_grant", "audit_event", "user_group"} <= set(by_name)
    assert graph["unowned_tables"] == []
    assert graph["non_canonical_models"] == []
    assert graph["unmapped_tables"] == []
    assert graph["unimported_models"] == []
    # Ownership + kind attribution and the enforced kernel traits are reported.
    assert (by_name["journal"]["module"], by_name["journal"]["kind"]) == ("journals", "app")
    assert by_name["journal"]["traits"]["owned"] is True
    quote = by_name["sales_quote"]
    assert quote["module"] == "quotes"
    assert quote["traits"]["tenant_scoped"] and quote["traits"]["soft_delete"]
    pin = json.loads((_EXAMPLE / "rules-surface.json").read_text())
    pinned = [rule for rule in pin["rules"] if rule["table"] == "sales_quote"]
    assert sorted(quote["rules"], key=lambda rule: rule["id"]) == pinned
    assert {rule["id"] for rule in pinned} == {
        "quotes.status-flow", "quotes.discount-ceiling", "quotes.draft-archive", "quotes.margin",
    }
    assert by_name["project"]["traits"]["tenant_scoped"] is True
    assert by_name["task"]["traits"]["soft_delete"] is True
    assert by_name["identity_user"]["kind"] == "capability"
    # A capability's governed non-BaseTable primitive stays visible as a trait...
    assert by_name["audit_event"]["traits"]["base_table"] is False
    # ...without polluting the app's alarm channel (its budget governs it).


def test_cli_inspect_schema_prints_the_graph(tmp_path: pathlib.Path, monkeypatch, capsys) -> None:
    # In-process dispatch coverage WITHOUT touching the global registry: trees
    # resolve to nothing, and the source scan still alarms a planted stray model.
    import terp.cli.schema as cli_mod

    (tmp_path / "app").mkdir()
    (tmp_path / "app" / "stash.py").write_text(
        "class Hidden(SQLModel, table=True):\n    pass\n", encoding="utf-8"
    )
    monkeypatch.setattr(cli_mod, "import_declared_models", lambda *a, **k: [])
    monkeypatch.setattr(
        cli_mod,
        "build_schema_graph",
        lambda trees, source_models: build_schema_graph(
            trees, mappers=[], metadata_tables=[], source_models=source_models
        ),
    )
    main(["inspect", "schema", "--app-root", str(tmp_path), "--format", "json"])
    graph = json.loads(capsys.readouterr().out)
    assert graph["tables"] == []
    (unimported,) = graph["unimported_models"]
    assert unimported["model"] == "Hidden"


class _FakeColumn:
    def __init__(self, name: str, *, primary_key: bool = False) -> None:
        self.name = name
        self.type = "UUID"
        self.nullable = False
        self.primary_key = primary_key
        self.unique = False
        self.default = self.server_default = self.identity = self.computed = None


class _FakeTable:
    def __init__(self, name: str) -> None:
        self.name = name
        self.schema = None
        self.columns = [_FakeColumn("id", primary_key=True)]
        self.foreign_keys: list = []


def _mapper(table: _FakeTable, model: type) -> types.SimpleNamespace:
    return types.SimpleNamespace(local_table=table, class_=model)


_TREES = (
    MigrationTree(label="notes", import_path="app.modules.notes", path=pathlib.Path(".")),
    MigrationTree(
        label="audit", import_path="terp.capabilities.audit", path=pathlib.Path(".")
    ),
)


def _model(name: str, module: str, bases: tuple[type, ...] = ()) -> type:
    model = type(name, bases, {})
    model.__module__ = module
    return model


def test_schema_graph_alarms_every_unaccountable_shape() -> None:
    from terp.core import BaseTable

    owned_model = _model("Note", "app.modules.notes.models", (BaseTable,))
    stray_model = _model("Stray", "app.helpers.stash")  # no tree owns it, no BaseTable
    cap_primitive = _model("AuditEvent", "terp.capabilities.audit.models")  # governed
    graph = build_schema_graph(
        _TREES,
        mappers=[
            _mapper(_FakeTable("note"), owned_model),
            _mapper(_FakeTable("stray"), stray_model),
            _mapper(_FakeTable("audit_event"), cap_primitive),
        ],
        metadata_tables=[_FakeTable("note"), _FakeTable("stray"), _FakeTable("hand_rolled")],
        source_models={
            ("Ghost", "app.modules.ghost.models"): ("app/modules/ghost/models.py", 7),
            # Same CLASS NAME as a mapped capability model, different module: the
            # (class, module) pair keeps it alarmed instead of masked.
            ("AuditEvent", "app.copycat.models"): ("app/copycat/models.py", 3),
            # Actually-imported pair: never alarmed.
            ("Note", "app.modules.notes.models"): ("app/modules/notes/models.py", 10),
        },
    )
    assert [t["name"] for t in graph["tables"]] == ["audit_event", "note", "stray"]
    # Unowned: no migration tree reaches the stray's module — migrations skip it.
    (unowned,) = graph["unowned_tables"]
    assert (unowned["table"], unowned["model_module"]) == ("stray", "app.helpers.stash")
    # Non-canonical: the app-side stray lacks BaseTable; the capability's governed
    # primitive does NOT alarm (its trait stays visible on the table entry).
    (non_canonical,) = graph["non_canonical_models"]
    assert non_canonical["table"] == "stray"
    audit = next(t for t in graph["tables"] if t["name"] == "audit_event")
    assert audit["traits"]["base_table"] is False
    # Raw Table with no mapped model: reported, never dropped.
    (unmapped,) = graph["unmapped_tables"]
    assert unmapped["table"] == "hand_rolled"
    # Declared in source but never imported: the "skipped model" alarm — including
    # the copycat that shares a mapped class's name.
    assert [(u["model"], u["line"]) for u in graph["unimported_models"]] == [
        ("AuditEvent", 3),
        ("Ghost", 7),
    ]
    # The text rendering surfaces every alarm channel.
    text = render_schema_graph(graph, fmt="text")
    for marker in ("UNOWNED", "NON-CANONICAL", "UNMAPPED", "UNIMPORTED"):
        assert marker in text


def test_scan_finds_table_models_anywhere_in_the_tree(tmp_path: pathlib.Path) -> None:
    # The AST ground truth sees a model even in a non-canonical location; the
    # keyword must be a literal table=True (table=False and plain classes skip).
    (tmp_path / "app" / "weird").mkdir(parents=True)
    (tmp_path / "app" / "weird" / "stash.py").write_text(
        "class Hidden(SQLModel, table=True):\n    pass\n"
        "class NotATable(SQLModel, table=False):\n    pass\n"
        "class Plain:\n    pass\n",
        encoding="utf-8",
    )
    # Skipped trees (tests/, caches, migrations) never contribute scan entries.
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "fixture.py").write_text(
        "class TestOnly(SQLModel, table=True):\n    pass\n", encoding="utf-8"
    )
    found = scan_declared_table_models(tmp_path)
    assert set(found) == {("Hidden", "app.weird.stash")}
    assert found[("Hidden", "app.weird.stash")] == ("app/weird/stash.py", 1)


def test_import_declared_models_skips_route_only_trees_and_raises_on_real_errors(
    tmp_path: pathlib.Path, monkeypatch
) -> None:
    from terp.cli import schema as schema_mod

    # A tree whose models module does not exist is route-only: skipped, no error.
    route_only = MigrationTree(
        label="cli", import_path="terp.cli", path=tmp_path
    )  # terp.cli.models does not exist
    monkeypatch.setattr(
        schema_mod, "resolve_all_migration_trees", lambda *a, **k: [route_only]
    )
    assert schema_mod.import_declared_models(None) == [route_only]

    # A models module that itself fails to import a REAL dependency must raise —
    # a broken model file is never silently treated as route-only.
    pkg = tmp_path / "brokenpkg"
    pkg.mkdir()
    (pkg / "__init__.py").write_text("", encoding="utf-8")
    (pkg / "models.py").write_text("import missing_dep_xyz\n", encoding="utf-8")
    good = tmp_path / "goodpkg"
    good.mkdir()
    (good / "__init__.py").write_text("", encoding="utf-8")
    (good / "models.py").write_text("TABLES = ()\n", encoding="utf-8")
    sys.path.insert(0, str(tmp_path))
    try:
        # The success path: an importable (model-less) models module loads cleanly.
        good_tree = MigrationTree(label="good", import_path="goodpkg", path=tmp_path)
        monkeypatch.setattr(
            schema_mod, "resolve_all_migration_trees", lambda *a, **k: [good_tree]
        )
        assert schema_mod.import_declared_models(None) == [good_tree]
        broken = MigrationTree(label="broken", import_path="brokenpkg", path=tmp_path)
        monkeypatch.setattr(
            schema_mod, "resolve_all_migration_trees", lambda *a, **k: [broken]
        )
        with pytest.raises(ModuleNotFoundError, match="missing_dep_xyz"):
            schema_mod.import_declared_models(None)
    finally:
        sys.path.remove(str(tmp_path))


@pytest.mark.parametrize("fmt", ["text", "json"])
def test_a_prebuilt_graph_cannot_report_only_the_sentence_of_an_unknown_rule(fmt):
    graph = build_schema_graph(
        _TREES,
        mappers=[_mapper(_FakeTable("note"), _model("Note", "app.modules.notes.models"))],
        metadata_tables=[],
        source_models={},
    )
    graph["tables"][0]["rules"] = [
        {"id": "notes.future", "kind": "future", "reads": [], "says": "A sentence."}
    ]
    with pytest.raises(ValueError, match="Unsupported rule kind.*notes.future"):
        render_schema_graph(graph, fmt=fmt)


def test_declared_rules_reject_an_unknown_kind_before_publication(monkeypatch):
    from terp.core import rules

    model = _model("Note", "app.modules.notes.models")
    binding = types.SimpleNamespace(
        rule=types.SimpleNamespace(id="notes.future"),
        record=lambda: {"id": "notes.future", "kind": "future"},
    )
    monkeypatch.setitem(rules._bound, model, (binding,))
    with pytest.raises(ValueError, match="Unsupported rule kind.*notes.future"):
        rules.declared_rules(model)


def _utc_now() -> datetime.datetime:
    return datetime.datetime.now(datetime.UTC)


class _FromContext:
    """A default SQLAlchemy calls with its context, so it keeps the object as it is."""

    def __call__(self, context: object) -> str:  # never called
        return ""


class _Stage(enum.Enum):
    OPEN = "open"


def _default(column: sa.Column) -> object:
    """The ``default`` the graph shows for *column*, on a table outside the shared metadata."""
    table = sa.Table("ledger", sa.MetaData(), column)
    graph = build_schema_graph(
        _TREES, mappers=[_mapper(table, _model("Ledger", "app.modules.notes.models"))],
        metadata_tables=[],
    )
    (shown,) = graph["tables"][0]["columns"]
    assert "default" in shown, f"the column shows only {sorted(shown)}"
    json.dumps(shown, allow_nan=False)  # what a strict reader, such as JavaScript, takes
    return shown["default"]


@pytest.mark.parametrize(
    ("column", "default"),
    [
        (sa.Column("a", sa.Text), None),
        (sa.Column("a", sa.Text, default="open"), {"value": "open"}),
        (sa.Column("a", sa.Integer, default=0), {"value": 0}),
        (sa.Column("a", sa.Boolean, default=False), {"value": False}),
        (sa.Column("a", sa.Enum(_Stage), default=_Stage.OPEN), {"value": "open"}),
        (sa.Column("a", sa.Numeric, default=decimal.Decimal("1.50")), {"value": "1.50"}),
        (sa.Column("a", sa.DateTime, default=_utc_now), {"computed": "_utc_now"}),
        (sa.Column("a", sa.DateTime, default=datetime.datetime.now), {"computed": "datetime.now"}),
        (sa.Column("a", sa.Integer, default=functools.partial(int, "1")), {"computed": "partial"}),
        (sa.Column("a", sa.Text, default=_FromContext()), {"computed": "_FromContext"}),
        (sa.Column("a", sa.Float, default=float("inf")), {"value": "inf"}),
        (sa.Column("a", sa.JSON, default={"a": float("nan")}), {"value": "{'a': nan}"}),
        (sa.Column("a", sa.DateTime, default=sa.func.now()), {"database": "now()"}),
        (sa.Column("a", sa.DateTime, server_default=sa.text("now()")), {"database": "now()"}),
        (sa.Column("a", sa.Text, server_default="open"), {"database": "open"}),
        (sa.Column("a", sa.Integer, sa.Sequence("ledger_no")), {"database": "sequence ledger_no"}),
        (sa.Column("a", sa.Integer, sa.Identity()), {"database": "identity"}),
        (sa.Column("a", sa.Integer, sa.Computed("1 + 1")), {"database": "1 + 1"}),
        (sa.Column("a", sa.Text, default="app", server_default="db"), {"value": "app"}),
    ],
    ids=[
        "none", "text", "number", "false", "enum", "decimal", "function", "method", "callable",
        "callable-with-context", "infinite", "not-a-number", "sql-in-the-insert",
        "server", "server-text", "sequence", "identity", "generated", "the-apps-goes-first",
    ],
)
def test_a_column_shows_what_it_gets_when_nobody_gives_a_value(
    column: sa.Column, default: object
) -> None:
    assert _default(column) == default


def test_the_example_app_shows_the_defaults_of_its_columns() -> None:
    by_name = {table["name"]: table for table in _example_graph()["tables"]}
    columns = {column["name"]: column for column in by_name["sales_quote"]["columns"]}
    assert set(columns["id"]) == {
        "name", "type", "nullable", "primary_key", "unique", "default",
    }
    assert columns["id"]["default"] == {"computed": "uuid4"}
    assert columns["status"]["default"] == {"value": "draft"}


def test_the_text_form_shows_the_defaults_of_a_table_on_one_line() -> None:
    table = sa.Table(
        "ledger", sa.MetaData(),
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("stage", sa.Text, default="open"),
        sa.Column("at", sa.DateTime, default=_utc_now),
        sa.Column("no", sa.Integer, server_default=sa.text("nextval('ledger_no')")),
        sa.Column("touched", sa.DateTime, server_default=sa.FetchedValue()),
    )
    text = render_schema_graph(
        build_schema_graph(
            _TREES, mappers=[_mapper(table, _model("Ledger", "app.modules.notes.models"))],
            metadata_tables=[],
        )
    )
    assert (
        '    defaults: stage "open"; at _utc_now(); no database nextval(\'ledger_no\'); '
        "touched database\n"
    ) in text + "\n"


def test_a_table_without_defaults_has_no_line_for_them() -> None:
    table = sa.Table("ledger", sa.MetaData(), sa.Column("id", sa.Integer, primary_key=True))
    graph = build_schema_graph(
        _TREES, mappers=[_mapper(table, _model("Ledger", "app.modules.notes.models"))],
        metadata_tables=[],
    )
    assert graph["tables"][0]["columns"][0].get("default", "missing") is None
    assert "defaults:" not in render_schema_graph(graph)


@pytest.mark.parametrize("told", ["no-default", "no-columns"])
def test_a_document_an_earlier_release_wrote_is_still_shown_as_text(told: str) -> None:
    graph = _example_graph()
    shown = render_schema_graph(graph)
    for table in graph["tables"]:
        if told == "no-columns":
            del table["columns"]
        else:
            for column in table["columns"]:
                del column["default"]
    try:
        text = render_schema_graph(graph)
    except KeyError as missing:
        raise AssertionError(f"the text form needs {missing}") from missing
    without = [line for line in shown.splitlines() if not line.startswith("    defaults: ")]
    assert text.splitlines() == without != shown.splitlines()


def test_the_rule_record_of_the_example_app_does_not_change() -> None:
    """``--format surface`` is a committed record its owner approved: byte for byte the same."""
    shown = subprocess.run(  # fixed argv, no shell
        [
            sys.executable, "-c",
            "from terp.cli import main; main(['inspect', 'schema', '--format', 'surface'])",
        ],
        cwd=_EXAMPLE,
        capture_output=True,
        check=True,
    )
    assert shown.stdout == (_EXAMPLE / "rules-surface.json").read_bytes()
