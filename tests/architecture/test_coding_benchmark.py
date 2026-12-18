"""The offline comparison must not execute a response during review."""

import json
import subprocess
import sys
from pathlib import Path

import pytest

BENCH = Path(__file__).resolve().parents[2] / "tools/coding_benchmark"


def invoke(*args):
    return subprocess.run(
        [sys.executable, "-X", "utf8", str(BENCH / "run.py"), *args],
        capture_output=True, encoding="utf-8", timeout=390 if args[0] == "score" else 30,
    )


@pytest.mark.parametrize("task", ["validate", "preview", "filter"])
def test_prompt_only_contains_selected_material(task):
    guided = invoke("prompt", task)
    bare = invoke("prompt", task, "--bare")
    assert guided.returncode == bare.returncode == 0
    assert len(guided.stdout) > len(bare.stdout)
    assert ("--- router.py ---" in bare.stdout) == (task == "filter")
    assert ("--- schemas.py ---" in bare.stdout) == (task != "filter")
    assert "class TestFilter" not in guided.stdout


@pytest.mark.parametrize("task", ["validate", "preview", "filter"])
def test_chat_scope(task):
    guided = invoke("prompt", task, "--chat")
    bare = invoke("prompt", task, "--chat", "--bare")
    assert guided.returncode == bare.returncode == 0
    assert "Do not glob" in bare.stdout and "app/modules/tickets/" in bare.stdout
    assert ("router.py" in guided.stdout) == (task == "filter")
    assert ("Query(None" in guided.stdout) == (task == "filter")
    assert "Query(None" not in bare.stdout and "class Ticket" not in guided.stdout


def test_unchanged_control_fails_even_with_collect_only(tmp_path, monkeypatch):
    # Only this repository's unchanged, trusted fixture is run in this test.
    folder = tmp_path / "answer"
    folder.mkdir()
    (folder / "schemas.py").write_bytes((BENCH / "base/app/modules/tickets/schemas.py").read_bytes())
    review = invoke("review", "validate", folder / ".." / "answer")
    assert review.returncode == 0
    monkeypatch.setenv("PYTEST_ADDOPTS", "--collect-only")
    result = invoke("score", "validate", folder, "--reviewed", review.stdout.split()[-1], "--label", "base")
    assert result.returncode == 1, result.stderr
    summary = json.loads(result.stdout)
    assert summary["checks"]["tests"] == 1 and not summary["passed"], result.stderr
    assert "test_bad_name" in result.stderr


def test_review_does_not_import_candidate_or_accept_changed_bytes(tmp_path):
    source = tmp_path / "schemas.py"
    source.write_text("raise RuntimeError('Never import this')\n", encoding="utf-8")
    review = invoke("review", "validate", tmp_path)
    assert review.returncode == 0 and "+raise RuntimeError" in review.stdout
    digest = review.stdout.split()[-1]
    assert len(digest) == 64
    score = ("--reviewed", digest, "--label", "demo")
    other = invoke("score", "preview", tmp_path, *score)
    assert other.returncode == 2 and "exact candidate" in other.stderr
    source.write_text("x = 2\n", encoding="utf-8")
    changed = invoke("score", "validate", tmp_path, *score)
    assert changed.returncode == 2 and "exact candidate" in changed.stderr
    (tmp_path / "conftest.py").write_text("raise RuntimeError\n", encoding="utf-8")
    assert invoke("review", "validate", tmp_path).returncode == 2


@pytest.mark.parametrize("content", [b"a" * 65537, b"boo\x1b\n", b"\xff\n", b"no newline"])
def test_reject_unsafe_display_or_unbounded_output(tmp_path, content):
    (tmp_path / "schemas.py").write_bytes(content)
    assert invoke("review", "validate", tmp_path).returncode == 2
