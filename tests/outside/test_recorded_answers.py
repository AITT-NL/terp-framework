"""The example app answers as its recorded cases say (ADR 0273).

``cases/`` holds requests with the whole answer beside each and the rows that changed. They say
what an app's clients see today, not what is right: a change that means to alter an answer takes
the difference into the files, one kind at a time, and its reviewer reads it there.
"""

from __future__ import annotations

import json
import pathlib
import re

from outside_app import EXAMPLE, started
from outside_player import Book, Player, report

#: The first word of the path of every operation an app has without a module of its own.
SHARED = ("access", "audit", "auth", "groups", "me", "users")

#: An operation no case shows a good answer of, and why.
NO_GOOD_ANSWER = {
    "GET /api/v1/access/model": "its answer is over a thousand lines, and authz-surface.json holds the same facts",
}


def test_the_example_app_answers_as_recorded(terp_pg_url: str, tmp_path: pathlib.Path) -> None:
    """One test for all cases: a kind of difference is named once, however many cases show it."""
    with started(terp_pg_url, tmp_path) as app:
        found = Book().compare(Player(app))
    assert not found, report(found)


def _shared_operations() -> list[str]:
    paths = json.loads((EXAMPLE / "openapi.json").read_text(encoding="utf-8"))["paths"]
    return [
        f"{method.upper()} {path}"
        for path, methods in paths.items()
        if path.startswith("/api/v1/") and path.split("/")[3] in SHARED
        for method in methods
    ]


def without_a_good_answer(operations: list[str], cases: list[dict]) -> list[str]:
    """The *operations* that no step of *cases* calls with success."""
    good = {
        step["call"].partition("?")[0]
        for case in cases
        for step in case["steps"]
        if step.get("answer", {}).get("status", 500) < 400
    }
    shapes = {operation: re.sub(r"\\\{\w+\\\}", "[^/]+", re.escape(operation)) for operation in operations}
    return [operation for operation, shape in shapes.items() if not any(re.fullmatch(shape, call) for call in good)]


def test_every_shared_operation_has_a_case_with_its_good_answer() -> None:
    operations = _shared_operations()
    assert len(operations) >= 31, "the shared operations were not found in openapi.json"
    missing = without_a_good_answer(operations, [case for _, case in Book().cases()])
    assert missing == list(NO_GOOD_ANSWER)
