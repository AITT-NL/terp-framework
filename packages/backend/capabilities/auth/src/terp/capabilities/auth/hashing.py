"""Argon2 password hashing (recommended defaults), a few at a time."""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Iterator
from contextlib import AbstractContextManager, contextmanager
from functools import cache
from threading import BoundedSemaphore, Lock
from types import SimpleNamespace

from pwdlib import PasswordHash

from terp.core import ErrorDetail, WeakPasswordError, get_settings

from terp.capabilities.auth._demo import DEMO_PASSWORD

_password_hash = PasswordHash.recommended()

#: How many of these runs go at once in this process, whoever asks (ADR 0250). One needs 64 MiB,
#: so without a limit a rush of sign-ins takes as much memory as there are callers, and ends the
#: process where that is more than it has. A request waits for its turn before it comes here:
#: ``turns.py`` has the line, and says why.
_running = BoundedSemaphore(get_settings().PASSWORD_HASH_CONCURRENCY)

# Lazily-built fixed hash that `verify_password_dummy` burns a verification
# against, so a refused login costs the same as a real password check.
_dummy_hash: str | None = None


def hash_password(password: str) -> str:
    """Hash *password* with Argon2 (per-password salt, recommended parameters).

    In production the development seed's published demo password is refused, as a
    ``WeakPasswordError`` naming it: every password and secret the platform stores is
    hashed here, so no path (a seed, an admin, a sign-up, an app's own code) can set it on
    a deployment, however the caller came by the value.
    """
    if password == DEMO_PASSWORD and get_settings().is_production:
        raise WeakPasswordError(
            "This is the development seed's published demo password, which production "
            "refuses: bootstrap a real administrator with `terp user create`.",
            details=(ErrorDetail(code="password_too_common", msg="must not be the published demo password"),),
        )
    with _running:
        return _password_hash.hash(password)


def verify_password(password: str, password_hash: str) -> bool:
    """Return ``True`` iff *password* matches *password_hash*."""
    with _running:
        return _password_hash.verify(password, password_hash)


def verify_password_dummy() -> None:
    """Burn one Argon2 verification against a fixed dummy hash (timing equalization).

    An authenticate path that refuses *before* verifying — unknown email, inactive
    account, SSO-only user with no local credential — must call this so the refusal
    costs the same as a real password check. Without it, a login attempt against a
    valid email takes ~an Argon2 verify while an invalid one returns in microseconds:
    a remote timing side channel that enumerates registered accounts. The dummy hash
    is built lazily on first use (never at import) and the result is discarded.
    """
    global _dummy_hash
    with _running:
        if _dummy_hash is None:
            _dummy_hash = _password_hash.hash("terp-timing-equalization-dummy")
        _password_hash.verify("terp-timing-equalization-probe", _dummy_hash)


@contextmanager
def asked_once_for_tests() -> Iterator[Callable[[], AbstractContextManager[None]]]:
    """For a test session (ADR 0261): keep the real hasher's answers, and in production do nothing.

    Every hash is still Argon2's own, so what a test stores is what a deployment stores. Only the
    pytest plugin enters this, through the ``terp.testing`` entry point: it keeps plain passwords
    in memory, which is right for the passwords of tests and nowhere else.

    It hands out a block for one test. Each hash of a password is a new one, as in a deployment:
    the second time a test asks, it gets the second hash. When its block ends the turns are put
    back, so the next test gets the same ones. Turns that were taken before a test, by a fixture
    of a module or a session, stay taken: no test gets a hash that such a fixture stored.
    """
    global _password_hash
    real = _password_hash
    nth = cache(lambda password, turn: real.hash(password))
    turns: Counter[str] = Counter()
    counting = Lock()

    def next_hash(password: str) -> str:
        with counting:
            turns[password] += 1
            turn = turns[password]
        return nth(password, turn)

    @contextmanager
    def one_test() -> Iterator[None]:
        with counting:
            before = turns.copy()
        try:
            yield
        finally:
            with counting:
                turns.clear()
                turns.update(before)

    if not get_settings().is_production:
        _password_hash = SimpleNamespace(hash=next_hash, verify=cache(real.verify))
    try:
        yield one_test
    finally:
        _password_hash = real


__all__ = ["hash_password", "verify_password", "verify_password_dummy"]
