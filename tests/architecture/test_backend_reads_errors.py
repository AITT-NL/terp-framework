"""What ``backend-reads`` makes of an error, a refusal and a call to the outside (ADR 0257)."""

from __future__ import annotations

import datetime
import decimal
import errno
import inspect
import pathlib
import runpy
import sqlite3
from typing import Any

import pydantic
import pytest
import sqlalchemy as sa

from tests.architecture.backend_reads_apps import part, write


@pytest.mark.parametrize(("event", "args", "host"), [
    ("socket.connect", (None, ("192.0.2.1", 5432)), "192.0.2.1:5432"),
    ("socket.connect", (None, b"/run/broker.sock"), "/run/broker.sock"),
    ("socket.connect", (None, ("2001:db8::1", 443, 0, 0)), "2001:db8::1:443"),
    ("socket.sendto", (None, ("192.0.2.1", 53)), "192.0.2.1:53"),
    ("socket.getaddrinfo", ("mail.example.invalid", None, 0, 0, 0), "mail.example.invalid"),
    ("socket.getaddrinfo", ("mail.example.invalid", 25, 0, 0, 0), "mail.example.invalid:25"),
    ("socket.gethostbyname", ("mail.example.invalid",), "mail.example.invalid"),
    ("socket.sendmsg", (None, ("192.0.2.1", 53)), "192.0.2.1:53"),
    ("socket.gethostbyaddr", ("192.0.2.1",), "192.0.2.1"),
    ("socket.getnameinfo", (("192.0.2.1", 80),), "192.0.2.1:80"),
])
def test_each_way_out_is_refused_and_named(event, args, host):
    request = part("backend_reads_request")
    with request.outside_requests() as outside, pytest.raises(ConnectionRefusedError, match="opens no connection"):
        request.refuse_connections(event, args)
    assert outside.hosts == [host]


def test_what_stays_inside_the_process_is_let_through():
    request = part("backend_reads_request")
    with request.outside_requests() as outside:
        request.refuse_connections("open", ("a.txt", "r", 0))
        request.refuse_connections("socket.getaddrinfo", (None, 80, 0, 0, 0))
        request.refuse_connections("socket.sendmsg", (None, None))
    assert outside.hosts == []


def test_a_refusal_is_told_in_the_apps_own_words():
    said = part("backend_reads_errors").said
    assert said(422, b'{"detail": [{"loc": ["body", "amount"], "msg": "Input should be positive"}]}') == (
        "422 amount: Input should be positive")
    assert said(422, b'{"detail": "x", "details": [{"loc": "number", "msg": "number needs a value."}]}') == (
        "422 number: number needs a value.")
    assert said(400, b'{"detail": "No such coupon."}') == "400 No such coupon."
    for body in (b"", b"<html>", b"[]", b"{}"):
        assert said(502, body) == "502"


def beyond_sqlite(error: BaseException | None, root: pathlib.Path) -> str:
    """What the check says SQLite cannot do, for the app at *root*."""
    check = part("backend_reads_errors").beyond_sqlite
    assert "root" in inspect.signature(check).parameters, "the app's own migrations are not read"
    return check(error, root)


@pytest.mark.parametrize("excused", [
    NotImplementedError("No support for ALTER of constraints in SQLite dialect."),
    RuntimeError("This app runs on PostgreSQL only."),
    TypeError("Invalid argument(s) 'pool_timeout' sent to create_engine(), using configuration SQLiteDialect"),
    AttributeError("'str' object has no attribute 'isoformat'"),
    AttributeError("'float' object has no attribute 'quantize'"),
    AttributeError("'int' object has no attribute 'quantize'"),
    TypeError("'<' not supported between instances of 'str' and 'datetime.date'"),
    TypeError("unsupported operand type(s) for -: 'datetime.date' and 'str'"),
    *(AttributeError(f"'str' object has no attribute '{name}'") for name in (
        "date", "day", "hex", "hour", "month", "strftime", "time", "timestamp", "total_seconds", "tzinfo", "weekday",
        "year")),
])
def test_what_only_sqlite_cannot_do_is_no_fault_of_the_app(tmp_path, excused):
    assert beyond_sqlite(excused, tmp_path) == str(excused)


@pytest.mark.parametrize("fault", [
    None,
    NotImplementedError("not built yet"),
    ValueError("a wrong date"),
    ImportError("cannot import name 'JSONC' from 'sqlalchemy.dialects.postgresql'"),
    AttributeError("'str' object has no attribute 'name'"),
    AttributeError("module 'sqlite3' has no attribute 'conect'"),
    NameError("name 'postgresql' is not defined"),
    TypeError("unsupported operand type(s) for *: 'decimal.Decimal' and 'float'"),
])
def test_a_fault_of_the_app_is_not_put_down_to_sqlite(tmp_path, fault):
    assert beyond_sqlite(fault, tmp_path) == ""


def _refused(statement: str, *values: Any) -> Exception:
    """What SQLAlchemy raises when SQLite refuses *statement*."""
    engine = sa.create_engine("sqlite://", poolclass=sa.StaticPool)
    with engine.connect() as connection, pytest.raises(sa.exc.DBAPIError) as refused:
        connection.exec_driver_sql("CREATE TABLE ticket (id INTEGER, title TEXT)")
        connection.exec_driver_sql(statement, values)
    engine.dispose()
    return refused.value


@pytest.mark.parametrize(("statement", "values"), [
    ("SELECT ?", (decimal.Decimal(1),)),
    ("SELECT string_agg(DISTINCT title, ',') FROM ticket", ()),
    ("SELECT count(DISTINCT (id, title)) FROM ticket", ()),
    ("SELECT * FROM information_schema.tables", ()),
    ("SELECT day FROM generate_series(1, 3) AS day", ()),
    ("SELECT current_user", ()),
    ("SELECT id::text FROM ticket", ()),
    ('SELECT title FROM ticket ORDER BY title COLLATE "nl-x-icu"', ()),
    ("SELECT upper(title, 'nl') FROM ticket", ()),
    ("SELECT ctid FROM ticket", ()),
    ("SELECT xmin FROM ticket", ()),
    ("SELECT interval '1 day'", ()),
    ("SELECT timestamp '2026-01-01'", ()),
    ("SELECT count((id, title)) FROM ticket", ()),
    ("SELECT * FROM ticket, unnest(title) AS word", ()),
    ("SELECT * FROM ticket JOIN pg_catalog.generate_series(1, 3) AS day ON true", ()),
])
def test_a_statement_only_postgresql_runs_is_no_fault_of_the_app(tmp_path, statement, values):
    assert beyond_sqlite(_refused(statement, *values), tmp_path)


@pytest.mark.parametrize("statement", [
    "SELECT * FROM never_migrated",
    "INSERT INTO never_migrated (id) VALUES (1)",
    "INSERT INTO never_migrated(id) VALUES (1)",
    "SELECT ticket.never_added FROM ticket",
    "INSERT INTO ticket (never_added) VALUES (1)",
])
def test_a_forgotten_migration_stays_a_fault_of_the_app(tmp_path, statement):
    """Also where another migration names it, unless that one asks which database it runs on."""
    write(tmp_path, {"app/modules/a/migrations/versions/1.py": "# never_migrated and never_added are made later"})
    assert beyond_sqlite(_refused(statement), tmp_path) == ""
    write(tmp_path, {"app/modules/a/migrations/versions/1.py": "op.get_bind().dialect; never_migrated, never_added"})
    assert beyond_sqlite(_refused(statement), tmp_path)


def test_a_wrong_statement_is_a_fault_of_the_app(tmp_path):
    assert beyond_sqlite(_refused("INSERT INTO ticket (id) VALUES (1, 2)"), tmp_path) == ""


def _wrapped(refused: Exception, words: str) -> Exception:
    """An error of the app's own around what the database refused, with ``from`` or without."""
    try:
        try:
            raise refused
        except sa.exc.DBAPIError:
            raise RuntimeError(words)
    except RuntimeError as error:
        return error


def test_the_databases_own_words_decide_and_not_an_error_that_repeats_them(tmp_path):
    for statement, excused in (("SELECT * FROM never_migrated", False), ("SELECT date_trunc('day', title) FROM ticket", True)):
        refused = _refused(statement)
        for words in (f"The list could not be read: {refused}", "The list could not be read."):
            assert bool(beyond_sqlite(_wrapped(refused, words), tmp_path)) is excused, words


def test_a_lock_only_sqlite_takes_is_no_fault_of_the_app(tmp_path):
    for words in ("database is locked", "database table is locked"):
        assert beyond_sqlite(sa.exc.OperationalError("INSERT", {}, sqlite3.OperationalError(words)), tmp_path) == words


def _uncompiled(statement: Any) -> Exception:
    engine = sa.create_engine("sqlite://", poolclass=sa.StaticPool)
    with engine.connect() as connection, pytest.raises(sa.exc.CompileError) as refused:
        connection.execute(statement)
    engine.dispose()
    return refused.value


@pytest.mark.parametrize("verb", [sa.insert, sa.update])
def test_a_value_for_a_column_that_is_not_there_is_a_fault_of_the_app(tmp_path, verb):
    """SQLAlchemy refuses it for every database."""
    table = sa.Table("ticket", sa.MetaData(), sa.Column("title", sa.String(80)))
    assert beyond_sqlite(_uncompiled(verb(table).values(titel="a")), tmp_path) == ""


def test_a_part_of_a_moment_only_postgresql_has_is_no_fault_of_the_app(tmp_path):
    assert beyond_sqlite(_uncompiled(sa.select(sa.extract("isodow", sa.func.current_timestamp()))), tmp_path)


AMOUNT_AND_FLOAT = "import decimal\n# {read}\ndecimal.Decimal(1) * 1.0\n"


def test_an_amount_and_a_float_are_a_fault_of_the_app_unless_sql_text_reads_them(tmp_path):
    """A function carries the type PostgreSQL gives it. SQL text carries none, in any file of the module."""
    module = tmp_path / "app/modules/sales"
    error = _raised(module, AMOUNT_AND_FLOAT.format(read="select(func.avg(price))"))
    assert beyond_sqlite(error, tmp_path) == ""
    write(tmp_path, {"app/modules/rates/queries.py": 'text("SELECT avg(price) FROM sale")'})
    assert beyond_sqlite(error, tmp_path) == ""
    write(module, {"queries/means.py": 'text("SELECT avg(price) FROM sale")'})
    assert "'decimal.Decimal' and 'float'" in beyond_sqlite(error, tmp_path)
    for code in ("{}.titel", "1 + None"):
        assert beyond_sqlite(_raised(module, code), tmp_path) == "", code
    (module / "queries/means.py").write_text('literal_column("avg(price)")', encoding="utf-8")
    assert beyond_sqlite(error, tmp_path)


def test_two_errors_that_name_each_other_end(tmp_path):
    first, second = ValueError("one"), ValueError("two")
    first.__cause__, second.__cause__ = second, first
    assert beyond_sqlite(first, tmp_path) == ""


def test_a_long_message_is_cut(tmp_path):
    assert len(beyond_sqlite(RuntimeError(f"Not on SQLite: {'x' * 1000}"), tmp_path)) < 400


def test_the_line_is_the_last_one_of_the_apps_own(tmp_path):
    errors, root = part("backend_reads_errors"), tmp_path.resolve()
    error = _raised(tmp_path, "def share():\n    return 1 / 0\n\n\nshare()\n")
    assert errors.own_line(error, root) == "raises.py:2: return 1 / 0"
    assert errors.own_file(str(root / "app/helper.py"), root) == "app/helper.py"
    for library in (".venv/share/helper.py", "venv/lib/python3.15/site-packages/helper.py"):
        assert errors.own_file(str(root / library), root) is None


def test_a_moment_without_its_zone_is_no_fault_of_the_app(tmp_path):
    class Seen(pydantic.BaseModel):
        at: pydantic.AwareDatetime
        by: str = ""

    naive = datetime.datetime(2026, 1, 1)
    with pytest.raises(pydantic.ValidationError) as zone:
        Seen(at=naive)
    with pytest.raises(pydantic.ValidationError) as more:
        Seen(at=naive, by=1)
    assert "at: Input should have timezone info" in beyond_sqlite(zone.value, tmp_path)
    assert beyond_sqlite(more.value, tmp_path) == ""


def _raised(folder: pathlib.Path, code: str) -> BaseException:
    write(folder, {"raises.py": code})
    try:
        runpy.run_path(str(folder / "raises.py"))
    except Exception as error:
        return error
    raise AssertionError(f"nothing was raised by {code}")


def test_what_this_machine_lacks_is_no_fault_of_the_app(tmp_path):
    missing_here = getattr(part("backend_reads_errors"), "missing_here", None)
    assert missing_here, "what this machine lacks is held against the app"
    assert missing_here(_raised(tmp_path, "import os; os.environ['EXAMPLE_KEY']")) == "the variable EXAMPLE_KEY is not set"
    assert missing_here(_raised(tmp_path, "import subprocess; subprocess.run(['example-tool'])")) == (
        "there is no program example-tool")
    assert "example-library" in missing_here(_raised(tmp_path, "import ctypes; ctypes.CDLL('example-library')"))
    for full in (sa.exc.OperationalError("INSERT", {}, sqlite3.OperationalError("disk I/O error")),
                 sa.exc.OperationalError("INSERT", {}, sqlite3.OperationalError("database or disk is full")),
                 OSError(errno.ENOSPC, "No space left on device")):
        assert missing_here(full).startswith("this machine has no room left: "), full
    assert missing_here(OSError(errno.EACCES, "Permission denied")) == ""
    settings = "import pydantic_settings as p\nclass S(p.BaseSettings):\n    example_key: str\nS()"
    assert "example_key" in missing_here(_raised(tmp_path, settings))
    for code in ("{}['EXAMPLE_KEY']", "open('example.txt')", "import pydantic\nclass S(pydantic.BaseModel):\n    a: str\nS()"):
        assert missing_here(_raised(tmp_path, code)) == "", code
