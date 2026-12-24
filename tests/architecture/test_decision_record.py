"""A module's decision set is in the reviewed record, its app compares it when it starts, and
its owner accepts each decision made in code (ADR 0234).

ADR 0233 made a module say which business decisions its owner reviews. These tests pin the
record half: ``rules-surface.json`` names each module's level and each decision a
declaration-first module makes, the ``rules-surface`` check and the app's start compare them
like rules, and ``rules-approvals`` asks the owner to accept each revision of a decision made
in code and to retire one that leaves review.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import pathlib
import shutil
import subprocess
import sys
from types import SimpleNamespace
from typing import Any

import pytest

from terp.cli.decisions import composed_decisions
from terp.cli.rules_surface import _decisions_of, _index, render_review, verify_surface
from terp.core import BootError, ControlPlane, Custom, Decisions, ModuleSpec, Policy, create_app
from terp.core.config import settings
from terp.core.decisions import decision_surface
from terp.core.operations import OperationDefinition
from terp.core.rules_surface import (
    RULES_ARTIFACT,
    declared_decision_records,
    declared_rule_records,
    decision_differences,
    read_decisions_record,
    rule_differences,
    startup_rules_refusal,
)

from .test_rule_approvals import check, commit, decision, init, record
from .test_rules_surface_review import cli, fixture_rules, graph, write_model

ESTIMATE = OperationDefinition("quotes.estimate", "Estimate a quote's freight")
CEILING = "quote.discount-ceiling"


def freight_for(weight: int) -> int:
    return weight * 2


def rush_for(weight: int) -> int:
    return weight * 3


FREIGHT = Custom("quotes.freight", says="Freight is twice the weight.", operation=ESTIMATE, implementation=freight_for)
RESTATED = Custom("quotes.freight", says="Freight doubles with weight.", operation=ESTIMATE, implementation=freight_for)
RUSH = Custom("quotes.rush", says="A rush order costs three times the weight.", operation=ESTIMATE, implementation=rush_for)


def spec(name: str, decisions: Decisions | None) -> SimpleNamespace:
    """What the record reads of a composed module: its name and its set."""
    return SimpleNamespace(name=name, decisions=decisions)


def envelope_digest(record: dict[str, Any]) -> str:
    """The contract's revision, computed here without the framework's encoder."""
    payload = {key: value for key, value in record.items() if key != "contentHash"}
    encoded = json.dumps(
        {"schemaVersion": 1, "subject": "decision", "record": payload},
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    )
    return "sha256:" + hashlib.sha256(encoded.encode("utf-8")).hexdigest()


# --------------------------------------------------------------------------- #
# the record
# --------------------------------------------------------------------------- #
def test_the_record_names_each_set_and_each_decision_a_declaration_first_module_makes():
    surface = decision_surface(
        [
            spec("zeta", Decisions.selective()),
            spec("quotes", Decisions(CEILING, FREIGHT)),
            spec("plain", None),
            spec("legacy", Decisions.code_only()),
        ]
    )
    assert surface["modules"] == [
        {"name": "legacy", "level": "code-only"},
        {"name": "quotes", "level": "declaration-first"},
        {"name": "zeta", "level": "selective"},
    ]
    rule, custom = surface["decisions"]
    assert rule == {"id": CEILING, "module": "quotes", "kind": "rule"}
    assert custom == {
        "id": "quotes.freight",
        "module": "quotes",
        "kind": "custom",
        "says": "Freight is twice the weight.",
        "operation": "quotes.estimate",
        "implementation": f"{__name__}:freight_for",
        "contentHash": envelope_digest(custom),
    }
    # A module with no set adds nothing, and a selective one names no decision.
    assert decision_surface([spec("plain", None)]) == {}
    assert decision_surface([spec("zeta", Decisions.selective())]) == {
        "modules": [{"name": "zeta", "level": "selective"}]
    }
    # The whole document is the contract's, and the reader holds its parts to each other.
    document = {"schemaVersion": 1, "rules": fixture_rules(), **surface}
    sets = _decisions_of(document, _index(document))
    assert sets.decisions["quotes.freight"] == custom and sets.modules["zeta"]["level"] == "selective"


def test_a_decisions_revision_is_its_sentence_operation_implementation_and_module():
    record = FREIGHT.surface_record("quotes")
    # The place the code is written is the view's, never the revision's: moving the code
    # within its file, or changing what it does, leaves the revision as it was.
    assert "source" not in record and "source" in FREIGHT.record()
    revisions = {
        record["contentHash"],
        RESTATED.surface_record("quotes")["contentHash"],
        FREIGHT.surface_record("orders")["contentHash"],
        Custom("quotes.freight", says=FREIGHT.says, operation=OperationDefinition("quotes.quote", "Quote"),
               implementation=freight_for).surface_record("quotes")["contentHash"],
        Custom("quotes.freight", says=FREIGHT.says, operation=ESTIMATE,
               implementation=rush_for).surface_record("quotes")["contentHash"],
    }
    assert len(revisions) == 5


# --------------------------------------------------------------------------- #
# the start comparison
# --------------------------------------------------------------------------- #
@pytest.fixture
def project(tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch) -> pathlib.Path:
    monkeypatch.chdir(tmp_path)
    return tmp_path


def _record(project: pathlib.Path, specs: list[SimpleNamespace], **extra: Any) -> None:
    rules = sorted(declared_rule_records().values(), key=lambda rule: rule["id"])
    document = {"schemaVersion": 1, "rules": rules, **decision_surface(specs), **extra}
    (project / RULES_ARTIFACT).write_text(json.dumps(document, indent=2), encoding="utf-8")


SETS = [spec("quotes", Decisions(CEILING, FREIGHT)), spec("zeta", Decisions.selective())]


def test_an_app_whose_sets_match_its_record_starts_and_says_so(project, caplog):
    _record(project, SETS)
    with caplog.at_level(logging.INFO, logger="terp.core"):
        assert startup_rules_refusal(local=False, specs=SETS) is None
    assert "and the decision sets of 2 module(s)" in caplog.text


def test_a_set_the_record_does_not_hold_refuses_to_start(project):
    _record(project, [])
    refusal = startup_rules_refusal(local=False, specs=SETS)
    assert refusal is not None
    assert "this app does not declare the business rules and decisions rules-surface.json records" in refusal
    assert "  - module quotes: declares a declaration-first decision set here, and the record holds none" in refusal
    assert "  - quotes.freight of module quotes: named here, and not in the record" in refusal
    assert "a rule or a decision set declared under a condition" in refusal


def test_a_recorded_set_the_app_does_not_declare_refuses_to_start(project):
    _record(project, SETS)
    refusal = startup_rules_refusal(local=False, specs=[])
    assert "  - module quotes: its declaration-first decision set is in the record, and it declares none here" in refusal
    assert f"  - {CEILING} of module quotes: a decision in the record, and not named here" in refusal


def test_a_set_declared_differently_names_what_moved_gravest_first(project):
    _record(project, SETS)
    now = [spec("quotes", Decisions(CEILING, RESTATED, RUSH)), spec("zeta", Decisions.code_only())]
    refusal = startup_rules_refusal(local=False, specs=now)
    lines = [line for line in refusal.splitlines() if line.startswith("  - ")]
    assert lines == [
        "  - quotes.freight of module quotes: named differently from the record (says)",
        "  - module zeta: selective in the record, code-only here",
        "  - quotes.rush of module quotes: named here, and not in the record",
    ]
    # Each half can be asked alone, and agreement is no line at all.
    assert decision_differences(declared_decision_records(SETS), declared_decision_records(now)) == [
        line.removeprefix("  - ") for line in lines
    ]
    assert decision_differences(declared_decision_records(SETS), declared_decision_records(SETS)) == []
    rules = declared_rule_records()
    assert rule_differences(rules, rules) == []


def test_in_development_a_difference_in_a_set_is_a_warning(project, caplog):
    _record(project, [])
    with caplog.at_level(logging.WARNING, logger="terp.core"):
        assert startup_rules_refusal(local=True, specs=SETS) is None
    assert "module quotes: declares a declaration-first decision set here" in caplog.text


def test_a_deployed_app_with_sets_and_no_record_says_they_were_not_compared(project, caplog):
    with caplog.at_level(logging.WARNING, logger="terp.core"):
        assert startup_rules_refusal(local=False, specs=SETS) is None
    assert "and the decision sets of 2 module(s) and there is no rules-surface.json" in caplog.text


@pytest.mark.parametrize(
    "extra,reason",
    [
        ({"modules": "quotes"}, "it holds no list of modules"),
        ({"decisions": [{"module": "quotes"}]}, "a decision in it has no id"),
        (
            {"modules": [{"name": "zeta", "level": "selective"}, {"name": "zeta", "level": "code-only"}]},
            "it records module zeta twice",
        ),
        ({"decisions": [{"id": CEILING}, {"id": CEILING}]}, f"it records decision {CEILING} twice"),
    ],
)
def test_a_set_that_cannot_be_read_refuses(project, extra, reason):
    _record(project, [], **extra)
    refusal = startup_rules_refusal(local=False, specs=SETS)
    assert refusal.startswith(f"{RULES_ARTIFACT} cannot be read ({reason})")
    with pytest.raises(ValueError, match=reason):
        read_decisions_record(project / RULES_ARTIFACT)


def test_create_app_compares_the_sets_it_composed(project, monkeypatch):
    """The wiring: the sets ``create_app`` compares are the modules it was given."""
    _record(project, [])
    monkeypatch.setattr(settings, "ENVIRONMENT", "staging")
    probe = ModuleSpec(name="decision_probe", policy=Policy.default(), decisions=Decisions.selective())
    with pytest.raises(BootError) as refused:
        create_app([probe], control_plane=ControlPlane())
    assert "module decision_probe: declares a selective decision set here, and the record holds none" in str(
        refused.value
    )


# --------------------------------------------------------------------------- #
# the review and the rules-surface check
# --------------------------------------------------------------------------- #
def _custom(key: str, says: str, module: str = "quotes") -> dict[str, Any]:
    return Custom(key, says=says, operation=ESTIMATE, implementation=freight_for).surface_record(module)


@pytest.mark.parametrize(
    "change,problem",
    [
        ({"modules": [{"name": "quotes", "level": "declaration-first"}, {"name": "quotes", "level": "selective"}]},
         "Duplicate decision set of module quotes"),
        ({"decisions": [{"id": CEILING, "module": "quotes", "kind": "rule"},
                        {"id": CEILING, "module": "zeta", "kind": "rule"}]}, f"Duplicate decision ID {CEILING}"),
        ({"decisions": [{"id": CEILING, "module": "zeta", "kind": "rule"}]},
         "which the record does not hold as declaration-first"),
        ({"decisions": [{"id": "quote.gone", "module": "quotes", "kind": "rule"}]}, "holds no rule by that ID"),
        ({"decisions": [_custom(CEILING, "Made in code.")]}, "holds a rule by that ID"),
        ({"decisions": [{**_custom("quotes.freight", "Twice."), "says": "Thrice."}]},
         "content hash that disagrees with its record"),
    ],
)
def test_a_record_whose_sets_disagree_with_themselves_is_not_compared(tmp_path, change, problem):
    document = {
        "schemaVersion": 1,
        "rules": fixture_rules(),
        "modules": [{"name": "quotes", "level": "declaration-first"}, {"name": "zeta", "level": "selective"}],
        **change,
    }
    with pytest.raises(ValueError, match=problem):
        _decisions_of(document, _index(document))
    (tmp_path / RULES_ARTIFACT).write_text(json.dumps(document), encoding="utf-8")
    code, message, result = verify_surface(tmp_path, "note: ")
    assert code == 1 and result["rules_state"] == "unreadable" and problem in message


def test_the_owner_reads_each_change_to_a_set(tmp_path):
    rules = fixture_rules()
    ceiling, *others = rules
    before = tmp_path / "before.json"

    def review(previous_rules, previous, current_rules, current, fmt="json"):
        before.write_text(render_review(graph(previous_rules), "surface", None, decision_surface(previous)))
        text = render_review(graph(current_rules), fmt, str(before), decision_surface(current))
        return json.loads(text) if fmt == "json" else text

    # A sentence, an operation's code and a module of its own; a new decision; a new level.
    result = review(
        rules, [spec("quotes", Decisions(CEILING, FREIGHT)), spec("zeta", Decisions.selective())],
        rules, [spec("quotes", Decisions(CEILING, RESTATED, RUSH)), spec("zeta", Decisions.code_only())],
    )
    assert result["rule_changes"] == []
    assert result["module_changes"] == [{"name": "zeta", "before": "selective", "after": "code-only"}]
    freight, rush = result["decision_changes"]
    assert freight["before"]["contentHash"] != freight["after"]["contentHash"]
    assert freight["details"] == ["Owner sentence: Freight is twice the weight. → Freight doubles with weight."]
    assert rush["before"] is None and rush["details"] == [
        "Added, made in code by module quotes: A rush order costs three times the weight.",
        f"Made by operation quotes.estimate in {__name__}:rush_for.",
    ]

    # The margin calculation moved to code under the same id.
    moved = Custom(CEILING, says="The ceiling is checked in code.", operation=ESTIMATE, implementation=freight_for)
    result = review(rules, [spec("quotes", Decisions(CEILING))], others, [spec("quotes", Decisions(moved))])
    (change,) = result["decision_changes"]
    assert change["details"][0] == "Now made in custom code: The ceiling is checked in code."
    assert [c["id"] for c in result["rule_changes"]] == [CEILING]
    # And back to a declared rule.
    result = review(others, [spec("quotes", Decisions(moved))], rules, [spec("quotes", Decisions(CEILING))])
    assert result["decision_changes"][0]["details"] == [
        "Now made by a declared rule, no longer in custom code. Previously: The ceiling is checked in code."
    ]

    # A decision removed from review, and a module returned to a lower level, all at once.
    text = review(
        rules, [spec("quotes", Decisions(CEILING, FREIGHT))], rules, [spec("quotes", Decisions.selective())], "text"
    )
    assert "The owner of each changed rule" not in text
    assert "The owner of each module reviews these changes to its decision set." in text
    assert "Module quotes: declaration-first → selective" in text
    assert f"{CEILING}\n  No longer tracked as a decision of module quotes." in text
    assert "No longer tracked: a decision of module quotes made in code. Previously: Freight is twice" in text

    # A module that names its decisions for the first time, and one that moves a decision.
    result = review(
        rules, [spec("orders", Decisions(FREIGHT))],
        rules, [spec("orders", Decisions()), spec("quotes", Decisions(CEILING, FREIGHT))],
    )
    assert result["module_changes"] == [{"name": "quotes", "before": None, "after": "declaration-first"}]
    tracked, freight = result["decision_changes"]
    assert tracked["details"] == ["Tracked as a decision of module quotes, made by its declared rule."]
    assert freight["details"] == ["Module: orders → quotes"]
    text = review(rules, [], rules, [spec("quotes", Decisions.selective())], "text")
    assert "Module quotes: no decision set → selective" in text
    assert review(rules, SETS, rules, SETS, "text") == "The recorded business rules match."


FIXTURE = pathlib.Path(__file__).resolve().parents[1] / "fixtures/decisions"


def test_the_record_holds_the_sets_of_the_modules_the_app_composes(tmp_path, monkeypatch):
    root = tmp_path / "project"
    shutil.copytree(FIXTURE, root)
    forget = [name for name in sys.modules if name.startswith("decision_fixture_app")]
    monkeypatch.setattr(sys, "path", list(sys.path))
    for name in forget:
        monkeypatch.delitem(sys.modules, name)
    try:
        surface = composed_decisions(root, "decision_fixture_app.main:build")
    finally:
        for name in [name for name in sys.modules if name.startswith("decision_fixture_app")]:
            del sys.modules[name]
    # Only orders declares a set: price_list and the mounted status module declare none.
    assert surface["modules"] == [{"name": "orders", "level": "declaration-first"}]
    assert [(d["id"], d["kind"]) for d in surface["decisions"]] == [
        ("orders.discount-ceiling", "rule"),
        ("orders.freight-estimate", "custom"),
        ("orders.margin", "rule"),
    ]


def test_composing_the_app_for_its_record(tmp_path):
    # No factory module under the project: there is no app to compose, and no set to record.
    assert composed_decisions(tmp_path, "app.main:build") == {}
    package = tmp_path / "refusing_factory_app"
    package.mkdir()
    (package / "__init__.py").touch()
    (package / "main.py").write_text("def build():\n    raise RuntimeError('no database here')\n", encoding="utf-8")
    try:
        with pytest.raises(ValueError, match=r"could not be composed \(RuntimeError: no database here\)"):
            composed_decisions(tmp_path, "refusing_factory_app.main:build")
    finally:
        for name in [name for name in sys.modules if name.startswith("refusing_factory_app")]:
            del sys.modules[name]
        sys.path.remove(str(tmp_path.resolve()))


# --------------------------------------------------------------------------- #
# the whole path: a project's record, its start, and its owner's decisions
# --------------------------------------------------------------------------- #
_MODULE = '''
from fastapi import APIRouter

from terp.core import BaseSchema, BaseService, BaseUpdateSchema, Custom, Decisions, ModuleSpec, Policy
from terp.core.operations import OperationDefinition
from terp.core.routing import operation

from app.modules.quotes.models import Quote

ESTIMATE = OperationDefinition("quotes.estimate", "Estimate a quote's freight")


class QuoteCreate(BaseSchema):
    pass


class QuotePatch(BaseUpdateSchema):
    pass


class Quotes(BaseService[Quote, QuoteCreate, QuotePatch]):
    model = Quote


class FreightRead(BaseSchema):
    freight: int


def freight_for(weight: int) -> int:
    return weight * 2


router = APIRouter()


@router.get("/estimate", response_model=FreightRead)
@operation(ESTIMATE)
def estimate(weight: int = 1) -> FreightRead:
    return FreightRead(freight=freight_for(weight))


FREIGHT = Custom("{custom_id}", says="{says}", operation=ESTIMATE, implementation=freight_for)

module = ModuleSpec(name="quotes", router=router, services=(Quotes,), policy=Policy.default(), decisions={decisions})
'''

_MAIN = '''
from terp.core import ControlPlane, create_app
from terp.core.operations import OperationCatalog

from app.modules.quotes.module import ESTIMATE, module


def build():
    return create_app([module], control_plane=ControlPlane(operations=OperationCatalog(operations=(ESTIMATE,))))
'''


_UNRULED = """
from decimal import Decimal
from typing import ClassVar
from sqlmodel import Field
from terp.core import BaseTable, RowAccess
class Quote(BaseTable, table=True):
    discount_pct: Decimal = Field(max_digits=5, decimal_places=2)
    row_access: ClassVar[RowAccess] = RowAccess.shared(reason="a test's quotes, read and changed by every caller")
"""


def write_app(
    root: pathlib.Path,
    decisions: str,
    says: str = "Freight is twice the weight.",
    *,
    custom_id: str = "quotes.freight",
    rule: bool = True,
) -> None:
    """A quotes module whose table declares the discount ceiling, or no rule at all."""
    write_model(root, "25")
    if not rule:
        (root / "app/modules/quotes/models.py").write_text(_UNRULED, encoding="utf-8")
    module = _MODULE.replace("{decisions}", decisions).replace("{says}", says).replace("{custom_id}", custom_id)
    (root / "app/modules/quotes/module.py").write_text(module, encoding="utf-8")
    (root / "app/main.py").write_text(_MAIN, encoding="utf-8")


def refresh(root: pathlib.Path) -> dict[str, Any]:
    surface = cli(root, "inspect", "schema", "--format", "surface")
    (root / RULES_ARTIFACT).write_text(surface, encoding="utf-8")
    return json.loads(surface)


def start(root: pathlib.Path) -> subprocess.CompletedProcess[str]:
    """Start the app in a process of its own, deployed, as its image starts it."""
    return subprocess.run(
        [sys.executable, "-I", "-c", "import sys; sys.path.insert(0, '.'); from app.main import build; build()"],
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


def test_the_record_the_cli_writes_is_the_one_the_app_starts_on(tmp_path):
    write_app(tmp_path, 'Decisions("quote.discount-ceiling", FREIGHT)')
    document = refresh(tmp_path)
    assert document["modules"] == [{"name": "quotes", "level": "declaration-first"}]
    rule, custom = document["decisions"]
    assert rule == {"id": CEILING, "module": "quotes", "kind": "rule"}
    assert custom["implementation"] == "app.modules.quotes.module:freight_for"
    assert custom["contentHash"] == envelope_digest(custom)
    code, _, result = verify_surface(tmp_path, "note: ")
    assert (code, result) == (0, {"rules_state": "matches", "rule_changes": [], "lock_changes": [],
                                  "module_changes": [], "decision_changes": []})
    started = start(tmp_path)
    assert started.returncode == 0, started.stderr
    assert "matches the business rules this app declares (1) and the decision sets of 1 module(s)" in started.stderr

    # The sentence changed in code and not in the record: red before release, refused at start.
    write_app(tmp_path, 'Decisions("quote.discount-ceiling", FREIGHT)', says="Freight doubles with weight.")
    code, message, result = verify_surface(tmp_path, "note: ")
    assert code == 1 and result["rules_state"] == "changed"
    assert result["decision_changes"][0]["details"] == [
        "Owner sentence: Freight is twice the weight. → Freight doubles with weight."
    ]
    assert "The owner of each module reviews these changes to its decision set." in message
    refused = start(tmp_path)
    assert refused.returncode != 0 and "BootError" in refused.stderr
    assert "quotes.freight of module quotes: named differently from the record (says)" in refused.stderr


def test_the_owner_accepts_a_decision_made_in_code_and_retires_one_that_leaves_review(tmp_path, capsys):
    init(tmp_path)
    root = tmp_path / "backend"
    root.mkdir()
    (root / "pyproject.toml").write_text('[tool.terp.verify]\npinned = ["rules-surface"]\n', encoding="utf-8")
    write_app(root, 'Decisions("quote.discount-ceiling", FREIGHT)')
    document = refresh(root)
    rule = document["rules"][0]
    freight = document["decisions"][1]
    accepted = {**decision(freight, "accepted"), "subject": "decision"}

    record(root, decision(rule, "accepted"))
    code, report = check(root, "release", capsys)
    assert code == 1 and report["approval_state"] == "pending"
    assert report["decision_reviews"] == [
        {"id": "quotes.freight", "contentHash": freight["contentHash"], "outcome": "accepted", "approvals": []}
    ]
    assert f"quotes.freight  accepted  {freight['contentHash']}  (decision made in code)" in report["output_tail"]
    # An acceptance of the rule under the decision's subject is not one of the decision.
    record(root, decision(rule, "accepted"), {**decision(freight, "accepted")})
    assert check(root, "release", capsys)[0] == 1
    record(root, decision(rule, "accepted"), accepted)
    code, report = check(root, "release", capsys)
    assert code == 0 and report["decision_reviews"][0]["approvals"][0]["approvedBy"] == "Example owner"
    commit(tmp_path, "Accept the rule and the freight decision")

    # The decision leaves review: its last revision is retired, by the owner.
    write_app(root, 'Decisions("quote.discount-ceiling")')
    refresh(root)
    code, report = check(root, "release", capsys)
    assert code == 1
    assert [(r["id"], r["outcome"]) for r in report["decision_reviews"] if not r["approvals"]] == [
        ("quotes.freight", "retired")
    ]
    retired = {**decision(freight, "retired"), "subject": "decision"}
    record(root, decision(rule, "accepted"), accepted, retired)
    assert check(root, "release", capsys)[0] == 0

    # A level has no approval entry: the check shows the move beside the decisions it asks for.
    write_app(root, "Decisions.selective()")
    refresh(root)
    code, report = check(root, "release", capsys)
    assert code == 0 and report["approval_state"] == "approved"
    assert "A module's level moved, which no approval entry records" in report["output_tail"]
    assert "Module quotes: declaration-first at the working base, selective now." in report["output_tail"]


def test_a_rule_moved_to_code_under_its_id_and_the_last_decision_out_of_review(tmp_path, capsys):
    init(tmp_path)
    root = tmp_path / "backend"
    root.mkdir()
    (root / "pyproject.toml").write_text('[tool.terp.verify]\npinned = ["rules-surface"]\n', encoding="utf-8")
    write_app(root, 'Decisions("quote.discount-ceiling")')
    rule = refresh(root)["rules"][0]
    record(root, decision(rule, "accepted"))
    assert check(root, "release", capsys)[0] == 0
    commit(tmp_path, "Accept the ceiling")

    # The ceiling moves to code under the same id: the owner retires the rule's revision and
    # accepts the decision's, two entries, and neither stands in for the other.
    write_app(root, "Decisions(FREIGHT)", "The ceiling is checked in code.", custom_id=CEILING, rule=False)
    document = refresh(root)
    assert document["rules"] == []
    (moved,) = document["decisions"]
    assert (moved["id"], moved["kind"]) == (CEILING, "custom")
    code, report = check(root, "release", capsys)
    assert code == 1
    assert [(r["outcome"], r["contentHash"]) for r in report["rule_reviews"]] == [("retired", rule["contentHash"])]
    assert [(r["outcome"], r["contentHash"]) for r in report["decision_reviews"]] == [
        ("accepted", moved["contentHash"])
    ]
    accepted = {**decision(moved, "accepted"), "subject": "decision"}
    record(root, decision(rule, "accepted"), decision(rule, "retired"))
    assert check(root, "release", capsys)[0] == 1
    record(root, decision(rule, "accepted"), decision(rule, "retired"), accepted)
    assert check(root, "release", capsys)[0] == 0
    commit(tmp_path, "Move the ceiling to code")

    # The module's last decision leaves review: an empty inventory still asks for its retirement.
    write_app(root, "Decisions()", rule=False)
    document = refresh(root)
    assert document["modules"] == [{"name": "quotes", "level": "declaration-first"}]
    assert "decisions" not in document
    code, report = check(root, "release", capsys)
    assert code == 1
    assert [(r["id"], r["outcome"]) for r in report["decision_reviews"] if not r["approvals"]] == [
        (CEILING, "retired")
    ]
    retired = {**decision(moved, "retired"), "subject": "decision"}
    record(root, decision(rule, "accepted"), decision(rule, "retired"), accepted, retired)
    assert check(root, "release", capsys)[0] == 0


def test_the_guide_teaches_the_record_of_a_set():
    from terp.cli import guide

    text = " ".join(guide("business-rules").split())
    for taught in ("rules-surface.json records the sets too (ADR 0234)", "composes app.main:build",
                   'with subject "decision"', "No entry approves a level"):
        assert taught in text
