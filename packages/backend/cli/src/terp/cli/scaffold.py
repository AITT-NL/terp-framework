"""``terp new module`` — scaffold a canonical secure-by-default module (Tier-C).

Emits the five fixed slots (``models`` / ``schemas`` / ``service`` / ``router`` /
``module``) plus the package ``__init__`` into ``<app>/modules/<name>/``. The output
includes the module manifest and its tests. The CLI prints the project-specific steps
to mount the module, create its first migration and refresh generated contracts.

The generated code is yours to edit (Level-1 sugar, never a runtime black box):
inherit ``BaseTable``, declare DTOs, set ``model`` on a ``BaseService``, keep the
router thin. There is no magic to remove.

``--profile`` picks a :mod:`permission profile <terp.cli.profiles>` — a preset that
only decides which existing primitives the slots compose (``Policy``, model traits, the
table's ``RowAccess``, service base); the output stays canonical and gate-checked either way.
"""

from __future__ import annotations

import keyword
import pathlib
import textwrap
from collections.abc import Sequence

from terp.cli.decisions import project_level
from terp.cli.profiles import DEFAULT_PROFILE, ModuleProfile, get_profile
from terp.cli.scaffold_access_test import access_test
from terp.cli.scaffold_authority import plan_authority
from terp.cli.scaffold_frontend import frontend_files
from terp.core.decisions import DecisionLevel


def _singular(name: str) -> str:
    """``invoices`` -> ``invoice``; ``billing`` -> ``billing`` (drop a trailing ``s``)."""
    return name[:-1] if len(name) > 1 and name.endswith("s") else name


def _model_name(name: str) -> str:
    """``invoices`` -> ``Invoice``; ``billing`` -> ``Billing`` (PascalCase, singular)."""
    model = _pascal(_singular(name))
    return f"{model}Record" if keyword.iskeyword(model) else model


def _pascal(name: str) -> str:
    """``invoices`` -> ``Invoices`` (PascalCase, plurality unchanged) for view/nav names."""
    pascal = "".join(word[:1].upper() + word[1:] for word in name.split("_"))
    return pascal if pascal.isidentifier() else f"Module{pascal}"


def _validate_name(name: str) -> str:
    """A module name must be a lowercase, importable identifier (no dots / spaces)."""
    if len(name) > 180:
        raise SystemExit("A module name must fit the 180-character unit manifest limit")
    if name.startswith("_"):
        raise SystemExit(f"invalid module name {name!r}: a leading underscore is reserved")
    if not name.isascii() or not name.islower() or not name.isidentifier() or keyword.iskeyword(name):
        raise SystemExit(
            f"invalid module name {name!r}: use a lowercase Python identifier "
            "(e.g. 'invoices')"
        )
    return name


def _row_access_py(profile: ModuleProfile) -> str:
    """The table's ``row_access`` declaration: the answer its profile means (ADR 0238).

    A profile whose rows only their owner sees declares ``RowAccess.owner()``. A wider one
    declares ``RowAccess.owner_writes(...)`` or ``RowAccess.shared(...)`` with the profile's
    own sentence for why, written as adjacent literals, so the lines stay short and the
    reason is still one literal.
    """
    if profile.reason is None:
        return "    row_access: ClassVar[RowAccess] = RowAccess.owner()\n"
    lines = textwrap.wrap(profile.reason, width=72)
    pieces = [f'"{line} "' for line in lines[:-1]] + [f'"{lines[-1]}"']
    reason = "\n        ".join(pieces)
    return (
        f"    row_access: ClassVar[RowAccess] = RowAccess.{profile.row_access}(\n"
        f"        reason={reason}\n"
        "    )\n"
    )


def _table_name(name: str, registered: bool = False) -> str:
    """``tickets`` -> ``ticket``; registered, ``tickets__ticket`` (named after its directory)."""
    table = _singular(name)
    if not registered:
        return table
    return name + "__" + "_".join(part for part in table.split("_") if part)


def _models_py(model: str, name: str, profile: ModuleProfile, registered: bool = False) -> str:
    core_imports = ", ".join(("BaseTable", *sorted((*profile.core_model_mixins, "RowAccess"))))
    extra_imports = "".join(f"{line}\n" for line in profile.model_import_lines)
    bases = ", ".join(("BaseTable", *profile.model_mixins))
    table = _table_name(name, registered)
    if len(table) > 63:
        raise SystemExit(f"Use a shorter module name. Generated table {table!r} exceeds 63 bytes on PostgreSQL.")
    return f'''\
"""``{name}`` table model — composes the kernel ``BaseTable`` (UUID + timestamps + OCC)."""

from __future__ import annotations

from typing import ClassVar

from sqlmodel import Field

{extra_imports}from terp.core import {core_imports}


class {model}({bases}, table=True):
    """``id`` / ``created_at`` / ``updated_at`` / ``version`` are inherited — never redeclared."""

    __tablename__ = "{table}"
    # For assignees, participants or inherited visibility, see RowAccess.related
    # in `terp guide ownership`. Test link mutations and cross-tenant denials too.
{_row_access_py(profile)}
    name: str = Field(max_length=200, index=True)
'''


def _schemas_py(model: str) -> str:
    return f'''\
"""``{model}`` DTOs — compose the kernel schema bases and cap every input string.

Match editable table defaults on Create. Repeat string caps on both input
schemas. For example, use label: str = Field(default="", max_length=80) on
the table, Create and Update, and label: str on Read. Updates exclude unset
fields, so omission preserves the stored value. Allow None only when the
column can be cleared. Keep business bounds on the table so a refusal carries
the rule ID even on a partial update.
"""

from __future__ import annotations

import datetime
import uuid

from sqlmodel import Field

from terp.core import BaseSchema, BaseUpdateSchema


class {model}Create(BaseSchema):
    name: str = Field(max_length=200)


class {model}Update(BaseUpdateSchema):
    name: str = Field(default_factory=str, max_length=200)
    # `version: int` is inherited and required (optimistic concurrency).


class {model}Read(BaseSchema):
    id: uuid.UUID
    name: str
    version: int
    created_at: datetime.datetime
    updated_at: datetime.datetime
'''


def _service_py(model: str, name: str, package: str, profile: ModuleProfile) -> str:
    base = profile.service_base
    return f'''\
"""``{name}`` service — CRUD is inherited from ``{base}`` (audited, OCC, scoped).

Use ``create_many`` for independent inserts. Combine other writes in
``write_transaction(session)`` as shown in ``terp guide service``.
"""

from __future__ import annotations

{profile.service_import_line}

from {package}.modules.{name}.models import {model}
from {package}.modules.{name}.schemas import {model}Create, {model}Update


class {model}Service({base}[{model}, {model}Create, {model}Update]):
    model = {model}
'''


def _router_py(model: str, name: str, package: str, registered: bool) -> str:
    singular = _singular(name).lower()
    authority = (
        f", operation\nfrom control_plane.modules import {name} as registry" if registered else ""
    )

    def marker(action: str) -> str:
        return f"@operation(registry.{name.upper()}_{action})\n" if registered else ""
    return f'''\
"""``{name}`` router — thin CRUD over :class:`{model}Service` using kernel seams only.

Read tests/{name}/test_{name}_access.py before writing route tests. Reuse its
terp_module_db setup and pass a caller to create_app via principal_provider.

Stored responses require explicit replay authorization. Run
``uv run terp guide idempotency`` before adding ``idempotent_replay`` to a write route.

Register static GET routes before /{{item_id}}. For a count within the caller's
scope, use _, total = _service.list(session, skip=0, limit=1). Both pagination
arguments are required. The total counts all matching rows before pagination.
"""

from __future__ import annotations

import uuid

from fastapi import APIRouter

from terp.core import Page, PaginationDep, SessionDep, WriteSessionDep{authority}

from {package}.modules.{name}.schemas import {model}Create, {model}Read, {model}Update
from {package}.modules.{name}.service import {model}Service

router = APIRouter(tags=["{name}"])
_service = {model}Service()


@router.get("/", response_model=Page[{model}Read])
{marker('LIST')}def list_{name}(session: SessionDep, pagination: PaginationDep) -> Page[{model}Read]:
    rows, total = _service.list(session, skip=pagination.skip, limit=pagination.limit)
    return Page[{model}Read].of(
        [{model}Read.model_validate(row) for row in rows], total, pagination
    )


@router.post("/", response_model={model}Read, status_code=201)
{marker('CREATE')}def create_{singular}(payload: {model}Create, session: WriteSessionDep) -> {model}Read:
    return {model}Read.model_validate(_service.create(session, payload))


@router.get("/{{item_id}}", response_model={model}Read)
{marker('GET')}def get_{singular}(item_id: uuid.UUID, session: SessionDep) -> {model}Read:
    return {model}Read.model_validate(_service.get(session, item_id))


@router.patch("/{{item_id}}", response_model={model}Read)
{marker('UPDATE')}def update_{singular}(
    item_id: uuid.UUID, payload: {model}Update, session: WriteSessionDep
) -> {model}Read:
    return {model}Read.model_validate(_service.update(session, item_id, payload))


@router.delete("/{{item_id}}", status_code=204)
{marker('DELETE')}def delete_{singular}(item_id: uuid.UUID, session: SessionDep) -> None:
    _service.delete(session, item_id)
'''


#: What the manifest says at each level (ADR 0233), and the comment that teaches it.
_DECISIONS = {
    DecisionLevel.DECLARATION_FIRST: (
        "Decisions()",
        "Declaration-first (`terp guide business-rules`). For example, on a table with\n"
        "    # a decimal discount_pct, import Invariant, Rules and col from terp.core in models.py.\n"
        "    # rules: ClassVar[Rules] = Rules(\n"
        '    #     Invariant("quotes.discount", col("discount_pct") <= 25, says="Discounts cannot exceed 25%."),\n'
        "    # )\n"
        '    # List each rule ID here as in Decisions("quotes.discount"). Use Custom(...) for code decisions.',
    ),
    DecisionLevel.SELECTIVE: (
        "Decisions.selective()",
        "Selective (`terp guide business-rules`): declared rules and code, with no claim that\n"
        "    # the rules are all of its logic. Decisions(...) names each decision instead.",
    ),
    DecisionLevel.CODE_ONLY: (
        "Decisions.code_only()",
        "Code-only (`terp guide business-rules`): its business logic is reviewed in its code,\n"
        "    # and its tables declare no rule.",
    ),
}


def _module_py(name: str, package: str, profile: ModuleProfile, level: DecisionLevel, registered: bool = False) -> str:
    model = _model_name(name)
    core_imports = ", ".join(sorted((*profile.policy_imports, "Decisions")))
    expression, comment = _DECISIONS[level]
    imports = (
        f"from terp.core.module_names import ModuleOwnership\nfrom control_plane.modules import {name} as registry\n"
        if registered else ""
    )
    owner = (
        f'    ownership=ModuleOwnership(__package__, registry, migration_label="{name}"),\n'
        if registered else ""
    )
    return f'''\
"""``{name}`` manifest — the entire public surface; profile ``{profile.name}``."""

from __future__ import annotations

from terp.core import {core_imports}

{imports}from {package}.modules.{name}.router import router
from {package}.modules.{name}.service import {model}Service

module = ModuleSpec(
    name="{name}",
{owner}    router=router,
    policy={profile.policy_expr},
    services=({model}Service,),
    # {comment}
    decisions={expression},
)
'''


_TEST_PY = '''\
"""Tests for the ``{name}`` module.

These start at the manifest, because that is what decides who may reach this module at
all — and they are here so the module is not born untested (``modules_ship_tests``).
When adding a custom write, exercise its route with a caller who may perform it and a
caller or input it must refuse. Read the stored result in a fresh request after refusal.
``test_{name}_access.py`` beside this file sends requests as different callers; start a
route test from its setup. ``terp guide testing`` starts with that recipe, adds the setup
for a module with a permission, and shows a stale-edit example.
"""

from __future__ import annotations

from {package}.modules.{name}.module import module
from {package}.modules.{name}.service import {model}Service


def test_the_manifest_declares_the_module_and_its_data_layer() -> None:
    assert module.name == "{name}"
    # Declaring `services` is what makes the data layer visible to `terp inspect access`
    # and to Studio; an undeclared one is a warning there and a blank in the diagram.
    assert {model}Service in module.services


def test_writing_requires_more_authority_than_reading() -> None:
    # The profile's whole point, and the one line of the manifest that is worth
    # asserting rather than reading: if a later edit ever levels these two, everyone who
    # can see a record can also change one, and nothing else in the gate would say so.
    policy = module.policy
    assert policy.authenticated
    assert policy.write_requirement.min_rank > policy.read_requirement.min_rank
'''


def _test_py(model: str, name: str, package: str) -> str:
    return _TEST_PY.format(model=model, name=name, package=package)


def _files(name: str, package: str, profile: ModuleProfile, level: DecisionLevel, registered: bool = False) -> dict[str, str]:
    model = _model_name(name)
    return {
        "__init__.py": "",
        "models.py": _models_py(model, name, profile, registered),
        "schemas.py": _schemas_py(model),
        "service.py": _service_py(model, name, package, profile),
        "router.py": _router_py(model, name, package, registered),
        "module.py": _module_py(name, package, profile, level, registered),
    }


def _test_files(name: str, package: str, profile: ModuleProfile, registered: bool = False) -> dict[str, str]:
    """The module's test package, written to ``<project>/tests/<name>/``.

    Not into the module directory: this platform keeps a project's tests in one tree,
    and a test that drives the composed app has to live where the app fixtures are
    (ADR 0119). ``__init__.py`` makes it a package, which is what lets two modules both
    have a ``test_api.py`` without pytest colliding on the basename.
    """
    return {
        "__init__.py": "",
        f"test_{name}_module.py": _test_py(_model_name(name), name, package),
        f"test_{name}_access.py": access_test(_model_name(name), name, package, profile, registered),
    }


def new_module(
    name: str,
    *,
    root: str | pathlib.Path = ".",
    package: str = "app",
    frontend: bool = True,
    profile: str = DEFAULT_PROFILE,
    decisions: str | None = None,
) -> list[pathlib.Path]:
    """Scaffold the canonical ``<package>/modules/<name>/`` module under *root*.

    The manifest records the module's decision level (ADR 0233): *decisions* where it is
    given, else the project's ``[tool.terp] decisions``, else declaration-first, the
    framework's default (ADR 0233 decision 9).

    When *frontend* is true and a ``frontend/src/modules`` app exists under *root*, the
    matching frontend slot (``module.tsx``, the ``title.ts`` its navigation entry and page
    heading share, a list view, a custom create form and their tests) is emitted
    too, so the module is full-stack and auto-discovered by
    ``renderTerpApp`` — no central registration. A backend-only repo (no frontend app)
    silently gets just the backend.

    Returns the created file paths. Raises :class:`SystemExit` for an invalid name or
    an existing destination, so a partial overwrite never happens.
    """
    name = _validate_name(name)
    module_profile = get_profile(profile)
    root_path = pathlib.Path(root)
    try:
        level = DecisionLevel(decisions) if decisions else project_level(root_path) or DecisionLevel.DECLARATION_FIRST
    except ValueError as exc:
        raise SystemExit(f"cannot scaffold {name!r}: {exc}") from None
    if not package.isidentifier() or keyword.iskeyword(package):
        raise SystemExit(f"invalid package {package!r}: use a top-level Python import package such as app")
    destination = root_path / package / "modules" / name
    if destination.exists():
        raise SystemExit(f"refusing to overwrite existing module directory: {destination}")

    frontend_modules = root_path / "frontend" / "src" / "modules"
    emit_frontend = frontend and frontend_modules.is_dir()
    frontend_destination = frontend_modules / name
    if emit_frontend and frontend_destination.exists():
        raise SystemExit(
            f"refusing to overwrite existing frontend module directory: {frontend_destination}"
        )

    from terp.cli.module_files import apply_files, describe_failure

    files = plan_authority(root_path, name)
    registered = bool(files)
    for filename, text in _files(name, package, module_profile, level, registered).items():
        files[destination / filename] = text
    # An existing app can have tests for a module before it has the module.
    for filename, text in _test_files(name, package, module_profile, registered).items():
        path = root_path / "tests" / name / filename
        if not path.exists():
            files[path] = text
    if emit_frontend:
        for filename, text in frontend_files(name, _pascal(name), _model_name(name)).items():
            files[frontend_destination / filename] = text
    try:
        apply_files(root_path, {p: text.encode() for p, text in files.items()},
                    shared={root_path / "control_plane/app_modules.py"})
    except (ValueError, OSError) as exc:
        raise SystemExit(f"Cannot scaffold {name!r}: {describe_failure(exc)}") from None
    return list(files)


def new_module_message(
    name: str,
    paths: Sequence[pathlib.Path],
    *,
    profile: str = DEFAULT_PROFILE,
    root: str | pathlib.Path = ".",
    package: str = "app",
) -> str:
    """The human/agent-facing next-steps note after scaffolding *name*."""
    module_profile = get_profile(profile)
    listing = "\n".join(f"  {path}" for path in paths)
    project = pathlib.Path(root)
    migrate_args = check_args = app_arg = ""
    if package != "app":
        migrate_args = f" --app-root {package} --package {package}"
        check_args = f" --package {package}"
        app_arg = f" --app {package}.main:app"
    if (project / "escape-hatch-budget.json").is_file():
        check_args += " --budget escape-hatch-budget.json"
    steps = [
        f"  {package}/main.py   # mount it: from {package}.modules.{name}.module "
        f"import module as {name}_module; add {name}_module to the modules list",
        f"  uv run pytest tests/{name} -q   # now, and after each change: the generated tests "
        "compose the module, so a declaration the runtime refuses fails here with its fix",
        "  uv run terp guide business-rules   # for row constraints, calculated columns, status moves and locked fields",
        f"  uv run terp migrate make {name}{migrate_args}   # generate the first migration",
        f"  uv run terp openapi{app_arg}   # regenerate the contract for /api/v1/{name}/",
    ]
    if (project / "authz-surface.json").is_file():
        steps.append(
            f"  uv run terp inspect access --app {package}.main:app --format surface > authz-surface.json"
            "   # review and commit the changed access surface"
        )
    if any(path.suffix == ".tsx" for path in paths):
        steps.extend(
            [
                f"  frontend/src/modules/{name}/title.ts   # set the source-language title, then translate "
                f"{name}.title in frontend/i18n.json for each non-source locale",
                f"  frontend/src/modules/{name}/{_pascal(name)}CreateForm.tsx   # optional custom form and its submission tests",
                "  npm --prefix frontend run generate   # regenerate the typed client",
                f"  uv run terp routes   # regenerate src/routes.gen.d.ts for /{name}",
                f"  npm --prefix frontend test -- src/modules/{name}/   # run this module's frontend tests",
            ]
        )
    steps.append(f"  uv run terp check{check_args}   # run the architecture gate locally")
    steps.append(
        "  uv run terp verify --profile quick   # before you finish: names what is still missing, "
        "such as the examples each declared rule needs"
    )
    notes = "".join(f"\nNote: {note}" for note in module_profile.notes)
    return (
        f"Scaffolded module {name!r} ({len(paths)} files, profile {module_profile.name!r}):\n"
        f"{listing}\n\n"
        f"Module access boundary: {name}. {module_profile.summary}\n"
        f"Review who can enter this module and run tests/{name}/test_{name}_access.py.\n\n"
        f"Next (from {project}):\n" + "\n".join(steps) + notes
    )
