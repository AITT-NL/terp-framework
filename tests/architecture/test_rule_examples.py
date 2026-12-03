"""Owner examples stay independent of rule pins and only exact revisions count."""

import json
from copy import deepcopy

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
from terp.cli.rules_approvals import APPROVALS
from terp.cli.verify import run_verify_command
from terp.core.rules import example_content_hash

from .test_rules_surface_review import cli, write_model


def fixtures():
    return json.loads((spec_dir() / "rules-examples.fixtures.json").read_text())[0][
        "document"
    ]["examples"]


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
    rows = fixtures()
    assert all(r["contentHash"] == example_content_hash(r) for r in rows)
    row = rows[-1]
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
    boundary = boundary_coverage(rules, rows)
    assert set(boundary[0]["confirmed"]) == {
        "quote.discount-at-limit",
        "quote.old-discount-corrected",
    }
    assert boundary[1]["confirmed"] == ["quote.discount-over-limit"]
    over = rows[1]
    same = dict(over, operation="update", before={"discount_pct": "25.010"})
    other = dict(over, expected=dict(outcome="refused", reason="conflict"))
    invalid = [dict(over, changes={"discount_pct": v}) for v in ("NaN", "abc", 25.01)]
    proposed = dict(over, status="proposed")
    ignored = [same, other, dict(over, operation="archive"), *invalid, proposed]
    above = boundary_coverage(rules, ignored)[1]
    assert above["confirmed"] == [] and above["proposed"] == [over["id"]]
    # At the column's maximum there is no representable first value above it.
    rule = deepcopy(rules[key])
    rule["columns"]["discount_pct"].update(precision=4, scale=2)
    rule["body"]["condition"]["right"]["value"] = "99.99"
    assert len(boundary_coverage({key: rule}, [])) == 1
