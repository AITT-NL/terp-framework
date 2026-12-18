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
    from types import SimpleNamespace
    __table__ = SimpleNamespace(name="purchase")
""",
    )
    write(
        "sample_app/modules/labels/other.py",
        "class Price:\n"
        "    from types import SimpleNamespace\n"
        '    __table__ = SimpleNamespace(name="item")\n',
    )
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
const summary = <Trans id={"legacy.summary"} />;
const nested = <Trans {...{render: <Trans id="nested-inner" />}} id={"nested-outer"} />;
const dynamic = <Trans id={"legacy.dynamic" + suffix} />;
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
    def import_models(*args, **kwargs):
        from importlib import import_module

        for tree in trees[:2]:
            import_module(f"{tree.import_path}.other")
        return trees

    monkeypatch.setattr(schema, "import_declared_models", import_models)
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


def test_aliased_manifests_locate_both_ends_of_dependencies(project, capsys):
    publisher = "sample_app/modules/labels/module.py"
    subscriber = "sample_app/modules/orders/module.py"
    for path, name in ((publisher, "price"), (subscriber, "orders")):
        manifest = project / path
        manifest.write_text(
            manifest.read_text(encoding="utf-8")
            .replace("import ModuleSpec,", "import ModuleSpec as Spec,")
            .replace(
                f'module = ModuleSpec(name="{name}",',
                f'NAME = "{name}"\nmodule = Spec(name=NAME,',
            )
            + 'NAME = "unused"\n',
            encoding="utf-8",
        )

    expected = [
        {
            "kind": "requires",
            "name": "price",
            "from": {"module": "orders", "source": f"{subscriber}:4"},
            "to": {"module": "price", "source": f"{publisher}:10"},
        },
        {
            "kind": "subscription",
            "name": "price.changed",
            "from": {"module": "price", "source": f"{publisher}:11"},
            "to": {"module": "orders", "source": f"{subscriber}:5"},
        },
    ]
    module = inspect(project, capsys, "module", "orders", "--json")
    cut = inspect(project, capsys, "cut", "orders", "--json")
    for edges in (module["edges"], cut["crossing"]):
        assert [edge for edge in edges if edge["kind"] in {"requires", "subscription"}] == expected


@pytest.mark.parametrize("directory", ["price", "labels"])
def test_renamed_module_finds_frontend_files_and_outputs(project, capsys, directory):
    frontend = Path("frontend/src/modules") / directory
    (project / frontend).mkdir()
    (project / frontend / "page.tsx").write_text(
        'export const page = <Trans id="legacy.price.page" />;\n', encoding="utf-8"
    )
    (project / frontend / "style.module.css").touch()
    if directory == "price":
        legacy = project / "frontend/src/modules/labels"
        legacy.mkdir()
        (legacy / "old.css").touch()

    price = inspect(project, capsys, "module", "price", "--json")
    assert price["frontend"] == [
        (frontend / "page.tsx").as_posix(),
        (frontend / "style.module.css").as_posix(),
    ]
    assert price["translations"] == ["legacy.price.page", "legacy.show"]
    assert price["regenerate"] == ["openapi.json", "frontend/src/routes.gen.d.ts"]
    assert price["migration"]["label"] == "labels"
    assert price["tests"] == ["tests/labels/nested/test_prices.py"]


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
        "legacy.summary",
        "nested-inner",
        "nested-outer",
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


@pytest.mark.parametrize(
    "setup, extension, argument, orders_mounts",
    [
        ("[price]", "modules.append(orders)", "alias", ["sample_app/main.py:6"]),
        ("[price]", "alias.extend((orders,))", "modules", ["sample_app/main.py:6"]),
        ("[price]", "alias.extend(unknown())", "modules", []),
        ("[price]", "modules += [orders]", "alias", ["sample_app/main.py:6"]),
        ("(price,)", "modules += (orders,)", "modules", ["sample_app/main.py:6"]),
        ("(price,)", "modules += (orders,)", "alias", []),
        ("(price,)", "modules *= 0", "alias", []),
    ],
)
def test_mount_tracks_unconditional_sequence_extension(
    project, capsys, setup, extension, argument, orders_mounts
):
    (project / "sample_app/main.py").write_text(
        "from terp.core import create_app\n"
        "from sample_app.modules.labels.module import module as price\n"
        "from sample_app.modules.orders.module import module as orders\n"
        f"modules = {setup}\n"
        "alias = modules\n"
        f"{extension}\n"
        f"app = create_app({argument})\n"
        'raise AssertionError("Inspection must never start the app")\n',
        encoding="utf-8",
    )

    price = inspect(project, capsys, "module", "price", "--json")
    orders = inspect(project, capsys, "module", "orders", "--json")
    assert price["mounts"] == ["sample_app/main.py:4"]
    assert orders["mounts"] == orders_mounts
    assert "sample_app.main" not in sys.modules


@pytest.mark.parametrize(
    "base, addition, expected",
    [
        ("[price]", "[orders]", (4, 7)),
        ("(price,)", "(orders,)", (4, 7)),
        ("[price]", "choose(orders)", (None, None)),
    ],
)
def test_mount_tracks_literal_sequence_concatenation(project, capsys, base, addition, expected):
    (project / "sample_app/main.py").write_text(
        "from terp.core import create_app\n"
        "from sample_app.modules.labels.module import module as price\n"
        "from sample_app.modules.orders.module import module as orders\n"
        f"base = {base}\n"
        "def choose(spec): return [spec]\n"
        "app = create_app(base +\n"
        f"                 {addition})\n"
        'raise AssertionError("Inspection must never start the app")\n',
        encoding="utf-8",
    )

    for name, line in zip(("price", "orders"), expected, strict=True):
        report = inspect(project, capsys, "module", name, "--json")
        assert report["mounts"] == ([f"sample_app/main.py:{line}"] if line else [])
    assert "sample_app.main" not in sys.modules


def test_mount_follows_only_called_nested_factories(project, capsys):
    (project / "sample_app/main.py").write_text(
        "from terp.core import create_app as compose\n"
        "from sample_app.modules.labels.module import module as price\n"
        "from sample_app.modules.orders.module import module as orders\n"
        "def build():\n"
        "    def unused():\n"
        "        return compose([orders])\n"
        "    def mount():\n"
        "        return compose([selected])\n"
        "    selected = price\n"
        "    return mount()\n"
        "app = build()\n"
        'raise AssertionError("Inspection must never start the app")\n',
        encoding="utf-8",
    )

    price = inspect(project, capsys, "module", "price", "--json")
    orders = inspect(project, capsys, "module", "orders", "--json")
    assert price["mounts"] == ["sample_app/main.py:8"]
    assert orders["mounts"] == []
    assert "sample_app.main" not in sys.modules


def test_class_bindings_do_not_change_top_level_mounts(project, capsys):
    (project / "sample_app/main.py").write_text(
        "from terp.core import create_app\n"
        "from sample_app.modules.labels.module import module as selected\n"
        "class Config:\n"
        "    from sample_app.modules.orders.module import module as selected\n"
        "    modules = [selected]\n"
        "    inner = create_app(modules)\n"
        "app = create_app([selected])\n"
        'raise AssertionError("Inspection must never start the app")\n',
        encoding="utf-8",
    )
    price = inspect(project, capsys, "module", "price", "--json")
    orders = inspect(project, capsys, "module", "orders", "--json")
    assert price["mounts"] == ["sample_app/main.py:7"]
    assert orders["mounts"] == ["sample_app/main.py:5"]
    assert "sample_app.main" not in sys.modules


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
    "call, reassignment",
    [
        ("compose([price])", "compose = helper"),
        ("compose([price])", "compose, = (helper,)"),
        ("compose([price])", "(compose := helper)"),
        ("compose([price], principal_provider=(compose := helper))", ""),
        (
            "compose([price], principal_provider=((price := orders), (compose := helper))[1])",
            "",
        ),
    ],
)
def test_mount_uses_callable_binding_after_reassignment(project, capsys, call, reassignment):
    (project / "sample_app/main.py").write_text(
        "from builtins import len as helper\n"
        "from terp.core import create_app as compose\n"
        "from sample_app.modules.labels.module import module as price\n"
        "from sample_app.modules.orders.module import module as orders\n"
        "compose = compose\n"
        f"app = {call}\n"
        f"{reassignment}\n"
        "size = compose([orders])\n"
        'raise AssertionError("Inspection must never start the app")\n',
        encoding="utf-8",
    )

    price = inspect(project, capsys, "module", "price", "--json")
    orders = inspect(project, capsys, "module", "orders", "--json")
    assert price["mounts"] == ["sample_app/main.py:6"]
    assert orders["mounts"] == []
    assert "sample_app.main" not in sys.modules


@pytest.mark.parametrize(
    "argument, expected",
    [
        ("modules := [price]", ["sample_app/main.py:6"]),
        ("specs=(modules := [price])", ["sample_app/main.py:6"]),
        ("*([price],)", ["sample_app/main.py:6"]),
        ("*(), [price]", ["sample_app/main.py:6"]),
        ("*choose(), *([price],)", []),
        ("list(choose())", []),
        ("tuple(*([price],))", ["sample_app/main.py:6"]),
    ],
)
def test_mount_resolves_direct_call_arguments(project, capsys, argument, expected):
    (project / "sample_app/main.py").write_text(
        "from terp.core import create_app as compose\n"
        "from sample_app.modules.labels.module import module as price\n"
        "def provider(): pass\n"
        "def choose(): return ()\n"
        "app = compose(\n"
        f"    {argument},\n"
        "    principal_provider=provider,\n"
        ")\n"
        'raise AssertionError("Inspection must never start the app")\n',
        encoding="utf-8",
    )

    report = inspect(project, capsys, "module", "price", "--json")
    assert report["mounts"] == expected
    assert "sample_app.main" not in sys.modules


@pytest.mark.parametrize(
    "start, finish",
    [("[", "]"), ("tuple([", "])"), ("[*(", ")]"), ("(specs := [", "])")],
)
@pytest.mark.parametrize("first", ["(selected := price)", "selected"])
def test_mount_captures_each_element_before_later_rebinding(
    project, capsys, start, finish, first
):
    (project / "sample_app/main.py").write_text(
        "from terp.core import create_app as compose\n"
        "from sample_app.modules.labels.module import module as price\n"
        "from sample_app.modules.orders.module import module as orders\n"
        "selected = price\n"
        f"app = compose({start}\n"
        f"    {first},\n"
        "    (selected := orders),\n"
        f"{finish}, principal_provider=provider)\n"
        'raise AssertionError("Inspection must never start the app")\n',
        encoding="utf-8",
    )
    for name, line in [("price", 6), ("orders", 7)]:
        report = inspect(project, capsys, "module", name, "--json")
        assert report["mounts"] == [f"sample_app/main.py:{line}"]
    assert "sample_app.main" not in sys.modules


@pytest.mark.parametrize("keep_alias", [False, True])
@pytest.mark.parametrize(
    "replacement, orders_mounts",
    [
        (
            "def build():\n    return compose([orders])\napp = build()\n",
            ["sample_app/main.py:8"],
        ),
        ("class build(object):\n    pass\n", []),
    ],
)
def test_mount_fallback_uses_final_factory_bindings(
    project, capsys, keep_alias, replacement, orders_mounts
):
    alias = "saved = build" if keep_alias else ""
    (project / "sample_app/main.py").write_text(
        "from terp.core import create_app as compose\n"
        "from sample_app.modules.labels.module import module as price\n"
        "from sample_app.modules.orders.module import module as orders\n"
        "def build():\n"
        "    return compose([price])\n"
        f"{alias}\n"
        f"{replacement}"
        'raise AssertionError("Inspection must never start the app")\n',
        encoding="utf-8",
    )

    price = inspect(project, capsys, "module", "price", "--json")
    orders = inspect(project, capsys, "module", "orders", "--json")
    assert price["mounts"] == (["sample_app/main.py:5"] if keep_alias else [])
    assert orders["mounts"] == orders_mounts
    assert "sample_app.main" not in sys.modules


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


def test_translation_scan_handles_await_regex_and_division(project, capsys):
    (project / "frontend/src/modules/orders/page.tsx").write_text(
        "async function ratios() {\n"
        r'    await /\{id: "fake.await", message: "Example"\}/;' "\n"
        r'    const check = await /\{id: "fake.await.instance", message: "Example"\}/ instanceof RegExp;' "\n"
        '    const ratio = await total() / ({id: "ratio.await", message: "Ratio"}.id.length) / 2;\n'
        '    return stats.await / ({id: "ratio.member", message: "Ratio"}.id.length) / 2;\n'
        "}\n"
        "async function subtract() {\n"
        r'    return await /\{id: "fake.await.subtract", message: "Example"\}/ - 2;' "\n"
        "}\n",
        encoding="utf-8",
    )

    orders = inspect(project, capsys, "module", "orders", "--json")
    assert orders["translations"] == ["orders.title", "ratio.await", "ratio.member"]

    (project / "frontend/src/modules/orders/script.js").write_text(
        "function ratio(await) {\n"
        "    async function check() {\n"
        r'        const pattern = await /\{id: "fake.await.nested", message: "Example"\}/;' "\n"
        r'        const grouped = (await /\{id: "fake.await.grouped", message: "Example"\}/);' "\n"
        "    }\n"
        r'    const checkArrow = async () => await /\{id: "fake.await.arrow", message: "Example"\}/;' "\n"
        '    const ratio = await / ({id: "ratio.initializer", message: "Ratio"}.id.length) / -2;\n'
        '    const result = ((await / ({id: "ratio.grouped", message: "Ratio"}.id.length) / -2));\n'
        '    return await / ({id: "ratio.caption", message: "Ratio"}.id.length) / 2;\n'
        "}\n"
        "function negativeRatio(await) {\n"
        '    return await / ({id: "ratio.negative", message: "Ratio"}.id.length) / -2;\n'
        "}\n"
        "const arrowRatio = (await) => {\n"
        '    return await / ({id: "ratio.arrow", message: "Ratio"}.id.length) / -2;\n'
        "};\n"
        "const singleRatio = await => {\n"
        '    return await / ({id: "ratio.single", message: "Ratio"}.id.length) / -2;\n'
        "};\n"
        "const checkSingleArrow = async /* comment */ value => {\n"
        r'    return await /\{id: "fake.await.single.arrow", message: "Example"\}/ - 2;' "\n"
        "};\n"
        "const checkBlockArrow = async () => {\n"
        r'    return await /\{id: "fake.await.block.arrow", message: "Example"\}/ - 2;' "\n"
        "};\n"
        "const expressionRatio = function (await) {\n"
        "    const check = async function () {\n"
        r'        return await /\{id: "fake.await.expression", message: "Example"\}/ - 2;' "\n"
        "    };\n"
        '    return await / ({id: "ratio.expression", message: "Ratio"}.id.length) / -2;\n'
        "};\n",
        encoding="utf-8",
    )
    orders = inspect(project, capsys, "module", "orders", "--json")
    assert orders["translations"] == [
        "orders.title",
        "ratio.arrow",
        "ratio.await",
        "ratio.caption",
        "ratio.expression",
        "ratio.grouped",
        "ratio.initializer",
        "ratio.member",
        "ratio.negative",
        "ratio.single",
    ]


def test_translation_scan_distinguishes_jsx_text_from_javascript(project, capsys):
    (project / "frontend/src/modules/orders/page.tsx").write_text(
        "const page = <>\n"
        '  <span>https://example.invalid</span><Trans id="jsx.adjacent" />\n'
        '  <Panel<Item>><span>https://example.invalid</span><Trans id="jsx.generic" /></Panel>\n'
        '  <Panel<{id: "type.only", message: "Type"}>\n'
        '    caption={{id: "jsx.generic.prop", message: "Caption"}} />\n'
        '  <Panel<Map<string, {render: (item: Item) => ">"; id: "fake.type"; message: "Example"}>>>\n'
        '    <span>https://example.invalid</span><Trans id="jsx.generic.nested" />\n'
        '  </Panel>\n'
        '  <span>/* text */ // text <Trans id={"jsx.nested"}>Caption</Trans></span>\n'
        '  <Panel caption={format({id: "jsx.attribute", message: "Caption"})}>\n'
        '    {/* <Trans id="fake.comment" /> */}\n'
        '    {format({id: "jsx.expression", message: "Caption"})}\n'
        r'    {/\{id: "fake.jsx.regex", message: "Example"\}/.test(input) ? null : '
        '<Trans id="jsx.conditional" />}\n'
        "  </Panel>\n"
        "</>;\n"
        'const after = {id: "jsx.after", message: "After"};\n'
        'const standalone = <Panel<Item /* type argument */> caption={<Trans id="jsx.generic.attribute" />} />;\n'
        'const templateType = <Panel<`<${string}`>>\n'
        '  <span>https://example.invalid</span><Trans id="jsx.generic.template" />\n'
        '  <Trans id="jsx.generic.template.following" />\n'
        '</Panel>;\n'
        'const nestedTemplateType = <Panel<`<${`<${string /* type argument */}`}`>>\n'
        '  <span>https://example.invalid</span><Trans id="jsx.generic.template.nested" />\n'
        '</Panel>;\n'
        'const unfinished = <Panel<Item\n',
        encoding="utf-8",
    )
    (project / "frontend/src/modules/orders/type-assertion.ts").write_text(
        'const value = <number>input / ({id: "typescript.ratio", message: "Ratio"}.id.length) / 2;\n',
        encoding="utf-8",
    )

    orders = inspect(project, capsys, "module", "orders", "--json")
    assert orders["translations"] == [
        "jsx.adjacent",
        "jsx.after",
        "jsx.attribute",
        "jsx.conditional",
        "jsx.expression",
        "jsx.generic",
        "jsx.generic.attribute",
        "jsx.generic.nested",
        "jsx.generic.prop",
        "jsx.generic.template",
        "jsx.generic.template.following",
        "jsx.generic.template.nested",
        "jsx.nested",
        "orders.title",
        "typescript.ratio",
    ]


def test_translation_scan_excludes_type_declarations(project, capsys):
    (project / "frontend/src/modules/orders/page.tsx").write_text(
        'type Caption = { id: "legacy.fake.reference" };\n'
        'export type Generic<T extends { id: "legacy.fake.reference" }> =\n'
        '    { nested: T }\n'
        '    | { id: "type.only", message: "Example" }\n'
        'export interface Label { id: "legacy.fake.reference" } '
        'const reference = { id: "legacy.reference" };\n'
        'const caption = { id: "runtime.caption", message: "Caption" };\n',
        encoding="utf-8",
    )

    report = inspect(project, capsys, "module", "orders", "--json")
    assert report["translations"] == ["legacy.reference", "orders.title", "runtime.caption"]


def test_translation_scan_preserves_runtime_ids_after_inline_type_import(project, capsys):
    (project / "frontend/src/modules/orders/page.tsx").write_text(
        'import { type Caption } from "./types";\n'
        'const reference = { id: "legacy.reference" };\n'
        'const caption: Caption = { id: "runtime.caption", message: "Caption" };\n',
        encoding="utf-8",
    )

    report = inspect(project, capsys, "module", "orders", "--json")
    assert report["translations"] == ["legacy.reference", "orders.title", "runtime.caption"]


def test_translation_scan_excludes_variable_annotation_ids(project, capsys):
    (project / "frontend/src/modules/orders/page.tsx").write_text(
        'export const caption: { id: "legacy.fake.reference" } | undefined =\n'
        '    { id: "legacy.reference" };\n'
        'const heading: Readonly<{ id: string; message: string }> =\n'
        '    { id: "runtime.caption", message: "Caption" };\n',
        encoding="utf-8",
    )

    report = inspect(project, capsys, "module", "orders", "--json")
    assert report["translations"] == ["legacy.reference", "orders.title", "runtime.caption"]


@pytest.mark.parametrize(
    "source",
    [
        'const seed = [0, 1], later: { id: "legacy.fake.reference" } | { id: string } = '
        '{ id: "legacy.reference" };\n',
        'const { entry }: { entry: { id: string }; extra?: { id: "legacy.fake.reference" } } = '
        '{ entry: { id: "legacy.reference" } };\n',
        'const [entry]: [{ id: string }, { id: "legacy.fake.reference" }?] = '
        '[{ id: "legacy.reference" }];\n',
    ],
    ids=["later-declarator", "object-binding", "array-binding"],
)
def test_translation_scan_excludes_annotations_after_variable_bindings(project, capsys, source):
    (project / "frontend/src/modules/orders/page.tsx").write_text(
        source + 'const caption = { id: "runtime.caption", message: "Caption" };\n',
        encoding="utf-8",
    )

    report = inspect(project, capsys, "module", "orders", "--json")
    assert report["translations"] == ["legacy.reference", "orders.title", "runtime.caption"]


@pytest.mark.parametrize(
    "source",
    [
        'const caption = { id: "legacy.reference", message: "Caption" } satisfies '
        '{ id: "legacy.fake.reference" | "legacy.reference" }\n'
        'const next = { id: "runtime.caption", message: "Next" };\n',
        'const captions = [{ id: "legacy.reference" } satisfies\n'
        '    Readonly<{ id: "legacy.fake.reference" | "legacy.reference" }>, '
        '{ id: "runtime.caption", message: "Next" }];\n',
        'const caption = enabled ? { id: "legacy.reference" } satisfies '
        'T extends string ? { id: "legacy.fake.reference" } : { id: string } '
        ': { id: "runtime.caption", message: "Next" };\n',
        'const caption = { id: "legacy.reference" } satisfies { id: "legacy.fake.reference" } '
        '|| format({ id: "runtime.caption", message: "Next" });\n',
        'const caption = { id: "legacy.reference", message: "Caption" } as '
        '{ id: "legacy.fake.reference" | "legacy.reference" }\n'
        'const next = { id: "runtime.caption", message: "Next" };\n',
        'const captions = [{ id: "legacy.reference" } as\n'
        '    Readonly<{ id: "legacy.fake.reference" | "legacy.reference" }>, '
        '{ id: "runtime.caption", message: "Next" }];\n',
        'const caption = { id: "legacy.reference" };\n'
        'const next = <Trans as id="runtime.caption" />;\n',
        'const reference = { id: "legacy.reference" };\n'
        'const remaining = total as number - '
        'format({ id: "runtime.caption", message: "Caption" }).length;\n'
        'const typed = value as -1 | -2 | { id: "legacy.fake.reference" };\n',
    ],
)
def test_translation_scan_excludes_type_operands(project, capsys, source):
    (project / "frontend/src/modules/orders/page.tsx").write_text(source, encoding="utf-8")

    report = inspect(project, capsys, "module", "orders", "--json")
    assert report["translations"] == ["legacy.reference", "orders.title", "runtime.caption"]


def test_translation_scan_resumes_at_comparison_after_type_assertion(project, capsys):
    (project / "frontend/src/modules/orders/page.tsx").write_text(
        'const matched = 1 as number < { id: "runtime.comparison", message: "Comparison" }.id.length;\n',
        encoding="utf-8",
    )

    report = inspect(project, capsys, "module", "orders", "--json")
    assert report["translations"] == ["orders.title", "runtime.comparison"]


@pytest.mark.parametrize(
    "source, has_default",
    [
        (
            'function label(value: { id: "legacy.fake.reference" } | { id: string } =\n'
            '    { id: "runtime.default", message: "Default" }) {\n'
            '    return { id: "runtime.label", message: value.id };\n'
            '}\n',
            True,
        ),
        (
            'function label(value?: { id: "legacy.fake.reference" }) {\n'
            '    return { id: "runtime.label", message: value?.id ?? "Label" };\n'
            '}\n',
            False,
        ),
        (
            'const label = (value: { id: "legacy.fake.reference" } | { id: string } =\n'
            '    { id: "runtime.default", message: "Default" }) =>\n'
            '    ({ id: "runtime.label", message: value.id });\n',
            True,
        ),
        (
            'class Labels {\n'
            '    label(value: { id: "legacy.fake.reference" } | { id: string } =\n'
            '        { id: "runtime.default", message: "Default" }) {\n'
            '        return { id: "runtime.label", message: value.id };\n'
            '    }\n'
            '}\n',
            True,
        ),
        (
            'const labels = {\n'
            '    label(prefix: string, value?: { id: "legacy.fake.reference" }) {\n'
            '        return { id: "runtime.label", message: prefix + (value?.id ?? "") };\n'
            '    },\n'
            '};\n',
            False,
        ),
        (
            'function label(id: "legacy.fake.reference") {\n'
            '    return { id: "runtime.label", message: id };\n'
            '}\n',
            False,
        ),
        (
            'function label(...values: { id: "legacy.fake.reference" }[]) {\n'
            '    return { id: "runtime.label", message: values.length };\n'
            '}\n',
            False,
        ),
        (
            'function label(): { id: "legacy.fake.reference" } {\n'
            '    format({ id: "runtime.label", message: "runtime" });\n'
            '    throw new Error();\n'
            '}\n',
            False,
        ),
        (
            'const label = <T extends { id: "legacy.fake.reference" },>(value: T) => '
            '({ id: "runtime.label", message: value.id });\n',
            False,
        ),
    ],
    ids=["function", "optional", "arrow", "class-method", "object-method", "literal-id", "rest", "return", "generic"],
)
def test_translation_scan_excludes_function_parameter_annotation_ids(project, capsys, source, has_default):
    (project / "frontend/src/modules/orders/page.tsx").write_text(
        source + 'format(true ? { id: "runtime.call", message: "Call" } : null);\n',
        encoding="utf-8",
    )

    report = inspect(project, capsys, "module", "orders", "--json")
    defaults = ["runtime.default"] if has_default else []
    assert report["translations"] == ["orders.title", "runtime.call", *defaults, "runtime.label"]


def test_translation_scan_reads_only_expressions_in_templates(project, capsys):
    (project / "frontend/src/modules/orders/page.tsx").write_text(
        'export const caption = `literal {id: "fake.template", message: "Example"} '
        r'\${{id: "fake.escaped", message: "Example"}} '
        '${format({id: "template.caption", message: "Caption"})} '
        '${`nested {id: "fake.nested", message: "Example"} '
        r'${/\{id: "fake.interpolation", message: "Example"\}/.test(input) '
        '? "" : format({id: "template.nested", message: "Nested"})}`}`;\n',
        encoding="utf-8",
    )

    orders = inspect(project, capsys, "module", "orders", "--json")
    assert orders["translations"] == ["orders.title", "template.caption", "template.nested"]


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
from terp.core import enqueue as submit
def passthrough(fn):
    return fn
@passthrough
@subscribe(UPDATE)
def handle(event):
    submit(None, job=REFRESH, payload={})
    queue.enqueue(job=REFRESH)
class LocalQueue:
    def enqueue(self, *, job): pass
queue = LocalQueue()
""")
    report = inspect(project, capsys, "cut", "price,orders", "--json")
    assert len(report["inside"]) == 5
    assert [edge["to"] for edge in report["inside"] if edge["kind"] == "subscription"] == [
        {"module": "orders", "source": "sample_app/modules/orders/module.py:11"}
    ]
    assert [edge["from"] for edge in report["inside"] if edge["kind"] == "job"] == [
        {"module": "orders", "source": "sample_app/modules/orders/module.py:13"}
    ]


@pytest.mark.parametrize("second_handler", [False, True])
@pytest.mark.parametrize("replacement", ["", "def first(event): pass\n", "class first: pass\n"])
def test_direct_subscriptions_use_registration_sites(project, capsys, second_handler, replacement):
    path = "sample_app/modules/orders/module.py"
    with (project / path).open("a", encoding="utf-8") as file:
        file.write(
            "from terp.capabilities.eventbus import subscribe as listen\n"
            "def first(event): pass\n"
            "def second(event): pass\n"
            "listen(UPDATE)(first)\n"
        )
        if second_handler:
            file.write("listen(UPDATE)(second)\n")
        file.write(replacement)

    expected = [
        {
            "kind": "subscription",
            "name": "price.changed",
            "from": {"module": "price", "source": "sample_app/modules/labels/module.py:10"},
            "to": {"module": "orders", "source": f"{path}:{line}"},
        }
        for line in ((8, 9) if second_handler else (8,))
    ]
    module = inspect(project, capsys, "module", "orders", "--json")
    cut = inspect(project, capsys, "cut", "price,orders", "--json")
    for edges in (module["edges"], cut["inside"]):
        assert [edge for edge in edges if edge["kind"] == "subscription"] == expected


@pytest.mark.parametrize("register_second_event", [False, True])
def test_rebound_direct_subscription_uses_the_imported_handlers_registration_site(
    project, capsys, register_second_event
):
    with (project / "sample_app/modules/labels/work.py").open("a", encoding="utf-8") as file:
        file.write("\ndef handle(event): pass\n")
    plane = project / "sample_app/plane.py"
    plane.write_text(
        plane.read_text(encoding="utf-8")
        .replace(
            "PERMIT = Permission",
            'RESTOCK = EventDefinition("price.restocked", Payload)\nPERMIT = Permission',
        )
        .replace("EventCatalog((UPDATE,))", "EventCatalog((UPDATE, RESTOCK))")
        + "\nfrom sample_app.modules.labels.work import handle\n",
        encoding="utf-8",
    )
    (project / "sample_app/outside.py").write_text("", encoding="utf-8")
    registration = "sample_app/modules/orders/module.py"
    with (project / registration).open("a", encoding="utf-8") as file:
        file.write(
            "from terp.capabilities.eventbus import subscribe\n"
            "from sample_app.plane import handle\n"
            "def choose_event(): return UPDATE\n"
            "selected = None\n"
            "selected = choose_event()\n"
            "subscribe(selected)(handle)\n"
            "selected = None\n"
        )
        if register_second_event:
            file.write("from sample_app.plane import RESTOCK\nsubscribe(RESTOCK)(handle)\n")

    expected = [{
        "kind": "subscription",
        "name": "price.changed",
        "from": {"module": "price", "source": "sample_app/modules/labels/module.py:10"},
        "to": {"module": "orders", "source": f"{registration}:10"},
    }]
    if register_second_event:
        expected.append({
            "kind": "subscription",
            "name": "price.restocked",
            "from": {"module": "price", "source": "sample_app/plane.py:10"},
            "to": {"module": "orders", "source": f"{registration}:13"},
        })
    module = inspect(project, capsys, "module", "price", "--json")
    cut = inspect(project, capsys, "cut", "price", "--json")
    for edges in (module["edges"], cut["crossing"]):
        assert [edge for edge in edges if edge["kind"] == "subscription"] == expected
    assert cut["inside"] == []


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


def test_cut_locates_a_partial_handler_for_an_unprefixed_shared_job(project, capsys):
    handler = "sample_app/modules/labels/work.py"
    with (project / handler).open("a", encoding="utf-8") as file:
        file.write(
            "\ndef recount(context, payload, *, batch_size):\n"
            '    raise AssertionError("Inspection must never run the job")\n'
        )
    plane = project / "sample_app/plane.py"
    source = plane.read_text(encoding="utf-8")
    plane.write_text(
        "from functools import partial\n"
        + source.replace("import refresh\n", "import recount, refresh\n")
        .replace(
            "plane = ControlPlane(",
            'RECOUNT = JobDefinition("recount", Payload, partial(recount, batch_size=10))\n'
            "plane = ControlPlane(",
        )
        .replace("JobCatalog((REFRESH,))", "JobCatalog((REFRESH, RECOUNT))"),
        encoding="utf-8",
    )
    producer = "sample_app/modules/orders/submit.py"
    (project / producer).write_text(
        "from sample_app.plane import RECOUNT\n"
        "from terp.core import enqueue\n"
        "async def submit(context):\n"
        "    await enqueue(context, job=RECOUNT, payload={})\n",
        encoding="utf-8",
    )

    report = inspect(project, capsys, "cut", "price", "--json")
    assert [edge for edge in report["crossing"] if edge["name"] == "recount"] == [
        {
            "kind": "job",
            "name": "recount",
            "from": {"module": "orders", "source": f"{producer}:4"},
            "to": {"module": "price", "source": f"{handler}:4"},
        },
    ]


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


@pytest.mark.parametrize("has_emitter", [True, False])
def test_cut_uses_emitter_or_event_catalog_location(project, capsys, monkeypatch, has_emitter):
    from terp.cli import schema
    from terp.core.migrations import MigrationTree

    module = project / "sample_app/modules/catalog/module.py"
    module.parent.mkdir(parents=True)
    module.write_text(
        "from terp.core import ModuleSpec, Policy\n"
        "from control_plane.modules.catalog import OTHER\n"
        'module = ModuleSpec(name="catalog", policy=Policy.default(),\n'
        "                    emits=[OTHER])\n",
        encoding="utf-8",
    )
    # Defer model discovery until inspection has installed the app's import path.
    discover = schema.import_declared_models
    catalog_tree = MigrationTree("catalog", "sample_app.modules.catalog", module.parent / "migrations")
    monkeypatch.setattr(schema, "import_declared_models", lambda *a, **kw: [*discover(*a, **kw), catalog_tree])
    declaration = "control_plane/modules/catalog.py"
    path = project / declaration
    path.parent.mkdir(parents=True)
    (path.parent / "__init__.py").touch()
    (path.parent.parent / "__init__.py").touch()
    path.write_text(
        "from terp.core import BaseSchema, EventDefinition\n"
        "class EventPayload(BaseSchema):\n"
        "    pass\n"
        'UPDATE = EventDefinition("price.changed", EventPayload)\n'
        'OTHER = EventDefinition("catalog.other", EventPayload)\n',
        encoding="utf-8",
    )
    plane = project / "sample_app/plane.py"
    plane.write_text(
        plane.read_text(encoding="utf-8")
        .replace(
            'UPDATE = EventDefinition("price.changed", Payload)',
            "from control_plane.modules.catalog import OTHER, UPDATE",
        )
        .replace("EventCatalog((UPDATE,))", "EventCatalog((UPDATE, OTHER))"),
        encoding="utf-8",
    )
    if not has_emitter:
        manifest = project / "sample_app/modules/labels/module.py"
        manifest.write_text(
            manifest.read_text(encoding="utf-8").replace(", emits=[UPDATE]", ""),
            encoding="utf-8",
        )
    imports = ("control_plane", "control_plane.modules", "control_plane.modules.catalog")
    for name in imports:
        monkeypatch.delitem(sys.modules, name, raising=False)
    try:
        origin = (
            {"module": "price", "source": "sample_app/modules/labels/module.py:10"}
            if has_emitter
            else {"module": "catalog", "source": f"{declaration}:4"}
        )
        cut = inspect(project, capsys, "cut", origin["module"], "--json")
        assert [
            edge for edge in cut["crossing"]
            if edge["kind"] == "subscription" and edge["to"]["module"] == "orders"
        ] == [
            {
                "kind": "subscription",
                "name": "price.changed",
                "from": origin,
                "to": {"module": "orders", "source": "sample_app/modules/orders/module.py:4"},
            }
        ]
        catalog = inspect(project, capsys, "module", "catalog", "--json")
        assert catalog["declarations"]["events"] == {
            "catalog.other": f"{declaration}:5",
            "price.changed": f"{declaration}:4",
        }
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
    "kind,registry,permission_name",
    [
        ("permission", "modules.orders", '"orders.read"'),
        ("permission", "modules.orders", "READ_NAME"),
        ("operation", "modules.orders", '"orders.read"'),
        ("operation", "operations", '"orders.read"'),
    ],
)
def test_route_references_have_both_ends_without_other_edges(
    project, capsys, monkeypatch, kind, registry, permission_name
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
        'READ_NAME = "orders.read"\n'
        f"READ = Permission({permission_name}, min_role=EDITOR)\n"
        'SHOW = OperationDefinition("orders.show", "Show orders")\n'
        'READ_NAME = "orders.preview"\n'
        'temporary = Permission(READ_NAME, min_role=EDITOR)\n'
        'temporary = READ\n'
        'def passthrough(permission): return permission\n'
        'REGISTERED = passthrough(READ)\n'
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
            3,
        )
        if kind == "permission"
        else ('@router.get("/")\n@operation(SHOW)', "orders.show", 4)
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
            declarations = report["declarations"][kind + "s"]
            assert declarations == ({name: expected["to"]["source"]} if module == "orders" else {})
            assert inspect(project, capsys, "cut", module, "--json")["crossing"] == [
                expected
            ]
        both = inspect(project, capsys, "cut", "price,orders", "--json")
        assert both["inside"] == [expected] and not both["crossing"]
    finally:
        for key in list(sys.modules):
            if key == "control_plane" or key.startswith("control_plane."):
                del sys.modules[key]


@pytest.mark.parametrize("conversion", ["list", "tuple"])
@pytest.mark.parametrize("fixed", [False, True])
def test_mount_preserves_source_locations_through_variadic_factory(project, capsys, conversion, fixed):
    parameters = "first, *specs" if fixed else "*specs"
    sequence = "(first, *specs)" if fixed else "specs"
    (project / "sample_app/main.py").write_text(
        "from terp.core import create_app\n"
        "from sample_app.modules.labels.module import module as price\n"
        "from sample_app.modules.orders.module import module as orders\n"
        f"def build({parameters}):\n"
        f"    mounted = {conversion}({sequence})\n"
        "    return create_app(mounted)\n"
        "base = [price]\n"
        "app = build(*base,\n"
        "            orders)\n"
        "raise AssertionError('Do not start the app')\n"
    )
    for name, line in (("price", 7), ("orders", 9)):
        assert inspect(project, capsys, "module", name, "--json")["mounts"] == [
            f"sample_app/main.py:{line}"
        ]


@pytest.mark.parametrize("use_assignments", [False, True])
def test_reports_use_binding_at_each_loaded_subscription(project, capsys, use_assignments):
    plane = project / "sample_app/plane.py"
    plane.write_text(
        plane.read_text(encoding="utf-8")
        .replace('PERMIT = Permission', 'RESTOCK = EventDefinition("price.restocked", Payload)\nPERMIT = Permission')
        .replace('EventCatalog((UPDATE,))', 'EventCatalog((UPDATE, RESTOCK))'),
        encoding="utf-8",
    )
    path = "sample_app/modules/orders/module.py"
    source = (
        "from terp.capabilities.eventbus import subscribe\n"
        "from sample_app.plane import UPDATE as selected\n"
        "def passthrough(fn): return fn\n"
        "@passthrough\n"
        "@subscribe(selected)\n"
        "def changed(event): pass\n"
        "from sample_app.plane import RESTOCK as selected\n"
        "@subscribe(selected)\n"
        "def restocked(event): pass\n"
    )
    if use_assignments:
        source = source.replace("from sample_app.plane import UPDATE as selected", "selected = UPDATE")
        source = source.replace("from sample_app.plane import RESTOCK as selected", "selected: object = catalog.RESTOCK")
        source = "import sample_app.plane as catalog\n" + source
    with (project / path).open("a", encoding="utf-8") as file:
        file.write(source)
    lines = (project / path).read_text(encoding="utf-8").splitlines()
    decorators = [line for line, text in enumerate(lines, start=1) if text == "@subscribe(selected)"]
    assert len(decorators) == 2
    module = inspect(project, capsys, "module", "orders", "--json")
    cut = inspect(project, capsys, "cut", "price,orders", "--json")
    for edges in (module["edges"], cut["inside"]):
        assert [(edge["name"], edge["to"]) for edge in edges if edge["kind"] == "subscription"] == [
            ("price.changed", {"module": "orders", "source": f"{path}:{decorators[0]}"}),
            ("price.restocked", {"module": "orders", "source": f"{path}:{decorators[1]}"}),
        ]


def test_loaded_subscription_does_not_use_an_alias_rebound_by_a_call(project, capsys):
    plane = project / "sample_app/plane.py"
    plane.write_text(
        plane.read_text(encoding="utf-8")
        .replace('PERMIT = Permission', 'RESTOCK = EventDefinition("price.restocked", Payload)\nPERMIT = Permission')
        .replace('EventCatalog((UPDATE,))', 'EventCatalog((UPDATE, RESTOCK))'),
        encoding="utf-8",
    )
    path = "sample_app/modules/orders/module.py"
    (project / path).write_text(
        "from terp.core import ModuleSpec, Policy\n"
        "from terp.capabilities.eventbus import subscribe\n"
        "from sample_app.plane import UPDATE, RESTOCK\n"
        "def select_event(): return RESTOCK\n"
        "selected = UPDATE\n"
        "selected = select_event()\n"
        "@subscribe(selected)\n"
        "def restocked(event): pass\n"
        'module = ModuleSpec(name="orders", policy=Policy.default(), subscribes=[RESTOCK])\n',
        encoding="utf-8",
    )

    expected = [{
        "kind": "subscription",
        "name": "price.restocked",
        "from": {"module": "price", "source": "sample_app/plane.py:10"},
        "to": {"module": "orders", "source": f"{path}:7"},
    }]
    module = inspect(project, capsys, "module", "orders", "--json")
    cut = inspect(project, capsys, "cut", "price,orders", "--json")
    for edges in (module["edges"], cut["inside"]):
        assert [edge for edge in edges if edge["kind"] == "subscription"] == expected


def test_cut_uses_each_functions_local_event_and_job_imports(project, capsys):
    plane = project / "sample_app/plane.py"
    source = plane.read_text(encoding="utf-8")
    plane.write_text(
        source.replace('PERMIT = Permission', 'RESTOCK = EventDefinition("price.restocked", Payload)\nPERMIT = Permission')
        .replace('OP = OperationDefinition', 'RECOUNT = JobDefinition("price.recount", Payload, refresh)\nOP = OperationDefinition')
        .replace('EventCatalog((UPDATE,))', 'EventCatalog((UPDATE, RESTOCK))')
        .replace('JobCatalog((REFRESH,))', 'JobCatalog((REFRESH, RECOUNT))'),
        encoding="utf-8",
    )
    (project / "sample_app/outside.py").write_text(
        "from terp.capabilities.eventbus import subscribe as listen\n"
        "from terp.core import enqueue\n"
        "def register_first():\n"
        "    from .plane import UPDATE as event, REFRESH as job\n"
        "    listen(event)(lambda message: None)\n"
        "    enqueue(None, job=job, payload={})\n"
        "def register_second():\n"
        "    from .plane import RESTOCK as event, RECOUNT as job\n"
        "    listen(event)(lambda message: None)\n"
        "    enqueue(None, job=job, payload={})\n"
        'raise AssertionError("Read startup registrations without running the file")\n',
        encoding="utf-8",
    )
    report = inspect(project, capsys, "cut", "price", "--json")
    assert {
        (edge["name"], edge["to"]["source"])
        for edge in report["crossing"]
        if edge["kind"] == "subscription" and edge["to"]["module"] is None
    } == {
        ("price.changed", "sample_app/outside.py:5"),
        ("price.restocked", "sample_app/outside.py:9"),
    }
    assert {
        (edge["name"], edge["from"]["source"])
        for edge in report["crossing"]
        if edge["kind"] == "job" and edge["from"]["module"] is None
    } == {
        ("price.refresh", "sample_app/outside.py:6"),
        ("price.recount", "sample_app/outside.py:10"),
    }


@pytest.mark.parametrize("eventbus_loaded", [False, True])
@pytest.mark.parametrize(
    "callee, import_statement, replacement",
    [
        ("listen", "from terp.capabilities.eventbus import subscribe as listen", "def listen(event): pass"),
        ("subscribe", "from terp.capabilities.eventbus import subscribe", "def subscribe(event): pass"),
        (
            "bus.subscribe",
            "import terp.capabilities.eventbus as bus",
            "class LocalBus:\n    def subscribe(self, event): pass\nbus = LocalBus()",
        ),
        (
            "terp.capabilities.eventbus.subscribe",
            "import terp.capabilities.eventbus",
            "from types import SimpleNamespace\n"
            "bus = SimpleNamespace(subscribe=lambda event: None)\n"
            "terp = SimpleNamespace(capabilities=SimpleNamespace(eventbus=bus))",
        ),
        (
            "caps.eventbus.subscribe",
            "import terp.capabilities as caps\nimport terp.capabilities.eventbus",
            "from types import SimpleNamespace\n"
            "bus = SimpleNamespace(subscribe=lambda event: None)\n"
            "caps = SimpleNamespace(eventbus=bus)",
        ),
        (
            "caps.eventbus.subscribe",
            "import terp.capabilities as caps\nimport terp.capabilities.eventbus as bus",
            "from types import SimpleNamespace\n"
            "caps = SimpleNamespace(eventbus=SimpleNamespace(subscribe=lambda event: None))",
        ),
        (
            "caps.eventbus.subscribe",
            "import terp.capabilities as caps\nfrom terp.capabilities import eventbus",
            "from types import SimpleNamespace\n"
            "caps = SimpleNamespace(eventbus=SimpleNamespace(subscribe=lambda event: None))",
        ),
        (
            "caps.eventbus.subscribe",
            "import terp.capabilities as caps\nfrom terp.capabilities.eventbus import subscribe",
            "from types import SimpleNamespace\n"
            "caps = SimpleNamespace(eventbus=SimpleNamespace(subscribe=lambda event: None))",
        ),
    ],
)
def test_cut_uses_startup_subscription_binding_at_each_call(
    project, capsys, monkeypatch, callee, import_statement, replacement, eventbus_loaded
):
    outside = "sample_app/outside.py"
    (project / outside).write_text(
        "from .plane import UPDATE\n"
        f"{import_statement}\n"
        "def handle(event): pass\n"
        f"{callee}(UPDATE)(handle)\n"
        f"{replacement}\n"
        f"{callee}(UPDATE)(handle)\n"
        'raise AssertionError("Inspection imported the startup file")\n',
        encoding="utf-8",
    )

    eventbus = "terp.capabilities.eventbus"
    capabilities = sys.modules["terp.capabilities"]
    if not eventbus_loaded:
        for name in tuple(sys.modules):
            if name == eventbus or name.startswith(eventbus + "."):
                monkeypatch.delitem(sys.modules, name)
        monkeypatch.delattr(capabilities, "eventbus", raising=False)
        assert eventbus not in sys.modules
        assert "eventbus" not in vars(capabilities)

    report = inspect(project, capsys, "cut", "price,orders", "--json")
    assert "sample_app.outside" not in sys.modules
    if not eventbus_loaded:
        assert eventbus not in sys.modules
        assert "eventbus" not in vars(capabilities)
    registration_line = 4 + import_statement.count("\n")
    assert report["crossing"] == [
        {
            "kind": "subscription",
            "name": "price.changed",
            "from": {"module": "price", "source": "sample_app/modules/labels/module.py:10"},
            "to": {"module": None, "source": f"{outside}:{registration_line}"},
        }
    ]


@pytest.mark.parametrize("eventbus_loaded", [False, True])
def test_cut_resolves_assigned_startup_subscriber(project, capsys, monkeypatch, eventbus_loaded):
    with (project / "sample_app/plane.py").open("a", encoding="utf-8") as file:
        file.write("\ndef subscribe(event):\n    return lambda handler: handler\n")
    outside = "sample_app/outside.py"
    (project / outside).write_text(
        "from .plane import UPDATE, subscribe\n"
        "from terp.capabilities.eventbus import subscribe as register\n"
        "def start():\n"
        "    listen = register\n"
        "    def handle(event): pass\n"
        "    listen(UPDATE)(handle)\n"
        "    subscribe(UPDATE)(handle)\n"
        "    listen = subscribe\n"
        "    listen(UPDATE)(handle)\n"
        'raise AssertionError("Inspection imported the startup file")\n',
        encoding="utf-8",
    )
    if not eventbus_loaded:
        monkeypatch.delitem(sys.modules, "terp.capabilities.eventbus", raising=False)

    report = inspect(project, capsys, "cut", "price,orders", "--json")
    assert "sample_app.outside" not in sys.modules
    assert report["crossing"] == [
        {
            "kind": "subscription",
            "name": "price.changed",
            "from": {"module": "price", "source": "sample_app/modules/labels/module.py:10"},
            "to": {"module": None, "source": f"{outside}:6"},
        }
    ]


def test_cut_reports_only_startup_subscription_registrations(project, capsys):
    outside = "sample_app/outside.py"
    (project / outside).write_text(
        "from .plane import UPDATE\n"
        "from terp.capabilities.eventbus import subscribe\n"
        "unused = subscribe(UPDATE)\n"
        "@subscribe(UPDATE)\n"
        "def decorated(event): pass\n"
        "def direct(event): pass\n"
        "subscribe(UPDATE)(direct)\n"
        "def start():\n"
        "    registration = subscribe(event=UPDATE)\n"
        "    registration(direct)\n"
        'raise AssertionError("Inspection imported the startup file")\n',
        encoding="utf-8",
    )

    report = inspect(project, capsys, "cut", "price,orders", "--json")
    assert "sample_app.outside" not in sys.modules
    assert report["crossing"] == [
        {
            "kind": "subscription",
            "name": "price.changed",
            "from": {"module": "price", "source": "sample_app/modules/labels/module.py:10"},
            "to": {"module": None, "source": f"{outside}:{line}"},
        }
        for line in (4, 7, 10)
    ]


def test_reports_locate_a_bound_startup_subscription_decorator(project, capsys):
    outside = "sample_app/outside.py"
    (project / outside).write_text(
        "from .plane import UPDATE\n"
        "from terp.capabilities.eventbus import subscribe\n"
        "unused = subscribe(UPDATE)\n"
        "register = subscribe(UPDATE)\n"
        "def passthrough(handler): return handler\n"
        "@passthrough\n"
        "@register\n"
        "def handle(event): pass\n"
        "register = passthrough\n"
        "@register\n"
        "def unrelated(event): pass\n"
        'raise AssertionError("Inspection imported the startup file")\n',
        encoding="utf-8",
    )

    expected = [{
        "kind": "subscription",
        "name": "price.changed",
        "from": {"module": "price", "source": "sample_app/modules/labels/module.py:10"},
        "to": {"module": None, "source": f"{outside}:7"},
    }]
    module = inspect(project, capsys, "module", "price", "--json")
    cut = inspect(project, capsys, "cut", "price,orders", "--json")
    for edges in (module["edges"], cut["crossing"]):
        assert [
            edge for edge in edges
            if edge["kind"] == "subscription" and edge["to"]["module"] is None
        ] == expected
    assert "sample_app.outside" not in sys.modules


@pytest.mark.parametrize(
    "branch, resolved",
    [
        ("", True),
        ("if False:\n    register = subscribe(RESTOCK)\n", True),
        ("if True:\n    pass\nelse:\n    register = subscribe(RESTOCK)\n", True),
        ("False and (register := subscribe(RESTOCK))\n", True),
        ("True or (register := subscribe(RESTOCK))\n", True),
        ("True and False and (register := subscribe(RESTOCK))\n", True),
        ("(False or False) and (register := None)\n", True),
        ("(True and True) or (register := None)\n", True),
        ("(not (False or False)) or (register := None)\n", True),
        ("(not (True and True)) and (register := None)\n", True),
        ("(enabled := False) and (register := None)\n", True),
        ("(enabled := True) or (register := None)\n", True),
        ("(not bool(1)) and (register := subscribe(RESTOCK))\n", False),
        ("(bool(0) or False) and (register := subscribe(RESTOCK))\n", False),
        ("if False or False:\n    register = None\n", True),
        ("register = None\n((register := subscribe(UPDATE)) and False) and (register := None)\n", True),
        ("bool(0) and (register := subscribe(RESTOCK))\n", False),
        ("bool(0) and (register := subscribe(UPDATE))\n", True),
        ('if __name__ == "__main__":\n    register = subscribe(RESTOCK)\n', False),
        ('if __name__ == "__main__":\n    register = subscribe(UPDATE)\n', True),
    ],
)
def test_reports_locate_a_deferred_bound_decorator_in_a_loaded_module(
    project, capsys, branch, resolved
):
    plane = project / "sample_app/plane.py"
    plane.write_text(
        plane.read_text(encoding="utf-8")
        .replace(
            "PERMIT = Permission",
            'RESTOCK = EventDefinition("price.restocked", Payload)\nPERMIT = Permission',
        )
        .replace("EventCatalog((UPDATE,))", "EventCatalog((UPDATE, RESTOCK))"),
        encoding="utf-8",
    )
    registration = "sample_app/modules/orders/module.py"
    with (project / registration).open("a", encoding="utf-8") as file:
        file.write(
            "from terp.capabilities.eventbus import subscribe\n"
            "from sample_app.plane import RESTOCK\n"
            "register = subscribe(UPDATE)\n"
            f"{branch}"
            "def start():\n"
            "    @register\n"
            "    def handle(event): pass\n"
        )
    (project / "sample_app/outside.py").write_text(
        "from .modules.orders.module import start\n"
        "start()\n"
        'raise AssertionError("Inspection imported the startup file")\n',
        encoding="utf-8",
    )

    line = 9 + branch.count("\n") if resolved else 4
    expected = [{
        "kind": "subscription",
        "name": "price.changed",
        "from": {"module": "price", "source": "sample_app/modules/labels/module.py:10"},
        "to": {"module": "orders", "source": f"{registration}:{line}"},
    }]
    module = inspect(project, capsys, "module", "orders", "--json")
    cut = inspect(project, capsys, "cut", "price,orders", "--json")
    for edges in (module["edges"], cut["inside"]):
        assert [edge for edge in edges if edge["kind"] == "subscription"] == expected
    assert not any(edge["kind"] == "subscription" for edge in cut["crossing"])
    assert "sample_app.modules.orders.module" in sys.modules
    assert "sample_app.outside" not in sys.modules


def test_cut_locates_foreign_keys_for_same_named_models(project):
    labels = project / "sample_app/modules/labels"
    orders = project / "sample_app/modules/orders"
    versions = labels / "migrations/versions"
    versions.mkdir(parents=True)
    (versions / "one.py").write_text('revision = "labels_one"\ndown_revision = None\n')
    for package in (labels.parent, labels, orders):
        (package / "__init__.py").touch()
    (labels / "models.py").write_text(
        "from typing import ClassVar\n"
        "from terp.core import BaseTable, RowAccess\n"
        "class Label(BaseTable, table=True):\n"
        '    __tablename__ = "footprint_label"\n'
        '    row_access: ClassVar[RowAccess] = RowAccess.shared(reason="Fixture labels are shared.")\n',
        encoding="utf-8",
    )
    for filename, table in (("models.py", "footprint_purchase"), ("archive.py", "footprint_archive")):
        (orders / filename).write_text(
            "from typing import ClassVar\n"
            "from terp.core import BaseTable, OnDelete, Ref, RowAccess\n"
            "class Entry(BaseTable, table=True):\n"
            f"    __tablename__ = {table!r}\n"
            '    row_access: ClassVar[RowAccess] = RowAccess.shared(reason="Fixture entries are shared.")\n'
            '    label_id: int = Ref("footprint_label.id", on_delete=OnDelete.NO_ACTION)\n'
            + ("from .archive import Entry as ArchivedEntry\n" if filename == "models.py" else ""),
            encoding="utf-8",
        )
    done = run_python(
        project, "-c", "from terp.cli import main; main()",
        "inspect", "cut", "orders", "--app-root", str(project),
        "--object", "sample_app.plane:plane", "--json",
    )
    assert done.returncode == 0, done.stderr or done.stdout
    report = json.loads(done.stdout)
    assert {
        (edge["name"], edge["from"]["source"], edge["to"]["source"])
        for edge in report["crossing"]
        if edge["kind"] == "foreign_key"
    } == {
        (f"{table}.label_id -> footprint_label.id", f"sample_app/modules/orders/{file}:6",
         "sample_app/modules/labels/models.py:3")
        for table, file in (("footprint_archive", "archive.py"), ("footprint_purchase", "models.py"))
    }


@pytest.mark.parametrize("manager", ["with", "async with"])
def test_cut_resolves_startup_function_aliases_without_importing_the_file(project, capsys, manager):
    outside = "sample_app/outside.py"
    (project / outside).write_text(
        "from . import plane as catalog\n"
        "from terp.capabilities.eventbus import subscribe as listen\n"
        "from terp.core import enqueue\n"
        "async def start(context):\n"
        "    @listen(event)\n"
        "    def handle(message):\n"
        "        return None\n"
        "    await enqueue(context, job=job, payload={})\n"
        "event = catalog.UPDATE\n"
        "job = catalog.REFRESH\n"
        "def shadowed(context, event):\n"
        "    job = None\n"
        "    listen(event)(lambda message: None)\n"
        "    enqueue(context, job=job, payload={})\n"
        "async def managed(context, provider):\n"
        "    from .plane import REFRESH as job\n"
        f"    {manager} provider() as job, provider(job):\n"
        "        await enqueue(context, job=job, payload={})\n"
        'raise AssertionError("Inspection imported the startup file")\n',
        encoding="utf-8",
    )

    report = inspect(project, capsys, "cut", "price", "--json")
    assert "sample_app.outside" not in sys.modules
    assert [
        edge for edge in report["crossing"]
        if edge["kind"] in {"job", "subscription"}
        and None in (edge["from"]["module"], edge["to"]["module"])
    ] == [
        {
            "kind": "job",
            "name": "price.refresh",
            "from": {"module": None, "source": f"{outside}:8"},
            "to": {"module": "price", "source": "sample_app/modules/labels/work.py:1"},
        },
        {
            "kind": "subscription",
            "name": "price.changed",
            "from": {"module": "price", "source": "sample_app/modules/labels/module.py:10"},
            "to": {"module": None, "source": f"{outside}:5"},
        },
    ]


@pytest.mark.parametrize("target", ["job", "job: object"])
def test_cut_uses_startup_binding_on_assignment_rhs(project, capsys, target):
    outside = "sample_app/outside.py"
    (project / outside).write_text(
        "from terp.core import enqueue\n"
        "async def start(context):\n"
        "    from .plane import REFRESH as job\n"
        f"    {target} = await enqueue(context, job=job, payload={{}})\n"
        "    await enqueue(context, job=job, payload={})\n"
        'raise AssertionError("Inspection imported the startup file")\n',
        encoding="utf-8",
    )

    report = inspect(project, capsys, "cut", "price", "--json")
    assert "sample_app.outside" not in sys.modules
    assert [
        edge for edge in report["crossing"]
        if edge["kind"] == "job" and edge["from"]["module"] is None
    ] == [
        {
            "kind": "job",
            "name": "price.refresh",
            "from": {"module": None, "source": f"{outside}:4"},
            "to": {"module": "price", "source": "sample_app/modules/labels/work.py:1"},
        },
    ]


def test_cut_resolves_inline_job_assignment_without_importing_startup(project, capsys):
    outside = "sample_app/outside.py"
    (project / outside).write_text(
        "from .plane import REFRESH\n"
        "from terp.core import enqueue\n"
        "async def start(context):\n"
        "    await enqueue(context, job=(selected := REFRESH), payload={})\n"
        'raise AssertionError("Inspection imported the startup file")\n',
        encoding="utf-8",
    )

    report = inspect(project, capsys, "cut", "price", "--json")
    assert "sample_app.outside" not in sys.modules
    assert [
        edge for edge in report["crossing"]
        if edge["kind"] == "job" and edge["from"]["module"] is None
    ] == [
        {
            "kind": "job",
            "name": "price.refresh",
            "from": {"module": None, "source": f"{outside}:4"},
            "to": {"module": "price", "source": "sample_app/modules/labels/work.py:1"},
        },
    ]


def test_reports_resolve_startup_enqueue_arguments_in_evaluation_order(project, capsys):
    handler = "sample_app/modules/labels/work.py"
    with (project / handler).open("a", encoding="utf-8") as file:
        file.write("\nasync def recount(context, payload): pass\n")
    plane = project / "sample_app/plane.py"
    plane.write_text(
        plane.read_text(encoding="utf-8")
        .replace("import refresh\n", "import recount, refresh\n")
        .replace(
            "OP = OperationDefinition",
            'RECOUNT = JobDefinition("price.recount", Payload, recount)\nOP = OperationDefinition',
        )
        .replace("JobCatalog((REFRESH,))", "JobCatalog((REFRESH, RECOUNT))"),
        encoding="utf-8",
    )
    outside = "sample_app/outside.py"
    (project / outside).write_text(
        "from .plane import REFRESH, RECOUNT\n"
        "from terp.core import enqueue\n"
        "async def discard(context, *, job, payload): pass\n"
        "async def start(context):\n"
        "    submit = enqueue\n"
        '    await submit(context, payload={"job": (selected := REFRESH).name}, job=selected)\n'
        '    await submit(context, payload={"first": (selected := REFRESH).name,\n'
        '                                   **{}, (selected := RECOUNT).name: True}, job=selected)\n'
        "    selected = RECOUNT\n"
        "    await submit(context, job=selected,\n"
        '                 payload={"job": (selected := REFRESH).name, "submit": (submit := discard).__name__})\n'
        "    await submit(context, job=REFRESH, payload={})\n"
        'raise AssertionError("Inspection imported the startup file")\n',
        encoding="utf-8",
    )

    expected = [
        {
            "kind": "job",
            "name": name,
            "from": {"module": None, "source": f"{outside}:{producer_line}"},
            "to": {"module": "price", "source": f"{handler}:{handler_line}"},
        }
        for name, producer_line, handler_line in (
            ("price.recount", 7, 4),
            ("price.recount", 10, 4),
            ("price.refresh", 6, 1),
        )
    ]
    module = inspect(project, capsys, "module", "price", "--json")
    cut = inspect(project, capsys, "cut", "price,orders", "--json")
    for edges in (module["edges"], cut["crossing"]):
        assert [
            edge for edge in edges
            if edge["kind"] == "job" and edge["from"]["module"] is None
        ] == expected
    assert "sample_app.outside" not in sys.modules


def test_cut_resolves_startup_method_aliases_without_importing_the_file(project, capsys):
    outside = "sample_app/outside.py"
    (project / outside).write_text(
        "from . import plane as catalog\n"
        "from terp.capabilities.eventbus import subscribe as listen\n"
        "from terp.core import enqueue\n"
        "class Startup:\n"
        "    from .plane import UPDATE as event\n"
        "    event = None\n"
        "    job = None\n"
        "    async def start(self, context):\n"
        "        @listen(event)\n"
        "        def handle(message):\n"
        "            return None\n"
        "        await enqueue(context, job=job, payload={})\n"
        "    async def shadowed(self, context, event):\n"
        "        job = None\n"
        "        listen(event)(lambda message: None)\n"
        "        await enqueue(context, job=job, payload={})\n"
        "event = catalog.UPDATE\n"
        "job = catalog.REFRESH\n"
        'raise AssertionError("Inspection imported the startup file")\n',
        encoding="utf-8",
    )

    report = inspect(project, capsys, "cut", "price", "--json")
    assert "sample_app.outside" not in sys.modules
    assert [
        edge for edge in report["crossing"]
        if edge["kind"] in {"job", "subscription"}
        and None in (edge["from"]["module"], edge["to"]["module"])
    ] == [
        {
            "kind": "job",
            "name": "price.refresh",
            "from": {"module": None, "source": f"{outside}:12"},
            "to": {"module": "price", "source": "sample_app/modules/labels/work.py:1"},
        },
        {
            "kind": "subscription",
            "name": "price.changed",
            "from": {"module": "price", "source": "sample_app/modules/labels/module.py:10"},
            "to": {"module": None, "source": f"{outside}:9"},
        },
    ]


def test_cut_ignores_startup_loop_targets_that_shadow_catalog_aliases(project, capsys):
    outside = "sample_app/outside.py"
    (project / outside).write_text(
        "from .plane import REFRESH as job, UPDATE as event\n"
        "from terp.capabilities.eventbus import subscribe as listen\n"
        "from terp.core import enqueue\n"
        "async def register(context, jobs, events):\n"
        "    for job in jobs:\n"
        "        await enqueue(context, job=job, payload={})\n"
        "    async for _, event in events:\n"
        "        listen(event)(lambda message: None)\n"
        "async def direct(context):\n"
        "    listen(event)(lambda message: None)\n"
        "    await enqueue(context, job=job, payload={})\n"
        "async def unpacked(context, selection):\n"
        "    job, event = selection\n"
        "    listen(event)(lambda message: None)\n"
        "    await enqueue(context, job=job, payload={})\n"
        'raise AssertionError("Inspection imported the startup file")\n',
        encoding="utf-8",
    )

    report = inspect(project, capsys, "cut", "price", "--json")
    assert "sample_app.outside" not in sys.modules
    assert [
        edge for edge in report["crossing"]
        if edge["kind"] in {"job", "subscription"}
        and None in (edge["from"]["module"], edge["to"]["module"])
    ] == [
        {
            "kind": "job",
            "name": "price.refresh",
            "from": {"module": None, "source": f"{outside}:11"},
            "to": {"module": "price", "source": "sample_app/modules/labels/work.py:1"},
        },
        {
            "kind": "subscription",
            "name": "price.changed",
            "from": {"module": "price", "source": "sample_app/modules/labels/module.py:10"},
            "to": {"module": None, "source": f"{outside}:10"},
        },
    ]


@pytest.mark.parametrize(
    "comprehension",
    [
        "[await enqueue(context, job=job, payload={}) for job in jobs]",
        "{await enqueue(context, job=job, payload={}) for job in jobs}",
        "{index: await enqueue(context, job=job, payload={}) for index, job in jobs}",
        "(await enqueue(context, job=job, payload={}) for job in jobs)",
        "[item for job in jobs for item in (await enqueue(context, job=job, payload={}),)]",
        "[lambda: (job := candidate) for candidate in jobs]",
    ],
)
def test_cut_ignores_startup_comprehension_targets(project, capsys, comprehension):
    outside = "sample_app/outside.py"
    (project / outside).write_text(
        "from .plane import REFRESH as job\n"
        "from terp.core import enqueue\n"
        "async def start(context, jobs):\n"
        f"    pending = {comprehension}\n"
        "    await enqueue(context, job=job, payload={})\n"
        'raise AssertionError("Inspection imported the startup file")\n',
        encoding="utf-8",
    )

    report = inspect(project, capsys, "cut", "price", "--json")
    assert "sample_app.outside" not in sys.modules
    assert [
        edge for edge in report["crossing"]
        if edge["kind"] == "job" and edge["from"]["module"] is None
    ] == [
        {
            "kind": "job",
            "name": "price.refresh",
            "from": {"module": None, "source": f"{outside}:5"},
            "to": {"module": "price", "source": "sample_app/modules/labels/work.py:1"},
        },
    ]


@pytest.mark.parametrize("default", [False, True])
def test_cut_resolves_lambda_defaults_in_the_enclosing_scope(project, capsys, default):
    outside = "sample_app/outside.py"
    parameter = "job=enqueue(context, job=job, payload={})" if default else "job"
    (project / outside).write_text(
        "from .plane import REFRESH as job\n"
        "from terp.core import enqueue\n"
        "async def start(context, items):\n"
        f"    pending = [lambda {parameter}: (\n"
        "        enqueue(context, job=job, payload={})\n"
        "    ) for item in items]\n"
        "    await enqueue(context, job=job, payload={})\n"
        'raise AssertionError("Inspection imported the startup file")\n',
        encoding="utf-8",
    )

    report = inspect(project, capsys, "cut", "price", "--json")
    assert "sample_app.outside" not in sys.modules
    assert [
        edge for edge in report["crossing"]
        if edge["kind"] == "job" and edge["from"]["module"] is None
    ] == [
        {
            "kind": "job",
            "name": "price.refresh",
            "from": {"module": None, "source": f"{outside}:{line}"},
            "to": {"module": "price", "source": "sample_app/modules/labels/work.py:1"},
        }
        for line in ((4, 7) if default else (7,))
    ]


def test_cut_ignores_startup_comprehension_rebindings(project, capsys):
    outside = "sample_app/outside.py"
    (project / outside).write_text(
        "from .plane import REFRESH as job\n"
        "from terp.core import enqueue\n"
        "async def start(context, jobs):\n"
        "    pending = [job := candidate for candidate in jobs]\n"
        "    if pending:\n"
        "        await enqueue(context, job=job, payload={})\n"
        "async def direct(context):\n"
        "    await enqueue(context, job=job, payload={})\n"
        'raise AssertionError("Inspection imported the startup file")\n',
        encoding="utf-8",
    )

    report = inspect(project, capsys, "cut", "price", "--json")
    assert "sample_app.outside" not in sys.modules
    assert [
        edge for edge in report["crossing"]
        if edge["kind"] == "job" and edge["from"]["module"] is None
    ] == [
        {
            "kind": "job",
            "name": "price.refresh",
            "from": {"module": None, "source": f"{outside}:8"},
            "to": {"module": "price", "source": "sample_app/modules/labels/work.py:1"},
        },
    ]


@pytest.mark.parametrize(
    "binding",
    [
        "job = select_job()",
        "job: object = select_job()",
        "job = None",
        "(job,) = (select_job(),)",
        "if (job := select_job()): pass",
        "for job in (select_job(),): pass",
        "with factory() as job: pass",
    ],
)
def test_cut_invalidates_rebound_startup_job_without_importing(project, capsys, binding):
    plane = project / "sample_app/plane.py"
    plane.write_text(
        plane.read_text(encoding="utf-8")
        .replace("OP = OperationDefinition", 'RECOUNT = JobDefinition("price.recount", Payload, refresh)\nOP = OperationDefinition')
        .replace("JobCatalog((REFRESH,))", "JobCatalog((REFRESH, RECOUNT))"),
        encoding="utf-8",
    )
    outside = "sample_app/outside.py"
    (project / outside).write_text(
        "from .plane import REFRESH as job, REFRESH as unchanged, RECOUNT\n"
        "from terp.core import enqueue\n"
        "def select_job(): return RECOUNT\n"
        f"{binding}\n"
        "async def start(context):\n"
        "    await enqueue(context, job=job, payload={})\n"
        "    await enqueue(context, job=unchanged, payload={})\n"
        'raise AssertionError("Inspection imported the startup file")\n',
        encoding="utf-8",
    )
    report = inspect(project, capsys, "cut", "price", "--json")
    assert "sample_app.outside" not in sys.modules
    assert [
        edge for edge in report["crossing"]
        if edge["kind"] == "job" and edge["from"]["module"] is None
    ] == [
        {
            "kind": "job",
            "name": "price.refresh",
            "from": {"module": None, "source": f"{outside}:7"},
            "to": {"module": "price", "source": "sample_app/modules/labels/work.py:1"},
        }
    ]


@pytest.mark.parametrize(
    "annotation, result",
    [
        ("", "ratio"),
        (": number", "ratio"),
        (": is", "ratio"),
        (": asserts is", ""),
        (": asserts is is { count: number }", ""),
        (": asserts value is { count: number }", ""),
        (": value is is", 'typeof value === "number" && ratio > 0'),
        (
            ": value is { count: number }",
            'typeof (value as { count?: unknown } | null)?.count === "number" && ratio > 0',
        ),
        (": number | {count: number}", "ratio"),
        (": () => { count: number }", "() => ({count: ratio})"),
        (": { get(): number }", "{get: () => ratio}"),
        (
            ": T extends { count: number } ? number : string",
            "ratio as unknown as (T extends { count: number } ? number : string)",
        ),
    ],
)
def test_translation_scan_handles_regex_after_declaration_in_method(project, capsys, annotation, result):
    parameter = "is" if annotation.startswith(": asserts is") else "value"
    (project / "frontend/src/modules/orders/page.tsx").write_text(
        "type is = number;\n"
        "class Prices<T> {\n"
        "    total() { return 10; }\n"
        f"    ratio({parameter}: unknown){annotation} {{\n"
        "        function prepare() {}\n"
        r'        /\{id: "fake.method", message: "Example"\}/.test("");' "\n"
        '        const ratio = this.total() / ({id: "ratio.method", message: "Ratio"}.id.length) / 2;\n'
        f"        return {result};\n"
        "    }\n"
        "}\n",
        encoding="utf-8",
    )

    orders = inspect(project, capsys, "module", "orders", "--json")
    assert orders["translations"] == ["orders.title", "ratio.method"]


def test_translation_scan_handles_arrow_body_statements_and_following_division(project, capsys):
    (project / "frontend/src/modules/orders/page.tsx").write_text(
        "const ratio = ((): number => {\n"
        "    const seed = 10\n"
        "    function prepare() {}\n"
        r'    /\{id: "fake.arrow", message: "Example"\}/.test("");' "\n"
        "    return seed;\n"
        '})() / ({id: "ratio.arrow", message: "Ratio"}.id.length) / 2;\n'
        'const direct = (() => {} / ({id: "direct.arrow", message: "Ratio"}.id.length) / 2);\n',
        encoding="utf-8",
    )

    orders = inspect(project, capsys, "module", "orders", "--json")
    assert orders["translations"] == ["direct.arrow", "orders.title", "ratio.arrow"]


@pytest.mark.parametrize(
    "declaration",
    [
        "const seed = 1\nfunction prepare() {}\n",
        "function constrained<T extends {count: number}>() {}\n",
    ],
    ids=["semicolonless", "generic-constraint"],
)
def test_translation_scan_handles_regex_after_function_declaration(project, capsys, declaration):
    (project / "frontend/src/modules/orders/page.tsx").write_text(
        declaration
        + r'/\{id: "fake.regex", message: "Example"\}/.test("");' + "\n"
        + 'const ratio = 10 / ({id: "ratio.caption", message: "Ratio"}.id.length) / 2;\n',
        encoding="utf-8",
    )

    orders = inspect(project, capsys, "module", "orders", "--json")
    assert orders["translations"] == ["orders.title", "ratio.caption"]


def test_translation_scan_distinguishes_control_blocks_from_object_literals(project, capsys):
    (project / "frontend/src/modules/orders/page.tsx").write_text(
        "if (enabled) { run(); }\n"
        r'/\{id: "fake.block", message: "Example"\}/.test(input);' "\n"
        'const caption = {id: "block.caption", message: "Caption"};\n'
        'const ratio = {valueOf: () => 10} / ({id: "block.ratio", message: "Ratio"}, 2) / scale;\n'
        "function prepare(check = () => true) {}\n"
        r'/\{id: "fake.function", message: "Example"\}/.test(input);' "\n"
        "export default async function exported() {}\n"
        r'/\{id: "fake.exported", message: "Example"\}/.test(input);' "\n"
        "function ready(): void {}\n"
        r'/\{id: "fake.typed", message: "Example"\}/.test(input);' "\n"
        "function details(): {count: number} { return {count: 1}; }\n"
        r'/\{id: "fake.typed.object", message: "Example"\}/.test(input);' "\n"
        "function overloaded(): void;\n"
        "function overloaded() {}\n"
        'const options = {function: () => 10};\n'
        'const size = options.function() / ({id: "property.size", message: "Size"}.id.length) / 2;\n'
        'const heading = {id: "function.heading", message: "Heading"};\n'
        'const fraction = function () {} / ({id: "function.ratio", message: "Ratio"}, 2) / scale;\n',
        encoding="utf-8",
    )
    orders = inspect(project, capsys, "module", "orders", "--json")
    assert orders["translations"] == [
        "block.caption", "block.ratio", "function.heading", "function.ratio", "orders.title", "property.size"
    ]


@pytest.mark.parametrize("bound", [False, True])
def test_loaded_lambda_handler_preserves_subscription_site(project, capsys, bound):
    path = "sample_app/modules/orders/module.py"
    source = project / path
    with source.open("a", encoding="utf-8") as file:
        file.write(
            "from terp.capabilities.eventbus import subscribe\n"
            "from sample_app.plane import UPDATE\n"
        )
        if bound:
            file.write("registration = subscribe(UPDATE)\n")
        decorator = "registration" if bound else "subscribe(UPDATE)"
        file.write(f"{decorator}(\n    lambda event: None\n)\n")
    line = len(source.read_text(encoding="utf-8").splitlines()) - 2
    view = inspect(project, capsys, "cut", "price,orders", "--json")
    assert [edge for edge in view["inside"] if edge["kind"] == "subscription"] == [
        {
            "kind": "subscription",
            "name": "price.changed",
            "from": {"module": "price", "source": "sample_app/modules/labels/module.py:10"},
            "to": {"module": "orders", "source": f"{path}:{line}"},
        }
    ]


def test_translation_scan_unwraps_only_static_expressions(project, capsys):
    (project / "frontend/src/modules/orders/page.tsx").write_text(
        'const a = {id: ("legacy.one" as const)!, message: "One"};\n'
        'const b = {id: "legacy.two" satisfies string, message: "Two"};\n'
        'const c = <Trans id={/* note */ "legacy.three"}/>;\n'
        'const d = <Trans id /* note */ = /* note */ "legacy.four"/>;\n'
        'const e = <Trans id={`legacy.five`}/>;\n'
        'const f = <Trans id={`legacy.${name}`}/>;\n'
        'const g = <Trans id={/* no value */}/>;\n',
        encoding="utf-8",
    )
    (project / "frontend/src/modules/orders/script.js").write_text(
        'async function run() { await fetch("/"); }', encoding="utf-8"
    )
    report = inspect(project, capsys, "module", "orders", "--json")
    assert report["translations"] == [
        "legacy.five", "legacy.four", "legacy.one", "legacy.three", "legacy.two", "orders.title"
    ]


def test_startup_subscription_keywords_and_conditional_bindings(project, capsys):
    outside = "sample_app/outside.py"
    (project / outside).write_text(
        "from .plane import UPDATE\n"
        "from terp.capabilities.eventbus import subscribe\n"
        "def handler(event): pass\n"
        "subscribe(UPDATE)(handler=handler)\n"
        "watch = subscribe(UPDATE)\n"
        "watch(handler=handler)\n"
        "watch(handler) if False else None\n"
        "watch(handler) if True else None\n"
        "if enabled:\n"
        "    from .plane import UPDATE as selected\n"
        "else:\n"
        "    from .plane import REFRESH as selected\n"
        "subscribe(selected)(handler)\n"
        "None if enabled else watch(handler)\n"
        'raise AssertionError("Inspection imported the startup file")\n',
        encoding="utf-8",
    )
    report = inspect(project, capsys, "cut", "price,orders", "--json")
    assert [edge["to"]["source"] for edge in report["crossing"]
            if edge["kind"] == "subscription"] == [
        f"{outside}:{line}" for line in (4, 6, 8, 14)
    ]
    assert "sample_app.outside" not in sys.modules


def test_loaded_module_with_dynamic_handler_keeps_registration(project, capsys):
    path = "sample_app/modules/orders/module.py"
    with (project / path).open("a", encoding="utf-8") as file:
        file.write(
            "from terp.capabilities.eventbus import subscribe\n"
            "def make_handler(): return lambda event: None\n"
            "subscribe(UPDATE)(handler=make_handler())\n"
        )
    report = inspect(project, capsys, "cut", "price,orders", "--json")
    assert {"module": "orders", "source": f"{path}:7"} in [
        edge["to"] for edge in report["inside"] if edge["kind"] == "subscription"
    ]


def test_startup_uses_decorators_from_loaded_catalogs(project, capsys):
    with (project / "sample_app/plane.py").open("a", encoding="utf-8") as file:
        file.write(
            "from terp.capabilities.eventbus import subscribe\n"
            "watch = subscribe(UPDATE)\n"
            "ignore = subscribe(UPDATE)\n"
            "ignore = lambda handler: handler\n"
        )
    (project / "sample_app/outside.py").write_text("", encoding="utf-8")
    outside = "sample_app/early.py"
    (project / outside).write_text(
        "from .plane import watch as signal, ignore\n"
        "from . import plane\n"
        "@signal\n"
        "def on_event(event): pass\n"
        "plane.watch(handler=on_event)\n"
        "def start():\n"
        "    signal(on_event)\n"
        "ignore(on_event)\n"
        'raise AssertionError("Inspection imported the startup file")\n',
        encoding="utf-8",
    )
    report = inspect(project, capsys, "cut", "price,orders", "--json")
    assert [edge["to"]["source"] for edge in report["crossing"]
            if edge["kind"] == "subscription"] == [
        f"{outside}:{line}" for line in (3, 5, 7)
    ]
    assert "sample_app.early" not in sys.modules


def test_jsx_only_counts_real_escape_comments_at_their_source_lines(project, capsys):
    path = "frontend/src/modules/orders/page.tsx"
    (project / path).write_text(
        "const text = `/* terp-allow-in-string */`;\n"
        "const page = <div>/* terp-allow-in-text */\u2028"
        "{/* terp-allow-example: needed */}</div>;\n",
        encoding="utf-8",
    )
    report = inspect(project, capsys, "module", "orders", "--json")
    assert [entry["source"] for entry in report["budgets"]
            if entry["source"].startswith(path)] == [f"{path}:3"]
