"""A decision made in code is verified by its owner's examples, run through its operation (ADR 0236).

The helpers send each call through the route of the composed app that declares the
operation, never around it, and hold the answer to what the owner expects; the plugin
records how each example's test ended, and a passing test that never checked the answer is
recorded as unchecked.
"""

from __future__ import annotations

import dataclasses
import json
import re
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from uuid import uuid4

import pytest
from fastapi import APIRouter
from fastapi.testclient import TestClient

from terp.core import BaseSchema, ControlPlane, Custom, Decisions, ModuleSpec, Policy, create_app
from terp.core._decision_examples import (
    _DecisionRun,
    _example,
    _same,
    configure_decision_examples,
    read_decision_examples,
)
from terp.core._rule_records import example_content_hash
from terp.core.errors import AppError, PermissionDeniedError
from terp.core.operations import OperationCatalog, OperationDefinition
from terp.core.routing import operation, route_policy
from terp.core.testing import DecisionExample, decision_examples, run_decision_example

ESTIMATE = OperationDefinition("quotes.estimate", "Estimate freight by weight")
CREATE = OperationDefinition("quotes.create", "Record a quote")
ORDER = OperationDefinition("quotes.order", "Order a quote")
FREIGHT_OF = OperationDefinition("quotes.freight-of", "The freight of a stored quote")
TWICE = OperationDefinition("quotes.twice", "Declared by two routes")
EITHER = OperationDefinition("quotes.either", "Answers two methods")
FILE = OperationDefinition("quotes.file", "Reads a file by its path")
QUOTES: dict[str, dict[str, Any]] = {}
GRANTED: set[str] = set()
FILES: list[str] = []


class QuoteOrdered(AppError):
    status_code = 409
    code = "quote_ordered"
    default_message = "An ordered quote has its freight fixed."


class QuoteIn(BaseSchema):
    weight: int


def freight_for(weight: int) -> int:
    return weight * 2


def stored_freight(quote: dict[str, Any]) -> int:
    if quote["ordered"]:
        raise QuoteOrdered()
    return freight_for(quote["weight"])


router = APIRouter()
READ = route_policy(Policy.public(reason="a decision example's test app"))
WRITE = route_policy(Policy.public_write(reason="a decision example's test app"))


@router.get("/estimate")
@operation(ESTIMATE)
@READ
def estimate(weight: int = 1) -> dict[str, Any]:
    return {"freight": freight_for(weight), "light": weight < 5, "weight": float(weight)}


@router.post("/quotes", status_code=201)
@operation(CREATE)
@WRITE
def create_quote(body: QuoteIn) -> dict[str, Any]:
    key = str(uuid4())
    QUOTES[key] = {"id": key, "weight": body.weight, "ordered": False}
    return QUOTES[key]


@router.post("/quotes/{quote_id}/order")
@operation(ORDER)
@WRITE
def order_quote(quote_id: str) -> dict[str, Any]:
    if "quotes.place" not in GRANTED:
        raise PermissionDeniedError()
    QUOTES[quote_id]["ordered"] = True
    return QUOTES[quote_id]


@router.get("/quotes/{quote_id}/freight")
@operation(FREIGHT_OF)
@READ
def freight_of(quote_id: str) -> dict[str, Any]:
    return {"freight": stored_freight(QUOTES[quote_id])}


@router.get("/twice/a")
@operation(TWICE)
@READ
def twice_a() -> str:
    return "a"


@router.get("/twice/b")
@operation(TWICE)
@READ
def twice_b() -> str:
    return "b"


@router.api_route("/either", methods=["GET", "POST"])
@operation(EITHER)
@WRITE
def either() -> str:
    return "either"


@router.get("/files/{name:path}")
@operation(FILE)
@READ
def read_file(name: str) -> dict[str, Any]:
    FILES.append(name)
    return {"name": name}


@router.get("/plain")
@operation(OperationDefinition("quotes.plain", "Answers text"))
@READ
def plain() -> str:
    return "plain"


LIGHT = Custom("quotes.freight", says="Freight is twice the weight.", operation=ESTIMATE, implementation=freight_for)
STORED = Custom("quotes.stored-freight", says="An ordered quote's freight is fixed.", operation=FREIGHT_OF,
                implementation=stored_freight)
OPERATIONS = (ESTIMATE, CREATE, ORDER, FREIGHT_OF, TWICE, EITHER, FILE,
              OperationDefinition("quotes.plain", "Answers text"))


def build():
    module = ModuleSpec(name="quotes", router=router, policy=Policy.default(),
                        decisions=Decisions(LIGHT, STORED))
    return create_app([module], control_plane=ControlPlane(operations=OperationCatalog(operations=OPERATIONS)))


@pytest.fixture
def app():
    QUOTES.clear()
    GRANTED.clear()
    FILES.clear()
    return build()


def example(**record: Any) -> DecisionExample:
    record = {"id": "quotes.case", "decisionId": "quotes.freight", "request": {}, "grants": [],
              "expected": {"outcome": "accepted"}, **record}
    return _example(dict(record, contentHash=example_content_hash(record)))


# --------------------------------------------------------------------------- #
# reading the examples
# --------------------------------------------------------------------------- #
def test_the_parameters_are_the_decision_examples_named_and_marked(tmp_path):
    rule = {"id": "quotes.rule-case", "ruleId": "quotes.ceiling", "operation": "create", "changes": {},
            "grants": [], "expected": {"outcome": "accepted"}, "contentHash": "sha256:" + "0" * 64}
    decision = {"id": "quotes.light", "decisionId": "quotes.freight", "request": {"query": {"weight": 3}},
                "grants": ["b", "a", "a"], "expected": {"outcome": "accepted"}, "contentHash": "sha256:" + "1" * 64}
    (tmp_path / "rules-examples.json").write_text(json.dumps({"schemaVersion": 1, "examples": [rule, decision]}),
                                                  encoding="utf-8")
    (param,) = decision_examples(tmp_path / "rules-examples.json")
    found = param.values[0]
    assert (param.id, str(found), found.decision_id, found.grants) == ("quotes.light", "quotes.light",
                                                                       "quotes.freight", ("a", "b"))
    # The revision is the content's own, not the one the file states.
    assert found.recorded_hash == "sha256:" + "1" * 64
    assert found.content_hash == example_content_hash(decision) != found.recorded_hash
    (mark,) = param.marks
    assert (mark.name, mark.args) == ("terp_decision_example", ("quotes.light", found.content_hash))


def test_an_integer_written_with_a_fraction_is_that_integer(tmp_path):
    record = {"id": "quotes.whole", "decisionId": "quotes.freight", "request": {"query": {"weight": 10}},
              "grants": [], "expected": {"outcome": "accepted"}, "contentHash": "sha256:" + "0" * 64}
    raw = json.dumps({"examples": [record]}).replace('"weight": 10', '"weight": 10.0')
    (tmp_path / "rules-examples.json").write_text(raw, encoding="utf-8")
    (found,) = read_decision_examples(tmp_path / "rules-examples.json")
    assert found.request == {"query": {"weight": 10}}
    assert found.content_hash == example_content_hash(record)


def test_no_file_is_no_example_and_the_default_is_the_working_directory(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    assert decision_examples() == []
    (tmp_path / "rules-examples.json").write_text('{"schemaVersion": 1, "examples": []}', encoding="utf-8")
    assert decision_examples() == []


@pytest.mark.parametrize(
    ("raw", "reason"),
    [
        ('{"examples": [], "examples": []}', "names 'examples' twice"),
        ('{"examples": [{"id": "a", "n": 1.5}]}', "the number 1.5, which is not an interoperable integer"),
        ('{"examples": [{"id": "a", "n": NaN}]}', "the number NaN"),
        ('{"examples": [{"id": "a", "n": 1e999}]}', "the number 1e999"),
        ("[]", "holds no examples list"),
        ('{"examples": [{"decisionId": "x"}]}', "holds an example with no id"),
        ('{"examples": [{"id": "a", "decisionId": "x", "contentHash": "h", "request": [], "grants": [],'
         ' "expected": {}}]}', "a needs request as a JSON object"),
        ('{"examples": [{"id": "a", "decisionId": "x", "contentHash": "h", "request": {}, "grants": [],'
         ' "expected": {}, "given": {}}]}', "a needs given as a JSON list"),
        ('{"examples": [{"id": "a", "decisionId": "x", "contentHash": "h", "request": {}, "grants": [],'
         ' "expected": {}, "given": []}]}', "a gives an empty list of given steps; leave given out"),
        ('{"examples": [{"id": "a", "decisionId": "x", "contentHash": "h", "request": {}, "grants": [],'
         ' "expected": {}, "note": "n"}]}', "which no decision example holds"),
    ],
)
def test_an_unreadable_file_is_refused_by_name(tmp_path, raw, reason):
    path = tmp_path / "rules-examples.json"
    path.write_text(raw, encoding="utf-8")
    with pytest.raises(ValueError, match=reason.replace("(", r"\(").replace(")", r"\)")):
        read_decision_examples(path)


def test_a_link_is_never_read(tmp_path):
    (tmp_path / "real.json").write_text('{"examples": []}', encoding="utf-8")
    (tmp_path / "rules-examples.json").symlink_to(tmp_path / "real.json")
    with pytest.raises(ValueError, match="must be a regular file"):
        read_decision_examples(tmp_path / "rules-examples.json")


# --------------------------------------------------------------------------- #
# the guide's recipe, as an app writes it
# --------------------------------------------------------------------------- #
RECIPE = Path(__file__).parents[1] / "fixtures" / "decision-examples" / "rules-examples.json"


@pytest.mark.parametrize("example", decision_examples(RECIPE))
def test_decision_example(example, app):
    """`terp guide rule-examples` as written: one test, parametrized with every decision
    example, runs each through the app's routes with one caller."""
    run_decision_example(app, TestClient(app), example, grant=GRANTED.add)


def test_the_recipe_holds_each_kind_of_example_in_the_contract():
    from terp.cli.rule_examples import _parse_examples

    _parse_examples(RECIPE.read_text(encoding="utf-8"))  # valid against terp-spec 0.53.0
    assert [param.id for param in decision_examples(RECIPE)] == [
        "quotes.freight-of-ten",  # accepted, with values
        "quotes.freight-of-a-stored-quote",  # set up by a given step
        "quotes.no-freight-for-an-ordered-quote",  # refused, after two steps and a grant
    ]


# --------------------------------------------------------------------------- #
# running one through its operation
# --------------------------------------------------------------------------- #
def test_an_accepted_call_answers_what_its_owner_expects(app):
    case = example(request={"query": {"weight": 10}},
                   expected={"outcome": "accepted", "values": {"freight": 20, "light": False, "weight": 10}})
    response = run_decision_example(app, TestClient(app), case)
    assert response.json()["freight"] == 20


def test_the_given_steps_set_the_example_up_through_their_own_operations(app):
    granted = []

    def grant(permission: str) -> None:
        granted.append(permission)
        GRANTED.add(permission)

    created = {"operation": "quotes.create", "request": {"body": {"weight": 4}}}
    ordered = {"operation": "quotes.order", "request": {"path": {"quote_id": {"given": 0, "field": "id"}}}}
    stored = {"path": {"quote_id": {"given": 0, "field": "id"}}}
    case = example(decisionId="quotes.stored-freight", given=[created], request=stored,
                   expected={"outcome": "accepted", "values": {"freight": 8}})
    run_decision_example(app, TestClient(app), case)
    refused = example(decisionId="quotes.stored-freight", given=[created, ordered], request=stored,
                      grants=["quotes.place"], expected={"outcome": "refused", "reason": "quote_ordered"})
    assert run_decision_example(app, TestClient(app), refused, grant=grant).status_code == 409
    assert granted == ["quotes.place"]


@pytest.mark.parametrize(
    ("record", "grant", "says"),
    [
        ({"grants": ["quotes.place"]}, None, r"grants its caller \['quotes.place'\]: pass grant=.*terp guide rule-examples"),
        ({"given": [{"operation": "quotes.order", "request": {"path": {"quote_id": "x"}}}]}, None,
         r"given step 0 \(quotes.order\) must be accepted to set the example up, and it answered 403 "
         r"\(permission_denied\)"),
        ({"given": [{"operation": "quotes.create", "request": {"body": {"weight": 1}}}],
          "decisionId": "quotes.stored-freight", "request": {"path": {"quote_id": {"given": 1, "field": "id"}}}},
         None, "quote_id names given step 1, and 1 step"),
        ({"given": [{"operation": "quotes.create", "request": {"body": {"weight": 1}}}],
          "decisionId": "quotes.stored-freight", "request": {"path": {"quote_id": {"given": 0, "field": "code"}}}},
         None, "given step 0 answered no field 'code'"),
        ({"decisionId": "quotes.stored-freight", "request": {"path": {}}}, None,
         r"takes the path parameters \['quote_id'\], and the example gives \[\]"),
        ({"given": [{"operation": "quotes.twice", "request": {}}]}, None,
         r"the one route that declares operation quotes.twice, and the app has 2"),
        ({"given": [{"operation": "quotes.unknown", "request": {}}]}, None, r"the app has 0 \(none\)"),
        ({"given": [{"operation": "quotes.either", "request": {}}]}, None, r"answers \['GET', 'POST'\]"),
        ({"decisionId": "quotes.elsewhere"}, None, "quotes.elsewhere is no decision made in code of this app"),
        ({"request": {"query": {"weight": 2}}, "expected": {"outcome": "refused", "reason": "conflict"}}, None,
         "expects quotes.freight to refuse this call with conflict, and it answered 200"),
        ({"request": {"query": {"weight": 2}}, "expected": {"outcome": "accepted", "values": {"freight": 5}}},
         None, r"to answer \{'freight': 5\}, and it answered \{'freight': 4\}"),
        ({"request": {"query": {"weight": 2}}, "expected": {"outcome": "accepted", "values": {"missing": 1}}},
         None, r"and it answered \{'missing': '\(absent\)'\}"),
        ({"request": {"query": {"weight": "heavy"}}}, None, "to accept this call, and it answered 4"),
        ({"request": {"query": {"weight": 2}}, "expected": {"outcome": "maybe"}}, None,
         "to be accepted or refused, and the example says neither"),
    ],
)
def test_each_way_a_call_goes_wrong_says_which_call_answered_what(app, record, grant, says):
    with pytest.raises(AssertionError, match=says):
        run_decision_example(app, TestClient(app), example(**record), grant=grant)


def test_values_need_a_json_object_and_a_refusal_needs_its_envelope(app):
    text = example(given=[{"operation": "quotes.plain", "request": {}}])
    run_decision_example(app, TestClient(app), text)

    class Answer(SimpleNamespace):
        def json(self):
            raise ValueError("no JSON")

    plain_app = SimpleNamespace(routes=app.routes, state=app.state)
    client = SimpleNamespace(app=plain_app, request=lambda *args, **kwargs: Answer(status_code=200))
    with pytest.raises(AssertionError, match="the answer is no JSON object"):
        run_decision_example(plain_app, client, example(expected={"outcome": "accepted", "values": {"a": 1}}))
    refused = SimpleNamespace(app=plain_app, request=lambda *args, **kwargs: Answer(status_code=409))
    with pytest.raises(AssertionError, match=r"refuse this call with quote_ordered, and it answered 409$"):
        run_decision_example(plain_app, refused, example(expected={"outcome": "refused", "reason": "quote_ordered"}))

    class Coded(SimpleNamespace):
        def json(self):
            return {"code": "quote_ordered"}

    # A refusal is an error status with the envelope: a success that carries the code is none.
    succeeded = SimpleNamespace(app=plain_app, request=lambda *args, **kwargs: Coded(status_code=200))
    with pytest.raises(AssertionError, match=r"with quote_ordered, and it answered 200 \(quote_ordered\)$"):
        run_decision_example(plain_app, succeeded,
                             example(expected={"outcome": "refused", "reason": "quote_ordered"}))


def test_the_client_calls_the_app_whose_routes_the_example_names(app):
    with pytest.raises(AssertionError, match=r"quotes.case: client must call app, .* pass TestClient\(app\) \(terp guide rule-examples\)$"):
        run_decision_example(app, TestClient(build()), example(request={"query": {"weight": 1}}))


def test_a_path_value_reaches_the_route_of_its_operation_whole(app):
    """Written raw, `#` and `?` end the path and send the call to another route."""
    odd = "PO#12 ?x=1&50%"
    QUOTES[odd] = {"id": odd, "weight": 3, "ordered": False}
    case = example(decisionId="quotes.stored-freight", request={"path": {"quote_id": odd}},
                   given=[{"operation": "quotes.file", "request": {"path": {"name": "a b/c#d?"}}}],
                   expected={"outcome": "accepted", "values": {"freight": 6}})
    run_decision_example(app, TestClient(app), case)
    assert FILES == ["a b/c#d?"]


@pytest.mark.parametrize("value", ["..", ".", "a/b", "", True, None, 1.5])
def test_a_path_value_its_route_would_not_take_whole_is_refused(app, value):
    case = example(decisionId="quotes.stored-freight", request={"path": {"quote_id": value}})
    said = f"quotes.case: the path parameter quote_id is {value!r}, which its route does not take as one value"
    with pytest.raises(AssertionError, match=re.escape(said)):
        run_decision_example(app, TestClient(app), case)


@pytest.mark.parametrize("name", ["a/../b", "a/./b", "..", "a//b", "/a", "a/", ""])
def test_a_path_parameter_refuses_a_segment_that_moves_the_call(app, name):
    case = example(given=[{"operation": "quotes.file", "request": {"path": {"name": name}}}],
                   request={"query": {"weight": 1}})
    with pytest.raises(AssertionError, match=re.escape(f"given step 0: the path parameter name is {name!r}")):
        run_decision_example(app, TestClient(app), case)
    assert FILES == []


def test_a_value_is_the_same_only_as_the_same_json_value():
    assert _same(20, 20.0) and _same("a", "a") and _same(None, None) and _same(True, True)
    assert not _same(True, 1) and not _same(1, True) and not _same("20", 20) and not _same(20.0, 20)


# --------------------------------------------------------------------------- #
# the record of a run
# --------------------------------------------------------------------------- #
def _item(*args: str) -> SimpleNamespace:
    marker = SimpleNamespace(args=args) if args else None
    return SimpleNamespace(get_closest_marker=lambda name: marker)


def _report(run: _DecisionRun, item: SimpleNamespace, **report: Any) -> None:
    hook = run.pytest_runtest_makereport(item, None)
    next(hook)
    ended = {"failed": False, "skipped": False, "when": "call", **report}
    with pytest.raises(StopIteration):
        hook.send(SimpleNamespace(get_result=lambda: SimpleNamespace(**ended)))


def test_the_run_records_how_each_examples_test_ended_gravest_first(tmp_path, app):
    from terp.core import _decision_examples

    run = _DecisionRun(tmp_path / "run.json")
    light = example(id="quotes.light", request={"query": {"weight": 1}})
    checked = _item(light.id, light.content_hash)
    run.pytest_runtest_setup(checked)
    run_decision_example(app, TestClient(app), light)
    _report(run, checked, when="setup")
    _report(run, checked)
    _report(run, checked, when="teardown")
    unchecked = _item("quotes.unchecked", "sha256:b")
    run.pytest_runtest_setup(unchecked)
    assert not _decision_examples._CHECKED
    _report(run, unchecked)
    _report(run, _item("quotes.skipped", "sha256:c"), skipped=True, when="setup")
    twice = _item("quotes.twice", "sha256:d")
    run.pytest_runtest_setup(twice)
    _report(run, twice, failed=True)
    _report(run, twice)
    _report(run, _item(), failed=True)
    _report(run, _item("quotes.malformed"))
    run.pytest_sessionfinish()
    assert json.loads((tmp_path / "run.json").read_text(encoding="utf-8")) == {"examples": [
        {"id": "quotes.light", "contentHash": light.content_hash, "outcome": "passed"},
        {"id": "quotes.skipped", "contentHash": "sha256:c", "outcome": "skipped"},
        {"id": "quotes.twice", "contentHash": "sha256:d", "outcome": "failed"},
        {"id": "quotes.unchecked", "contentHash": "sha256:b", "outcome": "unchecked"},
    ]}


def test_the_marker_is_declared_and_the_record_is_kept_only_when_asked(pytestconfig, monkeypatch, tmp_path):
    lines, registered = [], []
    monkeypatch.setattr(pytestconfig, "addinivalue_line", lambda name, line: lines.append((name, line)))
    monkeypatch.setattr(pytestconfig.pluginmanager, "register", lambda plugin, name: registered.append(name))
    configure_decision_examples(pytestconfig)
    assert lines[0][0] == "markers" and lines[0][1].startswith("terp_decision_example(id, content_hash)")
    assert registered == []
    monkeypatch.setattr(pytestconfig.option, "terp_decision_report", str(tmp_path / "run.json"))
    configure_decision_examples(pytestconfig)
    assert registered == ["terp-decision-run"]


def test_a_test_that_runs_another_expectation_than_its_owners_checked_nothing(tmp_path, app):
    """ADR 0236: what counts is what ran. Its owner says the freight is 99 and the code answers
    20; a test that replaces the expectation, builds the example by hand or edits it in place
    runs another revision than its owner confirmed, and passes having checked nothing."""
    owners = example(id="quotes.owner-says-99", request={"query": {"weight": 10}},
                     expected={"outcome": "accepted", "values": {"freight": 99}})
    by_hand = DecisionExample(id=owners.id, decision_id=owners.decision_id, content_hash=owners.content_hash,
                              recorded_hash=owners.recorded_hash, given=(), request=owners.request, grants=(),
                              expected={"outcome": "accepted", "values": {"freight": 20}})
    edited = example(id="quotes.owner-says-99", request={"query": {"weight": 10}},
                     expected={"outcome": "accepted", "values": {"freight": 99}})
    assert edited.content_hash == owners.content_hash
    edited.expected["values"]["freight"] = 20
    for ran in (dataclasses.replace(owners, expected={"outcome": "accepted"}), by_hand, edited):
        run = _DecisionRun(tmp_path / "run.json")
        item = _item(owners.id, owners.content_hash)
        run.pytest_runtest_setup(item)
        run_decision_example(app, TestClient(app), ran)
        _report(run, item)
        assert run.outcomes == {(owners.id, owners.content_hash): "unchecked"}
    with pytest.raises(AssertionError, match=r"expects quotes.freight to answer \{'freight': 99\}"):
        run_decision_example(app, TestClient(app), owners)
