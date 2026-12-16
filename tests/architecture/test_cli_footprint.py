"""The module and cut reports describe source without starting the app (ADR 0243)."""

import json
import sys
from pathlib import Path

import pytest

from terp.cli import main
from terp.cli.decisions import run_python

EXAMPLE = Path(__file__).resolve().parents[2] / "apps/example"


def example(*args):
    done = run_python(
        EXAMPLE, "-c", "from terp.cli import main; main()", "inspect", *args
    )
    assert done.returncode == 0, done.stderr
    return done.stdout


def location(file, declaration):
    lines = (EXAMPLE / file).read_text(encoding="utf-8").splitlines()
    (line,) = [
        i for i, text in enumerate(lines, 1) if text.strip().startswith(declaration)
    ]
    return f"{file}:{line}"


def test_cut_separates_two_handlers_of_the_same_event():
    view = json.loads(example("cut", "notes,tasks", "--json"))
    assert view["modules"] == ["notes", "tasks"]
    assert [(e["kind"], e["to"]["module"]) for e in view["crossing"]] == [
        ("requires", "access"),
        ("subscription", None),
    ]
    external = view["crossing"][1]
    assert external["name"] == "notes.note.created"
    assert external["from"] == {
        "module": "notes",
        "source": location("app/modules/notes/module.py", "emits="),
    }
    assert external["to"]["source"] == location("app/webhooks.py", "@subscribe(")
    (inside,) = view["inside"]
    assert inside["to"] == {
        "module": "tasks",
        "source": location("app/modules/tasks/event_handlers.py", "@subscribe("),
    }


def test_example_names_the_unprefixed_table_and_each_shared_declaration():
    view = json.loads(example("module", "notes", "--json"))
    assert view["tables"] == ["note"]
    assert view["authority"] == ["control_plane/modules/notes.py"]
    assert view["tests"] == ["tests/test_notes_api.py"]
    assert "frontend/src/modules/notes/module.tsx" in view["frontend"]
    assert "app/modules/notes/router.py" in view["backend"]
    assert (
        "notes.title" in view["translations"]
        and "explorer.notes.title" not in view["translations"]
    )
    assert view["mounts"] == [location("app/main.py", "notes_module,")]
    assert view["migration"]["label"] == "notes"
    assert view["migration"]["history"][0]["revision"] == "0ff188092a0c"
    assert view["authz"][0].startswith("authz-surface.json#/modules/")
    assert view["regenerate"] == ["openapi.json", "frontend/src/routes.gen.d.ts"]
    declarations = view["declarations"]
    assert len(declarations["operations"]) == 5
    assert declarations["operations"]["notes.list_notes"] == location(
        "control_plane/modules/notes.py", "NOTES_LIST ="
    )
    assert declarations["events"] == {
        "notes.note.created": location("control_plane/modules/notes.py", "NOTE_CREATED =")
    }
    assert declarations["permissions"] == {
        "notes.delete": location(
            "control_plane/modules/notes.py", "NOTES_DELETE_PERMISSION ="
        )
    }
    assert {e["to"]["module"] for e in view["edges"]} == {"access", "tasks", None}


@pytest.fixture
def project(tmp_path, monkeypatch):
    """Two app modules, a job with two producers and a subscriber outside both."""
    from terp.capabilities.eventbus import registry
    from terp.cli import schema
    from terp.core.migrations import MigrationTree

    def write(file, text):
        path = tmp_path / file
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    write("sample_app/__init__.py", "from . import plane\n")
    write(
        "sample_app/main.py",
        """\
from sample_app.modules.labels.module import module as prices
from sample_app.modules.orders import module as orders
from terp.core import create_app as compose
price_manifest = prices
mounted = (price_manifest,)
unused = [orders.module]
str(orders.module)
def build():
    modules = [*mounted]
    return compose(modules)
raise AssertionError("Inspection must never start the app")
""",
    )
    write(
        "sample_app/modules/labels/work.py",
        """\
def refresh(context, payload):
    raise AssertionError("Inspection must never run the job")
""",
    )
    write(
        "sample_app/plane.py",
        """\
from terp.core import (
    BaseSchema, ControlPlane, EDITOR, EventCatalog, EventDefinition, JobCatalog, JobDefinition,
    Misfire, OperationCatalog, OperationDefinition, Permission, PermissionModel,
    ScheduleCatalog, ScheduleDefinition,
)
from sample_app.modules.labels.work import refresh
class Payload(BaseSchema):
    pass
UPDATE = EventDefinition("price.changed", Payload)
PERMIT = Permission("orders.reprice", min_role=EDITOR)
REFRESH = JobDefinition("price.refresh", Payload, refresh)
OP = OperationDefinition("legacy.show", "Show the list")
plane = ControlPlane(
    operations=OperationCatalog((OP,)),
    permissions=PermissionModel(permissions=(PERMIT,)),
    events=EventCatalog((UPDATE,)),
    jobs=JobCatalog((REFRESH,)),
    schedules=ScheduleCatalog((
        ScheduleDefinition("orders.daily", REFRESH, "0 0 * * *", misfire=Misfire.RUN_ONCE),
    )),
)
""",
    )
    write(
        "sample_app/modules/labels/module.py",
        """\
from fastapi import APIRouter
from terp.core import ModuleSpec, Policy, operation
from sample_app.plane import OP, UPDATE, PERMIT
router = APIRouter()
@router.get("/")
@operation(OP)
def read():
    return []
module = ModuleSpec(name="price", router=router, policy=Policy.default(),
                    permissions=[PERMIT], emits=[UPDATE])
""",
    )
    write(
        "sample_app/modules/orders/module.py",
        """\
from terp.core import ModuleSpec, Policy
from sample_app.plane import REFRESH, UPDATE
module = ModuleSpec(name="orders", policy=Policy.default(), requires=["price"],
                    jobs=[REFRESH], subscribes=[UPDATE])
""",
    )
    write(
        "sample_app/outside.py",
        """\
import sample_app.plane as catalog
from terp.capabilities.eventbus import subscribe as listen
from terp.core import enqueue
@listen(catalog.UPDATE)
def outside(event):
    enqueue(None, job=catalog.REFRESH, payload={})
raise AssertionError("Read outside registrations without running the file")
""",
    )
    write(
        "sample_app/modules/orders/other.py",
        """\
class Order:
    label_id: int  # arch-allow-an-example: counted
    note = "# arch-allow-not-real: ignored"
""",
    )
    write("sample_app/modules/labels/other.py", "class Price:\n    pass\n")
    write(
        "sample_app/modules/orders/migrations/versions/one.py",
        """\
revision: str = "first"
down_revision = None
raise AssertionError("Do not execute the history")
""",
    )
    write("tests/labels/nested/test_prices.py", "")
    write("tests/test_orders.py", "")
    write("tests/test_orders_api.py", "")
    write("tests/test_orders2.py", "")
    write(
        "frontend/src/modules/orders/page.tsx",
        """\
const example = "// terp-allow-in-a-string: ignored";
/* terp-allow-example: needed */
const title = {id: "legacy.caption", message: "Prices"};
const column = {id: "legacy.name", message: "Name"};
const ratio = total / ({message: "Ratio", id: "ratio.caption"}, 2) / scale;
const asserted = total! / ({message: "Ratio", id: "ratio.asserted"}, 2) / scale;
const member = stats.if(enabled)! / ({message: "Ratio", id: "ratio.member"}, 2) / scale;
if (check(enabled)) !/\\{id: "fake.condition", message: "Example"\\}/.test(input);
const heading = {id: "condition.heading", message: "Heading"};
const quote = /"/;
const negated = !/\u007bid: "fake.regex", message: "Example"\u007d/;
const label = {message: "Label", id: "uncataloged"};
const text = '{id: "fake.descriptor", message: "Example"} <Trans id="fake.tag" />';
const unrelated = {id: "unknown", nested: {message: "Nested"}};
const catalogRef = {id: "legacy.reference"};
const fakeCatalogRef = 'id: "legacy.fake.reference"';
// const removed = {id: "discarded", message: "Retired"};
const count = <Trans id="legacy.count" />;
""",
    )
    write("frontend/src/modules/orders/style.module.css", "")
    write(
        "frontend/i18n.json",
        json.dumps(
            {
                "locales": {
                    "nl": {
                        "messages": {
                            "orders.title": "Orders",
                            "legacy.show": "Toon",
                            "legacy.caption": "Prijzen",
                            "legacy.reference": "Verwijzing",
                            "legacy.fake.reference": "Voorbeeld",
                        }
                    }
                }
            }
        ),
    )
    # Keep the SQLModel registry isolated. The example subprocess exercises the real
    # discovery, while these two graph rows exercise an edge the example lacks.
    trees = [
        MigrationTree(
            label,
            f"sample_app.modules.{label}",
            tmp_path / f"sample_app/modules/{label}/migrations",
        )
        for label in ("labels", "orders")
    ]
    tables = [
        {
            "module": "labels",
            "kind": "app",
            "model": "Price",
            "name": "item",
            "foreign_keys": [],
        },
        {
            "module": "orders",
            "kind": "app",
            "model": "Order",
            "name": "purchase",
            "foreign_keys": [
                {
                    "column": "label_id",
                    "references_table": "item",
                    "references_column": "id",
                }
            ],
        },
    ]
    monkeypatch.setattr(schema, "import_declared_models", lambda *a, **kw: trees)
    monkeypatch.setattr(schema, "build_schema_graph", lambda trees: {"tables": tables})
    monkeypatch.setattr(registry, "_HANDLERS", {})
    monkeypatch.setattr(sys, "path", sys.path.copy())
    yield tmp_path
    for name in list(sys.modules):
        if name == "sample_app" or name.startswith("sample_app."):
            del sys.modules[name]


def inspect(root, capsys, *args, status=0):
    with pytest.raises(SystemExit) as exit_info:
        main(
            [
                "inspect",
                *args,
                "--app-root",
                str(root),
                "--object",
                "sample_app.plane:plane",
            ]
        )
    text = capsys.readouterr().out
    assert exit_info.value.code == status, text
    return json.loads(text) if "--json" in args or "json" in args else text


def test_cut_in_both_directions_and_each_job_producer(project, capsys):
    report = inspect(project, capsys, "cut", "price", "--format", "json")
    assert report["inside"] == []
    edges = report["crossing"]
    assert [(e["kind"], e["from"]["module"], e["to"]["module"]) for e in edges] == [
        ("foreign_key", "orders", "price"),
        ("job", "orders", "price"),
        ("job", None, "price"),
        ("requires", "orders", "price"),
        ("schedule", "orders", "price"),
        ("subscription", "price", "orders"),
        ("subscription", "price", None),
    ]
    assert edges[0]["from"]["source"] == "sample_app/modules/orders/other.py:2"
    assert edges[0]["to"]["source"] == "sample_app/modules/labels/other.py:1"
    assert edges[4]["from"]["source"] == "sample_app/plane.py:19"
    assert edges[4]["to"]["source"] == "sample_app/modules/labels/work.py:1"
    text = inspect(project, capsys, "cut", "orders, price,orders")
    assert "Crossing (2)" in text and "Inside (5)" in text
    assert "outside modules (sample_app/outside.py:4)" in text
    assert "purchase.label_id -> item.id" in text


def test_files_markers_and_directory_are_distinct_from_the_spec_name(project, capsys):
    before = {p: p.stat().st_mtime_ns for p in project.rglob("*")}
    price = inspect(project, capsys, "module", "price", "--json")
    assert price["frontend"] == [] and price["regenerate"] == ["openapi.json"]
    assert price["migration"] == {"label": "labels", "history": []}
    assert price["tests"] == ["tests/labels/nested/test_prices.py"]
    assert price["translations"] == ["legacy.show"]
    assert price["declarations"]["permissions"] == {
        "orders.reprice": "sample_app/plane.py:10"
    }
    assert price["declarations"]["jobs"] == {"price.refresh": "sample_app/plane.py:11"}
    assert price["mounts"] == ["sample_app/main.py:5"]
    orders = inspect(project, capsys, "module", "orders", "--json")
    assert orders["mounts"] == []
    assert orders["tests"] == ["tests/test_orders.py", "tests/test_orders_api.py"]
    assert orders["declarations"]["permissions"] == {}
    assert orders["declarations"]["schedules"] == {
        "orders.daily": "sample_app/plane.py:19"
    }
    assert orders["translations"] == [
        "condition.heading",
        "legacy.caption",
        "legacy.count",
        "legacy.name",
        "legacy.reference",
        "orders.title",
        "ratio.asserted",
        "ratio.caption",
        "ratio.member",
        "uncataloged",
    ]
    assert [entry["marker"] for entry in orders["budgets"]] == [
        "arch-allow-an-example",
        "terp-allow-example",
    ]
    text = inspect(project, capsys, "module", "orders")
    assert "first  sample_app/modules/orders/migrations/versions/one.py" in text
    assert "frontend/escape-hatch-budget.json  terp-allow-example" in text
    assert "orders.daily  sample_app/plane.py:19" in text
    assert before == {p: p.stat().st_mtime_ns for p in project.rglob("*")}


@pytest.mark.parametrize("call_again", [False, True])
def test_mount_resolves_manifest_alias_at_each_factory_call(project, capsys, call_again):
    source = (
        "from sample_app.modules.labels.module import module as prices\n"
        "from sample_app.modules.orders import module as orders\n"
        "from terp.core import create_app as compose\n"
        "def build():\n"
        "    return compose([manifest])\n"
        "manifest = prices\n"
        "app = build()\n"
        "manifest = orders.module\n"
    )
    if call_again:
        source += "other_app = build()\n"
    source += 'raise AssertionError("Inspection must never start the app")\n'
    (project / "sample_app/main.py").write_text(source, encoding="utf-8")

    price = inspect(project, capsys, "module", "price", "--json")
    assert price["mounts"] == ["sample_app/main.py:5"]
    orders = inspect(project, capsys, "module", "orders", "--json")
    assert orders["mounts"] == (["sample_app/main.py:5"] if call_again else [])


def test_mount_uses_import_binding_at_each_direct_call(project, capsys):
    (project / "sample_app/main.py").write_text(
        "from terp.core import create_app as compose\n"
        "from sample_app.modules.labels.module import module as selected\n"
        "first = compose([selected])\n"
        "selected = selected\n"
        "from sample_app.modules.orders.module import module as selected\n"
        "second = compose([selected])\n"
        'raise AssertionError("Inspection must never start the app")\n',
        encoding="utf-8",
    )

    price = inspect(project, capsys, "module", "price", "--json")
    orders = inspect(project, capsys, "module", "orders", "--json")
    assert price["mounts"] == ["sample_app/main.py:3"]
    assert orders["mounts"] == ["sample_app/main.py:6"]


@pytest.mark.parametrize(
    "parameters, argument, expected",
    [
        ("manifest, /", "selected", ["sample_app/main.py:5"]),
        ("*, manifest", "manifest=selected", ["sample_app/main.py:5"]),
        ("manifest", "*choose(selected)", []),
    ],
)
def test_mount_factory_parameter_shadows_global_manifest(
    project, capsys, parameters, argument, expected
):
    (project / "sample_app/main.py").write_text(
        "from terp.core import create_app as compose\n"
        "from sample_app.modules.labels.module import module as manifest\n"
        "from sample_app.modules.orders.module import module as selected\n"
        f"def build({parameters}):\n"
        "    return compose([manifest])\n"
        "def choose(value):\n"
        "    return (value,)\n"
        f"app = build({argument})\n"
        'raise AssertionError("Inspection must never start the app")\n',
        encoding="utf-8",
    )

    price = inspect(project, capsys, "module", "price", "--json")
    orders = inspect(project, capsys, "module", "orders", "--json")
    assert price["mounts"] == []
    assert orders["mounts"] == expected


@pytest.mark.parametrize(
    "parameters, call, mounted",
    [
        ("manifest=selected", "app = build()\n", "price"),
        ("manifest=selected, /", "app = build()\n", "price"),
        ("*, manifest=selected", "app = build()\n", "price"),
        ("manifest=selected", "", "price"),
        ("manifest=selected", "app = build(selected)\n", "orders"),
        ("*, manifest=selected", "app = build(manifest=selected)\n", "orders"),
        ("manifest=selected", "app = build(*choose(selected))\n", None),
        ("*, manifest=selected", "app = build(**options(selected))\n", None),
    ],
)
def test_mount_factory_defaults_use_definition_bindings(
    project, capsys, parameters, call, mounted
):
    (project / "sample_app/main.py").write_text(
        "from terp.core import create_app as compose\n"
        "from sample_app.modules.labels.module import module as selected\n"
        "from sample_app.modules.orders.module import module as replacement\n"
        f"def build({parameters}):\n"
        "    return compose([manifest])\n"
        "selected = replacement\n"
        "def choose(value):\n"
        "    return (value,)\n"
        "def options(value):\n"
        '    return {"manifest": value}\n'
        f"{call}"
        'raise AssertionError("Inspection must never start the app")\n',
        encoding="utf-8",
    )

    for module in ("price", "orders"):
        report = inspect(project, capsys, "module", module, "--json")
        assert report["mounts"] == (["sample_app/main.py:5"] if module == mounted else [])


def test_translation_scan_handles_regex_after_else_and_division_after_member(project, capsys):
    (project / "frontend/src/modules/orders/page.tsx").write_text(
        "if (enabled) run();\n"
        r'else /\{id: "fake.else", message: "Example"\}/.test(input);' "\n"
        'const caption = {id: "else.caption", message: "Caption"};\n'
        'const ratio = stats.else / ({id: "else.ratio", message: "Ratio"}, 2) / scale;\n'
        "class Stats {\n"
        "    #else = 10;\n"
        "    ratio(scale) {\n"
        '        return this.#else / ({id: "private.ratio", message: "Ratio"}, 2) / scale;\n'
        "    }\n"
        "}\n",
        encoding="utf-8",
    )

    orders = inspect(project, capsys, "module", "orders", "--json")
    assert orders["translations"] == [
        "else.caption",
        "else.ratio",
        "orders.title",
        "private.ratio",
    ]


def test_schema_discovers_control_plane_as_the_app_package(tmp_path):
    from terp.cli.rule_examples import EXAMPLES

    module = tmp_path / "control_plane/modules/items"
    versions = module / "migrations/versions"
    versions.mkdir(parents=True)
    for package in (module.parent.parent, module.parent, module):
        (package / "__init__.py").touch()
    (module / "models.py").write_text(
        "from typing import ClassVar\n"
        "from terp.core import BaseTable, RowAccess\n"
        "\n"
        "class FootprintItem(BaseTable, table=True):\n"
        '    __tablename__ = "footprint_item"\n'
        '    row_access: ClassVar[RowAccess] = RowAccess.shared(reason="Fixture catalog entries are shared.")\n',
        encoding="utf-8",
    )
    (versions / "one.py").write_text(
        'revision = "first"\ndown_revision = None\n', encoding="utf-8"
    )
    examples = tmp_path / EXAMPLES
    examples.parent.mkdir(parents=True, exist_ok=True)
    examples.touch()
    done = run_python(
        tmp_path,
        "-c",
        "from unittest.mock import patch\n"
        "from terp.cli import main\n"
        'with patch("terp.cli.rule_examples.read_examples", return_value=[]):\n'
        "    main()\n",
        "inspect", "schema", "--app-root", str(tmp_path), "--format", "json",
    )
    assert done.returncode == 0, done.stderr
    report = json.loads(done.stdout)
    (item,) = [table for table in report["tables"] if table["name"] == "footprint_item"]
    assert (item["module"], item["kind"]) == ("items", "app")
    assert report["unimported_models"] == []


def test_unknown_module_capability_and_empty_selector_are_refused(project, capsys):
    for name in ("bogus", "orders,"):
        error = inspect(project, capsys, "cut", name, "--json", status=1)["error"]
        assert f"Unknown module {name.split(',')[-1]!r}" in error
        assert "Known modules: orders, price" in error
    text = inspect(project, capsys, "module", "access", status=1)
    assert "'access' is a capability" in text and "out of scope" in text


def test_two_manifests_with_the_same_name_are_ambiguous(project, capsys):
    (project / "sample_app/modules/labels/module.py").write_text(
        'from terp.core import ModuleSpec\nmodule = ModuleSpec(name="orders")\n',
        encoding="utf-8",
    )
    assert "Two app modules" in inspect(project, capsys, "module", "orders", status=1)


def test_registered_handlers_and_direct_enqueue_are_counted_once(project, capsys):
    module = project / "sample_app/modules/orders/module.py"
    with module.open("a", encoding="utf-8") as file:
        file.write("""\
from terp.capabilities.access import module as access
from terp.capabilities.eventbus import subscribe
from terp.core import enqueue
def passthrough(fn):
    return fn
@passthrough
@subscribe(UPDATE)
def handle(event):
    enqueue(None, job=REFRESH, payload={})
    queue.enqueue(event)
""")
    report = inspect(project, capsys, "cut", "price,orders", "--json")
    targets = {edge["kind"]: edge for edge in report["inside"]}
    assert len(report["inside"]) == 5
    assert [edge["to"] for edge in report["inside"] if edge["kind"] == "subscription"] == [
        {"module": "orders", "source": "sample_app/modules/orders/module.py:11"}
    ]
    assert targets["job"]["from"]["source"].endswith("orders/module.py:13")


def test_catalog_location_for_native_handler_and_missing_job(project, capsys):
    plane = project / "sample_app/plane.py"
    source = plane.read_text(encoding="utf-8")
    plane.write_text(
        source.replace("Payload, refresh)", "Payload, len)"), encoding="utf-8"
    )
    report = inspect(project, capsys, "cut", "price", "--json")
    job = next(edge for edge in report["crossing"] if edge["kind"] == "job")
    assert job["to"] == {"module": "price", "source": "sample_app/plane.py:11"}
    from sample_app import plane as catalog
    from terp.core import ControlPlane

    catalog.plane = ControlPlane()
    assert "Job 'price.refresh' is missing" in inspect(
        project, capsys, "cut", "price", status=1
    )


def test_callable_handler_and_alias_keep_original_locations(project, capsys):
    (project / "sample_app/modules/labels/work.py").write_text(
        "class Refresh:\n    def __call__(self, context, payload): pass\nrefresh = Refresh()\n",
        encoding="utf-8",
    )
    with (project / "sample_app/plane.py").open("a", encoding="utf-8") as file:
        file.write("ALIAS = REFRESH\n")
    report = inspect(project, capsys, "module", "price", "--json")
    job = next(edge for edge in report["edges"] if edge["kind"] == "job")
    assert job["to"]["source"].endswith("labels/work.py:2")
    assert report["declarations"]["jobs"]["price.refresh"] == "sample_app/plane.py:11"


def test_cut_uses_handler_module_for_a_job_declared_by_its_producer(project, capsys, monkeypatch):
    (project / "sample_app/helpers.py").write_text(
        "from functools import wraps\n"
        "def decorate(fn):\n"
        "    @wraps(fn)\n"
        "    def wrapper(*args, **kwargs):\n"
        "        return fn(*args, **kwargs)\n"
        "    return wrapper\n",
        encoding="utf-8",
    )
    work = project / "sample_app/modules/labels/work.py"
    work.write_text(
        "from sample_app.helpers import decorate\n\n\n@decorate\n"
        + work.read_text(encoding="utf-8"),
        encoding="utf-8",
    )
    declaration = "control_plane/modules/orders.py"
    path = project / declaration
    path.parent.mkdir(parents=True)
    (path.parent / "__init__.py").touch()
    (path.parent.parent / "__init__.py").touch()
    path.write_text(
        "from terp.core import BaseSchema, JobDefinition\n"
        "from sample_app.modules.labels.work import refresh\n"
        "class JobPayload(BaseSchema):\n"
        "    pass\n"
        'REFRESH = JobDefinition("price.refresh", JobPayload, refresh)\n',
        encoding="utf-8",
    )
    plane = project / "sample_app/plane.py"
    plane.write_text(
        plane.read_text(encoding="utf-8").replace(
            'REFRESH = JobDefinition("price.refresh", Payload, refresh)',
            "from control_plane.modules.orders import REFRESH",
        ),
        encoding="utf-8",
    )
    with (project / "sample_app/modules/orders/module.py").open("a", encoding="utf-8") as file:
        file.write("from terp.core import enqueue\ndef submit():\n    enqueue(None, job=REFRESH, payload={})\n")
    imports = ("control_plane", "control_plane.modules", "control_plane.modules.orders")
    for name in imports:
        monkeypatch.delitem(sys.modules, name, raising=False)
    try:
        orders = inspect(project, capsys, "module", "orders", "--json")
        assert orders["declarations"]["jobs"] == {"price.refresh": f"{declaration}:5"}
        expected = {
            "kind": "job",
            "name": "price.refresh",
            "from": {"module": "orders", "source": "sample_app/modules/orders/module.py:7"},
            "to": {"module": "price", "source": "sample_app/modules/labels/work.py:4"},
        }
        cut = inspect(project, capsys, "cut", "orders", "--json")
        assert [edge for edge in cut["crossing"] if edge["kind"] == "job"] == [expected]
        assert not any(edge["kind"] == "job" for edge in cut["inside"])
        handler_cut = inspect(project, capsys, "cut", "price", "--json")
        assert expected in handler_cut["crossing"]
    finally:
        for name in reversed(imports):
            sys.modules.pop(name, None)


def test_cut_uses_emitter_when_another_module_owns_the_event(project, capsys, monkeypatch):
    from terp.cli import schema
    from terp.core.migrations import MigrationTree

    module = project / "sample_app/modules/catalog/module.py"
    module.parent.mkdir(parents=True)
    module.write_text(
        'from terp.core import ModuleSpec\nmodule = ModuleSpec(name="catalog")\n',
        encoding="utf-8",
    )
    schema.import_declared_models().append(
        MigrationTree("catalog", "sample_app.modules.catalog", module.parent / "migrations")
    )
    declaration = "control_plane/modules/catalog.py"
    path = project / declaration
    path.parent.mkdir(parents=True)
    (path.parent / "__init__.py").touch()
    (path.parent.parent / "__init__.py").touch()
    path.write_text(
        "from terp.core import BaseSchema, EventDefinition\n"
        "class EventPayload(BaseSchema):\n"
        "    pass\n"
        'UPDATE = EventDefinition("price.changed", EventPayload)\n',
        encoding="utf-8",
    )
    plane = project / "sample_app/plane.py"
    plane.write_text(
        plane.read_text(encoding="utf-8").replace(
            'UPDATE = EventDefinition("price.changed", Payload)',
            "from control_plane.modules.catalog import UPDATE",
        ),
        encoding="utf-8",
    )
    imports = ("control_plane", "control_plane.modules", "control_plane.modules.catalog")
    for name in imports:
        monkeypatch.delitem(sys.modules, name, raising=False)
    try:
        cut = inspect(project, capsys, "cut", "price", "--json")
        assert {
            "kind": "subscription",
            "name": "price.changed",
            "from": {"module": "price", "source": "sample_app/modules/labels/module.py:10"},
            "to": {"module": "orders", "source": "sample_app/modules/orders/module.py:4"},
        } in cut["crossing"]
        catalog = inspect(project, capsys, "module", "catalog", "--json")
        assert catalog["declarations"]["events"] == {"price.changed": f"{declaration}:4"}
        assert inspect(project, capsys, "module", "price", "--json")["declarations"]["events"] == {}
    finally:
        for name in reversed(imports):
            sys.modules.pop(name, None)


def test_foreign_key_into_a_capability_and_unmapped_target(project, capsys):
    from terp.cli import schema

    tables = schema.build_schema_graph([])["tables"]
    tables[0].update(module="identity", kind="capability", model="User")
    report = inspect(project, capsys, "cut", "orders", "--json")
    edge = next(edge for edge in report["crossing"] if edge["kind"] == "foreign_key")
    assert edge["to"]["module"] == "identity"
    assert "identity" in edge["to"]["source"]
    tables.pop(0)
    assert "Cannot locate referenced table 'item'" in inspect(
        project, capsys, "cut", "orders", status=1
    )


@pytest.mark.parametrize(
    "kind,registry",
    [
        ("permission", "modules.orders"),
        ("operation", "modules.orders"),
        ("operation", "operations"),
    ],
)
def test_route_references_have_both_ends_without_other_edges(
    project, capsys, monkeypatch, kind, registry
):
    from terp.cli import schema

    monkeypatch.setattr(schema, "build_schema_graph", lambda trees: {"tables": []})
    directory = project / "control_plane/modules"
    directory.mkdir(parents=True)
    for name in list(sys.modules):
        if name == "control_plane" or name.startswith("control_plane."):
            monkeypatch.delitem(sys.modules, name)
    (directory.parent / "__init__.py").touch()
    (directory / "__init__.py").touch()
    file = "control_plane/" + registry.replace(".", "/") + ".py"
    (project / file).write_text(
        "from terp.core import EDITOR, OperationDefinition, Permission\n"
        'READ = Permission("orders.read", min_role=EDITOR)\n'
        'SHOW = OperationDefinition("orders.show", "Show orders")\n'
    )
    (project / "sample_app/plane.py").write_text(
        "from terp.core import ControlPlane, OperationCatalog, PermissionModel\n"
        f"from control_plane.{registry} import READ, SHOW\n"
        "plane = ControlPlane(operations=OperationCatalog((SHOW,)), "
        "permissions=PermissionModel(permissions=(READ,)))\n"
    )
    (project / "sample_app/modules/orders/module.py").write_text(
        'from terp.core import ModuleSpec\nmodule = ModuleSpec(name="orders")\n'
    )
    reference, name, line = (
        (
            '@router.get("/", dependencies=[Depends(require_permission(READ))])',
            "orders.read",
            2,
        )
        if kind == "permission"
        else ('@router.get("/")\n@operation(SHOW)', "orders.show", 3)
    )
    (project / "sample_app/modules/labels/module.py").write_text(
        "from fastapi import APIRouter, Depends\n"
        "from terp.core import ModuleSpec, operation, Policy\n"
        "from terp.capabilities.access import require_permission\n"
        f"from control_plane.{registry} import READ, SHOW\n"
        "router = APIRouter()\n"
        f"{reference}\n"
        "def read(): return []\n"
        'module = ModuleSpec(name="price", router=router, policy=Policy.default())\n'
    )
    expected = {
        "kind": kind,
        "name": name,
        "from": {"module": "price", "source": "sample_app/modules/labels/module.py:6"},
        "to": {"module": "orders", "source": f"{file}:{line}"},
    }
    try:
        for module in ("price", "orders"):
            report = inspect(project, capsys, "module", module, "--json")
            assert report["edges"] == [expected]
            assert (name in report["declarations"][kind + "s"]) == (module == "orders")
            assert inspect(project, capsys, "cut", module, "--json")["crossing"] == [
                expected
            ]
        both = inspect(project, capsys, "cut", "price,orders", "--json")
        assert both["inside"] == [expected] and not both["crossing"]
    finally:
        for key in list(sys.modules):
            if key == "control_plane" or key.startswith("control_plane."):
                del sys.modules[key]


def test_mount_preserves_source_locations_through_variadic_factory(project, capsys):
    (project / "sample_app/main.py").write_text(
        "from terp.core import create_app\n"
        "from sample_app.modules.labels.module import module as price\n"
        "from sample_app.modules.orders.module import module as orders\n"
        "def build(*specs):\n"
        "    return create_app(list(specs))\n"
        "base = [price]\n"
        "app = build(*base,\n"
        "            orders)\n"
        "raise AssertionError('Do not start the app')\n"
    )
    for name, line in (("price", 6), ("orders", 8)):
        assert inspect(project, capsys, "module", name, "--json")["mounts"] == [
            f"sample_app/main.py:{line}"
        ]
