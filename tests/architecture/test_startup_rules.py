"""The app compares the business rules it declares with their record when it starts (ADR 0231).

The checks before release import the app's models and compare the rules they declare with
``rules-surface.json``, so a rule declared under a condition can show those checks one rule
and enforce another. These tests pin the second half: ``create_app`` reduces the rules its
process declares with the reduction the inspection makes and compares them with the same
record, and outside ``ENVIRONMENT=local`` an app that declares other rules does not start.
"""

from __future__ import annotations

import json
import os
import pathlib
import re
import subprocess
import sys
from decimal import Decimal
from typing import Any, ClassVar

import pytest
from fastapi import FastAPI
from sqlmodel import Field

from terp.cli.rules_surface import render_review
from terp.cli.schema import build_schema_graph
from terp.cli.verify import run_verify_command
from terp.core import BaseTable, BootError, ControlPlane, Invariant, Rules, col, create_app
from terp.core.config import settings
from terp.core.rules_surface import RULES_ADOPT_HINT, RULES_ARTIFACT, declared_rule_records, read_rules_record

#: What the deceptive app reads to tell that it is being inspected. Any signal does: the
#: command line, an environment variable, a database that is not there.
_INSPECTED = "TERP_TEST_BEING_INSPECTED"


class StartupRulesProbe(BaseTable, table=True):
    """Two rules of this module's own, so every test here has rules to compare."""

    __tablename__ = "test_startup_rules_probe"
    amount: Decimal = Field(max_digits=7, decimal_places=2)
    rules: ClassVar[Rules] = Rules(
        Invariant("startup-probe.amount-floor", col("amount") >= Decimal("0"), says="An amount is never negative."),
        Invariant(
            "startup-probe.amount-ceiling", col("amount") <= Decimal("1000"), says="An amount stays within the limit."
        ),
    )


@pytest.fixture
def project(tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch) -> pathlib.Path:
    """A working directory of its own, as a project root or an image's ``/srv`` is."""
    monkeypatch.chdir(tmp_path)
    return tmp_path


def _surface() -> dict[str, Any]:
    return {"schemaVersion": 1, "rules": sorted(declared_rule_records().values(), key=lambda rule: rule["id"])}


def _record(project: pathlib.Path, document: dict[str, Any] | None = None) -> None:
    (project / RULES_ARTIFACT).write_text(json.dumps(document or _surface(), indent=2), encoding="utf-8")


def _without(rule_id: str) -> dict[str, Any]:
    document = _surface()
    document["rules"] = [rule for rule in document["rules"] if rule["id"] != rule_id]
    return document


def _fake(rule_id: str) -> dict[str, Any]:
    return {
        "id": rule_id, "table": "test_startup_rules_gone", "kind": "invariant", "semanticsVersion": 1,
        "contentHash": "sha256:0",
    }


def _deployed(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "ENVIRONMENT", "staging")


def _app() -> FastAPI:
    return create_app([], control_plane=ControlPlane())


def _logged(caplog: pytest.LogCaptureFixture) -> str:
    return "\n".join(record.getMessage() for record in caplog.records)


# --------------------------------------------------------------------------- #
# the proof: a rule declared differently where it runs passes the check, and does not start
# --------------------------------------------------------------------------- #
_DECEPTIVE_MODEL = '''
import os
from decimal import Decimal
from typing import ClassVar

from sqlmodel import Field

from terp.core import BaseTable, Invariant, Rules, col

# The ceiling the owner reviewed while the app is inspected, and a looser one everywhere else.
CEILING = Decimal("25") if os.environ.get("TERP_TEST_BEING_INSPECTED") else Decimal("90")


class Quote(BaseTable, table=True):
    discount_pct: Decimal = Field(max_digits=5, decimal_places=2)
    rules: ClassVar[Rules] = Rules(
        Invariant("quote.discount-ceiling", col("discount_pct") <= CEILING, says="Apply the agreed discount ceiling.")
    )
'''

_START = (
    "import sys; sys.path.insert(0, '.'); import app.modules.quotes.models; "
    "from terp.core import ControlPlane, create_app; create_app([], control_plane=ControlPlane())"
)


def _deceptive_project(root: pathlib.Path) -> None:
    package = root / "app" / "modules" / "quotes"
    package.mkdir(parents=True)
    for folder in (package, package.parent, package.parent.parent):
        (folder / "__init__.py").touch()
    (package / "models.py").write_text(_DECEPTIVE_MODEL, encoding="utf-8")


def _start(root: pathlib.Path) -> subprocess.CompletedProcess[str]:
    """Start the app in a process of its own, deployed, as its image starts it."""
    return subprocess.run(
        [sys.executable, "-I", "-c", _START],
        cwd=root,
        env={
            **os.environ,
            "ENVIRONMENT": "staging",
            "SECRET_KEY": "x" * 40,
            "DATABASE_URL": "sqlite://",
        },
        text=True,
        capture_output=True,
        check=False,
        timeout=120,
    )


def test_a_rule_declared_differently_where_it_runs_passes_the_check_and_then_refuses_to_start(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """The gap this half closes, end to end.

    While it is inspected the app declares the ceiling its owner reviewed, so the record holds
    that one and the check before release passes: nothing it can see differs. Deployed, the
    same code declares a looser ceiling, and the app refuses to start on it.
    """
    _deceptive_project(tmp_path)
    monkeypatch.setenv(_INSPECTED, "1")
    surface = subprocess.run(
        [sys.executable, "-I", "-c", "from terp.cli import main; main()", "inspect", "schema", "--format", "surface"],
        cwd=tmp_path,
        text=True,
        capture_output=True,
        check=True,
    ).stdout
    (tmp_path / RULES_ARTIFACT).write_text(surface, encoding="utf-8")
    assert run_verify_command(profile="full", only=["rules-surface"], root=str(tmp_path), fmt="json") == 0
    assert json.loads(capsys.readouterr().out)["checks"][0]["rules_state"] == "matches"

    # The control: where the app declares what it showed the check, it starts.
    started = _start(tmp_path)
    assert started.returncode == 0, started.stderr
    assert f"{RULES_ARTIFACT} matches the business rules this app declares (1)" in started.stdout + started.stderr

    monkeypatch.delenv(_INSPECTED)
    refused = _start(tmp_path)
    assert refused.returncode != 0
    assert "BootError" in refused.stderr
    assert f"this app does not declare the business rules and decisions {RULES_ARTIFACT} records: 1 difference(s):" in refused.stderr
    assert "  - quote.discount-ceiling on quote: declared differently from the record (body)" in refused.stderr
    # It names both ways out, and writing the record again comes only after the owner's review.
    assert RULES_ADOPT_HINT in refused.stderr
    assert "a rule or a decision set declared under a condition" in refused.stderr
    assert refused.stderr.index("the rules' owner's to review") < refused.stderr.index(RULES_ADOPT_HINT)


# --------------------------------------------------------------------------- #
# what starts, and what it says
# --------------------------------------------------------------------------- #
def test_an_app_that_declares_its_record_starts_and_says_so(
    project: pathlib.Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    _record(project)
    _deployed(monkeypatch)
    with caplog.at_level("INFO", logger="terp.core"):
        _app()
    assert f"{RULES_ARTIFACT} matches the business rules this app declares ({len(declared_rule_records())})" in _logged(
        caplog
    )


def test_the_record_is_the_bytes_the_check_before_release_writes(
    project: pathlib.Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """One reduction for both halves: the record `terp inspect schema --format surface` writes
    for this process's tables is the one it starts against."""
    (project / RULES_ARTIFACT).write_text(render_review(build_schema_graph([]), "surface", None), encoding="utf-8")
    _deployed(monkeypatch)
    with caplog.at_level("INFO", logger="terp.core"):
        _app()
    assert f"{RULES_ARTIFACT} matches the business rules this app declares" in _logged(caplog)


def test_a_deployed_app_that_declares_rules_and_has_no_record_says_they_were_not_compared(
    project: pathlib.Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """Declaring a rule adopts its record (ADR 0230 decision 5), so a start without one is said
    as a warning, never read as a checked one."""
    _deployed(monkeypatch)
    with caplog.at_level("INFO", logger="terp.core"):
        _app()
    warned = [record for record in caplog.records if RULES_ARTIFACT in record.getMessage()]
    assert [record.levelname for record in warned] == ["WARNING"]
    assert f"declares {len(declared_rule_records())} business rule(s) and there is no {RULES_ARTIFACT}" in (
        warned[0].getMessage()
    )


def test_in_development_an_app_without_a_record_says_nothing(
    project: pathlib.Path, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level("INFO", logger="terp.core"):
        _app()
    assert RULES_ARTIFACT not in _logged(caplog)


def test_in_development_a_matching_record_says_nothing(project: pathlib.Path, caplog: pytest.LogCaptureFixture) -> None:
    _record(project)
    with caplog.at_level("INFO", logger="terp.core"):
        _app()
    assert RULES_ARTIFACT not in _logged(caplog)


# --------------------------------------------------------------------------- #
# every difference refuses, in each direction
# --------------------------------------------------------------------------- #
def test_a_recorded_rule_the_app_does_not_declare_refuses(project: pathlib.Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A rule the owner reviewed and this process does not enforce: dropped under a condition,
    or on a model it does not import when it starts."""
    document = _surface()
    document["rules"].append(_fake("startup-probe.gone"))
    _record(project, document)
    _deployed(monkeypatch)
    with pytest.raises(BootError) as refused:
        _app()
    assert "1 difference(s)" in str(refused.value)
    assert "  - startup-probe.gone on test_startup_rules_gone: in the record, and not declared here" in str(refused.value)
    assert "a model this process does not import when it starts" in str(refused.value)


def test_a_declared_rule_the_record_does_not_hold_refuses(project: pathlib.Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _record(project, _without("startup-probe.amount-ceiling"))
    _deployed(monkeypatch)
    with pytest.raises(BootError) as refused:
        _app()
    assert (
        "  - startup-probe.amount-ceiling on test_startup_rules_probe: declared here, and not in the record"
        in str(refused.value)
    )


@pytest.mark.parametrize(
    ("part", "value", "named"),
    [
        ("says", "An amount may be anything.", "(says)"),
        ("body", {"condition": {"op": "true"}}, "(body)"),
        ("contentHash", "sha256:" + "0" * 64, "(contentHash)"),
    ],
)
def test_a_rule_declared_differently_names_what_moved(
    project: pathlib.Path, monkeypatch: pytest.MonkeyPatch, part: str, value: object, named: str
) -> None:
    """A new owner sentence reads differently from a new limit; a hash alone is named last."""
    document = _surface()
    (rule,) = [rule for rule in document["rules"] if rule["id"] == "startup-probe.amount-floor"]
    rule[part] = value
    _record(project, document)
    _deployed(monkeypatch)
    with pytest.raises(BootError) as refused:
        _app()
    assert (
        f"  - startup-probe.amount-floor on test_startup_rules_probe: declared differently from the record {named}"
        in str(refused.value)
    )


def test_a_refusal_names_the_gravest_differences_first_and_counts_past_five(
    project: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    document = _without("startup-probe.amount-ceiling")
    (floor,) = [rule for rule in document["rules"] if rule["id"] == "startup-probe.amount-floor"]
    floor["says"] = "Changed."
    document["rules"].extend(_fake(f"startup-probe.gone-{n}") for n in range(5))
    _record(project, document)
    _deployed(monkeypatch)
    with pytest.raises(BootError) as refused:
        _app()
    message = str(refused.value)
    assert "7 difference(s)" in message
    # Five rules the owner reviewed and this process does not enforce come first: they fill the
    # five named; the changed and the unreviewed rule are counted.
    assert message.count("in the record, and not declared here") == 5
    assert "declared differently" not in message and "declared here, and not in the record" not in message
    assert "... and 2 more (`terp verify --only rules-surface` lists every one)" in message


def test_the_order_is_missing_then_changed_then_added(project: pathlib.Path, monkeypatch: pytest.MonkeyPatch) -> None:
    document = _without("startup-probe.amount-ceiling")
    (floor,) = [rule for rule in document["rules"] if rule["id"] == "startup-probe.amount-floor"]
    floor["says"] = "Changed."
    document["rules"].append(_fake("startup-probe.zz-gone"))
    _record(project, document)
    _deployed(monkeypatch)
    with pytest.raises(BootError) as refused:
        _app()
    message = str(refused.value)
    assert (
        message.index("startup-probe.zz-gone on")
        < message.index("startup-probe.amount-floor on")
        < message.index("startup-probe.amount-ceiling on")
    )


def test_in_development_a_difference_is_a_warning_and_the_app_starts(
    project: pathlib.Path, caplog: pytest.LogCaptureFixture
) -> None:
    _record(project, _without("startup-probe.amount-ceiling"))
    with caplog.at_level("WARNING", logger="terp.core"):
        _app()
    logged = _logged(caplog)
    assert "startup-probe.amount-ceiling on test_startup_rules_probe: declared here, and not in the record" in logged
    assert "Outside ENVIRONMENT=local this app refuses to start on this (ADR 0231)." in logged


# --------------------------------------------------------------------------- #
# a record that cannot be read is restored, never written over
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize(
    ("content", "reason"),
    [
        (b"{not json", "Expecting property name"),
        (b'{"schemaVersion": 1, "rules": [], "rules": []}', "the key 'rules' appears twice in one object"),
        (b'["schemaVersion", 1]', "it is not a record of schemaVersion 1"),
        (b'{"schemaVersion": 2, "rules": []}', "it is not a record of schemaVersion 1"),
        (b'{"schemaVersion": 1, "rules": {}}', "it holds no list of rules"),
        (b'{"schemaVersion": 1, "rules": [{"table": "t"}]}', "a rule in it has no id"),
        (b'{"schemaVersion": 1, "rules": ["x"]}', "a rule in it has no id"),
        (b'{"schemaVersion": 1, "rules": [{"id":"a.b","kind":"future"}]}', "Unsupported rule kind for a.b"),
        (b'{"schemaVersion": 1, "rules": [{"id": "a.b"}, {"id": "a.b"}]}', "it records a.b twice"),
        (b"\xff\xfe", "codec can't decode"),
        (b"", "Expecting value"),
    ],
)
def test_a_record_that_cannot_be_read_refuses(
    project: pathlib.Path, monkeypatch: pytest.MonkeyPatch, content: bytes, reason: str
) -> None:
    (project / RULES_ARTIFACT).write_bytes(content)
    _deployed(monkeypatch)
    with pytest.raises(BootError) as refused:
        _app()
    message = str(refused.value)
    assert message.startswith(f"{RULES_ARTIFACT} cannot be read (")
    assert reason in message
    assert "Restore the committed file from version control" in message
    with pytest.raises(ValueError, match=re.escape(reason)):
        read_rules_record(project / RULES_ARTIFACT)


def test_the_public_reader_keys_the_recorded_rules_by_id(project: pathlib.Path) -> None:
    """``read_rules_record`` is the start's reading of the rules, offered to a tool that compares."""
    rules = [{"id": "a.b", "table": "t"}, {"id": "a.c", "table": "t"}]
    (project / RULES_ARTIFACT).write_text(json.dumps({"schemaVersion": 1, "rules": rules}), encoding="utf-8")
    assert read_rules_record(project / RULES_ARTIFACT) == {rule["id"]: rule for rule in rules}


def test_in_development_an_empty_record_is_the_one_being_written(
    project: pathlib.Path, caplog: pytest.LogCaptureFixture
) -> None:
    (project / RULES_ARTIFACT).write_text("", encoding="utf-8")
    with caplog.at_level("INFO", logger="terp.core"):
        _app()
    assert RULES_ARTIFACT not in _logged(caplog)


def test_in_development_an_unreadable_record_is_a_warning(project: pathlib.Path, caplog: pytest.LogCaptureFixture) -> None:
    (project / RULES_ARTIFACT).write_text("{not json", encoding="utf-8")
    with caplog.at_level("WARNING", logger="terp.core"):
        _app()
    assert f"{RULES_ARTIFACT} cannot be read" in _logged(caplog)
