"""What must hold when requests meet, on two instances of the example app and one database (ADR 0273).

The test holds the table that the requests write. Reads go on, so every request reads what it
judges, and then waits. When all of them wait, the test lets go. So they meet each time, on a fast
machine and on a slow one. What is asserted is a rule about the rows and the answers, never the
order in which they went.

Where a request looks once more just before it commits, it is held at the commit instead: only
then have all of them passed every check.
"""

from __future__ import annotations

import contextlib
import pathlib
import time
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from typing import Any, NamedTuple

import pytest
from psycopg import sql

from outside_app import PASSWORD, ExampleApp, fixed_id, fixed_names, started

WHO = fixed_names()
NOTE = fixed_id("note", 1)
DRAFT = fixed_id("quote", 1)
EMPTY_GROUP = fixed_id("group", 2)

#: How long the requests get to reach the table. Only a fault takes this long.
PATIENCE = 60


class Asked(NamedTuple):
    person: str | None
    call: str
    body: Any = None
    headers: dict[str, str] | None = None


@contextlib.contextmanager
def writes_held(app: ExampleApp, table: str) -> Iterator[Callable[[], None]]:
    """Every write to *table* waits until the given function is called."""
    with app.another_connection() as holder:
        holder.execute(sql.SQL("LOCK TABLE {} IN EXCLUSIVE MODE").format(sql.Identifier(table)))
        yield holder.rollback


@contextlib.contextmanager
def commits_held(app: ExampleApp, table: str) -> Iterator[Callable[[], None]]:
    """Every transaction that updated *table* waits in its commit until the given function is called."""
    app.database.execute(
        "CREATE FUNCTION wait_in_the_commit() RETURNS trigger LANGUAGE plpgsql AS"
        " 'BEGIN PERFORM pg_advisory_xact_lock_shared(273); RETURN NULL; END'"
    )
    trigger = sql.SQL(
        "CREATE CONSTRAINT TRIGGER wait_in_the_commit AFTER UPDATE ON {}"
        " DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION wait_in_the_commit()"
    )
    try:
        app.database.execute(trigger.format(sql.Identifier(table)))
        with app.another_connection() as holder:
            holder.execute("SELECT pg_advisory_xact_lock(273)")
            yield holder.rollback
    finally:
        app.database.execute("DROP FUNCTION wait_in_the_commit() CASCADE")


def meet(
    app: ExampleApp,
    table: str,
    asked: list[Asked],
    *,
    instances: int = 2,
    waiting: int | None = None,
    held: Callable[[ExampleApp, str], contextlib.AbstractContextManager[Callable[[], None]]] = writes_held,
) -> list[int]:
    """Send *asked* so that they all wait for *table* at one moment; the status of each.

    They go to the instances by turns, and each instance must have had one. *waiting* is how many
    must have waited together: all of them, unless some are meant to be answered before.
    """
    address = app.new_address()
    reached: set[int] = set()
    needed = len(asked) if waiting is None else waiting

    def send(turn: int, one: Asked) -> int:
        method, path = one.call.split(" ")
        instance = turn % instances
        reached.add(app.ports[instance])
        return app.send(method, path, one.body, one.headers, person=one.person, address=address, instance=instance).status

    with ThreadPoolExecutor(len(asked)) as pool, held(app, table) as let_go:
        sent = [pool.submit(send, turn, one) for turn, one in enumerate(asked)]
        until = time.monotonic() + PATIENCE
        blocked = done = 0
        while blocked + done < len(asked) and time.monotonic() < until:
            time.sleep(0.01)
            blocked = _one(
                app,
                "SELECT count(*) FROM pg_stat_activity"
                " WHERE datname = current_database() AND wait_event_type = 'Lock'",
            )
            done = sum(future.done() for future in sent)
        let_go()
        statuses = [future.result() for future in sent]
    assert blocked >= needed, f"{blocked} of {len(asked)} requests waited together: {statuses}"
    assert len(reached) == instances, f"the requests went to {len(reached)} of {instances} instances"
    return statuses


def a_request_that_does_not_wait_is_no_meeting(app: ExampleApp) -> None:
    """What the other situations rely on: ``meet`` is red when the requests did not meet."""
    with pytest.raises(AssertionError, match="0 of 2 requests waited together"):
        meet(app, "note", [Asked("editor", "GET /api/v1/notes/")] * 2)


def _one(app: ExampleApp, query: str, *values: Any) -> Any:
    return app.database.execute(query, values).fetchone()[0]


def six_people_save_the_same_note(app: ExampleApp) -> None:
    people = ["editor", "editor2", "admin", "admin2", "member", "elsewhere"]
    saves = [Asked(who, f"PATCH /api/v1/notes/{NOTE}", {"version": 1, "title": f"By {who}"}) for who in people]
    assert sorted(meet(app, "note", saves)) == [200] + [409] * 5
    assert _one(app, "SELECT version FROM note WHERE id = %s", NOTE) == 2
    # The second starting event is about this note as well.
    assert _one(app, "SELECT count(*) FROM audit_event WHERE target_id = %s AND id::text NOT LIKE %s", NOTE, "00000016-%") == 1


def one_address_is_made_five_times(app: ExampleApp) -> None:
    person = {"email": "new@acme.test", "password": PASSWORD, "role": 10}
    assert sorted(meet(app, "identity_user", [Asked("admin", "POST /api/v1/users/", person)] * 5)) == [201] + [409] * 4
    assert _one(app, "SELECT count(*) FROM identity_user WHERE email = 'new@acme.test'") == 1


def one_repeat_key_comes_five_times(app: ExampleApp) -> None:
    """On one instance: the example app keeps its repeat keys in the process."""
    once = Asked("editor", "POST /api/v1/notes/", {"title": "Once"}, {"Idempotency-Key": f"key-{app.new_address()}"})
    statuses = meet(app, "note", [once] * 5, instances=1, waiting=1)
    assert statuses.count(201) == 1 and max(statuses) < 500, statuses
    assert _one(app, "SELECT count(*) FROM note WHERE title = 'Once'") == 1


def two_administrators_close_each_other(app: ExampleApp) -> None:
    """Held in the commit: just before it, each looks once more whether its caller's account is open."""
    asked = [
        Asked("admin", f"POST /api/v1/users/{WHO['admin2']}/deactivate"),
        Asked("admin2", f"POST /api/v1/users/{WHO['admin']}/deactivate"),
    ]
    statuses = meet(app, "identity_user", asked, held=commits_held)
    assert max(statuses) < 500, statuses
    assert _one(app, "SELECT count(*) FROM identity_user WHERE role = 30 AND is_active") == 1


def one_session_is_renewed_five_times(app: ExampleApp) -> None:
    """Every answer is good on purpose: two tabs that renew at once both stay signed in."""
    renew = Asked(None, "POST /api/v1/auth/refresh", None, {"Cookie": "terp_refresh=outside-session-open"})
    assert meet(app, "identity_refresh_token", [renew] * 5) == [200] * 5
    session = fixed_id("session", 1)
    assert _one(app, "SELECT count(*) FROM identity_refresh_token WHERE family_id = %s", session) == 6
    assert _one(app, "SELECT count(*) FROM identity_refresh_token WHERE revoked_at > '2026-02-01'") == 0


def a_draft_is_approved_and_archived(app: ExampleApp) -> None:
    asked = [
        Asked("editor2", f"PATCH /api/v1/quotes/{DRAFT}", {"version": 1, "status": "approved"}),
        Asked("editor", f"DELETE /api/v1/quotes/{DRAFT}"),
    ]
    statuses = meet(app, "sales_quote", asked)
    assert sum(status < 300 for status in statuses) == 1 and max(statuses) < 500, statuses
    approved_and_archived = "SELECT status <> 'draft' AND deleted_at IS NOT NULL FROM sales_quote WHERE id = %s"
    assert not _one(app, approved_and_archived, DRAFT)


def one_member_is_added_four_times(app: ExampleApp) -> None:
    add = Asked("admin", f"POST /api/v1/groups/{EMPTY_GROUP}/members", {"user_id": WHO["viewer"]})
    statuses = meet(app, "user_group_member", [add] * 4)
    assert statuses.count(201) >= 1 and max(statuses) < 500, statuses
    assert _one(app, "SELECT count(*) FROM user_group_member WHERE group_id = %s", EMPTY_GROUP) == 1


def a_group_goes_while_a_member_is_added(app: ExampleApp) -> None:
    asked = [
        Asked("admin", f"DELETE /api/v1/groups/{EMPTY_GROUP}"),
        Asked("admin2", f"POST /api/v1/groups/{EMPTY_GROUP}/members", {"user_id": WHO["viewer"]}),
    ]
    statuses = meet(app, "user_group_member", asked)
    assert max(statuses) < 500, statuses
    without_a_group = "SELECT count(*) FROM user_group_member WHERE group_id NOT IN (SELECT id FROM user_group)"
    assert _one(app, without_a_group) == 0


def the_database_closes_every_connection(app: ExampleApp) -> None:
    read = ("GET", "/api/v1/notes/")
    for instance in (0, 1):
        assert app.send(*read, person="editor", instance=instance).status == 200
    app.database.execute(
        "SELECT pg_terminate_backend(pid) FROM pg_stat_activity"
        " WHERE datname = current_database() AND pid <> pg_backend_pid()"
    )
    until = time.monotonic() + PATIENCE
    while _one(app, "SELECT count(*) FROM pg_stat_activity WHERE datname = current_database()") > 1:
        assert time.monotonic() < until, "the connections did not close"
        time.sleep(0.01)
    assert [app.send(*read, person="editor", instance=turn % 2).status for turn in range(10)] == [200] * 10


SITUATIONS = [
    a_request_that_does_not_wait_is_no_meeting,
    six_people_save_the_same_note,
    one_address_is_made_five_times,
    one_repeat_key_comes_five_times,
    two_administrators_close_each_other,
    one_session_is_renewed_five_times,
    a_draft_is_approved_and_archived,
    one_member_is_added_four_times,
    a_group_goes_while_a_member_is_added,
    the_database_closes_every_connection,
]


def test_requests_that_meet_keep_the_rules(
    terp_pg_url: str, tmp_path: pathlib.Path, subtests: pytest.Subtests
) -> None:
    """One test for all situations: they share the two instances, which take seconds to start."""
    with started(terp_pg_url, tmp_path, instances=2) as app:
        for situation in SITUATIONS:
            with subtests.test(msg=situation.__name__.replace("_", " ")):
                try:
                    situation(app)
                finally:
                    app.put_back()
