"""Deterministic single edits to a rule record for the advisory pilot."""

from dataclasses import dataclass
from decimal import Context, Decimal, localcontext


from terp.cli.rule_decimal_examples import decimal_column
from terp.core._rule_expressions import _quantize


@dataclass(frozen=True)
class Edit:
    name: str
    body: dict


def _nodes(node, path=()):
    yield path, node
    for side in ("left", "right", "arg"):
        if side in node:
            yield from _nodes(node[side], (*path, side))


def _replace(tree, path, replacement):
    if not path:
        return replacement
    side, *rest = path
    return {**tree, side: _replace(tree[side], rest, replacement)}


def _alternatives(node, rule):
    op = node["op"]
    if op in ("<=", ">="):
        opposite = ">=" if op == "<=" else "<="
        yield "exclusive", dict(op="not", arg={**node, "op": opposite})
        field = node["left"]["name"]
        column = decimal_column(field, rule["columns"][field])
        with localcontext(Context(prec=32)):
            for step in (-1, 1):
                value = Decimal(node["right"]["value"]) + step
                if column.decimal(value) is not None:
                    yield (
                        f"limit{step:+d}",
                        {**node, "right": dict(op="decimal", value=format(value, "f"))},
                    )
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
    root = "formula" if rule["kind"] == "derived" else "condition"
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
    field = node["left"]["name"]
    literal = node["right"]["value"]
    if op in ("==", "!="):
        return ("equal", (op == "!=") != negated, field, literal)
    with localcontext(Context(prec=32)):
        ticks = int(Decimal(literal).scaleb(columns[field]["scale"]))
    if negated:
        return (">=", field, ticks + 1) if op == "<=" else ("<=", field, ticks - 1)
    return (op, field, ticks)


def normal_form(rule, body):
    if "formula" in body:
        terms, _ = _formula_key(body["formula"], rule["columns"])
        return tuple(sorted(terms.items()))
    if "moves" in body:
        return tuple(
            sorted(
                (m["from"], m["to"], m.get("permission", ""))
                for m in body["moves"]
                if m["from"] != m["to"]
            )
        )
    return _condition_key(body["condition"], rule["columns"])
