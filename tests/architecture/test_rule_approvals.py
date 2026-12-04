"""Owner decisions follow exact rule revisions across real checkout and release history."""

import json
import shutil
import subprocess

import pytest

from terp.cli.rules_approvals import _baselines, verify_approvals
from terp.cli.verify import run_verify_command, verify_manifest

from .test_rules_surface_review import cli, write_model


def git(root, *args):
    return subprocess.check_output(["git", "-C", str(root), *args], text=True).strip()


def init(root):
    git(root, "init", "-b", "main")
    git(root, "config", "user.name", "Example")
    git(root, "config", "user.email", "example@example.invalid")


def commit(root, message):
    git(root, "add", "-A")
    git(root, "-c", "commit.gpgsign=false", "commit", "--allow-empty", "-m", message)
    return git(root, "rev-parse", "HEAD")


def refresh(root):
    record = cli(root, "inspect", "schema", "--format", "surface")
    (root / "rules-surface.json").write_text(record)
    return json.loads(record)["rules"][0]


def decision(rule, outcome):
    return dict(
        subject="rule",
        id=rule["id"],
        contentHash=rule["contentHash"],
        outcome=outcome,
        approvedBy="Example owner",
        approvedAt="2026-03-01T10:00:00Z",
    )


def record(root, *rows):
    (root / "rules-approvals.json").write_text(
        json.dumps(dict(schemaVersion=1, approvals=rows))
    )


def check(root, profile, capsys):
    code = run_verify_command(
        profile=profile, only=["rules-approvals"], root=str(root), fmt="json"
    )
    (result,) = json.loads(capsys.readouterr().out)["checks"]
    return code, result


def test_a_wording_change_and_removing_the_last_pin_need_distinct_decisions(
    tmp_path, monkeypatch, capsys
):
    init(tmp_path)
    root = tmp_path / "backend"  # History uses the app's path within the checkout.
    root.mkdir()
    config = root / "pyproject.toml"
    config.write_text('[tool.terp.verify]\npinned = ["rules-surface"]\n')
    write_model(root, "25.00")
    first = refresh(root)
    assert check(root, "full", capsys)[1]["approval_state"] == "pending"
    assert check(root, "release", capsys)[0] == 1
    record(root, decision(first, "accepted"))
    assert check(root, "release", capsys)[0] == 0
    released = commit(tmp_path, "Release the rule")
    git(tmp_path, "tag", "v1.0", released)

    source = root / "app/modules/quotes/models.py"
    source.write_text(
        source.read_text().replace(
            "Apply the agreed discount ceiling.", "Limit discounts to 25 percent."
        )
    )
    assert check(root, "release", capsys)[1]["approval_state"] == "pending"
    second = refresh(root)
    assert (
        first["body"] == second["body"]
        and first["contentHash"] != second["contentHash"]
    )
    assert check(root, "full", capsys)[1]["rule_reviews"][0]["approvals"] == []
    assert check(root, "release", capsys)[0] == 1
    record(root, decision(second, "accepted"))
    assert check(root, "release", capsys)[0] == 0
    base = commit(tmp_path, "Revise the owner sentence")

    git(tmp_path, "switch", "-c", "remove-rule")
    shutil.rmtree(root / "app")
    config.unlink()
    (root / "rules-surface.json").unlink()
    (root / "rules-approvals.json").unlink()
    commit(tmp_path, "Remove the final rule and both files")
    commit(tmp_path, "An unrelated later commit")
    monkeypatch.setenv("TERP_RULES_BASE_REF", base)
    monkeypatch.setenv("TERP_RULES_RELEASE_REF", released)
    code, report = check(root, "full", capsys)
    assert code == 0 and report["applicable"] and report["approval_state"] == "pending"
    assert [r["contentHash"] for r in report["rule_reviews"]] == [second["contentHash"]]
    record(
        root,
        decision(second, "retired"),
        decision(first, "accepted"),
        {**decision(first, "retired"), "subject": "example", "outcome": "confirmed"},
    )
    code, report = check(root, "release", capsys)
    assert code == 1
    assert [
        (r["contentHash"], r["outcome"])
        for r in report["rule_reviews"]
        if not r["approvals"]
    ] == [(first["contentHash"], "retired")]
    record(root, decision(second, "retired"), decision(first, "retired"))
    code, report = check(root, "release", capsys)
    assert code == 0 and all(
        r["approvals"][0]["approvedBy"] == "Example owner"
        for r in report["rule_reviews"]
    )
    monkeypatch.delenv("TERP_RULES_BASE_REF")
    monkeypatch.delenv("TERP_RULES_RELEASE_REF")
    assert set(_baselines(root, True).values()) == {
        released,
        base,
        git(tmp_path, "rev-parse", "HEAD"),
    }


def test_incomplete_or_invalid_evidence_cannot_turn_into_first_adoption(
    tmp_path, monkeypatch
):
    def verify():
        return verify_approvals(tmp_path, "release", "note: ")

    assert verify()[2]["approval_state"] == "not_adopted"
    monkeypatch.setenv("TERP_RULES_BASE_REF", "HEAD")
    assert "Git checkout" in verify()[1]
    monkeypatch.delenv("TERP_RULES_BASE_REF")
    record(tmp_path)
    assert "Git checkout" in verify()[1]
    init(tmp_path)
    monkeypatch.setenv("TERP_RULES_BASE_REF", "0" * 40)
    monkeypatch.setenv("TERP_RULES_RELEASE_REF", "none")
    assert verify()[0] == 0
    pin = tmp_path / "rules-surface.json"
    pin.write_text("{}")
    bad = commit(tmp_path, "A malformed prior pin")
    pin.unlink()
    commit(tmp_path, "Delete the old pin")
    monkeypatch.setenv("TERP_RULES_RELEASE_REF", bad)
    assert verify()[0] == 1 and bad in verify()[1]
    monkeypatch.setenv("TERP_RULES_RELEASE_REF", "absent-tag")
    assert "absent-tag" in verify()[1]
    monkeypatch.setenv("TERP_RULES_RELEASE_REF", "none")
    (tmp_path / "real-pin").write_text('{"schemaVersion":1,"rules":[]}')
    pin.symlink_to("real-pin")
    link = commit(tmp_path, "A non-regular pin")
    assert link in verify()[1] and "regular file" in verify()[1]


def test_an_existing_rule_cannot_lose_its_pin_and_remain_active(tmp_path):
    init(tmp_path)
    write_model(tmp_path, "25.00")
    rule = refresh(tmp_path)
    commit(tmp_path, "A pinned rule")
    pin = tmp_path / "rules-surface.json"
    pin.unlink()
    assert "Restore rules-surface.json" in verify_approvals(tmp_path, "release", "")[1]
    refresh(tmp_path)
    approvals = tmp_path / "rules-approvals.json"
    approvals.write_text('{"approvals": [], "approvals": []}')
    assert "Duplicate JSON key" in verify_approvals(tmp_path, "full", "")[1]
    record(
        tmp_path, {**decision(rule, "accepted"), "approvedAt": "2026-02-31T12:00:00Z"}
    )
    assert (
        verify_approvals(tmp_path, "release", "")[2]["approval_state"] == "unreadable"
    )
    record(tmp_path, {**decision(rule, "accepted"), "subject": "example"})
    assert (
        "Invalid rules-approvals.json" in verify_approvals(tmp_path, "release", "")[1]
    )


def test_shallow_history_requires_resolved_references(tmp_path, monkeypatch):
    remote = tmp_path / "upstream"
    remote.mkdir()
    init(remote)
    commit(remote, "Initial")
    sha = commit(remote, "Current")
    checkout = tmp_path / "shallow"
    git(tmp_path, "clone", "--depth=1", remote.as_uri(), str(checkout))
    with pytest.raises(ValueError, match="full history"):
        _baselines(checkout, True)
    monkeypatch.setenv("TERP_RULES_BASE_REF", sha)
    monkeypatch.setenv("TERP_RULES_RELEASE_REF", "none")
    assert _baselines(checkout, True)["change base"] == sha


def test_unreadable_checkout_and_unprotected_approval_files(tmp_path, monkeypatch):
    init(tmp_path)
    record(tmp_path)
    path = tmp_path / "rules-approvals.json"
    target = tmp_path / "some-other-file"
    path.rename(target)
    path.symlink_to(target)
    assert (
        "regular file under owner review" in verify_approvals(tmp_path, "full", "")[1]
    )
    sha = commit(tmp_path, "A regular commit")
    # Simulate damaged checkout metadata. A ref that exists but isn't a commit
    # must not be interpreted as first adoption.
    (tmp_path / ".git/refs/heads/main").write_text(
        git(tmp_path, "rev-parse", sha + ":some-other-file") + "\n"
    )
    assert "HEAD commit" in verify_approvals(tmp_path, "full", "")[1]
    monkeypatch.setenv("PATH", "")
    assert "Install Git" in verify_approvals(tmp_path, "release", "")[1]


def test_manifest_command_preserves_the_profiles_approval_policy(tmp_path):
    init(tmp_path)
    write_model(tmp_path, "25")
    refresh(tmp_path)
    for profile, expected in (("full", 0), ("release", 1)):
        check = next(
            c
            for c in verify_manifest(profile)["checks"]
            if c["id"] == "rules-approvals"
        )
        command = check["command"].split()
        assert command[0] == "terp"
        try:
            cli(tmp_path, *command[1:])
        except subprocess.CalledProcessError as exc:
            assert exc.returncode == expected and "Owner decisions needed" in exc.stderr
        else:
            assert expected == 0


def test_rules_declared_with_no_record_wait_for_the_owner_and_hold_a_release(
    tmp_path, capsys
):
    """No rules-surface.json is not an exemption: the declared rules wait for first adoption."""
    init(tmp_path)
    (tmp_path / "app").mkdir()
    commit(tmp_path, "An app with no business rules")
    assert check(tmp_path, "release", capsys)[1]["approval_state"] == "not_adopted"
    write_model(tmp_path, "25.00")
    code, result = check(tmp_path, "full", capsys)
    assert (code, result["approval_state"]) == (0, "pending")
    assert "commits no reviewed record" in result["output_tail"]
    assert [row["id"] for row in result["rule_reviews"]] == ["quote.discount-ceiling"]
    assert check(tmp_path, "release", capsys)[0] == 1
    record(tmp_path, decision(refresh(tmp_path), "accepted"))
    code, result = check(tmp_path, "release", capsys)
    assert (code, result["approval_state"]) == (0, "approved")
