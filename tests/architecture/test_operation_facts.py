"""The local binding report recognizes only inspected stock operations."""

import importlib
import json
from pathlib import Path
import subprocess
import sys

import pytest

from terp.cli.scaffold import new_module
from terp.core import build_crud_router, create_app, ModuleSpec, Policy

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))

import operation_facts
from operation_facts import report


def test_example_operations_are_classified_individually():
    result = subprocess.run(
        [sys.executable, "tools/operation_facts.py", "apps/example"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
    )
    data = json.loads(result.stdout)
    assert data["counts"] == {
        "fullyDerived": 12,
        "needsConfirmation": 12,
        "unsupported": 1,
    }
    rows = {r["operation"]: r for r in data["operations"]}
    assert len(rows) == 25
    assert {name for name, row in rows.items() if row["status"] == "unsupported"} == {
        "tasks.list_tasks"
    }
    assert "facts" not in rows["tasks.list_tasks"]
    assert rows["notes.get_note"]["facts"]["pathKey"] == "note_id"
    assert rows["tasks.delete_task"]["facts"]["delete"] == "soft"
    assert rows["notes.delete_note"]["facts"]["delete"] == "hard"
    for module in ("notes", "quotes"):
        listing = rows[f"{module}.list_{module}"]["facts"]
        assert listing["key"] == "id"
        assert listing["paging"] == "offsetExact" and listing["sort"] == []
        assert listing["limit"] == {"minimum": 1, "maximum": 200, "default": 50}
    for action in ("create", "get", "list", "update"):
        row = rows["quotes." + action + ("_quotes" if action == "list" else "_quote")]
        assert row["status"] == "needsConfirmation"
        assert row["facts"]["source"] == "factory"
    expected = ["discount_pct", "labour_cost", "material_cost", "note", "revenue"]
    update = rows["quotes.update_quote"]["facts"]
    assert update["key"] == "id" and update["pathKey"] == "item_id"
    assert (
        update["inputs"] == rows["quotes.create_quote"]["facts"]["inputs"] == expected
    )
    assert update["stateInputs"] == ["status"]
    assert update["version"] == "version"
    assert update["transition"]["rule"] == "quotes.status-flow"
    assert update["transition"]["hints"] == "available_transitions"
    assert update["transition"]["column"] == "status"
    assert update["transition"]["revision"].startswith("sha256:")


# Once per worker, under a name no other test scaffolds: a table cannot be defined twice in
# one process, and a parallel run can mix this file with any other.
@pytest.fixture(scope="session")
def generated(tmp_path_factory):
    root = tmp_path_factory.mktemp("facts")
    new_module("consignments", root=root, package="factapp")
    sys.path.insert(0, str(root))
    try:
        yield importlib.import_module("factapp.modules.consignments.module").module
    finally:
        sys.path.remove(str(root))
        for name in list(sys.modules):
            if name.startswith("factapp"):
                del sys.modules[name]


def _by_method(app):
    return {(r["method"], "{" in r["path"]): r for r in report(app)["operations"]}


def test_generated_five_and_overridden_service_method(generated, monkeypatch):
    app = create_app([generated])
    before = _by_method(app)
    assert len(before) == 5
    assert {r["facts"]["source"] for r in before.values()} == {"scaffold"}
    assert before["POST", False]["facts"]["required"] == ["name"]
    assert before["PATCH", True]["facts"]["version"] == "version"
    assert before["GET", True]["facts"]["pathKey"] == "item_id"
    assert before["GET", False]["facts"]["paging"] == "offsetExact"
    assert before["DELETE", True]["facts"]["delete"] == "hard"
    monkeypatch.setattr(
        generated.services[0], "update", lambda self, session, key, payload: None
    )
    after = _by_method(app)
    assert after["PATCH", True]["reason"] == "Service overrides update"
    assert [key for key in before if before[key] != after[key]] == [("PATCH", True)]


@pytest.mark.parametrize(
    "original,changed,affected",
    [
        (
            "_service.get(session, item_id)",
            "_service.get(session, uuid.uuid4())",
            ("GET", True),
        ),
        (", total, pagination", ", len(rows), pagination", ("GET", False)),
    ],
)
def test_a_matching_signature_is_insufficient(
    generated, tmp_path, original, changed, affected
):
    from dataclasses import replace
    import importlib.util

    source = sys.modules["factapp.modules.consignments.router"].__file__
    path = tmp_path / "changed.py"
    path.write_text(Path(source).read_text().replace(original, changed))
    spec = importlib.util.spec_from_file_location("changed", path)
    changed_module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(changed_module)
    app = create_app([replace(generated, router=changed_module.router)])
    rows = _by_method(app)
    assert [key for key in rows if rows[key]["status"] == "unsupported"] == [affected]
    assert "differs from the scaffold" in rows[affected]["reason"]


def _factory(generated, **changes):
    schemas = sys.modules["factapp.modules.consignments.schemas"]
    options = dict(
        read_schema=schemas.ConsignmentRead,
        create_schema=schemas.ConsignmentCreate,
        update_schema=schemas.ConsignmentUpdate,
    )
    router = build_crud_router(generated.services[0](), **(options | changes))
    return create_app(
        [ModuleSpec(name="consignments", router=router, policy=Policy.default())]
    )


def test_factory_without_manifest_service_and_with_custom_projection(generated):
    original = _by_method(_factory(generated))
    assert len(original) == 5
    assert original["PATCH", True]["facts"]["inputs"] == ["name"]

    def unrelated(session, row):
        return row

    rows = _by_method(_factory(generated, project=unrelated))
    assert rows["DELETE", True] == original["DELETE", True]
    assert sum(row["status"] == "unsupported" for row in rows.values()) == 4


def test_nonstandard_inputs_and_version_are_withheld(generated):
    from pydantic import Field
    from terp.core import BaseSchema

    class Aliased(BaseSchema):
        name: str = Field(validation_alias="owner_id")

    class NoVersion(BaseSchema):
        name: str

    rows = _by_method(
        _factory(generated, create_schema=Aliased, update_schema=NoVersion)
    )
    assert rows["POST", False]["reason"] == "Aliased input name"
    assert rows["PATCH", True]["reason"] == "Missing required version correspondence"


def test_duplicate_ids_are_withheld(generated):
    from fastapi import FastAPI

    app = FastAPI(generate_unique_id_function=lambda route: "duplicate")
    app.state.terp_module_specs = (
        generated,
        ModuleSpec(name="headless", policy=Policy.default()),
    )
    app.include_router(generated.router, prefix="/consignments")
    with pytest.warns(UserWarning, match="Duplicate Operation ID"):
        data = report(app)
    assert len(data["operations"]) == 5
    assert {row["reason"] for row in data["operations"]} == {"Duplicate operation ID"}


def test_managed_input_and_custom_validator_are_withheld(generated):
    from pydantic import field_validator
    from terp.core import BaseSchema, BaseUpdateSchema

    class Managed(BaseSchema):
        tenant_id: str

    class Normalized(BaseUpdateSchema):
        name: str

        @field_validator("name")
        @classmethod
        def normalize(cls, value):
            return value.upper()

    rows = _by_method(
        _factory(generated, create_schema=Managed, update_schema=Normalized)
    )
    assert "managed" in rows["POST", False]["reason"]
    assert rows["PATCH", True]["reason"] == "Custom DTO processing"


def _tickets():
    """A stock CRUD app over a table with a field lock, whose update takes one of its two fields."""
    from terp.core import BaseUpdateSchema
    from .test_locked_fields import Create, Read, Tickets

    class Patch(BaseUpdateSchema):
        phase: str | None = None
        summary: str | None = None

    router = build_crud_router(Tickets(), read_schema=Read, create_schema=Create, update_schema=Patch)
    return create_app([ModuleSpec(name="tickets", router=router, policy=Policy.default())])


def test_an_update_names_the_inputs_a_lock_can_refuse():
    from terp.core import declared_rules
    from .test_locked_fields import Ticket

    (lock,) = [rule for rule in declared_rules(Ticket) if rule["kind"] == "locked_fields"]
    rows = _by_method(_tickets())
    update = rows["PATCH", True]["facts"]
    assert update["locks"] == [
        {
            "rule": "ticket.a-limit",
            "column": "phase",
            "editableIn": ["open"],
            "inputs": ["summary"],
            "revision": lock["contentHash"],
        }
    ]
    assert update["inputs"] == ["summary"] and update["stateInputs"] == ["phase"]
    # Creating or deleting a row is outside a lock.
    assert all("locks" not in row["facts"] for key, row in rows.items() if key != ("PATCH", True))


def test_a_rule_kind_the_report_does_not_handle_is_named(monkeypatch):
    app = _tickets()
    rules = [{"id": "ticket.later", "kind": "later", "writes": []}]
    monkeypatch.setattr(operation_facts, "declared_rules", lambda model: rules)
    assert {row["reason"] for row in _by_method(app).values()} == {
        "The operation report does not handle the rule kind 'later' of ticket.later."
    }
