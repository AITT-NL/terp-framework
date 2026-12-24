"""The example app as its clients meet it: its own process, a real database, HTTP.

``started`` makes the rows of ``outside_seed`` in an empty database and starts the app on it, once
or twice. ``ExampleApp`` sends a request, reads every row, and puts back the rows that changed.
"""

from __future__ import annotations

import contextlib
import http.client
import itertools
import json
import os
import pathlib
import secrets
import socket
import subprocess
import sys
from collections.abc import Iterator
from typing import Any, NamedTuple

import psycopg
from psycopg import sql

ROOT = pathlib.Path(__file__).resolve().parents[2]
EXAMPLE = ROOT / "apps" / "example"

PASSWORD = "Outside-tests-2026"

#: Who there is: the rank and the organisation of each. ``gone`` is a closed account.
PEOPLE = {
    "admin": (30, "acme"),
    "admin2": (30, "acme"),
    "editor": (20, "acme"),
    "editor2": (20, "acme"),
    "viewer": (10, "acme"),
    "gone": (20, "acme"),
    "elsewhere": (20, "globex"),
    "member": (20, "acme"),
    "writer": (10, "acme"),
    "planner": (10, "acme"),
}

#: The kinds of starting row, by the first digits of their id: ``<journal 1>`` in a case is
#: ``0000000b-0000-4000-8000-000000000001`` in the database.
KINDS = {
    "person": 0xA,
    "journal": 0xB,
    "note": 0xC,
    "project": 0xD,
    "quote": 0xE,
    "group": 0x10,
    "membership": 0x11,
    "grant": 0x12,
    "module role": 0x13,
    "token": 0x14,
    "session": 0x15,
    "event": 0x16,
}

#: Tables the platform keeps for itself.
_NOT_SHOWN = ("alembic_version", "terp_migration")

#: All that the app gets of the test run's environment: what a program needs to start. Its settings
#: may not depend on the machine, nor the coverage of the gate on a test that skips where there is no
#: server.
_PASSED_ON = ("PATH", "HOME", "LANG", "TMPDIR", "LD_LIBRARY_PATH")


def fixed_id(kind: str, number: int) -> str:
    """The id of a starting row."""
    return f"{KINDS[kind]:08x}-0000-4000-8000-{number:012d}"


def email_of(person: str) -> str:
    return f"{person}@{PEOPLE[person][1]}.test"


def fixed_names() -> dict[str, str]:
    """``admin`` and the others to the id of the person's row."""
    return {person: fixed_id("person", number) for number, person in enumerate(PEOPLE, 1)}


class Answer(NamedTuple):
    status: int
    headers: list[tuple[str, str]]
    body: Any
    has_body: bool


class ExampleApp:
    """A running example app: one or two instances on one database."""

    def __init__(self, url: str, database: psycopg.Connection, ports: list[int]) -> None:
        self._url = url
        self.database = database
        self.ports = ports
        self.tokens: dict[str, str] = {}
        # An address of its own for whoever asks for one, so a limit for each address that one
        # case reaches is not there in the next.
        self._addresses = (f"10.{a}.{b}.{c}" for a, b, c in itertools.product(range(250), range(250), range(1, 250)))
        found = database.execute("SELECT tablename FROM pg_tables WHERE schemaname = 'public' ORDER BY 1")
        self._tables = [name for (name,) in found if not name.startswith(_NOT_SHOWN)]
        self.start = self.rows()

    def another_connection(self) -> psycopg.Connection:
        """A connection with a transaction of its own."""
        return psycopg.connect(self._url)

    def new_address(self) -> str:
        return next(self._addresses)

    def sign_everybody_in(self) -> None:
        for person in PEOPLE:
            answer = self.send("POST", "/api/v1/auth/login", {"email": email_of(person), "password": PASSWORD})
            if person != "gone":
                assert answer.status == 200, (person, answer)
                self.tokens[person] = answer.body["access_token"]
        self.put_back()

    def send(
        self,
        method: str,
        path: str,
        body: Any = None,
        headers: dict[str, str] | None = None,
        *,
        person: str | None = None,
        address: str | None = None,
        instance: int = 0,
    ) -> Answer:
        """One request on a connection of its own. *body* is sent as JSON, a string as it is."""
        sent = {"X-Forwarded-For": address or self.new_address()}
        if person is not None:
            sent["Authorization"] = f"Bearer {self.tokens[person]}"
        if body is not None:
            sent["Content-Type"] = "application/json"
            body = body if isinstance(body, str) else json.dumps(body)
        connection = http.client.HTTPConnection("127.0.0.1", self.ports[instance], timeout=120)
        with contextlib.closing(connection):
            connection.request(method, path, body, sent | (headers or {}))
            response = connection.getresponse()
            raw = response.read()
            read = raw.decode("utf-8", "replace")
            if response.headers.get_content_type() == "application/json" and raw:
                read = json.loads(raw)
            shown = [(name.lower(), value) for name, value in response.getheaders()]
            return Answer(response.status, shown, read, bool(raw))

    def rows(self) -> dict[str, dict[str, dict]]:
        """Every row of every table, by its id."""
        every = sql.SQL(" UNION ALL ").join(
            sql.SQL("SELECT {}, to_jsonb(x) FROM {} x").format(sql.Literal(table), sql.Identifier(table))
            for table in self._tables
        )
        found: dict[str, dict[str, dict]] = {table: {} for table in self._tables}
        for table, row in self.database.execute(every):
            found[table][row["id"]] = row
        return found

    def put_back(self) -> None:
        """Make the rows what they were at the start."""
        now = self.rows()
        with self.database.transaction():
            for table, was in self.start.items():
                name = sql.Identifier(table)
                wrong = [key for key, row in now[table].items() if was.get(key) != row]
                missing = [row for key, row in was.items() if now[table].get(key) != row]
                if wrong:
                    delete = sql.SQL("DELETE FROM {} WHERE id = ANY(%s::uuid[])").format(name)
                    self.database.execute(delete, (wrong,))
                if missing:
                    insert = sql.SQL("INSERT INTO {0} SELECT * FROM jsonb_populate_recordset(NULL::{0}, %s::jsonb)")
                    self.database.execute(insert.format(name), (json.dumps(missing),))


@contextlib.contextmanager
def _instance(environment: dict[str, str], folder: pathlib.Path, log: pathlib.Path) -> Iterator[int]:
    """One process that serves the app; gives its port.

    The socket is opened here and handed over, so no other program can take the port meanwhile, and
    a request that comes before the app is ready waits for it.
    """
    with socket.create_server(("127.0.0.1", 0), backlog=128) as listening, log.open("w", encoding="utf-8") as output:
        port = listening.getsockname()[1]
        command = [sys.executable, "-m", "uvicorn", "app.main:app", "--fd", str(listening.fileno())]
        command += ["--loop", "asyncio", "--no-access-log"]
        process = subprocess.Popen(
            command,
            cwd=folder,
            env=environment,
            stdout=output,
            stderr=subprocess.STDOUT,
            pass_fds=[listening.fileno()],
        )
    try:
        yield port
    finally:
        process.terminate()
        try:
            process.wait(30)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()


@contextlib.contextmanager
def started(url: str, folder: pathlib.Path, *, instances: int = 1) -> Iterator[ExampleApp]:
    """The example app on the empty database at *url*, with the starting rows, everybody signed in."""
    environment = {name: os.environ[name] for name in _PASSED_ON if name in os.environ}
    environment |= {
        "DATABASE_URL": url,
        "ENVIRONMENT": "production",
        "SECRET_KEY": secrets.token_urlsafe(48),
        "BACKEND_CORS_ORIGINS": "[]",
        "TERP_EDGE_HOPS": "1",
        "FILES_STORAGE_ROOT": str(folder),
        "PYTHONPATH": str(EXAMPLE),
    }
    # Both programs work in *folder*: beside the example app they would read a developer's .env.
    # Production does not import the app before its migrations ran, so the seed is a local one.
    seed = pathlib.Path(__file__).with_name("outside_seed.py")
    made = subprocess.run(
        [sys.executable, str(seed)],
        cwd=folder,
        env=environment | {"ENVIRONMENT": "local"},
        capture_output=True,
        text=True,
    )
    assert made.returncode == 0, made.stdout + made.stderr
    logs = [folder / f"instance-{number}.log" for number in range(1, instances + 1)]
    with contextlib.ExitStack() as stack:
        ports = [stack.enter_context(_instance(environment, folder, log)) for log in logs]
        url = url.replace("+psycopg", "")
        database = stack.enter_context(psycopg.connect(url, autocommit=True))
        database.execute("SET TimeZone = 'UTC'")
        # Rows are put back in the order of the tables' names, so no reference is checked meanwhile.
        database.execute("SET session_replication_role = replica")
        app = ExampleApp(url, database, ports)
        for instance, log in enumerate(logs):
            try:
                ready = app.send("GET", "/health/ready", instance=instance).status
            except OSError as error:
                raise AssertionError(f"the app did not start\n{log.read_text(encoding='utf-8')}") from error
            assert ready == 200, log.read_text(encoding="utf-8")
        app.sign_everybody_in()
        yield app
