"""Portable fixtures and revision hashes shared by the framework and workbench."""

import hashlib
import json

import pytest

from schema_subset import _validate
from terp_spec import spec_dir


def load(name):
    return json.loads((spec_dir() / name).read_text(encoding="utf-8"))


@pytest.mark.parametrize("name", ["rules-declaration", "rules-examples", "rules-approvals"])
def test_rule_contract_fixtures(name):
    schema = load(f"{name}.schema.json")
    for case in load(f"{name}.fixtures.json"):
        errors = _validate(case["document"], schema, "root")
        if case["valid"]:
            assert not errors, (case["name"], errors)
        else:
            assert any(case["errorContains"] in error for error in errors), (case["name"], errors)


def digest_of(subject, record):
    payload = dict(record)
    payload.pop("contentHash")
    envelope = {"schemaVersion": 1, "subject": subject, "record": payload}
    encoded = json.dumps(envelope, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return "sha256:" + hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def test_quote_fixture_revisions_and_approvals_agree():
    revisions = {}
    for case in load("rules-declaration.fixtures.json"):
        if not case["valid"]:
            continue
        records = case["document"]["rules"]
        for record in records:
            assert record["contentHash"] == digest_of("rule", record)
            revisions["rule", record["id"]] = record["contentHash"]
        bound = {r["id"]: r["contentHash"] for r in records}
        for record in records:
            for dep, digest in record["dependencies"].items():
                assert bound[dep] == digest
        for record in case["document"].get("decisions", []):
            if record["kind"] == "custom":
                assert record["contentHash"] == digest_of("decision", record)
                revisions["decision", record["id"]] = record["contentHash"]

    for case in load("rules-examples.fixtures.json"):
        if not case["valid"]:
            continue
        seen = set()
        for record in case["document"]["examples"]:
            assert record["contentHash"] == digest_of("example", record)
            assert record["id"] not in seen
            seen.add(record["id"])
            revisions["example", record["id"]] = record["contentHash"]
            # An example names a declared rule, or a decision made in code, of the same app.
            named = ("decision", record["decisionId"]) if "decisionId" in record else ("rule", record["ruleId"])
            assert named in revisions, record["id"]

    for case in load("rules-approvals.fixtures.json"):
        if case["valid"]:
            for approval in case["document"]["approvals"]:
                assert approval["contentHash"] == revisions[approval["subject"], approval["id"]]


def test_a_decision_set_names_what_its_document_declares():
    """A reader can rely on what the framework holds before it writes a surface."""
    for case in load("rules-declaration.fixtures.json"):
        document = case["document"]
        if not case["valid"] or "decisions" not in document:
            continue
        levels = {module["name"]: module["level"] for module in document["modules"]}
        rules = {rule["id"] for rule in document["rules"]}
        names = [module["name"] for module in document["modules"]]
        ids = [decision["id"] for decision in document["decisions"]]
        assert names == sorted(names) and ids == sorted(ids), case["name"]
        for decision in document["decisions"]:
            assert levels[decision["module"]] == "declaration-first", case["name"]
            assert (decision["id"] in rules) == (decision["kind"] == "rule"), case["name"]
