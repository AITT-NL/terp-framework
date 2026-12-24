"""Deterministic single edits to a rule record for the advisory pilot."""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Context, localcontext

from terp.cli.rule_decimal_examples import decimal_column
from terp.cli.rule_kinds import unhandled_kind
from terp.cli.rule_steps import literal_node, literal_value, moved_column, other_column, shifted
from terp.core._rule_expressions import _quantize

_FLIP = {"<": "<=", "<=": "<", ">": ">=", ">=": ">"}
_REVERSE = {"<": ">", "<=": ">=", ">": "<", ">=": "<="}
_EPOCH = datetime(1970, 1, 1, tzinfo=UTC)


@dataclass(frozen=True)
class Edit:
    name: str
    body: dict


def _nodes(node, path=()):
    yield path, node
    if node["op"] in _FLIP:
        return  # _ordered edits a comparison as a whole, a distance's sum included
    for side in ("left", "right", "arg"):
        if side in node:
            yield from _nodes(node[side], (*path, side))


def _replace(tree, path, replacement):
    if not path:
        return replacement
    side, *rest = path
    return {**tree, side: _replace(tree[side], rest, replacement)}


def _ordered(node, rule):
    """A bound's mutants: inclusive against exclusive, the limit a step either way and the
    direction reversed; a column comparison's: inclusive against exclusive, its distance a
    day either way if it has one, and its operands swapped (ADR 0241, ADR 0271)."""
    op, right = node["op"], node["right"]
    other, days = other_column(right)
    if other:
        yield "exclusive" if op in ("<=", ">=") else "inclusive", {**node, "op": _FLIP[op]}
        if days:
            for step in (-1, 1):
                yield f"days{step:+d}", {**node, "right": moved_column(other, days + step)}
        left = moved_column(other, 0)
        yield "swap", {**node, "left": left, "right": moved_column(node["left"]["name"], days)}
        return
    if op in ("<=", ">=") and right["op"] == "decimal":
        # A decimal bound keeps the exclusive form it had before the other types joined
        # it: the negated opposite, which has the normal form of the strict operator.
        opposite = ">=" if op == "<=" else "<="
        yield "exclusive", dict(op="not", arg={**node, "op": opposite})
    else:
        yield "exclusive" if op in ("<=", ">=") else "inclusive", {**node, "op": _FLIP[op]}
    field = node["left"]["name"]
    column = rule["columns"][field]
    limit = literal_value(right)
    for step in (-1, 1):
        if right["op"] == "decimal":
            with localcontext(Context(prec=32)):
                value = limit + step
            moved = value if decimal_column(field, column).decimal(value) is not None else None
        else:
            moved = shifted(limit, column, step)
        if moved is not None:
            yield f"limit{step:+d}", {**node, "right": literal_node(moved, column)}
    yield "reverse", {**node, "op": _REVERSE[op]}


def _alternatives(node, rule):
    op = node["op"]
    if op in _FLIP:
        yield from _ordered(node, rule)
    elif op in ("==", "!="):
        yield "invert", {**node, "op": "!=" if op == "==" else "=="}
    elif op == "is_null":
        yield "invert", dict(op="not", arg=node)
    elif op in ("-", "*"):
        yield "swap", {**node, "op": "+"}
        yield "drop-left", node["right"]
        yield "drop-right", node["left"]
    elif op == "round":
        for step in (-1, 1):
            yield f"places{step:+d}", {**node, "places": node["places"] + step}


def _moves(body):
    moves = body["moves"]
    edges = {(m["from"], m["to"]) for m in moves}
    states = sorted({body["initial"]}.union(*edges))
    for i, move in enumerate(moves):
        yield Edit(f"moves.{i}.remove", {**body, "moves": moves[:i] + moves[i + 1 :]})
        if "permission" in move:
            public = {key: value for key, value in move.items() if key != "permission"}
            yield Edit(
                f"moves.{i}.drop-grant",
                {**body, "moves": [*moves[:i], public, *moves[i + 1 :]]},
            )
    # One missing edge in the declared vocabulary. A one-state or complete graph
    # can still acquire an unintended destination outside that vocabulary.
    absent = next(
        ((a, b) for a in states for b in states if a != b and (a, b) not in edges), None
    )
    if absent is None:
        known = set(states)
        new = next(
            chr(n)
            for n in range(33, 0x110000)
            if chr(n).isprintable() and chr(n) not in known
        )
        absent = (body["initial"], new)
    start, end = absent
    yield Edit("moves.add", {**body, "moves": [*moves, {"from": start, "to": end}]})


def edits(rule):
    body = rule["body"]
    if rule["kind"] == "transitions":
        yield from _moves(body)
        return
    root = {"derived": "formula", "invariant": "condition"}.get(rule["kind"])
    if root is None:
        raise unhandled_kind(rule, "Rule mutation")
    for path, node in _nodes(body[root]):
        for label, replacement in _alternatives(node, rule):
            name = ".".join((root, *path, label))
            yield Edit(name, {**body, root: _replace(body[root], path, replacement)})


def formula_value(expr, row, context):
    op = expr["op"]
    if op == "col":
        return row[expr["name"]]
    if op == "round":
        return _quantize(
            formula_value(expr["arg"], row, context),
            expr["places"],
            expr["mode"],
            context,
        )
    a = formula_value(expr["left"], row, context)
    b = formula_value(expr["right"], row, context)
    return {"+": context.add, "-": context.subtract, "*": context.multiply}[op](a, b)


def _formula_key(expr, columns):
    """Integer linear combinations of uninterpreted terms, with a safe scale bound."""
    op = expr["op"]
    if op == "col":
        name = expr["name"]
        return {("col", name): 1}, columns[name]["scale"]
    if op == "round":
        terms, scale = _formula_key(expr["arg"], columns)
        if scale <= expr["places"]:
            return terms, scale
        return {
            ("round", tuple(sorted(terms.items())), expr["places"], expr["mode"]): 1
        }, expr["places"]
    a, sa = _formula_key(expr["left"], columns)
    b, sb = _formula_key(expr["right"], columns)
    if op == "*":
        return {("*", tuple(sorted(a.items())), tuple(sorted(b.items()))): 1}, sa + sb
    for key, coefficient in b.items():
        a[key] = a.get(key, 0) + (coefficient if op == "+" else -coefficient)
    return {key: v for key, v in a.items() if v}, max(sa, sb)


def _condition_key(node, columns, negated=False):
    op = node["op"]
    if op == "not":
        return _condition_key(node["arg"], columns, not negated)
    if op in ("and", "or"):
        return (
            op,
            negated,
            _condition_key(node["left"], columns),
            _condition_key(node["right"], columns),
        )
    if op == "is_null":
        return (op, negated, node["arg"]["name"])
    field, right = node["left"]["name"], node["right"]
    if op in ("==", "!="):
        return ("equal", (op == "!=") != negated, field, right["value"])
    other, days = other_column(right)
    if other:
        # left OP right as smaller <= or < larger + days; negation swaps both sides, the sign
        # of the days and strictness.
        smaller, larger = (field, other) if op in ("<", "<=") else (other, field)
        days = days if op in ("<", "<=") else -days
        strict = op in ("<", ">")
        if negated:
            smaller, larger, days, strict = larger, smaller, -days, not strict
        if strict and columns[field]["type"] == "date":
            strict, days = False, days - 1  # as for a bound: the inclusive one a step inside
        return ("<" if strict else "<=", smaller, larger, days)
    ticks = _ticks(right, columns[field])
    # A strict bound is the inclusive one a step inside it.
    if op in ("<", ">"):
        op, ticks = ("<=", ticks - 1) if op == "<" else (">=", ticks + 1)
    if negated:
        return (">=", field, ticks + 1) if op == "<=" else ("<=", field, ticks - 1)
    return (op, field, ticks)


def _ticks(literal, column):
    """A literal as a count of its column's steps, so equal bounds have equal keys."""
    value = literal_value(literal)
    if literal["op"] == "decimal":
        with localcontext(Context(prec=32)):
            return int(value.scaleb(column["scale"]))
    if literal["op"] == "date":
        return value.toordinal()
    if literal["op"] == "datetime":
        return (value - _EPOCH) // timedelta(microseconds=1)
    return value


def normal_form(rule, body):
    if rule["kind"] == "derived":
        terms, _ = _formula_key(body["formula"], rule["columns"])
        return tuple(sorted(terms.items()))
    if rule["kind"] == "transitions":
        return tuple(
            sorted(
                (m["from"], m["to"], m.get("permission", ""))
                for m in body["moves"]
                if m["from"] != m["to"]
            )
        )
    if rule["kind"] == "invariant":
        return _condition_key(body["condition"], rule["columns"])
    raise unhandled_kind(rule, "Rule mutation")
