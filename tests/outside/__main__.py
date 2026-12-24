"""Write down what the example app answers: ``uv run python tests/outside --record | --accept KIND``.

``--record`` gives an answer to each case that has none. ``--accept KIND`` takes one kind of
difference, spelled as the failing test spells it. There is no option that takes them all:
README.md says why. ``TERP_TEST_POSTGRES_URL`` names the server, as it does for the tests.
"""

from __future__ import annotations

import argparse
import contextlib
import os
import pathlib
import tempfile

from outside_app import started
from outside_player import Book, Player, report
from terp.core.testing import _postgres_scratch_database


def options(arguments: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="python tests/outside", description=__doc__)
    what = parser.add_mutually_exclusive_group(required=True)
    what.add_argument("--record", action="store_true", help="give an answer to each case that has none")
    what.add_argument("--accept", action="append", metavar="KIND", help="take this one kind of difference")
    chosen = parser.parse_args(arguments)
    if chosen.accept and len(chosen.accept) > 1:
        parser.error("one kind of difference at a time: run it again for the next, after reading it")
    return chosen


def main() -> int:
    chosen = options()
    if not os.environ.get("TERP_TEST_POSTGRES_URL"):
        raise SystemExit("set TERP_TEST_POSTGRES_URL to a PostgreSQL server for tests")
    accept = chosen.accept[0] if chosen.accept else None
    with (
        contextlib.contextmanager(_postgres_scratch_database)() as url,
        tempfile.TemporaryDirectory() as folder,
        started(url, pathlib.Path(folder)) as app,
    ):
        try:
            found = Book().compare(Player(app), record=chosen.record, accept=accept)
        except ValueError as refused:
            raise SystemExit(str(refused)) from None
    found.pop(accept, None)
    if found:
        print(report(found))
    return 1 if found else 0


if __name__ == "__main__":
    raise SystemExit(main())
