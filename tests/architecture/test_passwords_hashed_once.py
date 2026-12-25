"""A test run asks the password hasher once for each password (ADR 0261).

Argon2 is slow on purpose, and an app's tests use the same few passwords all the time. For the
length of a test session the shipped plugin keeps what the real hasher answered. Within one test
each hash of a password is a new one, as in a deployment, and the next test gets the same ones
again. No answer and no stored hash is another one than a deployment gets, and only a test
session does it.

Most of it runs in a subprocess against a throwaway project, as ``test_signing_key_fixture``
does: what is under test is what the plugin does to *another* run, from the start of its
session to the end.
"""

from __future__ import annotations

import itertools
import json
import os
import pathlib
import secrets
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from importlib.metadata import entry_points
from types import SimpleNamespace
from typing import Any

import pytest
from argon2 import extract_parameters

from terp.capabilities.auth import hashing

_PLUGIN = "terp.core.testing"
_FIXTURE = "terp_passwords_hashed_once"
_CONTEXT = "asked_once_for_tests"
_ROOT = pathlib.Path(__file__).resolve().parents[2]

# Same rule as the repo-root conftest: installed, the entry point loads the plugin; from
# source it has to be named, and naming it twice makes pytest refuse to start.
_NAME_THE_PLUGIN = (
    ()
    if any(ep.value == _PLUGIN for ep in entry_points(group="pytest11"))
    else ("-p", _PLUGIN)
)

_COUNTS = '''\
"""Counts how often the real hasher is asked, and writes it down once the session is over."""

import json
import pathlib

from terp.capabilities.auth import hashing


class Counted:
    def __init__(self, real):
        self.real, self.hashes, self.checks = real, 0, 0

    def hash(self, password):
        self.hashes += 1
        return self.real.hash(password)

    def verify(self, password, stored):
        self.checks += 1
        return self.real.verify(password, stored)


counted = hashing._password_hash = Counted(hashing._password_hash)


def pytest_sessionfinish(session, exitstatus):
    pathlib.Path("asked.json").write_text(json.dumps({
        "hashes": counted.hashes,
        "checks": counted.checks,
        "the real hasher is back": hashing._password_hash is counted,
    }), encoding="utf-8")
'''

_ACCOUNTS = '''\
import json
import pathlib

from terp.capabilities.auth import hash_password, verify_password


def test_an_account_signs_in():
    stored = hash_password("one password")
    assert verify_password("one password", stored) is True
    pathlib.Path("stored.txt").write_text(stored, encoding="utf-8")


def test_another_account_with_the_same_password_signs_in_and_mistypes_it():
    stored = hash_password("one password")
    assert verify_password("one password", stored) is True
    assert verify_password("another password", stored) is False


def test_the_same_password_does_not_open_an_account_with_another_one():
    stored = [hash_password("another password"), hash_password("one password")]
    assert [verify_password("one password", each) for each in stored] == [False, True]
'''

_UNKNOWN_ACCOUNT = '''\
import pytest

from terp.capabilities.auth import verify_password_dummy


@pytest.mark.parametrize("attempt", range(3))
def test_a_sign_in_of_an_unknown_account(attempt):
    verify_password_dummy()
'''

# What `terp guide testing` tells an app to write, on a seed that sets its code again each time.
_A_SEED_THAT_WRITES_ON_EVERY_RUN = '''\
import pathlib

import sqlalchemy as sa

from terp.capabilities.auth import hash_password
from terp.core.testing import seed_checksum

METADATA = sa.MetaData()
KIOSK = sa.Table("kiosk", METADATA, sa.Column("code", sa.String(200)))


def run_the_seed(engine):
    with engine.begin() as connection:
        connection.execute(KIOSK.delete())
        connection.execute(KIOSK.insert().values(code=hash_password("a code of the seed")))


def test_the_second_run_is_a_no_op(tmp_path):
    engine = sa.create_engine(f"sqlite:///{tmp_path / 'seed.db'}")
    METADATA.create_all(engine)
    run_the_seed(engine)
    stored = seed_checksum(engine, metadata=METADATA, generated=True)
    run_the_seed(engine)
    seen = seed_checksum(engine, metadata=METADATA, generated=True) != stored
    pathlib.Path("seen.txt").write_text(str(seen), encoding="utf-8")
'''

# Accounts that all tests share, one of the session and one of the module, and two of each test.
_TWO_IN_EACH_TEST = '''\
import json
import pathlib

import pytest

from terp.capabilities.auth import hash_password, verify_password


@pytest.fixture(scope="session")
def shared():
    stored = hash_password("one password")
    assert verify_password("one password", stored)
    return stored


@pytest.fixture(scope="module")
def made(shared):
    made = [[shared, hash_password("one password")]]
    yield made
    pathlib.Path("made.json").write_text(json.dumps(made), encoding="utf-8")


@pytest.mark.parametrize("nth", range(3))
def test_two_accounts_with_one_password(nth, made, shared):
    assert verify_password("one password", shared)
    made.append([hash_password("one password") for _ in range(2)])
'''


class _Contended(str):
    """A password whose look-up in a dictionary lets another thread go first."""

    def __hash__(self) -> int:
        time.sleep(0)
        return super().__hash__()


def _python(*arguments: str, cwd: pathlib.Path, **env: str) -> str:
    """What a new process prints. It has to end well."""
    result = subprocess.run(
        [sys.executable, *arguments],
        cwd=cwd, capture_output=True, text=True, check=False, env=os.environ | env,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    return result.stdout


def _suite(root: pathlib.Path, test: str, conftest: str = _COUNTS) -> None:
    """Run a throwaway suite green."""
    root.joinpath("conftest.py").write_text(conftest, encoding="utf-8")
    root.joinpath("test_accounts.py").write_text(test, encoding="utf-8")
    _python("-m", "pytest", *_NAME_THE_PLUGIN, "-q", "-p", "no:cacheprovider", cwd=root)


def _asked(root: pathlib.Path) -> dict[str, Any]:
    return json.loads(root.joinpath("asked.json").read_text(encoding="utf-8"))


# --------------------------------------------------------------------------- #
# In a test session
# --------------------------------------------------------------------------- #


def test_a_session_asks_the_hasher_once_for_each_password_and_puts_it_back(
    tmp_path: pathlib.Path,
) -> None:
    """Four hashes and five checks, over three tests: the ones that are the same are made once."""
    _suite(tmp_path, _ACCOUNTS)
    assert _asked(tmp_path) == {"hashes": 2, "checks": 3, "the real hasher is back": True}


def test_the_check_for_an_unknown_account_is_made_once(tmp_path: pathlib.Path) -> None:
    """A refusal costs what a real check costs, and in a test run that is paid once too."""
    _suite(tmp_path, _UNKNOWN_ACCOUNT)
    assert _asked(tmp_path) == {"hashes": 1, "checks": 1, "the real hasher is back": True}


def test_what_a_suite_stores_is_a_hash_as_a_deployment_makes_it(tmp_path: pathlib.Path) -> None:
    """A process without pytest accepts it, and makes its own with the same parameters."""
    _suite(tmp_path, _ACCOUNTS)
    stored = tmp_path.joinpath("stored.txt").read_text(encoding="utf-8")
    accepted, own = _python(
        "-c",
        "import sys\n"
        "from terp.capabilities.auth import hash_password, verify_password\n"
        "print(verify_password('one password', sys.argv[1]), hash_password('one password'))",
        stored,
        cwd=tmp_path,
    ).split()
    assert accepted == "True"
    assert extract_parameters(stored) == extract_parameters(own)


def test_each_hash_in_a_test_is_a_new_one_and_the_next_test_gets_the_same(
    tmp_path: pathlib.Path,
) -> None:
    """Code that hashes again is seen, as it would be in a deployment, and it is paid for once.

    No test gets the hash that a wider fixture made: a test that hashes again over a row of that
    fixture would find its own hash there.
    """
    _suite(tmp_path, _TWO_IN_EACH_TEST)
    kept, first, second, third = json.loads(
        tmp_path.joinpath("made.json").read_text(encoding="utf-8")
    )
    assert len({*kept, *first}) == 4
    assert first == second == third
    assert _asked(tmp_path) == {"hashes": 4, "checks": 1, "the real hasher is back": True}


def test_a_seed_that_hashes_again_on_every_run_is_still_seen(tmp_path: pathlib.Path) -> None:
    """The test that a second seed run writes nothing is red over a seed that writes each time."""
    _suite(tmp_path, _A_SEED_THAT_WRITES_ON_EVERY_RUN)
    assert tmp_path.joinpath("seen.txt").read_text(encoding="utf-8") == "True"
    assert _asked(tmp_path) == {"hashes": 2, "checks": 0, "the real hasher is back": True}


def test_threads_that_ask_at_once_get_a_hash_each(monkeypatch: pytest.MonkeyPatch) -> None:
    """Six threads and one password: no two get the same hash, and a next test pays for none.

    That holds after a test that broke too. What was asked before the tests is given to none.
    """
    turns = itertools.count()
    real = SimpleNamespace(hash=lambda password: f"{password} {next(turns)}", verify=bool)
    monkeypatch.setattr(hashing, "_password_hash", real)

    def ask(_: int) -> list[str]:
        return [hashing.hash_password(_Contended("one password")) for _ in range(50)]

    def ask_at_once() -> set[str]:
        return {answer for answers in threads.map(ask, range(6)) for answer in answers}

    with getattr(hashing, _CONTEXT)() as one_test, ThreadPoolExecutor(6) as threads:
        before = ask_at_once()
        assert len(before) == 300
        with pytest.raises(RuntimeError, match="the test broke"), one_test():
            first = ask_at_once()
            raise RuntimeError("the test broke")
        with one_test():
            assert ask_at_once() == first
    assert len(before | first) == next(turns) == 600


def test_a_suite_turns_it_off_with_a_fixture_of_the_same_name(tmp_path: pathlib.Path) -> None:
    own = (
        "\n\nimport pytest\n\n\n"
        '@pytest.fixture(autouse=True, scope="session")\n'
        f"def {_FIXTURE}():\n"
        '    """This suite wants a new hash every time."""\n'
    )
    _suite(tmp_path, _ACCOUNTS, _COUNTS + own)
    assert _asked(tmp_path) == {"hashes": 4, "checks": 5, "the real hasher is back": True}


def test_a_project_without_the_auth_capability_notices_nothing(tmp_path: pathlib.Path) -> None:
    """The fixture is there and finds no provider, so nothing is imported for it."""
    without = (
        "import importlib.metadata as metadata\n\n"
        "every = metadata.entry_points\n"
        "metadata.entry_points = lambda **asked: (\n"
        f'    [] if asked.get("name") == "{_FIXTURE}" else every(**asked)\n'
        ")\n"
    )
    suite = (
        "import sys\n\n\n"
        "def test_the_session_starts(request):\n"
        f'    assert "{_FIXTURE}" in request.fixturenames\n'
        '    assert "terp.capabilities.auth" not in sys.modules\n'
    )
    _suite(tmp_path, suite, without)


def test_the_real_hasher_is_back_when_the_block_ends_with_an_error() -> None:
    context = getattr(hashing, _CONTEXT, None)
    assert context is not None, "nothing keeps the hasher's answers"
    before = hashing._password_hash
    with pytest.raises(RuntimeError, match="the session broke"), context():
        assert hashing._password_hash is not before
        raise RuntimeError("the session broke")
    assert hashing._password_hash is before


# --------------------------------------------------------------------------- #
# Everywhere else
# --------------------------------------------------------------------------- #


def test_a_production_process_does_nothing_even_when_it_is_asked_to(
    tmp_path: pathlib.Path,
) -> None:
    """A server never keeps a plain password in memory."""
    printed = _python(
        "-c",
        "from terp.capabilities.auth import hashing\n"
        f"context = getattr(hashing, '{_CONTEXT}', None)\n"
        "if context is None:\n"
        "    print('nothing to open')\n"
        "else:\n"
        "    real = hashing._password_hash\n"
        "    with context() as one_test, one_test():\n"
        "        two = {hashing.hash_password('one password') for _ in range(2)}\n"
        "        print(len(two), hashing._password_hash is real)\n",
        cwd=tmp_path,
        ENVIRONMENT="production",
        SECRET_KEY=secrets.token_urlsafe(48),
        DATABASE_URL="postgresql+psycopg://db.invalid/app",
    )
    assert printed.split() == ["2", "True"]


def test_a_process_that_serves_an_app_makes_a_new_hash_every_time() -> None:
    """Also on a developer's machine, and also when something imports the pytest plugin."""
    printed = _python(
        "-c",
        "import terp.core.testing\n"
        "from fastapi.testclient import TestClient\n"
        "from app.main import app\n"
        "from pwdlib import PasswordHash\n"
        "from terp.capabilities.auth import hashing\n"
        "with TestClient(app) as client:\n"
        "    assert client.get('/health/live').status_code == 200\n"
        "    two = {hashing.hash_password('one password') for _ in range(2)}\n"
        "    print(len(two), type(hashing._password_hash) is PasswordHash)\n",
        cwd=_ROOT / "apps" / "example",
        ENVIRONMENT="local",
    )
    assert printed.split()[-2:] == ["2", "True"]


def test_only_the_entry_point_names_the_context() -> None:
    """No code of the platform calls it, and the package does not offer it to an app."""
    named = {
        path.relative_to(_ROOT).as_posix()
        for pattern in ("*.py", "pyproject.toml")
        for path in (_ROOT / "packages" / "backend").rglob(pattern)
        if _CONTEXT in path.read_text(encoding="utf-8")
    }
    auth = "packages/backend/capabilities/auth"
    assert named == {f"{auth}/pyproject.toml", f"{auth}/src/terp/capabilities/auth/hashing.py"}
    assert _CONTEXT not in hashing.__all__


def test_the_installed_auth_package_declares_the_provider() -> None:
    """In the group that the plugin reads when a session starts, as terp-cli declares its two."""
    declared = {
        ep.name: ep.value for ep in entry_points(group="terp.testing") if "auth" in ep.value
    }
    assert declared == {_FIXTURE: f"terp.capabilities.auth.hashing:{_CONTEXT}"}
