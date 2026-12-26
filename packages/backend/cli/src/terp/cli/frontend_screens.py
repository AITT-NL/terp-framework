"""``frontend-screens``: every screen of the app is opened once before "verified" (ADR 0257).

The frontend's own tests show single components with answers the tests make up. This check starts
the app's own entry file once, signed in as an administrator, against the app's own API with
example rows (:mod:`terp.cli.served_app`), and takes the app's own router to every route. It runs
in the app's own Vitest with jsdom, on a test that ships in ``@terpjs/react-core``: that package
finds the app's React and router, and is of the release of the screens it opens.

Red is only what is wrong whoever opens the screen. The check writes nothing in the project. The
served app and the screens open no connection to another host: both refuse it, and name the host.

Then the app opens a second time, as somebody with its lowest role, and the buttons on its pages are
pressed (ADR 0272). Red is a write that the guard of a module refuses, and a page this person may not
open: the screen offers what the server never allows them. That round has a Vitest of its own, after
the first one. So a press that never ends cannot take along what the first round found, and a row
that a press removes was there while the screens were opened.
"""

from __future__ import annotations

import contextlib
import json
import os
import pathlib
import re
import shutil
import subprocess
import tempfile
import time
from collections.abc import Iterator, Mapping
from concurrent.futures import ThreadPoolExecutor, wait
from types import MappingProxyType
from typing import Any

from terp.cli.backend_reads import (
    ANSWER_SECONDS,
    CHILD,
    OUT_OF_TIME,
    ROUND_SECONDS,
    end_group,
    ended_with,
    environment,
    how_it_ended,
    listed,
    read,
    why_stopped,
)
from terp.cli.decisions import run_program, run_python

#: How long the check may take, with the time in which the app gets ready.
SCREENS_SECONDS = 600.0

#: How long the round that presses the buttons may take at most.
BUTTONS_SECONDS = 300.0

#: What of it is kept for Vitest to start, to end and to report.
_AROUND_SECONDS = 120.0

#: The test that opens the screens, and what it needs from the frontend's own install.
_CONFIG = "node_modules/@terpjs/react-core/vitest.screens.config.ts"
_BUTTONS = "node_modules/@terpjs/react-core/src/screens/buttons.ts"
NEEDED = {"vitest": "^5.0.0", "jsdom": "^30.0.1"}

#: What `servedApi.ts` of react-core says of a request that nothing answered.
NO_ANSWER = "gets no answer"

#: How many places of one finding are named.
_SHOWN = 4

#: Served by the same process as ``backend-reads``, with its own clock and its process number first.
_SERVE = CHILD.replace("backend_reads_child", "served_app")

_NOT_ALL = "not every button was pressed"
_NOT_OFFERED = (
    "Show them only to who may do it: `terp guide frontend`, \"What a person may not do is not offered\". A disabled "
    "button, or a sentence in its place, is fine too."
)
_STAND_IN = "If a browser has what is missing here, give it a stand-in in frontend/vitest.setup.ts."


def _not_run(root: pathlib.Path, note_prefix: str) -> tuple[int, str] | None:
    """Why the screens cannot be opened here, or ``None``. A tool the app never took is no fault."""
    from terp.cli.npm_tree import node_modules_problem
    from terp.cli.verify import _missing_workspace  # lazy: verify imports the dispatcher

    if missing := _missing_workspace(root, "frontend", "frontend-screens"):
        return missing
    if not (root / "app" / "main.py").is_file():
        return 0, "no app/main.py - frontend-screens not applicable"
    frontend = root / "frontend"
    try:
        manifest = json.loads((frontend / "package.json").read_text(encoding="utf-8"))
        test = str((manifest.get("scripts") or {}).get("test", ""))
    except (OSError, ValueError, AttributeError) as error:
        return 1, f"frontend/package.json is unreadable ({error}), so its screens cannot be opened"
    if not re.search(r"\bvitest\b", test):
        return 0, (
            f"{note_prefix}the `test` script in frontend/package.json does not run vitest, so no screen was opened "
            "(see `terp guide testing`) (not applicable)"
        )
    if not (frontend / "index.html").is_file():
        return 0, (
            f"{note_prefix}no frontend/index.html, which says what starts the app, so no screen was opened "
            "(not applicable)"
        )
    if problem := node_modules_problem(root, "frontend"):
        return 1, problem
    lacking = [f'"{name}@{version}"' for name, version in NEEDED.items() if not _installed(frontend, name)]
    if lacking:
        return 1, (
            "the screens are opened with the vitest and jsdom of the frontend, and they are not both installed: "
            f"npm --prefix frontend install --save-dev {' '.join(lacking)}"
        )
    if not _installed(frontend, "@terpjs/react-core"):
        return 0, (
            f"{note_prefix}the frontend does not use @terpjs/react-core, so its screens are not known here "
            "(not applicable)"
        )
    if not (frontend / _CONFIG).is_file():
        return 1, (
            "the installed @terpjs/react-core is of an older release than this command and cannot open the screens: "
            "raise the @terpjs packages to the release of the terp packages"
        )
    if shutil.which("node") is None:
        return 1, "frontend-screens runs the frontend's vitest with Node: install Node"
    return None


def _installed(frontend: pathlib.Path, package: str) -> bool:
    return (frontend / "node_modules" / package / "package.json").is_file()


@contextlib.contextmanager
def _served(root: pathlib.Path, scratch: pathlib.Path, limit: float) -> Iterator[dict[str, Any]]:
    """What the app's process says of itself once it serves the app, or why it does not.

    The process ends with this block: its standard input closes, and what it started ends with it.
    Where it ended before that, ``ended`` of what is given says how.
    """
    report = scratch / "report.json"
    its_end, ours = os.pipe()

    def serve() -> int:
        with (scratch / "printed.txt").open("wb") as output:
            return run_python(
                root, "-P", "-c", _SERVE, str(report), str(ANSWER_SECONDS), str(limit + 2), env=environment(scratch),
                capture_output=False, stdin=its_end, stdout=output, stderr=subprocess.STDOUT, start_new_session=True,
            ).returncode

    with ThreadPoolExecutor(1) as beside:
        serving = beside.submit(serve)
        try:
            ready = min(limit, ROUND_SECONDS)
            until = time.monotonic() + ready
            found: dict[str, Any] = {}
            while not {"port", "stopped"} & found.keys():
                if time.monotonic() > until:
                    found["ended"] = f"the app could not be composed and migrated within {ready:g} seconds"
                    found["code"] = OUT_OF_TIME
                    break
                over = wait([serving], timeout=0.02).done
                found = json.loads(read(report) or "{}")
                if over and not {"port", "stopped"} & found.keys():
                    found["ended"] = how_it_ended(serving.result(), root, scratch, ANSWER_SECONDS)
                    break
            found["is_over"] = lambda: wait([serving], timeout=0.1).done
            yield found
            if "port" in found and wait([serving], timeout=0.1).done:
                found["ended"] = how_it_ended(serving.result(), root, scratch, ANSWER_SECONDS)
        finally:
            os.close(ours)
            wait([serving], timeout=5)
            end_group(read(scratch / "report.json.pid"))
            wait([serving])
            os.close(its_end)


def _open(
    root: pathlib.Path, scratch: pathlib.Path, served: dict[str, Any], limit: float, **person: Any
) -> tuple[dict[str, Any], str]:
    """What the test in react-core found, and what Vitest said where it did not finish. With a *person* it is
    the round that presses the buttons."""
    frontend = root / "frontend"
    name = "buttons" if person else "screens"
    given, report = scratch / f"{name}.json", scratch / f"{name}-report.json"
    seconds = max(limit - _AROUND_SECONDS, limit / 2)
    given.write_text(json.dumps({
        "report": str(report),
        "cache": str(scratch / "vite"),
        "screens": {
            "port": served["port"], "token": served["token"], "rows": served["saved"],
            "page": (frontend / "index.html").read_text(encoding="utf-8"), "limit": round(seconds * 1000),
            **person,
        },
    }), encoding="utf-8")
    vitest = json.loads((frontend / "node_modules/vitest/package.json").read_text(encoding="utf-8"))
    # Vitest ends when its input does, so also when this process is killed and ends nothing itself.
    its_end, ours = os.pipe()
    try:
        ran = run_program(
            frontend, str(shutil.which("node")), str(frontend / "node_modules/vitest" / vitest["bin"]["vitest"]),
            "run", "--config", _CONFIG,
            env={**os.environ, "TERP_SCREENS": str(given), "NO_COLOR": "1"}, timeout=limit, stdin=its_end,
            encoding="utf-8", errors="replace",
        )
        said = ran.stdout + ran.stderr
    except subprocess.TimeoutExpired:
        return {}, f"a screen never let go, and nothing was reported within {limit:.0f} seconds"
    finally:
        os.close(its_end)
        os.close(ours)
    try:
        file = json.loads(report.read_text(encoding="utf-8"))["testResults"][0]
        ran_test = (file["assertionResults"] or [{}])[0]
    except (OSError, ValueError, LookupError, TypeError):
        return {}, f"Vitest ended without a report ({ended_with(ran.returncode)}):\n{said.strip()[-2000:]}"
    found = (ran_test.get("meta") or {}).get("terpScreens") or {}
    why = file.get("message") or "\n".join(ran_test.get("failureMessages") or ())
    return found, "" if found.get("done") else f"Vitest could not finish the round:\n{why.strip()[-2000:]}"


def _finding(entry: dict[str, Any]) -> str:
    places, more = entry["on"][:_SHOWN], len(entry["on"]) - _SHOWN
    on = "; ".join(places) + (f"; and {more} more" if more > 0 else "")
    return "\n      ".join([entry["what"], f"on {on}", *entry["lines"][:_SHOWN], *entry.get("repair", ())])


def _press(
    root: pathlib.Path, scratch: pathlib.Path, served: dict[str, Any], found: dict[str, Any], limit: float
) -> dict[str, Any]:
    """What the round of the lowest role found. What keeps it from its end is a note: it says nothing of a button."""
    lowest = served.get("lowest", {})
    if "role" not in lowest:
        return {"notes": [f"no button was pressed: {lowest['without']}"]} if lowest else {}
    if not (root / "frontend" / _BUTTONS).is_file():
        return {"notes": ["no button was pressed: the installed @terpjs/react-core is of an older release than this command"]}
    pressed, ended = _open(
        root, scratch, served, min(limit, BUTTONS_SECONDS), token=lowest["token"], person=lowest["role"],
        closed=found.get("closed", []), unopened=found.get("unopened", []),
    )
    notes = [*pressed.get("notes", ()), *([f"{_NOT_ALL}: {ended}"] if ended else ())]
    return {**pressed, "notes": notes, "role": lowest["role"]}


def judge(
    found: dict[str, Any], ended: str, rows: int, pressed: Mapping[str, Any] = MappingProxyType({})
) -> tuple[int, str]:
    """The exit code and the text for both rounds; *ended* is said where the first did not finish."""
    red = [_finding(entry) for entry in found.get("red", ())]
    if ended:
        red.append(ended)
    count = (
        f"{found.get('ownOpened', 0)} of the app's {found.get('own', 0)} routes and {found.get('others', 0)} of the "
        f"framework's opened, as an administrator and with {rows} example row(s)"
    )
    role, offered = pressed.get("role"), [_finding(entry) for entry in pressed.get("red", ())]
    if role:
        count += f"; then {pressed.get('pressed', 0)} button(s) pressed as somebody with the lowest role, {role}"
    left = [*found.get("notes", ()), *pressed.get("notes", ())]
    notes = f"\nNot opened or not judged:\n{listed(left)}" if left else ""
    if not red and not offered:
        return 0, f"{count}{notes}"
    parts = []
    if red:
        parts.append(f"{len(red)} thing(s) are wrong with the screens, whoever opens them:\n{listed(red)}")
    if offered:
        parts.append(
            f"{len(offered)} thing(s) on the screens are offered to somebody with the lowest role, {role}, who may not do "
            f"them:\n{listed(offered)}\n{_NOT_OFFERED}"
        )
    hint = f"\n{_STAND_IN}" if found.get("threw") else ""
    return 1, "\n".join([*parts, f"{count}{notes}{hint}"])


def verify_frontend_screens(
    root: pathlib.Path, note_prefix: str, *, limit: float = SCREENS_SECONDS
) -> tuple[int, str, dict[str, Any]]:
    """``terp verify --only frontend-screens`` over the app at *root*."""
    if refused := _not_run(root, note_prefix):
        return *refused, {}
    until = time.monotonic() + limit
    # A file that is still open cannot be removed on Windows. That says nothing about the screens.
    with tempfile.TemporaryDirectory(prefix="terp-frontend-screens-", ignore_cleanup_errors=True) as folder:
        scratch = pathlib.Path(folder).resolve()
        with _served(root, scratch, limit) as served:
            if stopped := served.get("stopped"):
                if stopped["excused"]:
                    return 0, f"{note_prefix}no screen was opened: {stopped['excused']}\n{why_stopped(stopped)}", {}
                return 1, f"No screen was opened, because {why_stopped(stopped)}", {}
            if "ended" in served:
                return served.get("code", 1), f"No screen was opened, because {served['ended']}", {}
            found, ended = _open(root, scratch, served, until - time.monotonic())
            is_over = served["is_over"]()
            pressed: dict[str, Any] = {}
            if not is_over and not ended and found.get("ownOpened"):
                pressed = _press(root, scratch, served, found, until - time.monotonic())
    if is_over:
        ended = f"while the screens were open, {served['ended']}" + (f"\n{ended}" if ended else "")
        # What then got no answer says nothing more.
        found["red"] = [entry for entry in found.get("red", ()) if NO_ANSWER not in entry["what"]]
        found["notes"] = [note for note in found.get("notes", ()) if NO_ANSWER not in note]
    elif "ended" in served:
        pressed["notes"] = [*pressed.get("notes", ()), f"{_NOT_ALL}: {served['ended']}"]
    code, text = judge(found, ended, served.get("rows", 0), pressed)
    return code, text if code or "\n" not in text else f"{note_prefix}{text}", {}


__all__ = ["BUTTONS_SECONDS", "NEEDED", "NO_ANSWER", "SCREENS_SECONDS", "judge", "verify_frontend_screens"]
