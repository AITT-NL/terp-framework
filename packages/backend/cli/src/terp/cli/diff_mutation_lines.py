"""What a change writes, for ``diff-mutation`` (ADR 0232): its lines, and its functions mutmut mutates.

The line selector is this check's own, because mutmut selects tests by function and mutates whole
functions. This module reads the change from Git (the change base the business-rule checks read,
under the roots the architecture gate scans), keeps the Python lines it adds or edits, and names the
functions holding one by mutmut's own names, mirroring mutmut's selection: what it never mutates is
named with the reason, never passed over. It also reads which lines a mutant alters, because
mutmut gives the place of a whole call for each of its arguments. :mod:`terp.cli.diff_mutation`
runs mutmut and judges.
"""

from __future__ import annotations

import ast
import os
import pathlib
import re
import shutil
import subprocess
import tomllib
from collections.abc import Callable, Iterable
from typing import Any

_HUNK = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,(\d+))? @@")


class MutationError(Exception):
    """The check cannot reach a verdict, and says what would let it."""


def _git(root: pathlib.Path, *args: str) -> str:
    git = shutil.which("git")
    if git is None:
        raise MutationError("diff-mutation reads the change from Git: install Git")
    done = subprocess.run(  # noqa: S603 - fixed Git subcommands with separate arguments
        [git, "-C", str(root), "-c", "core.quotePath=off", *args],
        capture_output=True, text=True, encoding="utf-8", errors="replace", check=False,
    )
    if done.returncode:
        raise MutationError(f"git {args[0]} failed: {done.stderr.strip()}")
    return done.stdout


def _source(root: pathlib.Path, path: str) -> str:
    try:
        return (root / path).read_text(encoding="utf-8")
    except (OSError, UnicodeError) as exc:
        raise MutationError(f"{path} cannot be read as UTF-8 text") from exc


def change_base(root: pathlib.Path) -> str:
    """The commit this change is measured from: the one the business-rule checks compare with."""
    from terp.cli.rules_approvals import _baselines

    refs = _baselines(root, False)  # its ValueError names the remedy; the caller reports it
    if refs is None:
        raise MutationError(
            "diff-mutation judges the lines a change writes and reads the change from Git, and "
            "this project is not a Git checkout: run it in the checkout, after `git init` and a "
            "first commit for a new project"
        )
    # No change base: the first commit, or none yet. Measured from the empty tree, every line
    # is the change's own.
    return refs.get("change base") or refs.get("working base") or _git(
        root, "hash-object", "-t", "tree", os.devnull
    ).strip()


def scanned_roots(root: pathlib.Path) -> list[str]:
    """The directories the architecture gate scans: ``app`` and what ``[tool.terp.arch]`` adds."""
    from terp.arch import declared_roots

    declared = declared_roots(root)  # an ArchDeclarationError names the remedy; the caller reports it
    return ["app", *(scan.path.relative_to(root).as_posix() for scan in declared)]


def test_paths(root: pathlib.Path) -> list[str]:
    """Where pytest collects this project's tests: ``[tool.pytest.ini_options] testpaths``."""
    manifest = root / "pyproject.toml"
    try:
        declared = tomllib.loads(manifest.read_text(encoding="utf-8")) if manifest.is_file() else {}
    except (OSError, UnicodeError, tomllib.TOMLDecodeError) as exc:
        raise MutationError("pyproject.toml cannot be read as TOML") from exc
    paths = declared.get("tool", {}).get("pytest", {}).get("ini_options", {}).get("testpaths")
    return [str(path).strip("/") for path in paths] if paths else ["tests"]


def _under(path: str, roots: Iterable[str]) -> bool:
    # A declared root may be nested (`services/worker`), so it is a path prefix.
    return any(path.startswith(f"{root.rstrip('/')}/") for root in roots)


def _in_scope(path: str, roots: Iterable[str], tests: Iterable[str] = ("tests",)) -> bool:
    """A Python file under a scanned root, less the tests pytest collects and the migrations.

    A test is a file where pytest collects tests, not a file named like one: a module elsewhere
    is code to judge whatever its name, so no name takes code out of the question.
    """
    return (
        path.endswith(".py")
        and _under(path, roots)
        and not _under(path, tests)
        and "migrations" not in path.split("/")[:-1]
    )


def written_lines(
    root: pathlib.Path, base: str, roots: Iterable[str], in_scope: Callable[[str, list[str]], bool]
) -> dict[str, set[int]]:
    """Each in-scope file the change writes, with every line it adds or edits.

    A file Git does not track yet is written whole. A renamed file counts only its edits, and a
    line the change deletes leaves nothing behind to mutate. *in_scope* says which paths count.
    """
    roots = list(roots)
    # --relative: paths from the project, not the repository, so an app below its
    # repository's root (a monorepo) reads its own change rather than none.
    diff = _git(root, "diff", "--no-color", "--no-ext-diff", "-U0", "--relative",
                "--find-renames", "--diff-filter=AMR", "--dst-prefix=b/", base, "--", *roots)
    found: dict[str, set[int]] = {}
    path, header = None, False
    # A header line is read only between `diff --git` and the first hunk, so an added line
    # whose own text starts with `++ ` is never taken for one.
    for line in diff.split("\n"):
        if line.startswith("diff --git "):
            path, header = None, True
        elif header and line.startswith("+++ "):
            if not line.startswith("+++ b/"):
                raise MutationError(f"Git wrote a path this check cannot read: {line[4:]}")
            # Git ends the name with a tab when it holds a space, so it cannot run into what
            # follows; the tab is not part of the name.
            path = line[len("+++ b/"):].removesuffix("\t")
        elif hunk := _HUNK.match(line):
            header = False
            if path and in_scope(path, roots):
                start, count = int(hunk.group(1)), int(hunk.group(2) or 1)
                found.setdefault(path, set()).update(range(start, start + count))
    untracked = _git(root, "ls-files", "-z", "--others", "--exclude-standard", "--", *roots)
    for path in untracked.split("\0"):
        if in_scope(path, roots):
            found[path] = set(range(1, len(_source(root, path).splitlines()) + 1))
    return found


def code_lines(
    root: pathlib.Path, written: dict[str, set[int]], comment: Callable[[str], bool]
) -> dict[str, set[int]]:
    """The written lines that hold code: a blank or comment-only line can carry no mutant."""
    code: dict[str, set[int]] = {}
    for path, lines in written.items():
        text = _source(root, path).splitlines()
        kept = {n for n in lines if n <= len(text) and text[n - 1].strip() and not comment(text[n - 1])}
        if kept:
            code[path] = kept
    return code


def changed_lines(root: pathlib.Path, base: str, roots: Iterable[str]) -> dict[str, set[int]]:
    """Each in-scope Python file the change writes, with the lines of code it adds or edits."""
    tests = test_paths(root)
    written = written_lines(root, base, roots, lambda path, scanned: _in_scope(path, scanned, tests))
    return code_lines(root, written, lambda line: line.strip().startswith("#"))


def _module(path: str) -> str:
    module = path.removesuffix(".py").replace("/", ".").removeprefix("src.")
    return f"{module}.".replace(".__init__.", ".")


#: The functions mutmut never mutates, whatever they hold.
_NEVER_MUTATED = frozenset({"__getattribute__", "__setattr__", "__new__"})

_FUNCTION = (ast.FunctionDef, ast.AsyncFunctionDef)


def _span(node: ast.stmt) -> range:
    first = min([node.lineno, *(d.lineno for d in getattr(node, "decorator_list", []))])
    return range(first, (node.end_lineno or node.lineno) + 1)


def _why_unmutated(node: ast.FunctionDef | ast.AsyncFunctionDef) -> str | None:
    """Why mutmut makes no mutant of a function it can reach, or None when it does mutate it.

    mutmut leaves a decorated function alone, because its trampoline would run the decorator
    again; a lone ``staticmethod`` or ``classmethod`` is the exception it makes.
    """
    decorators = node.decorator_list
    lone = len(decorators) == 1 and isinstance(decorators[0], ast.Name)
    if decorators and not (lone and decorators[0].id in ("staticmethod", "classmethod")):
        return "decorated"
    if node.name in _NEVER_MUTATED:
        return "mutmut never mutates it"
    return None


def touched_functions(
    source: str, path: str, lines: set[int]
) -> tuple[dict[str, range], list[tuple[int, str, str]]]:
    """The functions holding a changed line: those mutmut mutates, by its name for them, and
    those it does not, each with its line, its name in the source and why.

    mutmut reaches a module-level function, named ``x_<name>``, and a method of a module-level
    class, named ``xǁ<Class>ǁ<name>``; a function defined inside another is part of it. It
    reaches nothing else: not a method of a nested class, and not a function defined under an
    ``if``, a ``try``, a ``with`` or a loop.
    """
    mutated: dict[str, range] = {}
    unmutated: list[tuple[int, str, str]] = []

    def note(node: ast.stmt, name: str, why: str) -> None:
        if lines & set(_span(node)):
            unmutated.append((_span(node)[0], name, why))

    def outermost(node: ast.AST) -> Iterable[ast.FunctionDef | ast.AsyncFunctionDef]:
        for child in ast.iter_child_nodes(node):
            if isinstance(child, _FUNCTION):
                yield child
            else:
                yield from outermost(child)

    def unreached(node: ast.stmt, prefix: str, why: str) -> None:
        for function in outermost(node):
            note(function, prefix + function.name, why)

    def reached(node: ast.FunctionDef | ast.AsyncFunctionDef, owner: str) -> None:
        if not lines & set(_span(node)):
            return
        why = _why_unmutated(node)
        if why:
            unmutated.append((_span(node)[0], f"{owner}.{node.name}" if owner else node.name, why))
        else:
            key = f"xǁ{owner}ǁ{node.name}" if owner else f"x_{node.name}"
            mutated[_module(path) + key] = _span(node)

    try:
        tree = ast.parse(source, filename=path)
    except SyntaxError as exc:
        raise MutationError(
            f"{path} does not parse as Python, so no mutant can be made of it: "
            f"`python -m py_compile {path}` shows where"
        ) from exc
    for node in tree.body:
        if isinstance(node, _FUNCTION):
            reached(node, "")
        elif isinstance(node, ast.ClassDef):
            for member in node.body:
                if isinstance(member, _FUNCTION):
                    reached(member, node.name)
                elif isinstance(member, ast.ClassDef):
                    unreached(member, f"{node.name}.{member.name}.", "a method of a nested class")
                else:
                    unreached(member, f"{node.name}.", "defined under a statement mutmut does not enter")
        else:
            unreached(node, "", "defined under a statement mutmut does not enter")
    return mutated, sorted(unmutated)


def _alike(one: Iterable[str], other: Iterable[str]) -> int:
    """How many lines the two have in common before the first that differs."""
    count = 0
    for mine, theirs in zip(one, other, strict=False):
        if mine != theirs:
            break
        count += 1
    return count


def candidates(generator: Any, path: str, source: str, changed: set[int]) -> tuple[Any, list[int], list[str]]:
    """Build copies only for expressions that could reach a changed line.

    mutmut's generator can filter by the *start* of a node. A call or comparison
    can start several lines above the edit. Read the cheap spans first, then
    retain every mutation starting on a selected line so the generated numbers
    agree with the runner's. Only `altered_lines` decides which copies to test.
    """
    # The runner supplies its project's mutmut.mutation.file_mutation module.
    # mutmut is a development tool of the app, optional for the CLI itself.
    module, mutations, classes, functions = generator.create_mutations(path, source)
    spans = [m.source_span for m in mutations if m.source_span is not None]
    starts = {s.start_line for s in spans if not changed.isdisjoint(range(s.start_line, s.end_line + 1))}
    keep = [m for m in mutations if m.source_span is None or m.source_span.start_line in starts]
    # Distinguish functions with mutants elsewhere from ones with none at all.
    made, _ = touched_functions(source, path, {s.start_line for s in spans})
    copies = generator.combine_mutations_to_source(module, keep, classes, functions)
    return copies, sorted(starts), sorted(made)


def altered_lines(source: str, made: Any) -> dict[str, tuple[int, int]]:
    """The first and the last line of *source* that each mutant of *made* alters, by mutmut's name.

    *made* is what mutmut's ``mutate_file_contents`` gives for *source*. Its own place for a mutant
    is the expression it changed, which for a missing argument is the whole call: one line written
    in a call of twenty would answer for the nineteen it was added to. So the mutant's text is
    held beside that of the function it was made from. A line taken away from between equal ones
    could be any of them, and all of them count. Where mutmut's copy is not found in *source*, its own
    place stands, which asks about more lines and never about fewer.
    """
    written, copied = source.split("\n"), made.code.split("\n")

    def copy_of(name: str) -> list[str]:
        span = made.line_span_by_function_name[name]
        return copied[span.start - 1 : span.end]

    def start(name: str, within: int) -> int | None:
        """The line of *source* that the text of the function *within* starts on: found by the lines
        after its ``def``, which mutmut copies as they stand."""
        original = copy_of(name)
        head = next(at for at, line in enumerate(original) if name in line)
        body = original[head + 1 :]
        for at in range(max(1, within - len(body)), within + 1):
            if written[at : at + len(body)] == body:
                return at - head
        return None

    starts: dict[str, int | None] = {}
    lines: dict[str, tuple[int, int]] = {}
    for name, span in made.source_span_by_mutant_name.items():
        unmutated = f"{name.rpartition('__mutmut_')[0]}__mutmut_orig"
        if unmutated not in starts:
            starts[unmutated] = start(unmutated, span.start_line)
        first = starts[unmutated]
        if first is None:
            lines[name] = (span.start_line, span.end_line)
            continue
        original = [line.replace(unmutated, "") for line in copy_of(unmutated)]
        mutant = [line.replace(name, "") for line in copy_of(name)]
        above, below = _alike(original, mutant), _alike(reversed(original), reversed(mutant))
        # Within mutmut's own place: it writes ``in`` anew with the line break in front of it.
        lines[name] = (
            max(span.start_line, first + min(above, len(mutant) - below)),
            min(span.end_line, first + max(above, len(original) - below - 1)),
        )
    return lines


__all__ = [
    "MutationError",
    "altered_lines",
    "change_base",
    "changed_lines",
    "code_lines",
    "scanned_roots",
    "test_paths",
    "touched_functions",
    "written_lines",
]
