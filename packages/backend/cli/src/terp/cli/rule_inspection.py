"""One look at the app for all rule checks of a ``terp verify`` run (ADR 0260).

Each rule check asks a fresh interpreter, because the ORM registry and the app's modules belong to
a process. Loading the app is nearly all that costs, and the checks of one run ask about the same
source. So the first one that asks starts an interpreter that answers for all of them. What it
cannot answer is not given: that check then asks an interpreter of its own, as it does outside a
run, so what it says about an app that does not load stays its own.

The ``decisions`` checks stay out of this. They read from the loaded modules which are the app's
own (:func:`terp.cli.decisions.app_module_folders`), and this look loads every model file.
"""

from __future__ import annotations

import json
import pathlib
from collections.abc import Iterable, Iterator
from contextlib import contextmanager, suppress
from typing import Any

from terp.cli.decisions import run_python

_CHILD = "import sys; from terp.cli.rule_inspection import _answer; _answer(sys.argv[1:])"

#: What each check asks for.
_ASKED_BY = {
    "rule-examples": "coverage", "rule-bounds": "record", "rules-surface": "record", "rules-approvals": "record",
}


class _Run:
    """What one run knows. Its rule checks run one after another, so nothing here needs a lock."""

    def __init__(self, root: pathlib.Path, names: list[str]) -> None:
        self.root, self._names = root, names
        self._answers: dict[str, str] | None = None

    def answers(self) -> dict[str, str]:
        """Each answer as the text its own interpreter prints, so every reader gets a copy."""
        if self._answers is None:
            self._answers = {}
            done = run_python(self.root, "-P", "-c", _CHILD, *self._names)
            with suppress(json.JSONDecodeError):  # the app printed something, or ended the process
                self._answers = {} if done.returncode else json.loads(done.stdout)
        return self._answers


_run: _Run | None = None


@contextmanager
def one_inspection(root: pathlib.Path, checks: Iterable[Any]) -> Iterator[None]:
    """While this is open, the rule checks among *checks* share one interpreter."""
    global _run
    asking = [_ASKED_BY[check.id] for check in checks if check.id in _ASKED_BY]
    _run = _Run(root, sorted(set(asking))) if len(asking) > 1 else None
    try:
        yield
    finally:
        _run = None


def given(name: str, root: pathlib.Path) -> Any | None:
    """The run's answer *name* about *root*, or ``None``: then the caller asks for itself."""
    text = _run.answers().get(name) if _run is not None and _run.root == root else None
    return None if text is None else json.loads(text)


def _answer(names: list[str]) -> None:
    from terp.cli._output import emit
    from terp.cli.rule_examples import _project_coverage
    from terp.cli.schema import inspect_schema

    answers: dict[str, str] = {}
    with suppress(Exception, SystemExit):  # after a failure this process holds half an app: stop
        # The coverage first: the record composes the app at its end, and the coverage's own does not.
        if "coverage" in names:
            answers["coverage"] = json.dumps(_project_coverage(pathlib.Path.cwd()))
        if "record" in names:
            answers["record"] = inspect_schema(app_root=".", fmt="surface")
    emit(json.dumps(answers))


__all__ = ["given", "one_inspection"]
