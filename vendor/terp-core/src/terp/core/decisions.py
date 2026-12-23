"""A module's business decisions: the set its owner reviews, and how far each one is trusted.

A module declares on its :class:`~terp.core.ModuleSpec` how much of its business logic the
framework executes and its owner can inspect (ADR 0233). The set is the module's, never a
table's, because a module can own decisions and no tables.

* ``Decisions("quotes.margin", Custom(...))`` is **declaration-first**: the module names
  each decision its owner reviews. A string names a rule its tables declare, which the
  framework enforces; a :class:`Custom` entry describes one made in Python, which the
  owner reads as its author's account. Every rule the module's tables declare is in it.
* ``Decisions.selective()`` mixes declared rules and code with no claim that the rules
  are the module's whole logic, which is what a module did before decision sets existed.
* ``Decisions.code_only()`` declares no rule: the module's logic is reviewed in its code.
  A level turns no rule off, so a code-only module's tables declare none.

``create_app`` holds every set it composes to the rules the module's tables declare
(:func:`decision_set_refusal`), in every environment: a set that names a rule nobody
declares, or leaves one out, is a module that says less than it does.
"""

from __future__ import annotations

import inspect
import re
import sys
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from enum import Enum
from typing import Any

from terp.core._rule_records import decision_content_hash, validate_metadata
from terp.core.operations import OperationDefinition

_ID = re.compile(r"[a-z][a-z0-9_-]*(?:\.[a-z][a-z0-9_-]*)*")


class DecisionLevel(str, Enum):
    """How much of a module's business logic the framework executes and its owner reads."""

    DECLARATION_FIRST = "declaration-first"
    SELECTIVE = "selective"
    CODE_ONLY = "code-only"


def implementation_ref(implementation: Callable[..., object]) -> str | None:
    """``module:qualname`` of a function or method importable by that name, else ``None``.

    A record names the code it describes, so the code must be reachable by its name: a
    module-level function, or a method of a module-level class. A lambda, a nested
    function or a callable object has no such name.
    """
    function = getattr(implementation, "__func__", implementation)
    if not inspect.isfunction(function):
        return None
    module, qualname = function.__module__, function.__qualname__
    if "<" in qualname or module not in sys.modules:
        return None
    found: object = sys.modules[module]
    for part in qualname.split("."):
        found = inspect.getattr_static(found, part, None)
        found = getattr(found, "__func__", found)
        if found is None:
            return None
    return f"{module}:{qualname}" if found is function else None


@dataclass(frozen=True)
class Custom:
    """A business decision made in Python: the owner reads it as described, not enforced.

    *says* is the owner's sentence, the author's account of what the code decides.
    *operation* is the declared operation of the route that makes the decision, and
    *implementation* the function or method that makes it, so a reader finds the code the
    sentence describes. The framework does not read that code: a change inside it, or in a
    helper it calls, leaves the entry as it was.
    """

    id: str
    says: str
    operation: OperationDefinition
    implementation: Callable[..., object]

    def __post_init__(self) -> None:
        validate_metadata(self.id, self.says, None)
        if not isinstance(self.operation, OperationDefinition):
            raise TypeError(
                f"Custom({self.id!r}) names its operation by the OperationDefinition the "
                "route declares, never a string, so the two cannot drift apart"
            )
        if implementation_ref(self.implementation) is None:
            raise TypeError(
                f"Custom({self.id!r}) needs a module-level function or a method of a "
                "module-level class as its implementation, so the record can name the code "
                "the sentence describes"
            )

    def record(self) -> dict[str, Any]:
        """The entry as a reader sees it, with the place its code is written."""
        # Where the code is written: a decorated function's own lines, not its wrapper's.
        code = inspect.unwrap(getattr(self.implementation, "__func__", self.implementation)).__code__
        return {
            "id": self.id,
            "kind": "custom",
            "says": self.says,
            "operation": self.operation.id,
            "implementation": implementation_ref(self.implementation),
            "source": f"{code.co_filename}:{code.co_firstlineno}",
        }

    def surface_record(self, module: str) -> dict[str, Any]:
        """The entry as ``rules-surface.json`` records it, with a revision of its own (ADR 0234).

        No source line: moving the code within its file leaves the revision as it was, and so
        does a change inside the code. A new sentence, operation or implementation is a new one.
        """
        record = {
            "id": self.id,
            "module": module,
            "kind": "custom",
            "says": self.says,
            "operation": self.operation.id,
            "implementation": implementation_ref(self.implementation),
        }
        return {**record, "contentHash": decision_content_hash(record)}


@dataclass(frozen=True, init=False)
class Decisions:
    """A module's decision set and its level.

    The module docstring says what each level asks. ``Decisions(*entries)`` is
    declaration-first. Each entry is a declared rule's id or a :class:`Custom` entry, each id
    once. ``Decisions()`` is a declaration-first module that makes no business decision yet,
    which says so rather than leaving it unsaid.
    """

    level: DecisionLevel
    entries: tuple[str | Custom, ...]

    def __init__(self, *entries: str | Custom) -> None:
        seen: set[str] = set()
        for entry in entries:
            key = entry.id if isinstance(entry, Custom) else entry
            if not isinstance(entry, (str, Custom)) or not _ID.fullmatch(key):
                raise TypeError(
                    f"Decisions takes a declared rule's id or a Custom entry, got {entry!r}"
                )
            if key in seen:
                raise ValueError(f"Decisions names {key} twice")
            seen.add(key)
        object.__setattr__(self, "level", DecisionLevel.DECLARATION_FIRST)
        object.__setattr__(self, "entries", tuple(entries))

    @classmethod
    def selective(cls) -> Decisions:
        """Declared rules and code, with no claim that the rules are the whole of it."""
        return cls._at(DecisionLevel.SELECTIVE)

    @classmethod
    def code_only(cls) -> Decisions:
        """No declared rule: the module's business logic is reviewed in its code."""
        return cls._at(DecisionLevel.CODE_ONLY)

    @classmethod
    def _at(cls, level: DecisionLevel) -> Decisions:
        made = cls()
        object.__setattr__(made, "level", level)
        return made

    @property
    def rule_ids(self) -> tuple[str, ...]:
        return tuple(entry for entry in self.entries if isinstance(entry, str))

    @property
    def custom(self) -> tuple[Custom, ...]:
        return tuple(entry for entry in self.entries if isinstance(entry, Custom))


def _declared(model: type) -> list[dict[str, Any]]:
    from terp.core.rules import declared_rules

    return declared_rules(model)


def _route_operations(spec: Any) -> set[str]:
    from terp.core.routing import declared_operation, iter_declaring_routes

    if spec.router is None:
        return set()
    return {
        declared.id
        for route in iter_declaring_routes(spec.router.routes)
        if (declared := declared_operation(route.endpoint)) is not None
    }


def decision_problems(
    specs: Sequence[Any], inherited: Mapping[str, DecisionLevel] | None = None
) -> list[str]:
    """Every way the modules' decision sets disagree with the rules their tables declare.

    A module's tables are the ones its services or generated routes write, as for a status
    move's owner. *inherited* gives a level to a module that declares none, as the project's
    default does for the app's own modules; a module with neither is not asked about.
    """
    from terp.core._transition_authority import _model_modules
    from terp.core.rules_surface import declared_rule_records

    inherited = inherited or {}
    written = _model_modules(specs)
    owned = {rule["id"]: rule for model in written for rule in _declared(model)}
    # The app's whole registry, and the tables the modules write wherever they are mapped.
    declared = {**declared_rule_records(), **owned}
    owners = {rule["id"]: sorted(modules) for model, modules in written.items() for rule in _declared(model)}
    levels: dict[str, DecisionLevel] = {}
    sets = {spec.name for spec in specs if getattr(spec, "decisions", None) is not None}
    tracked: dict[str, list[str]] = {}
    problems: list[str] = []
    for spec in specs:
        decisions = getattr(spec, "decisions", None)
        level = decisions.level if decisions is not None else inherited.get(spec.name)
        if level is None:
            continue
        levels[spec.name] = level
        if decisions is None and level is DecisionLevel.DECLARATION_FIRST:
            problems.append(
                f"module {spec.name!r} is declaration-first by the project's default "
                "([tool.terp] decisions in pyproject.toml) and declares no decision set: add "
                "decisions=Decisions(...) to its ModuleSpec naming each business decision, "
                "Decisions() while it makes none, or choose Decisions.selective() or "
                "Decisions.code_only() for this module"
            )
            continue
        for key in decisions.rule_ids if decisions is not None else ():
            tracked.setdefault(key, []).append(spec.name)
            if key not in declared:
                problems.append(
                    f"module {spec.name!r} names {key} in its decisions, and no table declares "
                    "a rule by that id: declare it, or describe the decision with Custom(...)"
                )
            elif owners.get(key) and spec.name not in owners[key]:
                problems.append(
                    f"module {spec.name!r} names {key}, a rule on {declared[key]['table']}, "
                    f"which module(s) {', '.join(owners[key])} write: name it in that module's "
                    "decisions"
                )
        for entry in decisions.custom if decisions is not None else ():
            tracked.setdefault(entry.id, []).append(spec.name)
            if entry.id in declared:
                problems.append(
                    f"module {spec.name!r} describes {entry.id} as custom code, and {entry.id} "
                    f"is a declared rule on {declared[entry.id]['table']}: one id names one "
                    "decision, so name the rule by its id, or retire it before its decision "
                    "moves to code"
                )
            if entry.operation.id not in _route_operations(spec):
                problems.append(
                    f"module {spec.name!r} describes {entry.id} as made by operation "
                    f"{entry.operation.id!r}, which no route of {spec.name!r} declares: name "
                    "the operation of the route whose call makes the decision"
                )
    for key, modules in sorted(tracked.items()):
        if len(modules) > 1:
            problems.append(
                f"{key} is named by modules {', '.join(sorted(modules))}: a decision belongs "
                "to one module's set"
            )
    for key, modules in sorted(owners.items()):
        stated = [name for name in modules if name in levels]
        table = declared[key]["table"]
        for name in stated:
            if levels[name] is DecisionLevel.CODE_ONLY:
                problems.append(
                    f"module {name!r} is code-only, and {table}, which it writes, declares "
                    f"rule {key}: a level turns no rule off. Retire the rule, or choose "
                    "Decisions.selective() or Decisions(...) for this module"
                )
        # A module that inherits declaration-first and declares no set was named above.
        first = [n for n in stated if levels[n] is DecisionLevel.DECLARATION_FIRST and n in sets]
        if first and key not in tracked:
            problems.append(
                f"module {first[0]!r} is declaration-first and does not name rule {key}, "
                f"declared on {table}, which it writes: add {key!r} to its Decisions(...)"
            )
    return problems


def decision_surface(specs: Sequence[Any]) -> dict[str, list[dict[str, Any]]]:
    """The modules' decision sets as ``rules-surface.json`` records them (ADR 0234).

    ``modules`` names each module that declares a set, with its level, and ``decisions`` each
    entry a declaration-first module names: a declared rule by its id, whose revision is the
    rule's, or a :class:`Custom` entry with a revision of its own. A key is absent where it
    would be empty, so the record of an app with no decision set is what it was before them.
    """
    modules: list[dict[str, Any]] = []
    decisions: list[dict[str, Any]] = []
    for spec in specs:
        if getattr(spec, "decisions", None) is None:
            continue
        modules.append({"name": spec.name, "level": spec.decisions.level.value})
        # Only a declaration-first set has entries: the other two levels are made empty.
        decisions.extend(
            {"id": entry, "module": spec.name, "kind": "rule"}
            if isinstance(entry, str)
            else entry.surface_record(spec.name)
            for entry in spec.decisions.entries
        )
    surface: dict[str, list[dict[str, Any]]] = {}
    if modules:
        surface["modules"] = sorted(modules, key=lambda module: module["name"])
    if decisions:
        surface["decisions"] = sorted(decisions, key=lambda decision: decision["id"])
    return surface


def decision_set_refusal(specs: Sequence[Any]) -> str | None:
    """Why these modules may not be composed, or ``None``: each set says what its module does.

    The runtime half of ADR 0233, run by ``create_app`` over the modules it composes. A
    module that declares no set is not asked about here; the project's default level is
    held by ``terp verify --profile full --only decisions``, which knows which modules are the
    app's own.
    """
    problems = decision_problems(specs)
    if not problems:
        return None
    listed = "\n".join(f"  - {line}" for line in problems)
    return (
        f"the business decisions these modules declare do not match the rules their tables "
        f"declare: {len(problems)} problem(s):\n{listed}\n"
        "`terp inspect decisions` shows each module's set (ADR 0233, `terp guide "
        "business-rules`)."
    )


__all__ = [
    "Custom",
    "DecisionLevel",
    "Decisions",
    "decision_problems",
    "decision_set_refusal",
    "decision_surface",
    "implementation_ref",
]
