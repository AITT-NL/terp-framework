"""The framework's full mutation run, held to a record that only shrinks (ADR 0232 decision 10).

The ``diff-mutation`` check asks a change about the lines it writes. The framework's own suite
is asked the same question of every line, on a schedule (``.github/workflows/mutation.yml``):
a full run costs hours, which no single change should pay. Each package is split into shards by
a stable hash of each file's path, so a new file never moves an old one to another shard. A
shard runs mutmut over its files with the whole suite selected, and writes what it found.
``check`` adds the shards up per package and compares the mutants no test detected with
``tools/mutation-record.json``: more is red and names the functions that hold them; fewer says
how to lower the record, which ``record`` does and never raises. A count is only compared with
one the same tools measured: the record names the mutmut and Python it was measured with, and a
run with other tools is red until ``record`` takes a new baseline, the one time it writes a
count larger than the one it held.

mutmut imports mutated code from ``src/`` (or ``source/``, or the project root) and names each
mutant from its path, so the run copies each package's ``src/terp`` tree to ``src/terp`` in a
copy of the repository, beside the original layout the tests read files from.

    python tools/framework_mutation.py run --package core --shard 0 --work .mutation --minutes 300
    python tools/framework_mutation.py check --results .mutation
    python tools/framework_mutation.py record --results .mutation
"""

from __future__ import annotations

import argparse
import importlib.metadata
import json
import os
import pathlib
import shutil
import subprocess
import sys
import zlib
from collections import Counter
from collections.abc import Callable, Iterable

ROOT = pathlib.Path(__file__).resolve().parents[1]
RECORD = ROOT / "tools" / "mutation-record.json"

#: Each package, the directories its source lives in, and how many shards its run takes. A
#: shard is sized to finish well inside one runner job; a package that outgrows its shards gets
#: more here, and the workflow's matrix follows (held by ``test_framework_mutation``).
PACKAGES: dict[str, tuple[str, int]] = {
    "core": ("packages/backend/core/src/terp/core", 2),
    "arch": ("packages/backend/arch/src/terp/arch", 2),
    "cli": ("packages/backend/cli/src/terp/cli", 4),
    "migrations": ("packages/backend/migrations/src/terp/migrations", 1),
    "capabilities": ("packages/backend/capabilities/*/src/terp/capabilities", 2),
}

#: Where pytest collects the framework's tests (``[tool.pytest.ini_options] testpaths``).
TESTS = ("tests", "apps/example/tests")

#: How long mutmut has, after it is told to stop, to stop its workers before it is killed.
GRACE_MINUTES = 10


#: How the tool starts a process: ``subprocess.run``, or a stand-in a test passes.
Runner = Callable[..., subprocess.CompletedProcess]


class MutationRunError(RuntimeError):
    """The run could not reach a verdict; its message names the cause."""


def tools() -> dict[str, str]:
    """What measures a run: counts compare only between runs the same tools measured."""
    return {
        "mutmut": importlib.metadata.version("mutmut"),
        "python": f"{sys.version_info.major}.{sys.version_info.minor}",
    }


def _said(measured_with: dict | None) -> str:
    if not measured_with:
        return "tools it does not name"
    return f"mutmut {measured_with['mutmut']} on Python {measured_with['python']}"


def shard_of(path: str, shards: int) -> int:
    """The shard *path* belongs to: stable for a path whatever else the package holds."""
    return zlib.crc32(path.encode("utf-8")) % shards


def package_files(root: pathlib.Path, package: str) -> list[str]:
    """The package's Python files, as the copy names them: ``src/terp/...``."""
    pattern, _ = PACKAGES[package]
    files = []
    for source in sorted(root.glob(pattern)):
        files += [
            # A source directory is `<distribution>/src/terp/<name>`: the copy keeps what is below `src`.
            "src/" + path.relative_to(source.parents[1]).as_posix()
            for path in sorted(source.rglob("*.py"))
            if "__pycache__" not in path.parts
        ]
    return files


def shard_files(root: pathlib.Path, package: str, shard: int) -> list[str]:
    _, shards = PACKAGES[package]
    if not 0 <= shard < shards:
        raise MutationRunError(f"{package} runs in {shards} shard(s), numbered 0 to {shards - 1}")
    return [path for path in package_files(root, package) if shard_of(path, shards) == shard]


def lay_out(root: pathlib.Path, tree: pathlib.Path, files: Iterable[str], *, run: Runner = subprocess.run) -> None:
    """Copy the tracked tree to *tree*, each package's ``src/terp`` beside it, and configure mutmut."""
    if tree.exists():
        shutil.rmtree(tree)
    listed = run(["git", "ls-files", "-z"], cwd=root, check=True, capture_output=True).stdout.decode("utf-8")
    for name in filter(None, listed.split("\0")):
        source = root / name
        if name.startswith("node_modules/") or not source.is_file():
            continue
        target = tree / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, target)
    # A checkout of what is tracked, as the suite reads it: a test that asks Git which files are
    # tracked, or where the checkout ends, is asked in the copy mutmut runs it in. The copies
    # under `src/` stay untracked, so nothing that lists tracked files sees a package twice.
    for args in (["init", "-q"], ["add", "-A", "-f"], ["commit", "-q", "--no-verify", "-m", "The tree under test"]):
        run(
            ["git", "-c", "user.name=mutation run", "-c", "user.email=mutation-run@invalid", *args],
            cwd=tree, check=True, capture_output=True,
        )
    # The lock is not tracked, and the suite reads it: the copy holds the one the checkout
    # resolved, untracked there too.
    if (root / "uv.lock").is_file():
        shutil.copy2(root / "uv.lock", tree / "uv.lock")
    for source in sorted((tree / "packages/backend").glob("**/src/terp")):
        shutil.copytree(source, tree / "src/terp", dirs_exist_ok=True)
    tops = sorted(entry.name for entry in tree.iterdir() if entry.name not in {"pyproject.toml", "mutants"})
    with (tree / "pyproject.toml").open("a", encoding="utf-8") as manifest:
        manifest.write(
            "\n\n# Written by tools/framework_mutation.py (ADR 0232 decision 10).\n[tool.mutmut]\n"
            f"source_paths = {json.dumps(sorted(files))}\n"
            f"also_copy = {json.dumps(tops)}\n"
            f"pytest_add_cli_args_test_selection = {json.dumps(list(TESTS))}\n"
            'pytest_add_cli_args = ["-p", "no:cacheprovider"]\n'
            "use_git_change_detection = false\ntrack_dependencies = false\n"
            # Each run of the suite in a process of its own: a test that declares a table in its
            # body cannot run twice in one, and mutmut's default runs it for the stats, then for
            # the clean run, then forks every mutant from that same process.
            'process_isolation = "forkserver"\n'
        )


def results(tree: pathlib.Path) -> dict:
    """What mutmut recorded for each mutant under *tree*: detected, undetected, or not run."""
    from terp.cli.diff_mutation import _DETECTED, _OUT_OF_TIME

    mutants = detected = not_run = 0
    undetected: Counter[str] = Counter()
    for meta in sorted((tree / "mutants").rglob("*.meta")):
        for key, code in json.loads(meta.read_text(encoding="utf-8"))["exit_code_by_key"].items():
            mutants += 1
            if code is None:
                not_run += 1
            elif code in _DETECTED | _OUT_OF_TIME:
                detected += 1
            else:
                undetected[key.partition("__mutmut_")[0]] += 1
    return {
        "mutants": mutants,
        "detected": detected,
        "notRun": not_run,
        "undetected": dict(sorted(undetected.items())),
    }


def _contracts_in(root: pathlib.Path) -> pathlib.Path:
    """Where the contracts package lies in the checkout, as the package itself says (ADR 0082)."""
    import terp_spec

    try:
        return terp_spec.spec_dir().resolve().relative_to(root.resolve())
    except ValueError:
        raise MutationRunError(
            f"terp_spec is imported from {terp_spec.spec_dir()}, not from this checkout: run the "
            "tool with the workspace's environment (`uv run`)"
        ) from None


def run_shard(
    root: pathlib.Path,
    work: pathlib.Path,
    package: str,
    shard: int,
    children: int,
    *,
    minutes: int | None = None,
    run: Runner = subprocess.run,
) -> pathlib.Path:
    """Run one shard and write its results to ``<work>/results-<package>-<shard>.json``.

    With *minutes*, mutmut is told to stop (SIGINT) once they are up. It stops its workers and
    keeps every verdict it saved as it went, so a shard out of time still writes what it found:
    the mutants it did not reach count as not run, and ``check`` names the shard as unfinished.
    """
    files = shard_files(root, package, shard)
    if not files:
        raise MutationRunError(f"{package} shard {shard} holds no Python file")
    tree = work / f"{package}-{shard}"
    lay_out(root, tree, files, run=run)
    # mutmut runs the suite in `mutants/`, importing from its `src/` and its root, and a test that
    # starts an interpreter of its own imports from the path: it names the same two, so the child
    # runs the copy's code, and the mutant under test, which it inherits. The contracts package is
    # a workspace member imported from where it lies in the checkout, and a test holds it to the
    # tree the test runs in, so the copy's own goes first. Each exists before the run starts: a
    # missing directory on the path is remembered as missing.
    mutants = tree / "mutants"
    contracts = mutants / _contracts_in(root)
    paths = [contracts, mutants / "src", mutants]
    for directory in paths:
        directory.mkdir(parents=True, exist_ok=True)
    path = os.pathsep.join([*map(str, paths), *filter(None, [os.environ.get("PYTHONPATH")])])
    argv = [sys.executable, "-m", "mutmut", "run", "--max-children", str(children)]
    if minutes is not None:
        argv = ["timeout", "--signal=INT", f"--kill-after={GRACE_MINUTES}m", f"{minutes}m", *argv]
    done = run(argv, cwd=tree, env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1", "PYTHONPATH": path}, check=False)
    found = results(tree)
    found.update(package=package, shard=shard, exitCode=done.returncode, tools=tools())
    out = work / f"results-{package}-{shard}.json"
    out.write_text(json.dumps(found, indent=2) + "\n", encoding="utf-8")
    return out


def _measured(results_dir: pathlib.Path) -> tuple[dict[str, dict], list[str], list[dict | None]]:
    """Each package's totals over its shards, what keeps a package from a verdict, and each set
    of tools a shard names."""
    totals: dict[str, dict] = {}
    problems: list[str] = []
    seen: list[dict | None] = []
    for package, (_, shards) in PACKAGES.items():
        total = {"mutants": 0, "detected": 0, "undetected": Counter()}
        for shard in range(shards):
            path = results_dir / f"results-{package}-{shard}.json"
            if not path.is_file():
                problems.append(f"{package} shard {shard} wrote no results: its run did not finish")
                continue
            found = json.loads(path.read_text(encoding="utf-8"))
            if found.get("tools") not in seen:
                seen.append(found.get("tools"))
            if found["exitCode"] != 0 or found["notRun"] or not found["mutants"]:
                problems.append(
                    f"{package} shard {shard} did not finish: mutmut exited {found['exitCode']} "
                    f"with {found['notRun']} of {found['mutants']} mutants not run"
                )
                continue
            total["mutants"] += found["mutants"]
            total["detected"] += found["detected"]
            total["undetected"].update(found["undetected"])
        totals[package] = total
    return totals, problems, seen


def _read_record(path: pathlib.Path) -> tuple[dict | None, dict[str, int]]:
    """The tools the record was measured with, and its count for each package."""
    if not path.is_file():
        return None, {}
    document = json.loads(path.read_text(encoding="utf-8"))
    return document.get("tools"), {name: entry["undetected"] for name, entry in document["packages"].items()}


def _mixed(seen: list[dict | None]) -> str:
    return f"the shards ran with different tools ({'; '.join(map(_said, seen))}): run them again together"


def check(results_dir: pathlib.Path, record: pathlib.Path = RECORD) -> tuple[int, str]:
    """Red where a package has more undetected mutants than its record, or none, or no verdict,
    and where the run's tools are not the ones the record was measured with."""
    totals, problems, seen = _measured(results_dir)
    held_tools, recorded = _read_record(record)
    lines, red = [], bool(problems)
    lines += [f"red: {problem}" for problem in problems]
    if len(seen) > 1:
        return 1, "\n".join([*lines, f"red: {_mixed(seen)}"])
    other_tools = bool(recorded) and seen != [held_tools]
    if other_tools:
        red = True
        lines.append(
            f"red: this run was measured with {_said(seen[0] if seen else None)}, the record with "
            f"{_said(held_tools)}: their counts do not compare. Take a new baseline with "
            "`python tools/framework_mutation.py record`"
        )
    for package, total in totals.items():
        if any(line.startswith(f"red: {package} ") for line in lines):
            continue
        now = sum(total["undetected"].values())
        held = recorded.get(package)
        summary = f"{package}: {now} of {total['mutants']} mutants no test detects"
        if other_tools:
            lines.append(summary)
        elif held is None:
            red = True
            lines.append(f"red: {summary}, and the record holds none: record it with `python tools/framework_mutation.py record`")
        elif now > held:
            red = True
            worst = ", ".join(f"{name} ({count})" for name, count in total["undetected"].most_common(10))
            lines.append(
                f"red: {summary}, {now - held} more than the record's {held}. A test that notices "
                f"them is the fix; the record only shrinks. Most undetected: {worst}"
            )
        elif now < held:
            lines.append(f"{summary}, {held - now} fewer than the record's {held}: lower it with `python tools/framework_mutation.py record`")
        else:
            lines.append(f"{summary}, as the record holds")
    return int(red), "\n".join(lines)


def record(results_dir: pathlib.Path, path: pathlib.Path = RECORD) -> tuple[int, str]:
    """Write each finished package's count where the record holds none or a larger one.

    A run with other tools than the record's takes a new baseline: the record then holds only
    what those tools measured, larger counts included, and nothing the old tools measured.
    """
    totals, problems, seen = _measured(results_dir)
    if len(seen) > 1:
        return 1, f"refused: {_mixed(seen)}"
    held_tools, recorded = _read_record(path)
    finished = {package for package in totals if not any(p.startswith(f"{package} ") for p in problems)}
    if not finished:
        return 1, "refused: no package finished, so there is nothing to record"
    (measured_with,) = seen
    if measured_with is None:
        return 1, "refused: the results do not name the tools that measured them"
    baseline = measured_with != held_tools
    if baseline:
        recorded = {}
    raised = [
        package
        for package in sorted(finished)
        if package in recorded and sum(totals[package]["undetected"].values()) > recorded[package]
    ]
    if raised:
        return 1, f"refused: the record only shrinks, and {', '.join(raised)} measured more than it holds"
    for package in finished:
        recorded[package] = sum(totals[package]["undetected"].values())
    document = {
        "schemaVersion": 1,
        "tools": measured_with,
        "packages": {name: {"undetected": recorded[name]} for name in sorted(recorded)},
    }
    path.write_text(json.dumps(document, indent=2) + "\n", encoding="utf-8")
    said = ", ".join(f"{name} {recorded[name]}" for name in sorted(finished))
    if baseline:
        return 0, f"recorded a new baseline, measured with {_said(measured_with)}: {said}"
    return 0, f"recorded: {said}"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(dest="command", required=True)
    one = commands.add_parser("run", help="run one shard of one package")
    one.add_argument("--package", choices=sorted(PACKAGES), required=True)
    one.add_argument("--shard", type=int, default=0)
    one.add_argument("--work", type=pathlib.Path, default=ROOT / ".mutation")
    one.add_argument("--max-children", type=int, default=os.cpu_count() or 1)
    one.add_argument("--minutes", type=int, help="stop the run after this long and write what it found")
    for name in ("check", "record"):
        command = commands.add_parser(name, help=f"{name} the shards' results against the record")
        command.add_argument("--results", type=pathlib.Path, default=ROOT / ".mutation")
        command.add_argument("--record", type=pathlib.Path, default=RECORD)
    args = parser.parse_args(argv)
    try:
        if args.command == "run":
            args.work.mkdir(parents=True, exist_ok=True)
            print(run_shard(ROOT, args.work.resolve(), args.package, args.shard, args.max_children, minutes=args.minutes))
            return 0
        code, text = (check if args.command == "check" else record)(args.results, args.record)
    except MutationRunError as exc:
        print(f"red: {exc}", file=sys.stderr)
        return 1
    print(text)
    return code


if __name__ == "__main__":
    raise SystemExit(main())
