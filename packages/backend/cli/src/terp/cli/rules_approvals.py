"""Read owner decisions and compare the working rules with earlier rule pins."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from collections import defaultdict
from datetime import datetime

from terp.cli.authz_surface import is_pinned
from terp.cli.rules_surface import (
    ARTIFACT,
    _index,
    _unique_keys,
    _validator,
    holds_modules,
    live_rules,
    verify_surface,
)

APPROVALS = "rules-approvals.json"


def _git(root, *args, optional=False):
    git = shutil.which("git")
    if git is None:
        raise ValueError("Install Git to compare rule revisions")
    result = subprocess.run(  # noqa: S603 - fixed Git subcommands with separate arguments
        [git, "-C", str(root), *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )
    if result.returncode:
        if optional and result.returncode == 1:
            return ""
        raise ValueError(f"Git {args[0]} failed: {result.stderr.strip() or args[-1]}")
    return result.stdout.removesuffix("\n")


def _commit(root, ref):
    try:
        return _git(
            root, "rev-parse", "--verify", "--end-of-options", ref + "^{commit}"
        )
    except ValueError as exc:
        raise ValueError(f"Cannot resolve rule comparison ref {ref!r}: {exc}") from exc


def _baselines(root, release):
    """Use CI's immutable references when supplied, with offline Git defaults."""
    base = os.environ.get("TERP_RULES_BASE_REF")
    if base and not base.strip("0"):  # A branch-creation push has no 'before' commit.
        base = None
    prior = os.environ.get("TERP_RULES_RELEASE_REF") if release else None
    markers = (directory / ".git" for directory in (root, *root.parents))
    repo = any(
        marker.is_file() or (marker / "HEAD").exists() or (marker / "config").exists()
        for marker in markers
    )
    if not repo:
        if base or prior:
            raise ValueError("Rule comparison references need a Git checkout")
        return None
    refs = {}
    if base:
        refs["change base"] = _commit(root, base)
    if prior and prior != "none":
        refs["previous release"] = _commit(root, prior)
    if _git(root, "rev-parse", "--is-shallow-repository") == "true" and (
        not base or (release and not prior)
    ):
        raise ValueError("Fetch full history or supply the rule comparison references")
    head = _git(
        root, "rev-parse", "--verify", "--quiet", "HEAD^{commit}", optional=True
    )
    if not head:  # Unborn branch (an initial scaffold).
        branch = _git(root, "symbolic-ref", "HEAD")
        if _git(root, "for-each-ref", "--format=%(refname)", branch):
            raise ValueError("Cannot read the checkout's HEAD commit")
        return refs
    refs["working base"] = head
    parents = _git(root, "rev-list", "--parents", "-1", head).split()[1:]
    if not base:
        for branch in (
            "refs/remotes/origin/HEAD",
            "refs/heads/main",
            "refs/heads/master",
        ):
            target = _git(
                root, "rev-parse", "--verify", "--quiet", branch, optional=True
            )
            if target:
                refs["change base"] = _git(root, "merge-base", head, target)
                break
        if refs.get("change base", head) == head and parents:
            refs["change base"] = parents[0]
    if (
        release
        and not prior
        and parents
        and _git(root, "tag", "--merged", parents[0], "--list", "v[0-9]*")
    ):
        # Exclude a new tag on HEAD. The working base covers HEAD itself.
        tag = _git(
            root, "describe", "--tags", "--abbrev=0", "--match", "v[0-9]*", parents[0]
        )
        refs["previous version"] = _commit(root, "refs/tags/" + tag)
    return refs


def _blob(root, commit, name):
    entry = _git(root, "ls-tree", commit, "--", name)
    if not entry:
        return None
    mode, kind, oid = entry.split("\t")[0].split()
    if mode not in {"100644", "100755"} or kind != "blob":
        raise ValueError(f"{name} at {commit} must be a regular file")
    return _git(root, "cat-file", "blob", oid)


def _previous(root, refs):
    pins = {}
    for commit in set(refs.values()):
        try:
            raw = _blob(root, commit, ARTIFACT)
            pins[commit] = (
                _index(json.loads(raw, object_pairs_hook=_unique_keys))
                if raw is not None
                else {}
            )
        except ValueError as exc:
            raise ValueError(f"Cannot read {ARTIFACT} at {commit}: {exc}") from exc
    return pins


def _decisions(path):
    if not path.exists() and not path.is_symlink():
        return {}
    if path.is_symlink() or not path.is_file():
        raise ValueError(f"{APPROVALS} must be a regular file under owner review")
    return _parse_decisions(path.read_text(encoding="utf-8"))


def _parse_decisions(raw):
    doc = json.loads(raw, object_pairs_hook=_unique_keys)
    if error := next(_validator("rules-approvals").iter_errors(doc), None):
        raise ValueError(f"Invalid {APPROVALS} at {error.json_path}: {error.message}")
    decisions = defaultdict(list)
    for entry in doc["approvals"]:
        datetime.fromisoformat(entry["approvedAt"])  # Reject impossible calendar dates.
        key = (entry["subject"], entry["id"], entry["contentHash"], entry["outcome"])
        decisions[key].append({k: entry[k] for k in ("approvedBy", "approvedAt")})
    return decisions


def verify_approvals(root, profile, note_prefix):
    release = profile == "release"
    try:
        refs = _baselines(root, release)
        pins = _previous(root, refs or {})
        pin = root / ARTIFACT
        approvals = root / APPROVALS
        decisions = _decisions(approvals)
        # An empty approvals file still opts in. A ledger solely for confirming
        # examples is independent of adoption of the rules pin.
        rule_ledger = approvals.is_file() and (
            not decisions or any(subject == "rule" for subject, *_ in decisions)
        )
        adopted = (
            pin.exists()
            or pin.is_symlink()
            or rule_ledger
            or any(pins.values())
            or is_pinned(root, "rules-surface")
        )
        # An app that declares rules has adopted them, record or not: first adoption
        # starts with an empty previous set, so every live rule waits for its acceptance.
        current = live_rules(root) if adopted or holds_modules(root) else {}
        if not (adopted or current):
            return (
                0,
                f"{note_prefix}business-rule approvals not applicable.",
                {"approval_state": "not_adopted"},
            )
        if release and refs is None:
            raise ValueError("Release approval comparison needs a Git checkout")
        if adopted and current and not pin.is_file():
            raise ValueError(f"Restore {ARTIFACT} for the current declared rules")
        required = {
            (key, rule["contentHash"], "accepted") for key, rule in current.items()
        }
        for old in pins.values():
            required.update(
                (key, old[key]["contentHash"], "retired")
                for key in old.keys() - current.keys()
            )
        reviews = [
            {
                "id": key,
                "contentHash": digest,
                "outcome": outcome,
                "approvals": decisions.get(("rule", key, digest, outcome), []),
            }
            for key, digest, outcome in sorted(required)
        ]
    except (ValueError, OSError) as exc:
        return (
            1,
            f"Could not verify owner approvals. {exc}",
            {"approval_state": "unreadable"},
        )
    missing = [row for row in reviews if not row["approvals"]]
    result = {
        "approval_state": "pending" if missing else "approved",
        "rule_reviews": reviews,
        "compared_commits": refs or {},
    }
    from terp.cli.rule_evidence_changes import evidence_changes

    note, evidence = evidence_changes(root, pins, current)
    result.update(evidence)
    if missing:
        detail = "\n".join(
            f"  {row['id']}  {row['outcome']}  {row['contentHash']}" for row in missing
        )
        first = (
            ""
            if adopted
            else "This app declares business rules and commits no reviewed record of them. "
            f"Once the owner has reviewed them, commit {ARTIFACT} "
            "(terp inspect schema --format surface) with their decisions. "
        )
        return (
            int(release),
            f"{note_prefix}{first}Owner decisions needed in {APPROVALS}:\n{detail}{note}",
            result,
        )
    return 0, "All required rule owner decisions are recorded." + note, result


def run_rule_check(name, root, profile, note_prefix):
    if name == "rule-bounds":
        from terp.cli.rule_bounds import verify_bounds

        return verify_bounds(root, note_prefix)
    if name == "rule-examples":
        from terp.cli.rule_examples import verify_examples

        return verify_examples(root, note_prefix)
    if name == "rules-surface":
        return verify_surface(root, note_prefix)
    return verify_approvals(root, profile, note_prefix)
