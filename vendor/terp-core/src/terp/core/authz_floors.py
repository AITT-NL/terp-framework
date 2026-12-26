"""From which rank up a requirement of the recorded surface lets people in (ADR 0209, 0283).

The arithmetic under :mod:`terp.core.authz_changes`: whether a requirement, a policy or a
permission admits nobody it did not admit before. Everything it cannot tell is an answer of
"no", so the change is reported as a widening.
"""

from __future__ import annotations

from typing import Any


def _floor(requirement: object, surface: dict[str, Any]) -> tuple[int, int | None] | None:
    """The lowest rank a requirement admits, and the rank from which it needs no grant.

    The second is ``None`` for a permission no role holds. The whole is ``None`` for a
    requirement that is neither a ``role:`` nor a ``permission:`` of this surface.
    """
    kind, _, name = str(requirement).partition(":")
    ranks = {role["name"]: role["rank"] for role in surface.get("roles", ())}
    if kind == "role":
        return (ranks[name], ranks[name]) if name in ranks else None
    if kind == "permission":
        declared = {item["name"]: item for item in surface.get("permissions", ())}.get(name, {})
        floor = declared.get("min_role")
        return (ranks[floor], ranks.get(declared.get("held_from"))) if floor in ranks else None
    return None


def _requirement_narrows(
    was: object, now: object, baseline: dict[str, Any], current: dict[str, Any]
) -> bool:
    if was == now:
        return True
    old, new = _floor(was, baseline), _floor(now, current)
    if old is None or new is None:
        return False
    # Whoever the new one admits, by a grant too, the old one has to have admitted without one:
    # another permission has other holders, and a role admits its whole rung.
    return old[1] is not None and new[0] >= old[1]


def policy_narrows(
    was: Any, now: Any, baseline: dict[str, Any], current: dict[str, Any]
) -> bool:
    if was == now or now is None:
        return True  # no policy refuses every caller
    if was is None:
        return False
    if now.get("public"):
        return bool(was.get("public")) and not (
            now.get("allows_public_writes") and not was.get("allows_public_writes")
        )
    if was.get("public"):
        return True
    if was.get("authenticated") and not now.get("authenticated"):
        return False
    return all(
        _requirement_narrows(was.get(tier), now.get(tier), baseline, current)
        for tier in ("read", "write")
    )


def floors_fell(baseline: dict[str, Any], current: dict[str, Any]) -> bool:
    """Whether a permission declared on both sides now has a lower floor (or one unknown).

    Its floor is ``min_role``, and ``held_from`` is a second one: from there up nobody needs the
    grant. A permission that gets one, or a lower one, lets people in who needed the grant. One
    that gives another as well from now on (``includes``) lets its own holders in there, unless a
    role held that one for all of them already.
    """
    before = {item["name"]: item for item in baseline.get("permissions", ())}
    after = {item["name"]: item for item in current.get("permissions", ())}
    old_ranks = {role["name"]: role["rank"] for role in baseline.get("roles", ())}
    new_ranks = {role["name"]: role["rank"] for role in current.get("roles", ())}
    for name, now in after.items():
        inner = now.get("includes")
        if inner in before and before.get(name, {}).get("includes") != inner:
            held, admits = old_ranks.get(before[inner].get("held_from")), new_ranks.get(now["min_role"])
            if held is None or admits is None or admits < held:
                return True
    for name in before.keys() & after.keys():
        for floor in ("min_role", "held_from"):
            was, now = before[name].get(floor), after[name].get(floor)
            if floor == "held_from" and now is None:
                continue
            old, new = old_ranks.get(was), new_ranks.get(now)
            if old is None or new is None or new < old:
                return True
    return False


def administrator_rank(surface: dict[str, Any]) -> int:
    """The rank of the role that runs the app: the one it names, else ``admin``, else the highest."""
    ranks = {role["name"]: role["rank"] for role in surface.get("roles", ())}
    return ranks.get(surface.get("administrator") or "admin", max(ranks.values(), default=0))


__all__ = ["administrator_rank", "floors_fell", "policy_narrows"]
