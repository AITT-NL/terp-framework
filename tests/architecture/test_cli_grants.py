"""``terp grant`` — make least privilege cheaper than widening a role.

Grants have existed since ADR 0013, but creating one required an admin token, the
subject's UUID and the exact permission string — three costs that together made
"just make it an admin" the rational choice. These tests pin the properties that
remove those costs: a subject is named the way operators name it, an unknown
permission is refused *with the catalog*, and the write goes through the audited
service rather than an HTTP round trip.
"""

from __future__ import annotations

import pathlib
import sys
import uuid

import pytest
from sqlmodel import SQLModel

_REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]
_CLI_SRC = _REPO_ROOT / "packages" / "backend" / "cli" / "src"
sys.path.insert(0, str(_CLI_SRC))

from terp.core import Roles, settings
from terp.core._internal.engine import get_engine, reset_engine

from terp.cli import main

# An app that declares one permission and registers the identity + access tables, so
# the command has both a real catalog to validate against and a real store to write to.
_GRANT_APP = """\
from sqlmodel import SQLModel

from terp.core import ADMIN, VIEWER, ControlPlane, Permission, PermissionModel, create_app
from terp.core._internal.engine import get_engine

import terp.capabilities.access.models  # noqa: F401
import terp.capabilities.identity.models  # noqa: F401


def build():
    plane = ControlPlane(
        permissions=PermissionModel(
            permissions=[
                Permission("invoices.export", min_role=VIEWER),
                Permission("invoices.void", min_role=ADMIN),
            ]
        )
    )
    app = create_app([], control_plane=plane)
    SQLModel.metadata.create_all(get_engine())
    return app


app = build()
"""


@pytest.fixture(autouse=True)
def _isolated_db(tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch) -> None:
    db_path = (tmp_path / "terp.db").as_posix()
    monkeypatch.setattr(settings, "DATABASE_URL", f"sqlite:///{db_path}")
    reset_engine()
    yield
    reset_engine()


@pytest.fixture
def app_module(tmp_path: pathlib.Path) -> str:
    (tmp_path / "grant_app.py").write_text(_GRANT_APP, encoding="utf-8")
    if str(tmp_path) not in sys.path:
        sys.path.insert(0, str(tmp_path))
    sys.modules.pop("grant_app", None)
    return "grant_app"


def _run(app_module: str, tmp_path: pathlib.Path, *argv: str) -> None:
    main([*argv, "--app", f"{app_module}:build", "--app-root", str(tmp_path)])


def _make_service_account(tmp_path: pathlib.Path, app_module: str, name: str) -> str:
    main(
        [
            "service-account",
            "create",
            name,
            "--role",
            "viewer",
            "--app",
            f"{app_module}:build",
            "--app-root",
            str(tmp_path),
        ]
    )
    return name


# --------------------------------------------------------------------------- #
# Permission discovery — the half that stops people widening the role instead
# --------------------------------------------------------------------------- #
def test_an_unknown_permission_is_refused_and_lists_the_real_ones(
    app_module: str, tmp_path: pathlib.Path
) -> None:
    account = _make_service_account(tmp_path, app_module, "nightly-sync")
    with pytest.raises(SystemExit) as excinfo:
        _run(app_module, tmp_path, "grant", "add", account, "invoices.exprot")
    message = str(excinfo.value)
    assert "unknown permission" in message
    # The catalog itself is the point: "unknown permission" alone sends the reader
    # back to grepping the source, which is where they give up and grant admin.
    assert "invoices.export" in message
    assert "needs role viewer" in message


def test_a_permission_the_app_never_checks_is_not_stored(
    app_module: str, tmp_path: pathlib.Path
) -> None:
    account = _make_service_account(tmp_path, app_module, "nightly-sync")
    with pytest.raises(SystemExit):
        _run(app_module, tmp_path, "grant", "add", account, "invoices.delete_everything")
    out = _capture(app_module, tmp_path, "grant", "list", account)
    assert "holds no permission grants" in out


# --------------------------------------------------------------------------- #
# Subject resolution — operators have an email or a name, never a UUID
# --------------------------------------------------------------------------- #
def _capture(app_module: str, tmp_path: pathlib.Path, *argv: str) -> str:
    import contextlib
    import io

    buffer = io.StringIO()
    with contextlib.redirect_stdout(buffer):
        _run(app_module, tmp_path, *argv)
    return buffer.getvalue()


def test_a_service_account_is_granted_by_its_name(
    app_module: str, tmp_path: pathlib.Path
) -> None:
    account = _make_service_account(tmp_path, app_module, "nightly-sync")

    out = _capture(app_module, tmp_path, "grant", "add", account, "invoices.export")

    assert "granted 'invoices.export'" in out
    assert "nightly-sync" in out


def test_a_user_is_granted_by_email(app_module: str, tmp_path: pathlib.Path) -> None:
    import os

    os.environ["TERP_USER_PASSWORD"] = "correct-horse-battery-9"
    try:
        main(
            [
                "user",
                "create",
                "ops@acme.test",
                "--role",
                "viewer",
                "--app",
                f"{app_module}:build",
                "--app-root",
                str(tmp_path),
            ]
        )
    finally:
        del os.environ["TERP_USER_PASSWORD"]

    out = _capture(
        app_module, tmp_path, "grant", "add", "ops@acme.test", "invoices.export"
    )
    assert "user 'ops@acme.test'" in out


def test_an_unknown_subject_fails_loudly(app_module: str, tmp_path: pathlib.Path) -> None:
    with pytest.raises(SystemExit, match="no user with email"):
        _run(app_module, tmp_path, "grant", "add", "ghost@acme.test", "invoices.export")
    with pytest.raises(SystemExit, match="no service account named"):
        _run(app_module, tmp_path, "grant", "add", "ghost-job", "invoices.export")


# --------------------------------------------------------------------------- #
# list / revoke
# --------------------------------------------------------------------------- #
def test_granting_twice_is_idempotent(app_module: str, tmp_path: pathlib.Path) -> None:
    account = _make_service_account(tmp_path, app_module, "nightly-sync")
    _run(app_module, tmp_path, "grant", "add", account, "invoices.export")
    _run(app_module, tmp_path, "grant", "add", account, "invoices.export")

    out = _capture(app_module, tmp_path, "grant", "list", account)
    assert out.count("invoices.export") == 1


def test_list_answers_why_can_it_do_that(app_module: str, tmp_path: pathlib.Path) -> None:
    account = _make_service_account(tmp_path, app_module, "nightly-sync")
    assert "holds no permission grants" in _capture(
        app_module, tmp_path, "grant", "list", account
    )

    _run(app_module, tmp_path, "grant", "add", account, "invoices.export")

    assert "invoices.export" in _capture(app_module, tmp_path, "grant", "list", account)


def test_revoke_removes_the_grant_and_is_honest_when_there_was_none(
    app_module: str, tmp_path: pathlib.Path
) -> None:
    account = _make_service_account(tmp_path, app_module, "nightly-sync")
    assert "nothing to revoke" in _capture(
        app_module, tmp_path, "grant", "revoke", account, "invoices.export"
    )

    _run(app_module, tmp_path, "grant", "add", account, "invoices.export")
    assert "revoked 'invoices.export'" in _capture(
        app_module, tmp_path, "grant", "revoke", account, "invoices.export"
    )
    assert "holds no permission grants" in _capture(
        app_module, tmp_path, "grant", "list", account
    )


def _seed_stale_grant(app_module: str, tmp_path: pathlib.Path, permission: str):
    """Persist a grant for a permission the app does not declare, and return its subject.

    Loads the app first so the schema exists — the CLI does that itself, but these two
    cases have to write the row before the command runs.
    """
    from terp.capabilities.access import AccessService
    from terp.cli._subjects import load_app_for_cli
    from terp.core.db import get_session

    load_app_for_cli(f"{app_module}:build", tmp_path)
    subject_id = uuid.uuid4()
    gen = get_session()
    session = next(gen)
    AccessService().grant(session, subject_id, permission)
    return subject_id


def test_revoke_can_clean_up_a_permission_the_app_no_longer_declares(
    app_module: str, tmp_path: pathlib.Path
) -> None:
    # Revoke deliberately skips catalog validation: a stale grant is exactly the one
    # you most need to be able to remove, and it is unreachable if revoke insists the
    # permission still exists.
    subject_id = _seed_stale_grant(app_module, tmp_path, "invoices.retired")

    out = _capture(
        app_module, tmp_path, "grant", "revoke", str(subject_id), "invoices.retired"
    )
    assert "revoked 'invoices.retired'" in out


def test_list_flags_a_stale_grant_rather_than_hiding_it(
    app_module: str, tmp_path: pathlib.Path
) -> None:
    subject_id = _seed_stale_grant(app_module, tmp_path, "invoices.retired")

    out = _capture(app_module, tmp_path, "grant", "list", str(subject_id))
    assert "invoices.retired" in out
    assert "stale" in out


def test_a_right_that_comes_with_a_role_is_not_granted_and_an_old_grant_of_it_says_so(
    app_module: str, tmp_path: pathlib.Path
) -> None:
    subject_id = str(_seed_stale_grant(app_module, tmp_path, "terp.access.manage"))

    with pytest.raises(SystemExit, match="'terp.access.manage' comes with the role 'admin'"):
        _run(app_module, tmp_path, "grant", "add", subject_id, "terp.access.manage")
    out = _capture(app_module, tmp_path, "grant", "list", subject_id)
    assert "terp.access.manage   [no effect: a role holds it" in out and "stale" not in out
    assert "inventory matches" in _capture(app_module, tmp_path, "grant", "check", subject_id, "terp.access.manage", "--exact")


def test_an_app_without_roles_says_that_it_has_no_such_permission(tmp_path: pathlib.Path) -> None:
    (tmp_path / "public_app.py").write_text(
        "import terp.capabilities.access  # noqa: F401\n"
        "from terp.core import ControlPlane, PermissionModel, create_app\n\n\n"
        "def build():\n"
        "    return create_app([], control_plane=ControlPlane(permissions=PermissionModel(roles=())))\n",
        encoding="utf-8",
    )
    if str(tmp_path) not in sys.path:
        sys.path.insert(0, str(tmp_path))
    sys.modules.pop("public_app", None)

    with pytest.raises(SystemExit, match="unknown permission 'terp.access.manage'"):
        _run("public_app", tmp_path, "grant", "add", str(uuid.uuid4()), "terp.access.manage")


def test_check_requires_an_explicit_expectation_and_a_real_catalog(
    app_module: str, tmp_path: pathlib.Path
) -> None:
    account = _make_service_account(tmp_path, app_module, "nightly-sync")
    check = ("grant", "check", account)
    with pytest.raises(SystemExit, match="Name at least one"):
        _run(app_module, tmp_path, *check)
    with pytest.raises(SystemExit, match="unknown permission"):
        _run(app_module, tmp_path, *check, "invoices.exprot")
    with pytest.raises(SystemExit, match="no service account"):
        _run(app_module, tmp_path, "grant", "check", "missing", "--exact")
    _run(app_module, tmp_path, *check, "--exact")


def test_check_reports_both_differences_without_repairing_them(
    app_module: str, tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from terp.capabilities.access import AccessService

    account = _make_service_account(tmp_path, app_module, "nightly-sync")
    _run(app_module, tmp_path, "grant", "add", account, "invoices.export")
    before = _capture(app_module, tmp_path, "grant", "list", account)

    def forbid_write(*args: object, **kwargs: object) -> None:
        pytest.fail("checking grants must never grant or revoke")

    monkeypatch.setattr(AccessService, "grant", forbid_write)
    monkeypatch.setattr(AccessService, "revoke", forbid_write)
    check = ("grant", "check", account)
    _run(app_module, tmp_path, *check, "invoices.export", "--exact")
    with pytest.raises(SystemExit, match="missing 'invoices.void'"):
        _run(app_module, tmp_path, *check, "invoices.export", "invoices.void")
    with pytest.raises(SystemExit) as exc:
        _run(app_module, tmp_path, *check, "invoices.void", "--exact")
    assert str(exc.value).splitlines() == [
        "Grant mismatch",
        "missing 'invoices.void'",
        "unexpected 'invoices.export'",
    ]
    assert _capture(app_module, tmp_path, "grant", "list", account) == before


def test_check_includes_group_grants_and_reports_obsolete_extras(
    app_module: str, tmp_path: pathlib.Path
) -> None:
    import contextlib

    from terp.capabilities.access import AccessService
    from terp.capabilities.groups import GroupCreate, GroupsService, register_group_expansion
    from terp.core.db import get_session

    register_group_expansion()
    member = _seed_stale_grant(app_module, tmp_path, "invoices.retired")
    with contextlib.closing(get_session()) as gen:
        session = next(gen)
        groups = GroupsService()
        group = groups.create(session, GroupCreate(name="Finance"))
        groups.add_member(session, group.id, member)
        AccessService().grant(session, group.id, "invoices.export")

    check = ("grant", "check", str(member))
    _run(app_module, tmp_path, *check, "invoices.export")
    with pytest.raises(SystemExit, match="unexpected 'invoices.retired'"):
        _run(app_module, tmp_path, *check, "invoices.export", "--exact")
    with pytest.raises(SystemExit, match="unexpected 'invoices.export', 'invoices.retired'"):
        _run(app_module, tmp_path, *check, "--exact")


def test_matching_grants_do_not_claim_the_subject_can_use_them(
    app_module: str, tmp_path: pathlib.Path
) -> None:
    account = _make_service_account(tmp_path, app_module, "nightly-sync")
    _run(app_module, tmp_path, "grant", "add", account, "invoices.void")
    out = _capture(app_module, tmp_path, "grant", "check", account, "invoices.void")
    assert "Grant inventory matches" in out
    assert "Role, account status and route access were not checked" in out


def test_a_grant_below_the_permissions_minimum_role_warns_loudly(
    app_module: str, tmp_path: pathlib.Path
) -> None:
    # The guard checks rank before grants, so this row can never fire. Storing it
    # silently would leave the operator believing the integration is authorized —
    # the same failure mode the unknown-permission path exists to prevent.
    account = _make_service_account(tmp_path, app_module, "nightly-sync")

    out = _capture(app_module, tmp_path, "grant", "add", account, "invoices.void")

    assert "granted 'invoices.void'" in out
    assert "WARNING" in out
    assert "requires role admin" in out
    assert "viewer" in out


def test_a_grant_at_or_above_the_minimum_role_does_not_warn(
    app_module: str, tmp_path: pathlib.Path
) -> None:
    account = _make_service_account(tmp_path, app_module, "nightly-sync")

    out = _capture(app_module, tmp_path, "grant", "add", account, "invoices.export")

    assert "WARNING" not in out


def test_a_grant_to_a_subject_without_a_role_of_its_own_does_not_warn(
    app_module: str, tmp_path: pathlib.Path
) -> None:
    # A group is named by its id. Its members' roles decide what the grant does, so the
    # command has no role to compare with the permission's minimum.
    group = str(uuid.uuid4())

    out = _capture(app_module, tmp_path, "grant", "add", group, "invoices.void")

    assert f"granted 'invoices.void' to subject {group}" in out
    assert "WARNING" not in out


@pytest.mark.parametrize("rank", [5, 55], ids=["below-the-minimum", "above-the-minimum"])
def test_a_grant_to_an_account_with_an_undeclared_role_says_what_is_missing(
    app_module: str, tmp_path: pathlib.Path, rank: int
) -> None:
    """The app stopped declaring the role, so that account cannot sign in (ADR 0265)."""
    account = _make_service_account(tmp_path, app_module, "nightly-sync")
    with get_engine().begin() as connection:
        table = SQLModel.metadata.tables["identity_service_account"]
        connection.execute(table.update().values(role=rank))

    try:
        out = _capture(app_module, tmp_path, "grant", "add", account, "invoices.export")
    except ValueError as exc:
        out = str(exc)

    assert "granted 'invoices.export'" in out
    assert f"WARNING: this app declares no role with rank {rank}" in out


def test_an_app_without_a_control_plane_says_which_app_to_pass(
    tmp_path: pathlib.Path,
) -> None:
    # The catalog is read off the composed app, so pointing the command at something
    # that is merely a FastAPI app cannot be answered — and the answer has to name the
    # fix, because "no control plane" means nothing to someone who mistyped --app.
    (tmp_path / "bare_app.py").write_text(
        "from fastapi import FastAPI\n\n\ndef build():\n    return FastAPI()\n",
        encoding="utf-8",
    )
    if str(tmp_path) not in sys.path:
        sys.path.insert(0, str(tmp_path))
    sys.modules.pop("bare_app", None)

    with pytest.raises(SystemExit, match="exposes no control plane"):
        _run("bare_app", tmp_path, "grant", "add", "ops@acme.test", "invoices.export")


def test_a_refused_write_names_the_subject_it_was_for(
    app_module: str, tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The store can refuse a write the CLI cannot foresee. The command must surface it
    # as a plain failure naming both permission and subject, not an unhandled traceback.
    from terp.capabilities.access import AccessService
    from terp.core import AppError

    account = _make_service_account(tmp_path, app_module, "nightly-sync")

    def _refuse(*args: object, **kwargs: object) -> None:
        raise AppError("the access store is read-only")

    monkeypatch.setattr(AccessService, "grant", _refuse)

    with pytest.raises(SystemExit, match="could not grant 'invoices.export'") as exc:
        _run(app_module, tmp_path, "grant", "add", account, "invoices.export")
    assert "nightly-sync" in str(exc.value)
    assert "read-only" in str(exc.value)


def test_a_refused_provisioning_reaches_the_operator_as_a_plain_failure(
    app_module: str, tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Provisioning writes through the audited service, which can refuse for reasons the
    # CLI cannot foresee. The operator gets the account name and the reason, not a
    # traceback out of a command that also prints a one-time secret.
    from terp.capabilities.identity import ServiceAccountService
    from terp.core import AppError

    def _refuse(*args: object, **kwargs: object) -> None:
        raise AppError("the identity store is read-only")

    monkeypatch.setattr(ServiceAccountService, "provision", _refuse)

    with pytest.raises(SystemExit, match="could not create service account") as exc:
        _make_service_account(tmp_path, app_module, "nightly-sync")
    assert "read-only" in str(exc.value)


def test_role_rank_is_untouched_by_a_grant(
    app_module: str, tmp_path: pathlib.Path
) -> None:
    # The whole point: an integration gets the one permission it needs *without*
    # climbing the role ladder. If granting silently bumped the rank we would have
    # rebuilt the problem we set out to remove.
    from terp.capabilities.identity import ServiceAccountService
    from terp.core.db import get_session

    account_name = _make_service_account(tmp_path, app_module, "nightly-sync")
    _run(app_module, tmp_path, "grant", "add", account_name, "invoices.export")

    gen = get_session()
    session = next(gen)
    account = ServiceAccountService().get_by_name(session, account_name)
    assert account is not None
    assert account.role == int(Roles.VIEWER)
