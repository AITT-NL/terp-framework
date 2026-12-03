"""Explicit pytest worker for checking stateful examples against one edited binding."""

from dataclasses import replace
import json
from pathlib import Path
import sys
from unittest.mock import patch

import pytest

from terp.cli.rule_condition_examples import _condition
from terp.core._commit_validation import commit_validation
from terp.core._rule_invariants import BoundInvariant
from terp.core._rule_transitions import BoundTransitions
from terp.core.errors import AppError
from terp.core.rules import example_content_hash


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


class OperationProbe:
    def __init__(self, request):
        self.request = request
        self.request_edges = {tuple(edge) for edge in request.get("edges", ())}
        self.cases = {}
        self.rows = {}
        self.observed = set()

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
        cls = (
            BoundTransitions
            if self.request["kind"] == "transitions"
            else BoundInvariant
        )
        original = cls.apply
        body = self.request["body"]

        def apply(binding, session, state):
            if (
                binding.rule.id != self.request["id"]
                or binding.record()["contentHash"] != self.request["hash"]
            ):
                return original(binding, session, state)
            example = self.request["examples"][self.cases[item.nodeid]]
            if state.has_identity == (example["operation"] == "create"):
                return original(binding, session, state)
            if body is None:
                self.observed.add(item.nodeid)
                return original(binding, session, state)
            if cls is BoundTransitions:
                edge = commit_validation.rule_input(session, state, binding.rule.column)
                if edge not in self.request_edges:
                    return original(binding, session, state)
            # Both validators read the same pending row. Propagate the edited
            # decision through the real service, including its typed refusal.
            baseline = _observation(original, binding, session, state)
            try:
                changed = original(_edited(binding, body), session, state)
            except AppError as exc:
                if baseline != (exc.code, exc.details):
                    self.observed.add(item.nodeid)
                raise
            if baseline != changed:
                self.observed.add(item.nodeid)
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
        row["observed"] = item.nodeid in self.observed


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
