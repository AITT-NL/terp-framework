"""Split only the frontend mutation check across CI jobs.

Every job independently selects the complete change from Git. A receipt records
which part succeeded. CI must require each job and supply its own artifacts.
These coordination files carry no authority to make a release claim.
"""

from __future__ import annotations

import argparse
import hashlib
from importlib.metadata import version
import json
import os
from pathlib import Path

from terp.cli._output import emit
from terp.cli.diff_mutation_frontend import Change, _run, frontend_change
from terp.cli.diff_mutation_lines import MutationError, _git


def add_parts_parser(commands):
    parser = commands.add_parser(
        "frontend-mutation", allow_abbrev=False,
        help="Run one part of frontend-diff-mutation or check that every CI part succeeded",
    )
    parser.add_argument("--root", type=Path, default=Path("."), help="Clean project checkout")
    parser.add_argument("--results", type=Path, required=True, help="Dedicated directory outside the checkout")
    parser.add_argument("--run-id", required=True, help="Unique ID shared by all jobs of this attempt")
    parser.add_argument("--parts", type=int, required=True, help="Number of jobs in the matrix (1 to 256)")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--part", type=int, help="Run this job (numbered from 1)")
    mode.add_argument("--collect", action="store_true", help="Require a matching success receipt from every job")


def _partition(change: Change, count: int) -> list[list[str]]:
    """Longest files first, with stable ties. A file belongs to exactly one job."""
    groups: list[list[str]] = [[] for _ in range(count)]
    sizes = [0] * count
    for path in sorted(change.handed, key=lambda p: (-len(change.handed[p]), p)):
        index = sizes.index(min(sizes))
        groups[index].append(path)
        sizes[index] += len(change.handed[path])
    return groups


def _plan(root: Path, count: int, run: str) -> tuple[Change, list[list[str]], str]:
    if _git(root, "status", "--porcelain", "--untracked-files=normal"):
        raise MutationError("use a clean checkout with all changes committed")
    change = frontend_change(root)
    if os.environ.get("TERP_RULES_BASE_REF") != change.base:
        raise MutationError("set TERP_RULES_BASE_REF to the full change base commit on every job")
    groups = _partition(change, count)
    manifest = {
        "format": 1, "cli": version("terp-cli"), "run": run, "base": change.base,
        "head": _git(root, "rev-parse", "HEAD").strip(), "project": _git(root, "rev-parse", "--show-prefix"),
        "groups": groups, "lines": {name: sorted(lines) for name, lines in change.written.items()},
    }
    digest = hashlib.sha256(json.dumps(manifest, sort_keys=True).encode()).hexdigest()
    return change, groups, digest


def _receipt(index: int, count: int, digest: str) -> bytes:
    return f"frontend-diff-mutation {index}/{count} {digest} passed\n".encode()


def _collect(directory: Path, count: int, digest: str) -> None:
    expected = {f"part-{i}.txt": i for i in range(1, count + 1)}
    if {entry.name for entry in directory.iterdir()} != expected.keys():
        raise MutationError("expected exactly one receipt per part in the results directory")
    for name, index in expected.items():
        path = directory / name
        if path.is_symlink() or not path.is_file() or path.read_bytes() != _receipt(index, count, digest):
            raise MutationError(f"{name} does not match this run, change and partition")
    emit(f"frontend-diff-mutation: all {count} parts accounted for")


def run_parts(args: argparse.Namespace) -> int:
    try:
        root, directory = args.root.resolve(), args.results.resolve()
        checkout = Path(_git(root, "rev-parse", "--show-toplevel").removesuffix("\n")).resolve()
        if directory.is_relative_to(checkout):
            raise MutationError("place --results outside the checkout")
        if not args.run_id.strip():
            raise MutationError("--run-id must identify this attempt")
        index, count = args.part, args.parts
        if not 1 <= count <= 256 or (index is not None and not 1 <= index <= count):
            raise MutationError("use 1 <= --part <= --parts <= 256")
        change, groups, digest = _plan(root, count, args.run_id)
        if args.collect:
            _collect(directory, count, digest)
            return 0
        paths = groups[index - 1]
        part = Change(change.base, {p: change.written[p] for p in paths}, {p: change.handed[p] for p in paths})
        directory.mkdir(parents=True, exist_ok=True)
        # Reserve a part before running it. Interrupted and failed jobs leave no success.
        with (directory / f"part-{index}.txt").open("xb") as receipt:
            emit(f"frontend-diff-mutation part {index}/{count} covers {len(paths)} file(s)")
            code, message, _ = _run(root, part)
            emit(message)
            if code:
                return code
            if _plan(root, count, args.run_id)[2] != digest:
                raise MutationError("the checkout changed during the run")
            receipt.write(_receipt(index, count, digest))
        return 0
    except (MutationError, OSError, ValueError) as exc:
        emit(f"frontend-diff-mutation: {exc}")
        return 1
