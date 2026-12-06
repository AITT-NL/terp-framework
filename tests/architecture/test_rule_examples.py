"""Owner examples stay independent of rule pins and only exact revisions count."""

import json
import os
from copy import deepcopy
from decimal import localcontext

import pytest
from terp_spec import spec_dir

from terp.cli.rule_examples import (
    EXAMPLES,
    boundary_coverage,
    describe_example,
    read_examples,
    verify_examples,
)
from terp.cli import schema
from terp.cli.rules_approvals import APPROVALS, verify_approvals
from terp.cli.verify import run_verify_command
from terp.core.rules import example_content_hash

from .test_rule_approvals import commit, init, refresh
from .test_rules_surface_review import cli, write_model


def published():
    return json.loads((spec_dir() / "rules-examples.fixtures.json").read_text())[0][
        "document"
    ]["examples"]


def fixtures():
    """The published rule examples; the decision examples beside them are ADR 0236's."""
    return [example for example in published() if "ruleId" in example]


def write(root, rows):
    (root / EXAMPLES).write_text(json.dumps({"schemaVersion": 1, "examples": rows}))


def approvals(root, rows):
    decisions = [
        dict(
            subject="example",
            id=r["id"],
            contentHash=r["contentHash"],
            outcome="confirmed",
            approvedAt="2026-01-01T10:00:00Z",
            approvedBy="Fixture owner",
        )
        for r in rows
    ]
    (root / APPROVALS).write_text(
        json.dumps({"schemaVersion": 1, "approvals": decisions})
    )


def test_inspect_and_quick_verify_follow_exact_example_revisions(
    tmp_path, capsys, monkeypatch
):
    write_model(tmp_path, "25")
    (tmp_path / "app").rename(tmp_path / "sales")
    inspect = ("inspect", "schema")
    surface = cli(tmp_path, *inspect, "--format", "surface")
    cases = fixtures()[:2]
    write(tmp_path, cases)
    assert "proposed" in cli(tmp_path, *inspect)
    approvals(tmp_path, cases)
    graph = json.loads(cli(tmp_path, *inspect, "--format", "json"))
    assert [r["status"] for r in graph["rule_examples"]] == ["confirmed", "confirmed"]
    assert graph["rule_examples"][1]["expected"] == cases[1]["expected"]
    # Render the same composed graph in process, including its ordinary discovery alarms.
    with monkeypatch.context() as patch:

        def composed(root, package, *, reviewing):
            assert package == "sales" and not reviewing
            return dict(
                graph, unimported_models=[{"model": "Extra", "detail": "tree missing"}]
            )

        patch.setattr(schema, "project_schema", composed)
        report = schema.inspect_schema(app_root=tmp_path)
        assert (
            "confirmed by Fixture owner" in report and "Extra: tree missing" in report
        )

    def verify():
        assert (
            run_verify_command(
                profile="quick", root=str(tmp_path), only=["rule-examples"], fmt="json"
            )
            == 0
        )
        doc = json.loads(capsys.readouterr().out)
        assert doc["ok"]
        return doc["checks"][0]

    assert verify()["examples_state"] == "covered"
    # Complete boundary coverage must still surface a contradictory confirmation.
    contrary = dict(
        cases[0],
        id="quotes.discount-thirty",
        changes={"discount_pct": "30.00"},
        expected={"outcome": "accepted"},
    )
    contrary["contentHash"] = example_content_hash(contrary)
    write(tmp_path, [*cases, contrary])
    approvals(tmp_path, [*cases, contrary])
    check = verify()
    assert check["examples_state"] == "disagreements"
    assert check["invariant_disagreements"] == [
        dict(
            ruleId=contrary["ruleId"],
            exampleId=contrary["id"],
            status="confirmed",
            expected="accepted",
            conditionDecision="validation_failed",
        )
    ]
    assert "quotes.discount-thirty" in check["output_tail"]
    write(tmp_path, cases[:1])
    check = verify()
    assert check["examples_state"] == "gaps" and check["applicable"]
    assert (
        "No confirmed example for discount_pct at 25.01 (the first value above 25.00)"
        in check["output_tail"]
    )
    assert (
        check["boundaries"][1]["confirmed"] == check["boundaries"][1]["proposed"] == []
    )
    # Old decisions survive, but the prior hash cannot confirm a changed expectation.
    cases[0]["expected"] = {"outcome": "refused", "reason": "validation_failed"}
    write(tmp_path, cases)
    revised = json.loads(cli(tmp_path, *inspect, "--format", "json"))["rule_examples"][
        0
    ]
    assert revised["status"] == "proposed" and revised["confirmations"] == []
    assert revised["recordedContentHash"] != revised["contentHash"]
    assert cli(tmp_path, *inspect, "--format", "surface") == surface
    code, message, result = verify_examples(tmp_path, "")
    assert (
        code == 1
        and revised["contentHash"] in message
        and result["examples_state"] == "unreadable"
    )
    cases[0]["contentHash"] = revised["contentHash"]
    write(tmp_path, cases)
    assert "proposed" in cli(tmp_path, *inspect)
    assert verify()["boundaries"][0]["confirmed"] == []


def test_published_example_digests_and_confirmation_subject(tmp_path):
    assert all(r["contentHash"] == example_content_hash(r) for r in published())
    row = fixtures()[-1]
    row["grants"] = ["z", "a", "z"]
    row["expected"] = {"outcome": "accepted", "values": {"count": 1.0}}
    row["before"] = {"count": -0.0}
    digest = example_content_hash(row)
    row.update(
        grants=["a", "z"],
        before={"count": 0},
        expected={"outcome": "accepted", "values": {"count": 1}},
    )
    assert example_content_hash(row) == digest
    row["changes"] = {"count": 0.1}
    with pytest.raises(ValueError, match="integer"):
        example_content_hash(row)
    row["changes"] = {"count": 1.0}
    row["contentHash"] = example_content_hash(row)
    write(tmp_path, [row])
    approvals(tmp_path, [row])
    path = tmp_path / APPROVALS
    path.write_text(
        path.read_text()
        .replace('"example"', '"rule"')
        .replace('"confirmed"', '"accepted"')
    )
    (loaded,) = read_examples(tmp_path, {row["ruleId"]})
    assert loaded["status"] == "proposed"
    assert "with grants" in describe_example(loaded)


def test_hash_numeric_fields_obey_the_wire_integer_range():
    row = fixtures()[-1]
    for value in (2**53, -(2**53), float(2**53)):
        fields = {"count": value}
        for revision in (
            dict(row, before=fields),
            dict(row, changes=fields),
            dict(row, expected={"outcome": "accepted", "values": fields}),
        ):
            with pytest.raises(ValueError, match="interoperable integer"):
                example_content_hash(revision)

    def digest(value):
        return example_content_hash(dict(row, changes={"count": value}))

    assert digest(2**53 - 1) == digest(float(2**53 - 1))
    assert digest(True) != digest(1)


def test_an_example_only_ledger_neither_adopts_the_record_nor_decides_a_rule(tmp_path):
    """Confirming examples is not the owner's decision on a rule. A ledger that only confirms
    examples does not ask for the reviewed record, but the declared rules wait for their
    decisions with or without it, and hold a release (ADR 0230)."""
    init(tmp_path)
    write_model(tmp_path, "25")
    cases = fixtures()[:2]
    write(tmp_path, cases)
    approvals(tmp_path, cases)
    commit(tmp_path, "Confirm the example revisions")
    assert verify_examples(tmp_path, "")[2]["examples_state"] == "covered"
    for recorded in (False, True):
        if recorded:
            refresh(tmp_path)
        for profile, expected in (("full", 0), ("release", 1)):
            code, message, check = verify_approvals(tmp_path, profile, "")
            assert (code, check["approval_state"]) == (expected, "pending")
            assert check["rule_reviews"][0]["approvals"] == []
            assert ("commits no reviewed record" in message) is not recorded


def test_invalid_example_files_are_actionable(tmp_path):
    row = fixtures()[0]
    ids = {row["ruleId"]}
    assert read_examples(tmp_path, ids) == []
    assert verify_examples(tmp_path, "note: ")[2]["examples_state"] == "not_applicable"
    path = tmp_path / EXAMPLES
    path.symlink_to(tmp_path / "missing")
    with pytest.raises(ValueError, match="regular file"):
        read_examples(tmp_path, ids)
    path.unlink()
    path.mkdir()
    with pytest.raises(ValueError, match="regular file"):
        read_examples(tmp_path, ids)
    path.rmdir()
    if hasattr(os, "mkfifo"):
        os.mkfifo(path)
        with pytest.raises(ValueError, match="regular file"):
            read_examples(tmp_path, ids)
        path.unlink()
    for payload, message in [
        ("{}", "Invalid rules-examples"),
        ('{"examples":[],"examples":[]}', "Duplicate JSON key"),
        ('{"v":1.00000000000000001}', "integer"),
        ('{"v":NaN}', "integer"),
        ('{"v":1e99999999999999999999}', "invalid number"),
    ]:
        path.write_text(payload)
        with pytest.raises(ValueError, match=message):
            read_examples(tmp_path, ids)
    write(tmp_path, [row, row])
    with pytest.raises(ValueError, match="Duplicate example ID"):
        read_examples(tmp_path, ids)
    with pytest.raises(ValueError, match="unknown rule"):
        read_examples(tmp_path, set())


def test_ceiling_evidence_exercises_a_changed_and_representable_input():
    key = "quote.discount-ceiling"
    rules = {
        r["id"]: r
        for r in json.loads(
            (spec_dir() / "rules-declaration.fixtures.json").read_text()
        )[0]["document"]["rules"]
    }
    rows = [dict(e, status="confirmed") for e in fixtures()]
    with localcontext(prec=3):
        boundary = boundary_coverage(rules, rows)
    assert [item["value"] for item in boundary] == ["25.00", "25.01"]
    assert set(boundary[0]["confirmed"]) == {
        "quote.discount-at-limit",
        "quote.old-discount-corrected",
    }
    assert boundary[1]["confirmed"] == ["quote.discount-over-limit"]
    for expected, matches in (
        ({"outcome": "accepted", "values": {"discount_pct": "25.000"}}, True),
        ({"outcome": "accepted", "values": {"discount_pct": "24.99"}}, False),
        ({"outcome": "accepted", "values": {"discount_pct": None}}, False),
        ({"outcome": "refused", "reason": "validation_failed"}, False),
    ):
        at_limit = dict(rows[0], expected=expected)
        assert bool(boundary_coverage(rules, [at_limit])[0]["confirmed"]) is matches
    over = rows[1]
    same = dict(over, operation="update", before={"discount_pct": "25.010"})
    other = dict(over, expected=dict(outcome="refused", reason="conflict"))
    invalid = [dict(over, changes={"discount_pct": v}) for v in ("NaN", "abc", 25.01)]
    proposed = dict(over, status="proposed")
    impossible = [
        dict(over, operation="update", before={"discount_pct": value})
        for value in ("30.001", "1000000.00")
    ]
    ignored = [
        same, other, dict(over, operation="archive"), *invalid, *impossible, proposed,
    ]
    above = boundary_coverage(rules, ignored)[1]
    assert above["confirmed"] == [] and above["proposed"] == [over["id"]]
    historical = dict(over, operation="update", before={"discount_pct": "30.000"})
    assert boundary_coverage(rules, [historical])[1]["confirmed"] == [over["id"]]
    # At the column's maximum there is no representable first value above it.
    rule = deepcopy(rules[key])
    rule["columns"]["discount_pct"].update(precision=4, scale=2)
    rule["body"]["condition"]["right"]["value"] = "99.99"
    assert len(boundary_coverage({key: rule}, [])) == 1
