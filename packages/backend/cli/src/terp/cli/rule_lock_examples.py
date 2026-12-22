"""Judge the examples of a table against a field lock.

An example is one save. It cannot show what a lock refuses over several saves of one
transaction, so no criterion here asks for that.
"""

from collections import defaultdict
from typing import NamedTuple

from terp.cli.rule_historical_examples import by_status
from terp.cli.rule_locks import graph_of, states_of
from terp.cli.rule_mutation_evidence import move_outcome


class LockDecision(NamedTuple):
    """What a lock answers to one save, and what decided it."""

    start: str
    #: The protected fields the save changes, in order.
    changed: list[str]
    #: Whether the save moves the state.
    moved: bool
    outcome: str


def lock_decision(lock, graph, example, rows):
    """What *lock* answers to the save of *example*, whose typed values are *rows*.

    ``None`` where the lock is not judged: the example is no update, *graph* or its permission
    refuses the move first, or an old value the answer needs is missing."""
    before, changes, _ = rows
    body = lock["body"]
    state = body["state"]
    if example["operation"] != "update" or state not in before:
        return None
    start = before[state]
    end = changes.get(state, start)
    moved = end != start
    move = {"from": start, "to": end, "grants": example["grants"]}
    if moved and move_outcome(graph["body"], move) != "accepted":
        return None
    given = [field for field in body["fields"] if field in changes]
    changed = [field for field in given if field in before and before[field] != changes[field]]
    if not changed and any(field not in before for field in given):
        return None
    refused = changed and (moved or start not in body["editableIn"])
    return LockDecision(start, changed, moved, "conflict" if refused else "accepted")


def _contradicts(lock, decision, named, observed):
    """Whether an example of the rule *named* cannot expect *observed* beside *lock*."""
    if decision.outcome == "accepted":
        return observed == "conflict" and named["id"] == lock["id"]
    # A lock refuses a save before a row condition does, but a calculation whose result does
    # not fit its column refuses it before the lock.
    return observed == "accepted" or (
        observed == "validation_failed" and named["kind"] != "derived"
    )


def _any_of(names):
    *others, last = names
    return f"{', '.join(others)} or {last}" if others else last


def lock_coverage(lock, rules, checked):
    """One criterion per state of the lock's graph, and the examples the lock contradicts.

    *rules* holds the rules of the lock's table by id, and *checked* the typed examples of all
    of them: an example of another rule can expect the opposite of what the lock answers."""
    graph, body = graph_of(lock, rules), lock["body"]
    state = body["state"]
    matches, issues = defaultdict(list), []
    for example, rows in checked:
        decision = lock_decision(lock, graph, example, rows)
        if decision is None:
            continue
        before, changes, values = rows
        saved = before | changes
        named = rules[example["ruleId"]]
        observed = example["expected"].get("reason", example["expected"]["outcome"])
        if _contradicts(lock, decision, named, observed):
            issues.append(
                dict(
                    ruleId=lock["id"],
                    exampleId=example["id"],
                    exampleRuleId=named["id"],
                    status=example["status"],
                    field=state,
                    **{"from": decision.start},
                    fields=decision.changed,
                    expected=observed,
                    lockDecision=decision.outcome,
                )
            )
        elif (
            named["id"] == lock["id"]
            and observed == decision.outcome
            and decision.changed
            and not decision.moved
            and all(saved.get(name, values[name]) == values[name] for name in values.keys() & lock["reads"])
        ):
            matches[decision.start].append(example)
    criteria = []
    for start in sorted(states_of(graph)):
        editable = start in body["editableIn"]
        criteria.append(
            dict(
                ruleId=lock["id"],
                field=state,
                **{"from": start},
                expected="accepted" if editable else "refused",
                **({} if editable else {"reason": "conflict"}),
                description=f"a change to {_any_of(body['fields'])} while {state} is {start!r}",
                **by_status(matches[start]),
            )
        )
    return criteria, issues
