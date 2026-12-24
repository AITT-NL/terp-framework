"""A declared rule in words, for ``terp inspect schema`` and for the review of a change."""

from __future__ import annotations

import json
from collections.abc import Iterable, Iterator, Mapping
from typing import Any

from terp.cli.rule_kinds import unhandled_kind
from terp.cli.rule_locks import Rule, accesses, graph_of

_EFFECTS = {"looser": "Looser", "stricter": "Stricter", "other": "Changed", "new_state": "New state"}


def formula_text(node: dict) -> str:
    if node["op"] == "col":
        return node["name"]
    if node["op"] == "round":
        return f"round({formula_text(node['arg'])}, places={node['places']}, mode={node['mode']})"
    if node["op"] != "-":
        return json.dumps(node, ensure_ascii=False, sort_keys=True)
    # Preserve the expression tree when a subtraction is the right operand.
    left, right = node["left"], node["right"]
    rhs = formula_text(right)
    if right["op"] == "-":
        rhs = f"({rhs})"
    return f"{formula_text(left)} - {rhs}"


def condition_text(node: dict) -> str:
    op = node["op"]
    if op in ("and", "or"):
        return f"({condition_text(node['left'])} {op} {condition_text(node['right'])})"
    if op == "not":
        return f"not ({condition_text(node['arg'])})"
    if op == "is_null":
        return f"{condition_text(node['arg'])} is null"
    if op in ("==", "!=", "<", "<=", ">", ">="):
        return f"{condition_text(node['left'])} {op} {condition_text(node['right'])}"
    if op == "col":
        return node["name"]
    if op in ("+", "-") and node["right"]["op"] == "integer":
        days = node["right"]["value"]
        return f"{condition_text(node['left'])} {op} {days} day{'' if days == 1 else 's'}"
    if op == "text":
        return repr(node["value"])
    if op in ("decimal", "integer", "date", "datetime"):
        return str(node["value"])
    return json.dumps(node, ensure_ascii=False, sort_keys=True)


def listed(names: Iterable[str], last: str = "and") -> str:
    *others, final = names
    return f"{', '.join(others)} {last} {final}" if others else final


def body_text(rule: Rule) -> str:
    """What the rule holds a write to, on one line."""
    kind, body = rule["kind"], rule["body"]
    if kind == "invariant":
        return condition_text(body["condition"])
    if kind == "derived":
        return f"{body['target']} = {formula_text(body['formula'])}"
    if kind == "transitions":
        return json.dumps(body, ensure_ascii=False, sort_keys=True)
    if kind == "locked_fields":
        states = listed(map(repr, body["editableIn"]), "or")
        return f"{listed(body['fields'])} can change only while {body['state']} is {states}"
    raise unhandled_kind(rule, "The rule review")


def rule_lines(rule: Rule, rules: Mapping[str, Rule]) -> Iterator[str]:
    """The same with what a reader must know beside it. *rules* holds the rules of the table."""
    kind, body = rule["kind"], rule["body"]
    if kind == "transitions":
        yield f"{body['column']} starts as {body['initial']!r}"
        for move in body["moves"]:
            grant = f" requires {move['permission']}" if "permission" in move else ""
            yield f"{move['from']!r} → {move['to']!r}{grant}"
        return
    yield body_text(rule)
    if kind == "locked_fields":
        graph = graph_of(rule, rules)
        yield f"A change to {'them' if len(body['fields']) > 1 else 'it'} and a move of {body['state']} need separate transactions"
        yield "The lock does not stop the row from being deleted or archived"
        if graph["body"]["initial"] not in body["editableIn"]:
            yield f"Creating a row sets the value{'s' if len(body['fields']) > 1 else ''}, in {graph['body']['initial']!r}"
        for state, access in sorted(accesses(graph, body["editableIn"]).items()):
            if access["when"] != "now":
                yield f"{state!r}: {access_text(access)}"


def access_text(access: Mapping[str, Any]) -> str:
    """When a field can change, in the words of the contract's three accesses."""
    if access["when"] == "now":
        return "can change"
    if access["when"] == "never":
        return "fixed, no move leads to a state that allows it"
    ways = [listed(way) for way in access["permissions"] if way]
    return "after a move to a state that allows it" + (f", which requires {', or '.join(ways)}" if ways else "")


def lock_change_text(change: Mapping[str, Any]) -> str:
    where = f"while {change['stateColumn']} is {change['state']!r}: {', '.join(change['fields'])} on {change['table']}"
    before = f"{access_text(change['before'])} → " if change["before"] else ""
    return f"{_EFFECTS[change['effect']]} {where}: {before}{access_text(change['after'])}."
