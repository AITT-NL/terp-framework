"""How a decision example's test ends, and what counts as having run it (ADR 0236).

Only a call that answered other than its owner expects is the owner's question
(``answered otherwise``); a test that failed for any other reason, a refused step that set the
example up or a missing grant, is ``failed``: code to write, which says nothing about the
decision. What is held is the example as the test handed it over: nothing the test does while
the example runs changes what is checked. And a path value reaches the route of its operation
only as a value that route's own pattern takes.
"""

from __future__ import annotations

import copy
from typing import Any
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from starlette.convertors import FloatConvertor, IntegerConvertor, StringConvertor, UUIDConvertor

from terp.core._decision_examples import _ANSWERED_OTHERWISE, _DecisionRun, _segment
from terp.core.testing import DecisionExample, run_decision_example

from .test_decision_examples import FILES, GRANTED, QUOTES, _item, _report, build, example


@pytest.fixture
def app():
    QUOTES.clear()
    GRANTED.clear()
    FILES.clear()
    return build()


def owners(**changes: Any) -> DecisionExample:
    """Its owner says the freight of ten is 99, and the code answers 20."""
    record = {"id": "quotes.owner-says-99", "request": {"query": {"weight": 10}}, "grants": ["quotes.place"],
              "expected": {"outcome": "accepted", "values": {"freight": 99}}}
    return example(**copy.deepcopy({**record, **changes}))


def _ended(tmp_path, app, ran, *, grant=None, marked=None, when="call") -> str:
    """How the plugin records a test that runs *ran*, under *marked*'s marker, and fails."""
    marked = marked or ran
    run = _DecisionRun(tmp_path / "run.json")
    item = _item(marked.id, marked.content_hash)
    run.pytest_runtest_setup(item)
    with pytest.raises(AssertionError):
        run_decision_example(app, TestClient(app), ran, grant=grant)
    _report(run, item, failed=True, when=when)
    return run.outcomes[(marked.id, marked.content_hash)]


def test_a_call_that_answered_otherwise_is_the_owners_question(tmp_path, app):
    assert _ended(tmp_path, app, owners(), grant=GRANTED.add) == "answered otherwise"


@pytest.mark.parametrize(
    ("changes", "grant"),
    [
        ({}, None),  # grants a permission and is handed no grant=
        ({"grants": [], "given": [{"operation": "quotes.order", "request": {"path": {"quote_id": "q"}}}]}, None),
        ({"expected": {"outcome": "maybe"}}, GRANTED.add),
    ],
    ids=["a missing grant", "a refused step that sets it up", "an expectation that is neither"],
)
def test_a_test_that_failed_before_the_answer_was_checked_is_failed(tmp_path, app, changes, grant):
    assert _ended(tmp_path, app, owners(**changes), grant=grant) == "failed"


def test_another_answer_outside_the_call_or_to_another_expectation_is_failed(tmp_path, app):
    # The answer differed, but the test failed in its teardown: that is the test's own failure.
    assert _ended(tmp_path, app, owners(), grant=GRANTED.add, when="teardown") == "failed"
    # A test that ran another expectation than its owner's asks the owner nothing.
    replaced = owners(expected={"outcome": "accepted", "values": {"freight": 98}})
    assert _ended(tmp_path, app, replaced, grant=GRANTED.add, marked=owners()) == "failed"


def test_a_failed_test_is_graver_than_one_that_answered_otherwise(tmp_path, app):
    ran = owners()
    run = _DecisionRun(tmp_path / "run.json")
    item = _item(ran.id, ran.content_hash)
    for grant, then in ((GRANTED.add, "answered otherwise"), (None, "failed")):
        run.pytest_runtest_setup(item)
        assert not _ANSWERED_OTHERWISE
        with pytest.raises(AssertionError):
            run_decision_example(app, TestClient(app), ran, grant=grant)
        _report(run, item, failed=True)
        assert run.outcomes[(ran.id, ran.content_hash)] == then


def test_an_edit_made_while_the_example_runs_changes_nothing_it_checks(tmp_path, app):
    """A grant that rewrites the expectation to the code's 20 once the run has begun still
    meets the owner's 99: the run is of the example as the test handed it over."""
    ran = owners()

    def grant(permission: str) -> None:
        GRANTED.add(permission)
        ran.expected["values"]["freight"] = 20

    assert _ended(tmp_path, app, ran, grant=grant, marked=owners()) == "answered otherwise"
    assert ran.expected["values"]["freight"] == 20, "the test's own object stays the test's"
    with pytest.raises(AssertionError, match=r"expects quotes.freight to answer \{'freight': 99\}"):
        run_decision_example(app, TestClient(app), owners(), grant=grant)


@pytest.mark.parametrize(
    ("convertor", "value", "taken"),
    [
        (UUIDConvertor(), str(uuid4()), True),
        (UUIDConvertor(), "not-a-uuid", False),
        (UUIDConvertor(), "1", False),
        (IntegerConvertor(), 12, True),
        (IntegerConvertor(), "12", True),
        (IntegerConvertor(), -1, False),
        (FloatConvertor(), "1.5", True),
        (StringConvertor(), "quote one", True),
    ],
    ids=["uuid", "uuid-word", "uuid-digit", "int", "int-text", "int-negative", "float-text", "string"],
)
def test_a_path_value_is_one_its_parameters_pattern_takes(convertor, value: Any, taken: bool):
    """A value its pattern does not match goes to no route, or to a sibling, so its answer is
    not the decision's."""
    if taken:
        assert _segment("quote_id", value, convertor, "quotes.case")
    else:
        with pytest.raises(AssertionError, match="its route does not take as one value"):
            _segment("quote_id", value, convertor, "quotes.case")
