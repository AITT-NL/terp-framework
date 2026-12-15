"""Reproducible, offline challenges on a disposable tenant-private module."""

from __future__ import annotations

import argparse
import difflib
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
from importlib.metadata import version
from pathlib import Path
from time import monotonic

from tasks import GUIDE, TASKS

HERE = Path(__file__).resolve().parent
BASE = HERE / "base"
MODULE = Path("app/modules/tickets")


def prompt(task: str, bare: bool) -> str:
    names, request = TASKS[task]
    parts = [
        "Edit this synthetic Terp module using only the supplied material. Do not run tools.",
        "Return the complete replacement files for " + ", ".join(names) + ".",
        "Preserve unrelated code, access controls and routes.",
        request,
    ]
    if not bare:
        parts.append(GUIDE[task])
    for name in names:
        parts.extend([f"--- {name} ---", (BASE / MODULE / name).read_text(encoding="utf-8")])
    return "\n".join(parts)


def chat_prompt(task: str, bare: bool) -> str:
    """A fresh worktree already contains the inputs. Name them instead of pasting them."""
    names, request = TASKS[task]
    paths = " and ".join((MODULE / name).as_posix() for name in names)
    if len(names) == 1:
        start = f"Read {paths} once. Edit only that file with the edit tool."
        end = "Stop after the edit."
    else:
        start = f"Read {paths} once each. Edit only those two files with the edit tool."
        end = "Stop after the two edits."
    parts = [start, "Do not glob, grep, use shell or read more files."]
    if not bare:
        parts.append("The required API is provided here.")
    parts.append(request)
    if not bare:
        parts.append(GUIDE[task])
        if task == "filter":
            parts.append("Use Query(None, min_length=1, max_length=200) directly on the argument.")
    return " ".join([*parts, end, "Tests are run by the reviewer."])


def candidate(task: str, folder: Path) -> dict[str, str]:
    """Accept just the replacement files. Never copy a model's checkout or configuration."""
    names, _ = TASKS[task]
    resolved = folder.resolve(strict=True)
    if resolved != Path(os.path.abspath(folder)) or {p.name for p in resolved.iterdir()} != set(names):
        raise ValueError(f"Expected a plain folder containing only {', '.join(names)}")
    files = {}
    for name in names:
        path = resolved / name
        if path.resolve(strict=True) != path or not path.is_file() or path.stat().st_nlink != 1:
            raise ValueError("Expected regular unlinked files")
        with path.open("rb") as stream:
            raw = stream.read(65537)
        if len(raw) > 65536:
            raise ValueError("Candidate too large")
        text = raw.decode("utf-8").replace("\r\n", "\n")
        if not text.endswith("\n") or any(not c.isprintable() and c not in "\n\t" for c in text):
            raise ValueError("Use UTF-8 source with a final newline and no control characters")
        files[name] = text
    return files


def fingerprint(task: str, files: dict[str, str]) -> str:
    payload = json.dumps([task, files], sort_keys=True).encode()
    return hashlib.sha256(payload).hexdigest()


def inspect_changes(task: str, files: dict[str, str]) -> None:
    for name, text in files.items():
        before = (BASE / MODULE / name).read_text(encoding="utf-8")
        sys.stdout.writelines(difflib.unified_diff(
            before.splitlines(True), text.splitlines(True), "base/" + name, "candidate/" + name,
        ))
    print("SHA256", fingerprint(task, files))


def score(task: str, files: dict[str, str], reviewed: str, label: str) -> dict:
    if reviewed != fingerprint(task, files):
        raise ValueError("Review this exact candidate before execution")
    python = sys.executable
    commands = {
        "lint": [python, "-m", "ruff", "check", "--isolated", "--no-cache", "--select", "E9,F", "app"],
        "architecture": [python, "-c", "from terp.cli import main; main()", "check", "--format", "json"],
        "tests": [
            python, "-X", "utf8", "-m", "pytest", "-c", "pyproject.toml", "--noconftest",
            "-p", "terp.core._testing_module",
            "tests/tickets", f"acceptance.py::Test{task.title()}", "-q", "--tb=short", "--show-capture=no",
        ],
    }
    outcomes = {}
    # Ambient pytest options such as --collect-only or -k can turn missing behavior green.
    # Only load the fixture's explicit plugin, even on a developer's full workstation.
    allowed = {"PATH", "PATHEXT", "SYSTEMROOT", "WINDIR", "LANG", "LC_ALL", "LC_CTYPE"}
    env = {k: v for k, v in os.environ.items() if k.upper() in allowed}
    env["PYTEST_DISABLE_PLUGIN_AUTOLOAD"] = "1"
    start = monotonic()
    with tempfile.TemporaryDirectory() as temp:
        env.update(dict.fromkeys(("HOME", "USERPROFILE", "TMP", "TEMP", "TMPDIR"), temp))
        root = Path(temp) / "trial"
        shutil.copytree(BASE, root, ignore=shutil.ignore_patterns("__pycache__", ".*"))
        shutil.copyfile(HERE / "acceptance.py", root / "acceptance.py")
        for name, text in files.items():
            (root / MODULE / name).write_bytes(text.encode("utf-8"))
        for check, argv in commands.items():
            try:
                # Fixed commands and reviewed content only. Diagnostics stay on stderr.
                code = subprocess.run(  # noqa: S603
                    argv, cwd=root, env=env, stdout=sys.stderr, timeout=120, check=False
                ).returncode
            except subprocess.TimeoutExpired:
                code = 124
            outcomes[check] = code
    return {
        "task": task, "label": label, "sha256": reviewed, "terp": version("terp-core"),
        "checks": outcomes, "passed": all(code == 0 for code in outcomes.values()),
        "score_seconds": round(monotonic() - start, 2),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    for action in ("prompt", "review", "score"):
        sub = commands.add_parser(action)
        sub.add_argument("task", choices=TASKS)
        if action == "prompt":
            sub.add_argument("--bare", action="store_true", help="Omit the framework hints")
            sub.add_argument("--chat", action="store_true", help="Give a coding agent a scoped file-edit task")
        else:
            sub.add_argument("folder", type=Path)
        if action == "score":
            sub.add_argument("--reviewed", required=True, help="SHA256 from review")
            sub.add_argument("--label", required=True, help="Model and experiment identifier")
    args = parser.parse_args()
    if args.action == "prompt":
        render = chat_prompt if args.chat else prompt
        print(render(args.task, args.bare))
        return
    try:
        files = candidate(args.task, args.folder)
        if args.action == "review":
            inspect_changes(args.task, files)
            return
        result = score(args.task, files, args.reviewed, args.label)
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    print(json.dumps(result))
    if not result["passed"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
