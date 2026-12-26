"""``terp tenant``: an operator opens tenants and says who belongs to them (ADR 0284)."""

from __future__ import annotations

import pathlib
import uuid
from collections.abc import Callable

import pytest
from sqlmodel import Session, select

from terp.capabilities.audit import AuditEvent, persist_audit
from terp.capabilities.identity.models import ServiceAccount
from terp.cli import main, tenants
from terp.core import EDITOR, Principal, Role
from terp.core.db import get_engine

from .tenant_office import GUEST, Invoice, Office, seed


@pytest.fixture
def office(terp_module_db: Callable[..., None], monkeypatch: pytest.MonkeyPatch) -> Office:
    made = Office(audit_sink=persist_audit)
    terp_module_db()
    monkeypatch.setattr(tenants, "load_app_for_cli", lambda ref, root: made.app)
    return made


def _said(capsys: pytest.CaptureFixture[str], *words: str) -> str:
    main(["tenant", *words])
    return capsys.readouterr().out.strip()


def test_an_operator_opens_the_first_tenant_and_its_administrator_works_in_it(office: Office, capsys) -> None:
    boss = office.person(email="boss@example.test")
    assert _said(capsys, "list") == "this app has no tenants yet: terp tenant create <name>"

    assert "with user 'boss@example.test' as its admin" in _said(capsys, "create", "North", "--admin", "boss@example.test")

    assert office.asks("POST", "invoices/", by=boss, number="n1") == (200, "n1")
    assert "North" in _said(capsys, "list") and "open, 1 member(s)" in _said(capsys, "list")
    with Session(get_engine()) as session:
        kept = {row.target_type for row in session.exec(select(AuditEvent)).all()}
    assert {"Tenant", "TenantMember"} <= kept


def test_a_tenant_keeps_the_id_its_rows_have_already(office: Office, capsys) -> None:
    known = uuid.uuid4()
    seed(Invoice(number="from before", tenant_id=known))
    person = office.person(email="p@example.test")
    said = _said(capsys, "create", "South", "--id", str(known))
    assert str(known) in said and "terp tenant member add 'South' <e-mail> admin" in said
    assert "is viewer in tenant 'South'" in _said(capsys, "member", "add", "South", "p@example.test", "viewer")
    assert office.asks("GET", "invoices/", by=person, in_=known) == (200, ["from before"])


def test_an_operator_says_who_belongs_to_a_tenant_and_with_which_role(office: Office, capsys) -> None:
    office.tenant("North")
    person = office.person(email="p@example.test")
    seed(ServiceAccount(name="importer", client_id="importer", hashed_secret="x", role=GUEST.rank))
    assert _said(capsys, "member", "list", "North") == "nobody belongs to tenant 'North' yet"

    for subject, role in (("p@example.test", "viewer"), ("importer", "editor"), ("p@example.test", "editor")):
        _said(capsys, "member", "add", "North", subject, role)
    listed = _said(capsys, "member", "list", "North").splitlines()
    assert sorted(line.strip() for line in listed[1:]) == ["importer  editor", "p@example.test  editor"]
    assert office.asks("POST", "invoices/", by=person, number="n1")[0] == 200

    assert "no longer belongs to tenant 'North'" in _said(capsys, "member", "remove", "North", "p@example.test")
    assert "nothing to remove" in _said(capsys, "member", "remove", "North", "p@example.test")
    assert office.asks("GET", "invoices/", by=person) == (403, "no_tenant")


def test_a_closed_tenant_lets_nobody_in_until_it_is_opened_again(office: Office, capsys) -> None:
    person = office.person()
    north = office.tenant("North", p=(person, EDITOR))
    assert office.asks("POST", "invoices/", by=person, number="n1")[0] == 200
    assert "is closed now" in _said(capsys, "close", "North")
    assert "is closed already" in _said(capsys, "close", str(north))
    assert "closed, 1 member(s)" in _said(capsys, "list")
    assert office.asks("GET", "invoices/", by=person, in_=north) == (403, "not_a_member")
    assert "is open now" in _said(capsys, "open", str(north))
    assert office.asks("GET", "invoices/", by=person, in_=north) == (200, ["n1"])


@pytest.mark.parametrize(
    ("words", "says"),
    [
        (("close", "West"), "there is no tenant named 'West'. This app has:\n  North"),
        (("close", str(uuid.UUID(int=1))), "there is no tenant named"),
        (("create", "North"), "already"),
        (("create", "West", "--admin", "nobody@example.test"), "no user with email"),
        (("member", "add", "North", "nobody@example.test", "viewer"), "no user with email"),
        (("member", "add", "North", "importer", "viewer"), "no service account named"),
        (("member", "add", "North", "p@example.test", "boss"), "unknown role 'boss'"),
        (("create", "   "), "'   ' is no name for a tenant"),
        (("create", " North "), "already"),
        (("rename", "North", ""), "'' is no name for a tenant"),
        (("create", "West", "--admin", str(uuid.UUID(int=2))), "there is no account with the id"),
        (("member", "add", "North", str(uuid.UUID(int=2)), "viewer"), "there is no account with the id"),
    ],
    ids=["no such tenant", "no such id", "name taken", "no such admin", "no such person", "no such machine", "no such role",
         "blank name", "the same name", "blank new name", "nobody has this id", "no member has this id"],
)
def test_what_cannot_be_done_says_why_and_changes_nothing(office: Office, words: tuple[str, ...], says: str) -> None:
    office.person(email="p@example.test")
    office.tenant("North")
    with pytest.raises(SystemExit) as refused:
        main(["tenant", *words])
    assert says in str(refused.value)
    root = office.person(Role("admin", rank=30))
    listed = office.asks("GET", "tenancy/", by=root)[1]["items"]
    assert [(row["name"], row["is_active"], row["member_count"]) for row in listed] == [("North", True, 0)]


def test_a_tenant_gets_another_name_and_keeps_everything_else(office: Office, capsys) -> None:
    person = office.person()
    north, _ = office.tenant("North", p=(person, EDITOR)), office.tenant("South")
    assert _said(capsys, "rename", "North", " North-East ") == "tenant 'North' is called 'North-East' now"
    assert f"North-East  ({north})  open, 1 member(s)" in _said(capsys, "list")
    with pytest.raises(SystemExit, match="already"):
        main(["tenant", "rename", "North-East", "South"])


def test_a_name_that_is_the_id_of_another_tenant_is_not_guessed(office: Office, capsys) -> None:
    north = office.tenant("North")
    second = office.tenant(str(north))
    with pytest.raises(SystemExit, match="is the id of tenant 'North' and the name of another one"):
        main(["tenant", "close", str(north)])
    with pytest.raises(SystemExit, match="is the id of tenant"):
        main(["tenant", "close", f" {north} "])
    assert "is closed now" in _said(capsys, "close", str(second))
    unused = office.tenant(str(uuid.UUID(int=3)))
    assert f"({unused})" not in _said(capsys, "close", str(uuid.UUID(int=3))), "a name that is no id of a tenant"


def test_somebody_is_named_as_in_the_routes_and_a_name_two_accounts_have_is_not_guessed(office: Office, capsys) -> None:
    office.tenant("North")
    person = office.person(email="p@example.test")
    assert "is viewer in tenant" in _said(capsys, "member", "add", "North", "P@Example.test", "viewer")
    assert office.asks("GET", "invoices/", by=person)[0] == 200
    for number in range(2):
        seed(ServiceAccount(name="importer", client_id=f"importer-{number}", hashed_secret="x", role=GUEST.rank))
    with pytest.raises(SystemExit, match="more than one service account is named 'importer'"):
        main(["tenant", "member", "add", "North", "importer", "viewer"])
    seed(ServiceAccount(name="p@example.test", client_id="odd", hashed_secret="x", role=GUEST.rank))
    with pytest.raises(SystemExit, match="is an e-mail address and the name of a service account"):
        main(["tenant", "member", "add", "North", "p@example.test", "viewer"])
    assert _said(capsys, "member", "list", "North").splitlines()[1:] == ["  p@example.test  viewer"]


def test_an_unknown_name_shows_a_few_and_how_many_more_there_are(office: Office) -> None:
    for number in range(22):
        office.tenant(f"T{number:02}")
    with pytest.raises(SystemExit, match=r"and 2 more"):
        main(["tenant", "open", "West"])


def test_a_member_whose_account_or_role_is_gone_is_still_shown(office: Office, capsys) -> None:
    gone = uuid.uuid4()
    north = office.tenant("North")
    office.joins(Principal(id=gone, role=GUEST), north, Role("old", rank=77))
    assert f"{gone}  rank 77  [stale" in _said(capsys, "member", "list", "North")


@pytest.mark.parametrize("words", [("list",), ("create", "North"), ("member", "list", "North")], ids=" ".join)
def test_an_app_without_tenants_says_so(
    terp_module_db: Callable[..., None], monkeypatch: pytest.MonkeyPatch, words: tuple[str, ...]
) -> None:
    app = Office(tenancy=None).app
    terp_module_db()
    monkeypatch.setattr(tenants, "load_app_for_cli", lambda ref, root: app)
    with pytest.raises(SystemExit, match="terp guide tenancy"):
        main(["tenant", *words])


def test_the_app_is_the_one_the_command_names(monkeypatch: pytest.MonkeyPatch, tmp_path: pathlib.Path) -> None:
    asked: list[tuple[str, object]] = []

    def loaded(ref: str, root: object) -> object:
        asked.append((ref, root))
        raise SystemExit("seen")

    monkeypatch.setattr(tenants, "load_app_for_cli", loaded)
    with pytest.raises(SystemExit, match="seen"):
        main(["tenant", "list", "--app", "other.main:build", "--app-root", str(tmp_path)])
    assert asked == [("other.main:build", str(tmp_path))]


