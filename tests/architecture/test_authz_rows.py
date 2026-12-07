"""The authority record holds row access and the personal data a route returns (ADR 0237).

Who may reach a route was pinned (ADR 0209, 0212); who sees the rows behind it was not. A
table losing its owners, or a route starting to return an email address, changed who sees what
with no line of ``authz-surface.json`` moving. These tests pin the record's two new halves:
``rows`` per module and ``personal`` per endpoint, how a change to either is labelled, and what
an app meets when its record was written before either existed.
"""

from __future__ import annotations

import copy
import json
import pathlib
from typing import Annotated, Any, ClassVar, Optional

import pytest
from fastapi import APIRouter
from fastapi.testclient import TestClient
from sqlmodel import Field

from terp.cli.access import build_access_graph_for_app
from terp.cli.authz_surface import verdict
from terp.core import (
    BaseSchema,
    BaseService,
    BaseTable,
    BaseUpdateSchema,
    BootError,
    ControlPlane,
    CursorPage,
    ModuleSpec,
    OwnedMixin,
    Page,
    Personal,
    Policy,
    Roles,
    RowAccess,
    create_app,
)
from terp.core.authz import build_access_model
from terp.core.authz_changes import PREDATES_ROW_ACCESS, authority_changes, predates_row_access
from terp.core.authz_surface import SURFACE_ARTIFACT, authz_surface, render_authz_surface
from terp.core.config import settings
from terp.core.personal import returned_personal_fields

#: A sentence no other text in a record could contain, so its absence is a real finding.
_REASON = "the shared register every signed-in clerk files into and reads from"


class _Claim(BaseTable, OwnedMixin, table=True):
    __tablename__ = "authz_rows_claim"
    row_access: ClassVar[RowAccess] = RowAccess.owner(seen_by=Roles.ADMIN)
    label: str = Field(max_length=50)


class _Register(BaseTable, table=True):
    __tablename__ = "authz_rows_register"
    row_access: ClassVar[RowAccess] = RowAccess.shared(reason=_REASON)
    label: str = Field(max_length=50)


class _Undeclared(BaseTable, OwnedMixin, table=True):
    """A table with owners that has not said who sees its rows: read as owner-only."""

    __tablename__ = "authz_rows_undeclared"
    label: str = Field(max_length=50)


class _LabelCreate(BaseSchema):
    label: str = Field(max_length=50)


class _LabelUpdate(BaseUpdateSchema):
    label: str | None = Field(default=None, max_length=50)


class _ClaimService(BaseService[_Claim, _LabelCreate, _LabelUpdate]):
    model = _Claim


class _RegisterService(BaseService[_Register, _LabelCreate, _LabelUpdate]):
    model = _Register


class _UndeclaredService(BaseService[_Undeclared, _LabelCreate, _LabelUpdate]):
    model = _Undeclared


class _SchemaOnlyService:
    """A declared service whose model is no table: it serves no rows."""

    model = _LabelCreate


class _PersonRead(BaseSchema):
    id: int
    email: str = Personal(max_length=320)
    phone: str | None = Personal(default=None, max_length=32)


class _PersonWrite(BaseSchema):
    email: str = Personal(max_length=320)


class _CustomerRead(BaseSchema):
    name: str = Personal(max_length=100)


class _OrderRead(BaseSchema):
    reference: str
    customer: _CustomerRead
    contacts: list[_CustomerRead] = []


class _Node(BaseSchema):
    email: str = Personal(max_length=320)
    children: list[_Node] = []


_Node.model_rebuild()


# --------------------------------------------------------------------------- #
# personal: read from the response model, through what wraps it
# --------------------------------------------------------------------------- #
_BOTH = ("email", "phone")


@pytest.mark.parametrize(
    ("annotation", "expected"),
    [
        (_PersonRead, _BOTH),
        (list[_PersonRead], _BOTH),
        (_PersonRead | None, _BOTH),
        (Optional[_PersonRead], _BOTH),
        (Page[_PersonRead], _BOTH),
        (CursorPage[_PersonRead], _BOTH),
        (Annotated[_PersonRead, "a note"], _BOTH),
        (dict[str, _PersonRead], _BOTH),
        (tuple[_PersonRead, ...], _BOTH),
        (_OrderRead, ("contacts.name", "customer.name")),
        (Page[_OrderRead], ("contacts.name", "customer.name")),
        (_Node, ("children.email", "email")),
        (_LabelCreate, ()),
        (dict, ()),
        (None, ()),
    ],
)
def test_a_response_models_personal_fields_are_read_through_what_wraps_it(
    annotation: Any, expected: tuple[str, ...]
) -> None:
    """A page of people returns their addresses as surely as one person does.

    A nested model's field is named by its path, so a route that also returns a customer's
    name is not hidden behind one that already returned some other name.
    """
    assert returned_personal_fields(annotation) == expected


def _people_router() -> APIRouter:
    router = APIRouter()

    @router.get("/people", response_model=Page[_PersonRead])
    def list_people() -> Any:
        return None

    @router.get("/people/{person_id}")
    def read_person(person_id: int) -> _PersonRead | None:
        return None

    @router.post("/people")
    def add_person(body: _PersonWrite) -> _LabelCreate:
        return _LabelCreate(label="added")

    return router


def test_each_route_records_what_its_response_returns_and_never_its_request() -> None:
    """The request body is what the caller sent; only the response is what a reader gets."""
    model = build_access_model(
        ControlPlane(),
        [ModuleSpec(name="people", router=_people_router(), policy=Policy.default())],
    )
    personal = {
        (tuple(endpoint["methods"]), endpoint["path"]): endpoint["personal"]
        for endpoint in model["modules"][0]["endpoints"]
    }
    assert personal == {
        (("GET",), "/api/v1/people/people"): ["email", "phone"],
        (("GET",), "/api/v1/people/people/{person_id}"): ["email", "phone"],
        (("POST",), "/api/v1/people/people"): [],
    }
    record = authz_surface(model)["modules"][0]["endpoints"]
    assert [endpoint["personal"] for endpoint in record] == [_BOTH_LIST, [], _BOTH_LIST]


_BOTH_LIST = list(_BOTH)


# --------------------------------------------------------------------------- #
# rows: each table a module's declared services bind
# --------------------------------------------------------------------------- #
def _claims_spec(**overrides: Any) -> ModuleSpec:
    """Every kind of declared service. `create_app` refuses the undeclared table, so a
    composed app passes its own `services`."""
    services = (_ClaimService, _RegisterService, _UndeclaredService, _SchemaOnlyService)
    return ModuleSpec(
        name="claims", policy=Policy.default(), **{"services": services, **overrides}
    )


def test_the_record_holds_each_served_tables_access_and_never_its_reason() -> None:
    """Keyed by the table's name, not the class's, and without the sentence a wider form owes.

    The graph keeps the sentence so a view can show it beside the change; the record leaves
    it out, because its wording moves for honest reasons and would churn the diff.
    """
    graph = build_access_model(ControlPlane(), [_claims_spec()])
    (module,) = graph["modules"]
    assert module["rows"]["authz_rows_register"]["reason"] == _REASON
    rendered = render_authz_surface(graph)
    assert json.loads(rendered)["modules"][0]["rows"] == {
        "authz_rows_claim": {"access": "owner", "seen_by": "admin"},
        "authz_rows_register": {"access": "shared", "seen_by": None},
        # OwnedMixin with nothing declared is read as owner-only, and recorded so.
        "authz_rows_undeclared": {"access": "owner", "seen_by": None},
    }
    assert _REASON not in rendered
    assert '"reason"' not in rendered


# --------------------------------------------------------------------------- #
# each change to a table's rows, labelled
# --------------------------------------------------------------------------- #
_LADDER = [
    {"name": "viewer", "rank": 10},
    {"name": "editor", "rank": 20},
    {"name": "admin", "rank": 30},
]


def _surface(rows: dict | None, *endpoints: dict, name: str = "claims") -> dict:
    """A record by hand; ``rows=None`` leaves the key out, as a record from before 0237 does."""
    module: dict[str, Any] = {"name": name, "policy": None, "access": None}
    if rows is not None:
        module["rows"] = rows
    module["endpoints"] = list(endpoints)
    return {"authz_surface": 1, "roles": _LADDER, "permissions": [], "modules": [module]}


def _rows(access: str | None, seen_by: str | None = None, table: str = "claim") -> dict:
    return {table: {"access": access, "seen_by": seen_by}}


def _only(before: dict, after: dict) -> dict:
    (entry,) = authority_changes(before, after)
    return entry


_OWNER_ONLY = ("owner", None)
_SEEN_BY_ADMIN = ("owner", "admin")
_SEEN_BY_EDITOR = ("owner", "editor")
_OWNER_WRITES = ("owner_writes", None)
_SHARED = ("shared", None)


@pytest.mark.parametrize(
    ("narrower", "wider"),
    [
        (_OWNER_ONLY, _OWNER_WRITES),
        (_OWNER_ONLY, _SHARED),
        (_OWNER_WRITES, _SHARED),
        (_OWNER_ONLY, _SEEN_BY_ADMIN),  # seen_by added
        (_SEEN_BY_ADMIN, _SEEN_BY_EDITOR),  # seen_by lowered
        (_SEEN_BY_ADMIN, _OWNER_WRITES),
        (_SEEN_BY_EDITOR, _SHARED),
    ],
)
def test_each_widening_of_a_tables_rows_widens_and_its_reverse_narrows(
    narrower: tuple, wider: tuple
) -> None:
    widened = _only(_surface(_rows(*narrower)), _surface(_rows(*wider)))
    assert (widened["subject"], widened["module"], widened["widens"]) == ("module", "claims", True)
    narrowed = _only(_surface(_rows(*wider)), _surface(_rows(*narrower)))
    assert (narrowed["subject"], narrowed["widens"]) == ("module", False)


def test_a_changed_table_is_named_with_both_declarations_as_the_source_spells_them() -> None:
    entry = _only(_surface(_rows("owner", "admin")), _surface(_rows("shared")))
    assert entry["change"] == (
        "module claims: table 'claim' rows RowAccess.owner(seen_by='admin') -> "
        "RowAccess.shared(reason=...)"
    )


def test_what_cannot_be_ranked_is_never_a_narrowing() -> None:
    """A role the ladder does not hold, a form this version does not know, an undeclared
    table, and a difference in a field the comparison does not read: each is a widening, in
    either direction, because none is proven narrower."""
    pairs = [
        (_rows("owner", "admin"), _rows("owner", "ghost")),
        (_rows("owner", "ghost"), _rows("owner", "admin")),
        (_rows("owner"), _rows("everyone")),
        (_rows("everyone"), _rows("owner")),
        (_rows(None), _rows("owner")),
        (_rows("owner"), {"claim": {"access": "owner", "seen_by": None, "later": 1}}),
    ]
    for was, now in pairs:
        assert _only(_surface(was), _surface(now))["widens"] is True, (was, now)
    unknown = _only(_surface(_rows("owner")), _surface(_rows(None)))
    assert unknown["change"].endswith("-> no declaration")


@pytest.mark.parametrize(
    ("form", "widens"),
    [
        (_OWNER_ONLY, False),
        (_SEEN_BY_ADMIN, True),
        (_OWNER_WRITES, True),
        (_SHARED, True),
        ((None, None), True),
    ],
)
def test_a_newly_served_table_widens_unless_only_its_owner_sees_a_row(
    form: tuple, widens: bool
) -> None:
    """A new table is compared with the narrowest form: a role that sees every row of it is
    as much an unreviewed widening as one that shares it (ADR 0237 decision 2)."""
    entry = _only(_surface({}), _surface(_rows(*form)))
    assert entry["widens"] is widens
    assert entry["change"].startswith("module claims: NEW table 'claim', ")
    assert entry["change"].endswith(" - nothing has reviewed who sees its rows")


@pytest.mark.parametrize("form", [("owner", None), ("owner", "admin"), ("shared",)])
def test_a_table_no_longer_served_is_not_proven_narrower(form: tuple) -> None:
    """The record holds what declared services bind: a table a route still reads can leave it
    while its declaration widens, so leaving is never read as a narrowing (ADR 0237)."""
    entry = _only(_surface(_rows(*form)), _surface({}))
    assert entry["widens"] is True
    assert entry["change"].startswith("module claims: table 'claim' is no longer served (it was ")
    assert entry["change"].endswith(
        "); a table a route still reads without a declared service leaves the record too"
    )


def test_a_module_that_comes_or_goes_brings_its_tables_with_it() -> None:
    """Module policy is compared only for a module on both sides; its tables are not left
    to the catch-all, which says nothing once any other line moved."""
    empty = {"authz_surface": 1, "roles": _LADDER, "permissions": [], "modules": []}
    came = _only(empty, _surface(_rows("shared")))
    assert (came["widens"], came["module"]) == (True, "claims")
    went = _only(_surface(_rows("shared")), empty)
    assert (went["widens"], went["module"]) == (True, "claims")


# --------------------------------------------------------------------------- #
# each change to the personal fields a route returns, labelled
# --------------------------------------------------------------------------- #
def _endpoint(personal: list[str] | None, *, by_role: dict | None = None) -> dict:
    endpoint: dict[str, Any] = {
        "path": "/api/v1/claims/mine",
        "methods": ["GET"],
        "requirement": "role:viewer",
        "extra_permissions": [],
        "by_role": by_role or {"viewer": "allowed"},
    }
    if personal is not None:
        endpoint["personal"] = personal
    return endpoint


def test_a_route_that_starts_returning_a_personal_field_widens_and_one_that_stops_narrows() -> None:
    started = _only(_surface({}, _endpoint([])), _surface({}, _endpoint(["email"])))
    assert (started["subject"], started["widens"]) == ("endpoint", True)
    assert started["change"] == "GET /api/v1/claims/mine: now returns personal field(s) ['email']"
    stopped = _only(_surface({}, _endpoint(["email", "phone"])), _surface({}, _endpoint(["phone"])))
    assert (stopped["subject"], stopped["widens"]) == ("endpoint", False)
    assert stopped["change"] == "GET /api/v1/claims/mine: no longer returns personal field(s) ['email']"


def test_a_personal_field_widens_a_route_whose_reach_narrowed_in_the_same_change() -> None:
    narrower = _endpoint(["email"], by_role={"viewer": "rank"})
    entry = _only(_surface({}, _endpoint([])), _surface({}, narrower))
    assert entry["loses"] == ["viewer"]
    assert entry["widens"] is True


def test_a_new_route_names_the_personal_fields_it_returns() -> None:
    entry = _only(_surface({}), _surface({}, _endpoint(["email"])))
    assert entry["change"] == (
        "GET /api/v1/claims/mine: NEW endpoint, requirement 'role:viewer', returns personal "
        "field(s) ['email'] - nothing has reviewed what it requires"
    )


# --------------------------------------------------------------------------- #
# a record written before 0237
# --------------------------------------------------------------------------- #
def _as_old(surface: dict) -> dict:
    """The same record as a framework before ADR 0237 wrote it: no rows, no personal."""
    old = copy.deepcopy(surface)
    for module in old["modules"]:
        module.pop("rows", None)
        for endpoint in module["endpoints"]:
            endpoint.pop("personal", None)
    return old


def test_an_old_record_lists_each_served_table_and_personal_route_as_unreviewed() -> None:
    """Read as empty, so every decision the record never held is in front of its owner, with
    the same label a new table or a newly personal route gets."""
    current = _surface(
        {**_rows("owner", table="claim"), **_rows("shared", table="register")},
        _endpoint(["email"]),
    )
    old = _as_old(current)
    assert predates_row_access(old) and not predates_row_access(current)
    changes = {entry["change"]: entry["widens"] for entry in authority_changes(old, current)}
    assert changes == {
        "GET /api/v1/claims/mine: returns personal field(s) ['email'], not in the record, "
        "which predates them": True,
        "module claims: table 'claim', RowAccess.owner(), is not in the record, which "
        "predates row access - nothing has reviewed who sees its rows": False,
        "module claims: table 'register', RowAccess.shared(reason=...), is not in the "
        "record, which predates row access - nothing has reviewed who sees its rows": True,
    }


def test_an_old_record_with_nothing_to_add_is_a_difference_and_no_widening() -> None:
    """The app does not start on it outside local, and nobody is asked to approve anything."""
    current = _surface({}, _endpoint([]))
    (entry,) = authority_changes(_as_old(current), current)
    assert (entry["subject"], entry["widens"]) == ("surface", False)
    assert entry["change"].startswith("the record predates row access and personal data")


def test_an_old_record_that_also_differs_elsewhere_is_still_reported_whole() -> None:
    current = _surface({}, _endpoint([]))
    old = _as_old(current)
    old["modules"][0]["a_field_no_entry_compares"] = True
    (entry,) = authority_changes(old, current)
    assert (entry["subject"], entry["widens"]) == ("surface", True)
    assert "does not itemise" in entry["change"]


def _claims_app():
    router = APIRouter()

    @router.get("/mine", response_model=Page[_PersonRead])
    def list_mine() -> Any:
        return None

    return create_app(
        [_claims_spec(router=router, services=(_ClaimService, _RegisterService))],
        control_plane=ControlPlane(),
    )


@pytest.fixture
def project(tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch) -> pathlib.Path:
    """A working directory of its own, as a project root or an image's ``/srv`` is."""
    monkeypatch.chdir(tmp_path)
    return tmp_path


def _write(project: pathlib.Path, *, old: bool) -> None:
    surface = authz_surface(build_access_graph_for_app(_claims_app()))
    record = _as_old(surface) if old else surface
    (project / SURFACE_ARTIFACT).write_text(json.dumps(record), encoding="utf-8")


def test_outside_local_an_app_does_not_start_on_a_record_from_before_row_access(
    project: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _write(project, old=True)
    monkeypatch.setattr(settings, "ENVIRONMENT", "staging")
    with pytest.raises(BootError) as refused:
        _claims_app()
    message = str(refused.value)
    assert PREDATES_ROW_ACCESS in message
    assert message.index(PREDATES_ROW_ACCESS) < message.index("this app does not serve what")
    assert (
        "widens: GET /api/v1/claims/mine: returns personal field(s) ['email', 'phone'], not in "
        "the record" in message
    )
    assert (
        "widens: module claims: table 'authz_rows_claim', RowAccess.owner(seen_by='admin'), "
        "is not in the record" in message
    )


def test_under_local_a_record_from_before_row_access_is_a_warning(
    project: pathlib.Path, caplog: pytest.LogCaptureFixture
) -> None:
    _write(project, old=True)
    with caplog.at_level("WARNING", logger="terp.core"):
        app = _claims_app()
    assert TestClient(app).get("/health/live").status_code == 200
    logged = "\n".join(record.getMessage() for record in caplog.records)
    assert PREDATES_ROW_ACCESS in logged
    assert "Outside ENVIRONMENT=local this app refuses to start on this" in logged


def test_a_record_written_again_starts_the_app_and_says_nothing_of_its_age(
    project: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The control for the two above: the same app on a current record starts, so the
    refusal there is the record's age, not something else about the app. And a current
    record that differs is refused without being told it predates anything."""
    _write(project, old=False)
    monkeypatch.setattr(settings, "ENVIRONMENT", "staging")
    _claims_app()

    record = json.loads((project / SURFACE_ARTIFACT).read_text(encoding="utf-8"))
    for module in record["modules"]:
        if module["name"] == "claims":
            module["rows"] = {}
    (project / SURFACE_ARTIFACT).write_text(json.dumps(record), encoding="utf-8")
    with pytest.raises(BootError) as refused:
        _claims_app()
    message = str(refused.value)
    assert "widens: module claims: NEW table 'authz_rows_register'" in message
    assert PREDATES_ROW_ACCESS not in message


def test_the_check_before_release_says_first_that_the_record_predates_row_access(
    tmp_path: pathlib.Path,
) -> None:
    # This module under the name it was imported by: imported again under another, it would
    # map its tables a second time, and the app would not compose.
    ref = f"{__name__}:_claims_app"
    current = authz_surface(build_access_graph_for_app(_claims_app()))
    (tmp_path / SURFACE_ARTIFACT).write_text(json.dumps(_as_old(current)), encoding="utf-8")
    old = verdict(tmp_path, ref, "")
    assert (old.exit_code, old.fields["authority_state"]) == (1, "changed"), old.output
    assert old.output.startswith(PREDATES_ROW_ACCESS + "\n")
    assert any(entry["widens"] for entry in old.fields["authority_changes"])

    # A current record that differs is not told it predates anything.
    current["modules"] = [
        dict(module, rows={}) if module["name"] == "claims" else module
        for module in current["modules"]
    ]
    (tmp_path / SURFACE_ARTIFACT).write_text(json.dumps(current), encoding="utf-8")
    newer = verdict(tmp_path, ref, "")
    assert newer.exit_code == 1
    assert PREDATES_ROW_ACCESS not in newer.output
    assert "widens: module claims: NEW table 'authz_rows_register'" in newer.output
