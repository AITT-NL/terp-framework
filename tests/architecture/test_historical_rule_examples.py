"""Historical edits need their own revision-specific evidence at a decimal ceiling."""

import json
from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy import (
    JSON,
    Column,
    Computed,
    Integer,
    MetaData,
    Numeric,
    String,
    Table,
    inspect,
)
from sqlalchemy.types import UserDefinedType

from terp.cli import rule_example_values, rule_examples
from terp.cli.rule_historical_examples import bound_edit
from terp.cli.rule_steps import Bound as _DecimalBound
from terp.cli.schema import build_schema_graph
from terp.core.rules import example_content_hash

from .test_rule_examples import approvals, fixtures, write
from .test_rules_surface_review import cli, write_model


def test_quick_verify_historical_edit_from_missing_to_confirmed(tmp_path):
    write_model(tmp_path, "25")
    model = tmp_path / "app/modules/quotes/models.py"
    # The surface publishes the column name even when SQLAlchemy indexes it by a separate key.
    with model.open("a") as out:
        out.write(
            '    description: str = Field(max_length=50, sa_column_kwargs={"key": "note_key"})\n'
        )
    boundaries = fixtures()[:2]
    historical = fixtures()[2]

    def check():
        doc = json.loads(
            cli(tmp_path, "verify", "--only", "rule-examples", "--format", "json")
        )
        assert doc["ok"]
        (result,) = doc["checks"]
        assert [b["confirmed"] for b in result["boundaries"]] == [
            [e["id"]] for e in boundaries
        ]
        (history,) = result["historical_edits"]
        assert history["ceiling"] == "25.00"
        return result, history

    approvals(tmp_path, boundaries)
    write(tmp_path, boundaries)
    result, row = check()
    assert result["examples_state"] == "gaps"
    assert result["output_tail"].count("No confirmed example") == 1
    assert (
        "an unrelated edit that preserves a stored discount_pct above 25.00"
        in result["output_tail"]
    )
    assert row["confirmed"] == row["proposed"] == []

    cases = [*boundaries, historical]
    write(tmp_path, cases)
    result, row = check()
    assert result["examples_state"] == "gaps" and row["proposed"] == [historical["id"]]
    approvals(tmp_path, cases)
    result, row = check()
    assert result["examples_state"] == "covered" and row["confirmed"] == [
        historical["id"]
    ]

    historical["changes"]["description"] = "Updated terms"
    historical["contentHash"] = example_content_hash(historical)
    write(tmp_path, cases)
    result, row = check()
    assert result["examples_state"] == "gaps" and row["confirmed"] == []
    assert row["proposed"] == [historical["id"]]


def test_project_coverage_only_counts_a_real_unrelated_edit(tmp_path, monkeypatch):
    from app.modules.quotes.models import Quote

    app = Path(__file__).resolve().parents[2] / "apps/example"
    graph = build_schema_graph(
        [], mappers=[inspect(Quote)], metadata_tables=[Quote.__table__]
    )
    monkeypatch.setattr(rule_examples, "project_schema", lambda *args, **kwargs: graph)
    historical = json.loads((app / "rules-examples.json").read_text())["examples"][2]

    def case(name, *, before=None, changes=None, expected=None, **extra):
        row = dict(historical, id="case." + name, **extra)
        row.update(
            before=historical["before"] if before is None else before,
            changes=historical["changes"] if changes is None else changes,
            expected=historical["expected"] if expected is None else expected,
        )
        row["contentHash"] = example_content_hash(row)
        return row

    def edit(name, field, old, new):
        return case(
            name, before={"discount_pct": "30.00", field: old}, changes={field: new}
        )

    rows = [
        historical,
        case(
            "explicit",
            expected={
                "outcome": "accepted",
                "values": {"discount_pct": "30", "note": "Revised terms"},
            },
        ),
        edit("price", "revenue", "100.00", "99.99"),
        edit("price-noop", "revenue", "100.00", "100.000"),
        edit("price-rounded", "revenue", "100.00", "100.001"),
        edit("price-number", "revenue", "100", 99),
        edit("unknown", "spelling_error", "a", "b"),
        edit("version", "version", 1, 2),
        edit("computed", "margin", "20.00", "25.00"),
        edit("too-long", "note", "a", "b" * 501),
        edit("wrong-type", "note", "a", 1),
        case(
            "invalid-second-input",
            changes={"note": "Revised terms", "revenue": "not-a-price"},
        ),
        case(
            "invalid-prior-input", before={**historical["before"], "revenue": "100.001"}
        ),
        case(
            "invalid-output",
            expected={"outcome": "accepted", "values": {"revenue": "not-a-price"}},
        ),
        case("noop", changes={"note": "Original terms"}),
        case("trimmed-noop", changes={"note": " Original terms "}),
        case("nul-text", changes={"note": "Revised\x00terms"}),
        edit("stored-padding", "note", " Original terms ", "Original terms"),
        case("empty", changes={}),
        case("missing-prior", before={"discount_pct": "30.00"}),
        case(
            "touches-discount", changes={"discount_pct": "30", "note": "Revised terms"}
        ),
        case("at-ceiling", before={"discount_pct": "25.00", "note": "Original terms"}),
        case(
            "rounded-prior", before={"discount_pct": "30.001", "note": "Original terms"}
        ),
        case(
            "out-of-range", before={"discount_pct": "1000.00", "note": "Original terms"}
        ),
        case(
            "rewritten",
            expected={"outcome": "accepted", "values": {"discount_pct": "25.00"}},
        ),
        case(
            "ignored-note",
            expected={"outcome": "accepted", "values": {"note": "Original terms"}},
        ),
        case(
            "third-value",
            expected={"outcome": "accepted", "values": {"note": "Other terms"}},
        ),
        case("refused", expected={"outcome": "refused", "reason": "validation_failed"}),
        case("archive", operation="archive"),
    ]
    write(tmp_path, rows)
    approvals(tmp_path, rows)
    report = rule_examples._project_coverage(tmp_path)
    (row,) = report["historical_edits"]
    assert row["confirmed"] == sorted(
        [historical["id"], "case.explicit", "case.price", "case.stored-padding"]
    )

    rows[0]["changes"] = {"note": "Another edit"}
    write(tmp_path, rows)
    with pytest.raises(ValueError, match="content changed"):
        rule_examples._project_coverage(tmp_path)


def test_only_rules_in_the_inspected_graph_contribute_examples(tmp_path, monkeypatch):
    from app.modules.quotes.models import Quote
    from .quote_rules.quote_app.modules.quotes.models import RuleQuote

    for model, expected in (
        (Quote, {"quotes.discount-ceiling"}),
        (
            RuleQuote,
            {"quote.discount-ceiling", "quote.floor", "quote.nonnegative-margin"},
        ),
    ):
        graph = build_schema_graph(
            [], mappers=[inspect(model)], metadata_tables=[model.__table__]
        )
        monkeypatch.setattr(
            rule_examples, "project_schema", lambda *args, **kwargs: graph
        )
        report = rule_examples._project_coverage(tmp_path)
        assert {row["ruleId"] for row in report["historical_edits"]} == expected

    entry = graph["tables"][0]
    entry["rules"] = [rule for rule in entry["rules"] if rule["kind"] == "derived"]
    assert entry["rules"]
    report = rule_examples._project_coverage(tmp_path)
    assert {row["ruleId"] for row in report.pop("formulas")} == {"quote.margin"}
    assert report == {
        "boundaries": [],
        "historical_edits": [],
        "transitions": [],
        "field_locks": [],
        "null_tests": [],
        "text_comparisons": [],
        "column_comparisons": [],
        "formula_disagreements": [],
    }


def test_historical_edit_requires_another_comparable_column():
    class CustomType(UserDefinedType):
        @property
        def python_type(self):
            raise NotImplementedError

    assert rule_example_values._scalar_kind(Column(CustomType())) is None
    assert rule_example_values._scalar_kind(Column(JSON())) is None


def test_opaque_fields_can_accompany_a_provable_unrelated_edit():
    fields = {
        "amount": Column("amount", Numeric(5, 2), nullable=False),
        "note": Column("note", String(20), nullable=True),
        "payload": Column("payload", JSON),
        "base": Column("base", Numeric(5, 2)),
    }
    unrelated = {"note", "payload"}
    historical = dict(
        operation="update",
        before={"amount": "30.00", "note": None, "payload": "old"},
        changes={"note": "updated", "payload": "new"},
        expected={"outcome": "accepted"},
    )

    def counts(patch):
        example = dict(historical, changes=patch)
        return bound_edit(
            example,
            _DecimalBound("amount", "<=", Decimal("25")),
            unrelated,
            rule_example_values._checked_rows(example, fields.keys(), fields),
        )

    assert counts(historical["changes"])
    assert not counts({"payload": "new"})
    assert not counts({"note": "updated", "base": "35.00"})


def test_timestamp_edit_uses_request_offsets_and_the_stored_utc_instant():
    from datetime import UTC, datetime

    from terp.core import BaseSchema, UtcDateTime

    class Change(BaseSchema):
        moment: datetime

    columns = {"moment": Column("moment", UtcDateTime(), nullable=True)}
    naive = {"moment": "2026-03-01T10:00:00"}
    offset = {"moment": "2026-03-01T11:00:00+01:00"}
    stored = rule_example_values._comparable_values(naive, columns)
    assert stored["moment"] == datetime(2026, 3, 1, 10, tzinfo=UTC)
    assert rule_example_values._comparable_values(offset, columns, request=True) == stored
    assert Change.model_validate(offset).moment == stored["moment"]
    with pytest.raises(ValueError, match="offset"):
        Change.model_validate(naive)
    with pytest.raises(ValueError, match="offset"):
        rule_example_values._comparable_values(naive, columns, request=True)


def test_impossible_historical_edits_do_not_create_gaps():
    app = Path(__file__).resolve().parents[2] / "apps/example"
    rule = next(
        r
        for r in json.loads((app / "rules-surface.json").read_text())["rules"]
        if r["id"] == "quotes.discount-ceiling"
    )
    metadata = MetaData()
    table = Table(
        rule["table"],
        metadata,
        Column("id", Integer, primary_key=True),
        Column("discount_pct", Numeric(5, 2)),
        Column("calculated", Integer, Computed("1")),
        schema="sales",
    )
    for limit, count in (("25", 2), ("999.99", 1)):
        rule["body"]["condition"]["right"]["value"] = limit
        report = rule_examples._table_coverage([(table, [rule])], [], {})
        assert len(report["boundaries"]) == count
        assert report["historical_edits"] == []


def test_compound_history_requires_a_preserved_violation_on_an_active_row():
    from terp.core import col
    from .test_null_rule_examples import case, coverage

    condition = (col("amount") <= 25) | col("flag").is_null()
    old = dict(amount="26.00", flag=True, why="old")
    edit = {"why": " new "}
    cases = [
        case("historical", edit, before=old, values={"why": "new", "flag": True}),
        case("wrong-write", edit, before=old, values={"why": "third"}),
        case("rewritten-flag", edit, before=old, values={"flag": None}),
        case("unchanged", {"why": "old"}, before=old),
        case("satisfied", edit, before=dict(old, flag=None)),
        case("unknown-flag", edit, before={"amount": "26", "why": "old"}),
        case(
            "already-archived",
            edit,
            before=dict(old, deleted_at="2025-01-01T00:00:00Z"),
        ),
    ]

    def check(rule, examples):
        return coverage(rule, examples, soft_delete=True, section="historical_edits")

    (gap,) = check(condition, [])
    assert gap["fields"] == ["amount", "flag"] and not gap["confirmed"]
    (history,) = check(condition, cases)
    assert history["confirmed"] == ["historical"]
    assert check(col("deleted_at").is_null() | condition, []) == []
    assert check(condition | ~condition, []) == []
