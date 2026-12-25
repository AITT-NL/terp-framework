"""``backend-reads``: every read of the app is opened once before "verified" (ADR 0257).

The other checks read the source, and the app's own tests ask what somebody thought of. This one
starts the app in a process of its own (:mod:`terp.cli.backend_reads_child`), on a scratch SQLite
database made by the app's own migrations, and asks every GET operation of its API description
once: first with nothing saved, then with example rows saved through the app's own POST
operations. The check writes nothing in the project and lets nothing reach another host. What the
app's own code writes outside its database and its file store stays where the app puts it.

Red is only what is wrong whoever asks: an error nobody handled, a 500, a page that refuses the
sort or filter the app itself declares, no answer in time. A read that was not opened for another
reason, such as one that needs a value the caller must choose, is named in a note.
"""

from __future__ import annotations

import contextlib
import json
import os
import pathlib
import re
import signal
import subprocess
import tempfile
from typing import Any

from sqlalchemy import URL

from terp.cli.backend_reads_errors import own_file
from terp.cli.decisions import run_python

#: How long one read may take, and how long the whole round may.
ANSWER_SECONDS = 20.0
ROUND_SECONDS = 120.0

#: The exit code of a round that judged nothing, because its time was over before the app was ready:
#: the one ``timeout`` gives. The check is red with it, and a reader can tell it from a wrong read.
OUT_OF_TIME = 124

#: The child, its own clock and its process number first: nothing else ends it if this process is
#: killed, and whatever it starts is in the group of that number.
CHILD = """
import faulthandler, os, sys
faulthandler.dump_traceback_later(float(sys.argv[3]), exit=True)
with open(sys.argv[1] + ".pid", "w") as file:
    file.write(str(os.getpid()))
from terp.cli.backend_reads_child import main
main()
"""


def _run_child(root: pathlib.Path, scratch: pathlib.Path, answer: float, limit: float) -> tuple[dict[str, Any], str]:
    """What the child reported, and how it ended: a sentence, or "" where the time was over."""
    report, printed = scratch / "report.json", scratch / "printed.txt"
    # The output goes to a file: a program the app leaves running would keep a pipe open. The
    # child's own clock is a little longer than this one, which is the one that tells.
    options: dict[str, Any] = {"capture_output": False, "stdin": subprocess.DEVNULL, "stderr": subprocess.STDOUT}
    try:
        with printed.open("wb") as output:
            done = run_python(
                root, "-P", "-c", CHILD, str(report), str(answer), str(limit + 2),
                env=environment(scratch), timeout=limit, stdout=output, start_new_session=True, **options,
            )
        ended = how_it_ended(done.returncode, root, scratch, answer)
    except subprocess.TimeoutExpired:
        ended = ""
    finally:
        end_group(read(scratch / "report.json.pid"))
    return json.loads(read(report) or "{}"), ended


def environment(scratch: pathlib.Path) -> dict[str, str]:
    """The caller's environment, with a scratch database in the place of the caller's own."""
    database = URL.create("sqlite", database=(scratch / "reads.db").as_posix())
    return {
        **os.environ,
        "DATABASE_URL": database.render_as_string(hide_password=False),
        "DB_SCHEMA_LAYOUT": "flat",
        "ENVIRONMENT": "local",
    }


def ended_with(code: int) -> str:
    """The exit code of a process, or the signal that ended it from outside."""
    if code >= 0:
        return f"exit {code}"
    name = signal.Signals(-code).name
    return f"{name}, as when a machine has no memory left" if name == "SIGKILL" else name


def how_it_ended(code: int, root: pathlib.Path, scratch: pathlib.Path, answer: float) -> str:
    """How the app's process ended before it was done: held by an answer, or with the last it printed."""
    if held := read(scratch / "held.txt"):
        return f"no answer within {answer:g} seconds, and nothing else could be asked while it ran{_held_line(held, root)}"
    return f"the app's process ended by itself ({ended_with(code)})\n{read(scratch / 'printed.txt').strip()[-2000:]}".strip()


def end_group(number: str) -> None:
    """End what the app started and left running. Windows has no such groups."""
    if number and hasattr(os, "killpg"):
        with contextlib.suppress(ProcessLookupError):  # nothing is left
            os.killpg(int(number), signal.SIGKILL)


def read(file: pathlib.Path) -> str:
    return file.read_text(encoding="utf-8", errors="replace") if file.is_file() else ""


def _held_line(held: str, root: pathlib.Path) -> str:
    """The line of the app's own code that a process which had to be ended was at."""
    for file, line, name in re.findall(r'File "(.+)", line (\d+) in (.+)', held):
        if path := own_file(file, root):
            return f"\n      {path}:{line}: {name}"
    return ""


def listed(entries: list[str]) -> str:
    return "\n".join(f"  - {entry}" for entry in entries)


def _red_entry(entry: dict[str, str]) -> str:
    line = f"\n      {entry['line']}" if entry["line"] else ""
    return f"{entry['operation']} {entry['when']}: {entry['error']}{line}"


def why_stopped(stopped: dict[str, str]) -> str:
    """Why the app could not be asked at all, in its own words and with its own line."""
    return f"{stopped['step']}: {stopped['error']}" + (f"\n      {stopped['line']}" if stopped["line"] else "")


def judge(found: dict[str, Any], ended: str, limit: float) -> tuple[int, str]:
    """The exit code and the text for one report; *ended* is said where the child did not finish."""
    if stopped := found.get("stopped"):
        said = why_stopped(stopped)
        if stopped["excused"]:
            return 0, f"no read was opened: {stopped['excused']}\n{said}"
        return 1, f"No read was opened, because {said}"
    red = [_red_entry(entry) for entry in found.get("red", ())]
    left = [f"{operation}: {reason}" for operation, reason in found.get("left", {}).items()]
    asking = found.get("asking")
    if not found.get("done"):
        if ended:
            red.append(f"{asking or 'composing the app'}: {ended}")
        elif asking:
            left.append(f"every operation after {asking}: {limit:g} seconds were over")
        elif not red:
            return OUT_OF_TIME, f"No read was opened: the app could not be composed and migrated within {limit:g} seconds"
    rows = found.get("rows", 0)
    count = (
        f"{found.get('own', 0)} of the app's {found.get('reads', 0)} reads and {found.get('others', 0)} of the "
        f"framework's opened, with nothing saved{f' and with {rows} example row(s)' if rows else ''}"
    )
    not_opened = f"\nNot opened:\n{listed(left)}" if left else ""
    if red:
        return 1, f"{len(red)} operation(s) of the app fail whoever asks:\n{listed(red)}\n{count}{not_opened}"
    return 0, f"{count}{not_opened}"


def verify_backend_reads(
    root: pathlib.Path, note_prefix: str, *, answer: float = ANSWER_SECONDS, limit: float = ROUND_SECONDS
) -> tuple[int, str, dict[str, Any]]:
    """``terp verify --only backend-reads`` over the app at *root*."""
    if not (root / "app" / "main.py").is_file():
        return 0, "no app/main.py - backend-reads not applicable", {}
    # A file the app still holds open cannot be removed on Windows. That says nothing about its reads.
    with tempfile.TemporaryDirectory(prefix="terp-backend-reads-", ignore_cleanup_errors=True) as scratch:
        found, ended = _run_child(root, pathlib.Path(scratch).resolve(), answer, limit)
    code, text = judge(found, ended, limit)
    return code, text if code or "\n" not in text else f"{note_prefix}{text}", {}


__all__ = [
    "ANSWER_SECONDS", "CHILD", "ROUND_SECONDS", "end_group", "ended_with", "environment", "how_it_ended", "judge", "listed",
    "read", "verify_backend_reads", "why_stopped",
]
