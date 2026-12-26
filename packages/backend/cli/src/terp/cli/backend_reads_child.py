"""The process that ``terp verify --only backend-reads`` starts: it opens every read of one app.

It composes the app at the working directory on a scratch database made by the app's own
migrations, signs in one administrator, asks every GET operation once, saves example rows
through the app's own POST operations, and asks every GET again (ADR 0257). What it found goes
to one JSON file, written before each request, so :mod:`terp.cli.backend_reads` can still tell
what was found when this process is ended or dies.

No connection leaves this process: an audit hook refuses each one and remembers its host, and
the engine refuses every database but SQLite, because a driver written in C opens its own.
"""

from __future__ import annotations

import asyncio
import contextlib
import faulthandler
import importlib
import inspect
import json
import logging
import pathlib
import re
import secrets
import sys
import time
import traceback
import uuid
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from fastapi import FastAPI
from sqlmodel import Session

from terp.cli._engine import cli_engine, cli_session
from terp.cli._appref import load_app, push_app_root
from terp.cli.backend_reads_errors import (
    beyond_sqlite,
    described,
    excuse,
    no_room,
    own_file,
    own_line,
    said,
    short,
    type_functions,
)
from terp.cli.backend_reads_request import (
    Answer,
    RefusalWitness,
    ask,
    outside_requests,
    refuse_connections,
    refuse_databases,
)
from terp.cli.example_bodies import ExampleBodies, NoExample, NoRowYet

EMPTY, FILLED = "with nothing saved yet", "with example rows"

#: How an app says what a field takes, where its limits do not.
_HINT = 'give the field an example it accepts: Field(schema_extra={"examples": [...]})'

#: How much longer than one answer the loop may be silent, and how long the process may take to
#: end once everything is reported.
_MARGIN_SECONDS, _ENDING_SECONDS = 5.0, 5.0


# --------------------------------------------------------------------------- #
# who asks
# --------------------------------------------------------------------------- #
@dataclass(frozen=True)
class Person:
    """Somebody this check asks as. The administrator has the highest role and every permission."""

    id: uuid.UUID
    token: str | None
    role: str
    tenant: uuid.UUID


def sign_in(app: FastAPI, *, beside: Person | None = None) -> Person:
    """Make one administrator, and the token the app's own sign-in would give them.

    Every request carries that token, so the app reads its caller as it always does. The token
    has a tenant, because a tenant-aware table refuses a write without one. An app that keeps its
    tenants itself gets one, with this person in it. With *beside* it is somebody of the same
    tenant with the lowest declared role and no permission.
    """
    model = app.state.terp_control_plane.permissions
    role = (min if beside else max)(model.roles, key=lambda declared: declared.rank)
    person, tenant = uuid.uuid4(), beside.tenant if beside else uuid.uuid4()
    with cli_session() as session:
        if "terp.capabilities.users" in sys.modules:
            from terp.capabilities.users import UserProvision, UsersService

            email = "frontend-screens@example.com" if beside else "backend-reads@example.com"
            password = f"aA1-{secrets.token_urlsafe(48)}"
            person = UsersService().create(session, UserProvision(email=email, password=password, role=role.rank)).id
        if "terp.capabilities.access" in sys.modules and not beside:
            from terp.capabilities.access import AccessService

            for permission in model.catalog:
                AccessService().grant(session, person, permission.name)
        if "terp.capabilities.tenancy.members" in sys.modules:
            tenant = _joins(app, session, person, role.rank, beside) or tenant
    if "terp.capabilities.auth" not in sys.modules:
        return Person(person, None, role.name, tenant)
    from terp.capabilities.auth import create_access_token

    return Person(person, create_access_token(subject=person, role=role, tenant=tenant), role.name, tenant)


def _joins(app: FastAPI, session: Session, person: uuid.UUID, rank: int, beside: Person | None) -> uuid.UUID | None:
    """The tenant *person* now belongs to, their only one, so no request has to name it (ADR 0284)."""
    from terp.capabilities.tenancy import tenant_context
    from terp.capabilities.tenancy.members import Memberships, MembersService, TenantsService

    if not isinstance(getattr(app.state, "terp_tenancy", None), Memberships):
        return None
    if beside is None:
        return TenantsService().open(session, f"terp verify {person}", first=(person, rank)).id
    with tenant_context(beside.tenant):
        MembersService().add(session, person, rank)
    return beside.tenant


# --------------------------------------------------------------------------- #
# the round
# --------------------------------------------------------------------------- #
class Report:
    """The findings so far, in the file the parent process reads.

    A read is given up on by the loop that asks. What that loop cannot end, a clock outside
    Python's own threads does: code that never lets the loop run again, and a thread of the app's
    own that keeps a finished process alive. It writes to ``held.txt`` where each thread was. It
    never waits longer than the round has left, so this process ends also when nobody waits for it.
    """

    def __init__(self, path: pathlib.Path, seconds: float, limit: float) -> None:
        self.path = path
        self.found: dict[str, Any] = {
            "done": False, "asking": "", "reads": 0, "own": 0, "others": 0, "rows": 0, "red": [], "left": {},
        }
        self._seconds = seconds
        self._over = time.monotonic() + limit
        self._held = path.with_name("held.txt").open("w", encoding="utf-8")

    def write(self, **changes: Any) -> None:
        self.found |= changes
        scratch = self.path.with_suffix(".part")
        scratch.write_text(json.dumps(self.found), encoding="utf-8")
        scratch.replace(self.path)

    def ask(self, operation: str) -> None:
        """*operation* is asked now: end this process if the loop does not come back from it."""
        self.write(asking=operation)
        self.end_after(self._seconds + _MARGIN_SECONDS)

    def finish(self) -> None:
        self.write(done=True)
        self.end_after(_ENDING_SECONDS)

    def end_after(self, seconds: float) -> None:
        left = max(self._over - time.monotonic(), 0.1)
        faulthandler.dump_traceback_later(min(seconds, left), exit=True, file=self._held)


class Round:
    """Every read of one composed app, asked with nothing saved and again with example rows."""

    def __init__(
        self, app: FastAPI, admin: Person, root: pathlib.Path, report: Report, seconds: float
    ) -> None:
        from sqlmodel import SQLModel

        from terp.cli.decisions import app_module_folders

        self.app, self.admin, self.root, self._report, self._seconds = app, admin, root, report, seconds
        self._document = app.openapi()
        self._tables = SQLModel.metadata.tables
        own = app_module_folders(root)
        self._own = tuple(f"/api/v1/{spec.name}/" for spec in app.state.terp_module_specs if spec.name in own)
        #: The newest example row of each table, and of each path that saves one.
        self._rows: dict[str, str] = {}
        self.saved: dict[str, str] = {}
        if "identity_user" in self._tables:
            self._rows["identity_user"] = str(admin.id)
            self.saved["/api/v1/users/"] = str(admin.id)
        self._bodies = ExampleBodies(self._document, self._tables, self._rows, str(admin.id))
        self._keyed = {
            (method, path) for method in ("get", "post") for path, described_as in self._operations(method)
            if any(told["name"].lower() == "idempotency-key" for told in described_as.get("parameters", ()))
        }
        self._turn = 0
        self._opened: set[str] = set()
        self._red: dict[str, dict[str, str]] = {}
        self._left: dict[str, str] = {}

    def is_own(self, path: str) -> bool:
        """Whether one of the app's own modules mounted *path*, whichever function answers it."""
        return f"{path}/".startswith(self._own)

    def _operations(self, method: str) -> list[tuple[str, dict[str, Any]]]:
        return [(path, item[method]) for path, item in self._document["paths"].items() if method in item]

    async def run(self) -> None:
        self._report.write(reads=sum(self.is_own(path) for path, _ in self._operations("get")))
        await self._open_all(EMPTY)
        if self._is_a_stranger():
            return self._report.write(stopped={
                "step": "the check could not sign in", "error": "every read of the app answers 401", "line": "",
                "excused": "the app reads its callers in a way of its own, and not from the framework's accounts",
            })
        if await self.save_rows():
            await self._open_all(FILLED)
        self._note_unasked()

    def _is_a_stranger(self) -> bool:
        """Whether the app knows no administrator of this check: then no answer says anything."""
        return bool(self._left) and not self._red and all(
            reason.startswith("it answers 401") for reason in self._left.values()
        ) and not any(self.is_own(name.partition(" ")[2]) for name in self._opened)

    async def _open_all(self, when: str) -> None:
        for path, described_as in self._operations("get"):
            url = self._url(path)
            if url is None or _needs(described_as):
                continue
            operation = f"GET {path}"
            # What already failed, or already tried to leave, does the same again.
            if operation not in self._red and "it calls " not in self._left.get(operation, ""):
                answer = await self._ask(operation, "GET", url)
                self._judge(answer, operation, when, listed=self._is_page(described_as))

    def _url(self, path: str) -> str | None:
        """*path* with an example row's id in its one gap, or ``None`` where there is none."""
        gaps = re.findall(r"{[^}]+}", path)
        if not gaps:
            return path
        row = self.saved.get(path[: path.index("{")])
        return path.replace(gaps[0], row) if row and len(gaps) == 1 else None

    def _is_page(self, described_as: Mapping[str, Any]) -> bool:
        content = described_as.get("responses", {}).get("200", {}).get("content", {})
        schema = self._bodies.resolve(content.get("application/json", {}).get("schema", {}))
        return {"items", "limit"} <= set(schema.get("properties", {}))

    def _note_unasked(self) -> None:
        for path, described_as in self._operations("get"):
            if needed := _needs(described_as):
                self._leave(f"GET {path}", f"it needs {', '.join(needed)}")
            elif self._url(path) is None:
                self._leave(f"GET {path}", "no example row to open it with")
        self._report.write(left=self._left)

    async def _ask(self, operation: str, method: str, url: str, body: Any = None) -> Answer:
        self._report.ask(operation)
        self._turn += 1
        return await ask(
            self.app, method, url, token=self.admin.token, seconds=self._seconds, body=body, turn=self._turn,
            keyed=(method.lower(), operation.partition(" ")[2]) in self._keyed,
        )

    def _judge(self, answer: Answer, operation: str, when: str, *, listed: bool = False) -> bool:
        """Whether *operation* opened. Red only for what is wrong whoever asks."""
        error = answer.unhandled or answer.refusal
        if answer.unhandled is None and answer.status is not None and answer.status < 400:
            self._opened.add(operation)
            self._left.pop(operation, None)
        elif answer.unhandled is None and answer.status is None and not answer.hosts:
            self._fail(operation, when, f"no answer within {self._seconds:g} seconds")
        elif reason := excuse(error, answer.hosts, self.root):
            self._leave(operation, reason)
        elif answer.unhandled is not None:
            self._fail(operation, when, described(answer.unhandled), answer.unhandled)
        elif answer.status == 500 or (listed and _declared_wrongly(answer)):
            self._fail(operation, when, f"answers {said(answer.status, answer.body)}", error)
        else:
            self._leave(operation, f"it answers {said(answer.status, answer.body)}")
        opened = [name.partition(" ")[2] for name in self._opened if name.startswith("GET ")]
        own = sum(map(self.is_own, opened))
        self._report.write(own=own, others=len(opened) - own, red=list(self._red.values()), left=self._left)
        return operation in self._opened

    def _leave(self, operation: str, reason: str) -> None:
        self._opened.discard(operation)
        if operation not in self._red and self.is_own(operation.partition(" ")[2]):
            self._left[operation] = reason

    def _fail(self, operation: str, when: str, error: str, raised: BaseException | None = None) -> None:
        line = (own_line(raised, self.root) if raised else "") or self._handler(operation)
        self._opened.discard(operation)
        self._left.pop(operation, None)
        self._red[operation] = {"operation": operation, "when": when, "error": error, "line": line}

    def _handler(self, operation: str) -> str:
        """Where the app's own function for *operation* starts, for a red that no error has a line for."""
        from fastapi.routing import iter_route_contexts

        method, _, path = operation.partition(" ")
        for context in iter_route_contexts(self.app.routes):
            if context.path == path and method in (context.methods or ()):
                # An object that is called, or a partial, has no code of its own.
                code = getattr(inspect.unwrap(context.original_route.endpoint), "__code__", None)
                if code and (file := own_file(code.co_filename, self.root)):
                    return f"{file}:{code.co_firstlineno}: {code.co_name}"
        return ""

    async def save_rows(self) -> int:
        """Save what the app's own POST operations take, in rounds: a row may need another."""
        waiting = []
        for path, described_as in self._operations("post"):
            if "{" in path or not self.is_own(path):
                continue
            takes = described_as.get("requestBody", {}).get("content", {})
            if needed := _needs(described_as):
                self._leave(f"POST {path}", f"it needs {', '.join(needed)}")
            elif "application/json" in takes:
                waiting += [(path, takes["application/json"]["schema"], number) for number in (1, 2)]
            elif takes:
                self._leave(f"POST {path}", "it takes a file or a form, so no example row was saved")
        count = 0
        while waiting:
            later = []
            for path, schema, number in waiting:
                try:
                    body = self._bodies.body(schema, number)
                except Exception as unmade:  # what this check cannot make is no fault of the app
                    if isinstance(unmade, NoRowYet):
                        later.append((path, schema, number))
                    if f"POST {path}" not in self._opened:
                        self._leave(f"POST {path}", _unmade(unmade))
                    continue
                count += await self._save(path, body)
            if len(later) == len(waiting):
                if self._bodies.settled:
                    break
                self._bodies.settled = True
            waiting = later
        return count

    async def _save(self, path: str, body: Any) -> int:
        operation = f"POST {path}"
        if operation in self._red:
            return 0
        opened = operation in self._opened
        answer = await self._ask(operation, "POST", path, body)
        if not self._judge(answer, operation, f"for the example {short(json.dumps(body, ensure_ascii=False), 200)}"):
            if operation in self._left and opened:  # the other example was saved
                self._opened.add(operation)
                del self._left[operation]
            elif operation in self._left and answer.status in (400, 422):
                self._left[operation] += f" ({_HINT})"
            if answer.status is None or answer.status >= 400:  # below it, only what came after the answer failed
                return 0
        try:
            row = json.loads(answer.body)["id"]
            key = uuid.UUID(row)
        except (ValueError, KeyError, TypeError, AttributeError):
            return 0
        self.saved[f"{path.rstrip('/')}/"] = row
        self._rows.update(self._holding(key))
        self._report.write(rows=self._report.found["rows"] + 1)
        return 1

    def _holding(self, key: uuid.UUID) -> dict[str, str]:
        """The table that holds the row *key*, whichever operation saved it."""
        from sqlalchemy import Uuid, select
        from sqlalchemy.exc import DBAPIError

        found = {}
        with cli_engine().connect() as connection:
            for table in self._tables.values():
                if "id" in table.c and isinstance(table.c.id.type, Uuid):
                    # A table that no migration made here is not where the row went.
                    with contextlib.suppress(DBAPIError):
                        if connection.execute(select(table.c.id).where(table.c.id == key)).first():
                            found[table.name] = str(key)
        return found


def _unmade(error: Exception) -> str:
    """Why an operation got no example."""
    if isinstance(error, NoRowYet):
        return f"{error} needs a row that no operation here saves"
    why = str(error) if isinstance(error, NoExample) else f"this check cannot read what it takes ({described(error)})"
    return f"{why}, so no example row was saved ({_HINT})"


def _needs(described_as: Mapping[str, Any]) -> list[str]:
    """The values a caller must choose: all that are required but the id of a row."""
    return [
        parameter["name"]
        for parameter in described_as.get("parameters", ())
        if parameter.get("required") and parameter["name"].lower() != "idempotency-key"
        and not (parameter["in"] == "path" and _is_an_id(parameter))
    ]


def _is_an_id(parameter: Mapping[str, Any]) -> bool:
    return parameter.get("schema", {}).get("format") == "uuid" or parameter["name"].lower().endswith("id")


def _declared_wrongly(answer: Answer) -> bool:
    """Whether a plain request for a page is refused over the app's own sort, filter or page.

    The caller chose none of them. A refusal the app's own code makes can be meant, such as a
    list that wants a customer first, so only the framework's reading of a declaration counts.
    """
    from terp.core import filtering, pagination

    raised = traceback.extract_tb(answer.refused_at)[-1:]
    return answer.status in (400, 422) and any(f.filename in (filtering.__file__, pagination.__file__) for f in raised)


# --------------------------------------------------------------------------- #
# the process
# --------------------------------------------------------------------------- #
def _compose(root: pathlib.Path) -> FastAPI:
    """The app a server would serve: ``app.main:app``, or what ``build`` makes."""
    push_app_root(root)
    served = getattr(importlib.import_module("app.main"), "app", None)
    return served if isinstance(served, FastAPI) else load_app("app.main:build")


def _keep_files_in(scratch: pathlib.Path) -> None:
    """Give each file store on this disk a folder of its own in the scratch directory."""
    if "terp.capabilities.files" in sys.modules:
        from terp.capabilities.files import storage

        for profile, backend in list(storage._backends.items()):
            if isinstance(backend, storage.LocalFilesystemStorage):
                storage.register_storage_backend(profile, storage.LocalFilesystemStorage(scratch / "files" / profile))


def started(argv: list[str]) -> tuple[asyncio.AbstractEventLoop, Report, Round | None]:
    """``REPORT ANSWER LIMIT``: compose the app and sign in. No round where that failed."""
    file, seconds, limit = argv
    root, report = pathlib.Path.cwd().resolve(), Report(pathlib.Path(file), float(seconds), float(limit))
    loop = asyncio.new_event_loop()  # before the hook: on Windows a loop connects to itself
    sys.addaudithook(refuse_connections)
    refuse_databases()
    type_functions()
    app, admin = _prepare(root, report)
    if app is None:
        return loop, report, None
    errors = logging.getLogger("terp.errors")
    errors.disabled = False
    errors.setLevel(logging.INFO)
    errors.addHandler(RefusalWitness())
    return loop, report, Round(app, admin, root, report, float(seconds))


def main(argv: list[str] | None = None) -> None:
    """Open every read, and end."""
    loop, report, opening = started(argv or sys.argv[1:])
    if opening is not None:
        loop.run_until_complete(opening.run())
    report.finish()


def _prepare(root: pathlib.Path, report: Report) -> tuple[FastAPI, Person] | tuple[None, None]:
    """The composed app on its migrated scratch database, and who asks; or why there is none."""
    from terp.cli.testing import migrate
    from terp.core import settings

    step = "the app could not be composed"
    with outside_requests() as outside:
        try:
            app = _compose(root)
            # Nobody reads the app's log from here on. What it prints before it dies, the parent does.
            logging.getLogger().handlers[:] = [logging.NullHandler()]
            step = "the app's migrations failed on an empty SQLite database"
            migrate(root)(settings.DATABASE_URL)
            step = "the check could not sign in an administrator"
            _keep_files_in(report.path.parent)
            return app, sign_in(app)
        except (Exception, SystemExit) as error:
            # An administrator this check cannot make is its own limit, not a fault in the app.
            excused = beyond_sqlite(error, root) or no_room(error) or (described(error) if "sign in" in step else "")
            if outside.hosts:
                excused = f"the app calls {outside.hosts[0]} before it serves, and this check opens no connection"
            said_in_full = described(error, most=2000)
            report.write(
                stopped={"step": step, "excused": excused, "error": said_in_full, "line": own_line(error, root)}
            )
            return None, None


__all__ = ["Answer", "Person", "Report", "Round", "ask", "main", "sign_in", "started"]
