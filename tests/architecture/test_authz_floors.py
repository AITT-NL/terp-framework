"""Which change of a policy or a permission lets more people in, one rule at a time (ADR 0139, 0283)."""

from __future__ import annotations

import pytest

from terp.core import ADMIN, EDITOR, ControlPlane, PermissionModel
from terp.core.authz import build_access_model
from terp.core.authz_floors import administrator_rank, floors_fell, policy_narrows

ROLES = [{"name": "viewer", "rank": 10}, {"name": "editor", "rank": 20}, {"name": "admin", "rank": 30}]
SIGNED = {"read": "role:viewer", "write": "role:editor"}
OPEN = {**SIGNED, "public": True}
OPEN_TO_WRITE = {**OPEN, "allows_public_writes": True}


@pytest.mark.parametrize(
    ("was", "now", "narrows"),
    [
        (OPEN, SIGNED, True),
        (SIGNED, OPEN, False),
        (OPEN, {**OPEN, "write": "role:admin"}, True),
        (OPEN, OPEN_TO_WRITE, False),
        (OPEN_TO_WRITE, OPEN, True),
        (OPEN_TO_WRITE, {**OPEN_TO_WRITE, "write": "role:admin"}, True),
    ],
    ids=["closed", "opened", "still public", "writes opened", "writes closed", "writes still open"],
)
def test_a_policy_that_everybody_reads(was: dict, now: dict, narrows: bool) -> None:
    surface = {"roles": ROLES}
    assert policy_narrows(was, now, surface, surface) is narrows


def _permissions(*declared: dict) -> dict:
    return {"roles": ROLES, "permissions": list(declared)}


SEE = {"name": "a.see", "min_role": "viewer", "held_from": "admin"}
RUN = {"name": "b.run", "min_role": "editor", "held_from": "admin"}
RUN_AND_SEE = {**RUN, "includes": "a.see"}


@pytest.mark.parametrize(
    ("was", "now", "fell"),
    [
        ((SEE, RUN), (SEE, RUN), False),
        ((SEE, RUN), (SEE, RUN_AND_SEE), True),
        ((SEE, RUN_AND_SEE), (SEE, RUN_AND_SEE), False),
        ((SEE,), (SEE, RUN_AND_SEE), True),
        (({**SEE, "held_from": "editor"}, RUN), ({**SEE, "held_from": "editor"}, RUN_AND_SEE), False),
        (({**SEE, "held_from": None}, RUN), ({**SEE, "held_from": None}, RUN_AND_SEE), True),
        # The first no longer has a holder, which takes something away. The second still falls.
        ((SEE, RUN), ({**SEE, "held_from": None}, {**RUN, "min_role": "viewer"}), True),
        ((SEE, RUN), ({**SEE, "min_role": "gone"}, RUN), True),
    ],
    ids=[
        "nothing", "gives another as well", "gave it already", "a new one gives it", "its holders had it",
        "nobody held it", "one up, one down", "a role that is gone",
    ],
)
def test_a_permission_that_reaches_more_people(was: tuple, now: tuple, fell: bool) -> None:
    assert floors_fell(_permissions(*was), _permissions(*now)) is fell


def test_the_role_that_runs_the_app_is_the_named_one_else_admin_else_the_highest() -> None:
    assert administrator_rank({"roles": ROLES, "administrator": "editor"}) == 20
    assert administrator_rank({"roles": [*ROLES, {"name": "owner", "rank": 40}]}) == 30
    assert administrator_rank({"roles": [{"name": "staff", "rank": 5}, {"name": "owner", "rank": 40}]}) == 40
    assert administrator_rank({}) == 0


def test_the_access_view_says_for_each_role_whether_it_gets_in_and_who_holds_a_right_of_the_framework() -> None:
    from terp.capabilities.audit import AUDIT_READ
    from terp.capabilities.audit.router import module as audit
    from terp.capabilities.users import USERS_READ

    given = (AUDIT_READ.assign(ADMIN, min_role=EDITOR), USERS_READ.assign(EDITOR))
    model = build_access_model(ControlPlane(permissions=PermissionModel(platform=given)), [audit])

    rights = {right["name"]: (right["held_from"], right["min_role"]) for right in model["platform"]}
    assert rights["terp.audit.read"] == ("admin", "editor")
    assert rights["terp.users.read"] == ("editor", None), "a role holds it, so nobody is granted it"
    assert rights["terp.users.manage"] == ("admin", None), "and what the app leaves out is its administrator's"
    listed = next(endpoint for endpoint in model["modules"][0]["endpoints"] if endpoint["methods"] == ["GET"])
    assert [(rung["role"], rung["allowed"], rung["reason"]) for rung in listed["by_role"]] == [
        ("viewer", False, "rank"), ("editor", False, "grant"), ("admin", True, "allowed"),
    ]


