"""A lock on fields: the published cases agree with the page's prose.

``docs/business-rules.md``, section "A lock on fields", says what a lock accepts, which locks a
reader refuses and what a comparison of two surfaces reports. ``locked-fields.fixtures.json`` holds
the cases every reader runs. This is the spec's half: a small reference reader, written from the
page alone, gives every case the published outcome. A reader that disagrees with a case disagrees
with the page.
"""

from __future__ import annotations

import json
from decimal import Decimal

import pytest
from schema_subset import _validate
from terp_spec import spec_dir
from test_business_rules import digest_of


def _load(name):
    return json.loads((spec_dir() / name).read_text(encoding="utf-8"))


_CASES = _load("locked-fields.fixtures.json")
_RULES = _CASES["rules"]


def _named(part):
    return [pytest.param(case, id=case["name"]) for case in _CASES[part]]


def _surface(names):
    return [_RULES[name] for name in names]


def _locks(rules):
    return [rule for rule in rules if rule["kind"] == "locked_fields"]


def _graphs(rules, table, column):
    found = [r for r in rules if (r["kind"], r["table"], r["body"].get("column")) == ("transitions", table, column)]
    return sorted(found, key=lambda rule: rule["id"])


def _states(graph):
    return {graph["body"]["initial"], *(move[end] for move in graph["body"]["moves"] for end in ("from", "to"))}


def test_the_records_pass_the_schema_with_their_own_digests():
    schema = _load("rules-declaration.schema.json")
    for name, rule in _RULES.items():
        assert not _validate({"schemaVersion": 1, "rules": [rule]}, schema, "root"), name
        assert rule["contentHash"] == digest_of("rule", rule), name
    used = {name for part in ("decisions", "impossible") for case in _CASES[part] for name in case["rules"]}
    used |= {name for case in _CASES["comparisons"] for side in ("before", "after") for name in case[side]}
    assert used == set(_RULES)
    assert {rule["semanticsVersion"] for rule in _locks(_RULES.values())} == {_CASES["semanticsVersion"]}


# What a lock accepts


class _Refused(Exception):
    pass


class _Invalid(Exception):
    pass


def _value(column, value):
    return Decimal(value) if column["type"] == "decimal" and value is not None else value


def _fits(column, value):
    if column["type"] == "integer" and value is not None:
        return abs(value) < 2**53
    if column["type"] != "decimal" or value is None:
        return True
    number = Decimal(value)
    return number == round(number, column["scale"]) and abs(number) < 10 ** (column["precision"] - column["scale"])


def _save(rules, row, seen, changes):
    """The row after one save. ``seen`` holds, per lock, what this transaction did to the row."""
    after = {**(row or {}), **changes}
    for graph in (rule for rule in rules if rule["kind"] == "transitions" and row is not None):
        old, new = row[graph["body"]["column"]], after[graph["body"]["column"]]
        if old != new and (old, new) not in {(move["from"], move["to"]) for move in graph["body"]["moves"]}:
            raise _Refused(graph["id"])
    for lock in _locks(rules):
        state, history = lock["body"]["state"], seen.setdefault(lock["id"], set())
        changed = [
            field
            for field in lock["body"]["fields"]
            if row is None
            or _value(lock["columns"][field], row.get(field)) != _value(lock["columns"][field], after.get(field))
        ]
        if not all(_fits(lock["columns"][field], after.get(field)) for field in changed):
            raise _Invalid
        edited, moved = bool(changed), row is not None and row[state] != after[state]
        history |= {name for name, happened in (("edit", edited), ("move", moved)) if happened}
        if len(history) == 2 or (row is not None and edited and row[state] not in lock["body"]["editableIn"]):
            raise _Refused(lock["id"])
    return after


def _copy(seen):
    return {lock: set(history) for lock, history in seen.items()}


def _run(steps, rules, row, seen):
    """The row after *steps*, and the refusals that the program ignored and that stay."""
    ignored = []
    for step in steps:
        if "savepoint" in step:
            inner = _copy(seen)
            if "refusedBy" in step:  # The refusal goes when the savepoint is rolled back.
                assert _end(step["savepoint"], rules, row, inner) == ("refused", step["refusedBy"])
                assert not step["released"]
                continue
            result, left = _run(step["savepoint"], rules, row, inner)
            if step["released"]:
                row, seen, ignored = result, inner, ignored + left
        elif "refusedBy" in step:  # The program goes on, and the refusal stays.
            assert _end([{"update": step["update"]}], rules, row, seen) == ("refused", step["refusedBy"])
            ignored.append(step["refusedBy"])
        elif "delete" in step:
            row, seen = None, {}
        else:
            changes = step.get("update") or {
                **step["create"],
                **{r["body"]["column"]: r["body"]["initial"] for r in rules if r["kind"] == "transitions"},
            }
            row = _save(rules, row, seen, changes)
    return row, ignored


def _end(steps, rules, row, seen):
    """The outcome of these steps, and the rule that refuses the last save or one that the program ignored."""
    try:
        ignored = _run(steps, rules, row, _copy(seen))[1]
    except (_Refused, _Invalid) as refusal:
        _run(steps[:-1], rules, row, _copy(seen))  # Only the last save is refused.
        return ("refused", str(refusal)) if isinstance(refusal, _Refused) else ("invalid", None)
    return ("refused", ignored[0]) if ignored else ("accepted", None)


@pytest.mark.parametrize("case", _named("decisions"))
def test_a_transaction_ends_as_published(case):
    ended = _end(case["steps"], _surface(case["rules"]), case["stored"], {})
    assert ended == (case["outcome"], case.get("refusedBy"))


# Which locks a reader refuses


def _possible(lock, rules):
    body, columns = lock["body"], lock["columns"]
    graphs = _graphs(rules, lock["table"], body["state"])
    if len(graphs) != 1 or lock["dependencies"] != {graphs[0]["id"]: graphs[0]["contentHash"]}:
        return False
    peers = [r for r in rules if r["table"] == lock["table"]]
    taken = {name for r in peers for name in (*r["writes"], r["body"].get("column"))} | {body["state"]}
    return (
        set(body["editableIn"]) < _states(graphs[0])
        and not taken & set(body["fields"])
        and lock["reads"] == sorted([body["state"], *body["fields"]])
        and set(columns) == set(lock["reads"])
        and all(body[key] == sorted(body[key]) for key in ("editableIn", "fields"))
        and (columns[body["state"]]["type"], columns[body["state"]]["nullable"]) == ("text", False)
        and all(column["type"] != "datetime" for column in columns.values())
    )


@pytest.mark.parametrize("case", _named("impossible"))
def test_a_reader_refuses_a_lock_that_cannot_exist(case):
    rules = _surface(case["rules"])
    assert not all(_possible(lock, rules) for lock in _locks(rules))


def test_every_other_published_lock_can_exist():
    surfaces = [_surface(case["rules"]) for case in _CASES["decisions"]]
    surfaces += [_surface(case[side]) for case in _CASES["comparisons"] for side in ("before", "after")]
    surfaces += [case["document"]["rules"] for case in _load("rules-declaration.fixtures.json") if case["valid"]]
    assert all(_possible(lock, rules) for rules in surfaces for lock in _locks(rules))


# What changed between two surfaces


def _editable(rules, table, column, field):
    """The states in which *field* can change, or None for every state."""
    for rule in rules:
        if rule["table"] == table and field in rule["writes"]:
            inputs = [_editable(rules, table, column, name) for name in rule["reads"]]
            return None if None in inputs else frozenset().union(*inputs)
    allowed = [
        frozenset(lock["body"]["editableIn"])
        for lock in _locks(rules)
        if (lock["table"], lock["body"]["state"]) == (table, column) and field in lock["body"]["fields"]
    ]
    return frozenset.intersection(*allowed) if allowed else None


def _ways(graph, state, editable, passed=()):
    """The permissions of every way from *state* to an editable one."""
    for move in graph["body"]["moves"]:
        if move["from"] == state and move["to"] not in (state, *passed):
            own = {move["permission"]} if "permission" in move else set()
            if move["to"] in editable:
                yield frozenset(own)
            else:
                yield from (rest | own for rest in _ways(graph, move["to"], editable, (*passed, state)))


def _access(graph, state, editable):
    if editable is None or state in editable:
        return {"when": "now"}
    ways = set(_ways(graph, state, editable))
    smallest = sorted(sorted(way) for way in ways if not any(other < way for other in ways))
    return {"when": "after_move", "permissions": smallest} if smallest else {"when": "never"}


def _covers(wide, narrow):
    """Whether everybody who can change the fields under *narrow* can do so under *wide*."""
    if "now" in (wide["when"], narrow["when"]):
        return wide["when"] == "now"
    return all(any(set(w) <= set(n) for w in wide.get("permissions", ())) for n in narrow.get("permissions", ()))


def _effect(before, after):
    if before is None:
        return "new_state"
    return {(True, False): "looser", (False, True): "stricter", (False, False): "other"}[
        _covers(after, before), _covers(before, after)
    ]


def _changes(before, after):
    grouped = {}
    for table, column in {(r["table"], r["body"]["column"]) for r in before if r["kind"] == "transitions"}:
        graph = _graphs(before, table, column)[-1]
        now = (_graphs(after, table, column) or [graph])[-1]
        fields = {
            name
            for rule in (*before, *after)
            if rule["table"] == table and rule["kind"] in ("locked_fields", "derived")
            for name in (*rule["writes"], *rule["body"].get("fields", ()))
        }
        for field in fields:
            sides = _editable(before, table, column, field), _editable(after, table, column, field)
            old = {state: _access(graph, state, sides[0]) for state in _states(graph)}
            new = {state: _access(now, state, sides[1]) for state in _states(now)}
            if all(access == {"when": "now"} for access in (*old.values(), *new.values())):
                continue
            for state in new:
                pair = [old.get(state), new[state]]
                if pair[0] != pair[1]:
                    grouped.setdefault((table, column, state, json.dumps(pair)), []).append(field)
    entries = [
        {"table": table, "stateColumn": column, "state": state, "fields": sorted(fields),
         "before": json.loads(pair)[0], "after": json.loads(pair)[1], "effect": _effect(*json.loads(pair))}
        for (table, column, state, pair), fields in grouped.items()
    ]
    return sorted(entries, key=lambda e: (e["table"], e["stateColumn"], e["state"], e["fields"]))


@pytest.mark.parametrize("case", _named("comparisons"))
def test_a_comparison_reports_what_changed_for_the_fields(case):
    assert _changes(_surface(case["before"]), _surface(case["after"])) == case["changes"]
