"""Plays the recorded cases: what an app answers, how that differs, and writing it down.

``Player`` sends the steps of a case to a running app and gives the whole answer to each, with the
rows that changed. ``Names`` puts a name in the place of every value that is another one in each
run. ``Book`` compares with what the files hold and writes: a case without an answer
(``record``), or one kind of difference (``accept``).
"""

from __future__ import annotations

import email.utils
import json
import pathlib
import re
import shlex
import time
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from typing import Any, Protocol

from outside_app import KINDS, Answer, ExampleApp, fixed_id, fixed_names

CASES = pathlib.Path(__file__).with_name("cases")

#: What every answer carries stands once, in this file.
EVERY_ANSWER = "every-answer.json"

COMMAND = "uv run python tests/outside"

NOT_RECORDED = "a case without an answer"

_UUID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")
#: Signed again within one second it is the same text, and a second later another one. So it has one
#: name, without a number: whether two are the same says nothing.
_SIGNED_TOKEN = re.compile(r"eyJ[\w-]+\.[\w-]+\.[\w-]+")
_SECRET = re.compile(
    r"\$argon2[\w$=,+/]+"  # a hashed password
    r"|(?<![\w-])(?<!sha256:)(?:[0-9a-f]{64}|[0-9a-f]{32}|[\w-]{43}|[\w-]{64})(?![\w-])"  # a digest or a random text, not the revision of a rule
)
_MOMENT = re.compile(r"\d{4}-\d\d-\d\d[T ]\d\d:\d\d:\d\d(?:\.\d+)?(?:Z|[+-]\d\d:\d\d)?")
_COOKIE_MOMENT = re.compile(r"\w{3}, \d\d[ -]\w{3}[ -]\d{4} \d\d:\d\d:\d\d GMT")
_DAY = re.compile(r"(?<![\w-])\d{4}-\d\d-\d\d(?![\w-])")

_REFERENCE = re.compile(r"\{(\d+)\.([\w.]+)\}")
_ROW_NAME = re.compile(rf"<({'|'.join(KINDS)}) (\d+)>")

#: Another value on every answer, or one that says nothing of the app.
_NOT_SHOWN = {"date", "server", "content-length", "x-ratelimit-remaining", "x-ratelimit-reset"}

#: A case begins at least this long before midnight UTC, or after it: it would ask for "today" on
#: another day than the one it wrote on.
_ROOM_BEFORE_MIDNIGHT = timedelta(seconds=10)


def seconds_until_a_case_may_begin(now: datetime) -> float:
    """0, or the seconds until midnight UTC when a case that begins now could span it."""
    midnight = (now + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
    left = midnight - now
    return left.total_seconds() if left <= _ROOM_BEFORE_MIDNIGHT else 0.0


class Names:
    """The names one case gives to the values that are other ones in the next run.

    A value that is part of *known*, the text of everything that was there before the case, is
    shown as it is: a secret that comes back in an answer must be seen, not replaced.
    """

    def __init__(self, known: str, rows: dict[str, str], began: datetime) -> None:
        self._known = known
        self._known_moments = {_to_the_second(moment) for moment in _MOMENT.findall(known)}
        self._rows = rows
        self._began = began
        self._given: dict[str, str] = {}

    def give(self, value: str, name: str) -> None:
        self._given[value] = name

    def has(self, value: str) -> bool:
        return value in self._given

    def show(self, value: Any) -> Any:
        """*value* with a name for every text in it that differs per run."""
        if isinstance(value, dict):
            return {self._text(key): self.show(inside) for key, inside in value.items()}
        if isinstance(value, list):
            return [self.show(inside) for inside in value]
        return self._text(value) if isinstance(value, str) else value

    def _text(self, text: str) -> str:
        text = _MOMENT.sub(self._moment, text)
        text = _COOKIE_MOMENT.sub(self._cookie_moment, text)
        text = _DAY.sub(self._day, text)
        text = _SIGNED_TOKEN.sub(lambda found: found[0] if found[0] in self._known else "<signed token>", text)
        text = _SECRET.sub(lambda found: self._name("secret", found[0]), text)
        return _UUID.sub(lambda found: self._name("id", found[0]), text)

    def _name(self, kind: str, value: str) -> str:
        if value in self._given:
            return self._given[value]
        if value in self._rows:
            return self._rows[value]
        if value in self._known:
            return value
        number = 1 + sum(name.startswith(f"<{kind} ") for name in self._given.values())
        self._given[value] = f"<{kind} {number}>"
        return self._given[value]

    def _moment(self, found: re.Match[str]) -> str:
        if _to_the_second(found[0]) in self._known_moments:
            return found[0]
        moment = datetime.fromisoformat(found[0])
        return self._distance(moment if moment.tzinfo else moment.replace(tzinfo=UTC))

    def _cookie_moment(self, found: re.Match[str]) -> str:
        return self._distance(email.utils.parsedate_to_datetime(found[0].replace("-", " ")))

    def _distance(self, moment: datetime) -> str:
        # Whole minutes since the case began, rounded down: a moment is taken after the beginning,
        # so an hour from then is one hour and the time the case took. The second more is for a
        # moment that was cut to whole seconds.
        minutes = (moment - self._began + timedelta(seconds=1)) // timedelta(minutes=1)
        return f"<now{minutes:+d}min>" if minutes else "<now>"

    def _day(self, found: re.Match[str]) -> str:
        if found[0] in self._known:
            return found[0]
        days = (datetime.fromisoformat(found[0]).date() - self._began.date()).days
        return f"<today{days:+d}d>" if days else "<today>"


def _to_the_second(moment: str) -> str:
    """The part of a moment that an answer and the database write alike, but for the ``T``."""
    return moment[:19].replace("T", " ")


class Player:
    """Plays cases on a running app; every case starts from the same rows."""

    def __init__(self, app: ExampleApp) -> None:
        self._app = app
        self._ids = fixed_names()
        self._names = {key: f"<{person}>" for person, key in self._ids.items()}
        for kind in KINDS:
            self._names |= {fixed_id(kind, n): f"<{kind} {n}>" for n in range(1, 100) if kind != "person"}
        for number, organisation in ((1, "acme"), (3, "globex")):
            tenant = app.start["project"][fixed_id("project", number)]["tenant_id"]
            self._names[tenant] = f"<tenant {organisation}>"
        self._start = json.dumps(app.start, ensure_ascii=False)
        self._every: dict[str, Any] = {}

    def every_answer(self, asked: dict) -> dict:
        """The headers of a plain answer: what the cases do not repeat."""
        self._every = {}
        headers = self.play({"steps": [asked]})["answers"][0]["headers"]
        self._every = headers
        return headers

    def play(self, case: dict) -> dict:
        """The answer to every step of *case*, and the rows that are not what they were."""
        time.sleep(seconds_until_a_case_may_begin(datetime.now(UTC)))
        asked = [{key: value for key, value in step.items() if key != "answer"} for step in case["steps"]]
        names = Names(self._start + json.dumps(asked, ensure_ascii=False), self._names, datetime.now(UTC))
        address = self._app.new_address()
        taken: list[Any] = []
        answers = []
        for step in asked:
            method, path = step["call"].split(" ", 1)
            for _ in range(step.get("times", 1)):
                answer = self._app.send(
                    method,
                    self._fill(path, taken, address),
                    self._fill(step.get("body"), taken, address),
                    self._fill(step.get("headers", {}), taken, address),
                    person=step.get("as"),
                    address=address,
                )
            taken.append(_to_take_from(answer))
            answers.append(self._shown(answer, names, len(answers) + 1))
        rows = self._changes(names, answers)
        self._app.put_back()
        return {"answers": answers, "rows": rows}

    def _fill(self, value: Any, taken: list[Any], address: str) -> Any:
        """*value* with the ids of the rows it names, and what earlier answers gave."""
        if isinstance(value, dict):
            return {key: self._fill(inside, taken, address) for key, inside in value.items()}
        if isinstance(value, list):
            return [self._fill(inside, taken, address) for inside in value]
        if not isinstance(value, str):
            return value

        def look_up(found: re.Match[str]) -> Any:
            spot = taken[int(found[1]) - 1]
            for part in found[2].split("."):
                spot = spot[int(part)] if isinstance(spot, list) else spot[part]
            return spot

        whole = _REFERENCE.fullmatch(value)
        if whole:
            return look_up(whole)
        value = _REFERENCE.sub(lambda found: str(look_up(found)), value)
        value = _ROW_NAME.sub(lambda found: fixed_id(found[1], int(found[2])), value)
        for person, key in self._ids.items():
            value = value.replace(f"<{person}>", key)
        return value.replace("{key}", f"key-{address}")

    def _shown(self, answer: Answer, names: Names, number: int) -> dict:
        """What a case holds of *answer*: a header only where it is not the one on every answer."""
        request = dict(answer.headers).get("x-request-id", "")
        names.give(request, f"<request {number}>")
        headers: dict[str, Any] = {}
        for name, value in answer.headers:
            if name in _NOT_SHOWN:
                continue
            shown = names.show(value)
            if name == "x-request-id" and value == request:
                shown = "<request>"
            if name == "retry-after":
                shown = "<seconds>"
            headers[name] = f"{headers[name]}, {shown}" if name in headers else shown
        missing = {name: "missing" for name in self._every if name not in headers}
        if not answer.has_body:
            missing.pop("content-type", None)
        headers = {name: value for name, value in headers.items() if self._every.get(name) != value} | missing
        shown_answer: dict[str, Any] = {"status": answer.status}
        if headers:
            shown_answer["headers"] = headers
        if answer.has_body:
            shown_answer["body"] = names.show(answer.body)
        return shown_answer

    def _changes(self, names: Names, answers: list[dict]) -> dict:
        """Every row that is new, changed or gone, by its table."""
        now = self._app.rows()
        changes: dict[str, list[dict]] = {}
        for table, was in self._app.start.items():
            rows = now[table]
            # In the order in which they were made. Their ids are random: not a thing to sort by.
            new = sorted((row for key, row in rows.items() if key not in was), key=_made)
            lines = [{"new": {name: value for name, value in row.items() if value is not None}} for row in new]
            for key in sorted(was):
                if key not in rows:
                    lines.append({"gone": key})
                elif rows[key] != was[key]:
                    changed = {name: [was[key][name], value] for name, value in rows[key].items() if was[key][name] != value}
                    lines.append({"changed": key, **changed})
            if lines:
                changes[table] = lines
        text = json.dumps(changes)
        for line in (line for lines in changes.values() for line in lines if "new" in line):
            # An id that nothing else mentions tells nothing, and it would move the numbers of the others.
            key = line["new"]["id"]
            if not names.has(key) and text.count(key) == 1:
                del line["new"]["id"]
        return names.show(changes)


def _made(row: dict) -> tuple[str, str]:
    return row["created_at"], _UUID.sub("", json.dumps(row))


def _to_take_from(answer: Answer) -> Any:
    """What a later step may refer to: the fields of the body, and the cookies under ``cookie``."""
    cookies = {}
    for name, value in answer.headers:
        if name == "set-cookie":
            cookie, _, rest = value.partition("=")
            cookies[cookie] = rest.split(";")[0].strip('"')
    return {**(answer.body if isinstance(answer.body, dict) else {}), "cookie": cookies}


# -- what differs ---------------------------------------------------------------------------------


def differences(want: Any, got: Any, where: tuple = ()) -> Iterator[tuple[tuple, str]]:
    """Each place where *got* is not *want*, with what is the matter there."""
    if isinstance(want, dict) and isinstance(got, dict):
        for key in [*want, *(key for key in got if key not in want)]:
            if key not in got:
                yield (*where, key), "is gone"
            elif key not in want:
                yield (*where, key), "is new"
            else:
                yield from differences(want[key], got[key], (*where, key))
    elif isinstance(want, list) and isinstance(got, list):
        if len(want) == len(got):
            for number, (one, other) in enumerate(zip(want, got, strict=True)):
                yield from differences(one, other, (*where, number))
        else:
            shorter, longer = sorted((want, got), key=len)
            others = "" if _is_part_of(shorter, longer) else ", and those that stay differ"
            yield where, f"{len(want)} entries became {len(got)}{others}"
    elif type(want) is not type(got) or want != got:
        yield where, f"{json.dumps(want, ensure_ascii=False)} became {json.dumps(got, ensure_ascii=False)}"


def _is_part_of(shorter: list, longer: list) -> bool:
    """Whether *longer* is *shorter* with entries added, the others as they were."""
    rest = iter(longer)
    return all(any(not list(differences(one, other)) for other in rest) for one in shorter)


def kind_of(where: tuple, what: str) -> str:
    """The name of a difference: the same for every entry of a list and for every case."""
    path = "".join("[]" if isinstance(part, int) else f".{part}" for part in where)
    return f"{path.removeprefix('.')} {what}"


def take(want: Any, got: Any, where: tuple) -> None:
    """Make the one place *where* in *want* what it is in *got*."""
    for part in where[:-1]:
        want, got = want[part], got[part]
    last = where[-1]
    if isinstance(want, dict) and last not in got:
        del want[last]
    elif isinstance(want, dict) and last not in want:
        # Where the answer has it, so that the file reads as the answer does.
        before = list(got)[: list(got).index(last)]
        order = list(want)
        order.insert(max((order.index(key) + 1 for key in before if key in want), default=0), last)
        values = {**want, last: got[last]}
        want.clear()
        want.update({key: values[key] for key in order})
    else:
        want[last] = got[last]


# -- the files ------------------------------------------------------------------------------------


def as_text(value: Any, indent: int = 0) -> str:
    """JSON in which what holds nothing further stands on one line: a new field is a short change."""
    flat = json.dumps(value, ensure_ascii=False)
    inside = list(value.values()) if isinstance(value, dict) else value if isinstance(value, list) else []
    if not any(isinstance(entry, dict | list) and entry for entry in inside):
        return flat
    pad = " " * (indent + 2)
    if isinstance(value, dict):
        lines = [f"{pad}{json.dumps(key, ensure_ascii=False)}: {as_text(entry, indent + 2)}" for key, entry in value.items()]
    else:
        lines = [pad + as_text(entry, indent + 2) for entry in value]
    opening, closing = "{}" if isinstance(value, dict) else "[]"
    return opening + "\n" + ",\n".join(lines) + "\n" + " " * indent + closing


class Plays(Protocol):
    def play(self, case: dict) -> dict: ...

    def every_answer(self, asked: dict) -> dict: ...


class Book:
    """The files with the cases."""

    def __init__(self, folder: pathlib.Path = CASES) -> None:
        self._every = folder / EVERY_ANSWER
        self._files = {path: json.loads(path.read_text(encoding="utf-8")) for path in sorted(folder.glob("*.json"))}

    def cases(self) -> Iterator[tuple[str, dict]]:
        """Every case with its name: the file and what the case says."""
        for path, content in self._files.items():
            if path != self._every:
                for case in content["cases"]:
                    yield f"{path.stem}: {case['name']}", case

    def compare(self, player: Plays, *, record: bool = False, accept: str | None = None) -> dict[str, list[str]]:
        """Play every case: each kind of difference, with the names of the cases that show it.

        With *record* a case without an answer gets one. With *accept* that one kind becomes what
        the files say. Neither writes anything else.
        """
        found: dict[str, list[str]] = {}
        taken = False
        every = self._files[self._every]
        headers = player.every_answer(every["asked"])
        if record and "headers" not in every:
            every["headers"] = headers
        if "headers" in every:
            taken = self._judge(every, {"headers": headers}, "every-answer", ("every-answer",), found, accept)
        else:
            found[NOT_RECORDED] = ["every-answer"]
        for name, case in self.cases():
            got = player.play(case)
            answered = [step for step in case["steps"] if "answer" in step]
            if not answered and record:
                for step, answer in zip(case["steps"], got["answers"], strict=True):
                    step["answer"] = answer
                case["rows"] = got["rows"]
            elif len(answered) < len(case["steps"]):
                kind = "a case with an answer to only some of its steps" if answered else NOT_RECORDED
                found.setdefault(kind, []).append(name)
            else:
                want = {"answers": [step["answer"] for step in case["steps"]], "rows": case.get("rows", {})}
                taken = self._judge(want, got, name, (), found, accept) or taken
                for step, answer in zip(case["steps"], want["answers"], strict=True):
                    step["answer"] = answer
                case["rows"] = want["rows"]
        if accept is not None and not taken:
            raise ValueError(f"no case shows this difference: {accept}")
        if record or accept is not None:
            for path, content in self._files.items():
                path.write_text(self.text_of(path.name, content), encoding="utf-8", newline="\n")
        return found

    @staticmethod
    def text_of(name: str, content: dict) -> str:
        """The text of a file. In the one with every answer's headers each header has its line."""
        return (json.dumps(content, indent=2, ensure_ascii=False) if name == EVERY_ANSWER else as_text(content)) + "\n"

    @staticmethod
    def _judge(want: dict, got: dict, name: str, under: tuple, found: dict, accept: str | None) -> bool:
        """Add the differences to *found*; whether the accepted kind was among them, and taken."""
        taken = False
        want_only = {key: want[key] for key in got if key in want}
        for where, what in list(differences(want_only, got)):
            kind = kind_of((*under, *where), what)
            if name not in found.setdefault(kind, []):
                found[kind].append(name)
            if kind == accept:
                take(want, got, where)
                taken = True
        return taken


def report(found: dict[str, list[str]]) -> str:
    """What a person reads: each kind once, where it shows, and the command that takes it."""
    lines = [f"The example app does not answer as its recorded cases say. Kinds of difference: {len(found)}."]
    for number, (kind, names) in enumerate(found.items(), 1):
        more = ", ..." if len(names) > 3 else ""
        lines += ["", f"{number}. {kind}", f"   in {len(names)} case(s): {'; '.join(names[:3])}{more}"]
        if kind == NOT_RECORDED:
            lines.append(f"   to write down what the app answers now: {COMMAND} --record")
        elif " became " in kind or kind.endswith((" is new", " is gone")):
            lines.append(f"   if your change means this: {COMMAND} --accept {shlex.quote(kind)}")
    lines += ["", "A difference nobody meant is a fault of the change. tests/outside/README.md says more."]
    return "\n".join(lines)
