"""How the env commands read and write ``environment.schema.json``: each number as its text.

Terp Studio reads a release's carried schema with every number kept as its text, and the
runner will, and no rule of the dialect reads a number. Python's own reader converts each one,
and that conversion has limits a schema can cross: an integer longer than 4,300 digits is
refused outright, and ``1E400`` becomes an infinity that ``json.dumps`` writes back as
``Infinity``, which no JSON reader takes. So every reader of the schema here keeps a number's
text (:func:`loads`), and ``terp env set --declare``, which rewrites the file, writes each one
back as it was written (:func:`dumps`).
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class Number:
    """A number of the schema as its text, never converted: no type the dialect reads, and
    written back as it came."""

    text: str

    def __str__(self) -> str:
        return self.text


def loads(text: str, **hooks: Any) -> Any:
    """*text* read as JSON, each number a :class:`Number`; *hooks* go to :func:`json.loads`."""
    return json.loads(text, parse_int=Number, parse_float=Number, **hooks)


def dumps(value: Any, indent: str = "") -> str:
    """*value* as ``json.dumps(value, indent=2)`` writes it, each :class:`Number` as its text.

    It recurses once per level, and the verdict, which every ``terp env`` command takes before
    it writes, refuses a file nested deeper than 64.
    """
    inner = indent + "  "
    if isinstance(value, dict) and value:
        items = ",\n".join(f"{inner}{json.dumps(key)}: {dumps(item, inner)}" for key, item in value.items())
        return "{\n" + items + "\n" + indent + "}"
    if isinstance(value, list) and value:
        return "[\n" + ",\n".join(inner + dumps(item, inner) for item in value) + "\n" + indent + "]"
    if isinstance(value, Number):
        return value.text
    return json.dumps(value)
