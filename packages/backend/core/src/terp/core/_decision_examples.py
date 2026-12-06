"""Decision examples: a call of a decision's operation and the answer its owner expects (ADR 0236).

A decision made in code (:class:`~terp.core.Custom`) is *described*: its sentence is its
author's account of code the framework does not read. Its examples are the evidence that
the code answers as its owner expects. :func:`decision_examples` reads them from
``rules-examples.json`` as pytest parameters, and :func:`run_decision_example` sends each
through the routes of the composed app that declare the operations it names, never around
them, and holds the answer to the example's expectation.

The ``decision-examples`` check of ``terp verify`` runs exactly these tests
(``-m terp_decision_example``) with ``--terp-decision-report``, and this plugin records, per
example, the revision that ran and how its test ended. A test that passes without
:func:`run_decision_example` having checked the answer of the example as its owner confirmed
it is recorded as *unchecked*, never as passed: a green test that never called the operation,
or called it with an expectation of its own, is no evidence about it.
"""

from __future__ import annotations

import copy
import json
import os
import re
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from stat import S_ISREG
from typing import Any
from urllib.parse import quote

import pytest

from terp.core._rule_records import example_content_hash

#: The file the examples live in, at the project root.
EXAMPLES = "rules-examples.json"
#: The marker each parameter of :func:`decision_examples` carries, with the example's id and
#: revision; the check selects the tests to run by it.
MARKER = "terp_decision_example"
_REPORT_FLAG = "--terp-decision-report"
#: The examples :func:`run_decision_example` found answered as expected in the running test,
#: each by its id and the revision of what ran: a test that replaced the expectation ran
#: another revision than the one its marker names, and checked nothing its owner confirmed.
_CHECKED: set[tuple[str, str]] = set()
#: The examples whose decision's call :func:`run_decision_example` found answering other than
#: its owner expects in the running test, keyed as :data:`_CHECKED` is: the one way a test ends
#: that is a question for the owner rather than code to write.
_ANSWERED_OTHERWISE: set[tuple[str, str]] = set()
#: The keys a decision example holds; any other is refused, as the contract refuses it.
_KEYS = frozenset({"id", "decisionId", "contentHash", "given", "request", "grants", "expected"})
#: How a test that ran an example ended, gravest first; an example run by several tests
#: takes the gravest. ``answered otherwise`` is a test that failed because the decision's call
#: answered other than its owner expects; ``failed`` is any other failure, such as a step that
#: set the example up being refused, which says nothing about the decision.
OUTCOMES = ("failed", "answered otherwise", "unchecked", "skipped", "passed")
#: What an example may expect of its decision's call.
_EXPECTED = ("accepted", "refused")


@dataclass(frozen=True)
class DecisionExample:
    """One decision example of ``rules-examples.json``, read as written.

    ``content_hash`` is the revision computed from the example's content, which is what an
    owner's confirmation binds; ``recorded_hash`` is the one the file states.
    """

    id: str
    decision_id: str
    content_hash: str
    recorded_hash: str
    given: tuple[Mapping[str, Any], ...]
    request: Mapping[str, Any]
    grants: tuple[str, ...]
    expected: Mapping[str, Any]

    def __str__(self) -> str:
        return self.id


def _document(raw: str) -> Any:
    def unique(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        found: dict[str, Any] = {}
        for key, value in pairs:
            if key in found:
                raise ValueError(f"{EXAMPLES} names {key!r} twice in one object")
            found[key] = value
        return found

    def integer(token: str) -> int:
        # The hash is of the canonical form, which writes only integers: a decimal is a string.
        # Every token JSON hands here (a fraction, an exponent, NaN, Infinity) is one Decimal reads.
        value = Decimal(token)
        if not value.is_finite() or value != value.to_integral_value() or abs(value) > 2**53 - 1:
            raise ValueError(
                f"{EXAMPLES} has the number {token}, which is not an interoperable integer; "
                "write a decimal as a string"
            )
        return int(value)

    return json.loads(raw, object_pairs_hook=unique, parse_float=integer, parse_constant=integer)


def _example(record: Any) -> DecisionExample:
    if not isinstance(record, dict) or not isinstance(record.get("id"), str):
        raise ValueError(f"{EXAMPLES} holds an example with no id")
    where = f"{EXAMPLES}: {record['id']}"
    unknown = sorted(set(record) - _KEYS)
    if unknown:
        raise ValueError(f"{where} holds {unknown}, which no decision example holds")
    if record.get("given") == []:
        raise ValueError(f"{where} gives an empty list of given steps; leave given out instead")
    for key, kind in (("decisionId", str), ("contentHash", str), ("request", dict),
                      ("grants", list), ("expected", dict), ("given", list)):
        if key == "given" and key not in record:
            continue
        if not isinstance(record.get(key), kind):
            raise ValueError(f"{where} needs {key} as a JSON {kind.__name__.replace('dict', 'object')}")
    return DecisionExample(
        id=record["id"],
        decision_id=record["decisionId"],
        content_hash=example_content_hash(record),
        recorded_hash=record["contentHash"],
        given=tuple(record.get("given", ())),
        request=record["request"],
        grants=tuple(sorted(set(record["grants"]))),
        expected=record["expected"],
    )


def read_decision_examples(path: Path) -> list[DecisionExample]:
    """The decision examples of *path*, in the file's order; a rule example is not one."""
    try:
        mode = path.lstat().st_mode
    except FileNotFoundError:
        return []
    if not S_ISREG(mode):
        raise ValueError(f"{EXAMPLES} must be a regular file under review")
    document = _document(path.read_text(encoding="utf-8"))
    if not isinstance(document, dict) or not isinstance(document.get("examples"), list):
        raise ValueError(f"{EXAMPLES} holds no examples list")
    return [_example(record) for record in document["examples"]
            if isinstance(record, dict) and "decisionId" in record]


def decision_examples(path: str | os.PathLike[str] | None = None) -> list[Any]:
    """The project's decision examples, as parameters of the test that runs them.

    *path* is ``rules-examples.json``, by default the one in the working directory, which is
    the project root where ``terp verify`` runs the tests. Each parameter is a
    :class:`DecisionExample`, named by its id and marked ``terp_decision_example``::

        @pytest.mark.parametrize("example", decision_examples())
        def test_decision_example(example, ...):
            run_decision_example(app, client, example, grant=...)
    """
    source = Path(path) if path is not None else Path.cwd() / EXAMPLES
    return [pytest.param(example, id=example.id,
                         marks=pytest.mark.terp_decision_example(example.id, example.content_hash))
            for example in read_decision_examples(source)]


def _decision_operation(app: Any, decision_id: str) -> str:
    from terp.core.decisions import Custom

    for spec in getattr(app.state, "terp_module_specs", ()):
        for entry in spec.decisions.entries if spec.decisions is not None else ():
            if isinstance(entry, Custom) and entry.id == decision_id:
                return entry.operation.id
    raise AssertionError(
        f"{decision_id} is no decision made in code of this app: an example runs through the "
        "operation its Custom entry names, in a module the app composes (terp guide business-rules)"
    )


def _route(app: Any, operation_id: str, where: str) -> Any:
    """The one route the app serves that declares *operation_id*, at the path it serves it."""
    from fastapi.routing import APIRoute, iter_route_contexts

    from terp.core.routing import declared_operation

    routes = [context for context in iter_route_contexts(app.routes)
              if isinstance(context.original_route, APIRoute)
              and getattr(declared_operation(context.original_route.endpoint), "id", None) == operation_id]
    if len(routes) != 1:
        found = ", ".join(sorted(f"{sorted(c.methods)} {c.path}" for c in routes)) or "none"
        raise AssertionError(
            f"{where}: an example calls the one route that declares operation {operation_id}, "
            f"and the app has {len(routes)} ({found})"
        )
    if len(routes[0].methods) != 1:
        raise AssertionError(
            f"{where}: the route of operation {operation_id} answers {sorted(routes[0].methods)}; "
            "an example calls a route that answers one method"
        )
    return routes[0]


def _path(served: str, given: Mapping[str, Any], answers: Sequence[Any], where: str) -> str:
    from starlette.routing import compile_path

    _, template, convertors = compile_path(served)
    if set(given) != set(convertors):
        raise AssertionError(
            f"{where}: {served} takes the path parameters {sorted(convertors)}, and the example "
            f"gives {sorted(given)}"
        )
    values = {}
    for name, value in given.items():
        if isinstance(value, Mapping):
            step, field = value.get("given"), value.get("field")
            if not isinstance(step, int) or not 0 <= step < len(answers):
                raise AssertionError(
                    f"{where}: {name} names given step {step!r}, and {len(answers)} step(s) ran "
                    "before this call"
                )
            answer = answers[step]
            if not isinstance(answer, Mapping) or field not in answer:
                raise AssertionError(f"{where}: given step {step} answered no field {field!r}")
            value = answer[field]
        values[name] = _segment(name, value, convertors[name], where)
    return template.format(**values)


def _segment(name: str, value: Any, convertor: Any, where: str) -> str:
    """*value* as the path parameter *name* holds it, encoded so the call reaches this route.

    A value the route would not take whole (a ``/`` outside a ``:path`` parameter, a ``.`` or
    ``..`` segment, an empty one, a value its parameter's pattern does not match, such as a
    ``uuid`` that is no UUID) is refused: written raw, it sends the call to another route, or to
    none, whose refusal could pass for the decision's.
    """
    from starlette.convertors import PathConvertor

    wide = isinstance(convertor, PathConvertor)
    text = None
    if isinstance(value, (str, int)) and not isinstance(value, bool):
        try:
            text = convertor.to_string(value)
        except (AssertionError, TypeError, ValueError):
            text = None
    parts = text.split("/") if text is not None and wide else [text]
    if (text is None or re.fullmatch(convertor.regex, text) is None
            or any(part in (None, "", ".", "..") or "/" in part for part in parts)):
        raise AssertionError(
            f"{where}: the path parameter {name} is {value!r}, which its route does not take as "
            "one value; an example calls the route of its operation and never another"
        )
    return quote(text, safe="/" if wide else "")


def _send(app: Any, client: Any, operation_id: str, request: Mapping[str, Any],
          answers: Sequence[Any], where: str) -> Any:
    route = _route(app, operation_id, where)
    (method,) = route.methods
    sent: dict[str, Any] = {}
    if "query" in request:
        sent["params"] = request["query"]
    if "body" in request:
        sent["json"] = request["body"]
    return client.request(method, _path(route.path, request.get("path", {}), answers, where), **sent)


def _answer(response: Any) -> Any:
    try:
        return response.json()
    except ValueError:
        return None


def _code(answer: Any) -> str:
    return f" ({answer['code']})" if isinstance(answer, Mapping) and "code" in answer else ""


def _same(expected: Any, actual: Any) -> bool:
    if isinstance(expected, bool) or isinstance(actual, bool):
        return expected is actual
    if isinstance(expected, int) and isinstance(actual, (int, float)):
        return expected == actual
    return type(expected) is type(actual) and expected == actual


def _check(example: DecisionExample, response: Any) -> None:
    expected, answer, status = example.expected, _answer(response), response.status_code
    owner = f"{example.id}: its owner expects {example.decision_id}"
    if expected.get("outcome") == "accepted":
        if not 200 <= status < 300:
            raise AssertionError(f"{owner} to accept this call, and it answered {status}{_code(answer)}")
        values = expected.get("values", {})
        if values and not isinstance(answer, Mapping):
            raise AssertionError(f"{owner} to answer {values}, and the answer is no JSON object")
        wrong = {key: answer.get(key, "(absent)") for key, value in values.items()
                 if key not in answer or not _same(value, answer[key])}
        if wrong:
            asked = {key: values[key] for key in wrong}
            raise AssertionError(f"{owner} to answer {asked}, and it answered {wrong}")
    elif expected.get("outcome") == "refused":
        if status < 400 or not isinstance(answer, Mapping) or answer.get("code") != expected.get("reason"):
            raise AssertionError(
                f"{owner} to refuse this call with {expected.get('reason')}, and it answered "
                f"{status}{_code(answer)}"
            )


def _revision(example: DecisionExample) -> str:
    """The revision of what *example* runs, from the fields that run rather than the one it states."""
    record = {"id": example.id, "decisionId": example.decision_id, "request": example.request,
              "grants": list(example.grants), "expected": example.expected}
    if example.given:
        record["given"] = list(example.given)
    return example_content_hash(record)


def run_decision_example(app: Any, client: Any, example: DecisionExample, *,
                         grant: Callable[[str], object] | None = None) -> Any:
    """Make *example*'s calls through *app*'s routes with *client*, and hold its answer.

    *app* is the composed app *client* calls. Each permission the example grants is given to
    the caller with *grant* first, then each ``given`` step runs through the route that
    declares its operation and must be accepted, and then the example's own call runs
    through the route that declares its decision's operation. The answer must be the one its
    owner expects; an ``AssertionError`` says which call answered what. Returns the response.

    What counts for the example is what ran: an example whose fields a test replaced, or one
    it built by hand, is another revision than the one its owner confirmed, and its test is
    never recorded as passed: unchecked when it passes, failed when it fails. The run is of a copy taken on entry, so nothing the
    test does while it runs (in *grant*, or in a route) changes what is held.
    """
    example = copy.deepcopy(example)
    if getattr(client, "app", None) is not app:
        raise AssertionError(
            f"{example.id}: client must call app, the composed app whose routes declare the "
            "operations: pass TestClient(app) (terp guide business-rules)"
        )
    ran = _revision(example)
    if example.expected.get("outcome") not in _EXPECTED:
        raise AssertionError(
            f"{example.id}: its owner expects {example.decision_id} to be accepted or refused, and "
            "the example says neither"
        )
    if example.grants:
        if grant is None:
            raise AssertionError(
                f"{example.id} grants its caller {list(example.grants)}: pass grant=, a function "
                "that gives the caller of client one permission (terp guide business-rules)"
            )
        for permission in example.grants:
            grant(permission)
    answers = []
    for index, step in enumerate(example.given):
        where = f"{example.id}, given step {index}"
        response = _send(app, client, step["operation"], step.get("request", {}), answers, where)
        if not 200 <= response.status_code < 300:
            raise AssertionError(
                f"{where} ({step['operation']}) must be accepted to set the example up, and it "
                f"answered {response.status_code}{_code(_answer(response))}"
            )
        answers.append(_answer(response))
    operation = _decision_operation(app, example.decision_id)
    response = _send(app, client, operation, example.request, answers, example.id)
    try:
        _check(example, response)
    except AssertionError:
        _ANSWERED_OTHERWISE.add((example.id, ran))
        raise
    _CHECKED.add((example.id, ran))
    return response


class _DecisionRun:
    """Records how each test that ran a decision example ended (registered when asked)."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self.outcomes: dict[tuple[str, str], str] = {}

    def _record(self, item: pytest.Item, outcome: str) -> None:
        marker = item.get_closest_marker(MARKER)
        if marker is None or len(marker.args) != 2:
            return
        key = (str(marker.args[0]), str(marker.args[1]))
        known = self.outcomes.get(key, "passed")
        self.outcomes[key] = min(known, outcome, key=OUTCOMES.index)

    @pytest.hookimpl(tryfirst=True)
    def pytest_runtest_setup(self, item: pytest.Item) -> None:
        _CHECKED.clear()
        _ANSWERED_OTHERWISE.clear()

    @pytest.hookimpl(hookwrapper=True)
    def pytest_runtest_makereport(self, item: pytest.Item, call: pytest.CallInfo[None]) -> Iterator[None]:
        made = yield
        report = made.get_result()
        marker = item.get_closest_marker(MARKER)
        if marker is None:
            return
        if report.failed:
            answered = tuple(str(arg) for arg in marker.args) in _ANSWERED_OTHERWISE
            self._record(item, "answered otherwise" if answered and report.when == "call" else "failed")
        elif report.skipped:
            self._record(item, "skipped")
        elif report.when == "call":
            checked = tuple(str(arg) for arg in marker.args) in _CHECKED
            self._record(item, "passed" if checked else "unchecked")

    def pytest_sessionfinish(self) -> None:
        examples = [{"id": key, "contentHash": digest, "outcome": outcome}
                    for (key, digest), outcome in sorted(self.outcomes.items())]
        self.path.write_text(json.dumps({"examples": examples}, indent=2) + "\n", encoding="utf-8")


def add_decision_options(parser: pytest.Parser) -> None:
    parser.addoption(
        _REPORT_FLAG,
        metavar="PATH",
        help="Write how each decision example's test ended to PATH (what terp verify reads).",
    )


def configure_decision_examples(config: pytest.Config) -> None:
    config.addinivalue_line(
        "markers",
        f"{MARKER}(id, content_hash): a decision example of rules-examples.json (ADR 0236)",
    )
    target = config.getoption(_REPORT_FLAG, default=None)
    if target:
        config.pluginmanager.register(_DecisionRun(Path(target)), "terp-decision-run")
