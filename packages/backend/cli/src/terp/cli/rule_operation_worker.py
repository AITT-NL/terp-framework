"""Explicit pytest worker for checking stateful examples against one edited binding."""

from dataclasses import replace
import json
from pathlib import Path
import sys
from unittest.mock import patch

import pytest

from terp.cli.rule_condition_examples import _condition
from terp.cli.rule_example_values import _comparable_values
from terp.cli.rule_kinds import unhandled_kind
from terp.core import SoftDeleteMixin
from terp.core._commit_validation import commit_validation
from terp.core._rule_invariants import BoundInvariant
from terp.core._rule_transitions import BoundTransitions
from terp.core.errors import AppError
from terp.core.rules import example_content_hash


#: The bindings whose decision a run can edit. A field lock judges again at commit, against the
#: declared binding, so an edit of its first judgement alone would look like a surviving one.
_BINDINGS = {"invariant": BoundInvariant, "transitions": BoundTransitions}


def _attribute_names(node, names):
    if node["op"] == "col":
        return {**node, "name": names[node["name"]]}
    return {
        k: _attribute_names(v, names) if isinstance(v, dict) else v
        for k, v in node.items()
    }


def _edited(binding, body):
    rule = binding.rule
    if isinstance(binding, BoundTransitions):
        moves = {
            (m["from"], m["to"]): rule.moves[m["from"], m["to"]]
            if "permission" in m
            else None
            for m in body["moves"]
        }
        return replace(binding, rule=replace(rule, moves=moves))
    names = {column.name: attr for attr, column in binding.columns.items()}
    return replace(
        binding,
        rule=replace(
            rule, condition=_condition(_attribute_names(body["condition"], names))
        ),
    )


def _observation(apply, binding, session, state):
    try:
        return apply(binding, session, state)
    except AppError as exc:
        return (exc.code, exc.details)


def _matches_operation(example, session, state):
    operation = example["operation"]
    if state.has_identity == (operation == "create"):
        return False
    archive = False
    if state.has_identity and isinstance(state.object, SoftDeleteMixin):
        old, new = commit_validation.rule_input(session, state, "deleted_at")
        archive = old is None and new is not None
    if archive != (operation == "archive"):
        return False
    columns = {c.name: c for c in state.mapper.local_table.columns}
    for position, fields in enumerate((example.get("before", {}), example["changes"])):
        typed = _comparable_values(fields, columns, request=bool(position))
        if typed.keys() != fields.keys():
            return False
        for name, value in typed.items():
            attr = state.mapper.get_property_by_column(columns[name]).key
            if commit_validation.rule_input(session, state, attr)[position] != value:
                return False
    return True


class OperationProbe:
    def __init__(self, request):
        if request["kind"] not in _BINDINGS:
            raise unhandled_kind(request, "The operation replay")
        self.request = request
        self.cases = {}
        self.rows = {}
        self.exercised = set()
        self.changed = set()

    def pytest_collection_modifyitems(self, config, items):
        """Keep only parameters containing exactly one recorded example of this rule."""
        selected, rest = [], []
        for item in items:
            params = getattr(getattr(item, "callspec", None), "params", {})
            matches = [
                p
                for p in params.values()
                if isinstance(p, dict)
                and p.get("ruleId") == self.request["id"]
                and p.get("id") in self.request["examples"]
                and p == self.request["examples"][p["id"]]
            ]
            if (
                len(matches) == 1
                and example_content_hash(matches[0]) == matches[0]["contentHash"]
            ):
                self.cases[item.nodeid] = matches[0]["id"]
                selected.append(item)
            else:
                rest.append(item)
        config.hook.pytest_deselected(items=rest)
        items[:] = selected

    @pytest.hookimpl(hookwrapper=True)
    def pytest_runtest_call(self, item):
        cls = _BINDINGS[self.request["kind"]]
        original = cls.apply
        body = self.request["body"]

        def apply(binding, session, state):
            if (
                binding.rule.id != self.request["id"]
                or binding.record()["contentHash"] != self.request["hash"]
            ):
                return original(binding, session, state)
            example = self.request["examples"][self.cases[item.nodeid]]
            if not _matches_operation(example, session, state):
                return original(binding, session, state)
            self.exercised.add(item.nodeid)
            if body is None:
                return original(binding, session, state)
            # Both validators read the same pending row. Propagate the edited
            # decision through the real service, including its typed refusal.
            baseline = _observation(original, binding, session, state)
            try:
                changed = original(_edited(binding, body), session, state)
            except AppError as exc:
                if baseline != (exc.code, exc.details):
                    self.changed.add(item.nodeid)
                raise
            if baseline != changed:
                self.changed.add(item.nodeid)
            return changed

        with patch.object(cls, "apply", apply):
            yield

    @pytest.hookimpl(hookwrapper=True)
    def pytest_runtest_makereport(self, item, call):
        report = (yield).get_result()
        row = self.rows.setdefault(item.nodeid, {"example": self.cases[item.nodeid]})
        if (
            report.when == "call"
            and report.failed
            and call.excinfo
            and call.excinfo.errisinstance((AssertionError, pytest.fail.Exception))
        ):
            row["call"] = "assertion"
        else:
            row[report.when] = report.outcome
        row["exercised"] = item.nodeid in self.exercised
        row["decisionChanged"] = item.nodeid in self.changed


def run(request_path, output_path):
    request = json.loads(Path(request_path).read_text(encoding="utf-8"))
    probe = OperationProbe(request)
    sys.path.insert(0, str(Path.cwd()))
    code = pytest.main(
        ["-q", "-o", "addopts=", "--", *request["tests"]], plugins=[probe]
    )
    Path(output_path).write_text(
        json.dumps({"exit": int(code), "tests": probe.rows}), encoding="utf-8"
    )
