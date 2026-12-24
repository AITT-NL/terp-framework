"""Owners can review a live rule against the recorded revision through the CLI."""

import json
import os
import subprocess
import sys
from copy import deepcopy

import pytest
from terp_spec import spec_dir

from terp.cli.rules_surface import render_review, verify_surface
from terp.cli.verify import run_verify_command
from terp.core.rules import rule_content_hash


def cli(root, *args):
    return subprocess.run(
        [sys.executable, "-I", "-c", "from terp.cli import main; main()", *args],
        cwd=root,
        text=True,
        capture_output=True,
        check=True,
    ).stdout


def write_model(root, limit, *, bound="ceiling"):
    operator = {"ceiling": "<=", "floor": ">="}[bound]
    pkg = root / "app/modules/quotes"
    pkg.mkdir(parents=True, exist_ok=True)
    for folder in (pkg, pkg.parent, pkg.parent.parent):
        (folder / "__init__.py").touch()
    (pkg / "models.py").write_text(
        f'''
from decimal import Decimal
from typing import ClassVar
from sqlmodel import Field
from terp.core import BaseTable, Rules, Invariant, RowAccess, col
class Quote(BaseTable, table=True):
    discount_pct: Decimal = Field(max_digits=5, decimal_places=2)
    row_access: ClassVar[RowAccess] = RowAccess.shared(reason="a test's quotes, read and changed by every caller")
    rules: ClassVar[Rules] = Rules(Invariant("quote.discount-{bound}", col("discount_pct") {operator} Decimal("{limit}"), says="Apply the agreed discount {bound}."))
''',
        encoding="utf-8",
    )


def test_owner_can_review_the_range_even_after_refreshing_the_pin(tmp_path, capsys):
    inspect = ("inspect", "schema")
    write_model(tmp_path, "25")
    before = cli(tmp_path, *inspect, "--format", "surface")
    original = tmp_path / "previous.json"
    original.write_text(before)
    pin = tmp_path / "rules-surface.json"
    pin.write_text(before)
    (tmp_path / "pyproject.toml").write_text(
        '[tool.terp.verify]\npinned=["rules-surface"]\n'
    )
    write_model(tmp_path, "30.00")

    def verify(profile):
        code = run_verify_command(
            profile=profile, only=["rules-surface"], root=str(tmp_path), fmt="json"
        )
        result = json.loads(capsys.readouterr().out)["checks"][0]
        return code, result

    code, result = verify("full")
    assert (
        code == 1 and result["rules_state"] == "changed" and pin.read_text() == before
    )
    (change,) = result["rule_changes"]
    assert (
        change["id"] == "quote.discount-ceiling" and change["before"] != change["after"]
    )
    effect = "discount_pct above 25 and up to and including 30 now passes this rule."
    assert effect in change["details"]
    after = cli(tmp_path, *inspect, "--format", "surface")
    pin.write_text(after)
    code, result = verify("release")
    assert code == 0 and result["rules_state"] == "matches"
    assert effect in cli(tmp_path, *inspect, "--compare-rules", str(original))
    changes = json.loads(
        cli(tmp_path, *inspect, "--compare-rules", str(original), "--format", "json")
    )
    assert changes == {"rule_changes": [change], "lock_changes": [], "module_changes": [], "decision_changes": []}


@pytest.mark.parametrize(
    "bound,limit,expected",
    [
        ("ceiling", "25", [True, False, False, False, False]),
        ("ceiling", "30", [True, True, True, True, False]),
        ("floor", "25.01", [False, True, True, True, True]),
    ],
)
def test_review_range_agrees_with_independent_service_outcomes(
    terp_db_url, tmp_path, bound, limit, expected
):
    write_model(tmp_path, limit, bound=bound)
    script = """
import json, os, sys
from decimal import Decimal
from sqlmodel import Session, create_engine, select
from terp.core import AuditAction, BaseService, ValidationFailedError
sys.path.insert(0, os.getcwd())
from app.modules.quotes.models import Quote
class Quotes(BaseService):
    model = Quote
engine = create_engine(os.environ["REVIEW_DB"])
Quote.__table__.create(engine)
outcomes = []
for number in ("25.00","25.01","27.00","30.00","30.01"):
    with Session(engine) as session:
        try:
            Quotes()._save(session, Quote(discount_pct=Decimal(number)), AuditAction.CREATED)
            outcomes.append(True)
        except ValidationFailedError as exc:
            assert exc.details[0].code == os.environ["REVIEW_RULE"]
            outcomes.append(False)
with Session(engine) as reader:
    assert len(reader.exec(select(Quote)).all()) == sum(outcomes)
print(json.dumps(outcomes))
"""
    p = subprocess.run(
        [sys.executable, "-I", "-c", script],
        cwd=tmp_path,
        text=True,
        capture_output=True,
        env=dict(os.environ, REVIEW_DB=terp_db_url, REVIEW_RULE=f"quote.discount-{bound}"),
    )
    assert p.returncode == 0, p.stderr
    assert json.loads(p.stdout) == expected


def fixture_rules():
    cases = json.loads((spec_dir() / "rules-declaration.fixtures.json").read_text())
    return cases[0]["document"]["rules"]


def graph(rules):
    return {"tables": [{"rules": rules}], "unimported_models": []}


def test_review_covers_other_changes_without_inferring_a_discount_outcome(tmp_path):
    rules = fixture_rules()
    pin = tmp_path / "record.json"
    before = render_review(graph(rules), "surface", None)
    pin.write_text(before)
    assert "match" in render_review(graph(list(reversed(rules))), "text", str(pin))
    revised = deepcopy(rules)
    ceiling, flow, margin = revised
    ceiling["body"]["condition"]["right"]["value"] = "20"
    ceiling["says"] = "The limit is lower."
    ceiling["source"] = "Terms"
    flow["body"]["moves"] = []
    margin["body"]["formula"] = {"op": "col", "name": "revenue"}
    for record in revised:
        record["contentHash"] = rule_content_hash(record)
    text = render_review(graph(revised), "text", str(pin))
    assert "above 20 and up to and including 25 now fails this rule" in text
    assert "Owner sentence" in text and "Source" in text and "Terms" in text
    assert "approved" in text and "margin = revenue" in text
    ceiling["columns"]["discount_pct"]["scale"] = 1
    ceiling["contentHash"] = rule_content_hash(ceiling)
    text = render_review(graph(revised), "text", str(pin))
    assert "Changed rule binding: columns" in text and "above 20" not in text
    assert "Removed." in render_review(graph([]), "text", str(pin))
    pin.write_text(render_review(graph([]), "surface", None))
    assert "Added." in render_review(graph(rules), "text", str(pin))


def test_unreadable_missing_incomplete_and_duplicate_records(tmp_path):
    pin = tmp_path / "rules-surface.json"
    assert verify_surface(tmp_path, "note:")[2]["rules_state"] == "not_pinned"
    (tmp_path / "pyproject.toml").write_text(
        '[tool.terp.verify]\npinned=["rules-surface"]'
    )
    code, message, result = verify_surface(tmp_path, "note:")
    assert code == 1 and result["rules_state"] == "missing"
    assert "terp guide business-rules" in message
    assert "> rules-surface.json" not in message
    pin.symlink_to(tmp_path / "absent.json")
    assert verify_surface(tmp_path, "note:")[2]["rules_state"] == "unreadable"
    pin.unlink()
    rules = fixture_rules()
    for payload, problem in [
        ("{", "Could not compare"),
        ("[" * 10000, "Could not compare"),
        ('{"rules":[],"rules":[]}', "Duplicate JSON key"),
        ('{"schemaVersion":2,"rules":[]}', "Invalid rule surface"),
        (json.dumps({"schemaVersion": 1, "rules": rules + rules}), "Duplicate rule ID"),
    ]:
        pin.write_text(payload)
        code, output, _ = verify_surface(tmp_path, "note:")
        assert code == 1 and problem in output
    rules[0]["says"] = "A changed sentence under the old hash."
    pin.write_text(json.dumps({"schemaVersion": 1, "rules": rules}))
    assert "content hash" in verify_surface(tmp_path, "note:")[1]
    pin.write_text(render_review(graph([]), "surface", None))
    (tmp_path / "stray.py").write_text("class Stray(BaseTable, table=True): pass")
    assert "Stray (stray.py)" in verify_surface(tmp_path, "note:")[1]
    with pytest.raises(ValueError, match="accepts"):
        render_review(graph([]), "surface", str(pin))


def test_schema_command_reports_invalid_comparisons_and_writes_the_surface(
    tmp_path, monkeypatch, capsys
):
    import terp.cli as cli_module

    monkeypatch.setattr(
        "terp.cli.schema.build_schema_graph", lambda *args, **kwargs: graph(fixture_rules())
    )
    args = ["inspect", "schema", "--app-root", str(tmp_path), "--format", "surface"]
    cli_module.main(args)
    surface = json.loads(capsys.readouterr().out)
    assert surface == {"schemaVersion": 1, "rules": fixture_rules()}
    with pytest.raises(SystemExit) as refused:
        cli_module.main(args + ["--compare-rules", str(tmp_path / "previous.json")])
    assert refused.value.code == 1
    assert "--compare-rules accepts" in capsys.readouterr().err


def test_nondefault_scaffold_package_and_incomplete_inspection(tmp_path):
    from terp.cli.schema import project_package

    write_model(tmp_path, "25")
    assert project_package(tmp_path) == "app"
    (tmp_path / "app").rename(tmp_path / "sales")
    snapshot = cli(
        tmp_path, "inspect", "schema", "--package", "sales", "--format", "surface"
    )
    assert snapshot == cli(tmp_path, "inspect", "schema", "--format", "surface")
    (tmp_path / "rules-surface.json").write_text(snapshot)
    assert verify_surface(tmp_path, "note:")[2]["rules_state"] == "matches"
    (tmp_path / "second/modules").mkdir(parents=True)
    with pytest.raises(ValueError, match="sales, second"):
        project_package(tmp_path)
    assert "Cannot identify one app package" in verify_surface(tmp_path, "note:")[1]
    with pytest.raises(ValueError, match="Hidden"):
        render_review(
            {"unimported_models": [{"model": "Hidden", "path": "stray.py"}]},
            "surface",
            None,
        )
    rule = fixture_rules()[0]
    empty = tmp_path / "previous.json"
    empty.write_text(render_review(graph([]), "surface", None))
    result = json.loads(render_review(graph([rule]), "json", str(empty)))
    assert result["rule_changes"][0]["after"] == rule["contentHash"]


def test_rule_discovery_is_relative_to_project_and_reports_incomplete_source(tmp_path):
    from terp.cli.schema import scan_declared_table_models

    project = tmp_path / "tests" / "project"
    project.mkdir(parents=True)
    (project / "stray.py").write_text("class Hidden(BaseTable, table=True): pass")
    assert ("Hidden", "stray") in scan_declared_table_models(project)
    (project / "broken.py").write_text("class Unfinished(")
    assert ("Hidden", "stray") in scan_declared_table_models(project)
    with pytest.raises(ValueError, match="Cannot parse broken.py"):
        scan_declared_table_models(project, require_complete=True)
