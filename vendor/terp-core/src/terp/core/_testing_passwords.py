"""The pytest plugin's part that keeps the answers of the password hasher (ADR 0261)."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from contextlib import AbstractContextManager, ExitStack
from importlib import metadata

import pytest

type _Blocks = list[Callable[[], AbstractContextManager[None]]]


@pytest.fixture(autouse=True, scope="session")
def terp_passwords_hashed_once() -> Iterator[_Blocks]:
    """Ask the real password hasher once for each password (autouse, ADR 0261).

    Argon2 is slow on purpose, and tests use the same few passwords all the time. The auth
    capability supplies the block that keeps the hasher's answers; without it nothing happens.
    Each hash in a test is still a new one, and the next test gets the same ones again. A suite
    that wants a new hash every time defines a fixture of this name.
    """
    with ExitStack() as session:
        yield [
            session.enter_context(provider.load()())
            for provider in metadata.entry_points(
                group="terp.testing", name="terp_passwords_hashed_once"
            )
        ]


@pytest.fixture(autouse=True)
def _terp_password_hashes_of_a_test(
    terp_passwords_hashed_once: _Blocks | None,
) -> Iterator[None]:
    """Open what the blocks above have for one test. Pytest sets up every wider fixture first."""
    with ExitStack() as test:
        for one_test in terp_passwords_hashed_once or ():
            test.enter_context(one_test())
        yield
