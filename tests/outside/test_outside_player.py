"""The player of the recorded cases, without an app and without a database."""

from __future__ import annotations

import json
import os
import pathlib
import runpy
import shlex
import subprocess
from datetime import UTC, datetime
from typing import Any

import pytest

import outside_app
import outside_player
from outside_app import Answer, fixed_id
from outside_player import (
    CASES,
    COMMAND,
    NOT_RECORDED,
    Book,
    Names,
    Player,
    differences,
    report,
    seconds_until_a_case_may_begin,
)
from test_recorded_answers import without_a_good_answer

BEGAN = datetime(2026, 12, 24, 14, 30, 5, 250_000, tzinfo=UTC)
ONE = "11111111-aaaa-4bbb-8ccc-222222222222"
TWO = "33333333-aaaa-4bbb-8ccc-444444444444"


def names(known: str = "", rows: dict[str, str] | None = None) -> Names:
    return Names(known, rows or {}, BEGAN)


# -- names for what differs per run ---------------------------------------------------------------


def test_the_same_id_has_the_same_name_everywhere_in_a_case() -> None:
    case = names()
    assert case.show({"id": ONE, "text": f"see {ONE} and {TWO}"}) == {"id": "<id 1>", "text": "see <id 1> and <id 2>"}
    assert case.show([TWO, {ONE: 1}]) == ["<id 2>", {"<id 1>": 1}]


def test_a_starting_row_has_the_name_of_its_row() -> None:
    assert names(known=ONE, rows={ONE: "<journal 1>"}).show([ONE, TWO]) == ["<journal 1>", "<id 1>"]


def test_a_value_that_was_there_before_the_case_stays() -> None:
    known = f'{{"id": "{ONE}", "updated_at": "2026-01-05T09:00:00+00:00"}}'
    assert names(known=known).show([ONE, "2026-01-05T09:00:00Z", "2026-01-05"]) == [
        ONE,
        "2026-01-05T09:00:00Z",
        "2026-01-05",
    ]
    assert names(known=known).show("2026-01-05 09:00:00+00:00") == "2026-01-05 09:00:00+00:00", "written with a space"


@pytest.mark.parametrize(
    ("text", "shown"),
    [
        ("until 2026-12-24T14:30:05.300000Z, no later", "until <now>, no later"),
        ("2026-12-24T14:30:06Z", "<now>"),
        ("2026-12-24 14:30:05+00:00", "<now>"),
        ("2026-12-24T15:30:05.9+01:00", "<now>"),
        ("2026-12-31T14:30:05.251+00:00", "<now+10080min>"),
        ("2026-12-24T14:20:05.260Z", "<now-10min>"),
        ("a=b; expires=Thu, 24 Dec 2026 15:30:05 GMT; Path=/", "a=b; expires=<now+60min>; Path=/"),
        ("2026-12-24", "<today>"),
        ("2026-12-22", "<today-2d>"),
    ],
)
def test_a_moment_is_named_by_its_distance_from_the_case(text: str, shown: str) -> None:
    assert names().show(text) == shown


def test_what_a_session_carries_is_a_secret_with_a_name() -> None:
    cookie = "Ab-_" * 16
    case = names()
    assert case.show(f"terp_refresh={cookie}; HttpOnly") == "terp_refresh=<secret 1>; HttpOnly"
    assert case.show(["$argon2id$v=19$m=1,t=1$c2FsdA$aGFzaA", cookie]) == ["<secret 2>", "<secret 1>"]
    rule = "sha256:" + "0123456789abcdef" * 4
    assert case.show(rule) == rule, "which revision of a rule judged a write is no secret"


def test_a_signed_token_has_one_name_because_the_same_second_gives_the_same_token() -> None:
    first, second = "eyJhbGciOiJ9.eyJzdWIiOiIxIn0.c2lnbmF0dXJl", "eyJhbGciOiJ9.eyJzdWIiOiIyIn0.c2lnbmF0dXJl"
    assert names().show([first, first, second]) == ["<signed token>"] * 3
    assert names(known=first).show(first) == first


def test_a_secret_of_the_starting_rows_that_comes_back_is_shown() -> None:
    hashed, digest = "$argon2id$v=19$m=1,t=1$VGhl$SaltT", "0123456789abcdef" * 4
    assert names(known=json.dumps([hashed, digest])).show({"a": hashed, "b": digest}) == {"a": hashed, "b": digest}


@pytest.mark.parametrize(
    ("now", "seconds"),
    [
        (datetime(2026, 12, 24, 12, 0, tzinfo=UTC), 0),
        (datetime(2026, 12, 24, 23, 59, 49, tzinfo=UTC), 0),
        (datetime(2026, 12, 24, 23, 59, 57, tzinfo=UTC), 3),
        (datetime(2026, 12, 25, 0, 0, tzinfo=UTC), 0),
    ],
)
def test_no_case_begins_just_before_midnight(now: datetime, seconds: float) -> None:
    assert seconds_until_a_case_may_begin(now) == seconds


# -- one case -------------------------------------------------------------------------------------


class SmallApp:
    """Stands for the running app: one table, and answers that are given beforehand."""

    def __init__(self, answers: list[Answer], after: dict[str, dict]) -> None:
        tenant = {"tenant_id": ONE}
        self.start = {
            "project": {fixed_id("project", 1): tenant, fixed_id("project", 3): {"tenant_id": TWO}},
            "note": {fixed_id("note", n): {"id": fixed_id("note", n), "title": "Old", "body": "s"} for n in (1, 2)},
        }
        self._after = self.start | {"note": after}
        self._answers = iter(answers)
        self.asked: list[tuple] = []
        self.put_back_times = 0

    def new_address(self) -> str:
        return "10.0.0.1"

    def send(self, method: str, path: str, body: Any, headers: dict, *, person: str | None, address: str) -> Answer:
        self.asked.append((method, path, body, headers, person, address))
        return next(self._answers)

    def rows(self) -> dict:
        return self._after

    def put_back(self) -> None:
        self.put_back_times += 1


def note(key: str, made: str | None = None, **more: Any) -> dict:
    return {"id": key, "title": "Old", "body": "s"} | more | ({"created_at": made} if made else {})


def test_a_step_can_use_what_an_earlier_answer_gave() -> None:
    first = Answer(200, [("set-cookie", 'c="abc"; Path=/')], {"id": 7, "items": [{"n": "x"}]}, True)
    app = SmallApp([first, Answer(204, [], "", False)], {})
    second = {
        "as": "editor",
        "call": "PUT /a/<note 1>/{1.items.0.n}",
        "body": {"n": "{1.id}", "who": ["<editor>"]},
        "headers": {"Cookie": "c={1.cookie.c}", "Key": "{key}"},
    }
    Player(app).play({"steps": [{"call": "GET /a"}, second]})
    assert app.asked[0][:2] == ("GET", "/a")
    body = {"n": 7, "who": [fixed_id("person", 3)]}
    headers = {"Cookie": "c=abc", "Key": "key-10.0.0.1"}
    assert app.asked[1] == ("PUT", f"/a/{fixed_id('note', 1)}/x", body, headers, "editor", "10.0.0.1")
    assert app.put_back_times == 1


@pytest.mark.parametrize("reference", ["{1.id}", "{1.cookie.c}", "{1.items.0.id}", "{1.code.id}"])
def test_a_case_stops_at_a_step_that_needs_what_an_earlier_answer_does_not_have(reference: str) -> None:
    """The answers so far are given, and the next case starts from the same rows."""
    app = SmallApp([Answer(404, [], {"code": "not_found", "items": []}, True)], {})
    steps = [{"call": "POST /a"}, {"call": "GET /a", "headers": {"Key": reference}}, {"call": "GET /b"}]
    got = _played(Player(app), steps)
    assert got == {
        "answers": [{"status": 404, "body": {"code": "not_found", "items": []}}],
        "stopped": f"a later step needs {reference}, which answer 1 does not have",
    }
    assert (len(app.asked), app.put_back_times) == (1, 1)


def _played(player: Player, steps: list[dict]) -> dict | str:
    try:
        return player.play({"steps": steps})
    except (LookupError, TypeError) as error:
        return repr(error)


def test_an_answer_shows_the_headers_that_are_not_on_every_answer() -> None:
    every = [("content-type", "application/json"), ("x-frame-options", "DENY"), ("x-request-id", TWO), ("date", "now")]
    other = [("x-frame-options", "DENY"), ("x-request-id", ONE), ("vary", "a"), ("vary", "b")]
    app = SmallApp([Answer(200, every, {}, True), Answer(429, other, "", False), Answer(500, other[1:2], {"r": ONE}, True)], {})
    player = Player(app)
    assert player.every_answer({"call": "GET /me"}) == {
        "content-type": "application/json",
        "x-frame-options": "DENY",
        "x-request-id": "<request>",
    }
    assert player.play({"steps": [{"call": "GET /a"}, {"call": "GET /b"}]})["answers"] == [
        {"status": 429, "headers": {"vary": "a, b"}},
        {
            "status": 500,
            "headers": {"content-type": "missing", "x-frame-options": "missing"},
            "body": {"r": "<request 2>"},
        },
    ]


def test_the_rows_say_what_is_new_changed_and_gone() -> None:
    """New rows come in the order they were made; an id that nothing else mentions is left out."""
    after = {
        ONE: note(ONE, "2026-02-01T10:00:02+00:00", body=None),
        TWO: note(TWO, "2026-02-01T10:00:01+00:00", title=f"after {ONE}"),
        fixed_id("note", 2): note(fixed_id("note", 2), title="New"),
    }
    app = SmallApp([Answer(204, [], "", False)], after)
    app.start["project"][fixed_id("project", 1)]["tenant_id"] = fixed_id("group", 9)
    app.start["project"][fixed_id("project", 3)]["tenant_id"] = fixed_id("group", 8)
    rows = Player(app).play({"steps": [{"call": "GET /a"}]})["rows"]["note"]
    assert [list(line) for line in rows] == [["new"], ["new"], ["gone"], ["changed", "title"]]
    assert rows[0]["new"]["title"] == "after <id 1>" and "id" not in rows[0]["new"]
    assert rows[1]["new"]["id"] == "<id 1>" and "body" not in rows[1]["new"]
    assert rows[2:] == [{"gone": "<note 1>"}, {"changed": "<note 2>", "title": ["Old", "New"]}]


def test_a_case_waits_for_midnight_to_pass(monkeypatch: pytest.MonkeyPatch) -> None:
    waited: list[float] = []
    monkeypatch.setattr(outside_player, "seconds_until_a_case_may_begin", lambda now: 3.0)
    monkeypatch.setattr(outside_player.time, "sleep", waited.append)
    Player(SmallApp([Answer(204, [], "", False)], {})).play({"steps": [{"call": "GET /a"}]})
    assert waited == [3.0]


# -- kinds of difference --------------------------------------------------------------------------


def kinds(want: Any, got: Any) -> list[str]:
    return [getattr(difference, "kind", "without a kind") for difference in differences(want, got)]


@pytest.mark.parametrize(
    ("want", "got", "expected"),
    [
        ({"a": 1}, {"a": 1, "b": 2}, ["b is new: 2"]),
        ({"a": 1}, {"a": 1, "b": {"c": 2}}, ['b is new: {"c": 2}']),
        ({"a": 1, "b": {"c": 2}}, {"a": 1, "b": {}}, ["b.c is gone: 2"]),
        ({"a": "x"}, {"a": "y"}, ['a "x" became "y"']),
        ({"a": 1}, {"a": True}, ["a 1 became true"]),
        ({"a": 1}, {"a": "1"}, ['a 1 became "1"']),
        ({"a": None}, {"a": {}}, ["a null became {}"]),
        ({"a": [{"b": 1}, {"b": 2}]}, {"a": [{"b": 1}, {"b": 2}]}, []),
    ],
)
def test_a_difference_says_what_is_the_matter(want: Any, got: Any, expected: list[str]) -> None:
    assert kinds(want, got) == expected


@pytest.mark.parametrize(
    ("want", "got", "expected"),
    [
        ([1], [1, 2], ["[] is new: 2"]),
        ([1, 2, 3], [1, 3], ["[] is gone: 2"]),
        ([], [1, 1], ["[] is new: 1"] * 2),
        ([1, 2], [7, 2, True], ["[] 1 became 7", "[] is new: true"]),
        # The entry that has the most in common stays, not the one at the same place.
        ([{"id": 1, "n": 1}], [{"id": 2, "n": 1}, {"id": 1, "n": 1}], ['[] is new: {"id": 2, "n": 1}']),
        ([{"id": 1}], [{"id": 1, "more": 2}, {"id": 1}], ['[] is new: {"id": 1, "more": 2}']),
        (
            [{"id": 1, "role": 10}, {"id": 2, "role": 10}],
            [{"id": 1, "role": 30, "hash": "x"}, {"id": 2, "role": 10}, {"id": 3, "role": 10}],
            ["[].role 10 became 30", '[].hash is new: "x"', '[] is new: {"id": 3, "role": 10}'],
        ),
        ([{"new": {"a": 1, "b": 2}}], [{"gone": 1}, {"new": {"a": 1, "b": 3}}], ['[] is new: {"gone": 1}', "[].new.b 2 became 3"]),
    ],
)
def test_an_entry_more_or_less_is_named_and_the_others_are_compared_one_by_one(want: list, got: list, expected: list[str]) -> None:
    assert sorted(kinds(want, got)) == sorted(expected)


def test_a_kind_is_the_same_for_every_entry_of_a_list() -> None:
    want = {"items": [{"n": 1}, {"n": 1}]}
    assert kinds(want, {"items": [{"n": 2}, {"n": 2}]}) == ["items[].n 1 became 2"] * 2


# -- the files ------------------------------------------------------------------------------------


class Recited:
    """Stands for the app: the answers are given, by the name of the case."""

    def __init__(self, answers: dict[str, dict], headers: dict | None = None) -> None:
        self.answers = answers
        self.headers = headers or {"x-frame-options": "DENY"}

    def play(self, case: dict) -> dict:
        return json.loads(json.dumps(self.answers[case["name"]]))

    def every_answer(self, asked: dict) -> dict:
        return dict(self.headers)


def refused(detail: str, status: int = 404, **more: Any) -> dict:
    return {"answers": [{"status": status, "body": {"code": "x", "detail": detail, **more}}], "rows": {}}


def recorded(name: str, got: dict) -> dict:
    step = {"as": "editor", "call": "GET /api/v1/notes/1", "answer": got["answers"][0]}
    return {"name": name, "steps": [step], "rows": got["rows"]}


@pytest.fixture
def folder(tmp_path: pathlib.Path) -> pathlib.Path:
    """Two recorded files with three cases, as the book writes them, and one case without an answer."""
    every = {"asked": {"as": "viewer", "call": "GET /api/v1/me/"}, "headers": {"x-frame-options": "DENY"}}
    first = {"cases": [recorded("one", refused("Not here.")), recorded("two", refused("Not yours.", 403))]}
    new = {"name": "new", "steps": [{"as": "editor", "call": "GET /api/v1/notes/2"}]}
    for name, content in {
        "every-answer.json": every,
        "a.json": first,
        "b.json": {"cases": [recorded("three", refused("Not here.")), new]},
    }.items():
        (tmp_path / name).write_text(Book.text_of(name, content), encoding="utf-8")
    return tmp_path


def texts(folder: pathlib.Path) -> dict[str, list[str]]:
    return {path.name: path.read_text(encoding="utf-8").splitlines() for path in folder.glob("*.json")}


AS_RECORDED = {
    "one": refused("Not here."),
    "two": refused("Not yours.", 403),
    "three": refused("Not here."),
    "new": refused("Not there."),
}
CHANGED = AS_RECORDED | {
    "one": refused("Gone.", hint="look elsewhere"),
    "two": refused("Never.", 403),
    "three": refused("Gone."),
}
SENTENCE = 'answers[].body.detail "Not here." became "Gone."'


def test_a_kind_is_reported_once_with_its_cases_and_its_command(folder: pathlib.Path) -> None:
    for path in folder.glob("*.json"):
        os.utime(path, ns=(0, 0))
    found = Book(folder).compare(Recited(CHANGED))
    assert found == {
        SENTENCE: ["a: one", "b: three"],
        'answers[].body.hint is new: "look elsewhere"': ["a: one"],
        'answers[].body.detail "Not yours." became "Never."': ["a: two"],
        NOT_RECORDED: ["b: new"],
    }
    text = report(found)
    assert text.count("Gone.") == 2, "the kind and its command"
    assert "in 2 case(s): a: one; b: three" in text
    assert f"{COMMAND} --accept {shlex.quote(SENTENCE)}" in text
    assert f"{COMMAND} --record" in text
    assert {path.stat().st_mtime_ns for path in folder.glob("*.json")} == {0}, "a comparison writes nothing"


def test_a_long_list_of_cases_is_shown_by_three_names() -> None:
    assert "in 4 case(s): a; b; c, ..." in report({"x is new": ["a", "b", "c", "d"]})


def test_accept_takes_one_kind_and_changes_no_other_line(folder: pathlib.Path) -> None:
    before = texts(folder)
    Book(folder).compare(Recited(CHANGED), accept=SENTENCE)
    after = texts(folder)
    changed = [
        (old, new) for name in before for old, new in zip(before[name], after[name], strict=True) if old != new
    ]
    assert changed == [(old, old.replace("Not here.", "Gone.")) for old, _ in changed]
    assert len(changed) == 2
    assert SENTENCE not in Book(folder).compare(Recited(CHANGED))


def test_accept_puts_a_new_field_where_the_answer_has_it_and_takes_a_gone_one_away(folder: pathlib.Path) -> None:
    got = {"answers": [{"status": 404, "body": {"code": "x", "hint": "h", "detail": "Not here."}}], "rows": {}}
    player, kind = Recited(AS_RECORDED | {"one": got}), 'answers[].body.hint is new: "h"'
    assert kind in Book(folder).compare(player)
    Book(folder).compare(player, accept=kind)
    assert '"body": {"code": "x", "hint": "h", "detail": "Not here."}' in "\n".join(texts(folder)["a.json"])
    Book(folder).compare(Recited(AS_RECORDED), accept='answers[].body.hint is gone: "h"')
    assert "hint" not in "\n".join(texts(folder)["a.json"])


def with_headers(got: dict, **headers: str) -> dict:
    return got | {"answers": [{"status": answer["status"], "headers": headers, "body": answer["body"]} for answer in got["answers"]]}


def with_rows(got: dict, table: str, *rows: dict) -> dict:
    return got | {"rows": got["rows"] | {table: [{"new": row} for row in rows]}}


ONE_ROW = {"action": "read", "target_type": "Note"}
MEANT_ROW, OTHER_ROW = {"action": "seen", "target_type": "Project"}, {"action": "seen", "target_type": "Journal"}


@pytest.mark.parametrize(
    ("was", "now", "meant", "other"),
    [
        (
            AS_RECORDED,
            {"one": with_headers(refused("Not here."), link="</a>"), "two": with_headers(refused("Not yours.", 403), vary="b")},
            'answers[].headers.link is new: "</a>"',
            'answers[].headers.vary is new: "b"',
        ),
        (
            AS_RECORDED,
            {"one": with_headers(refused("Not here."), link="</a>", vary="b")},
            'answers[].headers.link is new: "</a>"',
            'answers[].headers.vary is new: "b"',
        ),
        (
            AS_RECORDED | {"one": with_headers(refused("Not here."), link="</a>", vary="b")},
            {"one": refused("Not here.")},
            'answers[].headers.link is gone: "</a>"',
            'answers[].headers.vary is gone: "b"',
        ),
        (
            AS_RECORDED | {name: with_rows(refused("Not here."), "audit_event", ONE_ROW) for name in ("one", "three")},
            {
                "one": with_rows(refused("Not here."), "audit_event", ONE_ROW, MEANT_ROW),
                "three": with_rows(refused("Not here."), "audit_event", OTHER_ROW, ONE_ROW),
            },
            f'rows.audit_event[] is new: {json.dumps({"new": MEANT_ROW})}',
            f'rows.audit_event[] is new: {json.dumps({"new": OTHER_ROW})}',
        ),
        (
            AS_RECORDED,
            {"one": with_rows(refused("Not here."), "audit_event", MEANT_ROW, OTHER_ROW)},
            f'rows.audit_event[] is new: {json.dumps({"new": MEANT_ROW})}',
            f'rows.audit_event[] is new: {json.dumps({"new": OTHER_ROW})}',
        ),
        (
            AS_RECORDED | {"one": with_rows(refused("Not here."), "audit_event", MEANT_ROW, OTHER_ROW)},
            {"one": refused("Not here.")},
            f'rows.audit_event[] is gone: {json.dumps({"new": MEANT_ROW})}',
            f'rows.audit_event[] is gone: {json.dumps({"new": OTHER_ROW})}',
        ),
    ],
    ids=["headers of two cases", "headers of one answer", "headers gone", "rows of two cases", "rows of a new table", "rows gone"],
)
def test_a_meant_difference_and_another_beside_it_are_two_kinds(
    folder: pathlib.Path, was: dict, now: dict, meant: str, other: str
) -> None:
    """The kind names the header or the row. Taking the one leaves the other as it was."""
    content = {"cases": [recorded("one", was["one"]), recorded("two", was["two"])]}
    (folder / "a.json").write_text(Book.text_of("a.json", content), encoding="utf-8")
    content = {"cases": [recorded("three", was["three"])]}
    (folder / "b.json").write_text(Book.text_of("b.json", content), encoding="utf-8")
    player = Recited(was | now)
    assert sorted(Book(folder).compare(player)) == sorted([meant, other])
    Book(folder).compare(player, accept=meant)
    assert list(Book(folder).compare(player)) == [other]
    Book(folder).compare(player, accept=other)
    assert Book(folder).compare(player) == {}
    assert {name: case["rows"] for name, case in Book(folder).cases()} == {
        f"{file}: {name}": (was | now)[name]["rows"] for file, name in (("a", "one"), ("a", "two"), ("b", "three"))
    }
    written = "\n".join(line for lines in texts(folder).values() for line in lines)
    assert "[]" not in written and '"headers": {}' not in written, "what an answer does not have is not written"


def test_an_answer_that_a_later_step_needs_can_still_be_taken(tmp_path: pathlib.Path) -> None:
    """The case is red with its name, and its other answers and its rows stay as they were."""
    steps = [
        {"call": "POST /a", "answer": {"status": 201, "body": {"id": "x"}}},
        {"call": "GET /a/{1.id}", "answer": {"status": 200, "body": {"id": "x"}}},
    ]
    rows = {"note": [{"gone": "<note 1>"}]}
    case, new = {"name": "one", "steps": steps, "rows": rows}, {"name": "new", "steps": [{"call": "POST /a"}, {"call": "GET /{1.id}"}]}
    every = {"asked": {"call": "GET /me"}, "headers": {"vary": "a"}}
    for name, content in {"every-answer.json": every, "a.json": {"cases": [case, new]}}.items():
        (tmp_path / name).write_text(Book.text_of(name, content), encoding="utf-8")

    def compare(**options: Any) -> dict | str:
        refusal = Answer(409, [("vary", "a")], {"id": 1}, True)._replace(body={"code": "x"})
        app = SmallApp([Answer(200, [("vary", "a")], {}, True), refusal, refusal], {})
        try:
            return Book(tmp_path).compare(Player(app), **options)
        except LookupError as error:
            return repr(error)

    stopped = "a later step needs {1.id}, which answer 1 does not have"
    status, field, other = "answers[].status 201 became 409", 'answers[].body.code is new: "x"', 'answers[].body.id is gone: "x"'
    found = compare()
    assert found == {status: ["a: one"], field: ["a: one"], other: ["a: one"], stopped: ["a: one"], NOT_RECORDED: ["a: new"]}
    line = next(lines for lines in report(found).split("\n\n") if stopped in lines)
    assert "a: one" in line and "--accept" not in line and "by hand" in line
    compare(accept=status)
    steps[0]["answer"]["status"] = 409
    assert json.loads((tmp_path / "a.json").read_text(encoding="utf-8")) == {"cases": [case, new]}
    assert compare(record=True) == {field: ["a: one"], other: ["a: one"], stopped: ["a: one", "a: new"]}
    assert json.loads((tmp_path / "a.json").read_text(encoding="utf-8")) == {"cases": [case, new]}


def test_a_case_that_shows_a_kind_twice_is_counted_once(folder: pathlib.Path) -> None:
    got = refused("Not here.")
    case = {"name": "one", "steps": [recorded("one", got)["steps"][0]] * 2, "rows": {}}
    (folder / "a.json").write_text(Book.text_of("a.json", {"cases": [case]}), encoding="utf-8")
    twice = {"answers": refused("Gone.")["answers"] * 2, "rows": {}}
    assert Book(folder).compare(Recited(AS_RECORDED | {"one": twice})).get(SENTENCE) == ["a: one"]


def test_accept_refuses_a_kind_that_no_case_shows(folder: pathlib.Path) -> None:
    before = texts(folder)
    for kind in ("answers[].status 1 became 2", NOT_RECORDED):
        with pytest.raises(ValueError, match="no case shows"):
            Book(folder).compare(Recited(CHANGED), accept=kind)
    assert texts(folder) == before


def test_a_header_of_every_answer_is_one_difference_and_one_line(folder: pathlib.Path) -> None:
    before = texts(folder)
    player = Recited(AS_RECORDED, {"x-frame-options": "SAMEORIGIN"})
    kind = 'every-answer.headers.x-frame-options "DENY" became "SAMEORIGIN"'
    assert [found for found in Book(folder).compare(player) if found != NOT_RECORDED] == [kind]
    Book(folder).compare(player, accept=kind)
    after = texts(folder)
    assert [name for name in before if before[name] != after[name]] == ["every-answer.json"]
    assert sum(old != new for old, new in zip(before["every-answer.json"], after["every-answer.json"], strict=True)) == 1


def test_record_fills_only_a_case_without_an_answer(folder: pathlib.Path) -> None:
    before = texts(folder)
    Book(folder).compare(Recited(CHANGED), record=True)
    after = texts(folder)
    assert (before["a.json"], before["every-answer.json"]) == (after["a.json"], after["every-answer.json"])
    old, new = (json.loads("\n".join(lines["b.json"]))["cases"] for lines in (before, after))
    assert new[0] == old[0]
    assert new[1]["steps"][0].get("answer") == CHANGED["new"]["answers"][0]
    assert NOT_RECORDED not in Book(folder).compare(Recited(CHANGED))


def test_record_writes_down_the_headers_of_every_answer(folder: pathlib.Path) -> None:
    before = texts(folder)["every-answer.json"]
    asked = {"asked": json.loads("\n".join(before))["asked"]}
    (folder / "every-answer.json").write_text(Book.text_of("every-answer.json", asked), encoding="utf-8")
    assert Book(folder).compare(Recited(AS_RECORDED)) == {NOT_RECORDED: ["every-answer", "b: new"]}
    assert Book(folder).compare(Recited(AS_RECORDED), record=True) == {}
    assert texts(folder)["every-answer.json"] == before


def test_a_case_with_half_its_answers_is_red_and_record_leaves_it_alone(folder: pathlib.Path) -> None:
    content = json.loads("\n".join(texts(folder)["a.json"]))
    content["cases"][0]["steps"].append({"as": "admin", "call": "GET /api/v1/notes/1"})
    (folder / "a.json").write_text(Book.text_of("a.json", content), encoding="utf-8")
    before = texts(folder)["a.json"]
    found = Book(folder).compare(Recited(AS_RECORDED), record=True)
    assert found == {"a case with an answer to only some of its steps": ["a: one"]}
    assert "--" not in report(found), "neither command writes it"
    assert texts(folder)["a.json"] == before


def test_a_file_that_was_read_is_written_as_it_was() -> None:
    files = sorted(CASES.glob("*.json"))
    assert files
    for path in files:
        text = path.read_text(encoding="utf-8")
        assert Book.text_of(path.name, json.loads(text)) == text, path.name


def test_a_line_holds_one_thing_that_holds_nothing_further() -> None:
    assert Book.text_of("a.json", {"items": [{"id": 1, "tags": []}, {"id": 2, "tags": ["x"]}], "total": 2}) == (
        '{\n  "items": [\n    {"id": 1, "tags": []},\n    {\n      "id": 2,\n      "tags": ["x"]\n    }\n  ],\n  "total": 2\n}\n'
    )


# -- the app --------------------------------------------------------------------------------------


def test_the_settings_of_the_machine_do_not_reach_the_app(tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Neither what the environment of the run says, nor a ``.env`` beside the example app."""
    seen: list[dict[str, Any]] = []

    def run(command: list[str], **options: Any) -> subprocess.CompletedProcess[str]:
        seen.append(options)
        return subprocess.CompletedProcess(command, 0, "", "")

    def serve(command: list[str], **options: Any) -> None:
        seen.append(options)
        raise ChildProcessError("far enough")

    monkeypatch.setattr(outside_app.subprocess, "run", run)
    monkeypatch.setattr(outside_app.subprocess, "Popen", serve)
    for name in ("PAGINATION_DEFAULT_LIMIT", "TERP_EDGE_HOPS", "DATABASE_POOL", "COVERAGE_PROCESS_START", "WEB_CONCURRENCY"):
        monkeypatch.setenv(name, "2")
    with pytest.raises(ChildProcessError):
        outside_app.started("postgresql+psycopg://example.invalid/x", tmp_path).__enter__()
    own = {"DATABASE_URL", "ENVIRONMENT", "SECRET_KEY", "BACKEND_CORS_ORIGINS", "TERP_EDGE_HOPS", "FILES_STORAGE_ROOT", "PYTHONPATH"}
    machine = {"PATH", "HOME", "LANG", "TMPDIR", "LD_LIBRARY_PATH"}
    assert [options["env"]["ENVIRONMENT"] for options in seen] == ["local", "production"]
    for options in seen:
        assert own <= set(options["env"]) and set(options["env"]) - own <= machine
        assert (options["env"]["TERP_EDGE_HOPS"], options["env"]["PATH"]) == ("1", os.environ["PATH"])
        assert options["cwd"] == tmp_path, "settings are read from a .env in the working folder too"


# -- the command ----------------------------------------------------------------------------------


def test_the_command_takes_one_kind_at_a_time(capsys: pytest.CaptureFixture[str]) -> None:
    options = runpy.run_path(str(CASES.parent / "__main__.py"), run_name="outside_main")["options"]
    assert options(["--accept", "a is new"]).accept == ["a is new"]
    assert options(["--record"]).record is True
    for arguments in (["--accept", "a is new", "--accept", "b is new"], ["--record", "--accept", "a is new"], []):
        with pytest.raises(SystemExit) as ended:
            options(arguments)
        assert ended.value.code == 2, arguments
    assert "one kind of difference at a time" in capsys.readouterr().err


def test_an_operation_that_only_refuses_has_no_good_answer() -> None:
    def case(call: str, status: int) -> dict:
        return {"steps": [{"call": call, "answer": {"status": status}}]}

    operations = ["GET /api/v1/users/", "GET /api/v1/users/{user_id}", "POST /api/v1/users/{user_id}/deactivate"]
    cases = [
        case("GET /api/v1/users/?limit=3", 200),
        case("POST /api/v1/users/<editor>/deactivate", 200),
        case("GET /api/v1/users/<editor>", 403),
        {"steps": [{"call": "GET /api/v1/users/<viewer>"}]},
    ]
    assert without_a_good_answer(operations, cases) == ["GET /api/v1/users/{user_id}"]
    assert without_a_good_answer(operations, []) == operations
