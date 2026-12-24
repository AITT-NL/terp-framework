"""Plays the recorded cases. Not built yet: the tests beside it say what it has to do."""

from __future__ import annotations

import json
import pathlib
from datetime import datetime
from typing import Any

CASES = pathlib.Path(__file__).with_name("cases")
COMMAND = "uv run python tests/outside"
NOT_RECORDED = "a case without an answer"


def seconds_until_a_case_may_begin(now: datetime) -> float:
    return -1.0


class Names:
    def __init__(self, known: str, rows: dict[str, str], began: datetime) -> None:
        pass

    def show(self, value: Any) -> Any:
        return None


class Player:
    def __init__(self, app: Any) -> None:
        pass


def differences(want: Any, got: Any) -> list:
    return [(("not",), "built")]


def kind_of(where: tuple, what: str) -> str:
    return "not built"


class Book:
    def __init__(self, folder: pathlib.Path = CASES) -> None:
        pass

    @staticmethod
    def text_of(name: str, content: dict) -> str:
        return json.dumps(content) + "\n"

    def cases(self) -> list:
        return []

    def compare(self, player: Any, *, record: bool = False, accept: str | None = None) -> dict[str, list[str]]:
        return {"not built": []}


def report(found: dict[str, list[str]]) -> str:
    return "not built"
