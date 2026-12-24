"""An app that was not told where it runs does not start on a database server (ADR 0270).

``ENVIRONMENT`` is ``local`` when nobody sets it, and that is right for a fresh checkout. A
process on a database server is not one, so there it has to be said. ``staging`` and
``production`` each name every setting that is missing.

The starts run in a process of their own, with none of these settings in its environment and in
an empty directory, because the settings are read once, when ``terp.core`` is imported, and a
``.env`` in the working directory counts.
"""

from __future__ import annotations

import os
import pathlib
import subprocess
import sys

import pytest
from pydantic import ValidationError

from terp.core import BootError, create_app
from terp.core.config import _PLACEHOLDER_SECRETS, Settings, settings

_PASSWORD = "the-database-password"
_SERVER = f"postgresql+psycopg://app:{_PASSWORD}@127.0.0.1:9/none"
_FILE = "sqlite:///./dev.db"
_OWN_KEY = "a-key-of-this-apps-own-0123456789abcdef"
_SHORT_KEY = "short-but-own"
_EXAMPLE_KEYS = sorted(key for key in _PLACEHOLDER_SECRETS if key)

#: The answer to a missing ENVIRONMENT: both values, and a place to write them.
_WHAT_TO_WRITE = ("ENVIRONMENT=production", "ENVIRONMENT=local", ".env")

_START = """\
from terp.core import create_app, get_settings

create_app([], migration_check=lambda engine: print("the database was looked at"))
print("started as", get_settings().ENVIRONMENT)
"""

#: A process that gets its ENVIRONMENT after the settings were read, as a conftest.py gives it.
_TOLD_LATE = """\
import os
import sys

from terp.core import create_app, get_settings

os.environ["ENVIRONMENT"] = sys.argv[1]
create_app([])
print("started as", get_settings().ENVIRONMENT)
"""

#: The app `terp jobs worker` builds: no job, and no outbox capability installed.
_IDLE_APP = """\
import sys

from terp.core import create_app

sys.modules["terp.capabilities.outbox"] = None


def build():
    return create_app([])
"""


def _run(
    root: pathlib.Path, *arguments: str, dotenv: str | None = None, **given: str
) -> subprocess.CompletedProcess[str]:
    """Run Python in *root* with *given* as the only settings of the platform."""
    if dotenv is not None:
        (root / ".env").write_text(dotenv, encoding="utf-8")
    kept = {name: value for name, value in os.environ.items() if name.upper() not in Settings.model_fields}
    return subprocess.run(
        [sys.executable, *arguments],
        cwd=root,
        env={**kept, **given},
        text=True,
        capture_output=True,
        check=False,
        timeout=120,
    )


def _terp(root: pathlib.Path, *arguments: str, **given: str) -> subprocess.CompletedProcess[str]:
    return _run(root, "-c", "from terp.cli import main; main()", *arguments, **given)


def _refusal(result: subprocess.CompletedProcess[str]) -> str:
    """What a refused start said last, after proving that it was one and printed no value."""
    assert result.returncode != 0, f"it started: {result.stdout}"
    assert "started as" not in result.stdout and "the database was looked at" not in result.stdout
    for value in (_PASSWORD, _SHORT_KEY, _OWN_KEY, *_EXAMPLE_KEYS):
        assert value not in result.stdout + result.stderr, "a refusal names settings, never values"
    return result.stderr.rpartition("Error: ")[2]


# --------------------------------------------------------------------------- #
# where the app runs is asked for on a database server                          #
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize(
    ("given", "dotenv", "environment"),
    [
        ({}, None, "local"),
        ({"ENVIRONMENT": "local"}, None, "local"),
        ({"DATABASE_URL": _FILE}, None, "local"),
        ({"ENVIRONMENT": "local", "DATABASE_URL": _SERVER}, None, "local"),
        ({"DATABASE_URL": _SERVER}, "ENVIRONMENT=local\n", "local"),
        ({}, f"ENVIRONMENT=\nDATABASE_URL={_FILE}\n", "local"),
        ({"ENVIRONMENT": "", "DATABASE_URL": _SERVER}, "ENVIRONMENT=local\n", "local"),
        (
            {"ENVIRONMENT": "staging", "SECRET_KEY": _OWN_KEY, "DATABASE_URL": _SERVER},
            None,
            "staging",
        ),
    ],
    ids=[
        "nothing",
        "only-local",
        "only-a-file",
        "local-on-a-server",
        "local-in-dotenv",
        "an-empty-line-in-dotenv-with-a-file",
        "empty-in-the-process-and-said-in-dotenv",
        "staging-with-both",
    ],
)
def test_an_app_that_needs_no_answer_or_has_one_starts(
    tmp_path: pathlib.Path, given: dict[str, str], dotenv: str | None, environment: str
) -> None:
    result = _run(tmp_path, "-c", _START, dotenv=dotenv, **given)
    assert result.returncode == 0, result.stderr
    assert result.stdout.splitlines() == ["the database was looked at", f"started as {environment}"]


@pytest.mark.parametrize(
    ("given", "dotenv"),
    [
        ({"DATABASE_URL": _SERVER}, None),
        ({"DATABASE_URL": _SERVER, "SECRET_KEY": _OWN_KEY}, None),
        ({}, f"DATABASE_URL={_SERVER}\n"),
        ({"DATABASE_URL": _SERVER}, "ENVIRONMENT=\n"),
        ({"DATABASE_URL": f"mysql+pymysql://app:{_PASSWORD}@127.0.0.1:9/none"}, None),
    ],
    ids=[
        "address-alone",
        "address-and-key",
        "address-in-dotenv",
        "an-empty-line-in-dotenv",
        "another-kind-of-server",
    ],
)
def test_a_database_server_without_an_environment_is_refused(
    tmp_path: pathlib.Path, given: dict[str, str], dotenv: str | None
) -> None:
    said = _refusal(_run(tmp_path, "-c", _START, dotenv=dotenv, **given))
    assert said.startswith("ENVIRONMENT is not set"), said
    for named in ("DATABASE_URL", *_WHAT_TO_WRITE):
        assert named in said


@pytest.mark.parametrize("database", [None, _FILE, _SERVER], ids=["none", "file", "server"])
def test_an_empty_environment_is_refused_whatever_the_database(
    tmp_path: pathlib.Path, database: str | None
) -> None:
    given = {"ENVIRONMENT": ""} | ({"DATABASE_URL": database} if database else {})
    said = _refusal(_run(tmp_path, "-c", _START, **given))
    assert said.startswith("ENVIRONMENT is empty"), said
    for named in _WHAT_TO_WRITE:
        assert named in said


@pytest.mark.parametrize("environment", ["local", "production"])
def test_an_environment_that_comes_after_the_settings_were_read_is_not_empty(
    tmp_path: pathlib.Path, environment: str
) -> None:
    """An app's tests give it so: in a conftest.py, by a pytest plugin, with ``setenv``.

    The kit's pytest plugin has imported ``terp.core`` by then. The value is not read any more,
    and that is no reason to refuse an app that has no database server.
    """
    result = _run(tmp_path, "-c", _TOLD_LATE, environment)
    assert result.returncode == 0, result.stderr
    assert result.stdout.splitlines() == ["started as local"]


def test_an_environment_of_only_spaces_is_refused(tmp_path: pathlib.Path) -> None:
    said = _refusal(_run(tmp_path, "-c", _START, ENVIRONMENT="  "))
    assert "ENVIRONMENT" in said and "'local', 'staging' or 'production'" in said


def test_it_is_reported_together_with_the_other_refusals(tmp_path: pathlib.Path) -> None:
    code = (
        "from terp.core import BootError, ModuleSpec, create_app\n"
        "try:\n"
        "    create_app([ModuleSpec(name='probe', policy=None)])\n"
        "except BootError as refused:\n"
        "    print(*refused.refusals, sep='\\n')\n"
    )
    result = _run(tmp_path, "-c", code, DATABASE_URL=_SERVER)
    assert result.returncode == 0, result.stderr
    said = result.stdout.splitlines()
    assert len(said) == 2, said
    assert "declares no Policy" in said[0] and said[1].startswith("ENVIRONMENT is not set")


def test_a_worker_is_refused_as_the_api_is(tmp_path: pathlib.Path) -> None:
    (tmp_path / "idle_app.py").write_text(_IDLE_APP, encoding="utf-8")
    result = _terp(
        tmp_path, "jobs", "worker", "--app", "idle_app:build", "--app-root", ".", DATABASE_URL=_SERVER
    )
    assert "ENVIRONMENT is not set" in _refusal(result)


def test_an_environment_that_a_test_sets_on_the_settings_counts(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An app's own tests set it so, on the settings that were read already."""
    monkeypatch.setattr(settings, "DATABASE_URL", _SERVER)
    monkeypatch.setattr(settings, "ENVIRONMENT", "local")
    try:
        create_app([])
    except BootError as refused:
        raise AssertionError(str(refused)) from refused


@pytest.fixture(scope="module")
def _marked_by_another_test() -> None:
    """What ``monkeypatch`` leaves when it puts a setting back: it counts as given."""
    settings.model_fields_set.add("ENVIRONMENT")


def test_an_environment_another_test_set_does_not_count_here(_marked_by_another_test: None) -> None:
    """Else a rig that forgets ENVIRONMENT is green or red by its place in the run.

    The fixture of this file runs before the one in ``conftest.py`` that takes the mark away.
    """
    given = "ENVIRONMENT" in Settings().model_fields_set
    assert ("ENVIRONMENT" in settings.model_fields_set) is given


# --------------------------------------------------------------------------- #
# staging and production name what is missing                                   #
# --------------------------------------------------------------------------- #
@pytest.fixture
def read(tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch):
    """Read the settings as a process does that was given these alone; the refusal, or None."""
    monkeypatch.chdir(tmp_path)
    for name in Settings.model_fields:
        monkeypatch.delenv(name, raising=False)

    def read(**given: str) -> str | None:
        for name, value in given.items():
            monkeypatch.setenv(name, value)
        try:
            Settings()
        except ValidationError as refused:
            (error,) = refused.errors()
            for value in given.values():
                if value != given["ENVIRONMENT"]:
                    assert not value.strip() or value not in str(refused)
            return error["msg"].removeprefix("Value error, ")
        return None

    return read


_STAGING = "Incomplete staging configuration: "
_PRODUCTION = "Insecure production configuration: "


@pytest.mark.parametrize("environment", ["staging", "production"])
def test_a_process_that_was_told_only_where_it_runs_is_told_what_is_missing(
    tmp_path: pathlib.Path, environment: str
) -> None:
    said = _refusal(_run(tmp_path, "-c", _START, ENVIRONMENT=environment))
    assert "SECRET_KEY is not set; DATABASE_URL is not set" in said


@pytest.mark.parametrize(
    ("given", "refusal"),
    [
        ({"SECRET_KEY": _OWN_KEY}, "DATABASE_URL is not set"),
        ({"SECRET_KEY": _OWN_KEY, "DATABASE_URL": ""}, "DATABASE_URL is not set"),
        ({"DATABASE_URL": _SERVER}, "SECRET_KEY is not set"),
        ({"DATABASE_URL": _SERVER, "SECRET_KEY": ""}, "SECRET_KEY is not set"),
        *(
            ({"DATABASE_URL": _SERVER, "SECRET_KEY": key}, "SECRET_KEY is empty or an example value")
            for key in (*_EXAMPLE_KEYS, f" {_EXAMPLE_KEYS[0]} ", "  ")
        ),
        (
            {"SECRET_KEY": _EXAMPLE_KEYS[0]},
            "DATABASE_URL is not set; SECRET_KEY is empty or an example value",
        ),
    ],
)
def test_staging_refuses_a_missing_setting_and_an_example_key(
    read, given: dict[str, str], refusal: str
) -> None:
    assert read(ENVIRONMENT="staging", **given) == _STAGING + refusal


@pytest.mark.parametrize(
    "given",
    [
        {"SECRET_KEY": _SHORT_KEY, "DATABASE_URL": _SERVER},
        {"SECRET_KEY": _OWN_KEY, "DATABASE_URL": _FILE},
        {"SECRET_KEY": _OWN_KEY, "DATABASE_URL": "sqlite://"},
        {"SECRET_KEY": _OWN_KEY, "DATABASE_URL": _SERVER, "DEBUG": "true"},
    ],
    ids=["a-short-key", "a-file", "in-memory-by-name", "debug"],
)
def test_staging_still_takes_what_it_was_given_on_purpose(read, given: dict[str, str]) -> None:
    assert read(ENVIRONMENT="staging", **given) is None


@pytest.mark.parametrize(
    ("given", "refusal"),
    [
        ({"SECRET_KEY": _OWN_KEY}, "DATABASE_URL is not set"),
        ({"DATABASE_URL": _SERVER}, "SECRET_KEY is not set"),
        (
            {"SECRET_KEY": _SHORT_KEY},
            "DATABASE_URL is not set; SECRET_KEY must be a strong value (>= 32 chars)",
        ),
        (
            {"SECRET_KEY": _EXAMPLE_KEYS[1], "DATABASE_URL": _SERVER},
            "SECRET_KEY must be a strong value (>= 32 chars)",
        ),
        (
            {"DATABASE_URL": _FILE, "DEBUG": "true"},
            "SECRET_KEY is not set; DEBUG must be disabled; "
            "a production database (not SQLite) is required",
        ),
        *(
            (
                {"DATABASE_URL": _SERVER, name: Settings.model_fields["SECRET_KEY"].default},
                f"SECRET_KEY is not set; every {name} entry must be a strong value "
                f"(>= 32 chars) \u2014 {reason} (entry 1)",
            )
            for name, reason in (
                ("SECRET_KEY_FALLBACKS", "a weak fallback verifies tokens too"),
                ("SECRET_KEY_DECRYPT_FALLBACKS", "a weak fallback decrypts sealed values too"),
            )
        ),
    ],
    ids=[
        "no-database",
        "no-key",
        "a-short-key-and-no-database",
        "an-example-key",
        "with-the-others",
        "no-key-and-a-previous-one",
        "no-key-and-one-to-decrypt-with",
    ],
)
def test_production_names_what_is_missing_first(read, given: dict[str, str], refusal: str) -> None:
    assert read(ENVIRONMENT="production", **given) == _PRODUCTION + refusal


# --------------------------------------------------------------------------- #
# what serves nobody does not ask                                               #
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize(
    "command",
    [("--version",), ("guide", "deployment"), ("migrate", "status", "--app-root", ".")],
    ids=["version", "guide", "migrate"],
)
def test_a_command_that_builds_no_app_answers_as_it_does_for_a_developer(
    tmp_path: pathlib.Path, command: tuple[str, ...]
) -> None:
    untold = _terp(tmp_path, *command, DATABASE_URL=_SERVER)
    local = _terp(tmp_path, *command, DATABASE_URL=_SERVER, ENVIRONMENT="local")
    assert (untold.returncode, untold.stdout) == (local.returncode, local.stdout)
    assert "ENVIRONMENT is not set" not in untold.stderr
    assert untold.stdout or "127.0.0.1" in untold.stderr, untold.stderr
