"""What a field lock means to a reader: the locks no app can have, and when each field can change.

The contract defines both ("A lock on fields" in its business-rules page), and its
``locked-fields.fixtures.json`` holds the cases this module answers.
"""

from __future__ import annotations

import json
from collections import defaultdict
from collections.abc import Iterable, Mapping
from typing import Any

type Rule = Mapping[str, Any]
#: The permissions of the shortest ways back, none of them a superset of another.
type _Ways = frozenset[frozenset[str]]

NOW = {"when": "now"}


def locks_of(rules: Iterable[Rule]) -> list[Rule]:
    return [rule for rule in rules if rule["kind"] == "locked_fields"]


def _graphs(rules: Iterable[Rule], table: str, column: str) -> list[Rule]:
    return [
        rule
        for rule in rules
        if rule["kind"] == "transitions" and (rule["table"], rule["body"]["column"]) == (table, column)
    ]


def graph_of(lock: Rule, rules: Mapping[str, Rule]) -> Rule:
    """The transitions rule of the lock's state column. A checked surface holds exactly one."""
    (key,) = lock["dependencies"]
    return rules[key]


def states_of(graph: Rule) -> set[str]:
    body = graph["body"]
    return {body["initial"], *(move[end] for move in body["moves"] for end in ("from", "to"))}


def same_lock(change: Mapping[str, Any], lock: Rule) -> bool:
    """Whether an entry of :func:`lock_changes` speaks about a field of *lock*."""
    place = change["table"], change["stateColumn"]
    return place == (lock["table"], lock["body"]["state"]) and not set(change["fields"]).isdisjoint(lock["body"]["fields"])


def check_locks(rules: Mapping[str, Rule]) -> None:
    """Refuse a surface with a lock that no app can declare. Its schema compares no two rules."""
    for key, lock in rules.items():
        if lock["kind"] == "locked_fields" and (problem := _problem(lock, rules)):
            raise ValueError(f"{key} is no field lock an app can declare: {problem}")


def _problem(lock: Rule, rules: Mapping[str, Rule]) -> str | None:
    body, columns, table = lock["body"], lock["columns"], lock["table"]
    state, fields, editable = body["state"], set(body["fields"]), set(body["editableIn"])
    graphs = _graphs(rules.values(), table, state)
    if len(graphs) != 1:
        return f"it needs one transitions rule on {table}.{state}, and there are {len(graphs)}"
    graph = graphs[0]
    if lock["dependencies"] != {graph["id"]: graph["contentHash"]}:
        return f"its dependencies are not {graph['id']} at the revision this surface holds"
    states = states_of(graph)
    if unknown := editable - states:
        return f"{graph['id']} has no state {', '.join(sorted(unknown))}"
    if editable == states:
        return f"its fields can change in every state of {graph['id']}"
    for rule in rules.values():
        if rule["table"] != table:
            continue
        moved = {rule["body"]["column"]} if rule["kind"] == "transitions" else set()
        if taken := fields & (moved | set(rule["writes"])):
            return f"{rule['id']} already sets {', '.join(sorted(taken))}"
    if lock["reads"] != sorted({state, *fields}) or columns.keys() != set(lock["reads"]):
        return "its reads and columns are not its state column and its fields, in order"
    if any(body[part] != sorted(body[part]) for part in ("editableIn", "fields")):
        return "its states and fields are not in order"
    if columns[state]["type"] != "text" or columns[state]["nullable"]:
        return f"its state column {state} is not a text that needs a value"
    if moments := sorted(name for name in fields if columns[name]["type"] == "datetime"):
        return f"it protects the datetime {', '.join(moments)}"
    return None


def _smallest(ways: Iterable[frozenset[str]]) -> _Ways:
    distinct = set(ways)
    return frozenset(way for way in distinct if not any(other < way for other in distinct))


def ways_back(graph: Rule, editable: Iterable[str]) -> dict[str, _Ways]:
    """For each locked state, the permissions every shortest way to an editable state needs.

    A fixed point over the moves, so a graph with many paths costs no more than its moves."""
    here = states_of(graph) & set(editable)
    ways: dict[str, _Ways] = {
        state: frozenset({frozenset()} if state in here else ()) for state in states_of(graph)
    }
    locked = [move for move in graph["body"]["moves"] if move["from"] not in here]
    moving = True
    while moving:
        moving = False
        for move in locked:
            needed = {move["permission"]} if "permission" in move else set()
            start = move["from"]
            found = _smallest([*ways[start], *(way | needed for way in ways[move["to"]])])
            if found != ways[start]:
                ways[start], moving = found, True
    return {state: found for state, found in ways.items() if state not in here}


def accesses(graph: Rule, editable: Iterable[str] | None) -> dict[str, dict[str, Any]]:
    """When a field that can change in the *editable* states can change, for each state of *graph*.

    ``None`` stands for a field that no lock names, which can change in every state."""
    if editable is None:
        return dict.fromkeys(states_of(graph), NOW)
    found = dict.fromkeys(states_of(graph), NOW)
    for state, ways in ways_back(graph, editable).items():
        permissions = sorted(sorted(way) for way in ways)
        found[state] = {"when": "after_move", "permissions": permissions} if ways else {"when": "never"}
    return found


class _Surface:
    """One side of a comparison: the locks and calculations of each table."""

    def __init__(self, rules: Mapping[str, Rule]) -> None:
        self.graphs = {
            (rule["table"], rule["body"]["column"]): rule
            for _, rule in sorted(rules.items())
            if rule["kind"] == "transitions"
        }
        self.inputs = {
            (rule["table"], column): rule["reads"]
            for rule in rules.values()
            if rule["kind"] == "derived"
            for column in rule["writes"]
        }
        self.locks: dict[tuple[str, str, str], list[frozenset[str]]] = defaultdict(list)
        self.fields: dict[str, set[str]] = defaultdict(set)
        for table, column in self.inputs:
            self.fields[table].add(column)
        for lock in locks_of(rules.values()):
            for field in lock["body"]["fields"]:
                self.locks[lock["table"], lock["body"]["state"], field].append(frozenset(lock["body"]["editableIn"]))
                self.fields[lock["table"]].add(field)

    def editable(
        self, table: str, column: str, field: str, within: frozenset[str] = frozenset()
    ) -> frozenset[str] | None:
        """The states of *column* in which *field* can change, or None for every state.

        *within* holds the calculations that led here, so a record with a loop still ends."""
        if (table, field) in self.inputs and field not in within:
            reads = self.inputs[table, field]
            inputs = [self.editable(table, column, name, within | {field}) for name in reads]
            return None if None in inputs else frozenset().union(*inputs)
        allowed = self.locks.get((table, column, field))
        return frozenset.intersection(*allowed) if allowed else None


def _covers(wide: Mapping[str, Any], narrow: Mapping[str, Any]) -> bool:
    """Whether whoever can change a field under *narrow* can also do so under *wide*."""
    if "now" in (wide["when"], narrow["when"]):
        return wide["when"] == "now"
    return all(
        any(set(way) <= set(needed) for way in wide.get("permissions", ()))
        for needed in narrow.get("permissions", ())
    )


def _effect(before: Mapping[str, Any] | None, after: Mapping[str, Any]) -> str:
    if before is None:
        return "new_state"
    more, less = _covers(after, before), _covers(before, after)
    return "other" if more == less else "looser" if more else "stricter"


def lock_changes(previous: Mapping[str, Rule], current: Mapping[str, Rule]) -> list[dict[str, Any]]:
    """How the states in which fields can change differ between two surfaces of one app.

    It reads the whole surface, because a new move, a second lock or another input of a
    calculated column can change that while a lock's own record says the same."""
    old, new = _Surface(previous), _Surface(current)
    changes = []
    for (table, column), before in sorted(old.graphs.items()):
        after = new.graphs.get((table, column), before)
        moved = defaultdict(list)
        for field in sorted(old.fields[table] | new.fields[table]):
            sides = old.editable(table, column, field), new.editable(table, column, field)
            was, now = accesses(before, sides[0]), accesses(after, sides[1])
            if all(access == NOW for access in (*was.values(), *now.values())):
                continue
            for state in now:
                if was.get(state) != now[state]:
                    moved[state, json.dumps([was.get(state), now[state]])].append(field)
        for (state, pair), fields in moved.items():
            was, now = json.loads(pair)
            changes.append(
                {
                    "table": table,
                    "stateColumn": column,
                    "state": state,
                    "fields": fields,
                    "before": was,
                    "after": now,
                    "effect": _effect(was, now),
                }
            )
    return sorted(changes, key=lambda c: (c["table"], c["stateColumn"], c["state"], c["fields"]))
