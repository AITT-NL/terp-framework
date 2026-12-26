"""What a service of the production profile keeps running, read from its command (ADR 0227).

``terp verify --only production-readiness`` end to end is in ``test_cli_verify.py``. Here is
the reading of a shell string that starts Celery, one form per case.
"""

from __future__ import annotations

import pytest

from terp.cli.background_services import _runs

_BEAT, _WORKER = "celery -A app beat", "celery -A app worker"
_WORKS = {"celery-worker"}


@pytest.mark.parametrize(
    ("script", "running"),
    [
        (f"{_BEAT} & {_WORKER}", _WORKS),
        (f"{_WORKER} & {_BEAT}", _WORKS),
        (f"{_BEAT}& exec {_WORKER} & wait -n", _WORKS),
        (f"{_BEAT} > /proc/1/fd/1 2>&1 & {_WORKER}", _WORKS),
        (f"{_BEAT} --detach && {_WORKER}", _WORKS),
        (f"terp migrate upgrade && {_WORKER} -B", _WORKS),
        ("celery -A app \\\n  worker --beat", _WORKS),
        (f"{_BEAT} | tee beat.log", set()),
        # An app's own beat stays in the foreground, so the shell never starts the worker.
        (f"{_BEAT}; {_WORKER}", set()),
        (f"{_BEAT} && {_WORKER}", set()),
        (f"{_BEAT} || {_WORKER}", set()),
        (f"{_BEAT}\n{_WORKER}", set()),
        (f"{_BEAT} 2>&1; {_WORKER}", set()),
        (f"{_BEAT} &> beat.log; {_WORKER}", set()),
        # A comment starts nothing.
        (f"# {_BEAT}\n{_WORKER}", _WORKS),
        ("echo celery", set()),
    ],
)
def test_a_shell_string_runs_a_celery_worker_the_shell_gets_to(
    script: str, running: set[str]
) -> None:
    service = {"restart": "unless-stopped"}
    assert _runs({**service, "command": ["sh", "-c", script]}) == running
    assert _runs({**service, "entrypoint": ["sh", "-c"], "command": [script]}) == running


def test_without_a_shell_only_the_first_command_runs() -> None:
    """Compose splits a string command and runs its first word: the rest are arguments."""
    assert _runs({"command": f"{_BEAT} & {_WORKER}"}) == set()
    assert _runs({"command": f"sh -c '{_BEAT} & {_WORKER}'"}) == _WORKS
