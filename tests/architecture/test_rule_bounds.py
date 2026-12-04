"""The verifier can prove when two inclusive limits on one column exclude each other."""

import json
import os
import py_compile
import shutil
from decimal import Decimal
from itertools import product
from pathlib import Path

from terp.cli.rule_bounds import _compare_bounds, verify_bounds
from terp.cli.verify import run_verify_command

from .test_rules_surface_review import cli


def bound(name, operator, value, *, table="sales.quote", field="discount_pct", scale=2):
    return {
        "id": name,
        "kind": "invariant",
        "table": table,
        "columns": {field: {"type": "decimal", "scale": scale}},
        "body": {
            "condition": {
                "op": operator,
                "left": {"op": "col", "name": field},
                "right": {"op": "decimal", "value": value},
            }
        },
    }


def test_tightest_pair_per_table_and_column_in_stable_order():
    cases = [
        bound("quote.floor.z", ">=", "25.01"),
        bound("quote.floor.a", ">=", "25.010"),
        bound("quote.loose", ">=", "-5"),
        bound("quote.ceiling", "<=", "2.5e1"),
        bound("quote.other", "<=", "-40", field="fee"),
        bound("other.ceiling", "<=", "-50", table="other.quote"),
        bound("fine.floor", ">=", "-0.000000000000001", table="fine", scale=15),
        bound("fine.ceiling", "<=", "-0.000000000000002", table="fine", scale=15),
    ]
    rules = {r["id"]: r for r in cases}
    checked, undecided, conflicts = _compare_bounds(rules)
    assert checked == sorted(rules) and not undecided
    assert [(c["table"], c["field"], c["floor"], c["ceiling"]) for c in conflicts] == [
        (
            "fine",
            "discount_pct",
            {"ruleId": "fine.floor", "value": "-0.000000000000001"},
            {"ruleId": "fine.ceiling", "value": "-0.000000000000002"},
        ),
        (
            "sales.quote",
            "discount_pct",
            {"ruleId": "quote.floor.a", "value": "25.01"},
            {"ruleId": "quote.ceiling", "value": "25.00"},
        ),
    ]
    assert _compare_bounds(dict(reversed(rules.items())))[2] == conflicts


def test_compare_every_pair_against_the_storable_column_values():
    # NUMERIC(1,1) has just nineteen values, so enumerate its entire domain.
    values = [Decimal(n).scaleb(-1) for n in range(-9, 10)]
    for floor, ceiling in product(values, repeat=2):
        rules = {
            "f": bound("f", ">=", str(floor), scale=1),
            "c": bound("c", "<=", str(ceiling), scale=1),
        }
        conflicts = _compare_bounds(rules)[2]
        assert bool(conflicts) == (not any(floor <= v <= ceiling for v in values))


def test_live_bounds_fail_all_profiles_and_allow_the_shared_endpoint(tmp_path, capsys):
    fixture = Path(__file__).parent / "quote_rules"
    shutil.copytree(
        fixture,
        tmp_path,
        dirs_exist_ok=True,
        ignore=shutil.ignore_patterns("__pycache__", "rules-examples.json"),
    )
    model = tmp_path / "quote_app/modules/quotes/models.py"
    source = model.read_text().replace(
        'col("discount_pct") >= 0', 'col("discount_pct") >= Decimal("25.00")'
    )
    model.write_text(source)
    pin = tmp_path / "rules-surface.json"
    pin.write_text(cli(tmp_path, "inspect", "schema", "--format", "surface"))
    original_pin = pin.read_bytes()

    def check(profile):
        code = run_verify_command(
            profile=profile, root=str(tmp_path), only=["rule-bounds"], fmt="json"
        )
        result = json.loads(capsys.readouterr().out)["checks"][0]
        assert result["ok"] == (code == 0)
        return result

    assert check("quick")["undecided_invariants"] == ["quote.nonnegative-margin"]
    assert check("quick")["bound_conflicts"] == []
    # A same-size edit within the timestamp resolution of Python's bytecode cache.
    py_compile.compile(
        str(model),
        doraise=True,
        invalidation_mode=py_compile.PycInvalidationMode.TIMESTAMP,
    )
    original = model.stat()
    model.write_text(source.replace('>= Decimal("25.00")', '>= Decimal("25.01")'))
    os.utime(model, ns=(original.st_atime_ns, original.st_mtime_ns))
    reviewed = json.loads(cli(tmp_path, "inspect", "schema", "--format", "surface"))
    floor = next(rule for rule in reviewed["rules"] if rule["id"] == "quote.floor")
    assert floor["body"]["condition"]["right"]["value"] == "25.01"
    for profile in ("quick", "full", "release"):
        result = check(profile)
        assert not result["ok"] and result["bounds_state"] == "conflict"
        assert result["undecided_invariants"] == ["quote.nonnegative-margin"]
        assert "quote.floor (>= 25.01)" in result["output_tail"]
        assert "quote.discount-ceiling (<= 25.00)" in result["output_tail"]
    assert pin.read_bytes() == original_pin
    pin.unlink()
    assert check("quick")["bounds_state"] == "conflict"
    model.write_text(source)
    assert check("quick")["undecided_invariants"] == ["quote.nonnegative-margin"]
    assert check("quick")["bound_conflicts"] == []


def test_undecided_and_unreadable_are_distinct_from_compatible(tmp_path):
    assert verify_bounds(tmp_path, "note: ")[2]["bounds_state"] == "not_applicable"
    fixture = Path(__file__).resolve().parents[1] / "fixtures/expense"
    shutil.copytree(
        fixture,
        tmp_path,
        dirs_exist_ok=True,
        ignore=shutil.ignore_patterns("__pycache__"),
    )
    code, message, result = verify_bounds(tmp_path, "note: ")
    assert code == 0 and result["bounds_state"] == "compatible"
    assert result["undecided_invariants"] == []
    assert result["invariant_relationships"][0]["verdicts"] == {
        "expenses.receipt": "variable"
    }
    assert not result["checked_bounds"] and not result["bound_conflicts"]
    # A receipt makes the 25.00 ceiling conditional. It can coexist with a
    # standalone floor of 30.00, even though their literal values cross.
    model = tmp_path / "expense_app/modules/expenses/models.py"
    model.write_text(
        model.read_text().replace(
            "Invariant(\n",
            'Invariant("expenses.minimum", col("amount") >= 30, says="Minimum claim."),\n        Invariant(\n',
        )
    )
    code, message, result = verify_bounds(tmp_path, "note: ")
    assert code == 0 and result["bounds_state"] == "compatible"
    assert (
        result["checked_bounds"] == ["expenses.minimum"]
        and not result["bound_conflicts"]
    )
    assert result["undecided_invariants"] == []
    (tmp_path / "stray.py").write_text("class Forgotten(BaseTable, table=True): pass")
    code, message, result = verify_bounds(tmp_path, "note: ")
    assert code == 1 and result["bounds_state"] == "unreadable"
    assert "Forgotten" in message
