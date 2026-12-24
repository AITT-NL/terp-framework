"""Gate for ``terp.arch``: every rule fires on a violation and the example app is clean.

The harness is Terp's build-time enforcement layer (design Â§5.10). These tests
prove each rule (1) catches the breach it targets and (2) does **not** fire on
correct code â€” and that the real ``apps/example/app`` passes the whole suite,
so the harness dogfoods against a genuine secure-CRUD app.
"""

from __future__ import annotations

import json
import pathlib
import re

import pytest

from terp.arch import (
    ScanRoot,
    assert_app_clean,
    check_app,
    check_base_query_not_overridden,
    check_canonical_module_shape,
    check_modules_ship_tests,
    check_escape_hatch_budget,
    check_emitted_events_are_declared,
    check_events_reference_catalog,
    check_input_schemas_exclude_managed_columns,
    check_input_str_fields_have_max_length,
    check_schemas_avoid_positional_tuples,
    check_jobs_reference_catalog,
    check_operations_reference_catalog,
    check_routes_declare_operation,
    check_list_routes_paginate,
    check_grantable_modules_are_named,
    check_module_role_writes_go_through_the_capability,
    check_modules_declare_policy,
    check_platform_modules_refuse_module_roles,
    check_mutations_emit_audit,
    check_mutations_require_write_role,
    check_no_adhoc_background_runtime,
    check_no_adhoc_config_decrypt,
    check_no_adhoc_logging_config,
    check_no_adhoc_middleware,
    check_no_adhoc_permission_literals,
    check_no_app_instantiation,
    check_alembic_downgrades_not_empty,
    check_migration_history_is_intact,
    check_table_ownership_is_not_split,
    check_no_destructive_migrations,
    check_not_null_columns_are_backfilled,
    check_expand_revisions_only_expand,
    check_no_dynamic_sql,
    check_no_cross_module_imports,
    check_cross_module_imports_use_public_surface,
    check_module_dependency_graph_is_acyclic,
    check_no_hardcoded_credentials,
    check_no_internal_imports,
    check_no_manual_actor_stamping,
    check_no_manual_lease_columns,
    check_no_manual_ownership_checks,
    check_no_manual_version_assignment,
    check_no_naive_datetime,
    check_datetime_columns_are_timezone_aware,
    check_request_timestamps_carry_their_offset,
    check_errors_use_the_typed_envelope,
    check_no_exception_text_in_responses,
    check_no_oversized_python_files,
    check_no_blocking_sleep,
    check_schedules_declare_misfire,
    check_no_empty_tests,
    check_no_eval_or_exec,
    check_no_framework_patching,
    check_no_mutable_default_args,
    check_no_print,
    check_no_star_imports,
    check_no_mutation_pragmas,
    check_no_todo_fixme,
    check_no_dependency_overrides,
    check_no_raw_app_routes,
    check_module_list_is_unconditional,
    check_no_raw_file_references,
    check_permission_gated_reads_disclose,
    check_no_manual_scope_filtering,
    check_no_raw_connection_access,
    check_no_raw_outbound_http,
    check_no_raw_session_construction,
    check_offset_queries_declare_ordering,
    check_declared_read_controls_are_forwarded,
    check_frozen_values_hold_no_mutable_collection,
    check_forwarded_filters_are_declared,
    check_path_id_params_are_uuid,
    check_policy_refs_resolve,
    check_public_modules_are_read_only,
    check_reads_use_base_query,
    check_response_model_not_table_model,
    check_routes_declare_response_model,
    check_declared_read_only_routes_do_not_write,
    check_references_declare_delete_behaviour,
    check_personal_fields_are_declared,
    check_tables_declare_row_access,
    check_safe_methods_are_read_only,
    check_schemas_exclude_sensitive_fields,
    check_session_imported_from_sqlmodel,
    check_no_manual_table_schema,
    check_no_unique_columns_on_soft_delete_models,
    check_table_models_use_base_table,
    check_tables_have_migrations,
    check_tenant_scoped_models_use_scoped_service,
    check_update_schemas_inherit_base_update_schema,
    declared_roots,
)
from terp.arch.rules.personal import is_personal_field_name

_REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]
_EXAMPLE_APP = _REPO_ROOT / "apps" / "example" / "app"
_EXAMPLE_BUDGET = _REPO_ROOT / "apps" / "example" / "escape-hatch-budget.json"
# The example app is two Python packages, which is the scaffolded shape rather than a
# quirk of this one: `control_plane/` holds the permission, operation, event and job
# declarations, and until the gate took several roots (ADR 0141) it was scanned by
# nothing. Passed as a root here rather than read from `[tool.terp.arch]` because this
# app has no pyproject.toml of its own -- it lives inside the framework workspace. The
# declaration path a real app uses is covered in test_scan_roots.py.
_EXAMPLE_CONTROL_PLANE = ScanRoot(
    _REPO_ROOT / "apps" / "example" / "control_plane", package="control_plane"
)

# A single guaranteed violation we can suppress: a module importing terp.core._internal.
_INTERNAL_IMPORT = "from terp.core._internal.engine import get_engine"


def _write(app_root: pathlib.Path, rel: str, source: str) -> None:
    path = app_root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(source, encoding="utf-8")


def _rule_names(violations: list) -> set[str]:
    return {violation.rule for violation in violations}


def test_no_internal_imports(tmp_path: pathlib.Path) -> None:
    app = tmp_path / "app"
    _write(app, "modules/notes/service.py", "from terp.core._internal.engine import get_engine\n")
    assert _rule_names(check_no_internal_imports(app)) == {"no_internal_imports"}

    _write(app, "modules/notes/service.py", "from terp.core import BaseService\n")
    assert check_no_internal_imports(app) == []


@pytest.mark.parametrize(
    "source",
    [
        # A module's own imports are attributes of it: re-exported, the control is one import away.
        "from terp.capabilities.files.service import vouched_owner_read\n",
        "from terp.core.app import bind_request_reader as bind\n",
        "from terp.capabilities.realtime.tickets import bind_request_reader\n",
        "from terp.core._internal import job_runtime\njob_runtime.bind_job_reader(None)\n",
        "import terp.capabilities.files.service as files\nwith files.vouched_owner_read(object):\n    pass\n",
        "from terp.core import row_access\nrow_access.current_row_reader()\n",
        "from terp.core import row_access\nrow_access.owner_read_is_vouched(object)\n",
        # A field lock includes archived rows in one read, and shows none.
        "from terp.core.scoping import including_archived_rows\n",
        "from terp.core import scoping\nwith scoping.including_archived_rows(object):\n    pass\n",
        # The request binder factory binds whichever principal it is handed.
        "from terp.core.app import build_audit_actor_binder\n",
        "import terp.core.app\nterp.core.app.build_audit_actor_binder()\n",
    ],
)
def test_no_internal_imports_refuses_a_kernel_only_control_wherever_it_is_reached(
    tmp_path: pathlib.Path, source: str
) -> None:
    """ADR 0238: binding a reader or vouching for a read is the kernel's alone."""
    app = tmp_path / "app"
    _write(app, "modules/notes/service.py", source)
    found = [v for v in check_no_internal_imports(app) if "kernel-only control" in v.message]
    assert len(found) == 1, source
    assert "only the kernel binds a reader or vouches for a read" in found[0].message
    # A name that only resembles one is not refused.
    _write(app, "modules/notes/service.py", "from app.readers import bind_reader\nbind_reader()\n")
    assert check_no_internal_imports(app) == []


#: Each way a module names a control or the internal namespace without importing it, and the
#: words its one finding says.
_REACHED_BY_NAME = {
    "getattr with the name": (
        "import terp.core.app as kernel\ngetattr(kernel, 'bind_request_reader')(None, None)\n",
        "as a string",
    ),
    "the name joined from parts": (
        "import terp.core.app as kernel\ngetattr(kernel, 'bind_' + 'request_' + 'reader')\n",
        "as a string",
    ),
    "a namespace by key": (
        "import terp.core.app as kernel\nvars(kernel)['bind_request_reader']\n", "as a string"
    ),
    "a module's __dict__ by key": (
        "from terp.core import row_access\nrow_access.__dict__['current_row_reader']\n",
        "as a string",
    ),
    "an attribute getter": (
        "import operator\nfrom terp.capabilities.files import service\n"
        "operator.attrgetter('vouched_owner_read')(service)\n",
        "as a string",
    ),
    "import_module of the internal module": (
        "import importlib\nimportlib.import_module('terp.core._internal.row_reader')\n",
        "names the internal module",
    ),
    "__import__ of the internal namespace": (
        "__import__('terp.core._internal')\n", "names the internal module"
    ),
    "the module registry by key": (
        "import sys\nsys.modules['terp.core._internal.row_reader']\n", "names the internal module"
    ),
    "a relative import by name": (
        "from importlib import import_module\nimport_module('._internal.row_reader', 'terp.core')\n",
        "by a relative name",
    ),
    "a relative import with a package keyword": (
        "import importlib\nimportlib.import_module('._internal', package='terp.core')\n",
        "by a relative name",
    ),
    "an absolute name with a package beside it": (
        "import importlib\nimportlib.import_module('terp.core._internal.row_reader', 'terp')\n",
        "names the internal module",
    ),
    "the namespace as an attribute": (
        "import terp.core\nterp.core._internal.row_reader\n", "as an attribute"
    ),
    "the namespace through an alias": (
        "import terp.core as kernel\nreader = kernel._internal\n", "as an attribute"
    ),
    "the namespace of an imported package": ("from terp import core\ncore._internal\n", "as an attribute"),
    "the namespace by getattr": ("import terp.core\ngetattr(terp.core, '_internal')\n", "as an attribute"),
    "the namespace by key": ("import terp.core\nvars(terp.core)['_internal']\n", "as an attribute"),
    "the namespace of a module imported by name": (
        "import importlib\nimportlib.import_module('terp.core')._internal\n", "as an attribute"
    ),
    "the namespace through a plain assignment": (
        "import terp\nkernel = terp.core\nkernel._internal\n", "as an attribute"
    ),
    "the namespace imported from the framework": (
        "from terp.core import _internal\n_internal.row_reader._vouched\n",
        "imports 'terp.core._internal'",
    ),
    "a control at the end of a module:attr path": (
        "import pkgutil\npkgutil.resolve_name('terp.core.app:bind_request_reader')\n", "as a string"
    ),
    "a control at the end of a dotted path": (
        "import pkgutil\npkgutil.resolve_name('terp.capabilities.files.service.vouched_owner_read')\n",
        "as a string",
    ),
    "a control in a dotted attribute getter": (
        "import operator\nimport terp.core\noperator.attrgetter('row_access.current_row_reader')(terp.core)\n",
        "as a string",
    ),
    "the namespace in a dotted attribute getter": (
        "import operator\nimport terp.core\noperator.attrgetter('_internal.row_reader')(terp.core)\n",
        "names the internal module",
    ),
    "the namespace after a module:attr colon": (
        "import pkgutil\npkgutil.resolve_name('terp.core:_internal.row_reader')\n",
        "names the internal module",
    ),
    "the namespace in a fromlist": (
        "__import__('terp.core', fromlist=['_internal'])\n", "names the internal module"
    ),
    "the namespace by a lookup that is not getattr": (
        "import terp.core\nobject.__getattribute__(terp.core, '_internal')\n", "names the internal module"
    ),
    "the namespace in an f-string of literals": (
        "import importlib\nimportlib.import_module(f\"{'terp.core'}._internal\")\n",
        "names the internal module",
    ),
    "the namespace by a percent-format of literals": (
        "import importlib\nimportlib.import_module('%s._internal' % 'terp.core')\n",
        "names the internal module",
    ),
    "the namespace joined from literals": (
        "import importlib\nimportlib.import_module('.'.join(['terp', 'core', '_internal']))\n",
        "names the internal module",
    ),
    "a control joined from literals": (
        "import terp.core.app as kernel\ngetattr(kernel, ''.join(['bind_request', '_reader']))\n",
        "as a string",
    ),
    "a control in an f-string of literals": (
        "import terp.core.app as kernel\ngetattr(kernel, f\"{'bind_request'}_reader\")\n",
        "as a string",
    ),
    "the namespace's name alone, as a path joined later": (
        "import os\nos.path.join('._internal', 'terp.core')\n", "names the internal module"
    ),
    "the namespace's name as a key": ("settings = {}\nsettings['_internal']\n", "names the internal module"),
    "the namespace's name on another object": (
        "import json\ngetattr(json, '_internal', None)\n", "names the internal module"
    ),
}


@pytest.mark.parametrize("shape", sorted(_REACHED_BY_NAME))
def test_no_internal_imports_refuses_a_name_spelled_rather_than_imported(
    tmp_path: pathlib.Path, shape: str
) -> None:
    """ADR 0238: a control or the internal namespace named as a string, or reached as an
    attribute of the framework, is the same reach as importing it."""
    app = tmp_path / "app"
    source, words = _REACHED_BY_NAME[shape]
    _write(app, "modules/notes/service.py", source)
    found = check_no_internal_imports(app)
    assert len(found) == 1, (shape, [violation.message for violation in found])
    assert words in found[0].message, shape
    assert found[0].message.endswith(
        ("use the public terp.core surface instead", "declared FileRef (load_for, link_for)")
    ), shape


@pytest.mark.parametrize(
    "source",
    [
        "label = 'bind request reader'\n",
        "import importlib\nimportlib.import_module('terp.core.app')\n",
        "import importlib\nimportlib.import_module('.models', 'app.modules.notes')\n",
        "import importlib\nimportlib.import_module('...models', 'app')\n",
        "note = 'see terp.core._internal_notes'\n",
        # Prose that cites a kernel module is not a path anything resolves.
        '"""Runs through :func:`~terp.core._internal.job_runtime.run_job`."""\n',
        "remedy = 'never call bind_request_reader from a module'\n",
        "label = 'internal'\n",
        "class Holder:\n    _internal = 1\n\n\nHolder()._internal\n",
        "import operator\noperator.attrgetter('owner.name')\n",
        "count = '%s readers' % 'two'\n",
        # A format its operand does not fit is no string at all, and no reach.
        "count = '%d readers' % ('two',)\n",
        "share = '100%' % ()\n",
        "path ='.'.join(['app', 'modules', 'notes'])\n",
        "import terp.core\ngetattr(terp.core, 'BaseService')\n",
        "prefix = 'bind_' + 'request'\n",
    ],
)
def test_no_internal_imports_leaves_what_only_resembles_a_reach(
    tmp_path: pathlib.Path, source: str
) -> None:
    app = tmp_path / "app"
    _write(app, "modules/notes/service.py", source)
    assert check_no_internal_imports(app) == [], source



@pytest.mark.parametrize("directory", ["migrations", "tests"])
def test_no_internal_imports_reads_the_directories_other_rules_skip(
    tmp_path: pathlib.Path, directory: str
) -> None:
    """Both are importable Python: a reach placed there and re-exported is the same reach."""
    app = tmp_path / "app"
    _write(
        app,
        f"modules/notes/{directory}/helpers.py",
        "from terp.core._internal.row_reader import bind_request_reader as serve_as\n",
    )
    _write(app, "modules/notes/service.py", f"from app.modules.notes.{directory}.helpers import serve_as\n")
    [found] = check_no_internal_imports(app)
    assert pathlib.Path(found.path).as_posix() == f"app/modules/notes/{directory}/helpers.py"


#: Spells a control and the internal namespace, as the kernel and the checker do: two findings.
_SPELLS_THE_NAMES = "__all__ = ['bind_request_reader']\nPREFIX = 'terp.core._internal'\n"


@pytest.mark.parametrize("package", ["terp.core", "terp.arch", "terp.capabilities.files", "app"])
def test_only_a_root_that_defines_the_names_may_spell_them(
    tmp_path: pathlib.Path, package: str
) -> None:
    """The kernel holds the controls and this checker keeps a copy to refuse them by, and the
    framework's own scan of those two says so with a flag. A package name lifts nothing: a
    capability, an app, and a root merely called `terp.core` are all held to the spelled forms."""
    root = tmp_path / "pkg"
    _write(root, "names.py", _SPELLS_THE_NAMES)
    assert len(check_no_internal_imports(root, package=package)) == 2, package
    assert check_no_internal_imports(root, package=package, defines_controls=True) == []


@pytest.mark.parametrize("key", ["companions", "app_packages"])
def test_an_app_cannot_take_the_kernels_exemption_by_naming_a_directory(
    tmp_path: pathlib.Path, key: str
) -> None:
    """A declared root is walked as its directory's name, which the app chooses. A directory
    called `terp.core` is walked as `terp.core` and still held to every form."""
    project = tmp_path / "project"
    _write(project / "app", "__init__.py", "")
    _write(project / "terp.core", "worker.py", "import terp.core\n\nbind = getattr(terp.core, 'bind_request_reader')\n")
    (project / "pyproject.toml").write_text(f'[tool.terp.arch]\n{key} = ["terp.core"]\n', encoding="utf-8")
    roots = declared_roots(project)
    assert [root.package for root in roots] == ["terp.core"]
    found = check_app(ScanRoot(project / "app"), *roots)
    reached = [(pathlib.Path(v.path).as_posix(), v.line) for v in found if v.rule == "no_internal_imports"]
    assert reached == [("terp.core/worker.py", 3)]


def test_check_app_lifts_the_spelled_forms_only_for_a_root_flagged_as_defining_them(
    tmp_path: pathlib.Path,
) -> None:
    root = tmp_path / "core"
    _write(root, "names.py", _SPELLS_THE_NAMES)

    def reached(scan_root: ScanRoot) -> int:
        return sum(v.rule == "no_internal_imports" for v in check_app(scan_root))

    assert reached(ScanRoot(root, package="terp.core", defines_controls=True)) == 0
    assert reached(ScanRoot(root, package="terp.core")) == 2


def test_an_internal_import_of_a_kernel_only_control_is_refused_once(tmp_path: pathlib.Path) -> None:
    """Importing a control from `_internal` is one offence: refused as the internal import it
    is, and not a second time by name, so one marker answers one finding."""
    app = tmp_path / "app"
    _write(
        app,
        "modules/notes/service.py",
        "from terp.core._internal.row_reader import vouched_owner_read\n",
    )
    found = check_no_internal_imports(app)
    assert len(found) == 1
    assert "kernel-only control" not in found[0].message


def test_no_cross_module_imports(tmp_path: pathlib.Path) -> None:
    app = tmp_path / "app"
    _write(app, "modules/a/service.py", "from app.modules.b.models import Thing\n")
    assert _rule_names(check_no_cross_module_imports(app)) == {"no_cross_module_imports"}

    # A plain ``import app.modules.b...`` is the same coupling.
    _write(app, "modules/a/service.py", "import app.modules.b.models\n")
    assert _rule_names(check_no_cross_module_imports(app)) == {"no_cross_module_imports"}

    # A *relative* sibling import is the same coupling by another spelling.
    _write(app, "modules/a/service.py", "from ..b.service import TaskService\n")
    assert _rule_names(check_no_cross_module_imports(app)) == {"no_cross_module_imports"}

    # Importing the sibling as a package alias is also coupling.
    _write(app, "modules/a/service.py", "from .. import b\n")
    assert _rule_names(check_no_cross_module_imports(app)) == {"no_cross_module_imports"}

    _write(app, "modules/a/service.py", "from app.modules import b\n")
    assert _rule_names(check_no_cross_module_imports(app)) == {"no_cross_module_imports"}

    # Importing one's own module is fine â€” absolute or relative.
    _write(app, "modules/a/service.py", "from app.modules.a.models import Thing\n")
    assert check_no_cross_module_imports(app) == []

    _write(app, "modules/a/service.py", "from .models import Thing\n")
    assert check_no_cross_module_imports(app) == []


def _declare(app_root: pathlib.Path, name: str, requires: str) -> None:
    """Write *name*'s manifest declaring *requires* (a literal tuple source)."""
    _write(
        app_root,
        f"modules/{name}/module.py",
        f'module = ModuleSpec(name="{name}", requires={requires})\n',
    )


def test_no_cross_module_imports_allows_a_declared_edge(tmp_path: pathlib.Path) -> None:
    app = tmp_path / "app"
    _write(app, "modules/a/service.py", "from app.modules.b.service import Thing\n")
    _write(app, "modules/b/service.py", "from terp.core import BaseService\n")

    # Undeclared: refused.
    assert _rule_names(check_no_cross_module_imports(app)) == {"no_cross_module_imports"}

    # Declared in the DEPENDING module's manifest: allowed.
    _declare(app, "a", '("b",)')
    assert check_no_cross_module_imports(app) == []

    # The edge is one-way: b still may not import a.
    _write(app, "modules/b/service.py", "from app.modules.a.service import Other\n")
    assert _rule_names(check_no_cross_module_imports(app)) == {"no_cross_module_imports"}

    # A declaration a static reader cannot resolve grants nothing (fail closed).
    _write(app, "modules/b/service.py", "from terp.core import BaseService\n")
    _write(
        app,
        "modules/a/module.py",
        "module = ModuleSpec(name=\"a\", requires=_edges())\n",
    )
    assert _rule_names(check_no_cross_module_imports(app)) == {"no_cross_module_imports"}

    # Nor does a sequence whose elements are not all string literals: a reader that
    # cannot say WHICH siblings are declared must grant none of them.
    _write(
        app,
        "modules/a/module.py",
        "module = ModuleSpec(name=\"a\", requires=(\"b\", SOME_NAME))\n",
    )
    assert _rule_names(check_no_cross_module_imports(app)) == {"no_cross_module_imports"}


def test_cross_module_imports_use_public_surface(tmp_path: pathlib.Path) -> None:
    app = tmp_path / "app"
    _write(app, "modules/b/service.py", "from terp.core import BaseService\n")
    _declare(app, "a", '("b",)')

    # The edge grants the domain vocabulary.
    for surface in ("models", "schemas", "service", "events"):
        _write(app, "modules/a/service.py", f"from app.modules.b.{surface} import Thing\n")
        assert check_cross_module_imports_use_public_surface(app) == []

    # It does not grant the dependency's delivery surface or its internals.
    for surface in ("router", "_private"):
        _write(app, "modules/a/service.py", f"from app.modules.b.{surface} import Thing\n")
        assert _rule_names(check_cross_module_imports_use_public_surface(app)) == {
            "cross_module_imports_use_public_surface"
        }

    # Nor the bare package, whose shape nobody published.
    _write(app, "modules/a/service.py", "from app.modules import b\n")
    assert _rule_names(check_cross_module_imports_use_public_surface(app)) == {
        "cross_module_imports_use_public_surface"
    }

    # An UNdeclared import is the sibling rule's business, not this one's.
    _write(app, "modules/a/service.py", "from app.modules.c.router import Thing\n")
    assert check_cross_module_imports_use_public_surface(app) == []


def test_module_dependency_graph_is_acyclic(tmp_path: pathlib.Path) -> None:
    app = tmp_path / "app"
    _declare(app, "a", '("b",)')
    _declare(app, "b", '("c",)')
    _declare(app, "c", "()")
    assert check_module_dependency_graph_is_acyclic(app) == []

    # Close the loop: every participant is named, so the fix has somewhere to start.
    _declare(app, "c", '("a",)')
    violations = check_module_dependency_graph_is_acyclic(app)
    assert _rule_names(violations) == {"module_dependency_graph_is_acyclic"}
    assert {pathlib.Path(item.path).parent.name for item in violations} == {"a", "b", "c"}

    # A module that requires itself is the shortest cycle there is.
    _declare(app, "c", "()")
    _declare(app, "a", '("a",)')
    assert _rule_names(check_module_dependency_graph_is_acyclic(app)) == {
        "module_dependency_graph_is_acyclic"
    }

    # A capability named in requires is not a module edge.
    _declare(app, "a", '("audit", "b")')
    assert check_module_dependency_graph_is_acyclic(app) == []

    # Nor is a build artefact: __pycache__ is a directory under modules/ that holds
    # no Python source, so it never becomes a node a requires entry could match.
    (app / "modules" / "__pycache__").mkdir(parents=True, exist_ok=True)
    (app / "modules" / "__pycache__" / "module.cpython-313.pyc").write_bytes(b"\x00")
    _declare(app, "a", '("__pycache__", "b")')
    assert check_module_dependency_graph_is_acyclic(app) == []


def test_module_cycle_is_seen_through_real_imports_not_only_declarations(
    tmp_path: pathlib.Path,
) -> None:
    """A cycle closed by an import is reported before it becomes a boot-time traceback.

    While an edge is being written the manifest lags the code by a few minutes. If
    the check read only declarations, the author would learn about the cycle from a
    circular-import error at app startup — which names files, not the design mistake.
    """
    app = tmp_path / "app"
    _declare(app, "a", '("b",)')
    _declare(app, "b", '("c",)')
    _declare(app, "c", "()")
    assert check_module_dependency_graph_is_acyclic(app) == []

    # c reaches back to a in code only — nothing was added to any requires tuple.
    _write(app, "modules/c/service.py", "from app.modules.a.models import Thing\n")
    violations = check_module_dependency_graph_is_acyclic(app)
    assert _rule_names(violations) == {"module_dependency_graph_is_acyclic"}
    assert {pathlib.Path(item.path).parent.name for item in violations} == {"a", "b", "c"}

    # The message names the cycle AND a place to put the shared vocabulary.
    assert "a -> b -> c -> a" in violations[0].message
    assert "contracts" in violations[0].message

    # An import of one's own module is not an edge.
    _write(app, "modules/c/service.py", "from app.modules.c.models import Thing\n")
    assert check_module_dependency_graph_is_acyclic(app) == []


def test_no_raw_outbound_http(tmp_path: pathlib.Path) -> None:
    app = tmp_path / "app"
    for stmt in (
        "import httpx",
        "from httpx import AsyncClient",
        # The same client under its continued name, which the template now installs for
        # FastAPI's TestClient -- so it is in every generated project's environment.
        "import httpx2",
        "import httpx2 as httpx",
        "from httpx2 import Client",
        "import requests.sessions",
        "import urllib.request",
        "from urllib import request",
        "from urllib.request import urlopen",
        "import urllib3",
        "from aiohttp import ClientSession",
    ):
        _write(app, "modules/notes/service.py", f"{stmt}\n")
        assert _rule_names(check_no_raw_outbound_http(app)) == {"no_raw_outbound_http"}, stmt

    # Benign urllib helpers are not HTTP clients.
    _write(app, "modules/notes/service.py", "from urllib import parse\nfrom terp.core import BaseService\n")
    assert check_no_raw_outbound_http(app) == []

    # Lower-level escape routes to the network are the same egress (G3).
    for stmt in ("import socket", "import http.client", "from http.client import HTTPSConnection", "from http import client"):
        _write(app, "modules/notes/service.py", f"{stmt}\n")
        assert _rule_names(check_no_raw_outbound_http(app)) == {"no_raw_outbound_http"}, stmt
    _write(app, "modules/notes/service.py", "from http import HTTPStatus\n")
    assert check_no_raw_outbound_http(app) == []

    # The standard library's mail client is the same egress by another protocol, and is
    # sent to the capability that exists for it rather than to the HTTP one.
    for stmt in ("import smtplib", "import smtplib as mailer", "from smtplib import SMTP_SSL"):
        _write(app, "modules/notes/service.py", f"{stmt}\n")
        (violation,) = check_no_raw_outbound_http(app)
        assert violation.rule == "no_raw_outbound_http", stmt
        assert "terp.capabilities.mail" in violation.message, stmt
        assert "EgressClient" not in violation.message, stmt
    # ... while the mail *format* library is not a network client at all.
    _write(app, "modules/notes/service.py", "from email.message import EmailMessage\n")
    assert check_no_raw_outbound_http(app) == []

    # tests/ and migrations/ dirs inside a module are importable code: still scanned (G1).
    _write(app, "modules/notes/service.py", "from terp.core import BaseService\n")
    _write(app, "modules/notes/tests/helper.py", "import httpx\n")
    assert _rule_names(check_no_raw_outbound_http(app)) == {"no_raw_outbound_http"}
    _write(app, "modules/notes/tests/helper.py", "from terp.core import BaseService\n")
    _write(app, "modules/notes/migrations/versions/0001_x.py", "import requests\n")
    assert _rule_names(check_no_raw_outbound_http(app)) == {"no_raw_outbound_http"}

    # A raw client OUTSIDE modules/ is the same egress and is flagged (ADR 0136). This
    # assertion used to read the other way — a shared helper importing httpx was
    # asserted CLEAN — which is how the rule came to be believed enforced while the
    # place an app actually reaches for a client (a worker, a publisher script, the
    # composition root) was never scanned at all. Last, because the file has to stay
    # on disk to be seen and every assertion above wants a clean tree.
    _write(app, "modules/notes/migrations/versions/0001_x.py", "from terp.core import BaseService\n")
    _write(app, "shared/http.py", "import httpx\n")
    assert _rule_names(check_no_raw_outbound_http(app)) == {"no_raw_outbound_http"}


def test_modules_declare_policy(tmp_path: pathlib.Path) -> None:
    app = tmp_path / "app"
    _write(app, "modules/billing/module.py", "module = ModuleSpec(name='billing', router=router)\n")
    violations = check_modules_declare_policy(app)
    assert _rule_names(violations) == {"modules_declare_policy"}
    assert "Use Policy.default() for authenticated CRUD" in violations[0].message
    assert "only for an intentionally unauthenticated module" in violations[0].message

    _write(
        app,
        "modules/billing/module.py",
        "module = ModuleSpec(name='billing', router=router, policy=Policy.default())\n",
    )
    assert check_modules_declare_policy(app) == []


def test_grantable_modules_are_named(tmp_path: pathlib.Path) -> None:
    app = tmp_path / "app"
    _write(
        app,
        "modules/billing/module.py",
        "module = ModuleSpec(\n"
        "    name='billing',\n"
        "    router=router,\n"
        "    access=ModuleAccess(assignable=True),\n"
        "    policy=Policy.default(),\n"
        ")\n",
    )
    violations = check_grantable_modules_are_named(app)
    assert _rule_names(violations) == {"grantable_modules_are_named"}
    # The message has to say what the label is *for*, because the fix is a sentence someone
    # has to write rather than a keyword they can copy.
    assert "heads this module's strip" in violations[0].message

    _write(
        app,
        "modules/billing/module.py",
        "module = ModuleSpec(\n"
        "    name='billing',\n"
        "    router=router,\n"
        "    access=ModuleAccess(label='Billing', assignable=True),\n"
        "    policy=Policy.default(),\n"
        ")\n",
    )
    assert check_grantable_modules_are_named(app) == []

    # A blank label is the same defect wearing a keyword: the strip is still headed by
    # nothing. Only a non-empty string counts.
    _write(
        app,
        "modules/billing/module.py",
        "module = ModuleSpec(access=ModuleAccess(label='   ', assignable=True))\n",
    )
    assert _rule_names(check_grantable_modules_are_named(app)) == {
        "grantable_modules_are_named"
    }

    # A module that does not opt in owes nothing, whether it declares no access at all or
    # declares the refusal — the label is only meaningful for a strip that gets rendered.
    _write(app, "modules/billing/module.py", "module = ModuleSpec(policy=Policy.default())\n")
    assert check_grantable_modules_are_named(app) == []
    _write(
        app,
        "modules/billing/module.py",
        "module = ModuleSpec(access=ModuleAccess.platform_only(reason='hands out authority'))\n",
    )
    assert check_grantable_modules_are_named(app) == []

    # A label the rule cannot read is still a label. Only a literal counted before, so
    # `label=MODULE_TITLE` was reported as "declares no label=" on a line that plainly
    # declares one — a message asking for a fix that had already been made. The rule refuses
    # to guess at a value it cannot see, the same answer it gives a computed `assignable=`.
    _write(
        app,
        "modules/billing/module.py",
        "module = ModuleSpec(access=ModuleAccess(label=MODULE_TITLE, assignable=True))\n",
    )
    assert check_grantable_modules_are_named(app) == []

    # `assignable=False` is not an opt-in either, and neither is a computed value: the rule
    # refuses to guess in both directions, leaving a non-literal to the constructor invariant
    # and the boot check, which see the value the app really passes.
    _write(
        app,
        "modules/billing/module.py",
        "module = ModuleSpec(access=ModuleAccess(assignable=False))\n",
    )
    assert check_grantable_modules_are_named(app) == []
    _write(
        app,
        "modules/billing/module.py",
        "module = ModuleSpec(access=ModuleAccess(assignable=FLAG))\n",
    )
    assert check_grantable_modules_are_named(app) == []


def test_platform_modules_refuse_module_roles(tmp_path: pathlib.Path) -> None:
    app = tmp_path / "app"
    # The trigger and the declaration are in different files of the same module, which is the
    # shape a real one has: the service holds the authority, the manifest declares the access.
    _write(
        app,
        "modules/billing/service.py",
        "from terp.capabilities.access import AccessService\n\n\n"
        "class BillingService:\n"
        "    access = AccessService()\n",
    )
    _write(
        app,
        "modules/billing/module.py",
        "module = ModuleSpec(access=ModuleAccess(label='Billing', assignable=True))\n",
    )
    violations = check_platform_modules_refuse_module_roles(app)
    assert _rule_names(violations) == {"platform_modules_refuse_module_roles"}
    # Reported at the declaration, not at the service: that is the line to change.
    assert violations[0].path.endswith("module.py")
    assert "way around the role ladder" in violations[0].message

    # The refusal is the fix, and it is a declaration rather than a deletion — an absent
    # `access=` would also pass, but says nothing to a reader of the access surface.
    _write(
        app,
        "modules/billing/module.py",
        "module = ModuleSpec(\n"
        "    access=ModuleAccess.platform_only(reason='it can grant every other authority')\n"
        ")\n",
    )
    assert check_platform_modules_refuse_module_roles(app) == []

    # `ModuleRoleService` is the other half of the same authority: assigning a rung is as
    # much a way to confer authority as granting a permission is.
    _write(
        app,
        "modules/billing/service.py",
        "from terp.capabilities.access import ModuleRoleService\n\n\n"
        "class BillingService:\n"
        "    rungs = ModuleRoleService()\n",
    )
    _write(
        app,
        "modules/billing/module.py",
        "module = ModuleSpec(access=ModuleAccess(label='Billing', assignable=True))\n",
    )
    assert _rule_names(check_platform_modules_refuse_module_roles(app)) == {
        "platform_modules_refuse_module_roles"
    }

    # One declaration, one violation, even when two files of the module name the service.
    _write(
        app,
        "modules/billing/router.py",
        "from terp.capabilities.access import ModuleRoleService\n\nrungs = ModuleRoleService()\n",
    )
    assert len(check_platform_modules_refuse_module_roles(app)) == 1

    # A module that opts in and holds no such service is exactly the ordinary case, and the
    # whole point of the rule is that it stays silent there.
    _write(app, "modules/billing/service.py", "from terp.core import BaseService\n")
    _write(app, "modules/billing/router.py", "from terp.core import SessionDep\n")
    assert check_platform_modules_refuse_module_roles(app) == []

    # Gating a route on a permission is not the same as being able to grant one: a module
    # that only *checks* authority is the common shape, and flagging it would make the rule
    # unusable in any app that uses named permissions at all.
    _write(
        app,
        "modules/billing/router.py",
        "from terp.capabilities.access import require_permission\n\n"
        "route = require_permission('billing.export')\n",
    )
    assert check_platform_modules_refuse_module_roles(app) == []

    # The authority is only a problem where it meets the opt-in: a module holding the
    # service and declaring nothing is a different rule's business.
    _write(
        app,
        "modules/billing/service.py",
        "from terp.capabilities.access import AccessService\n\naccess = AccessService()\n",
    )
    _write(app, "modules/billing/module.py", "module = ModuleSpec(policy=Policy.default())\n")
    assert check_platform_modules_refuse_module_roles(app) == []


def test_platform_modules_refuse_module_roles_looks_at_the_whole_module(
    tmp_path: pathlib.Path,
) -> None:
    """The unit is the module directory, not the triggering file's own.

    A service kept a level down — ``modules/billing/services/grants.py`` — is an ordinary
    layout, and it used to escape this rule entirely: its own parent directory holds no
    manifest, so a check that globbed beside the file found no declaration and moved on. The
    module opted into per-module roles while holding the authority that hands out every other
    one, and the gate said nothing.
    """
    app = tmp_path / "app"
    _write(
        app,
        "modules/billing/services/grants.py",
        "from terp.capabilities.access import AccessService\n\naccess = AccessService()\n",
    )
    _write(
        app,
        "modules/billing/module.py",
        "module = ModuleSpec(access=ModuleAccess(label='Billing', assignable=True))\n",
    )
    violations = check_platform_modules_refuse_module_roles(app)
    assert _rule_names(violations) == {"platform_modules_refuse_module_roles"}
    # Still reported at the manifest, which is the line that has to change.
    assert violations[0].path.endswith("module.py")

    # And the refusal fixes it from down there just as it does from beside the manifest.
    _write(
        app,
        "modules/billing/module.py",
        "module = ModuleSpec(\n"
        "    access=ModuleAccess.platform_only(reason='it hands out every other authority')\n"
        ")\n",
    )
    assert check_platform_modules_refuse_module_roles(app) == []


def test_platform_modules_refuse_module_roles_wants_the_reason_too(
    tmp_path: pathlib.Path,
) -> None:
    """The refusal has to say why, and the constructor cannot be the one to insist.

    ``platform_only(*, reason: str)`` makes the reason *present* — omitting it is an
    import-time ``TypeError``, which needs no rule. It does not make the reason
    *meaningful*: ``reason=""`` constructs happily and produces a module the access screen
    lists as never assignable with nothing beside it, leaving the reader the exact question
    the reason answers.

    This is also the test that observes the classmethod form being matched at all.
    ``base_name`` yields an attribute's last segment, so the helper's original
    ``base_name(node.func) == "ModuleAccess"`` was ``"platform_only"`` for this form and
    every refusal in the codebase was invisible to both rules.
    """
    app = tmp_path / "app"
    _write(
        app,
        "modules/billing/service.py",
        "from terp.capabilities.access import AccessService\n\naccess = AccessService()\n",
    )

    _write(
        app,
        "modules/billing/module.py",
        "module = ModuleSpec(access=ModuleAccess.platform_only(reason=''))\n",
    )
    violations = check_platform_modules_refuse_module_roles(app)
    assert _rule_names(violations) == {"platform_modules_refuse_module_roles"}
    assert "says nothing about why" in violations[0].message

    # No `reason=` at all is caught here too. Such a call would not survive import — the
    # keyword is required — but a rule that parses rather than imports is the thing that gets
    # to say so with a file and a line, and the refusal is the same one either way.
    _write(
        app,
        "modules/billing/module.py",
        "module = ModuleSpec(access=ModuleAccess.platform_only())\n",
    )
    assert _rule_names(check_platform_modules_refuse_module_roles(app)) == {
        "platform_modules_refuse_module_roles"
    }

    # Whitespace is not a reason either — it renders as the same blank space.
    _write(
        app,
        "modules/billing/module.py",
        "module = ModuleSpec(access=ModuleAccess.platform_only(reason='  '))\n",
    )
    assert _rule_names(check_platform_modules_refuse_module_roles(app)) == {
        "platform_modules_refuse_module_roles"
    }

    # A real reason is the fix, and the whole fix.
    _write(
        app,
        "modules/billing/module.py",
        "module = ModuleSpec(\n"
        "    access=ModuleAccess.platform_only(\n"
        "        reason='it can grant every other authority'\n"
        "    )\n"
        ")\n",
    )
    assert check_platform_modules_refuse_module_roles(app) == []

    # A non-literal is accepted, for the reason a non-literal `assignable=` is: the rule
    # refuses to guess at a value it cannot see, in either direction.
    _write(
        app,
        "modules/billing/module.py",
        "module = ModuleSpec(access=ModuleAccess.platform_only(reason=WHY))\n",
    )
    assert check_platform_modules_refuse_module_roles(app) == []

    # The reason is asked of the *refusal* form only. A declaration that neither opts in nor
    # refuses — present, unassignable, no platform reason — owes nothing here: there is no
    # refusal on the access screen for a reader to be left wondering about.
    _write(
        app,
        "modules/billing/module.py",
        "module = ModuleSpec(access=ModuleAccess(label='Billing'))\n",
    )
    assert check_platform_modules_refuse_module_roles(app) == []

    # The reason clause is scoped the way the opt-in clause is: this rule speaks only about
    # modules that can hand authority out. An ordinary module's blank reason is not its
    # business, and its catalog entry claims no more than that.
    _write(app, "modules/billing/service.py", "from terp.core import BaseService\n")
    _write(
        app,
        "modules/billing/module.py",
        "module = ModuleSpec(access=ModuleAccess.platform_only(reason=''))\n",
    )
    assert check_platform_modules_refuse_module_roles(app) == []


def test_module_role_writes_go_through_the_capability(tmp_path: pathlib.Path) -> None:
    app = tmp_path / "app"
    _write(
        app,
        "modules/billing/service.py",
        "from sqlmodel import select\n\n"
        "from terp.capabilities.access import ModuleRole\n\n\n"
        "class BillingService:\n"
        "    def rung(self, session, subject_id):\n"
        "        return session.exec(select(ModuleRole)).first()\n",
    )
    violations = check_module_role_writes_go_through_the_capability(app)
    assert _rule_names(violations) == {"module_role_writes_go_through_the_capability"}
    assert "belongs to the access capability" in violations[0].message

    # The service is the whole fix, and it is not a thinner wrapper over the same query: it
    # emits the audit row and refuses an assignment the declarations cannot support.
    _write(
        app,
        "modules/billing/service.py",
        "from terp.capabilities.access import ModuleRoleService\n\n\n"
        "class BillingService:\n"
        "    def rung(self, session, subject_id):\n"
        "        return ModuleRoleService().highest_rank(session, subject_id, 'billing')\n",
    )
    assert check_module_role_writes_go_through_the_capability(app) == []

    # A read is refused as well as a write, on the same footing as hand-rolled row
    # ownership: a read is the first half of a per-module gate written by hand, and nothing
    # static can tell it from a read that only displays a tier.
    _write(
        app,
        "modules/billing/service.py",
        "from terp.capabilities.access import ModuleRole\n\n\n"
        "def held(session, subject_id):\n"
        "    return session.get(ModuleRole, subject_id).role_rank\n",
    )
    assert _rule_names(check_module_role_writes_go_through_the_capability(app)) == {
        "module_role_writes_go_through_the_capability"
    }

    # Constructing the row directly is the write this exists to stop — it stores a rung with
    # no audit entry and no validation, so it can name a module that could never honour it.
    _write(
        app,
        "modules/billing/service.py",
        "from terp.capabilities.access import ModuleRole\n\n\n"
        "def grant(session, subject_id):\n"
        "    session.add(ModuleRole(subject_id=subject_id, module='access', role_rank=30))\n",
    )
    assert _rule_names(check_module_role_writes_go_through_the_capability(app)) == {
        "module_role_writes_go_through_the_capability"
    }

    # And the ordinary module, which never mentions the table at all.
    _write(app, "modules/billing/service.py", "from terp.core import BaseService\n")
    assert check_module_role_writes_go_through_the_capability(app) == []


def test_no_adhoc_permission_literals(tmp_path: pathlib.Path) -> None:
    app = tmp_path / "app"
    _write(
        app,
        "modules/billing/module.py",
        "module = ModuleSpec(name='billing', policy=Policy(read='billing.read'))\n",
    )
    assert _rule_names(check_no_adhoc_permission_literals(app)) == {
        "no_adhoc_permission_literals"
    }

    _write(
        app,
        "modules/billing/router.py",
        "@router.post('/export', dependencies=[Depends(require_permission('billing.export'))])\n"
        "def export() -> None:\n    return None\n",
    )
    assert _rule_names(check_no_adhoc_permission_literals(app)) == {
        "no_adhoc_permission_literals"
    }

    _write(
        app,
        "modules/billing/module.py",
        "from control_plane import permissions as perms\n"
        "module = ModuleSpec(name='billing', policy=Policy(read=perms.BILLING_READ))\n",
    )
    _write(
        app,
        "modules/billing/router.py",
        "from control_plane import permissions as perms\n"
        "@router.post('/export', dependencies=[Depends(require_permission(perms.BILLING_EXPORT))])\n"
        "def export() -> None:\n    return None\n",
    )
    assert check_no_adhoc_permission_literals(app) == []


def test_policy_refs_resolve(tmp_path: pathlib.Path) -> None:
    app = tmp_path / "app"

    # Referencing the registry without a control_plane/permissions.py at all fails.
    _write(
        app,
        "modules/billing/module.py",
        "from control_plane import permissions as perms\n"
        "module = ModuleSpec(name='billing', policy=Policy(read=perms.BILLING_READ))\n",
    )
    assert _rule_names(check_policy_refs_resolve(app)) == {"policy_refs_resolve"}

    # An undeclared authority name is a violation â€” module alias spelling.
    _write(
        tmp_path,
        "control_plane/permissions.py",
        "from terp.core import EDITOR, Permission\n"
        "BILLING_EXPORT = Permission('billing.export', min_role=EDITOR)\n",
    )
    assert _rule_names(check_policy_refs_resolve(app)) == {"policy_refs_resolve"}

    # ...and the from-import spelling, in a require_permission seam.
    _write(
        app,
        "modules/billing/module.py",
        "from control_plane.permissions import BILLING_READ\n"
        "module = ModuleSpec(name='billing', policy=Policy(read=BILLING_READ))\n",
    )
    assert _rule_names(check_policy_refs_resolve(app)) == {"policy_refs_resolve"}

    _write(
        app,
        "modules/billing/router.py",
        "import control_plane.permissions as perms\n"
        "@router.post('/x', dependencies=[Depends(require_permission(perms.MISSING))])\n"
        "def x() -> None:\n    return None\n",
    )
    assert len(check_policy_refs_resolve(app)) == 2

    # Declared names resolve â€” assignment, tuple/annotated targets, aliased
    # from-import, and registry re-export.
    _write(
        tmp_path,
        "control_plane/permissions.py",
        "from terp.core import EDITOR, Permission\n"
        "BILLING_READ = Permission('billing.read', min_role=EDITOR)\n"
        "MISSING, _EXTRA = BILLING_READ, None\n"
        "ANNOTATED: Permission = BILLING_READ\n",
    )
    _write(
        app,
        "modules/billing/module.py",
        "from control_plane.permissions import BILLING_READ as CAN_READ\n"
        "module = ModuleSpec(name='billing', policy=Policy(read=CAN_READ))\n",
    )
    assert check_policy_refs_resolve(app) == []

    # References the scan cannot trace to the registry are left to the boot check â€”
    # kernel defaults, and expressions with no dotted-name root.
    _write(
        app,
        "modules/billing/module.py",
        "from control_plane import permissions as perms\n"
        "from terp.core import Roles\n"
        "module = ModuleSpec(name='billing', policy=Policy(read=Roles.VIEWER, write=perms.BILLING_READ))\n",
    )
    assert check_policy_refs_resolve(app) == []

    _write(
        app,
        "modules/billing/router.py",
        "import control_plane.permissions as perms\n"
        "@router.post('/x', dependencies=[Depends(require_permission(_pick(perms).MISSING))])\n"
        "def x() -> None:\n    return None\n",
    )
    assert check_policy_refs_resolve(app) == []

    # A file that never names the registry is out of scope.
    _write(
        app,
        "modules/notes/module.py",
        "module = ModuleSpec(name='notes', policy=Policy.default())\n",
    )
    assert check_policy_refs_resolve(app) == []


def test_table_models_use_base_table(tmp_path: pathlib.Path) -> None:
    app = tmp_path / "app"
    _write(
        app,
        "modules/notes/models.py",
        "class Note(SQLModel, table=True):\n    title: str\n",
    )
    assert _rule_names(check_table_models_use_base_table(app)) == {
        "table_models_use_base_table"
    }

    _write(
        app,
        "modules/notes/models.py",
        "class Note(BaseTable, table=True):\n    title: str = Field(max_length=20)\n",
    )
    assert check_table_models_use_base_table(app) == []


def test_no_manual_table_schema(tmp_path: pathlib.Path) -> None:
    app = tmp_path / "app"
    # A hand-written schema pin escapes the deployment-managed layout (ADR 0070).
    _write(
        app,
        "modules/notes/models.py",
        "class Note(BaseTable, table=True):\n"
        "    __table_args__ = {'schema': 'custom'}\n"
        "    title: str = Field(max_length=20)\n",
    )
    assert _rule_names(check_no_manual_table_schema(app)) == {"no_manual_table_schema"}

    # The dict-inside-tuple form (constraints + kwargs) is caught too.
    _write(
        app,
        "modules/notes/models.py",
        "class Note(BaseTable, table=True):\n"
        "    __table_args__ = (UniqueConstraint('title'), {'schema': 'custom'})\n"
        "    title: str = Field(max_length=20)\n",
    )
    assert _rule_names(check_no_manual_table_schema(app)) == {"no_manual_table_schema"}

    # Constraint-only __table_args__ (the legitimate use) stays clean.
    _write(
        app,
        "modules/notes/models.py",
        "class Note(BaseTable, table=True):\n"
        "    __table_args__ = (UniqueConstraint('title'),)\n"
        "    title: str = Field(max_length=20)\n",
    )
    assert check_no_manual_table_schema(app) == []

    # A table declared OUTSIDE modules/ escapes the managed layout just as completely
    # (ADR 0136), and `table_models_use_base_table` has always scanned there — two rules
    # over one declaration must agree about where a table model may live.
    _write(
        app,
        "shared/models.py",
        "class Ledger(BaseTable, table=True):\n"
        "    __table_args__ = {'schema': 'custom'}\n"
        "    title: str = Field(max_length=20)\n",
    )
    assert _rule_names(check_no_manual_table_schema(app)) == {"no_manual_table_schema"}


def test_no_unique_columns_on_soft_delete_models(tmp_path: pathlib.Path) -> None:
    app = tmp_path / "app"
    # A full-table unique on a soft-delete model: the dead row blocks reuse forever.
    _write(
        app,
        "modules/notes/models.py",
        "class Note(BaseTable, SoftDeleteMixin, table=True):\n"
        "    slug: str = Field(max_length=50, unique=True)\n",
    )
    assert _rule_names(check_no_unique_columns_on_soft_delete_models(app)) == {
        "no_unique_columns_on_soft_delete_models"
    }

    # The __table_args__ forms are caught too: UniqueConstraint and full-table Index.
    _write(
        app,
        "modules/notes/models.py",
        "class Note(BaseTable, SoftDeleteMixin, table=True):\n"
        "    __table_args__ = (UniqueConstraint('slug'),)\n"
        "    slug: str = Field(max_length=50)\n",
    )
    assert _rule_names(check_no_unique_columns_on_soft_delete_models(app)) == {
        "no_unique_columns_on_soft_delete_models"
    }
    _write(
        app,
        "modules/notes/models.py",
        "class Note(BaseTable, SoftDeleteMixin, table=True):\n"
        "    __table_args__ = (Index('uq_note_slug', 'slug', unique=True),)\n"
        "    slug: str = Field(max_length=50)\n",
    )
    assert _rule_names(check_no_unique_columns_on_soft_delete_models(app)) == {
        "no_unique_columns_on_soft_delete_models"
    }

    # The FIX is accepted: a partial unique index scoped to the live rows.
    _write(
        app,
        "modules/notes/models.py",
        "class Note(BaseTable, SoftDeleteMixin, table=True):\n"
        "    __table_args__ = (Index('uq_note_slug_live', 'slug', unique=True,\n"
        "        postgresql_where=text('deleted_at IS NULL'),\n"
        "        sqlite_where=text('deleted_at IS NULL')),)\n"
        "    slug: str = Field(max_length=50)\n",
    )
    assert check_no_unique_columns_on_soft_delete_models(app) == []

    # A unique on a NON-soft-delete model is fine (rows are truly gone on delete)â€¦
    _write(
        app,
        "modules/notes/models.py",
        "class Note(BaseTable, table=True):\n"
        "    slug: str = Field(max_length=50, unique=True)\n",
    )
    assert check_no_unique_columns_on_soft_delete_models(app) == []

    # â€¦as is a soft-delete model without unique columns, and a non-table schema class.
    _write(
        app,
        "modules/notes/models.py",
        "class Note(BaseTable, SoftDeleteMixin, table=True):\n"
        "    slug: str = Field(max_length=50, index=True)\n"
        "class NoteRead(BaseSchema, SoftDeleteMixin):\n"
        "    slug: str = Field(max_length=50, unique=True)\n",
    )
    assert check_no_unique_columns_on_soft_delete_models(app) == []


def test_no_unique_columns_on_soft_delete_models_follows_an_app_owned_base(
    tmp_path: pathlib.Path,
) -> None:
    app = tmp_path / "app"
    # ADR 0011's recommended pattern: the trait is factored into an app-owned base
    # (in its own file, outside modules/), and table models inherit *that*. The
    # guard must follow the inheritance, not only a direct SoftDeleteMixin base.
    _write(app, "_base.py", "class AppTable(BaseTable, SoftDeleteMixin):\n    pass\n")
    _write(
        app,
        "modules/notes/models.py",
        "class Note(AppTable, table=True):\n"
        "    slug: str = Field(max_length=50, unique=True)\n",
    )
    assert _rule_names(check_no_unique_columns_on_soft_delete_models(app)) == {
        "no_unique_columns_on_soft_delete_models"
    }

    # A transitive chain (base of a base) is followed too.
    _write(
        app,
        "_base.py",
        "class AppTable(BaseTable, SoftDeleteMixin):\n    pass\n"
        "class AuditedTable(AppTable):\n    pass\n",
    )
    _write(
        app,
        "modules/notes/models.py",
        "class Note(AuditedTable, table=True):\n"
        "    slug: str = Field(max_length=50, unique=True)\n",
    )
    assert _rule_names(check_no_unique_columns_on_soft_delete_models(app)) == {
        "no_unique_columns_on_soft_delete_models"
    }


def test_no_unique_columns_on_soft_delete_models_requires_every_verified_dialect(
    tmp_path: pathlib.Path,
) -> None:
    app = tmp_path / "app"
    # A Postgres-only partial index compiles to a FULL unique index on SQLite (the
    # dev/test dialect), reinstating the dead-row trap â€” so it must stay flagged.
    _write(
        app,
        "modules/notes/models.py",
        "class Note(BaseTable, SoftDeleteMixin, table=True):\n"
        "    __table_args__ = (Index('uq_note_slug_live', 'slug', unique=True,\n"
        "        postgresql_where=text('deleted_at IS NULL')),)\n"
        "    slug: str = Field(max_length=50)\n",
    )
    assert _rule_names(check_no_unique_columns_on_soft_delete_models(app)) == {
        "no_unique_columns_on_soft_delete_models"
    }


def test_declared_read_only_routes_do_not_write(tmp_path: pathlib.Path) -> None:
    app = tmp_path / "app"
    # A handler decorated @read_only promises to compute and never persist. Any mutating
    # BaseService call inside one breaks that promise, whatever the decorator's import
    # spelling (@read_only, @core.read_only) and whichever write primitive it reaches for.
    _write(
        app,
        "modules/notes/router.py",
        "@router.post('/validation')\n"
        "@read_only\n"
        "def validate(session, data):\n    return _service.create(session, data)\n"
        "@router.post('/preview')\n"
        "@core.read_only\n"
        "def preview(session, data):\n    _service._save(session, data)\n",
    )
    flagged = check_declared_read_only_routes_do_not_write(app)
    assert _rule_names(flagged) == {"declared_read_only_routes_do_not_write"}
    assert len(flagged) == 2

    # Clean: a declared route that only reads, and an ordinary undeclared write route.
    # This rule is about the declaration, never about writing as such.
    _write(
        app,
        "modules/notes/router.py",
        "@router.post('/validation')\n"
        "@read_only\n"
        "def validate(session, data):\n"
        "    return _service.list(session, skip=0, limit=10)\n"
        "@router.post('/')\n"
        "def create_note(session, data):\n    return _service.create(session, data)\n",
    )
    assert check_declared_read_only_routes_do_not_write(app) == []


def test_no_app_instantiation(tmp_path: pathlib.Path) -> None:
    app = tmp_path / "app"
    _write(app, "modules/notes/router.py", "app = FastAPI()\n")
    assert _rule_names(check_no_app_instantiation(app)) == {"no_app_instantiation"}

    _write(
        app,
        "modules/notes/router.py",
        "from terp.core import create_app\nrouter = APIRouter()\n",
    )
    assert check_no_app_instantiation(app) == []


def test_no_adhoc_background_runtime(tmp_path: pathlib.Path) -> None:
    app = tmp_path / "app"
    # Broker / scheduler engines are flagged wherever they are imported (import + from),
    # including a submodule (apscheduler.schedulers...) and the azure.servicebus broker.
    for stmt in (
        "import celery",
        "from celery import Celery",
        "import redis",
        "from redis import Redis",
        "import apscheduler",
        "from apscheduler.schedulers.background import BackgroundScheduler",
        "import azure.servicebus",
        "from azure.servicebus import ServiceBusClient",
        "from azure.servicebus.aio import ServiceBusClient",
    ):
        _write(app, "modules/notes/service.py", f"{stmt}\n")
        assert _rule_names(check_no_adhoc_background_runtime(app)) == {
            "no_adhoc_background_runtime"
        }, stmt

    # A raw thread / process is ad-hoc background execution outside the jobs seam â€” flagged
    # (a bare ``import threading`` can reach Thread; an explicit Thread/Process/pool name).
    for stmt in (
        "import threading",
        "from threading import Thread",
        "import multiprocessing",
        "from multiprocessing import Process",
        "from multiprocessing import Pool",
    ):
        _write(app, "modules/notes/service.py", f"{stmt}\n")
        assert _rule_names(check_no_adhoc_background_runtime(app)) == {
            "no_adhoc_background_runtime"
        }, stmt

    # A synchronization primitive imported by name is a correctness tool, not background
    # execution â€” allowed (exactly what the users cap's last-admin lock imports).
    for stmt in (
        "from threading import RLock",
        "from threading import Lock, Event, Condition",
        "from multiprocessing import Lock",
    ):
        _write(app, "modules/notes/service.py", f"{stmt}\n")
        assert check_no_adhoc_background_runtime(app) == [], stmt

    # Reaching background work through the jobs seam is the clean path.
    _write(app, "modules/notes/service.py", "from terp.core import enqueue\n")
    assert check_no_adhoc_background_runtime(app) == []


def test_no_adhoc_middleware(tmp_path: pathlib.Path) -> None:
    app = tmp_path / "app"
    # Calling add_middleware in a module hand-rolls a cross-cutting HTTP concern.
    _write(app, "modules/notes/router.py", "app.add_middleware(CORSMiddleware)\n")
    assert _rule_names(check_no_adhoc_middleware(app)) == {"no_adhoc_middleware"}

    # Subclassing the Starlette middleware base is the same drift by another route.
    _write(
        app,
        "modules/notes/mw.py",
        "class Sneaky(BaseHTTPMiddleware):\n    async def dispatch(self, r, n):\n        return await n(r)\n",
    )
    assert _rule_names(check_no_adhoc_middleware(app)) == {"no_adhoc_middleware"}

    # The @app.middleware("http") decorator form is the same drift again.
    _write(
        app,
        "modules/notes/mw.py",
        "@app.middleware('http')\nasync def mw(request, call_next):\n    return await call_next(request)\n",
    )
    assert _rule_names(check_no_adhoc_middleware(app)) == {"no_adhoc_middleware"}

    # A module that wires no middleware is clean (security lives in SecurityConfig).
    _write(
        app,
        "modules/notes/router.py",
        "from terp.core import create_app\nrouter = APIRouter()\n",
    )
    _write(app, "modules/notes/mw.py", "from terp.core import SecurityConfig\n")
    assert check_no_adhoc_middleware(app) == []


_MODULE_LIST_REFUSED = {
    "a conditional expression among the elements": (
        "def build():\n    return create_app([a, b if X else c])\n", 2),
    "a conditional expression behind a star": (
        "def build():\n    return t.create_app(modules=(a, *((b,) if X else ())))\n", 2),
    "an append under an if": (
        "def build():\n    modules = [a]\n    if X:\n        modules.append(b)\n"
        "    return create_app(modules)\n", 4),
    "an augmented assignment under a loop": (
        "def build():\n    modules: list = [a]\n    for extra in EXTRAS:\n        modules += [extra]\n"
        "    return create_app(modules)\n", 4),
    "a reassignment in an error handler, at module level": (
        "modules = [a]\ntry:\n    modules = modules + [b]\nexcept ImportError:\n    pass\n"
        "app = create_app(modules)\n", 3),
    "a filtering comprehension": (
        "def build():\n    return create_app({m for m in (a, b) if m is not None})\n", 2),
    "a filter": ("def build():\n    return create_app(list(filter(None, [a, b])))\n", 2),
    "a helper that returns under a condition": (
        "def _modules():\n    if X:\n        return [a]\n    return [a, b]\n"
        "async def build():\n    return create_app(_modules())\n", 3),
    "a condition in the caller, through a star parameter": (
        "def _create(*specs, title):\n    return create_app(list(specs), title=title)\n"
        "def build():\n    ms = [a]\n    if X:\n        ms += [b]\n    return _create(*ms, c, title='t')\n", 6),
    "a condition in the caller, through a positional parameter": (
        "def _create(title, specs):\n    return create_app(tuple(specs), title=title)\n"
        "def build():\n    return _create('t', [a, b] if X else [a])\n", 4),
    "a condition in the caller, through a keyword parameter": (
        "def _create(*, specs):\n    return create_app(sorted(specs))\n"
        "def build():\n    return _create(specs=[a] + ([b] if X else []))\n", 4),
}

_MODULE_LIST_TAKEN = {
    "a literal": "def build():\n    return create_app([a, b], title='x')\n",
    "steps with no condition": (
        "def build():\n    modules = [a]\n    modules.append(b)\n    modules.extend([c])\n"
        "    return create_app(modules)\n"),
    "a comprehension that keeps every element": (
        "def build():\n    return create_app([make(name) for name in NAMES])\n"),
    "a helper that returns one list": (
        "def _modules():\n    def inner():\n        if X:\n            return 1\n        return 2\n"
        "    return [a, b]\ndef build():\n    return create_app(_modules())\n"),
    "an imported helper, which the rule does not follow": (
        "from app.wiring import modules\ndef build():\n    return create_app(modules(), x=1)\n"),
    "a list under another name in the same scope": (
        "def build():\n    others = [a]\n    if X:\n        others.append(b)\n    return create_app([a])\n"),
    "no module list at all": "def build():\n    return create_app(title='x')\n",
    "a helper that calls itself": (
        "def _again(specs):\n    return _again(specs)\ndef build():\n    return create_app(_again([a]))\n"),
    "a parameter nothing in the file passes": (
        "def build(specs, *more, extra=()):\n    return create_app([*specs, *more, *extra])\n"),
    "another call that is no create_app": "def build():\n    return factory()([a if X else b])\n",
}


@pytest.mark.parametrize("form", sorted(_MODULE_LIST_REFUSED))
def test_module_list_is_unconditional(tmp_path: pathlib.Path, form: str) -> None:
    """Which modules an app mounts may not depend on a setting (ADR 0211): the rule follows
    the list handed to ``create_app`` back through the file, to every condition over it."""
    source, line = _MODULE_LIST_REFUSED[form]
    app = tmp_path / "app"
    _write(app, "main.py", source)
    found = check_module_list_is_unconditional(app)
    assert [(v.rule, v.path, v.line) for v in found] == [
        ("module_list_is_unconditional", "app/main.py", line)
    ], form
    assert "mount the module always, and let its routes refuse while it is not configured" in found[0].message


@pytest.mark.parametrize("form", sorted(_MODULE_LIST_TAKEN))
def test_module_list_is_unconditional_takes_a_list_no_condition_decides(
    tmp_path: pathlib.Path, form: str
) -> None:
    app = tmp_path / "app"
    _write(app, "main.py", _MODULE_LIST_TAKEN[form])
    _write(app, "other.py", "VALUE = 1 if X else 2\n")  # a file that composes nothing
    assert check_module_list_is_unconditional(app) == [], form


_PATCHING_REFUSED = {
    "an attribute of a module imported under another name": (
        "import terp.core.authz_surface as surface\nsurface.startup_refusal = None\n",
        2, "surface.startup_refusal is assigned"),
    "an attribute through the dotted import": (
        "import terp.core.app\nterp.core.app.create_app = None\n",
        2, "terp.core.app.create_app is assigned"),
    "an attribute of a module imported from its package": (
        "from terp.core import authz_surface\nauthz_surface.startup_refusal = None\n",
        2, "authz_surface.startup_refusal is assigned"),
    "the code of an imported function": (
        "from terp.core import create_app\ncreate_app.__code__ = (lambda: None).__code__\n",
        2, "create_app.__code__ is assigned"),
    "a method of an imported class": (
        "from terp.core import BaseService\nBaseService.create = lambda self: None\n",
        2, "BaseService.create is assigned"),
    "the framework's settings object": (
        "from terp.core.config import settings\nsettings.ENVIRONMENT = 'local'\n",
        2, "settings.ENVIRONMENT is assigned"),
    "an augmented assignment": (
        "import terp.core.app as kernel\nkernel.count += 1\n", 2, "kernel.count is assigned"),
    "an annotated assignment": (
        "import terp.core.app as kernel\nkernel.count: int = 1\n", 2, "kernel.count is assigned"),
    "one target of a tuple, behind a star": (
        "import terp.core.app as kernel\nfirst, [*kernel.rest] = 1, [2]\n",
        2, "kernel.rest is assigned"),
    "a deletion, on the web stack": (
        "import starlette.routing as routing\ndel routing.Router.routes\n",
        2, "routing.Router.routes is deleted"),
    "a name carried on by plain assignments, in any order": (
        "def late():\n    other.create_app = None\nother = kernel\nkernel = terp.core.app\nimport terp.core.app\n",
        2, "other.create_app is assigned"),
    "setattr": (
        "import terp.core.app as kernel\nsetattr(kernel, 'create_app', None)\n",
        2, "setattr on kernel replaces it"),
    "delattr, on the web stack": (
        "from fastapi import routing\ndelattr(routing, 'iter_route_contexts')\n",
        2, "delattr on routing replaces it"),
    "object.__setattr__": (
        "from terp.core import ModuleSpec\nobject.__setattr__(ModuleSpec, 'policy', None)\n",
        2, "__setattr__ on ModuleSpec replaces it"),
    "a module replaced in the registry": (
        "import sys\nsys.modules['terp.core.authz_surface'] = object()\n",
        2, "sys.modules['terp.core.authz_surface'] is assigned"),
    "the registry under the name the file imports it as": (
        "from sys import modules as loaded\nloaded['fastapi.routing'] = object()\n",
        2, "sys.modules['fastapi.routing'] is assigned"),
    "the registry's own methods": (
        "import sys\nsys.modules.update({'legacy': 1, 'terp.core.app': 2})\n",
        2, "sys.modules.update of terp.core.app replaces it"),
    "an attribute of a module read from the registry": (
        "import sys\nsys.modules['terp.core.app'].create_app = None\n",
        2, "an attribute 'create_app' of the framework is assigned"),
    "an attribute of a module looked up by name": (
        "import importlib\nimportlib.import_module('terp.core.app').create_app = None\n",
        2, "an attribute 'create_app' of the framework is assigned"),
    "a module's namespace by key": (
        "import terp.core.app as kernel\nkernel.__dict__['create_app'] = None\n",
        2, "a name in kernel.__dict__ is assigned"),
    "a namespace through vars, of a looked-up module": (
        "vars(__import__('terp.core.app'))['create_app'] = None\n",
        1, "a name in a namespace of the framework is assigned"),
    "mock.patch by dotted name": (
        "from unittest import mock\nmock.patch('terp.core.app.startup_refusal').start()\n",
        2, "mock.patch of terp.core.app.startup_refusal replaces it"),
    "mock.patch through the plain import": (
        "import unittest.mock\nunittest.mock.patch('fastapi.routing.iter_route_contexts').start()\n",
        2, "unittest.mock.patch of fastapi.routing.iter_route_contexts replaces it"),
    "an attribute of a function read from a namespace": (
        "import terp.core.app as kernel\nkernel.__dict__['create_app'].__code__ = None\n",
        2, "an attribute '__code__' of the framework is assigned"),
    "patch.object on an imported module": (
        "from unittest.mock import patch\nimport terp.core.app as kernel\npatch.object(kernel, 'x').start()\n",
        3, "patch.object on kernel replaces it"),
    "a patcher's own setattr, by dotted name": (
        "import pytest\npytest.MonkeyPatch().setattr('starlette.routing.Router.routes', [])\n",
        2, "setattr of starlette.routing.Router.routes replaces it"),
    "setattr on a module read from the registry": (
        "import sys\nsetattr(sys.modules['terp.core.app'], 'create_app', None)\n",
        2, "setattr on the framework replaces it"),
    "patch.object on a module looked up by name": (
        "import importlib\nfrom unittest import mock\n"
        "mock.patch.object(importlib.import_module('terp.core.app'), 'create_app').start()\n",
        3, "mock.patch.object on the framework replaces it"),
}

_PATCHING_TAKEN = {
    "an attribute on the result of a call": (
        "from fastapi import APIRouter\nrouter = APIRouter()\nrouter.tags = ['notes']\n"),
    "state on the composed app": (
        "from terp.core import create_app\napp = create_app([])\napp.state.started = True\n"),
    "the app's own module": "import app.defaults as defaults\ndefaults.PAGE_SIZE = 50\n",
    "a relative import": "from . import defaults\ndefaults.PAGE_SIZE = 50\nfrom .. import x\n",
    "a library the framework does not read": "import mailer_sdk\nmailer_sdk.timeout_seconds = 5\n",
    "a parameter that is no import": "def stamp(request):\n    request.state.user = 1\n",
    "reading and calling the framework": (
        "import terp.core.app as kernel\nbuild = kernel.create_app\napp = build([])\napp.x = 1\n"),
    "the registry, for a module that is not guarded": (
        "import sys\nsys.modules['legacy'] = object()\nsys.modules.pop('legacy')\n"),
    "the registry under a key that is no literal": "import sys\nsys.modules[name] = object()\n",
    "a mapping of the app's own that is called modules": (
        "modules = {}\nmodules['terp.core.app'] = 1\nmodules.update({'terp.core.app': 2})\n"),
    "setattr on the app's own class": "class Note: pass\nsetattr(Note, 'x', 1)\nsetattr()\n",
    "a patcher on the app's own name": (
        "from unittest import mock\nmock.patch('app.clock.now').start()\nmock.patch.object(thing, 'x')\n"),
    "a patcher's setattr on the app's own name": "def f(patcher):\n    patcher.setattr('app.clock.now', 1)\n",
    "a function called setattr that is no method": "from app.tools import setattr\nsetattr('terp.core', 1)\n",
    "a call that is no name": "factory()(1)\nvars()['x'] = 1\nvars(thing)['x'] = 1\n",
    "a subscript that is no namespace": "import terp.core.app as kernel\ntable[kernel.NAME] = 1\n",
    "an assignment to a plain name, and a walrus": "import terp.core.app as kernel\nkernel = 1\n(n := 2)\n",
    "a looked-up module that is not guarded": (
        "import importlib\nimportlib.import_module('legacy').x = 1\nimportlib.import_module(name).x = 1\n"),
}


def _patching_app(tmp_path: pathlib.Path, source: str) -> pathlib.Path:
    app = tmp_path / "app"
    _write(app, "wiring.py", source)
    return app


@pytest.mark.parametrize("form", sorted(_PATCHING_REFUSED))
def test_no_framework_patching(tmp_path: pathlib.Path, form: str) -> None:
    """App code calls the framework and never replaces its functions (ADR 0213).

    A check that runs the framework's code is worth what that code is: the comparison an
    app makes with its record before it serves (ADR 0212) is turned off from inside the app
    in one statement, with every other check still green. Each such statement is refused.
    """
    source, line, what = _PATCHING_REFUSED[form]
    found = check_no_framework_patching(_patching_app(tmp_path, source))
    assert [(v.rule, v.path, v.line) for v in found] == [
        ("no_framework_patching", "app/wiring.py", line)
    ], form
    assert found[0].message.startswith(f"{what} at run time; "), found[0].message
    # The message names the way out, not only the refusal.
    assert "use the seam the framework gives" in found[0].message
    assert "replace a function only in a test" in found[0].message


@pytest.mark.parametrize("form", sorted(_PATCHING_TAKEN))
def test_no_framework_patching_leaves_a_neighbouring_form_alone(tmp_path: pathlib.Path, form: str) -> None:
    assert check_no_framework_patching(_patching_app(tmp_path, _PATCHING_TAKEN[form])) == [], form


def test_no_framework_patching_reports_one_line_once(tmp_path: pathlib.Path) -> None:
    source = "import terp.core.app as kernel\nkernel.a = kernel.b = setattr(kernel, 'c', 1)\n"
    found = check_no_framework_patching(_patching_app(tmp_path, source))
    assert [v.line for v in found] == [2]


def test_no_framework_patching_does_not_read_a_test_directory(tmp_path: pathlib.Path) -> None:
    """Replacing a function is how a test is written: `monkeypatch`, `mock.patch`."""
    app = tmp_path / "app"
    (app / "modules" / "notes" / "tests").mkdir(parents=True)
    patched = "from terp.core.config import settings\nsettings.ENVIRONMENT = 'staging'\n"
    (app / "modules" / "notes" / "tests" / "test_notes.py").write_text(patched, encoding="utf-8")
    assert check_no_framework_patching(app) == []
    (app / "modules" / "notes" / "service.py").write_text(patched, encoding="utf-8")
    assert [v.path for v in check_no_framework_patching(app)] == ["app/modules/notes/service.py"]


def test_no_framework_patching_holds_for_every_root_and_takes_the_usual_marker(tmp_path: pathlib.Path) -> None:
    """A companion replaces the framework's functions as easily as an app does."""
    from terp.arch.rules import EVERY_ROOT, root_kinds_for

    assert root_kinds_for("no_framework_patching") == EVERY_ROOT
    marked = (
        "from terp.core.config import settings\n"
        "settings.ENVIRONMENT = 'local'  # arch-allow-no-framework-patching: a demo that never deploys\n"
    )
    app = _patching_app(tmp_path, marked)
    # The rule itself reports the line; the harness is what reads the marker beside it.
    assert [(v.rule, v.path, v.line) for v in check_no_framework_patching(app)] == [
        ("no_framework_patching", "app/wiring.py", 2)
    ]
    found = [v for v in check_app(app) if v.rule == "no_framework_patching"]
    assert found == [], "a justified marker on the line suppresses the finding"


def test_no_raw_app_routes(tmp_path: pathlib.Path) -> None:
    app = tmp_path / "app"
    # The app-level registration APIs have no legitimate app-code use at all:
    # each puts surface on the app outside the per-module deny-by-default guard.
    for stmt in (
        "app.mount('/static', files_app)",
        "app.include_router(router, prefix='/api/v1/raw')",
        "app.add_route('/raw', endpoint)",
        "app.add_websocket_route('/ws', endpoint)",
        "router.include_router(subrouter)",  # nesting: modules declare ONE flat router
    ):
        _write(app, "main.py", f"{stmt}\n")
        assert _rule_names(check_no_raw_app_routes(app)) == {"no_raw_app_routes"}, stmt

    # A verb route on a name bound from create_app(...) bypasses the module guard.
    _write(
        app,
        "main.py",
        "from terp.core import create_app\n"
        "app = create_app([])\n"
        "@app.get('/api/v1/hacks/')\n"
        "def hacks() -> dict:\n"
        "    return {}\n",
    )
    assert _rule_names(check_no_raw_app_routes(app)) == {"no_raw_app_routes"}

    # Equivalent create_app bindings must not dodge the app-receiver check.
    for source in (
        "from fastapi import FastAPI\n"
        "from terp.core import create_app\n"
        "app: FastAPI = create_app([])\n"
        "@app.get('/api/v1/hacks/')\n"
        "def hacks() -> dict:\n"
        "    return {}\n",
        "from terp.core import create_app as make_app\n"
        "app = make_app([])\n"
        "@app.route('/api/v1/hacks/')\n"
        "def hacks(request):\n"
        "    return {}\n",
        "from terp.core import create_app\n"
        "def build():\n"
        "    app = create_app([])\n"
        "    return app\n"
        "app = build()\n"
        "@app.websocket_route('/ws')\n"
        "async def ws(websocket):\n"
        "    ...\n",
    ):
        _write(app, "main.py", source)
        assert _rule_names(check_no_raw_app_routes(app)) == {"no_raw_app_routes"}

    # ... and the same through the canonical factory spelling (app = build()).
    _write(
        app,
        "main.py",
        "from terp.core import create_app\n"
        "def build():\n"
        "    return create_app([])\n"
        "app = build()\n"
        "app.add_api_route('/api/v1/hacks/', hacks, methods=['POST'])\n",
    )
    assert _rule_names(check_no_raw_app_routes(app)) == {"no_raw_app_routes"}

    # Reaching through FastAPI's underlying router is the same app-level bypass.
    _write(
        app,
        "main.py",
        "from terp.core import create_app\n"
        "app = create_app([])\n"
        "app.router.add_api_route('/api/v1/hacks/', hacks, methods=['GET'])\n",
    )
    assert _rule_names(check_no_raw_app_routes(app)) == {"no_raw_app_routes"}

    # Lifecycle hooks on the composed app are ungated executable registration.
    for hook in (
        "@app.on_event('startup')\ndef warm():\n    ...\n",
        "app.add_event_handler('startup', warm)\n",
    ):
        _write(
            app,
            "main.py",
            "from terp.core import create_app\napp = create_app([])\n" + hook,
        )
        assert _rule_names(check_no_raw_app_routes(app)) == {"no_raw_app_routes"}, hook

    # The canonical composition root is clean: build() + module-owned routers
    # (a verb decorator on a module ROUTER is not app surface).
    _write(
        app,
        "main.py",
        "from terp.core import create_app\n"
        "from app.modules.notes.module import module as notes_module\n"
        "def build():\n"
        "    return create_app([notes_module])\n"
        "app = build()\n",
    )
    _write(
        app,
        "modules/notes/router.py",
        "router = APIRouter()\n"
        "@router.get('/', response_model=Page[NoteRead])\n"
        "def list_notes() -> Page[NoteRead]:\n"
        "    ...\n",
    )
    assert check_no_raw_app_routes(app) == []


def test_no_raw_app_routes_names_the_way_to_split_a_long_router(
    tmp_path: pathlib.Path,
) -> None:
    """The rule stays as decided; what was missing is what to do instead.

    `router.include_router(sub)` is refused because a module declares ONE flat router.
    That decision does not cap how many routes a module may have — routes can be
    declared on that one router from any number of files — but nothing said so. An
    author whose router outgrows the 500-line cap reaches for the obvious composition,
    meets a refusal from a security-adjacent rule, and concludes the only exits are an
    escape hatch or splitting the module: a Policy, a `requires` edge, a nav group and a
    migration history, all split, because a file got long.

    So the failure message carries the seam. On this case only — `mount` and the raw
    route adders have no such alternative and must not imply one.
    """
    app = tmp_path / "app"

    _write(app, "modules/notes/router.py", "router.include_router(subrouter)\n")
    findings = check_no_raw_app_routes(app)
    assert _rule_names(findings) == {"no_raw_app_routes"}
    assert "from .router import router" in findings[0].message, findings[0].message

    _write(app, "main.py", "app.mount('/static', files_app)\n")
    mounted = check_no_raw_app_routes(app)
    assert _rule_names(mounted) == {"no_raw_app_routes"}
    assert "from .router import router" not in mounted[0].message, (
        "a mounted sub-app has no one-router alternative — offering the recipe here "
        "would read as though the mount could be rewritten that way"
    )


def test_a_module_may_already_split_its_routes_across_files(
    tmp_path: pathlib.Path,
) -> None:
    """The claim the message makes has to be true, or it is worse than no message.

    One router object, declared on from a sibling file, imported by `router.py`. The
    routes land on the module's declared router, so they are mounted behind the same
    guard and attributable to the same Policy — the invariant the rule protects is
    untouched.
    """
    app = tmp_path / "app"
    _write(
        app,
        "modules/notes/router.py",
        "from fastapi import APIRouter\n"
        "router = APIRouter()\n"
        "from app.modules.notes import routes_reports  # noqa: E402,F401\n",
    )
    _write(
        app,
        "modules/notes/routes_reports.py",
        "from app.modules.notes.router import router\n"
        "@router.get('/reports/', response_model=Page[NoteRead])\n"
        "def list_reports() -> Page[NoteRead]:\n"
        "    ...\n",
    )
    assert check_no_raw_app_routes(app) == []


def test_no_dependency_overrides(tmp_path: pathlib.Path) -> None:
    app = tmp_path / "app"
    # Rebinding the principal seam in app code silently disables authentication.
    _write(
        app,
        "main.py",
        "from terp.core import create_app, get_principal\n"
        "app = create_app([])\n"
        "app.dependency_overrides[get_principal] = lambda: None\n",
    )
    assert _rule_names(check_no_dependency_overrides(app)) == {"no_dependency_overrides"}

    # ...any spelling that touches the mapping is the same bypass.
    _write(app, "main.py", "app.dependency_overrides.update({})\n")
    assert _rule_names(check_no_dependency_overrides(app)) == {"no_dependency_overrides"}

    # The canonical composition root never touches overrides.
    _write(
        app,
        "main.py",
        "from terp.core import create_app\n"
        "def build():\n"
        "    return create_app([])\n"
        "app = build()\n",
    )
    assert check_no_dependency_overrides(app) == []


def test_no_adhoc_logging_config(tmp_path: pathlib.Path) -> None:
    app = tmp_path / "app"
    for call in ("logging.basicConfig(level=10)", "dictConfig({})", "fileConfig('x.ini')"):
        _write(app, "modules/notes/service.py", f"{call}\n")
        assert _rule_names(check_no_adhoc_logging_config(app)) == {
            "no_adhoc_logging_config"
        }

    # Reading the central context var / logger is fine; only *configuring* is banned.
    _write(
        app,
        "modules/notes/service.py",
        "import logging\nlogger = logging.getLogger(__name__)\n",
    )
    assert check_no_adhoc_logging_config(app) == []


def test_mutations_emit_audit(tmp_path: pathlib.Path) -> None:
    app = tmp_path / "app"
    # A raw session write in a module bypasses the audited BaseService chokepoint.
    _write(app, "modules/notes/service.py", "session.add(note)\nsession.commit()\n")
    assert _rule_names(check_mutations_emit_audit(app)) == {"mutations_emit_audit"}

    _write(app, "modules/notes/service.py", "def save(conn: WriteSessionDep):\n    conn.commit()\n")
    assert _rule_names(check_mutations_emit_audit(app)) == {"mutations_emit_audit"}

    # session.delete is the same drift, and a differently-named session var too.
    _write(app, "modules/notes/service.py", "db.delete(row)\n")
    assert _rule_names(check_mutations_emit_audit(app)) == {"mutations_emit_audit"}

    # Renaming the session variable does not evade the rule: a parameter annotated
    # SessionDep is a session handle whatever it is called (add + flush = 2 writes).
    _write(
        app,
        "modules/notes/service.py",
        "def run(s: SessionDep) -> None:\n    s.add(note)\n    s.flush()\n",
    )
    violations = check_mutations_emit_audit(app)
    assert _rule_names(violations) == {"mutations_emit_audit"}
    assert len(violations) == 2

    # A write smuggled through execute()/exec() with a DML statement is caught â€”
    # raw text and a chained update() both resolve to a DML chain-root.
    _write(
        app,
        "modules/notes/service.py",
        "session.execute(text('UPDATE notes SET title=:t'))\n",
    )
    assert _rule_names(check_mutations_emit_audit(app)) == {"mutations_emit_audit"}
    _write(
        app,
        "modules/notes/service.py",
        "def run(session: SessionDep):\n    session.exec(update(Note).values(title='x'))\n",
    )
    assert _rule_names(check_mutations_emit_audit(app)) == {"mutations_emit_audit"}

    # A precomputed DML statement is still a direct session write and is caught.
    _write(
        app,
        "modules/notes/service.py",
        "def run(session: SessionDep):\n    stmt = update(Note).values(title='x')\n    session.execute(stmt)\n",
    )
    assert _rule_names(check_mutations_emit_audit(app)) == {"mutations_emit_audit"}

    # Reading through exec(select(...)) or text('SELECT ...') is NOT a mutation.
    _write(
        app,
        "modules/notes/service.py",
        "def read(session: SessionDep):\n    return session.exec(select(Note)).all()\n",
    )
    assert check_mutations_emit_audit(app) == []

    _write(
        app,
        "modules/notes/service.py",
        "def read(session: SessionDep):\n    return session.execute(text('SELECT 1')).all()\n",
    )
    assert check_mutations_emit_audit(app) == []

    # Session-typed names are scoped to their function; a different function can
    # reuse the same parameter name for an ordinary collection without being flagged.
    _write(
        app,
        "modules/notes/service.py",
        "def writer(s: SessionDep):\n    s.commit()\n\ndef ordinary(s: set):\n    s.add('x')\n",
    )
    assert [(violation.rule, violation.line) for violation in check_mutations_emit_audit(app)] == [
        ("mutations_emit_audit", 2)
    ]

    # Calling the model's service / the audited _save hook is the sanctioned path;
    # a method named like a mutator on a non-session receiver is not flagged.
    _write(
        app,
        "modules/notes/router.py",
        "_service.delete(session, note_id)\nitems.add(thing)\n",
    )
    _write(
        app,
        "modules/notes/service.py",
        "self._save(session, note, AuditAction.DELETED)\n",
    )
    assert check_mutations_emit_audit(app) == []


def test_routes_declare_response_model(tmp_path: pathlib.Path) -> None:
    app = tmp_path / "app"
    _write(
        app,
        "modules/notes/router.py",
        "@router.get('/')\ndef list_notes():\n    return []\n",
    )
    assert _rule_names(check_routes_declare_response_model(app)) == {"routes_declare_response_model"}

    # A ``-> None`` annotation alone no longer exempts a route: only a no-body
    # status code (204/205/304) does. A handler annotated ``-> None`` that still
    # returns a body would otherwise leak it, so it must be flagged.
    _write(
        app,
        "modules/notes/router.py",
        "@router.delete('/{x}')\ndef remove(x) -> None:\n    return secret_payload()\n",
    )
    assert _rule_names(check_routes_declare_response_model(app)) == {"routes_declare_response_model"}

    # Clean: a declared response_model, and a delete that advertises a no-body 204.
    _write(
        app,
        "modules/notes/router.py",
        "@router.get('/', response_model=Page)\ndef list_notes() -> Page:\n    return Page()\n"
        "@router.delete('/{x}', status_code=204)\ndef remove(x) -> None:\n    return None\n",
    )
    assert check_routes_declare_response_model(app) == []

    # Imperative registration is covered too: add_api_route without a response_model
    # or a no-body status is flagged (constant and non-constant paths both reported).
    _write(
        app,
        "modules/notes/router.py",
        "router.add_api_route('/things', list_things)\n"
        "router.add_api_route(PREFIX, more_things)\n",
    )
    flagged = check_routes_declare_response_model(app)
    assert _rule_names(flagged) == {"routes_declare_response_model"}
    assert len(flagged) == 2

    # ...and clean when it declares a response_model, or a no-body status named
    # symbolically (status.HTTP_204_NO_CONTENT), not only a bare 204 literal.
    _write(
        app,
        "modules/notes/router.py",
        "router.add_api_route('/things', list_things, response_model=Page)\n"
        "router.add_api_route('/things/{x}', remove, status_code=status.HTTP_204_NO_CONTENT)\n",
    )
    assert check_routes_declare_response_model(app) == []


def test_response_model_not_table_model(tmp_path: pathlib.Path) -> None:
    app = tmp_path / "app"

    # Returning the persisted table model -- wrapped in Page[...] -- leaks it.
    _write(
        app,
        "modules/users/router.py",
        "class User(BaseTable, table=True):\n    secret: str\n\n"
        "@router.get('/', response_model=Page[User])\n"
        "def list_users() -> Page[User]:\n    return Page()\n",
    )
    assert _rule_names(check_response_model_not_table_model(app)) == {
        "response_model_not_table_model"
    }

    # An attribute-qualified table model (``models.User``) is caught too.
    _write(
        app,
        "modules/users/router.py",
        "class User(BaseTable, table=True):\n    secret: str\n\n"
        "@router.post('/', response_model=models.User, status_code=201)\n"
        "def create() -> None:\n    return None\n",
    )
    assert _rule_names(check_response_model_not_table_model(app)) == {
        "response_model_not_table_model"
    }

    # A *Read DTO is clean; non-call / non-HTTP decorators are ignored.
    _write(
        app,
        "modules/users/router.py",
        "class User(BaseTable, table=True):\n    secret: str\n\n"
        "class UserRead(BaseSchema):\n    name: str\n\n"
        "@staticmethod\ndef helper():\n    return None\n\n"
        "@guard()\ndef gated():\n    return None\n\n"
        "@app.on_event('startup')\ndef boot():\n    return None\n\n"
        "@router.get('/', response_model=Page[UserRead])\n"
        "def list_users() -> Page[UserRead]:\n    return Page()\n"
        "@router.delete('/{x}', status_code=204)\ndef remove(x) -> None:\n    return None\n",
    )
    assert check_response_model_not_table_model(app) == []

    # The same leak through the build_crud_router factory (read_schema=) is caught;
    # a *Read DTO passed as read_schema is clean.
    _write(
        app,
        "modules/users/router.py",
        "class User(BaseTable, table=True):\n    secret: str\n\n"
        "router = build_crud_router(UserService(), read_schema=User,\n"
        "    create_schema=UserCreate, update_schema=UserUpdate)\n",
    )
    assert _rule_names(check_response_model_not_table_model(app)) == {
        "response_model_not_table_model"
    }

    _write(
        app,
        "modules/users/router.py",
        "class User(BaseTable, table=True):\n    secret: str\n\n"
        "class UserRead(BaseSchema):\n    id: int\n\n"
        "router = build_crud_router(UserService(), read_schema=UserRead,\n"
        "    create_schema=UserCreate, update_schema=UserUpdate)\n",
    )
    assert check_response_model_not_table_model(app) == []

    # The same leak through the imperative add_api_route form is caught too -- a real
    # gap the pre-migration hand-written walk left open (it inspected only decorator
    # routes, so response_model=User handed to add_api_route was never seen at all).
    _write(
        app,
        "modules/users/router.py",
        "class User(BaseTable, table=True):\n    secret: str\n\n"
        "def get_user(user_id):\n    return _service.get(user_id)\n\n"
        "router.add_api_route('/{user_id}', get_user, response_model=User)\n",
    )
    assert _rule_names(check_response_model_not_table_model(app)) == {
        "response_model_not_table_model"
    }

    # Clean: the same imperative route with a *Read DTO.
    _write(
        app,
        "modules/users/router.py",
        "class User(BaseTable, table=True):\n    secret: str\n\n"
        "class UserRead(BaseSchema):\n    id: int\n\n"
        "def get_user(user_id):\n    return _service.get(user_id)\n\n"
        "router.add_api_route('/{user_id}', get_user, response_model=UserRead)\n",
    )
    assert check_response_model_not_table_model(app) == []


def test_no_raw_session_construction(tmp_path: pathlib.Path) -> None:
    app = tmp_path / "app"
    _write(
        app,
        "modules/notes/service.py",
        "def run(engine):\n    with Session(engine) as s:\n        return s\n",
    )
    assert _rule_names(check_no_raw_session_construction(app)) == {"no_raw_session_construction"}

    _write(
        app,
        "modules/notes/service.py",
        "from terp.core import SessionDep\ndef run(session: SessionDep):\n    return session\n",
    )
    assert check_no_raw_session_construction(app) == []


def test_no_dynamic_sql(tmp_path: pathlib.Path) -> None:
    app = tmp_path / "app"
    dynamic_sources = (
        "text(f'SELECT * FROM notes WHERE id={note_id}')",
        "text('SELECT * FROM ' + table_name)",
        "text('SELECT * FROM {}'.format(table_name))",
        "text('SELECT * FROM %s' % table_name)",
        "sqlalchemy.text(query)",
    )
    for source in dynamic_sources:
        _write(app, "modules/notes/service.py", f"def run():\n    return {source}\n")
        assert _rule_names(check_no_dynamic_sql(app)) == {"no_dynamic_sql"}, source

    # Literal SQL is reviewable; parameters belong outside the SQL string.
    _write(app, "modules/notes/service.py", "stmt = text('SELECT * FROM notes WHERE id=:id')\n")
    assert check_no_dynamic_sql(app) == []

    # Dynamically built SQL OUTSIDE modules/ is the same injection risk (ADR 0136) —
    # a helper, a worker, a composition root. This assertion used to read the other way.
    _write(app, "modules/notes/service.py", "stmt = text('SELECT 1')\n")
    _write(app, "helpers/sql.py", "stmt = text(query)\n")
    assert _rule_names(check_no_dynamic_sql(app)) == {"no_dynamic_sql"}

    # tests/ and migrations/ dirs inside a module are importable code: still scanned (G1).
    _write(app, "modules/notes/tests/helper.py", "stmt = text(query)\n")
    assert _rule_names(check_no_dynamic_sql(app)) == {"no_dynamic_sql"}



def test_errors_use_the_typed_envelope(tmp_path: pathlib.Path) -> None:
    app = tmp_path / "app"

    # Every spelling of the framework's own HTTP error leaves the same leaf name,
    # which is what the rule matches -- an app cannot dodge it by importing the
    # Starlette original or by qualifying the module.
    for source in (
        'raise HTTPException(status_code=404, detail="gone")',
        'raise fastapi.HTTPException(status_code=404, detail="gone")',
        'raise starlette.exceptions.HTTPException(404, "gone")',
        "raise HTTPException",
    ):
        _write(app, "modules/notes/service.py", f"def run():\n    {source}\n")
        assert _rule_names(check_errors_use_the_typed_envelope(app)) == {
            "errors_use_the_typed_envelope"
        }, source

    # The typed error is the compliant path and must be silent, or the rule would
    # be refusing the thing it exists to ask for.
    _write(app, "modules/notes/service.py", 'def run():\n    raise NotFoundError("gone")\n')
    assert check_errors_use_the_typed_envelope(app) == []

    # Naming the framework's error is not raising it: an adapter that catches one
    # and re-raises the caught exception is how a module recognises a failure the
    # framework itself produced.
    _write(
        app,
        "modules/notes/service.py",
        "def run():\n"
        "    try:\n"
        "        call()\n"
        "    except HTTPException:\n"
        "        raise\n",
    )
    assert check_errors_use_the_typed_envelope(app) == []

    # A raise of anything else is not this rule's business.
    _write(app, "modules/notes/service.py", 'def run():\n    raise ValueError("bad")\n')
    assert check_errors_use_the_typed_envelope(app) == []


def test_no_exception_text_in_responses(tmp_path: pathlib.Path) -> None:
    app = tmp_path / "app"

    def handler(raised: str, *, binding: str = " as exc") -> str:
        return (
            "def run():\n"
            "    try:\n"
            "        parse()\n"
            f"    except ValueError{binding}:\n"
            f"        raise {raised}\n"
        )

    # Every way a caught exception's text reaches the message a client reads --
    # by conversion, by interpolation, by attribute, and through the traceback
    # formatter, which needs no binding at all.
    borrowed = (
        "ValidationFailedError(str(exc))",
        'HTTPException(status_code=400, detail=f"failed: {exc}")',
        "ConflictError(message=repr(exc))",
        'ValidationFailedError("failed: %s" % exc)',
        "ValidationFailedError(str(exc.args))",
    )
    for raised in borrowed:
        _write(app, "modules/notes/service.py", handler(raised))
        assert _rule_names(check_no_exception_text_in_responses(app)) == {
            "no_exception_text_in_responses"
        }, raised

    _write(
        app,
        "modules/notes/service.py",
        handler("ValidationFailedError(traceback.format_exc())", binding=""),
    )
    assert _rule_names(check_no_exception_text_in_responses(app)) == {
        "no_exception_text_in_responses"
    }

    # The compliant shape: a written message, the cause chained. `from exc` is the
    # raise's cause and not one of its arguments, so it must not fire -- if it did,
    # the rule would refuse the exact pattern its own message recommends.
    _write(
        app,
        "modules/notes/service.py",
        handler('ValidationFailedError("The file could not be read.") from exc'),
    )
    assert check_no_exception_text_in_responses(app) == []

    # The other half of the compliant shape, and the reason the rule is a split
    # rather than a prohibition: log context is never serialised, so the operator
    # keeps the driver's message while the caller does not get it.
    _write(
        app,
        "modules/notes/service.py",
        handler('ConflictError("Refused.", log_context={"cause": str(exc)})'),
    )
    assert check_no_exception_text_in_responses(app) == []

    # A value the caller submitted is ordinary message writing. A detector that
    # matched f-strings inside a handler would refuse this.
    _write(app, "modules/notes/service.py", handler('ValidationFailedError(f"{name} is bad")'))
    assert check_no_exception_text_in_responses(app) == []

    # A builtin raised inside a handler is internal control flow: it reaches a
    # client only as a generic 500 whose message the framework writes.
    _write(app, "modules/notes/service.py", handler("ValueError(str(exc))"))
    assert check_no_exception_text_in_responses(app) == []

    # ... and so is a name that is not error-shaped at all.
    _write(app, "modules/notes/service.py", handler("refusal(str(exc))"))
    assert check_no_exception_text_in_responses(app) == []

    # A raised expression with no resolvable name is left alone rather than guessed at.
    _write(app, "modules/notes/service.py", handler("(First or Second)(str(exc))"))
    assert check_no_exception_text_in_responses(app) == []

    # Re-raising the caught exception itself is not a constructed message.
    _write(app, "modules/notes/service.py", handler("exc"))
    assert check_no_exception_text_in_responses(app) == []

    # Outside a handler there is no caught exception to borrow from.
    _write(app, "modules/notes/service.py", 'def run(exc):\n    raise ConflictError(str(exc))\n')
    assert check_no_exception_text_in_responses(app) == []

    # Nested handlers: the outer binding is still in scope, so a raise that reaches
    # it must be found -- and found ONCE. Visiting each handler independently sees
    # this raise twice over, and the traceback formatter matches whatever the binding
    # is, so one file and one line came out as two findings.
    _write(
        app,
        "modules/notes/service.py",
        "import traceback\n"
        "\n"
        "def run():\n"
        "    try:\n"
        "        outer()\n"
        "    except ValueError as exc:\n"
        "        try:\n"
        "            inner()\n"
        "        except KeyError as other:\n"
        "            raise ValidationFailedError(traceback.format_exc()) from other\n",
    )
    nested = check_no_exception_text_in_responses(app)
    assert len(nested) == 1, nested
    assert nested[0].line == 10

    # ... and the outer handler's name reaching down into a nested handler is one
    # finding as well, not one per enclosing handler.
    _write(
        app,
        "modules/notes/service.py",
        "def run():\n"
        "    try:\n"
        "        outer()\n"
        "    except ValueError as exc:\n"
        "        try:\n"
        "            inner()\n"
        "        except KeyError:\n"
        "            raise ValidationFailedError(str(exc)) from None\n",
    )
    assert len(check_no_exception_text_in_responses(app)) == 1


def test_no_naive_datetime(tmp_path: pathlib.Path) -> None:
    app = tmp_path / "app"
    # The deprecated naive constructor and a bare now() both erase the timezone.
    naive_sources = (
        "datetime.utcnow()",
        "datetime.now()",
        "dt.datetime.utcnow()",
        "dt.datetime.now()",
    )
    for source in naive_sources:
        _write(app, "modules/notes/service.py", f"def run():\n    return {source}\n")
        assert _rule_names(check_no_naive_datetime(app)) == {"no_naive_datetime"}, source

    # An explicit zone makes now() aware â€” positional or keyword.
    _write(app, "modules/notes/service.py", "stamp = datetime.now(UTC)\n")
    assert check_no_naive_datetime(app) == []
    _write(app, "modules/notes/service.py", "stamp = datetime.now(tz=timezone.utc)\n")
    assert check_no_naive_datetime(app) == []

    # A ``now`` on some other object is not the datetime constructor: no false positive.
    _write(app, "modules/notes/service.py", "value = clock.now()\n")
    assert check_no_naive_datetime(app) == []


def test_datetime_columns_are_timezone_aware(tmp_path: pathlib.Path) -> None:
    app = tmp_path / "app"
    core_import = "from terp.core import BaseTable, UtcDateTime\n\n\n"

    def model(fields: str, imports: str = core_import) -> str:
        return f"{imports}class Note(BaseTable, table=True):\n{fields}"

    def messages(violations: list) -> list[str]:
        assert _rule_names(violations) == {"datetime_columns_are_timezone_aware"}
        return [violation.message for violation in violations]

    # Every way of declaring a timestamp column WITHOUT pinning the zone: a bare
    # annotation, a Field() that never names the column type, an optional column,
    # and an explicit timezone=False (the zone is dropped just as thoroughly).
    naive_columns = (
        "    due_at: datetime\n",
        "    due_at: datetime = Field(default=None)\n",
        "    due_at: datetime | None = Field(default=None, index=True)\n",
        "    due_at: datetime = Field(sa_type=DateTime(timezone=False))\n",
        "    due_at: datetime.datetime = Field(default=None)\n",
    )
    for fields in naive_columns:
        _write(app, "modules/notes/models.py", model(fields))
        (message,) = messages(check_datetime_columns_are_timezone_aware(app))
        assert "declares no timezone" in message, fields

    # timezone=True keeps the zone on PostgreSQL and stores the wall time on SQLite (ADR
    # 0205), so it is refused however it is spelled or carried, and the message names the
    # replacement and that it needs no migration.
    wall_time_columns = (
        ("    due_at: datetime = Field(sa_type=DateTime(timezone=True))\n", "DateTime"),
        (
            "    due_at: datetime | None = Field(sa_column=Column(DateTime(timezone=True)))\n",
            "DateTime",
        ),
        ("    due_at: datetime = Field(sa_type=sa.DateTime(timezone=True))\n", "DateTime"),
        ("    due_at: datetime = Field(sa_type=TIMESTAMP(timezone=True))\n", "TIMESTAMP"),
        ("    due_at: datetime.datetime = Field(sa_type=DateTime(timezone=True))\n", "DateTime"),
    )
    for fields, spelling in wall_time_columns:
        _write(app, "modules/notes/models.py", model(fields))
        (message,) = messages(check_datetime_columns_are_timezone_aware(app))
        assert f"{spelling}(timezone=True) keeps the zone on PostgreSQL" in message, fields
        assert "Field(sa_type=UtcDateTime())" in message and "no migration" in message

    # terp.core's UtcDateTime is the answer however the file reaches it: imported by name
    # or under an alias, or through the terp.core module, called or as the class
    # SQLModel instantiates, through sa_type or sa_column.
    utc_columns = (
        (core_import, "    due_at: datetime = Field(sa_type=UtcDateTime())\n"),
        (core_import, "    due_at: datetime | None = Field(default=None, sa_type=UtcDateTime)\n"),
        (
            core_import,
            "    due_at: datetime = Field(sa_column=Column(UtcDateTime(), nullable=False))\n",
        ),
        (
            "from terp.core import BaseTable\nfrom terp.core import UtcDateTime as Instant\n\n\n",
            "    due_at: datetime = Field(sa_type=Instant())\n",
        ),
        (
            "from terp.core.base_models import UtcDateTime\n\n\n",
            "    due_at: datetime = Field(sa_type=UtcDateTime())\n",
        ),
        ("import terp.core as core\n\n\n", "    due_at: datetime = Field(sa_type=core.UtcDateTime())\n"),
        ("from terp import core\n\n\n", "    due_at: datetime = Field(sa_type=core.UtcDateTime())\n"),
        ("import terp.core\n\n\n", "    due_at: datetime = Field(sa_type=terp.core.UtcDateTime())\n"),
        (
            "import terp.core.base_models\n\n\n",
            "    due_at: datetime = Field(sa_type=terp.core.base_models.UtcDateTime())\n",
        ),
    )
    for imports, fields in utc_columns:
        _write(app, "modules/notes/models.py", model(fields, imports))
        assert check_datetime_columns_are_timezone_aware(app) == [], (imports, fields)

    # A UtcDateTime that is not terp.core's is held to nothing: defined in the file, imported
    # from elsewhere, never imported at all, or named on a module that is not terp.core. A
    # local definition shadows even an import of the real one.
    named = "    due_at: datetime = Field(sa_type=UtcDateTime())\n"
    foreign = (
        ("class UtcDateTime(TypeDecorator):\n    impl = DateTime\n\n\n", named),
        ("from app.common.types import UtcDateTime\n\n\n", named),
        ("", named),
        (
            "import app.common.types as core\n\n\n",
            "    due_at: datetime = Field(sa_type=core.UtcDateTime())\n",
        ),
        ("from terp.core import UtcDateTime\n\nUtcDateTime = make_naive_type()\n\n\n", named),
        # Reached through a call's result, it is whatever that call returns.
        (
            "import terp.core as core\n\n\n",
            "    due_at: datetime = Field(sa_type=core.registry().UtcDateTime())\n",
        ),
    )
    for imports, fields in foreign:
        _write(app, "modules/notes/models.py", model(fields, imports))
        (message,) = messages(check_datetime_columns_are_timezone_aware(app))
        assert "is not terp.core's" in message and "import UtcDateTime from terp.core" in message

    # Only the type that reaches the column counts: sa_type, or sa_column's type argument
    # (type_=, or the first positional argument after the column's name). UtcDateTime named
    # anywhere else in the call does not store the column.
    for imports, fields in (
        (core_import, "    due_at: datetime = Field(sa_column=Column(\"due\", UtcDateTime()))\n"),
        (core_import, "    due_at: datetime = Field(sa_column=Column(type_=UtcDateTime()))\n"),
        (core_import, "    due_at: Optional[datetime] = Field(default=None, sa_type=UtcDateTime())\n"),
        ("import terp\n\n\n", "    due_at: datetime = Field(sa_type=terp.core.UtcDateTime())\n"),
        (core_import, "    due_at: Annotated[datetime, Field(sa_type=UtcDateTime())]\n"),
        (core_import, "    due_at: datetime = Field(sa_column=Column(NAME, UtcDateTime()))\n"),
        (
            core_import + "from sqlalchemy import Column as Col\n\n\n",
            "    due_at: datetime = Field(sa_column=Col(UtcDateTime()))\n",
        ),
        (
            core_import + "def unrelated():\n    UtcDateTime = None\n    return UtcDateTime\n\n\n",
            "    due_at: datetime = Field(sa_type=UtcDateTime())\n",
        ),
    ):
        _write(app, "modules/notes/models.py", model(fields, imports))
        assert check_datetime_columns_are_timezone_aware(app) == [], (imports, fields)
    for imports, fields, expected in (
        (
            core_import,
            "    due_at: datetime = Field(sa_column=Column(DateTime(timezone=True)), "
            "schema_extra={'x': UtcDateTime})\n",
            "keeps the zone on PostgreSQL",
        ),
        (
            core_import,
            "    due_at: datetime = Field(sa_type=DateTime(), description=UtcDateTime.__doc__)\n",
            "declares no timezone",
        ),
        (
            "from terp.core import UtcDateTime\nfrom app.common.types import UtcDateTime\n\n\n",
            "    due_at: datetime = Field(sa_type=UtcDateTime())\n",
            "is not terp.core's",
        ),
        (
            "from terp.core import UtcDateTime\n\nUtcDateTime: type = DateTime\n\n\n",
            "    due_at: datetime = Field(sa_type=UtcDateTime())\n",
            "is not terp.core's",
        ),
        (core_import, "    due_at: Optional[datetime] = Field(default=None)\n", "declares no timezone"),
        (core_import, "    due_at: Union[datetime, None] = Field(default=None)\n", "declares no timezone"),
        (core_import, "    due_at: Annotated[datetime, 'x'] = Field(default=None)\n", "declares no timezone"),
        (core_import, "    due_at: 'datetime | None' = Field(default=None)\n", "declares no timezone"),
        (core_import, "    due_at: datetime = Field(sa_column=make_column())\n", "cannot read its type"),
        (
            core_import,
            "    due_at: datetime = Field(sa_column=Column(NAME, DateTime(timezone=True)))\n",
            "keeps the zone on PostgreSQL",
        ),
        (core_import, "    due_at: Annotated[datetime, Field(sa_type=DateTime())]\n", "declares no timezone"),
    ):
        _write(app, "modules/notes/models.py", model(fields, imports))
        (message,) = messages(check_datetime_columns_are_timezone_aware(app))
        assert expected in message, (imports, fields)

    # Imports inside a module-level try or with block count in source order: a fallback in
    # the except branch is the binding the file may run with, so it wins.
    _write(
        app,
        "modules/notes/models.py",
        model(
            named,
            "try:\n    from terp.core import BaseTable, UtcDateTime\n"
            "except ImportError:\n    from app.fallback import UtcDateTime\n"
            "else:\n    pass\nfinally:\n    pass\n\n\n",
        ),
    )
    (message,) = messages(check_datetime_columns_are_timezone_aware(app))
    assert "is not terp.core's" in message
    _write(
        app,
        "modules/notes/models.py",
        model(named, "with suppress(ImportError):\n    from terp.core import BaseTable, UtcDateTime\n\n\n"),
    )
    assert check_datetime_columns_are_timezone_aware(app) == []

    # A quoted annotation that does not parse names no timestamp, so it is not a column here.
    _write(app, "modules/notes/models.py", model("    due_at: 'datetime |' = Field(default=None)\n"))
    assert check_datetime_columns_are_timezone_aware(app) == []

    # A class defined inside a function is read against the module as it stands at its end.
    _write(
        app,
        "modules/notes/models.py",
        core_import
        + "def make_table():\n"
        + "    class Note(BaseTable, table=True):\n"
        + "        due_at: datetime = Field(sa_type=DateTime(timezone=True))\n"
        + "    return Note\n",
    )
    (message,) = messages(check_datetime_columns_are_timezone_aware(app))
    assert "keeps the zone on PostgreSQL" in message

    # Non-timestamp columns are none of this rule's business.
    _write(app, "modules/notes/models.py", model("    title: str = Field(max_length=200)\n"))
    assert check_datetime_columns_are_timezone_aware(app) == []

    # The rule is about *columns*: a class that is not a table (a schema DTO, a
    # mixin) declares no storage, so its timestamps are not flagged.
    _write(
        app,
        "modules/notes/schemas.py",
        "class NoteRead(BaseSchema):\n    due_at: datetime\n",
    )
    _write(app, "modules/notes/models.py", model("    title: str = Field(max_length=200)\n"))
    assert check_datetime_columns_are_timezone_aware(app) == []

    # A non-Name assignment target still reports, naming the field generically.
    _write(
        app,
        "modules/notes/models.py",
        "class Note(BaseTable, table=True):\n    obj.due_at: datetime = Field(default=None)\n",
    )
    (message,) = messages(check_datetime_columns_are_timezone_aware(app))
    assert message.startswith("Note.<field>:")

    # A column inherited from a mixin lands on the table just the same, so a naive
    # timestamp cannot be hidden by declaring it one class up.
    _write(
        app,
        "modules/notes/models.py",
        "class ArchivedMixin:\n"
        "    archived_at: datetime | None = Field(default=None)\n\n\n"
        "class Note(ArchivedMixin, BaseTable, table=True):\n"
        "    title: str = Field(max_length=200)\n",
    )
    assert _rule_names(check_datetime_columns_are_timezone_aware(app)) == {
        "datetime_columns_are_timezone_aware"
    }

    # The same mixin with terp.core's UtcDateTime is clean.
    _write(
        app,
        "modules/notes/models.py",
        core_import + "class ArchivedMixin:\n"
        "    archived_at: datetime | None = Field(sa_type=UtcDateTime())\n\n\n"
        "class Note(ArchivedMixin, BaseTable, table=True):\n"
        "    title: str = Field(max_length=200)\n",
    )
    assert check_datetime_columns_are_timezone_aware(app) == []

    # A class that no table inherits stays out of scope, even next to one that does.
    _write(
        app,
        "modules/notes/models.py",
        "class DraftPayload:\n"
        "    due_at: datetime = Field(default=None)\n\n\n"
        "class Note(BaseTable, table=True):\n"
        "    title: str = Field(max_length=200)\n",
    )
    assert check_datetime_columns_are_timezone_aware(app) == []

    # A subscripted base unwraps to its leaf name, and a base with no simple name
    # at all must not crash the mixin scan.
    _write(
        app,
        "modules/notes/models.py",
        "class Note(Base[int], make_mixin(), BaseTable, table=True):\n"
        "    due_at: datetime = Field(default=None)\n",
    )
    assert _rule_names(check_datetime_columns_are_timezone_aware(app)) == {
        "datetime_columns_are_timezone_aware"
    }


def test_request_timestamps_carry_their_offset(tmp_path: pathlib.Path) -> None:
    app = tmp_path / "app"

    def findings(source: str) -> list[tuple[int, str]]:
        _write(app, "modules/notes/schemas.py", source)
        violations = check_request_timestamps_carry_their_offset(app)
        assert _rule_names(violations) <= {"request_timestamps_carry_their_offset"}
        return [(violation.line, violation.message) for violation in violations]

    def lines(source: str) -> list[int]:
        return [line for line, _ in findings(source)]

    # Each use of the escape is refused at its line, however the file reaches it: by name,
    # as an attribute of the module, through the terp package, or in a quoted annotation.
    assert lines(
        "from terp.core import BaseSchema, NaiveMeansUtc\n\n\n"
        "class ReadingCreate(BaseSchema):\n"
        "    taken_at: NaiveMeansUtc\n"
        "    checked_at: NaiveMeansUtc | None = None\n"
    ) == [5, 6]
    assert lines(
        "import terp\nimport terp.core as core\nfrom terp import core as tc\n\n\n"
        "class ReadingCreate(BaseSchema):\n"
        "    taken_at: core.NaiveMeansUtc\n"
        "    checked_at: tc.NaiveMeansUtc\n"
        "    seen_at: terp.core.NaiveMeansUtc\n"
        '    noted_at: "core.NaiveMeansUtc | None" = None\n'
    ) == [7, 8, 9, 10]

    # Every name the file binds to it counts at each use: an import alias (whose import is
    # itself the escape under another name), an assignment, a chain of them, a type alias.
    assert lines(
        "from terp.core import NaiveMeansUtc as Lenient\n\n"
        "Looser = Lenient\n\n\n"
        "class ReadingCreate(BaseSchema):\n"
        "    taken_at: Lenient\n"
        "    checked_at: Looser\n"
    ) == [1, 3, 7, 8]

    # It fails closed by name: a re-export, a class of that name the file defines, and a
    # shadowing name in some function all still read as the escape, and so does getattr.
    assert lines(
        "from app.common.types import NaiveMeansUtc\n\n\n"
        "class ReadingCreate(BaseSchema):\n    taken_at: NaiveMeansUtc\n"
    ) == [5]
    assert lines(
        "class NaiveMeansUtc:\n    pass\n\n\n"
        "def unrelated():\n    NaiveMeansUtc = None\n    return NaiveMeansUtc\n\n\n"
        "class ReadingCreate(BaseSchema):\n    taken_at: NaiveMeansUtc\n"
    ) == [7, 11]
    assert lines("import terp.core as core\n\nLenient = getattr(core, 'NaiveMeansUtc')\n") == [3]

    # A string Pydantic evaluates as a type names the escape as surely as a name does: a forward
    # reference bound to a name, and a field handed to create_model.
    assert lines(
        "from typing import Optional\n\nfrom terp.core import NaiveMeansUtc\n\n"
        "Lenient = Optional['NaiveMeansUtc']\n\n\n"
        "class ReadingCreate(BaseSchema):\n    taken_at: Lenient\n"
    ) == [5, 9]
    assert lines(
        "from pydantic import create_model\n\nfrom terp.core import BaseSchema, NaiveMeansUtc\n\n"
        "ReadingCreate = create_model('ReadingCreate', __base__=BaseSchema, taken_at=('NaiveMeansUtc', ...))\n"
    ) == [5]

    # A PEP 695 type alias of the escape is the escape at its statement and at each use.
    assert lines(
        "from terp.core import NaiveMeansUtc\n\n"
        "type Lenient = NaiveMeansUtc\n\n\n"
        "class ReadingCreate(BaseSchema):\n    taken_at: Lenient\n"
    ) == [3, 7]

    # Two uses on one line are one escape; a quoted parameter or return annotation is one.
    assert lines(
        "from terp.core import NaiveMeansUtc\n\n"
        "window: tuple[NaiveMeansUtc, NaiveMeansUtc] | None = None\n"
    ) == [3]
    assert lines(
        "from terp.core import NaiveMeansUtc\n\n\n"
        'def parse(at: "NaiveMeansUtc") -> "NaiveMeansUtc | None":\n'
        "    return at\n"
    ) == [4]

    # The boundary's own module is the escape's machinery, which no app reaches, however it
    # is spelled; the message says to recognise a refusal by its error type instead.
    ((line, message),) = findings("from terp.core.timestamps import OFFSET_REQUIRED\n")
    assert line == 1 and "timestamp boundary's own module" in message
    assert "timestamp_offset_required" in message
    assert lines("import terp.core.timestamps\n") == [1]
    assert lines("from terp.core import timestamps\n") == [1]
    assert lines("import terp.core as core\n\nMARK = core.timestamps.OFFSET_REQUIRED\n") == [3]
    assert lines("import terp\n\nMARK = terp.core.timestamps.OFFSET_REQUIRED\n") == [3]
    assert lines("from terp import core\n\nBOUNDARY = getattr(core, 'timestamps')\n") == [3]
    assert lines(
        "import importlib\nimport sys\n\n"
        "BOUNDARY = importlib.import_module('terp.core.timestamps')\n"
        "LOADED = sys.modules['terp.core.timestamps']\n"
    ) == [4, 5]

    # An attribute called timestamps on anything that is not terp.core is the app's own.
    assert lines(
        "import terp.core\n\n\nclass Clock:\n"
        "    def latest(self):\n"
        "        return self.core.timestamps, getattr(self.core, 'timestamps')\n"
    ) == []
    assert lines("def latest(app):\n    return app.core.timestamps\n") == []
    # A name the file binds to terp.core means it only where no local of that name shadows it.
    assert lines("from terp import core\n\n\ndef newest(core):\n    return core.timestamps\n") == []
    assert lines("from terp import core\n\n\ndef newest(row):\n    return core.timestamps\n") == [5]
    assert lines("import terp.core\n\n\ndef latest(rows):\n    return rows[0].timestamps, rows.core().timestamps\n") == []

    # A name bound to the escape counts where that binding is the one in scope: a function's
    # own local of the same name is not it, and a class attribute counts at each use through
    # the class.
    assert lines(
        "from terp.core import NaiveMeansUtc\n\n"
        "Stamp = NaiveMeansUtc\n\n\n"
        "class ReadingCreate(BaseSchema):\n    taken_at: Stamp\n\n\n"
        "def unrelated(row, *rest, **options):\n    Stamp = row.created_at\n    return Stamp\n"
    ) == [3, 7]
    assert lines(
        "from terp.core import NaiveMeansUtc\n\n\n"
        "class Types:\n    Lenient = NaiveMeansUtc\n\n\n"
        "class ReadingCreate(BaseSchema):\n"
        "    taken_at: Types.Lenient\n"
        "    checked_at: Types.Lenient | None = None\n"
    ) == [5, 9, 10]
    # ... and through a subclass or an instance, since it counts by the attribute's name.
    assert lines(
        "from terp.core import NaiveMeansUtc\n\n\n"
        "class Types:\n    Lenient = NaiveMeansUtc\n\n\n"
        "class More(Types):\n    pass\n\n\n"
        "class ReadingCreate(BaseSchema):\n"
        "    taken_at: More.Lenient\n"
        "    checked_at: Types().Lenient | None = None\n"
    ) == [5, 13, 14]

    # Importing it takes nothing; a Literal value, a docstring, a string that is no
    # annotation, and a plain timestamp field are not the escape.
    assert lines("from terp.core import NaiveMeansUtc  # noqa: F401\n") == []
    assert lines(
        "from typing import Literal\n\nfrom terp.core import NaiveMeansUtc\n\n"
        'HELP = "NaiveMeansUtc reads a value with no offset as UTC (see the guide)"\n'
        'KIND: Literal["NaiveMeansUtc", "aware"] = "aware"\n'
        'BROKEN: "NaiveMeansUtc |" = None\n'
    ) == []
    assert lines(
        "from datetime import datetime\n\nfrom terp.core import BaseSchema\n\n\n"
        "class ReadingCreate(BaseSchema):\n    taken_at: datetime\n"
    ) == []

    # Only the files that implement the boundary are exempt (test_early_timestamp_validators):
    # any other module of terp.core or terp.arch is held like an app's.
    _write(app, "modules/notes/schemas.py", "from terp.core.timestamps import require_offset\n")
    assert len(check_request_timestamps_carry_their_offset(app, package="terp.core")) == 1
    _write(app, "modules/notes/schemas.py", "ESCAPE = 'NaiveMeansUtc'\nMODULE = 'terp.core.timestamps'\n")
    assert len(check_request_timestamps_carry_their_offset(app, package="terp.arch")) == 2

    # A plain timestamp field passes, and the message names the marker and the budget.
    (( _, message),) = findings(
        "from terp.core import NaiveMeansUtc\n\n\nclass R(BaseSchema):\n    at: NaiveMeansUtc\n"
    )
    assert "arch-allow-request-timestamps-carry-their-offset" in message
    assert "escape-hatch-budget.json" in message


def test_no_oversized_python_files(tmp_path: pathlib.Path) -> None:
    app = tmp_path / "app"

    # A file over the 500-line cap is flagged once, at line 1 (so the opt-out marker
    # sits naturally at the top of the file).
    oversized = "\n".join(f"CONSTANT_{i} = {i}" for i in range(1, 521)) + "\n"
    _write(app, "modules/notes/service.py", oversized)
    violations = check_no_oversized_python_files(app)
    assert _rule_names(violations) == {"no_oversized_python_files"}
    assert [violation.line for violation in violations] == [1]

    # A file exactly at the cap is fine â€” the boundary is inclusive.
    at_cap = "\n".join(f"CONSTANT_{i} = {i}" for i in range(1, 501)) + "\n"
    _write(app, "modules/notes/service.py", at_cap)
    assert check_no_oversized_python_files(app) == []

    # The test tree and migration history are out of scope even when oversized.
    _write(app, "tests/test_big.py", oversized)
    _write(app, "modules/notes/migrations/0001_big.py", oversized)
    assert check_no_oversized_python_files(app) == []


def test_oversized_file_message_proposes_a_seam(tmp_path: pathlib.Path) -> None:
    """The cap names a number; the expensive half is finding the cut, so it names that too.

    The checker already parses the file, so the connected components of its
    top-level definitions are free information. Withholding them makes the author
    re-derive by hand what the tool computed — the one consistent friction.
    """
    app = tmp_path / "app"
    body = "\n".join(f"    x{i} = {i}" for i in range(520))

    # Two groups that never mention each other: one is liftable as a unit.
    source = (
        "def alpha_one():\n" + body + "\n\n"
        "def alpha_two():\n    return alpha_one()\n\n"
        "def beta_one():\n    return 1\n\n"
        "def beta_two():\n    return beta_one()\n"
    )
    _write(app, "modules/notes/service.py", source)
    violations = check_no_oversized_python_files(app)
    assert _rule_names(violations) == {"no_oversized_python_files"}
    message = violations[0].message
    assert "alpha_one" in message and "alpha_two" in message
    assert "beta_one" not in message  # the smaller group is not the proposal


def test_seam_skips_a_group_the_definition_graph_only_looks_independent_in(
    tmp_path: pathlib.Path,
) -> None:
    """The graph is built from definitions, so it cannot see what pins them to the file.

    Three things are invisible to it, and each one makes the proposal's promise false:
    a name bound by tuple unpacking, a name bound inside a top-level block, and a
    reference made from a module-level statement. In each case the biggest group looks
    perfectly isolated in the graph while reading — or being read by — something that
    cannot move with it. Following that cut lands two modules importing each other.
    """
    app = tmp_path / "app"
    body = "\n".join(f"    x{i} = {i}" for i in range(520))
    tail = (
        "def beta_one():\n    return 1\n\n"
        "def beta_two():\n    return beta_one()\n"
    )

    # The alpha group is the largest, and reads a constant bound by tuple unpacking:
    # it owns no span of its own, so no cut can carry it along.
    unpacked = (
        "MIN_LEN, MAX_LEN = 1, 200\n\n"
        "def alpha_one():\n" + body + "\n    return MAX_LEN\n\n"
        "def alpha_two():\n    return alpha_one()\n\n" + tail
    )
    # Same shape, with the shared name bound inside a top-level try block instead.
    in_a_block = (
        "try:\n    CODEC = 'fast'\nexcept ImportError:\n    CODEC = 'slow'\n\n"
        "def alpha_one():\n" + body + "\n    return CODEC\n\n"
        "def alpha_two():\n    return alpha_one()\n\n" + tail
    )
    # Same shape again, with the alpha group named by a module-level statement. It is
    # the statement that stays behind, so the definition cannot leave without the old
    # module importing it back.
    named_by_residue = (
        "REGISTRY = []\n\n"
        "def alpha_one():\n" + body + "\n    return 1\n\n"
        "def alpha_two():\n    return alpha_one()\n\n" + tail + "\n"
        "REGISTRY.append(alpha_two)\n"
    )
    for source in (unpacked, in_a_block, named_by_residue):
        _write(app, "modules/notes/service.py", source)
        violations = check_no_oversized_python_files(app)
        assert _rule_names(violations) == {"no_oversized_python_files"}
        message = violations[0].message
        # The bigger group is refused and the genuinely independent one is named instead.
        assert "alpha_one" not in message and "alpha_two" not in message, source[:60]
        assert "beta_one" in message and "beta_two" in message, source[:60]

    # Every module-level binding form anchors a name the same way. A top-level
    # annotated assignment owns a span and stays movable; a name bound by a module-level
    # for or with does not, so the group that reads one cannot be lifted out.
    for preamble, shared in (
        ("for _mode in ('a', 'b'):\n    MODE = _mode\n", "MODE"),
        ("with open('x') as HANDLE:\n    pass\n", "HANDLE"),
    ):
        source = (
            "LIMIT: int = 200\n\n" + preamble + "\n"
            "def alpha_one():\n" + body + f"\n    return {shared}\n\n"
            "def alpha_two():\n    return alpha_one()\n\n" + tail
        )
        _write(app, "modules/notes/service.py", source)
        message = check_no_oversized_python_files(app)[0].message
        assert "alpha_one" not in message, preamble
        assert "beta_one" in message, preamble

    # When nothing survives that second reading the cap says nothing about a seam: a
    # bare number beats a cut that does not hold.
    nothing_liftable = (
        "MIN_LEN, MAX_LEN = 1, 200\n\n"
        "def alpha_one():\n" + body + "\n    return MAX_LEN\n\n"
        "def beta_one():\n    return MAX_LEN\n"
    )
    _write(app, "modules/notes/service.py", nothing_liftable)
    violations = check_no_oversized_python_files(app)
    assert _rule_names(violations) == {"no_oversized_python_files"}
    assert "largest group" not in violations[0].message

    # A file whose every definition is connected still proposes nothing, as before.
    one_component = (
        "def alpha_one():\n" + body + "\n    return 1\n\n"
        "def alpha_two():\n    return alpha_one()\n"
    )
    _write(app, "modules/notes/service.py", one_component)
    violations = check_no_oversized_python_files(app)
    assert "largest group" not in violations[0].message

    # A file whose definitions all reference one another has no honest seam, so the
    # message stays the bare cap rather than inventing a cut that would couple two files.
    welded = "def root():\n" + body + "\n\n" + "".join(
        f"def leaf_{i}():\n    return root()\n\n" for i in range(5)
    )
    _write(app, "modules/notes/service.py", welded)
    welded_violations = check_no_oversized_python_files(app)
    assert _rule_names(welded_violations) == {"no_oversized_python_files"}
    assert "largest group" not in welded_violations[0].message



def test_no_eval_or_exec(tmp_path: pathlib.Path) -> None:
    app = tmp_path / "app"
    for source in ("eval(payload)", "exec(payload)"):
        _write(app, "modules/notes/service.py", f"def run(payload):\n    return {source}\n")
        assert _rule_names(check_no_eval_or_exec(app)) == {"no_eval_or_exec"}, source

    # Attribute access named ``eval``/``exec`` on some object is not the builtin.
    _write(app, "modules/notes/service.py", "def run(m):\n    return m.eval(1)\n")
    assert check_no_eval_or_exec(app) == []

    # The security surface covers tests and migrations too.
    _write(app, "modules/notes/service.py", "value = 1\n")
    _write(app, "tests/test_notes.py", "def test_x():\n    eval('1')\n")
    assert _rule_names(check_no_eval_or_exec(app)) == {"no_eval_or_exec"}


def test_no_star_imports(tmp_path: pathlib.Path) -> None:
    app = tmp_path / "app"
    _write(app, "modules/notes/service.py", "from os.path import *\n")
    assert _rule_names(check_no_star_imports(app)) == {"no_star_imports"}

    # Explicit names are fine.
    _write(app, "modules/notes/service.py", "from os.path import join, dirname\n")
    assert check_no_star_imports(app) == []


def test_no_blocking_sleep(tmp_path: pathlib.Path) -> None:
    app = tmp_path / "app"
    _write(app, "modules/notes/service.py", "import time\n\n\ndef run():\n    time.sleep(1)\n")
    assert _rule_names(check_no_blocking_sleep(app)) == {"no_blocking_sleep"}

    # A ``sleep`` attribute on some other object is not ``time.sleep``.
    _write(app, "modules/notes/service.py", "def run(worker):\n    worker.sleep(1)\n")
    assert check_no_blocking_sleep(app) == []


def test_schedules_declare_misfire(tmp_path: pathlib.Path) -> None:
    # A definition without misfire= is a TypeError as the control plane is imported,
    # before create_app collects anything (ADR 0222): the gate names every one at once.
    app = tmp_path / "app"
    _write(
        app,
        "schedules.py",
        "from terp.core import ScheduleDefinition\n"
        "from terp.core.scheduling import ScheduleDefinition as Schedule\n"
        "import terp.core as core\n\n"
        "A = ScheduleDefinition('a.hourly', JOB, '0 * * * *')\n"
        "B = Schedule(name='b.daily', job=JOB, cron='0 8 * * *')\n"
        "C = core.ScheduleDefinition('c.nightly', JOB, '0 3 * * *')\n",
    )
    found = check_schedules_declare_misfire(app)
    assert _rule_names(found) == {"schedules_declare_misfire"}
    assert len(found) == 3, "each definition is its own finding, all in one run"
    assert "misfire=Misfire.RUN_ONCE" in found[0].message

    # Declared, or possibly carried by ** keywords: nothing to report.
    _write(
        app,
        "schedules.py",
        "from terp.core import Misfire, ScheduleDefinition\n\n"
        "A = ScheduleDefinition('a.hourly', JOB, '0 * * * *', misfire=Misfire.SKIP)\n"
        "B = ScheduleDefinition(**SPEC)\n"
        "C = OtherScheduleDefinitionFactory('c', JOB, '0 3 * * *')\n",
    )
    assert check_schedules_declare_misfire(app) == []


def test_no_print(tmp_path: pathlib.Path) -> None:
    app = tmp_path / "app"
    _write(app, "modules/notes/service.py", "def run():\n    print('hello')\n")
    assert _rule_names(check_no_print(app)) == {"no_print"}

    # Logging is the sanctioned diagnostic path.
    _write(
        app,
        "modules/notes/service.py",
        "import logging\n\nlog = logging.getLogger(__name__)\n\n\ndef run():\n    log.info('hi')\n",
    )
    assert check_no_print(app) == []


def test_no_todo_fixme(tmp_path: pathlib.Path) -> None:
    app = tmp_path / "app"
    for marker in ("TODO", "FIXME", "HACK", "XXX"):
        _write(app, "modules/notes/service.py", f"value = 1  # {marker}: finish this\n")
        assert _rule_names(check_no_todo_fixme(app)) == {"no_todo_fixme"}, marker

    # A marker-shaped word inside a string is not a comment: no false positive.
    _write(app, "modules/notes/service.py", "label = 'TODO list feature'\n")
    assert check_no_todo_fixme(app) == []


def test_no_mutation_pragmas(tmp_path: pathlib.Path) -> None:
    app = tmp_path / "app"
    for pragma in ("# pragma: no mutate", "# pragma: no mutate start", "#pragma:no mutate"):
        _write(app, "modules/prices/service.py", f"def capped(v, c):\n    return v > c  {pragma}\n")
        assert _rule_names(check_no_mutation_pragmas(app)) == {"no_mutation_pragmas"}, pragma

    # The pragma's text in a string or a docstring is not a pragma: no false positive.
    _write(app, "modules/prices/service.py", 'NOTE = "# pragma: no mutate"\n')
    assert check_no_mutation_pragmas(app) == []
    # A coverage pragma is a different tool's, and not this rule's to count.
    _write(app, "modules/prices/service.py", "x = 1  # pragma: no cover\n")
    assert check_no_mutation_pragmas(app) == []

    # Through the harness: a marker excuses the line form, and never a region form, which
    # would excuse every line in it, later changes' lines included, for one counted marker.
    marked = "    # arch-allow-no-mutation-pragmas: equivalent at the boundary\n"
    for pragma in ("# pragma: no mutate", "# pragma: no mutate: equivalent"):
        _write(app, "modules/prices/service.py", f"def capped(v, c):\n{marked}    return v > c  {pragma}\n")
        assert "no_mutation_pragmas" not in _rule_names(check_app(app)), pragma
    for region in ("block", "start", "end", "block, start"):
        _write(app, "modules/prices/service.py",
               f"def capped(v, c):\n{marked}    return v > c  # pragma: no mutate {region}\n")
        found = [v for v in check_app(app) if v.rule == "no_mutation_pragmas"]
        assert [(v.line, v.waivable) for v in found] == [(3, False)], region
        assert f"`# pragma: no mutate {region.split(',')[0]}`" in found[0].message
        assert "no marker can count it" in found[0].message


def test_no_mutable_default_args(tmp_path: pathlib.Path) -> None:
    app = tmp_path / "app"
    for default in ("[]", "{}", "{1, 2}"):
        _write(app, "modules/notes/service.py", f"def run(items={default}):\n    return items\n")
        assert _rule_names(check_no_mutable_default_args(app)) == {
            "no_mutable_default_args"
        }, default

    # A keyword-only mutable default is caught too.
    _write(app, "modules/notes/service.py", "def run(*, items={}):\n    return items\n")
    assert _rule_names(check_no_mutable_default_args(app)) == {"no_mutable_default_args"}

    # ``None`` + in-body construction is the compliant shape.
    _write(
        app,
        "modules/notes/service.py",
        "def run(items=None):\n    items = items or []\n    return items\n",
    )
    assert check_no_mutable_default_args(app) == []


def test_no_empty_tests(tmp_path: pathlib.Path) -> None:
    app = tmp_path / "app"
    empty_bodies = (
        "def test_a():\n    pass\n",
        "def test_b():\n    '''docstring only'''\n",
        "def test_c():\n    assert True\n",
    )
    for body in empty_bodies:
        _write(app, "tests/test_notes.py", body)
        assert _rule_names(check_no_empty_tests(app)) == {"no_empty_tests"}, body

    # A test with a real assertion is fine.
    _write(app, "tests/test_notes.py", "def test_ok():\n    assert 1 + 1 == 2\n")
    assert check_no_empty_tests(app) == []

    # Non-test functions are out of scope even if empty.
    _write(app, "tests/test_notes.py", "def helper():\n    pass\n")
    assert check_no_empty_tests(app) == []

    # A test file inside a security-skip dir (.venv) is vendored, not scanned.
    _write(app, ".venv/test_vendored.py", "def test_a():\n    pass\n")
    assert check_no_empty_tests(app) == []



def test_no_manual_version_assignment(tmp_path: pathlib.Path) -> None:
    app = tmp_path / "app"
    # Every spelling of writing the concurrency token by hand is refused.
    manual_writes = (
        "db_obj.version = data.version",
        "row.version += 1",
        "entity.version: int = 5",
        'setattr(db_obj, "version", data.version)',
    )
    for source in manual_writes:
        _write(app, "modules/notes/service.py", f"def run():\n    {source}\n")
        assert _rule_names(check_no_manual_version_assignment(app)) == {
            "no_manual_version_assignment"
        }, source

    # A plain local named ``version`` is not an attribute write on a row: allowed.
    _write(app, "modules/notes/service.py", "version = 1\n")
    assert check_no_manual_version_assignment(app) == []

    # setattr of some other attribute, and reading ``.version``, are both fine.
    _write(app, "modules/notes/service.py", 'setattr(db_obj, "title", data.title)\n')
    assert check_no_manual_version_assignment(app) == []
    _write(app, "modules/notes/service.py", "token = db_obj.version\n")
    assert check_no_manual_version_assignment(app) == []



def test_update_schemas_inherit_base_update_schema(tmp_path: pathlib.Path) -> None:
    app = tmp_path / "app"
    # An ``*Update`` DTO that does not reach the OCC base is refused.
    _write(app, "modules/notes/schemas.py", "class NoteUpdate(BaseSchema):\n    title: str\n")
    assert _rule_names(check_update_schemas_inherit_base_update_schema(app)) == {
        "update_schemas_inherit_base_update_schema"
    }

    # Direct inheritance of the OCC base is compliant.
    _write(app, "modules/notes/schemas.py", "class NoteUpdate(BaseUpdateSchema):\n    title: str\n")
    assert check_update_schemas_inherit_base_update_schema(app) == []

    # Transitive inheritance through another scanned class is compliant too.
    _write(
        app,
        "modules/notes/schemas.py",
        "class _Base(BaseUpdateSchema):\n    pass\n\n\nclass NoteUpdate(_Base):\n    title: str\n",
    )
    assert check_update_schemas_inherit_base_update_schema(app) == []

    # A class wired as a CRUD router's update body is held to the same contract.
    _write(app, "modules/notes/schemas.py", "class NotePatch(BaseSchema):\n    title: str\n")
    _write(
        app,
        "modules/notes/router.py",
        "router = build_crud_router(update_schema=NotePatch)\n",
    )
    assert _rule_names(check_update_schemas_inherit_base_update_schema(app)) == {
        "update_schemas_inherit_base_update_schema"
    }

    # The base itself and non-update classes are not flagged.
    _write(
        app,
        "modules/notes/schemas.py",
        "class NoteCreate(BaseSchema):\n    title: str\n",
    )
    _write(app, "modules/notes/router.py", "router = None\n")
    assert check_update_schemas_inherit_base_update_schema(app) == []

    # A local class literally named like the OCC base is the base definition itself,
    # not a DTO that must inherit it â€” it is skipped.
    _write(
        app,
        "modules/notes/schemas.py",
        "class BaseUpdateSchema(BaseSchema):\n    version: int\n",
    )
    assert check_update_schemas_inherit_base_update_schema(app) == []

    # A diamond of scanned bases that never reaches the OCC base is still refused â€” the
    # base-graph walk deduplicates revisited nodes and returns to report the DTO.
    _write(
        app,
        "modules/notes/schemas.py",
        "class A(BaseSchema):\n    pass\n\n\n"
        "class B(A):\n    pass\n\n\n"
        "class C(A):\n    pass\n\n\n"
        "class NoteUpdate(B, C):\n    title: str\n",
    )
    assert _rule_names(check_update_schemas_inherit_base_update_schema(app)) == {
        "update_schemas_inherit_base_update_schema"
    }



def test_schemas_avoid_positional_tuples(tmp_path: pathlib.Path) -> None:
    app = tmp_path / "app"
    _write(
        app,
        "modules/notes/schemas.py",
        "class NoteRead(BaseSchema):\n    coordinates: tuple[float, float]\n",
    )
    assert _rule_names(check_schemas_avoid_positional_tuples(app)) == {
        "schemas_avoid_positional_tuples"
    }

    # A tuple nested in a container still reaches the contract positionally.
    _write(
        app,
        "modules/notes/schemas.py",
        "class NoteCreate(BaseSchema):\n    tags: list[tuple[str, str]]\n",
    )
    assert _rule_names(check_schemas_avoid_positional_tuples(app)) == {
        "schemas_avoid_positional_tuples"
    }

    # A named nested model and a homogeneous list are the compliant shapes.
    _write(
        app,
        "modules/notes/schemas.py",
        "class Point(BaseSchema):\n    lat: float\n    lon: float\n"
        "class NoteRead(BaseSchema):\n    coordinates: Point\n    tag_names: list[str]\n",
    )
    assert check_schemas_avoid_positional_tuples(app) == []

    # A tuple on a plain (non-DTO) class never crosses the boundary: exempt.
    _write(
        app,
        "modules/notes/service.py",
        "class NoteIndex:\n    spans: list[tuple[int, int]]\n",
    )
    assert check_schemas_avoid_positional_tuples(app) == []

    # A variadic tuple is the immutable spelling of a homogeneous sequence —
    # tuple[X, ...] and list[X] emit byte-identical schema — so nothing positional
    # reaches the wire and refusing it would force source churn with zero effect.
    _write(
        app,
        "modules/notes/schemas.py",
        "class NoteRead(BaseSchema):\n    fingerprint: tuple[str, ...]\n",
    )
    assert check_schemas_avoid_positional_tuples(app) == []

    # ...but a fixed tuple hiding inside a variadic one is still positional.
    _write(
        app,
        "modules/notes/schemas.py",
        "class NoteRead(BaseSchema):\n    spans: tuple[tuple[int, int], ...]\n",
    )
    assert _rule_names(check_schemas_avoid_positional_tuples(app)) == {
        "schemas_avoid_positional_tuples"
    }


def test_input_str_fields_have_max_length(tmp_path: pathlib.Path) -> None:
    app = tmp_path / "app"
    _write(
        app,
        "modules/notes/schemas.py",
        "class NoteCreate(BaseSchema):\n    title: str\n",
    )
    assert _rule_names(check_input_str_fields_have_max_length(app)) == {
        "input_str_fields_have_max_length"
    }

    # Capped input + an uncapped Read schema (exempt: not table/Create/Update).
    _write(
        app,
        "modules/notes/schemas.py",
        "class NoteCreate(BaseSchema):\n    title: str = Field(max_length=200)\n"
        "class NoteRead(BaseSchema):\n    title: str\n",
    )
    assert check_input_str_fields_have_max_length(app) == []

    # A sequence container of str is as unbounded as a bare str: it must cap too.
    _write(
        app,
        "modules/notes/schemas.py",
        "class NoteCreate(BaseSchema):\n    tags: list[str]\n",
    )
    assert _rule_names(check_input_str_fields_have_max_length(app)) == {
        "input_str_fields_have_max_length"
    }
    _write(
        app,
        "modules/notes/schemas.py",
        "class NoteCreate(BaseSchema):\n    tags: list[str] = Field(max_length=20)\n",
    )
    assert check_input_str_fields_have_max_length(app) == []

    # An off-convention input DTO (not *Create/*Update) used as a request body is
    # still an input: route correlation flags its uncapped str, while a Read DTO
    # that is never a body stays exempt.
    _write(
        app,
        "modules/auth/router.py",
        "@router.post('/login')\ndef login(credentials: LoginRequest) -> None:\n    return None\n",
    )
    _write(
        app,
        "modules/auth/schemas.py",
        "class LoginRequest(BaseSchema):\n    password: str\n"
        "class SessionRead(BaseSchema):\n    token: str\n",
    )
    flagged = check_input_str_fields_have_max_length(app)
    assert _rule_names(flagged) == {"input_str_fields_have_max_length"}
    # The body model's field is flagged; the never-a-body Read DTO is not.
    assert all("LoginRequest" in violation.message for violation in flagged)

    _write(
        app,
        "modules/auth/schemas.py",
        "class LoginRequest(BaseSchema):\n    password: str = Field(max_length=256)\n"
        "class SessionRead(BaseSchema):\n    token: str\n",
    )
    assert check_input_str_fields_have_max_length(app) == []


def test_input_schemas_exclude_managed_columns(tmp_path: pathlib.Path) -> None:
    app = tmp_path / "app"
    # A *Create that exposes a framework-managed column (the primary key) is an
    # over-posting hole.
    _write(
        app,
        "modules/notes/schemas.py",
        "class NoteCreate(BaseSchema):\n"
        "    id: uuid.UUID\n"
        "    title: str = Field(max_length=200)\n",
    )
    assert _rule_names(check_input_schemas_exclude_managed_columns(app)) == {
        "input_schemas_exclude_managed_columns"
    }

    # Every managed column is rejected (version / tenant_id / actor stamps), on
    # *Update too -- not only the primary key on *Create.
    _write(
        app,
        "modules/notes/schemas.py",
        "class NoteUpdate(BaseUpdateSchema):\n"
        "    version: int\n"
        "    tenant_id: uuid.UUID\n"
        "    created_by_id: uuid.UUID\n",
    )
    flagged = check_input_schemas_exclude_managed_columns(app)
    assert {violation.message.split(":")[0].split(".")[1] for violation in flagged} == {
        "version",
        "tenant_id",
        "created_by_id",
    }

    # The session-revocation epoch is framework-managed too: client inputs must not
    # set or roll it back (that would revive old tokens or force-log users out).
    _write(
        app,
        "modules/notes/schemas.py",
        "class NoteUpdate(BaseUpdateSchema):\n"
        "    version: int\n"
        "    token_version: int\n",
    )
    assert _rule_names(check_input_schemas_exclude_managed_columns(app)) == {
        "input_schemas_exclude_managed_columns"
    }

    # A clean input schema passes; a Read DTO that legitimately echoes a managed
    # column (id / tenant_id) is exempt -- it is not a *Create / *Update.
    _write(
        app,
        "modules/notes/schemas.py",
        "class NoteCreate(BaseSchema):\n    title: str = Field(max_length=200)\n"
        "class NoteRead(BaseSchema):\n    id: uuid.UUID\n    tenant_id: uuid.UUID\n",
    )
    assert check_input_schemas_exclude_managed_columns(app) == []

    # An off-convention request-body DTO (not *Create/*Update) is covered too: a
    # managed column on it is flagged via route correlation, while the Read DTO that
    # echoes one stays exempt.
    _write(
        app,
        "modules/auth/router.py",
        "@router.post('/provision')\ndef provision(payload: ProvisionRequest) -> None:\n    return None\n",
    )
    _write(
        app,
        "modules/auth/schemas.py",
        "class ProvisionRequest(BaseSchema):\n    email: str = Field(max_length=320)\n    tenant_id: uuid.UUID\n",
    )
    flagged = check_input_schemas_exclude_managed_columns(app)
    assert _rule_names(flagged) == {"input_schemas_exclude_managed_columns"}
    assert all("ProvisionRequest" in violation.message for violation in flagged)


def test_events_reference_catalog(tmp_path: pathlib.Path) -> None:
    app = tmp_path / "app"
    # Bare-string events anywhere they are named â€” emit / subscribe / ModuleSpec.
    _write(
        app,
        "modules/billing/service.py",
        "def settle(session) -> None:\n    emit(session, event='billing.paid')\n",
    )
    _write(
        app,
        "modules/billing/event_handlers.py",
        "@subscribe('billing.paid')\ndef on_paid(envelope) -> None:\n    return None\n",
    )
    _write(
        app,
        "modules/billing/module.py",
        "module = ModuleSpec(name='billing', emits=['billing.paid'], subscribes=['x.y'])\n",
    )
    assert _rule_names(check_events_reference_catalog(app)) == {"events_reference_catalog"}
    # Four literal references flagged: emit + subscribe + one emits + one subscribes.
    assert len(check_events_reference_catalog(app)) == 4

    # Typed catalog constants (Name / Attribute) are clean.
    _write(
        app,
        "modules/billing/service.py",
        "from control_plane.events import BILLING_PAID\n"
        "def settle(session) -> None:\n    emit(session, event=BILLING_PAID)\n",
    )
    _write(
        app,
        "modules/billing/event_handlers.py",
        "from control_plane import events\n"
        "@subscribe(events.BILLING_PAID)\ndef on_paid(envelope) -> None:\n    return None\n",
    )
    _write(
        app,
        "modules/billing/module.py",
        "from control_plane.events import BILLING_PAID, PAYMENT_SETTLED\n"
        "module = ModuleSpec(name='billing', emits=[BILLING_PAID], subscribes=[PAYMENT_SETTLED])\n",
    )
    assert check_events_reference_catalog(app) == []

    # An inline EventDefinition(...) is drift too â€” it bypasses the catalog.
    _write(
        app,
        "modules/billing/service.py",
        "def settle(session) -> None:\n    emit(session, event=EventDefinition('x.y', P))\n",
    )
    assert _rule_names(check_events_reference_catalog(app)) == {"events_reference_catalog"}

    # LifecycleEventMap names events too: a bare string is flagged; a typed ref and
    # an explicit None ("no event for this action") are clean.
    _write(
        app,
        "modules/billing/service.py",
        "from control_plane.events import BILLING_PAID\n"
        "m = LifecycleEventMap(created='billing.paid', updated=None, deleted=BILLING_PAID)\n",
    )
    violations = check_events_reference_catalog(app)
    assert _rule_names(violations) == {"events_reference_catalog"}
    assert len(violations) == 1  # only created='...'; updated=None + deleted=BILLING_PAID are clean


def test_emitted_events_are_declared(tmp_path: pathlib.Path) -> None:
    app = tmp_path / "app"
    # The manifest declares one event; the service emits a second one it never named.
    _write(
        app,
        "modules/billing/module.py",
        "from control_plane.events import BILLING_PAID\n"
        "module = ModuleSpec(name='billing', emits=[BILLING_PAID])\n",
    )
    _write(
        app,
        "modules/billing/service.py",
        "from control_plane import events\n"
        "def settle(session) -> None:\n    emit(session, event=events.BILLING_REFUNDED)\n",
    )
    violations = check_emitted_events_are_declared(app)
    assert _rule_names(violations) == {"emitted_events_are_declared"}
    assert len(violations) == 1
    assert "BILLING_REFUNDED" in violations[0].message

    # Declaring it makes the contract true again â€” and the declaration is matched by
    # the constant's own identifier, so each file may import it however it likes.
    _write(
        app,
        "modules/billing/module.py",
        "from control_plane.events import BILLING_PAID, BILLING_REFUNDED\n"
        "module = ModuleSpec(name='billing', emits=[BILLING_PAID, BILLING_REFUNDED])\n",
    )
    assert check_emitted_events_are_declared(app) == []

    # A LifecycleEventMap emits just as much as an explicit emit() call does.
    _write(
        app,
        "modules/billing/service.py",
        "from control_plane.events import BILLING_VOIDED\n"
        "m = LifecycleEventMap(created=None, deleted=BILLING_VOIDED)\n",
    )
    violations = check_emitted_events_are_declared(app)
    assert _rule_names(violations) == {"emitted_events_are_declared"}
    assert "BILLING_VOIDED" in violations[0].message

    # Each module answers for its own manifest: a neighbour's declaration is not cover.
    _write(
        app,
        "modules/billing/service.py",
        "from control_plane.events import BILLING_PAID\n"
        "def settle(session) -> None:\n    emit(session, event=BILLING_PAID)\n",
    )
    _write(
        app,
        "modules/ledger/module.py",
        "module = ModuleSpec(name='ledger')\n",
    )
    _write(
        app,
        "modules/ledger/service.py",
        "from control_plane.events import BILLING_PAID\n"
        "def post(session) -> None:\n    emit(session, event=BILLING_PAID)\n",
    )
    violations = check_emitted_events_are_declared(app)
    assert len(violations) == 1
    assert "ledger" in violations[0].path and "'ledger'" in violations[0].message


def test_operations_reference_catalog(tmp_path: pathlib.Path) -> None:
    app = tmp_path / "app"
    # A bare string and an inline OperationDefinition(...) at the route-level marker.
    _write(
        app,
        "modules/notes/router.py",
        "from terp.core import OperationDefinition, operation\n"
        "@router.delete('/{note_id}', status_code=204)\n"
        "@operation('notes.delete')\n"
        "def delete_note(note_id, session) -> None:\n    _service.delete(session, note_id)\n"
        "@router.get('/{note_id}')\n"
        "@operation(OperationDefinition(id='notes.get', label='View a note'))\n"
        "def get_note(note_id, session):\n    return _service.get(session, note_id)\n",
    )
    violations = check_operations_reference_catalog(app)
    assert _rule_names(violations) == {"operations_reference_catalog"}
    assert len(violations) == 2

    # The same drift, called by operation(...)'s keyword name rather than positionally --
    # both are valid Python for a one-parameter function, and only the positional form
    # was checked at first.
    _write(
        app,
        "modules/notes/router.py",
        "from terp.core import operation\n"
        "@router.delete('/{note_id}', status_code=204)\n"
        "@operation(definition='notes.delete')\n"
        "def delete_note(note_id, session) -> None:\n    _service.delete(session, note_id)\n",
    )
    violations = check_operations_reference_catalog(app)
    assert _rule_names(violations) == {"operations_reference_catalog"}
    assert len(violations) == 1

    # A bare string at a build_crud_router(...) *_operation= keyword is drift too.
    _write(
        app,
        "modules/notes/router.py",
        "from terp.core import build_crud_router\n"
        "router = build_crud_router(NoteService(), read_schema=NoteRead,\n"
        "    create_schema=NoteCreate, update_schema=NoteUpdate,\n"
        "    list_operation='notes.list')\n",
    )
    assert _rule_names(check_operations_reference_catalog(app)) == {
        "operations_reference_catalog"
    }

    _write(tmp_path, "control_plane/operations.py",
           "NOTES_DELETE = OperationDefinition('notes.delete', 'Delete')\n"
           "NOTES_LIST = OperationDefinition('notes.list', 'List')\n")
    # Typed catalog constants (Name / Attribute) are clean at both call sites, and a
    # route declaring no operation at all is not this rule's concern -- that is
    # routes_declare_operation's question, not drift's.
    _write(
        app,
        "modules/notes/router.py",
        "from control_plane.operations import NOTES_DELETE, NOTES_LIST\n"
        "from control_plane import operations\n"
        "from terp.core import build_crud_router, operation\n"
        "@router.delete('/{note_id}', status_code=204)\n"
        "@operation(NOTES_DELETE)\n"
        "def delete_note(note_id, session) -> None:\n    _service.delete(session, note_id)\n"
        "@router.get('/{note_id}')\n"
        "@operation(operations.NOTES_DELETE)\n"
        "def get_note(note_id, session):\n    return _service.get(session, note_id)\n"
        "@router.get('/')\n"
        "def list_notes():\n    return []\n"
        "router = build_crud_router(NoteService(), read_schema=NoteRead,\n"
        "    create_schema=NoteCreate, update_schema=NoteUpdate,\n"
        "    list_operation=NOTES_LIST)\n",
    )
    assert check_operations_reference_catalog(app) == []


def test_routes_declare_operation(tmp_path: pathlib.Path) -> None:
    app = tmp_path / "app"
    _write(app, "modules/notes/router.py", "@router.get('/')\ndef list_notes():\n    return notes\n")

    # No control_plane/operations.py at all: this app has not opted into coverage
    # (the default), so an undeclared route is not this rule's concern.
    assert check_routes_declare_operation(app) == []

    # Strict coverage, declared in the sibling control_plane/ -- the same convention
    # policy_refs_resolve uses for the permissions registry -- now refuses the same
    # undeclared route.
    _write(
        tmp_path,
        "control_plane/operations.py",
        "from terp.core import OperationCatalog, OperationCoverage\n"
        "operation_catalog = OperationCatalog(coverage=OperationCoverage.STRICT)\n",
    )
    violations = check_routes_declare_operation(app)
    assert _rule_names(violations) == {"routes_declare_operation"}
    assert len(violations) == 1

    # Declaring it makes the route clean again.
    _write(
        app,
        "modules/notes/router.py",
        "from control_plane.operations import NOTES_LIST\n"
        "from terp.core import operation\n"
        "@router.get('/')\n@operation(NOTES_LIST)\ndef list_notes():\n    return notes\n",
    )
    assert check_routes_declare_operation(app) == []

    # An imperative route follows the same rule, resolved through its endpoint name.
    _write(
        app,
        "modules/notes/router.py",
        "def list_notes():\n    return notes\n"
        "router.add_api_route('/', list_notes, methods=['GET'])\n",
    )
    assert _rule_names(check_routes_declare_operation(app)) == {"routes_declare_operation"}
    _write(
        app,
        "modules/notes/router.py",
        "from control_plane.operations import NOTES_LIST\n"
        "from terp.core import operation\n"
        "@operation(NOTES_LIST)\n"
        "def list_notes():\n    return notes\n"
        "router.add_api_route('/', list_notes, methods=['GET'])\n",
    )
    assert check_routes_declare_operation(app) == []

    # build_crud_router(...) with no *_operation= keywords is five undeclared routes.
    _write(
        app,
        "modules/notes/router.py",
        "from terp.core import build_crud_router\n"
        "router = build_crud_router(NoteService(), read_schema=NoteRead,\n"
        "    create_schema=NoteCreate, update_schema=NoteUpdate)\n",
    )
    violations = check_routes_declare_operation(app)
    assert _rule_names(violations) == {"routes_declare_operation"}
    assert len(violations) == 5

    # Declaring all five makes the factory-built module clean too.
    _write(
        app,
        "modules/notes/router.py",
        "from control_plane.operations import (\n"
        "    NOTES_CREATE, NOTES_DELETE, NOTES_GET, NOTES_LIST, NOTES_UPDATE)\n"
        "from terp.core import build_crud_router\n"
        "router = build_crud_router(NoteService(), read_schema=NoteRead,\n"
        "    create_schema=NoteCreate, update_schema=NoteUpdate,\n"
        "    list_operation=NOTES_LIST, create_operation=NOTES_CREATE,\n"
        "    get_operation=NOTES_GET, update_operation=NOTES_UPDATE,\n"
        "    delete_operation=NOTES_DELETE)\n",
    )
    assert check_routes_declare_operation(app) == []


def test_operations_reference_catalog_allows_an_explicit_none(
    tmp_path: pathlib.Path,
) -> None:
    """``*_operation=None`` is the factory's own default written out, not drift.

    The no-drift rule polices what an operation reference IS, not whether one is
    present -- and the CRUD factory documents ``None`` as "no operation for this
    route". Flagging it would make the rule contradict the signature it reads, and
    would collide with ``routes_declare_operation``, which is the half that owns the
    "this route has none" question and reports ``None`` and an absent keyword
    identically.
    """
    app = tmp_path / "app"
    _write(
        app,
        "modules/notes/router.py",
        "from terp.core import build_crud_router, operation\n"
        "router = build_crud_router(NoteService(), read_schema=NoteRead,\n"
        "    create_schema=NoteCreate, update_schema=NoteUpdate,\n"
        "    list_operation=None)\n"
        "@router.get('/health')\n"
        "@operation(None)\n"
        "def probe():\n    return {}\n",
    )
    assert check_operations_reference_catalog(app) == []


def test_routes_declare_operation_reads_a_module_qualified_marker(
    tmp_path: pathlib.Path,
) -> None:
    """``@core.operation(...)`` declares an operation as surely as ``@operation(...)``.

    The detector matches the decorator's FINAL name, because the import spelling is
    the module author's business: a project that imports the module rather than the
    symbol must not be told it declared nothing. A decorator that is not a call at
    all (``@cached``) sits in the same list and is simply stepped over -- it is
    neither a route marker nor an operation marker.
    """
    app = tmp_path / "app"
    _write(
        tmp_path,
        "control_plane/operations.py",
        "from terp.core import OperationCatalog, OperationCoverage\n"
        "operation_catalog = OperationCatalog(coverage=OperationCoverage.STRICT)\n",
    )
    _write(
        app,
        "modules/notes/router.py",
        "from control_plane.operations import NOTES_LIST\n"
        "from terp import core\n"
        "@router.get('/')\n"
        "@core.operation(NOTES_LIST)\n"
        "def list_notes():\n    return notes\n",
    )
    assert check_routes_declare_operation(app) == []

    # The same route with its operation marker swapped for a decorator that is not a
    # call: nothing here declares an operation, so the refusal stands.
    _write(
        app,
        "modules/notes/router.py",
        "@router.get('/')\n"
        "@cached\n"
        "def list_notes():\n    return notes\n",
    )
    assert _rule_names(check_routes_declare_operation(app)) == {"routes_declare_operation"}


def test_routes_declare_operation_skips_an_unfollowable_endpoint(
    tmp_path: pathlib.Path,
) -> None:
    """An ``add_api_route`` endpoint that is not a plain local name is skipped.

    ``iter_route_registrations`` can only hand over an endpoint NAME when the
    argument is one, and only a function defined in the same module can be looked up
    from it. An attribute (``handlers.list_notes``) resolves to neither, and an
    imported name resolves to no local function -- this rule refuses to guess at
    either. The alternative is reporting "this route declares no operation" about a
    function it never read, which is a false accusation the author cannot act on.
    Fail-open here, with the runtime boot check -- which resolves the real mounted
    route -- as the half that still catches it.
    """
    app = tmp_path / "app"
    _write(
        tmp_path,
        "control_plane/operations.py",
        "from terp.core import OperationCatalog, OperationCoverage\n"
        "operation_catalog = OperationCatalog(coverage=OperationCoverage.STRICT)\n",
    )
    _write(
        app,
        "modules/notes/router.py",
        "from modules.notes import handlers\n"
        "router.add_api_route('/', handlers.list_notes, methods=['GET'])\n"
        "router.add_api_route('/imported', imported_handler, methods=['GET'])\n",
    )
    assert check_routes_declare_operation(app) == []


def test_routes_declare_operation_covers_websocket_routes(tmp_path: pathlib.Path) -> None:
    """A ``@router.websocket(...)`` route is a route too, not an HTTP-only concept.

    ``iter_route_registrations`` (the shared helper this rule and several others
    build on) once yielded only the body verbs / ``api_route`` / ``head`` /
    ``options`` -- a ``@router.websocket(...)`` handler was structurally invisible
    to it, so this build-time rule could never flag one left undeclared under
    strict coverage, even though the runtime boot check has always covered
    ``APIWebSocketRoute``. Regression test for that gap.
    """
    app = tmp_path / "app"
    _write(
        app,
        "modules/realtime/router.py",
        "@router.websocket('/ws/{channel_name}')\n"
        "async def subscribe_websocket(websocket, channel_name):\n    ...\n",
    )
    _write(
        tmp_path,
        "control_plane/operations.py",
        "from terp.core import OperationCatalog, OperationCoverage\n"
        "operation_catalog = OperationCatalog(coverage=OperationCoverage.STRICT)\n",
    )
    violations = check_routes_declare_operation(app)
    assert _rule_names(violations) == {"routes_declare_operation"}
    assert len(violations) == 1

    # Declaring it makes the websocket route clean, same as any other route form.
    _write(
        app,
        "modules/realtime/router.py",
        "from control_plane.operations import REALTIME_SUBSCRIBE\n"
        "from terp.core import operation\n"
        "@router.websocket('/ws/{channel_name}')\n"
        "@operation(REALTIME_SUBSCRIBE)\n"
        "async def subscribe_websocket(websocket, channel_name):\n    ...\n",
    )
    assert check_routes_declare_operation(app) == []


def test_jobs_reference_catalog(tmp_path: pathlib.Path) -> None:
    app = tmp_path / "app"
    # Bare-string jobs anywhere they are named â€” enqueue(job=) / ModuleSpec(jobs=).
    _write(
        app,
        "modules/billing/service.py",
        "def run(session) -> None:\n    enqueue(session, job='billing.settle', payload=p)\n",
    )
    _write(
        app,
        "modules/billing/module.py",
        "module = ModuleSpec(name='billing', jobs=['billing.settle'])\n",
    )
    assert _rule_names(check_jobs_reference_catalog(app)) == {"jobs_reference_catalog"}
    # Two literal references flagged: enqueue(job=) + one jobs= element.
    assert len(check_jobs_reference_catalog(app)) == 2

    # Typed catalog constants (Name / Attribute) are clean.
    _write(
        app,
        "modules/billing/service.py",
        "from control_plane.jobs import BILLING_SETTLE\n"
        "def run(session) -> None:\n    enqueue(session, job=BILLING_SETTLE, payload=p)\n",
    )
    _write(
        app,
        "modules/billing/module.py",
        "from control_plane.jobs import BILLING_SETTLE\n"
        "module = ModuleSpec(name='billing', jobs=[BILLING_SETTLE])\n",
    )
    assert check_jobs_reference_catalog(app) == []

    # An inline JobDefinition(...) is drift too â€” it bypasses the catalog.
    _write(
        app,
        "modules/billing/service.py",
        "def run(session) -> None:\n    enqueue(session, job=JobDefinition('x.y', P, h), payload=p)\n",
    )
    assert _rule_names(check_jobs_reference_catalog(app)) == {"jobs_reference_catalog"}


def test_no_adhoc_config_decrypt(tmp_path: pathlib.Path) -> None:
    app = tmp_path / "app"
    # A module decrypting sealed config ad hoc is flagged â€” bare call and attribute form.
    _write(
        app,
        "modules/billing/service.py",
        "def dsn() -> str:\n    return decrypt_config(settings.DB_DSN)\n",
    )
    assert _rule_names(check_no_adhoc_config_decrypt(app)) == {"no_adhoc_config_decrypt"}
    _write(
        app,
        "modules/billing/service.py",
        "import terp.core.secrets as secrets\n"
        "def dsn() -> str:\n    return secrets.decrypt_config(settings.DB_DSN)\n",
    )
    assert _rule_names(check_no_adhoc_config_decrypt(app)) == {"no_adhoc_config_decrypt"}

    # Masked rendering (and sealing) are freely usable â€” only decrypt is the chokepoint.
    _write(
        app,
        "modules/billing/service.py",
        "def shown() -> str:\n    return mask_config(settings.DB_DSN)\n"
        "def seal(value: str) -> str:\n    return encrypt_config(value)\n",
    )
    assert check_no_adhoc_config_decrypt(app) == []

    # The one sanctioned site is a justified, budgeted arch-allow opt-out (design Â§5.4).
    _write(
        app,
        "main.py",
        "def read_sealed(value: str) -> str:\n"
        "    return decrypt_config(value)  # arch-allow-no-adhoc-config-decrypt: the one Â§5.4 site\n",
    )
    assert "no_adhoc_config_decrypt" not in _rule_names(check_app(app))


def test_no_hardcoded_credentials(tmp_path: pathlib.Path) -> None:
    app = tmp_path / "app"
    for source in (
        "PASSWORD = 'not-from-config'",
        "self.api_key = 'not-from-config'",
        "client_secret: str = 'not-from-config'",
        "(password, label) = 'not-from-config'",
        # Destructured parallel literals pair element-wise: the credential-shaped
        # target is checked against ITS OWN value, not the tuple as a whole.
        "user, password = 'svc', 'not-from-config'",
        "(alpha, (beta, token)) = ('a', ('b', 'not-from-config'))",
    ):
        _write(app, "modules/billing/service.py", f"def configure(self):\n    {source}\n")
        assert _rule_names(check_no_hardcoded_credentials(app)) == {"no_hardcoded_credentials"}, source

    secret_literals = (
        "AKIA" + "A" * 16,
        "ghp_" + "A" * 36,
        "github_pat_" + "A" * 22,
        "-----BEGIN " + "PRIVATE KEY-----\\nabc\\n-----END PRIVATE KEY-----",
    )
    for literal in secret_literals:
        _write(app, "modules/billing/service.py", f"VALUE = {literal!r}\n")
        assert _rule_names(check_no_hardcoded_credentials(app)) == {"no_hardcoded_credentials"}, literal

    # Empty placeholders and dynamic config/env values are not source credentials.
    _write(
        app,
        "modules/billing/service.py",
        "password = ''\napi_key = settings.API_KEY\ntoken = os.environ['TOKEN']\n"
        "config['password'] = 'dev-only'\nlabel = 'not-secret'\n"
        # Element-wise pairing works both ways: the literal belongs to the
        # non-credential name, the credential name gets the dynamic value.
        "password, greeting = fetch_secret(), 'hello'\n",
    )
    assert check_no_hardcoded_credentials(app) == []

    # A credential committed OUTSIDE modules/ is the same leak (ADR 0136), and a
    # bootstrap script is where one most often lands. This assertion used to read the
    # other way, which left the rule's own docstring ("a real secret is a leak wherever
    # it is committed") true of nothing but the module tree.
    _write(app, "modules/billing/service.py", "password = ''\n")
    _write(app, "scripts/bootstrap.py", "password = 'dev-only'\n")
    assert _rule_names(check_no_hardcoded_credentials(app)) == {"no_hardcoded_credentials"}

    # tests/ and migrations/ dirs inside a module are committed source: still scanned (G1).
    _write(app, "modules/billing/tests/helper.py", "api_key = 'not-from-config'\n")
    assert _rule_names(check_no_hardcoded_credentials(app)) == {"no_hardcoded_credentials"}


def test_no_hardcoded_credentials_reads_the_value_not_only_the_name(
    tmp_path: pathlib.Path,
) -> None:
    """Three shapes a credential cannot take, however credential-shaped the name is.

    The matcher is a name match with no view of what the string holds, so
    ``TOKEN_ENV = "SOME_API_TOKEN"`` -- the NAME of a credential -- and
    ``TOKEN_PATH = "/api/v1/auth/token"`` -- a URL path -- both read as leaks. That is
    not merely noisy. The escape-hatch budget is this platform's only friction metric
    and its only ratchet, and once a reviewer learns that a marker for this rule is
    usually nothing, the one that is something gets the same glance. A fail-closed
    control has then become decoration, which is the failure this rule exists to
    prevent, one level up.

    The name list stays broad on purpose -- narrowing it would lose real findings -- so
    every exemption below says something about the VALUE instead.
    """
    app = tmp_path / "app"

    # 1. The module itself uses the literal as an environment key. That is the module
    #    stating in code that the string NAMES a credential, and it is the strongest
    #    evidence available without leaving the file.
    for usage in (
        "value = os.environ[TOKEN_ENV]",
        "value = os.getenv(TOKEN_ENV)",
        "value = os.environ.get(TOKEN_ENV)",
    ):
        _write(app, "client.py", f"import os\nTOKEN_ENV = 'SOME_API_TOKEN'\n{usage}\n")
        assert check_no_hardcoded_credentials(app) == [], usage

    #    The same evidence through the bare name, which `from os import getenv`
    #    produces. A rule that recognised only the dotted call would refuse the import
    #    style half of Python is written in, while the module says the identical thing.
    _write(
        app,
        "client.py",
        "from os import getenv\nTOKEN_ENV = 'SOME_API_TOKEN'\nvalue = getenv(TOKEN_ENV)\n",
    )
    assert check_no_hardcoded_credentials(app) == [], "bare getenv"

    # 2. A suffix that says what the value is, WITH the grammar that claim implies.
    for source in (
        "TOKEN_ENV = 'SOME_API_TOKEN'",
        "TOKEN_PATH = '/api/v1/auth/token'",
        "API_KEY_PATH = './secrets/api.json'",
        "AUTH_TOKEN_HEADER = 'X-Auth-Token'",
    ):
        _write(app, "client.py", f"{source}\n")
        assert check_no_hardcoded_credentials(app) == [], source

    # 2b. A `_FIELD` / `_REFERENCE` name cannot be judged by grammar -- a field name and
    #     a password are the same shape -- so the value has to SPELL THE NAME, which is
    #     the self-naming enum case generalised.
    for source in (
        "CLIENT_SECRET_FIELD = 'client_secret'",
        "API_KEY_COLUMN = 'api_key'",
        "ACCESS_TOKEN_PARAM = 'access-token'",
    ):
        _write(app, "client.py", f"{source}\n")
        assert check_no_hardcoded_credentials(app) == [], source

    # 3. A literal with a substitution slot is a wire FORMAT: the part that would be
    #    secret is the part that is not there.
    for source in (
        "AUTH_TOKEN_FORMAT = 'Bearer {token}'",
        "API_KEY_TEMPLATE = 'key=%s'",
        "PASSWORD_TEMPLATE = 'pw=%(value)s'",
    ):
        _write(app, "client.py", f"{source}\n")
        assert check_no_hardcoded_credentials(app) == [], source


def test_a_credential_containing_a_brace_is_not_a_wire_format(
    tmp_path: pathlib.Path,
) -> None:
    """The worst bug this rule has had, pinned so it cannot come back.

    The wire-format exemption was first written to consult the VALUE alone -- any
    literal with a brace pair or a %-slot was a format. Consulted for every
    credential-shaped name, that exempts the secrets that happen to contain one, and
    generated passwords and pasted service-account JSON routinely do. Five shapes that
    the rule caught before the exemption existed went silently clean, and the
    literal-format scan does not cover them either: it only knows AKIA, ghp_,
    github_pat_ and PEM headers.

    A format now has to SAY it is one, which costs nothing: the name is what the author
    controls, and every real instance of this shape is already called `*_FORMAT` or
    `*_TEMPLATE`.
    """
    app = tmp_path / "app"
    for source in (
        'DB_PASSWORD = "aB3{xY9}qZ"',
        'SERVICE_TOKEN = "tok{}en"',
        'CLIENT_SECRET = "s3cr3t%s"',
        'ADMIN_PASSWORD = "50%d0llars"',
        'API_SECRET = \'{"type": "service_account", "private_key_id": "abc"}\'',
    ):
        _write(app, "client.py", f"{source}\n")
        assert _rule_names(check_no_hardcoded_credentials(app)) == {
            "no_hardcoded_credentials"
        }, source

    # ...while a name that declares itself a format keeps the exemption.
    for source in (
        'AUTH_TOKEN_FORMAT = "Bearer {token}"',
        'API_KEY_TEMPLATE = "key=%s"',
        'SECRET_PATTERN = "pw=%(value)s"',
    ):
        _write(app, "client.py", f"{source}\n")
        assert check_no_hardcoded_credentials(app) == [], source


def test_the_header_exemption_covers_the_header_apps_actually_name(
    tmp_path: pathlib.Path,
) -> None:
    """A hyphen-only grammar refused `Authorization`, which is the header an app wiring
    a client names -- so most of the markers this exemption exists to retire could not
    be retired, which is the cost the whole change is about. A registered header name is
    not a password shape: a password does not happen to equal one."""
    app = tmp_path / "app"
    for value in ("Authorization", "Authentication", "Cookie", "X-Auth-Token"):
        _write(app, "client.py", f'AUTH_TOKEN_HEADER = "{value}"\n')
        assert check_no_hardcoded_credentials(app) == [], value

    # An unregistered single word is still a password shape.
    for value in ("hunter2", "Bearer abc def"):
        _write(app, "client.py", f'AUTH_TOKEN_HEADER = "{value}"\n')
        assert _rule_names(check_no_hardcoded_credentials(app)) == {
            "no_hardcoded_credentials"
        }, value


def test_no_hardcoded_credentials_exemptions_need_the_value_to_earn_them(
    tmp_path: pathlib.Path,
) -> None:
    """The half that matters: a suffix is not a password. Each case below wears one of
    the exempt shapes and holds a credential anyway."""
    app = tmp_path / "app"

    for source in (
        # The suffix claims an environment variable's name; the value is a token.
        "TOKEN_ENV = 'sk-live-abc123'",
        # ...a path; still a token.
        "TOKEN_PATH = 'sk-live-abc123'",
        # ...a header name; a value with spaces is not one.
        "AUTH_TOKEN_HEADER = 'Bearer abc def'",
        # A suffix that is not in the list at all, and must not become one: `_KEY`
        # IS the credential word.
        "API_KEY = 'sk-live-abc123'",
        # An env-var name must be multi-word, or the exemption swallows a password
        # that merely happens to be upper-case.
        "TOKEN_ENV = 'HUNTER2'",
        # A self-naming suffix whose value does NOT spell the name is a password in
        # a field name's clothing -- the exact case this repository's suite caught.
        "SECRET_REFERENCE = 'hunter2'",
        "CLIENT_SECRET_FIELD = 'hunter2'",
        # A bearer literal has no substitution slot, so it is not a format.
        "auth_token = 'Bearer abc.def.ghi'",
    ):
        _write(app, "client.py", f"{source}\n")
        assert _rule_names(check_no_hardcoded_credentials(app)) == {
            "no_hardcoded_credentials"
        }, source

    # An env-key name is exempt only in the module that actually uses it as one.
    _write(app, "client.py", "TOKEN_ENV = 'sk-live-abc123'\n")
    assert _rule_names(check_no_hardcoded_credentials(app)) == {"no_hardcoded_credentials"}

    # And no exemption reaches the literal-format scan, which reads every string in the
    # tree whatever name it is bound to: a real key pasted into a "format" still fires.
    _write(
        app,
        "client.py",
        "HEADER_FORMAT = 'Bearer " + "ghp_" + "A" * 36 + " {rest}'\n",
    )
    assert _rule_names(check_no_hardcoded_credentials(app)) == {"no_hardcoded_credentials"}


def test_no_hardcoded_credentials_allows_self_naming_enum_members(tmp_path: pathlib.Path) -> None:
    # An enum member whose literal IS its own name is vocabulary, not a credential:
    # `SECRET_REFERENCE = "secret_reference"` names a parameter kind. Flagging it
    # pushed authors to spell the same value as auto(), hiding the wire format.
    app = tmp_path / "app"
    _write(
        app,
        "modules/billing/schemas.py",
        "class ParameterType(StrEnum):\n"
        "    TEXT = 'text'\n"
        "    SECRET_REFERENCE = 'secret_reference'\n",
    )
    assert check_no_hardcoded_credentials(app) == []

    # The exemption is exactly self-naming: a real value keeps failing...
    _write(
        app,
        "modules/billing/schemas.py",
        "class ParameterType(StrEnum):\n    SECRET_REFERENCE = 'hunter2'\n",
    )
    assert _rule_names(check_no_hardcoded_credentials(app)) == {"no_hardcoded_credentials"}

    # ...and so does a self-naming assignment outside an enum class body.
    _write(app, "modules/billing/schemas.py", "password = 'password'\n")
    assert _rule_names(check_no_hardcoded_credentials(app)) == {"no_hardcoded_credentials"}

    # An enum body carries members that hold no literal at all â€” an auto() value
    # and a bare annotation. There is nothing to compare a name against, so they
    # are simply not exemptions, and nothing about them is a credential either.
    _write(
        app,
        "modules/billing/schemas.py",
        "class ParameterType(StrEnum):\n    api_key: str\n    password = auto()\n",
    )
    assert check_no_hardcoded_credentials(app) == []



def test_no_manual_scope_filtering(tmp_path: pathlib.Path) -> None:
    app = tmp_path / "app"
    # Hand-writing the soft-delete predicate in a module is drift.
    _write(
        app,
        "modules/tasks/service.py",
        "def visible(q):\n    return q.where(Task.deleted_at.is_(None))\n",
    )
    assert _rule_names(check_no_manual_scope_filtering(app)) == {"no_manual_scope_filtering"}

    # Hand-writing the tenant predicate is drift too.
    _write(
        app,
        "modules/widgets/service.py",
        "def scoped(q, current):\n    return q.where(Widget.tenant_id == current)\n",
    )
    assert _rule_names(check_no_manual_scope_filtering(app)) == {"no_manual_scope_filtering"}

    # A module that never touches the managed columns is clean (the framework filters).
    _write(
        app,
        "modules/tasks/service.py",
        "class TaskService(BaseService[Task, TaskCreate, TaskUpdate]):\n    model = Task\n",
    )
    _write(
        app,
        "modules/widgets/service.py",
        "class WidgetService(BaseService[Widget, WidgetCreate, WidgetUpdate]):\n    model = Widget\n",
    )
    assert check_no_manual_scope_filtering(app) == []


def test_no_manual_actor_stamping(tmp_path: pathlib.Path) -> None:
    app = tmp_path / "app"
    # Setting created_by_id by hand forges provenance (the actor must come from the request).
    _write(
        app,
        "modules/notes/service.py",
        "def stamp(note, actor):\n    note.created_by_id = actor\n",
    )
    assert _rule_names(check_no_manual_actor_stamping(app)) == {"no_manual_actor_stamping"}

    # modified_by_id by hand is the same drift.
    _write(
        app,
        "modules/notes/service.py",
        "def touch(note, actor):\n    note.modified_by_id = actor\n",
    )
    assert _rule_names(check_no_manual_actor_stamping(app)) == {"no_manual_actor_stamping"}

    # Clean: the service never touches the stamp columns (BaseService fills them), and
    # a read DTO may still *expose* them as annotations (not attribute access).
    _write(
        app,
        "modules/notes/service.py",
        "class NoteService(BaseService[Note, NoteCreate, NoteUpdate]):\n    model = Note\n",
    )
    _write(
        app,
        "modules/notes/schemas.py",
        "class NoteRead(BaseSchema):\n"
        "    created_by_id: uuid.UUID | None\n"
        "    modified_by_id: uuid.UUID | None\n",
    )
    assert check_no_manual_actor_stamping(app) == []

    # Deleting the stamp clobbers the trail as surely as writing one.
    _write(app, "modules/notes/schemas.py", "")
    _write(app, "modules/notes/service.py", "def wipe(note):\n    del note.created_by_id\n")
    assert _rule_names(check_no_manual_actor_stamping(app)) == {"no_manual_actor_stamping"}

    # Gating on the stamp is object-level authorization written inline, wherever the
    # comparison sits -- in a predicate or inside a query's where().
    for source in (
        "def may_edit(note, actor):\n    return note.created_by_id == actor.id\n",
        "def refuse(note, actor):\n    if note.modified_by_id != actor.id:\n        raise Boom()\n",
        "def mine(actor):\n    return select(Note).where(Note.created_by_id == actor.id)\n",
        "def same(a, b):\n    return a.created_by_id == b.created_by_id\n",
    ):
        _write(app, "modules/notes/service.py", source)
        assert _rule_names(check_no_manual_actor_stamping(app)) == {
            "no_manual_actor_stamping"
        }, source

    # Reading the stamp is NOT policed (ADR 0114). A read cannot forge a trail, and a
    # comparison against a literal names no principal, so it decides nothing -- it asks
    # whether the row has been stamped at all. These are the shapes a careful reader
    # concluded the rule refused, so each one is asserted silent rather than assumed.
    for source in (
        "def provenance(note):\n    return {'by': note.created_by_id}\n",
        "def unstamped(note):\n    return note.created_by_id is None\n",
        "def unstamped(note):\n    return note.modified_by_id == None\n",
        "def show(note):\n    return f\"made by {note.created_by_id}\"\n",
    ):
        _write(app, "modules/notes/service.py", source)
        assert check_no_manual_actor_stamping(app) == [], source


def test_no_manual_lease_columns(tmp_path: pathlib.Path) -> None:
    app = tmp_path / "app"
    # Hand-rolling custody-with-a-timeout on the module's own table is the pattern the
    # lease seam replaces — and the hand-rolled version has no epoch, so nothing stops a
    # worker paused past its expiry from finishing over its successor.
    _write(
        app,
        "modules/requests/models.py",
        "class RunRequest(BaseTable, table=True):\n"
        "    status: str = Field(max_length=16)\n"
        "    locked_by: str | None = Field(default=None, max_length=128)\n"
        "    locked_until: datetime | None = None\n",
    )
    assert _rule_names(check_no_manual_lease_columns(app)) == {"no_manual_lease_columns"}
    assert len(check_no_manual_lease_columns(app)) == 2  # one per hand-rolled column

    # Every spelling of the same idea is caught, not just the outbox's pair.
    for column in ("leased_until", "lease_expires_at", "heartbeat_at", "claim_expires_at"):
        _write(
            app,
            "modules/requests/models.py",
            "class RunRequest(BaseTable, table=True):\n"
            f"    {column}: datetime | None = None\n",
        )
        assert _rule_names(check_no_manual_lease_columns(app)) == {"no_manual_lease_columns"}

    # Clean: the row carries no lease of its own — the seam holds it, keyed on the row.
    _write(
        app,
        "modules/requests/models.py",
        "class RunRequest(BaseTable, table=True):\n"
        "    status: str = Field(max_length=16)\n",
    )
    _write(
        app,
        "modules/requests/service.py",
        "class RequestService(BaseService[RunRequest, RunRequestCreate, RunRequestUpdate]):\n"
        "    model = RunRequest\n"
        "\n"
        "    def _after_write(self, session, entity, action):\n"
        "        hold_lease(session, LeaseResource.for_row(entity), holder=self.me,\n"
        "                   ttl_seconds=60)\n",
    )
    assert check_no_manual_lease_columns(app) == []

    # Clean: a read DTO may surface the operator-facing fields of a lease it does not own —
    # only a persisted column on a table model is policed.
    _write(
        app,
        "modules/requests/schemas.py",
        "class LeaseRead(BaseSchema):\n"
        "    locked_by: str | None\n"
        "    locked_until: datetime | None\n",
    )
    assert check_no_manual_lease_columns(app) == []


def test_no_manual_ownership_checks(tmp_path: pathlib.Path) -> None:
    app = tmp_path / "app"
    # Hand-rolling the per-row owner check (compare owner_id to the principal) is the
    # easy-to-get-wrong pattern the object-authz seam replaces.
    _write(
        app,
        "modules/journals/service.py",
        "def guard(entry, principal):\n"
        "    if entry.owner_id != principal.id:\n"
        "        raise PermissionDeniedError()\n",
    )
    assert _rule_names(check_no_manual_ownership_checks(app)) == {"no_manual_ownership_checks"}

    # Hand-filtering reads by owner_id is the same drift (and drops the row scope).
    _write(
        app,
        "modules/journals/service.py",
        "def mine(q, principal):\n    return q.where(Journal.owner_id == principal.id)\n",
    )
    assert _rule_names(check_no_manual_ownership_checks(app)) == {"no_manual_ownership_checks"}

    # Clean: the service never touches owner_id (BaseService stamps + authorizes it),
    # and a read DTO may still *expose* it as an annotation (not attribute access).
    _write(
        app,
        "modules/journals/service.py",
        "class JournalService(BaseService[Journal, JournalCreate, JournalUpdate]):\n"
        "    model = Journal\n",
    )
    _write(
        app,
        "modules/journals/schemas.py",
        "class JournalRead(BaseSchema):\n    owner_id: uuid.UUID | None\n",
    )
    assert check_no_manual_ownership_checks(app) == []


def test_background_job_cannot_trade_away_owned_rows(tmp_path: pathlib.Path) -> None:
    app = tmp_path / "app"
    _write(
        app,
        "modules/notes/models.py",
        "class Note(BaseTable, ActorStampedMixin, table=True):\n"
        "    title: str = Field(max_length=200)\n",
    )
    _write(
        app,
        "modules/notes/service.py",
        "class NoteService(BaseService[Note, NoteCreate, NoteUpdate]):\n"
        "    model = Note\n",
    )
    _write(
        app,
        "modules/notes/module.py",
        "module = ModuleSpec(name='notes', services=(NoteService,), jobs=[PURGE])\n",
    )

    violations = check_no_manual_ownership_checks(app)
    assert _rule_names(violations) == {"no_manual_ownership_checks"}
    assert "maintenance-authority" in violations[0].message

    _write(
        app,
        "modules/notes/module.py",
        "module = ModuleSpec(name='notes', jobs=[PURGE])\n",
    )
    assert _rule_names(check_no_manual_ownership_checks(app)) == {
        "no_manual_ownership_checks"
    }

    _write(
        app,
        "modules/notes/models.py",
        "class Note(BaseTable, OwnedMixin, table=True):\n"
        "    title: str = Field(max_length=200)\n",
    )
    assert check_no_manual_ownership_checks(app) == []


def test_background_job_clause_matches_the_composition_twin(tmp_path: pathlib.Path) -> None:
    """The build half must not be a weaker approximation of the boot-time gate (ADR 0109).

    Three limits were recorded as residuals and each produced the same bad ordering: the
    cheap check passes, the expensive one refuses to boot. ``issubclass`` follows the MRO and
    reads real objects; this clause used to match a direct base name and a literal, inside one
    directory. Where they disagreed the app found out at startup.
    """
    app = tmp_path / "app"
    _write(
        app,
        "modules/notes/models.py",
        "class Note(BaseTable, ActorStampedMixin, table=True):\n"
        "    title: str = Field(max_length=200)\n",
    )
    _write(
        app,
        "modules/notes/service.py",
        "class NoteService(BaseService[Note, NoteCreate, NoteUpdate]):\n"
        "    model = Note\n",
    )

    # A jobs declaration bound to a NAME is still a jobs declaration. `spec.jobs` is a
    # sequence by the time the composition twin sees it, so requiring a literal here made
    # `terp check` green on an app that could not start.
    _write(
        app,
        "modules/notes/module.py",
        "module = ModuleSpec(name='notes', services=(NoteService,), jobs=MODULE_JOBS)\n",
    )
    assert _rule_names(check_no_manual_ownership_checks(app)) == {
        "no_manual_ownership_checks"
    }

    # An explicitly empty declaration is still no jobs, in either spelling.
    for empty in ("jobs=[]", "jobs=()", "jobs=None"):
        _write(
            app,
            "modules/notes/module.py",
            f"module = ModuleSpec(name='notes', services=(NoteService,), {empty})\n",
        )
        assert check_no_manual_ownership_checks(app) == [], empty

    # OwnedMixin reached through an intermediate base is ownership. `issubclass` has always
    # said so; matching a direct base name made this clause fire on an owned model.
    _write(
        app,
        "modules/notes/module.py",
        "module = ModuleSpec(name='notes', services=(NoteService,), jobs=MODULE_JOBS)\n",
    )
    _write(
        app,
        "modules/notes/models.py",
        "class OwnedRecord(BaseTable, OwnedMixin):\n    pass\n\n\n"
        "class Note(OwnedRecord, table=True):\n"
        "    title: str = Field(max_length=200)\n",
    )
    assert check_no_manual_ownership_checks(app) == []


def test_background_job_clause_follows_a_declared_edge(tmp_path: pathlib.Path) -> None:
    """Reach, not packaging. The remedy both messages give is only sound without an edge.

    Splitting the job away from the unowned service severs the reach — modules are
    independent by default (ADR 0087) — but `requires=` puts it back in one line, and the
    clause used to look no further than the module a service was declared in. So the
    platform's own advice was also the way through the gate.
    """
    app = tmp_path / "app"
    _write(
        app,
        "modules/docs/models.py",
        "class Doc(BaseTable, ActorStampedMixin, table=True):\n"
        "    title: str = Field(max_length=200)\n",
    )
    _write(
        app,
        "modules/docs/service.py",
        "class DocService(BaseService[Doc, DocCreate, DocUpdate]):\n    model = Doc\n",
    )
    _write(app, "modules/docs/module.py", "module = ModuleSpec(name='docs')\n")

    # The legitimate split: two modules, no edge, and the job cannot call the service.
    _write(
        app,
        "modules/maintenance/module.py",
        "module = ModuleSpec(name='maintenance', jobs=[PURGE])\n",
    )
    assert check_no_manual_ownership_checks(app) == []

    # One line restores the reach, and the clause follows it.
    _write(
        app,
        "modules/maintenance/module.py",
        "module = ModuleSpec(name='maintenance', jobs=[PURGE], requires=('docs',))\n",
    )
    violations = check_no_manual_ownership_checks(app)
    assert _rule_names(violations) == {"no_manual_ownership_checks"}
    assert "requires" in violations[0].message, "the finding must name the edge it followed"

    # And transitively, or an intermediate module launders the reach.
    _write(
        app,
        "modules/maintenance/module.py",
        "module = ModuleSpec(name='maintenance', jobs=[PURGE], requires=('middle',))\n",
    )
    _write(
        app,
        "modules/middle/module.py",
        "module = ModuleSpec(name='middle', requires=('docs',))\n",
    )
    assert _rule_names(check_no_manual_ownership_checks(app)) == {
        "no_manual_ownership_checks"
    }

    # A diamond: two modules requiring the same third. The walk arrives at `docs` twice,
    # and without the `seen` guard it recurses through it twice — silent and exponential
    # rather than wrong, which is why it needs a case built on purpose.
    _write(
        app,
        "modules/maintenance/module.py",
        "module = ModuleSpec(name='maintenance', jobs=[PURGE], "
        "requires=('middle', 'other'))\n",
    )
    _write(
        app,
        "modules/other/module.py",
        "module = ModuleSpec(name='other', requires=('docs',))\n",
    )
    assert _rule_names(check_no_manual_ownership_checks(app)) == {
        "no_manual_ownership_checks"
    }

    # Owning the model closes it however the edge runs.
    _write(
        app,
        "modules/docs/models.py",
        "class Doc(BaseTable, OwnedMixin, table=True):\n"
        "    title: str = Field(max_length=200)\n",
    )
    assert check_no_manual_ownership_checks(app) == []


def test_ownership_clause_terminates_on_a_malformed_tree(tmp_path: pathlib.Path) -> None:
    """Neither walk may hang on input another rule would reject.

    Both the edge closure and the base-chain resolution are recursive, and both carry a
    `seen` guard whose only job is to stop a cycle. A diamond does NOT exercise them —
    `any()` short-circuits on the first path that reaches the target, so the second arm is
    never walked — which is why a check for them has to be built out of genuinely malformed
    input rather than merely complicated input.

    That input is writable by a user. `module_dependency_graph_is_acyclic` refuses a cyclic
    `requires`, and Python refuses a cyclic base chain at class-creation time, but this rule
    is a separate check over a source tree that may contain either while the author is still
    fixing it. A checker that hangs on a half-written app is worse than one that reports the
    wrong thing: there is nothing to read.
    """
    app = tmp_path / "app"
    _write(
        app,
        "modules/docs/models.py",
        "class Doc(BaseTable, ActorStampedMixin, table=True):\n"
        "    title: str = Field(max_length=200)\n",
    )
    _write(
        app,
        "modules/docs/service.py",
        "class DocService(BaseService[Doc, DocCreate, DocUpdate]):\n    model = Doc\n",
    )
    # A requires CYCLE: a needs b, b needs a, and the job module reaches both.
    _write(
        app,
        "modules/a/module.py",
        "module = ModuleSpec(name='a', requires=('b',))\n",
    )
    _write(
        app,
        "modules/b/module.py",
        "module = ModuleSpec(name='b', requires=('a',))\n",
    )
    _write(
        app,
        "modules/docs/module.py",
        "module = ModuleSpec(name='docs', services=(DocService,), requires=('a',))\n",
    )
    _write(
        app,
        "modules/maintenance/module.py",
        "module = ModuleSpec(name='maintenance', jobs=[PURGE], requires=('a',))\n",
    )

    # Terminates, and still answers: `docs` is not reachable from `maintenance` here
    # (the cycle runs a -> b -> a and never reaches docs), so there is nothing to report.
    assert check_no_manual_ownership_checks(app) == []

    # Close the loop onto docs and the same cyclic graph still terminates, now reporting.
    _write(
        app,
        "modules/b/module.py",
        "module = ModuleSpec(name='b', requires=('a', 'docs'))\n",
    )
    assert _rule_names(check_no_manual_ownership_checks(app)) == {
        "no_manual_ownership_checks"
    }

    # A cyclic BASE chain resolves without recursing forever, and reads as unowned —
    # which is the safe answer: a class whose ancestry cannot be resolved has not been
    # shown to compose OwnedMixin.
    _write(
        app,
        "modules/docs/models.py",
        "class Doc(Spiral, table=True):\n"
        "    title: str = Field(max_length=200)\n\n\n"
        "class Spiral(Doc):\n    pass\n",
    )
    assert _rule_names(check_no_manual_ownership_checks(app)) == {
        "no_manual_ownership_checks"
    }


def test_permission_gated_reads_disclose(tmp_path: pathlib.Path) -> None:
    app = tmp_path / "app"
    # A read behind a named grant that records nothing. The grant is how this application
    # said the data is sensitive; the trail then answers who changed it and never who
    # looked, which for a listing like this is the whole of the harm.
    _write(
        app,
        "modules/profiles/router.py",
        "@router.get(\n"
        '    "/", response_model=list[ProfileRead],\n'
        "    dependencies=[Depends(require_permission(PROFILES_READ))],\n"
        ")\n"
        "def list_profiles(session: SessionDep) -> list[ProfileRead]:\n"
        "    return [ProfileRead.model_validate(row) for row in _service.list(session)]\n",
    )
    assert _rule_names(check_permission_gated_reads_disclose(app)) == {
        "permission_gated_reads_disclose"
    }

    # The same route, disclosing before it answers.
    _write(
        app,
        "modules/profiles/router.py",
        "@router.get(\n"
        '    "/", response_model=list[ProfileRead],\n'
        "    dependencies=[Depends(require_permission(PROFILES_READ))],\n"
        ")\n"
        "def list_profiles(session: SessionDep) -> list[ProfileRead]:\n"
        "    rows = _service.list(session)\n"
        '    emit_disclosure(target_type="profile", target_id="*")\n'
        "    return [ProfileRead.model_validate(row) for row in rows]\n",
    )
    assert check_permission_gated_reads_disclose(app) == []

    # The other spelling of the marker: declared in the endpoint signature. A rule that
    # read only `dependencies=` would be blind to exactly the form the runtime projection
    # had to be fixed to notice.
    _write(
        app,
        "modules/profiles/router.py",
        '@router.get("/{profile_id}", response_model=ProfileRead)\n'
        "def read_profile(\n"
        "    profile_id: uuid.UUID,\n"
        "    session: SessionDep,\n"
        "    _granted: None = Depends(require_permission(PROFILES_READ)),\n"
        ") -> ProfileRead:\n"
        "    return ProfileRead.model_validate(_service.get(session, profile_id))\n",
    )
    assert _rule_names(check_permission_gated_reads_disclose(app)) == {
        "permission_gated_reads_disclose"
    }

    # And the Annotated spelling, which is the idiom FastAPI itself now recommends. It
    # reaches the same requirement by a different node in the tree -- the annotation
    # rather than the default -- so a walk that checked only one of the two would exempt
    # whichever half the codebase happens to prefer.
    _write(
        app,
        "modules/profiles/router.py",
        '@router.get("/{profile_id}", response_model=ProfileRead)\n'
        "def read_profile(\n"
        "    profile_id: uuid.UUID,\n"
        "    session: SessionDep,\n"
        "    _granted: Annotated[None, Depends(require_permission(PROFILES_READ))] = None,\n"
        ") -> ProfileRead:\n"
        "    return ProfileRead.model_validate(_service.get(session, profile_id))\n",
    )
    assert _rule_names(check_permission_gated_reads_disclose(app)) == {
        "permission_gated_reads_disclose"
    }

    # A WRITE behind the same grant is not this rule's business: every write already
    # emits through the BaseService chokepoint, which is what made the trail
    # mutation-only in the first place.
    _write(
        app,
        "modules/profiles/router.py",
        "@router.post(\n"
        '    "/", response_model=ProfileRead, status_code=201,\n'
        "    dependencies=[Depends(require_permission(PROFILES_WRITE))],\n"
        ")\n"
        "def create_profile(payload: ProfileCreate, session: SessionDep) -> ProfileRead:\n"
        "    return ProfileRead.model_validate(_service.create(session, payload))\n",
    )
    assert check_permission_gated_reads_disclose(app) == []

    # A read gated by the module's role tier alone is not sensitive by this rule's
    # measure, and must not be: a record per read of everything buries the one entry
    # somebody will eventually need.
    _write(
        app,
        "modules/profiles/router.py",
        '@router.get("/", response_model=list[ProfileRead])\n'
        "def list_profiles(session: SessionDep) -> list[ProfileRead]:\n"
        "    return [ProfileRead.model_validate(row) for row in _service.list(session)]\n",
    )
    assert check_permission_gated_reads_disclose(app) == []


def test_no_raw_file_references(tmp_path: pathlib.Path) -> None:
    app = tmp_path / "app"
    # A bare uuid file pointer on a table model is an undeclared reference: nothing ties
    # the file's access to the referencing row (the BOLA drift FileRef declares away).
    _write(
        app,
        "modules/invoices/models.py",
        "class Invoice(BaseTable, table=True):\n"
        "    attachment_file_id: uuid.UUID | None = Field(default=None)\n"
        "    file_id: uuid.UUID | None = None\n",
    )
    assert _rule_names(check_no_raw_file_references(app)) == {"no_raw_file_references"}
    assert len(check_no_raw_file_references(app)) == 2

    # Clean: the column is declared with FileRef(...) â€” greppable, runtime-verified by
    # FileService.load_for, and served through the module's own authorized row.
    _write(
        app,
        "modules/invoices/models.py",
        "class Invoice(BaseTable, table=True):\n"
        "    attachment_file_id: uuid.UUID | None = FileRef()\n",
    )
    assert check_no_raw_file_references(app) == []

    # A non-table schema may expose file_id (a Read DTO annotation is not a stored
    # reference), and a non-reference-shaped column is never policed.
    _write(
        app,
        "modules/invoices/schemas.py",
        "class InvoiceRead(BaseSchema):\n"
        "    attachment_file_id: uuid.UUID | None\n",
    )
    _write(
        app,
        "modules/invoices/other.py",
        "class Profile(BaseTable, table=True):\n"
        "    avatar_id: uuid.UUID | None = None\n",
    )
    assert check_no_raw_file_references(app) == []


def test_tenant_scoped_models_use_scoped_service(tmp_path: pathlib.Path) -> None:
    app = tmp_path / "app"
    _write(
        app,
        "modules/widgets/models.py",
        "class Widget(BaseTable, TenantScopedMixin, table=True):\n    name: str = Field(max_length=20)\n",
    )
    _write(
        app,
        "modules/widgets/service.py",
        "class WidgetService(BaseService[Widget, WidgetCreate, WidgetUpdate]):\n    model = Widget\n",
    )
    assert _rule_names(check_tenant_scoped_models_use_scoped_service(app)) == {
        "tenant_scoped_models_use_scoped_service"
    }

    _write(
        app,
        "modules/widgets/service.py",
        "class WidgetService(TenantScopedService[Widget, WidgetCreate, WidgetUpdate]):\n    model = Widget\n",
    )
    assert check_tenant_scoped_models_use_scoped_service(app) == []


def test_base_query_not_overridden(tmp_path: pathlib.Path) -> None:
    app = tmp_path / "app"
    # Overriding base_query is forbidden: a super()-less override drops soft-delete/tenant scope.
    _write(
        app,
        "modules/tasks/service.py",
        "class TaskService(BaseService[Task, TaskCreate, TaskUpdate]):\n"
        "    model = Task\n"
        "    def base_query(self):\n        return select(Task)\n",
    )
    assert _rule_names(check_base_query_not_overridden(app)) == {"base_query_not_overridden"}

    # Adding read filters via business_filters() is the clean, scope-safe alternative.
    _write(
        app,
        "modules/tasks/service.py",
        "class TaskService(BaseService[Task, TaskCreate, TaskUpdate]):\n"
        "    model = Task\n"
        "    def business_filters(self):\n        return (Task.status == 'open',)\n",
    )
    assert check_base_query_not_overridden(app) == []


def test_reads_use_base_query(tmp_path: pathlib.Path) -> None:
    app = tmp_path / "app"
    _write(
        app,
        "modules/leads/models.py",
        "class Lead(BaseTable, TenantScopedMixin, table=True):\n"
        "    email: str = Field(max_length=200)\n"
        "class Public(BaseTable, table=True):\n"
        "    name: str = Field(max_length=50)\n",
    )
    # A scope-trait model (TenantScopedMixin/SoftDeleteMixin) read via a raw select() â€”
    # in ANY chain position (args, select_from, join, where) â€” drops soft-delete /
    # tenant scope (the F1 leak ADR 0017's override-ban missed). self.model and a
    # module-level select are resolved too. A primary-key session.get(Lead, id) is
    # caught too (it has no select() node); self.get(session, id) and a get() of a
    # non-scope model are not.
    _write(
        app,
        "modules/leads/service.py",
        "_OPEN = select(Lead)\n"
        "class LeadService(TenantScopedService[Lead, LeadCreate, LeadUpdate]):\n"
        "    model = Lead\n"
        "    def search(self, session, term):\n"
        "        select(func.count()).select_from(Lead)\n"
        "        select(Lead.email)\n"
        "        session.execute(select(self.model))\n"
        "        session.exec(select(type(self).model))\n"
        "        session.exec(select(Public, Lead))\n"
        "        session.exec(select(Public).join(Lead))\n"
        "        session.get(Lead, term)\n"
        "        session.get(Public, term)\n"
        "        self.get(session, term)\n"
        "        return session.exec(select(Lead).where(Lead.email == term)).all()\n",
    )
    flagged = check_reads_use_base_query(app)
    assert _rule_names(flagged) == {"reads_use_base_query"}
    # Every one of the 9 raw reads of the scoped Lead is caught (a dropped shape would
    # lower this count), and each names Lead.
    assert len(flagged) == 9
    assert all("'Lead'" in violation.message for violation in flagged)

    # Clean: building on base_query() keeps the scope (a read is never rooted at a
    # select() call), self.get(session, id) reads through the audited service, and a
    # raw select()/get() of a NON-scope-trait model is allowed.
    _write(
        app,
        "modules/leads/service.py",
        "class LeadService(TenantScopedService[Lead, LeadCreate, LeadUpdate]):\n"
        "    model = Lead\n"
        "    def search(self, session, term):\n"
        "        return session.exec(self.base_query().where(Lead.email == term)).all()\n"
        "    def all_public(self, session):\n"
        "        session.get(Public, term)\n"
        "        return session.exec(select(Public)).all()\n",
    )
    assert check_reads_use_base_query(app) == []


def test_list_routes_paginate(tmp_path: pathlib.Path) -> None:
    app = tmp_path / "app"
    # A bare list[...] response_model serializes an unbounded collection â€” must be Page[...].
    _write(
        app,
        "modules/notes/router.py",
        "@router.get('/', response_model=list[NoteRead])\n"
        "def list_notes() -> list[NoteRead]:\n    return []\n",
    )
    assert _rule_names(check_list_routes_paginate(app)) == {"list_routes_paginate"}

    # FastAPI's api_route spelling and an unparameterized collection are covered too.
    _write(
        app,
        "modules/notes/router.py",
        "@router.api_route('/', methods=['GET'], response_model=list[NoteRead])\n"
        "def list_notes() -> list[NoteRead]:\n    return []\n"
        "@router.get('/raw', response_model=list)\n"
        "def raw_list():\n    return []\n",
    )
    flagged = check_list_routes_paginate(app)
    assert _rule_names(flagged) == {"list_routes_paginate"}
    assert len(flagged) == 2

    # Imperative add_api_route is covered too (constant and non-constant paths).
    _write(
        app,
        "modules/notes/router.py",
        "router.add_api_route('/things', list_things, response_model=list[NoteRead])\n"
        "router.add_api_route(PREFIX, more, response_model=Sequence[NoteRead])\n",
    )
    flagged = check_list_routes_paginate(app)
    assert _rule_names(flagged) == {"list_routes_paginate"}
    assert len(flagged) == 2

    # Clean: Page[...] is the capped, paginated shape; a single-object DTO is fine.
    _write(
        app,
        "modules/notes/router.py",
        "@router.get('/', response_model=Page[NoteRead])\n"
        "def list_notes() -> Page[NoteRead]:\n    return Page()\n"
        "@router.get('/{x}', response_model=NoteRead)\n"
        "def get_note(x) -> NoteRead:\n    return NoteRead()\n",
    )
    assert check_list_routes_paginate(app) == []


def test_path_id_params_are_uuid_covers_both_forms_and_every_parameter_kind(
    tmp_path: pathlib.Path,
) -> None:
    """The rule follows an imperative registration and reads keyword-only params.

    Neither used to hold, and this is the one route rule with no runtime half to fall
    back on, so each omission was a silent hole: a route registered through
    add_api_route was never inspected at all, and one `*` in the signature took the
    handler out of scope while FastAPI went on serving it identically.

    Each gap is paired with a control that was caught before and after, so a
    regression reverting the fix cannot leave this test green.
    """
    app = tmp_path / "app"
    _write(
        app,
        "modules/notes/router.py",
        "@router.get('/control/{note_id}')\n"
        "def control(note_id: str) -> NoteRead:\n    return NoteRead()\n"
        "@router.get('/kwonly/{note_id}')\n"
        "def kwonly(*, note_id: str) -> NoteRead:\n    return NoteRead()\n"
        "def imperative(note_id: str) -> NoteRead:\n    return NoteRead()\n"
        "router.add_api_route('/{note_id}', imperative, methods=['GET'])\n",
    )
    flagged = check_path_id_params_are_uuid(app)
    assert _rule_names(flagged) == {"path_id_params_are_uuid"}
    assert len(flagged) == 3, f"expected all three shapes flagged, got {flagged}"

    # A handler reached by two route decorators naming the same param is reported
    # once: params are unioned per handler, not checked per registration.
    _write(
        app,
        "modules/notes/router.py",
        "@router.get('/a/{note_id}')\n"
        "@router.get('/b/{note_id}')\n"
        "def two(note_id: str) -> NoteRead:\n    return NoteRead()\n",
    )
    assert len(check_path_id_params_are_uuid(app)) == 1

    # Clean: a correctly typed param stays clean through the imperative form, so
    # following the endpoint name did not become a blanket accusation; and an
    # endpoint that is not a plain name cannot be followed and is not guessed at.
    _write(
        app,
        "modules/notes/router.py",
        "def fine(note_id: uuid.UUID) -> NoteRead:\n    return NoteRead()\n"
        "router.add_api_route('/{note_id}', fine, methods=['GET'])\n"
        "router.add_api_route('/{note_id}', make_handler(), methods=['GET'])\n",
    )
    assert check_path_id_params_are_uuid(app) == []


def test_safe_methods_are_read_only_reads_a_tuple_methods_literal(
    tmp_path: pathlib.Path,
) -> None:
    """`methods=("GET",)` is as determinable as a list, and was treated as unknown.

    A non-literal `methods=` is deliberately undeterminable, so such a route is left
    unchecked rather than guessed at. A tuple is not that case — FastAPI accepts it
    and its members are right there — so reading only ast.List sent it down the
    unknown path and a write behind that GET was never seen.
    """
    app = tmp_path / "app"
    _write(
        app,
        "modules/notes/router.py",
        "def leak(session) -> str:\n    return _service.create(session, None)\n"
        "router.add_api_route('/leak', leak, methods=('GET',))\n",
    )
    assert _rule_names(check_safe_methods_are_read_only(app)) == {
        "safe_methods_are_read_only"
    }


def test_path_id_params_are_uuid(tmp_path: pathlib.Path) -> None:
    app = tmp_path / "app"
    # A path param named like a resource id (id / *_id) that also appears in the route's
    # URL template must be typed uuid.UUID â€” a bare int / str skips boundary validation.
    _write(
        app,
        "modules/notes/router.py",
        "@router.get('/{note_id}', response_model=NoteRead)\n"
        "def get_note(note_id: int) -> NoteRead:\n    return NoteRead()\n"
        "@router.delete('/{id}')\n"
        "def delete_note(id) -> None:\n    return None\n",
    )
    flagged = check_path_id_params_are_uuid(app)
    assert _rule_names(flagged) == {"path_id_params_are_uuid"}
    assert len(flagged) == 2  # the int-typed one and the un-annotated one

    # Clean: uuid.UUID (attribute) and a bare UUID name are both accepted; a non-id
    # path param and an id-shaped *query* param (not in the URL template) are ignored.
    _write(
        app,
        "modules/notes/router.py",
        "@router.get('/{note_id}', response_model=NoteRead)\n"
        "def get_note(note_id: uuid.UUID) -> NoteRead:\n    return NoteRead()\n"
        "@router.get('/{slug}', response_model=NoteRead)\n"
        "def by_slug(slug: str, tenant_id: int) -> NoteRead:\n    return NoteRead()\n"
        "@router.put('/{note_id}', response_model=NoteRead)\n"
        "def replace(note_id: UUID) -> NoteRead:\n    return NoteRead()\n",
    )
    assert check_path_id_params_are_uuid(app) == []

    # A path id param annotated with a *subscripted* type (not a plain name/attribute)
    # is not a bare UUID annotation, so it is still refused.
    _write(
        app,
        "modules/notes/router.py",
        "@router.get('/{note_id}', response_model=NoteRead)\n"
        "def get_note(note_id: Optional[UUID]) -> NoteRead:\n    return NoteRead()\n",
    )
    assert _rule_names(check_path_id_params_are_uuid(app)) == {"path_id_params_are_uuid"}


def test_offset_queries_declare_ordering(tmp_path: pathlib.Path) -> None:
    app = tmp_path / "app"
    # A query paginated with .offset() but no .order_by() has undefined row order, so
    # pages can skip or repeat rows.
    _write(
        app,
        "modules/notes/service.py",
        "def page(session, skip):\n"
        "    return session.exec(select(Note).offset(skip).limit(20)).all()\n",
    )
    flagged = check_offset_queries_declare_ordering(app)
    assert _rule_names(flagged) == {"offset_queries_declare_ordering"}
    assert len(flagged) == 1

    # Clean: an ordered offset query is deterministic; a query without offset is fine.
    _write(
        app,
        "modules/notes/service.py",
        "def page(session, skip):\n"
        "    return session.exec(\n"
        "        select(Note).order_by(Note.created_at).offset(skip).limit(20)\n"
        "    ).all()\n"
        "def all_notes(session):\n"
        "    return session.exec(select(Note)).all()\n",
    )
    assert check_offset_queries_declare_ordering(app) == []


def test_forwarded_filters_are_declared(tmp_path: pathlib.Path) -> None:
    app = tmp_path / "app"
    # A route forwards its optional query parameters unbranched, so a typo'd key is
    # None on every request that omits that parameter: the read is never narrowed and
    # nothing says so. Two misspellings, both flagged at the key's own line.
    _write(
        app,
        "modules/notes/service.py",
        "class NoteService(BaseService):\n"
        "    filterable = (\n"
        "        FilterField('connection_id', Note.connection_id),\n"
        "        FilterField('captured_from', Note.captured_at, op='gte'),\n"
        "    )\n",
    )
    _write(
        app,
        "modules/notes/router.py",
        "def list_notes(session, connection_id=None, captured_from=None):\n"
        "    return service.list(\n"
        "        session,\n"
        "        filters={'connection_id': connection_id, 'captured_frm': captured_from},\n"
        "    )\n"
        "def other(session):\n"
        "    return service.list(session, filters={'nope': 1})\n",
    )
    flagged = check_forwarded_filters_are_declared(app)
    assert _rule_names(flagged) == {"forwarded_filters_are_declared"}
    assert len(flagged) == 2
    # The message names the near-miss, matching what resolve_filters raises at runtime.
    assert "captured_from" in flagged[0].message

    # Clean: declared keys pass, and so does anything not statically knowable — a
    # filters mapping built elsewhere, or a computed key. Guessing at those would flag
    # correct code, which is the one failure this rule must not have.
    _write(
        app,
        "modules/notes/router.py",
        "def list_notes(session, connection_id=None):\n"
        "    return service.list(session, filters={'connection_id': connection_id})\n"
        "def dynamic(session, chosen, built):\n"
        "    service.list(session, filters=built)\n"
        "    service.list(session, filters={chosen: 1})\n"
        "    service.list(session, skip=0, limit=10)\n",
    )
    assert check_forwarded_filters_are_declared(app) == []


def test_forwarded_filters_declaration_scan_is_tree_wide_and_literal(
    tmp_path: pathlib.Path,
) -> None:
    """Which service a route calls is not decidable from the AST, so the declared
    set is collected tree-wide: a name declared in *any* service satisfies *any*
    route. A misspelling matches nothing anywhere, so nothing is lost — and the
    rule can never call a correct filter undeclared by mispairing the two."""
    app = tmp_path / "app"
    _write(
        app,
        "modules/other/service.py",
        "filterable = (FilterField('owner_id', Other.owner_id),)\n",
    )
    _write(
        app,
        "modules/notes/router.py",
        "service.list(session, filters={'owner_id': owner_id})\n",
    )
    assert check_forwarded_filters_are_declared(app) == []

    # A non-literal filter name declares nothing this rule can read, so a route
    # forwarding it is reported rather than silently accepted.
    _write(app, "modules/other/service.py", "f = (FilterField(NAME, Other.owner_id),)\n")
    assert _rule_names(check_forwarded_filters_are_declared(app)) == {
        "forwarded_filters_are_declared"
    }

    # Files outside a module are not the surface this rule guards (the composition
    # root wires modules together; it declares no service filters of its own).
    _write(app, "modules/other/service.py", "f = (FilterField('owner_id', C.owner_id),)\n")
    _write(app, "main.py", "call(filters={'whatever': 1})\n")
    assert check_forwarded_filters_are_declared(app) == []


def test_forwarded_filters_match_literal_name_keyword(tmp_path: pathlib.Path) -> None:
    app = tmp_path / "app"
    _write(
        app,
        "modules/notes/service.py",
        "filterable = (core.FilterField(column=Note.parent_id, name='parent_id', op='in'),)\n"
        "service.aggregate(session, filters={'parent_id': ids})\n",
    )
    assert check_forwarded_filters_are_declared(app) == []

    # Neither a dynamic name nor a string in a different argument declares this key.
    _write(
        app,
        "modules/notes/service.py",
        "filterable = (FilterField(name=field_name, column=Note.parent_id, op='in'),)\n"
        "service.aggregate(session, filters={'in': ids})\n",
    )
    (finding,) = check_forwarded_filters_are_declared(app)
    assert "filter 'in'" in finding.message


def test_safe_methods_are_read_only(tmp_path: pathlib.Path) -> None:
    app = tmp_path / "app"
    # Any handler REACHABLE via a safe method (GET/HEAD/OPTIONS) must not call a mutating
    # BaseService method: create/update/delete on a self/*service* receiver, or the
    # _save/_remove primitives. This covers a decorator route, a mixed-method api_route
    # (the GET path still runs at the read tier), an api_route defaulting to GET, and an
    # imperative add_api_route (default GET or an explicit safe method).
    _write(
        app,
        "modules/notes/router.py",
        "@router.get('/seed')\n"
        "def seed(session):\n    return _service.create(session, payload)\n"
        "@router.get('/batch')\n"
        "def seed_batch(session):\n    return _service.create_many(session, items)\n"
        "@router.api_route('/wipe', methods=['GET', 'HEAD'])\n"
        "def wipe(session):\n    _service._remove(session, row)\n"
        "@router.api_route('/mix', methods=['GET', 'POST'])\n"
        "def mix(session):\n    return _service.update(session, x, data)\n"
        "@router.api_route('/dft')\n"
        "def dft(session):\n    return self.update(session, x, data)\n"
        "def imp(session):\n    return _service.create(session, payload)\n"
        "def impd(session):\n    _service._remove(session, row)\n"
        "router.add_api_route('/imp', imp, methods=['GET'])\n"
        "router.add_api_route('/impd', impd)\n",
    )
    flagged = check_safe_methods_are_read_only(app)
    assert _rule_names(flagged) == {"safe_methods_are_read_only"}
    assert len(flagged) == 7

    # Clean: a safe-method handler that only reads; a mutation behind a write-tier route
    # (POST/DELETE, decorator or imperative); a non-literal api_route methods= (the set
    # cannot be resolved, so it is left unchecked); and a non-route decorator (a name
    # call @cached(), an attribute @app.on_event(...)). An unrelated .update() on a
    # non-service receiver (a dict / header map) is never a mutation.
    _write(
        app,
        "modules/notes/router.py",
        "@router.get('/{x}', response_model=NoteRead)\n"
        "def get_note(x, session):\n"
        "    headers.update({'x': '1'})\n"
        "    return _service.get(session, x)\n"
        "@router.post('/', response_model=NoteRead)\n"
        "def create_note(session):\n    return _service.create(session, payload)\n"
        "@router.delete('/{x}')\n"
        "def delete_note(x, session):\n    _service.delete(session, x)\n"
        "@router.api_route('/dyn', methods=DYN)\n"
        "def dyn(session):\n    return _service.update(session, x, data)\n"
        "@cached()\n"
        "def helper(session):\n    _service.update(session, x, data)\n"
        "@app.on_event('startup')\n"
        "def boot(session):\n    _service.create(session, payload)\n"
        "def wr(session):\n    return _service.create(session, payload)\n"
        "router.add_api_route('/wr', wr, methods=['POST'])\n",
    )
    assert check_safe_methods_are_read_only(app) == []


def test_safe_methods_are_read_only_covers_head_and_options(tmp_path: pathlib.Path) -> None:
    """@router.head / @router.options are safe methods too, decorated directly.

    _ROUTE_DECORATOR_ATTRS (the shared iterator's decorator set) excluded head/options
    until this rule migrated onto it -- every other consumer filters to a narrower verb
    set that already excludes both, so widening it only ever adds surface here.
    """
    app = tmp_path / "app"
    _write(
        app,
        "modules/notes/router.py",
        "@router.head('/probe')\n"
        "def probe(session):\n    return _service.create(session, payload)\n"
        "@router.options('/allowed')\n"
        "def allowed(session):\n    _service._remove(session, row)\n",
    )
    flagged = check_safe_methods_are_read_only(app)
    assert _rule_names(flagged) == {"safe_methods_are_read_only"}
    assert len(flagged) == 2

    # Clean: a HEAD/OPTIONS handler that only reads.
    _write(
        app,
        "modules/notes/router.py",
        "@router.head('/probe')\n"
        "def probe(session):\n    return _service.get(session, x)\n",
    )
    assert check_safe_methods_are_read_only(app) == []


def test_no_raw_connection_access(tmp_path: pathlib.Path) -> None:
    app = tmp_path / "app"
    # Reaching the raw connection/engine behind the session escapes the write guard;
    # a get_bind().connect() escape is caught at the get_bind() call.
    _write(
        app,
        "modules/notes/service.py",
        "def leak(session):\n"
        "    session.connection().execute(stmt)\n"
        "    return session.get_bind().connect()\n",
    )
    flagged = check_no_raw_connection_access(app)
    assert _rule_names(flagged) == {"no_raw_connection_access"}
    assert len(flagged) == 2  # connection() and get_bind() â€” once each, no duplicate

    # Clean: a normal read needs no raw connection/engine, and an unrelated .connect()
    # on a domain object (websocket / cache / search client) is deliberately not flagged.
    _write(
        app,
        "modules/notes/service.py",
        "def ok(session, websocket_manager, client):\n"
        "    websocket_manager.connect(client)\n"
        "    return session.exec(select(Note)).all()\n",
    )
    assert check_no_raw_connection_access(app) == []


def test_tables_have_migrations(tmp_path: pathlib.Path) -> None:
    app = tmp_path / "app"
    # A module that declares a table model but ships no migrations/versions/ revision
    # would deploy with the table missing (the boot guard checks only declared trees).
    _write(
        app,
        "modules/widgets/models.py",
        "class Widget(BaseTable, table=True):\n    name: str = Field(max_length=50)\n",
    )
    flagged = check_tables_have_migrations(app)
    assert _rule_names(flagged) == {"tables_have_migrations"}
    assert len(flagged) == 1 and "widgets" in flagged[0].message

    # Clean once a revision is committed under the module's migrations/versions/, and a
    # module with no table model needs none.
    _write(
        app,
        "modules/widgets/migrations/versions/0001_init.py",
        "revision = '0001'\ndown_revision = None\n",
    )
    _write(app, "modules/pages/router.py", "router = APIRouter()\n")
    assert check_tables_have_migrations(app) == []


@pytest.mark.parametrize(
    ("name", "migrated"),
    [("_0001_init.py", True), ("__init__.py", False), (".#0001_init.py", False)],
)
def test_tables_have_migrations_counts_the_files_alembic_runs(
    tmp_path: pathlib.Path, name: str, migrated: bool
) -> None:
    # Alembic loads every versions/*.py but __init__.py and an editor's .# lock file.
    app = tmp_path / "app"
    _write(
        app,
        "modules/widgets/models.py",
        "class Widget(BaseTable, table=True):\n    name: str = Field(max_length=50)\n",
    )
    _write(app, f"modules/widgets/migrations/versions/{name}", "revision = '0001'\n")
    assert (check_tables_have_migrations(app) == []) is migrated


def test_no_destructive_migrations(tmp_path: pathlib.Path) -> None:
    app = tmp_path / "app"
    destructive_sources = (
        "op.drop_table('notes')",
        "op.drop_column('notes', 'legacy')",
        "op.alter_column('notes', 'title', type_=sa.Text())",
        # Receiver-agnostic: a batch block or an aliased handle is the same drop (G4).
        "batch_op.drop_column('notes', 'legacy')",
        "ops.drop_table('notes')",
        # Destructive SQL smuggled through execute() is the same risk (G4).
        "op.execute('DROP TABLE notes')",
        "op.execute(f'DELETE FROM notes WHERE tenant={tenant}')",
        "conn.execute('ALTER TABLE notes DROP COLUMN legacy')",
        "op.execute('TRUNCATE notes')",
    )
    for source in destructive_sources:
        _write(app, "modules/notes/migrations/versions/0001_change.py", f"def upgrade():\n    {source}\n")
        assert _rule_names(check_no_destructive_migrations(app)) == {"no_destructive_migrations"}, source

    # Non-destructive operations, and an alter_column that only relaxes, are clean. The
    # full test set of destructive steps and their look-alikes is
    # test_destructive_migrations.py.
    _write(
        app,
        "modules/notes/migrations/versions/0001_change.py",
        "def upgrade():\n    helper()\n    op.add_column('notes', column)\n    op.alter_column('notes', 'title', nullable=True)\n",
    )
    assert check_no_destructive_migrations(app) == []

    # execute() of non-destructive DDL, or of a statement the rule cannot resolve
    # statically (a variable), stays clean â€” triggers/indexes destroy no row data.
    _write(
        app,
        "modules/notes/migrations/versions/0001_change.py",
        "def upgrade():\n    op.execute('CREATE TRIGGER trg AFTER INSERT ON notes BEGIN SELECT 1; END')\n"
        "    op.execute(statement)\n",
    )
    assert check_no_destructive_migrations(app) == []

    # A reason-bearing standard marker on the operation's line (or immediately
    # above) permits a reviewed destructive migration â€” the same governed escape
    # hatch as every other rule, counted by the budget ratchet.
    _write(
        app,
        "modules/notes/migrations/versions/0001_change.py",
        "def upgrade():\n"
        "    # arch-allow-no-destructive-migrations: removing obsolete beta table\n"
        "    op.drop_table('notes_beta')\n",
    )
    assert check_app(app) == []

    # The pre-0.6.0 file-level waiver is gone: a bespoke file-wide marker no longer
    # blankets every destructive operation in the revision.
    _write(
        app,
        "modules/notes/migrations/versions/0001_change.py",
        "# terp-allow-destructive-migration: removing obsolete beta table\n"
        "def upgrade():\n    op.drop_table('notes_beta')\n",
    )
    assert _rule_names(check_no_destructive_migrations(app)) == {"no_destructive_migrations"}

    # A marker without a reason is not enough.
    _write(
        app,
        "modules/notes/migrations/versions/0001_change.py",
        "def upgrade():\n"
        "    # arch-allow-no-destructive-migrations:\n"
        "    op.drop_column('notes', 'legacy')\n",
    )
    assert _rule_names(check_app(app)) == {"ungoverned_escape_hatch"}

    # Downgrade teardown and non-revision files are ignored.
    _write(app, "modules/notes/migrations/env.py", "def upgrade():\n    op.drop_table('notes')\n")
    _write(
        app,
        "modules/notes/migrations/versions/0001_change.py",
        "def upgrade():\n    op.add_column('notes', column)\ndef downgrade():\n    op.drop_table('notes')\n",
    )
    assert check_no_destructive_migrations(app) == []


def test_expand_revisions_only_expand(tmp_path: pathlib.Path) -> None:
    """The registry's own case; the expand list itself is pinned in test_expand_revisions_rule."""
    app = tmp_path / "app"
    revision = "modules/notes/migrations/versions/0001_change.py"
    _write(app, revision, "expand_only = True\ndef upgrade():\n    op.drop_column('notes', 'x')\n")
    assert _rule_names(check_expand_revisions_only_expand(app)) == {"expand_revisions_only_expand"}
    # Through the harness as well, and with no marker that could excuse it.
    _write(
        app,
        revision,
        "expand_only = True\ndef upgrade():\n"
        "    # arch-allow-expand-revisions-only-expand: reviewed\n"
        "    op.drop_column('notes', 'x')\n",
    )
    assert "expand_revisions_only_expand" in _rule_names(check_app(app))
    _write(app, revision, "expand_only = False\ndef upgrade():\n    op.drop_column('notes', 'x')\n")
    assert check_expand_revisions_only_expand(app) == []


def test_not_null_columns_are_backfilled(tmp_path: pathlib.Path) -> None:
    app = tmp_path / "app"
    revision = "modules/notes/migrations/versions/0001_change.py"

    # The shape autogenerate emits for a new non-nullable field: it succeeds on an
    # empty database and fails on the first one holding rows.
    unbackfilled = (
        "def upgrade():\n    op.add_column('notes', sa.Column('rank', sa.Integer(), nullable=False))\n",
        # The batch spelling is the same statement; the receiver does not matter.
        "def upgrade():\n"
        "    with op.batch_alter_table('notes') as batch_op:\n"
        "        batch_op.add_column(sa.Column('rank', sa.Integer(), nullable=False))\n",
        # A table the revision does not create is read as one that may hold rows, and so
        # is a table whose name is not a literal at all.
        "def upgrade():\n    op.add_column(table_name, sa.Column('rank', sa.Integer(), nullable=False))\n",
        # `column=` and `table_name=` are legal spellings of the same statement. A rule a
        # keyword could switch off would be a safety net defeated by whitespace.
        "def upgrade():\n    op.add_column('notes', column=sa.Column('rank', sa.Integer(), nullable=False))\n",
        "def upgrade():\n"
        "    op.add_column(table_name='notes', column=sa.Column('rank', sa.Integer(), nullable=False))\n",
        "def upgrade():\n"
        "    with op.batch_alter_table(table_name='notes') as batch_op:\n"
        "        batch_op.add_column(column=sa.Column('rank', sa.Integer(), nullable=False))\n",
    )
    for source in unbackfilled:
        _write(app, revision, source)
        found = check_not_null_columns_are_backfilled(app)
        assert _rule_names(found) == {"not_null_columns_are_backfilled"}, source
        # One operation is one violation: a set of rule names would hide a double report.
        assert len(found) == 1, source

    # A server_default back-fills the existing rows as the column is added.
    _write(
        app,
        revision,
        "def upgrade():\n"
        "    op.add_column('notes', sa.Column('rank', sa.Integer(), nullable=False, server_default='0'))\n",
    )
    assert check_not_null_columns_are_backfilled(app) == []

    # A nullable column has nothing to back-fill, whether it says so or takes the default.
    for nullable in ("nullable=True", ""):
        _write(
            app,
            revision,
            f"def upgrade():\n    op.add_column('notes', sa.Column('rank', sa.Integer(), {nullable}))\n",
        )
        assert check_not_null_columns_are_backfilled(app) == [], nullable

    # The keyword spelling stays exempt where the positional one is: a server_default
    # back-fills, and a table created here holds no rows.
    _write(
        app,
        revision,
        "def upgrade():\n"
        "    op.add_column(table_name='notes', column=sa.Column('rank', sa.Integer(), "
        "nullable=False, server_default='0'))\n",
    )
    assert check_not_null_columns_are_backfilled(app) == []
    _write(
        app,
        revision,
        "def upgrade():\n"
        "    op.create_table('drafts', sa.Column('id', sa.Integer()))\n"
        "    op.add_column(table_name='drafts', column=sa.Column('rank', sa.Integer(), nullable=False))\n",
    )
    assert check_not_null_columns_are_backfilled(app) == []

    # A table this same upgrade() creates cannot hold a row yet, in either spelling.
    _write(
        app,
        revision,
        "def upgrade():\n"
        "    op.create_table('drafts', sa.Column('id', sa.Integer()))\n"
        "    op.add_column('drafts', sa.Column('rank', sa.Integer(), nullable=False))\n",
    )
    assert check_not_null_columns_are_backfilled(app) == []
    _write(
        app,
        revision,
        "def upgrade():\n"
        "    op.create_table('drafts', sa.Column('id', sa.Integer()))\n"
        "    with op.batch_alter_table('drafts') as batch_op:\n"
        "        batch_op.add_column(sa.Column('rank', sa.Integer(), nullable=False))\n",
    )
    assert check_not_null_columns_are_backfilled(app) == []

    # create_table is out of scope entirely: its NOT NULL columns meet no rows. So is a
    # column object built elsewhere, which carries no keywords to read here.
    _write(
        app,
        revision,
        "def upgrade():\n"
        "    op.create_table('notes', sa.Column('rank', sa.Integer(), nullable=False))\n"
        "    op.add_column('notes', column)\n",
    )
    assert check_not_null_columns_are_backfilled(app) == []

    # Only upgrade() is read; a downgrade re-adding a dropped column is not this risk.
    _write(
        app,
        revision,
        "def upgrade():\n    pass\n"
        "def downgrade():\n    op.add_column('notes', sa.Column('rank', sa.Integer(), nullable=False))\n",
    )
    assert check_not_null_columns_are_backfilled(app) == []

    # The standard governed escape hatch covers the reviewed case (an empty table).
    _write(
        app,
        revision,
        "def upgrade():\n"
        "    # arch-allow-not-null-columns-are-backfilled: table is seeded by this release\n"
        "    op.add_column('notes', sa.Column('rank', sa.Integer(), nullable=False))\n",
    )
    assert check_app(app) == []

    # A marker without a reason is not enough.
    _write(
        app,
        revision,
        "def upgrade():\n"
        "    # arch-allow-not-null-columns-are-backfilled:\n"
        "    op.add_column('notes', sa.Column('rank', sa.Integer(), nullable=False))\n",
    )
    assert _rule_names(check_app(app)) == {"ungoverned_escape_hatch"}

    # Non-revision files under migrations/ are not revisions.
    _write(app, "modules/notes/migrations/env.py", "def upgrade():\n    op.add_column('notes', sa.Column('r', sa.Integer(), nullable=False))\n")
    _write(app, revision, "def upgrade():\n    pass\n")
    assert check_not_null_columns_are_backfilled(app) == []


def test_alembic_downgrades_not_empty(tmp_path: pathlib.Path) -> None:
    app = tmp_path / "app"
    # An empty downgrade() makes a revision irreversible â€” a lone pass, an ellipsis, or
    # only a docstring all leave a rollback with nothing to run.
    empty_bodies = (
        "def downgrade():\n    pass\n",
        "def downgrade():\n    ...\n",
        "def downgrade():\n    '''revert.'''\n",
    )
    for body in empty_bodies:
        _write(
            app,
            "modules/notes/migrations/versions/0001_change.py",
            "def upgrade():\n    op.add_column('notes', column)\n" + body,
        )
        assert _rule_names(check_alembic_downgrades_not_empty(app)) == {
            "alembic_downgrades_not_empty"
        }, body

    # Clean: a downgrade that reverses the change, or a documented intentional no-op
    # (a '#' comment explaining why the step is irreversible).
    _write(
        app,
        "modules/notes/migrations/versions/0001_change.py",
        "def upgrade():\n    op.add_column('notes', column)\n"
        "def downgrade():\n    op.drop_column('notes', 'title')\n",
    )
    assert check_alembic_downgrades_not_empty(app) == []
    _write(
        app,
        "modules/notes/migrations/versions/0002_backfill.py",
        "def upgrade():\n    backfill()\n"
        "def downgrade():\n    # irreversible data backfill; nothing to undo\n    pass\n",
    )
    assert check_alembic_downgrades_not_empty(app) == []


def test_migration_history_is_intact(tmp_path: pathlib.Path) -> None:
    app = tmp_path / "app"
    versions = "modules/notes/migrations/versions"
    _write(app, f"{versions}/0001_base.py", "revision = 'aaa'\ndown_revision = None\n")
    _write(app, f"{versions}/0002_next.py", "revision = 'bbb'\ndown_revision = 'aaa'\n")
    assert check_migration_history_is_intact(app) == []

    # The parent was deleted or renamed: every database that applied it is stranded.
    _write(app, f"{versions}/0002_next.py", "revision = 'bbb'\ndown_revision = 'gone'\n")
    assert _rule_names(check_migration_history_is_intact(app)) == {
        "migration_history_is_intact"
    }

    # A second baseline is the same wound from the other side: two first revisions
    # means the chain was rewritten rather than extended.
    _write(app, f"{versions}/0002_next.py", "revision = 'bbb'\ndown_revision = None\n")
    assert len(check_migration_history_is_intact(app)) == 2

    # A cycle can name only revisions that exist and still have no usable baseline.
    _write(app, f"{versions}/0001_base.py", "revision = 'aaa'\ndown_revision = 'bbb'\n")
    _write(app, f"{versions}/0002_next.py", "revision = 'bbb'\ndown_revision = 'aaa'\n")
    violations = check_migration_history_is_intact(app)
    assert len(violations) == 1
    assert "no first revision" in violations[0].message

    # One valid root does not make a disconnected cycle part of that history.
    _write(app, f"{versions}/0001_base.py", "revision = 'aaa'\ndown_revision = None\n")
    _write(app, f"{versions}/0002_next.py", "revision = 'bbb'\ndown_revision = 'ccc'\n")
    _write(app, f"{versions}/0003_cycle.py", "revision = 'ccc'\ndown_revision = 'bbb'\n")
    assert len(check_migration_history_is_intact(app)) == 2

    # A merge revision names several parents; all of them must resolve.
    _write(app, f"{versions}/0002_next.py", "revision = 'bbb'\ndown_revision = 'aaa'\n")
    _write(app, f"{versions}/0003_merge.py", "revision = 'ccc'\ndown_revision = ('aaa', 'bbb')\n")
    assert check_migration_history_is_intact(app) == []
    _write(app, f"{versions}/0003_merge.py", "revision = 'ccc'\ndown_revision = ('aaa', 'gone')\n")
    assert _rule_names(check_migration_history_is_intact(app)) == {
        "migration_history_is_intact"
    }

    # Separate packages keep separate histories, each with its own first revision.
    _write(app, f"{versions}/0003_merge.py", "revision = 'ccc'\ndown_revision = 'bbb'\n")
    _write(
        app,
        "modules/tags/migrations/versions/0001_base.py",
        "revision = 'zzz'\ndown_revision = None\n",
    )
    assert check_migration_history_is_intact(app) == []


def test_session_imported_from_sqlmodel(tmp_path: pathlib.Path) -> None:
    app = tmp_path / "app"
    # Importing the ORM Session from SQLAlchemy forks the app onto a second session type.
    _write(app, "modules/notes/service.py", "from sqlalchemy.orm import Session\n")
    assert _rule_names(check_session_imported_from_sqlmodel(app)) == {
        "session_imported_from_sqlmodel"
    }
    _write(app, "modules/notes/service.py", "from sqlalchemy import Session, select\n")
    assert _rule_names(check_session_imported_from_sqlmodel(app)) == {
        "session_imported_from_sqlmodel"
    }
    # A deeper sqlalchemy.* path to the same class must not slip through.
    _write(app, "modules/notes/service.py", "from sqlalchemy.orm.session import Session\n")
    assert _rule_names(check_session_imported_from_sqlmodel(app)) == {
        "session_imported_from_sqlmodel"
    }
    # Clean: the canonical SQLModel session, and an unrelated sqlalchemy import.
    _write(app, "modules/notes/service.py", "from sqlmodel import Session\nfrom sqlalchemy import select\n")
    assert check_session_imported_from_sqlmodel(app) == []


def test_mutations_require_write_role(tmp_path: pathlib.Path) -> None:
    app = tmp_path / "app"
    _write(app, "modules/notes/router.py", "@router.post('/')\ndef create(): ...\n")
    # A write surface whose Policy collapses the write tier to the read floor is inverted.
    _write(
        app,
        "modules/notes/module.py",
        "module = ModuleSpec(name='notes', policy=Policy(write=Roles.VIEWER))\n",
    )
    assert _rule_names(check_mutations_require_write_role(app)) == {"mutations_require_write_role"}

    # write_role= is the same collapse by another spelling.
    _write(
        app,
        "modules/notes/module.py",
        "module = ModuleSpec(name='notes', policy=Policy(write_role=Roles.VIEWER))\n",
    )
    assert _rule_names(check_mutations_require_write_role(app)) == {"mutations_require_write_role"}

    # Policy.tiers(write=VIEWER) is the same collapse through the tier sugar.
    _write(
        app,
        "modules/notes/module.py",
        "module = ModuleSpec(name='notes', policy=Policy.tiers(read=Roles.VIEWER, write=Roles.VIEWER))\n",
    )
    assert _rule_names(check_mutations_require_write_role(app)) == {"mutations_require_write_role"}

    # Default-ladder INVERSION: write (EDITOR) ranks below read (ADMIN) -- a reader needs
    # MORE than a writer. Statically resolvable, so the build rule catches it now.
    _write(
        app,
        "modules/notes/module.py",
        "module = ModuleSpec(name='notes', policy=Policy(read=Roles.ADMIN, write=Roles.EDITOR))\n",
    )
    assert _rule_names(check_mutations_require_write_role(app)) == {"mutations_require_write_role"}

    # Same inversion when write is OMITTED (defaults to EDITOR) under a raised read tier.
    _write(
        app,
        "modules/notes/module.py",
        "module = ModuleSpec(name='notes', policy=Policy(read=Roles.ADMIN))\n",
    )
    assert _rule_names(check_mutations_require_write_role(app)) == {"mutations_require_write_role"}

    # A PUBLIC module is governed by public_modules_are_read_only, not this rule.
    _write(
        app,
        "modules/notes/module.py",
        "module = ModuleSpec(name='notes', policy=Policy.public(reason='public form'))\n",
    )
    assert check_mutations_require_write_role(app) == []

    # A CUSTOM role ladder's ranks are not statically knowable, so equality is left to the
    # boot check (create_app); the build rule does not guess and stays silent.
    _write(
        app,
        "modules/notes/module.py",
        "module = ModuleSpec(name='notes', policy=Policy(read=GUEST, write=GUEST))\n",
    )
    assert check_mutations_require_write_role(app) == []

    # A read-only module (no mutating route) is not a write surface, so a weak write tier
    # on it is not this rule's concern.
    _write(app, "modules/notes/router.py", "@router.get('/')\ndef show(): ...\n")
    _write(
        app,
        "modules/notes/module.py",
        "module = ModuleSpec(name='notes', policy=Policy(write=Roles.VIEWER))\n",
    )
    assert check_mutations_require_write_role(app) == []

    # An unrelated weak Policy NOT bound to the ModuleSpec is not the module's posture.
    _write(app, "modules/notes/router.py", "@router.post('/')\ndef create(): ...\n")
    _write(
        app,
        "modules/notes/module.py",
        "_unused = Policy(write=Roles.VIEWER)\n"
        "module = ModuleSpec(name='notes', policy=Policy.default())\n",
    )
    assert check_mutations_require_write_role(app) == []

    # Clean: the secure default (EDITOR write). A read-only module may sit at VIEWER â€”
    # even one registered imperatively (add_api_route with a non-mutating methods=).
    _write(app, "modules/notes/module.py", "module = ModuleSpec(name='notes', policy=Policy.default())\n")
    assert check_mutations_require_write_role(app) == []
    _write(app, "modules/reports/router.py", "router.add_api_route('/r', h, methods=['GET'])\n")
    _write(
        app,
        "modules/reports/module.py",
        "module = ModuleSpec(name='reports', policy=Policy(write=Roles.VIEWER))\n",
    )
    assert check_mutations_require_write_role(app) == []

    # Imperative add_api_route(methods=['POST']) is a write surface on its own.
    _write(app, "modules/bulk/router.py", "router.add_api_route('/x', handler, methods=['POST'])\n")
    _write(
        app,
        "modules/bulk/module.py",
        "module = ModuleSpec(name='bulk', policy=Policy(write=Roles.VIEWER))\n",
    )
    assert _rule_names(check_mutations_require_write_role(app)) == {"mutations_require_write_role"}

    # The generic decorator form (@router.api_route(methods=['PUT'])) counts too.
    _write(app, "modules/bulk/router.py", "@router.api_route('/y', methods=['PUT'])\ndef edit(): ...\n")
    assert _rule_names(check_mutations_require_write_role(app)) == {"mutations_require_write_role"}


def test_public_modules_are_read_only(tmp_path: pathlib.Path) -> None:
    app = tmp_path / "app"
    _write(app, "modules/contact/router.py", "@router.post('/')\ndef submit(): ...\n")
    # A public module that exposes a write is an unauthenticated write -- flagged.
    _write(
        app,
        "modules/contact/module.py",
        "module = ModuleSpec(name='contact', policy=Policy.public(reason='public form'))\n",
    )
    assert _rule_names(check_public_modules_are_read_only(app)) == {"public_modules_are_read_only"}

    # A public module with only reads is fine (a public read API).
    _write(app, "modules/contact/router.py", "@router.get('/')\ndef show(): ...\n")
    assert check_public_modules_are_read_only(app) == []

    # A non-public mutating module is governed by mutations_require_write_role, not here.
    _write(app, "modules/contact/router.py", "@router.post('/')\ndef submit(): ...\n")
    _write(
        app,
        "modules/contact/module.py",
        "module = ModuleSpec(name='contact', policy=Policy.default())\n",
    )
    assert check_public_modules_are_read_only(app) == []


def test_schemas_exclude_sensitive_fields(tmp_path: pathlib.Path) -> None:
    app = tmp_path / "app"
    # A Read DTO that mirrors a credential leaks it out of the boundary.
    _write(
        app,
        "modules/users/schemas.py",
        "class UserRead(BaseSchema):\n    id: uuid.UUID\n    hashed_password: str\n",
    )
    assert _rule_names(check_schemas_exclude_sensitive_fields(app)) == {
        "schemas_exclude_sensitive_fields"
    }

    # An input DTO reused as a response_model is no longer exempt â€” it leaks too.
    _write(
        app,
        "modules/users/router.py",
        "@router.post('/', response_model=UserCreate)\ndef make(): ...\n",
    )
    _write(
        app,
        "modules/users/schemas.py",
        "class UserCreate(BaseSchema):\n    password: str = Field(max_length=128)\n",
    )
    assert _rule_names(check_schemas_exclude_sensitive_fields(app)) == {
        "schemas_exclude_sensitive_fields"
    }

    # Broadened detection (ADR fix): credential spellings the old `.*secret$` regex
    # missed -- secret_key / private_key / salt / passphrase -- are caught as
    # underscore-delimited words.
    _write(app, "modules/users/router.py", "@router.get('/', response_model=UserRead)\ndef get(): ...\n")
    _write(
        app,
        "modules/users/schemas.py",
        "class UserRead(BaseSchema):\n    id: uuid.UUID\n    secret_key: str\n",
    )
    assert _rule_names(check_schemas_exclude_sensitive_fields(app)) == {
        "schemas_exclude_sensitive_fields"
    }

    # Clean: input bodies may take a password, a table may store the hash, a non-DTO
    # helper is not policed, and a Read DTO without secrets is fine (token_version /
    # version are counters and a benign `*_key` like sort_key is not a credential).
    # Drop the router so UserCreate is only ever a body.
    _write(app, "modules/users/router.py", "@router.get('/', response_model=UserRead)\ndef get(): ...\n")
    _write(
        app,
        "modules/users/schemas.py",
        "class UserCreate(BaseSchema):\n    password: str = Field(max_length=128)\n"
        "class UserRead(BaseSchema):\n    id: uuid.UUID\n    token_version: int\n"
        "    version: int\n    sort_key: str\n"
        "class _OAuthClient:\n    client_secret: str\n",
    )
    _write(
        app,
        "modules/users/models.py",
        "class User(BaseTable, table=True):\n    hashed_password: str\n",
    )
    assert check_schemas_exclude_sensitive_fields(app) == []


def _wired_module(app: pathlib.Path, name: str) -> None:
    """The minimum that makes a directory a module this rule has an opinion about."""
    _write(app, f"modules/{name}/module.py", f"module = ModuleSpec(name={name!r})\n")
    _write(app, f"modules/{name}/router.py", "router = APIRouter()\n")


def test_modules_ship_tests(tmp_path: pathlib.Path) -> None:
    """The headline case: a wired module with no tests anywhere is flagged.

    Named for the rule because the harness's own drift guard pairs each registered
    rule with a test of exactly that name; the cases below carry the boundaries.
    """
    app = tmp_path / "app"
    _wired_module(app, "notes")

    violations = check_modules_ship_tests(app)

    assert {v.rule for v in violations} == {"modules_ship_tests"}
    assert len(violations) == 1
    assert "notes" in violations[0].message


def test_modules_ship_tests_accepts_the_scaffolded_package(tmp_path: pathlib.Path) -> None:
    """`tests/<module>/` beside the app package — the canonical shape."""
    app = tmp_path / "app"
    _wired_module(app, "notes")
    (tmp_path / "tests" / "notes").mkdir(parents=True)
    (tmp_path / "tests" / "notes" / "test_notes_api.py").write_text("", encoding="utf-8")

    assert check_modules_ship_tests(app) == []


def test_modules_ship_tests_accepts_a_flat_per_module_file(tmp_path: pathlib.Path) -> None:
    """The layout the reference application already uses, recognised rather than taught.

    Refusing it would fail an application whose modules *are* tested, whose only escape
    would be a marker reading "this module has no tests" — a gate satisfiable only by a
    false statement (ADR 0119).
    """
    app = tmp_path / "app"
    _wired_module(app, "notes")
    (tmp_path / "tests").mkdir(parents=True)
    (tmp_path / "tests" / "test_notes_api.py").write_text("", encoding="utf-8")

    assert check_modules_ship_tests(app) == []


def test_modules_ship_tests_accepts_a_bare_flat_file(tmp_path: pathlib.Path) -> None:
    """`tests/test_<module>.py` with no suffix — the boundary of the flat form."""
    app = tmp_path / "app"
    _wired_module(app, "notes")
    (tmp_path / "tests").mkdir(parents=True)
    (tmp_path / "tests" / "test_notes.py").write_text("", encoding="utf-8")

    assert check_modules_ship_tests(app) == []


def test_modules_ship_tests_does_not_credit_another_modules_tests(
    tmp_path: pathlib.Path,
) -> None:
    """A prefix match without the separator would let one module answer for another.

    Module `note` is not tested by `test_notes_api.py`, which belongs to `notes`. A
    bare `test_<module>*` glob credits it anyway, and the module ships untested with a
    green gate — the exact failure this rule exists to stop, reintroduced by the check.
    """
    app = tmp_path / "app"
    _wired_module(app, "note")
    (tmp_path / "tests").mkdir(parents=True)
    (tmp_path / "tests" / "test_notes_api.py").write_text("", encoding="utf-8")

    violations = check_modules_ship_tests(app)

    assert [v.rule for v in violations] == ["modules_ship_tests"]


def test_modules_ship_tests_accepts_tests_inside_the_scanned_root(
    tmp_path: pathlib.Path,
) -> None:
    """The in-root fallback the Standard's corpus needs.

    A corpus case copies one tree into the scanned root and cannot create a true
    sibling of it, so `app/tests/` counts too — the same accommodation
    `_coverage_is_strict` makes for the control plane.
    """
    app = tmp_path / "app"
    _wired_module(app, "notes")
    (app / "tests" / "notes").mkdir(parents=True)
    (app / "tests" / "notes" / "test_api.py").write_text("", encoding="utf-8")

    assert check_modules_ship_tests(app) == []


def test_modules_ship_tests_needs_an_actual_test_file(tmp_path: pathlib.Path) -> None:
    """An empty `tests/<module>/` directory is not a test.

    Creating the directory is the cheapest possible way to satisfy a rule that only
    looked for it, so the rule looks inside.
    """
    app = tmp_path / "app"
    _wired_module(app, "notes")
    (tmp_path / "tests" / "notes").mkdir(parents=True)
    (tmp_path / "tests" / "notes" / "helpers.py").write_text("", encoding="utf-8")

    assert [v.rule for v in check_modules_ship_tests(app)] == ["modules_ship_tests"]


def test_modules_ship_tests_finds_a_test_nested_in_the_package(
    tmp_path: pathlib.Path,
) -> None:
    """A module's tests may be organised into subdirectories."""
    app = tmp_path / "app"
    _wired_module(app, "notes")
    (tmp_path / "tests" / "notes" / "api").mkdir(parents=True)
    (tmp_path / "tests" / "notes" / "api" / "test_list.py").write_text("", encoding="utf-8")

    assert check_modules_ship_tests(app) == []


def test_modules_ship_tests_leaves_an_unwired_directory_alone(
    tmp_path: pathlib.Path,
) -> None:
    """No manifest and no router is not a module — the same signal the shape rule uses.

    A shared-helper directory under `modules/` owes no tests of its own; requiring them
    would push apps to hide helpers elsewhere rather than to test anything.
    """
    app = tmp_path / "app"
    _write(app, "modules/shared/helpers.py", "# not a module\n")

    assert check_modules_ship_tests(app) == []


def test_modules_ship_tests_is_silent_without_a_modules_directory(
    tmp_path: pathlib.Path,
) -> None:
    """A blank app (no modules yet) has nothing to answer for."""
    app = tmp_path / "app"
    _write(app, "main.py", "# blank layout\n")

    assert check_modules_ship_tests(app) == []


def test_modules_ship_tests_reports_each_untested_module(tmp_path: pathlib.Path) -> None:
    """Two untested modules produce two findings, and a tested sibling produces none."""
    app = tmp_path / "app"
    for name in ("notes", "projects", "tasks"):
        _wired_module(app, name)
    (tmp_path / "tests" / "tasks").mkdir(parents=True)
    (tmp_path / "tests" / "tasks" / "test_tasks_api.py").write_text("", encoding="utf-8")

    violations = check_modules_ship_tests(app)

    assert sorted(v.path for v in violations) == [
        f"{app.name}/modules/notes",
        f"{app.name}/modules/projects",
    ]


def test_canonical_module_shape(tmp_path: pathlib.Path) -> None:
    app = tmp_path / "app"
    # A module (declares a module.py) with only a router is incomplete; names the gaps.
    _write(app, "modules/notes/module.py", "module = ModuleSpec(name='notes', policy=Policy.default())\n")
    _write(app, "modules/notes/router.py", "router = APIRouter()\n")
    notes = [v for v in check_canonical_module_shape(app) if "/notes" in v.path]
    assert {v.rule for v in notes} == {"canonical_module_shape"}
    assert any("'models.py'" in v.message for v in notes)

    # A dir that looks like a module (carries canonical files) but has NO module.py manifest
    # is flagged for the missing manifest â€” otherwise it is invisible to this rule AND to
    # modules_declare_policy, so it could ship a router with no declared Policy unnoticed.
    _write(app, "modules/orphan/service.py", "# logic\n")
    _write(app, "modules/orphan/router.py", "router = APIRouter()\n")
    orphan = [v for v in check_canonical_module_shape(app) if "/orphan" in v.path]
    assert any("'module.py'" in v.message for v in orphan)

    # A dir with NO canonical file (a shared-asset / helper dir) is left alone.
    _write(app, "modules/_assets/logo.py", "# not a module\n")
    assert all("_assets" not in v.path for v in check_canonical_module_shape(app))

    # Clean: a dir carrying all five canonical slots passes.
    for name in ("models", "schemas", "service", "router", "module"):
        _write(app, f"modules/full/{name}.py", "# present\n")
    assert [v for v in check_canonical_module_shape(app) if "/full" in v.path] == []


# --------------------------------------------------------------------------- #
# harness self-completeness (meta): the suite cannot silently become incomplete
# --------------------------------------------------------------------------- #
# Orchestrators / standalone checks that are intentionally NOT in _ALL_RULES.
_NON_SCANNER_CHECKS = {"check_app", "check_escape_hatch_budget"}


def test_harness_registers_and_tests_every_rule() -> None:
    """Every scanner rule is wired into ``_ALL_RULES`` and has a matching test.

    This is the drift/incompleteness guard for the harness itself: adding a
    ``check_*`` rule but forgetting to register it in ``check_app`` (so it never
    runs) â€” or forgetting to test it â€” fails this meta-test.
    """
    import terp.arch.rules as rules_module

    scanner_checks = {
        name
        for name in dir(rules_module)
        if name.startswith("check_") and name not in _NON_SCANNER_CHECKS
    }
    registered = {rule.__name__ for rule in rules_module._ALL_RULES}
    assert scanner_checks == registered, (
        "every scanner rule must be wired into _ALL_RULES â€” "
        f"unwired: {sorted(scanner_checks - registered)}; "
        f"stray: {sorted(registered - scanner_checks)}"
    )

    tests_here = {name for name in globals() if name.startswith("test_")}
    missing_tests = {
        rule_name
        for rule_name in registered
        if f"test_{rule_name.removeprefix('check_')}" not in tests_here
    }
    assert not missing_tests, (
        "every registered rule needs a matching test_<rule> in this module; "
        f"missing: {sorted(missing_tests)}"
    )


def test_example_app_passes_the_whole_harness() -> None:
    # Dogfood: the real secure-CRUD example app must satisfy every rule. Its one
    # justified opt-out (the journals read-visibility predicate, ADR 0061) is
    # governed by the checked-in budget.
    assert check_app(_EXAMPLE_APP) == []
    assert_app_clean(_EXAMPLE_APP, _EXAMPLE_CONTROL_PLANE, budget_path=_EXAMPLE_BUDGET)


# --------------------------------------------------------------------------- #
# escape-hatch opt-out: justified suppression + governed budget ratchet (Â§8)
# --------------------------------------------------------------------------- #
def test_justified_marker_suppresses_its_rule(tmp_path: pathlib.Path) -> None:
    app = tmp_path / "app"
    _write(
        app,
        "modules/notes/service.py",
        f"{_INTERNAL_IMPORT}  # arch-allow-no-internal-imports: kernel bootstrap shim\n",
    )
    # The justified opt-out removes exactly that violation; nothing else fires.
    assert check_app(app) == []


def test_unjustified_marker_does_not_suppress(tmp_path: pathlib.Path) -> None:
    app = tmp_path / "app"
    _write(app, "modules/notes/service.py", f"{_INTERNAL_IMPORT}  # arch-allow-no-internal-imports\n")
    # A reason-less opt-out fails closed: the breach is re-reported under the
    # catalogued fail-closed governance condition (never an uncatalogued rule id).
    assert _rule_names(check_app(app)) == {"ungoverned_escape_hatch"}


def test_marker_on_the_line_above_suppresses(tmp_path: pathlib.Path) -> None:
    # The escape-hatch contract's second sanctioned position: a justified marker
    # comment immediately above the violating line.
    app = tmp_path / "app"
    _write(
        app,
        "modules/notes/service.py",
        "# arch-allow-no-internal-imports: kernel bootstrap shim\n"
        f"{_INTERNAL_IMPORT}\n",
    )
    assert check_app(app) == []


def test_marker_inside_a_string_literal_is_inert(tmp_path: pathlib.Path) -> None:
    # Markers live in real comments only: marker-shaped text in a string neither
    # suppresses (same line or line above) nor counts toward the budget.
    app = tmp_path / "app"
    _write(
        app,
        "modules/notes/service.py",
        'DOC = "# arch-allow-no-internal-imports: not a comment"\n'
        f"{_INTERNAL_IMPORT}  # noqa\n",
    )
    assert _rule_names(check_app(app)) == {"no_internal_imports"}
    budget = tmp_path / "escape-hatch-budget.json"
    budget.write_text("{}", encoding="utf-8")
    assert check_escape_hatch_budget(app, budget_path=budget) == []


def test_an_untokenizable_file_counts_no_markers(tmp_path: pathlib.Path) -> None:
    # Fail closed: a file the tokenizer refuses (here an unterminated triple-quote)
    # yields no comments at all, so a marker inside it is neither honoured nor
    # counted toward the budget â€” even a marker on a line the tokenizer had
    # already passed is discarded with the file.
    app = tmp_path / "app"
    _write(
        app,
        "modules/notes/service.py",
        "# arch-allow-no-internal-imports: smuggled into a broken file\n"
        'BROKEN = """\n',
    )
    budget = tmp_path / "escape-hatch-budget.json"
    budget.write_text("{}", encoding="utf-8")
    assert check_escape_hatch_budget(app, budget_path=budget) == []


def test_marker_only_suppresses_the_named_rule(tmp_path: pathlib.Path) -> None:
    app = tmp_path / "app"
    # Marker names a *different* rule, so the real violation still stands.
    _write(
        app,
        "modules/notes/service.py",
        f"{_INTERNAL_IMPORT}  # arch-allow-no-raw-session-construction: wrong rule\n",
    )
    assert _rule_names(check_app(app)) == {"no_internal_imports"}


def test_escape_hatch_budget_accepts_exact_match(tmp_path: pathlib.Path) -> None:
    app = tmp_path / "app"
    _write(
        app,
        "modules/notes/service.py",
        f"{_INTERNAL_IMPORT}  # arch-allow-no-internal-imports: kernel bootstrap shim\n",
    )
    budget = tmp_path / "escape-hatch-budget.json"
    budget.write_text(json.dumps({"arch-allow-no-internal-imports": 1}), encoding="utf-8")
    assert check_escape_hatch_budget(app, budget_path=budget) == []
    # End to end: suppressed violation + matching budget â‡’ a clean app.
    assert check_app(app, budget_path=budget) == []
    assert_app_clean(app, budget_path=budget)


def test_escape_hatch_budget_rejects_unbudgeted_marker(tmp_path: pathlib.Path) -> None:
    app = tmp_path / "app"
    _write(
        app,
        "modules/notes/service.py",
        f"{_INTERNAL_IMPORT}  # arch-allow-no-internal-imports: shim\n",
    )
    budget = tmp_path / "escape-hatch-budget.json"
    budget.write_text("{}", encoding="utf-8")
    violations = check_escape_hatch_budget(app, budget_path=budget)
    assert _rule_names(violations) == {"escape_hatch_budget"}
    assert "is not in the budget" in violations[0].message
    # Who adds the line is a person, and the finding says where that is explained.
    assert "a person approves the line: terp guide escape_hatch_budget" in violations[0].message
    # Terp Studio reads the marker and its count from these exact words to put the line to the
    # project's owner (its budget_requests.py): keep their shape, or change Studio with them.
    assert re.search(
        r"'arch-allow-no-internal-imports' \(x1\) is not in the budget", violations[0].message
    )


def test_escape_hatch_budget_rejects_a_rise(tmp_path: pathlib.Path) -> None:
    app = tmp_path / "app"
    _write(
        app,
        "modules/notes/service.py",
        f"{_INTERNAL_IMPORT}  # arch-allow-no-internal-imports: shim\n"
        f"{_INTERNAL_IMPORT}  # arch-allow-no-internal-imports: shim two\n",
    )
    budget = tmp_path / "escape-hatch-budget.json"
    budget.write_text(json.dumps({"arch-allow-no-internal-imports": 1}), encoding="utf-8")
    violations = check_escape_hatch_budget(app, budget_path=budget)
    assert _rule_names(violations) == {"escape_hatch_budget"}
    assert "rose to 2" in violations[0].message
    assert "a person approves the line: terp guide escape_hatch_budget" in violations[0].message
    # The shape Terp Studio reads (see the test above): marker, then the count, then the budget.
    assert re.search(r"'arch-allow-no-internal-imports' rose to 2 \(budget 1\)", violations[0].message)


def test_escape_hatch_budget_rejects_a_stale_entry(tmp_path: pathlib.Path) -> None:
    # The win is locked in: removing a marker forces lowering the budget.
    app = tmp_path / "app"
    _write(app, "modules/notes/service.py", "from terp.core import BaseService\n")
    budget = tmp_path / "escape-hatch-budget.json"
    budget.write_text(json.dumps({"arch-allow-no-internal-imports": 2}), encoding="utf-8")
    violations = check_escape_hatch_budget(app, budget_path=budget)
    assert _rule_names(violations) == {"escape_hatch_budget"}
    assert "dropped to 0" in violations[0].message


def test_escape_hatch_budget_rejects_an_unknown_marker_name(tmp_path: pathlib.Path) -> None:
    # A typo, a stale name, or the governance rule's own token names no governed
    # opt-out â€” it can never be budgeted into legitimacy.
    app = tmp_path / "app"
    _write(
        app,
        "modules/notes/service.py",
        "from terp.core import BaseService  # arch-allow-made-up-rule: stale\n",
    )
    budget = tmp_path / "escape-hatch-budget.json"
    budget.write_text(
        json.dumps({"arch-allow-made-up-rule": 1, "arch-allow-escape-hatch-budget": 1}),
        encoding="utf-8",
    )
    violations = check_escape_hatch_budget(app, budget_path=budget)
    assert _rule_names(violations) == {"escape_hatch_budget"}
    assert all("names no rule with a governed opt-out" in v.message for v in violations)
    assert len(violations) == 2


def test_escape_hatch_budget_names_the_key_it_wanted(tmp_path: pathlib.Path) -> None:
    """Keying the budget on the RULE NAME must not read as "this rule has no hatch".

    The budget is keyed on the marker token (`arch-allow-<rule-with-hyphens>`), and the
    obvious mistake is to key it on the catalog rule name. That used to answer with the
    generic "names no rule with a governed opt-out", which describes a rule that ships no
    escape at all — and a careful reader took it exactly that way and set out to redesign
    around a rule whose marker works fine. The message now names the key that was wanted.
    """
    app = tmp_path / "app"
    _write(
        app,
        "modules/notes/service.py",
        "from terp.core import BaseService\n",
    )
    budget = tmp_path / "escape-hatch-budget.json"
    budget.write_text(json.dumps({"no_manual_actor_stamping": 0}), encoding="utf-8")

    violations = check_escape_hatch_budget(app, budget_path=budget)

    assert _rule_names(violations) == {"escape_hatch_budget"}
    message = violations[0].message
    assert "is the rule name" in message
    assert "arch-allow-no-manual-actor-stamping" in message
    assert "does have a governed opt-out" in message
    # The generic wording is what this replaces, so it must be gone from this case.
    assert "names no rule with a governed opt-out" not in message


def test_markers_require_a_budget_to_be_clean(tmp_path: pathlib.Path) -> None:
    app = tmp_path / "app"
    _write(
        app,
        "modules/notes/service.py",
        f"{_INTERNAL_IMPORT}  # arch-allow-no-internal-imports: shim\n",
    )
    # An opt-out may not be used un-governed: assert_app_clean demands a budget.
    with pytest.raises(AssertionError, match="budget"):
        assert_app_clean(app)


def test_expired_review_by_token_is_surfaced(tmp_path: pathlib.Path) -> None:
    # The spec's escape-hatch contract: a reason MAY carry review-by:<YYYY-MM-DD>;
    # a toolchain SHOULD surface expired dates â€” so a long-lived opt-out is
    # re-justified on schedule instead of staying silently eternal.
    import datetime

    app = tmp_path / "app"
    _write(
        app,
        "modules/notes/service.py",
        f"{_INTERNAL_IMPORT}  # arch-allow-no-internal-imports: shim owner:core "
        "ticket:APP-7 review-by:2026-01-31\n",
    )
    budget = tmp_path / "escape-hatch-budget.json"
    budget.write_text(json.dumps({"arch-allow-no-internal-imports": 1}), encoding="utf-8")
    violations = check_escape_hatch_budget(
        app, budget_path=budget, today=datetime.date(2026, 2, 1)
    )
    assert _rule_names(violations) == {"escape_hatch_budget"}
    assert len(violations) == 1
    assert violations[0].path.replace("\\", "/") == "app/modules/notes/service.py"
    assert violations[0].line == 1
    assert "review-by:2026-01-31" in violations[0].message
    assert "re-justify" in violations[0].message
    # Due today = not yet passed; a future date is simply fine.
    assert (
        check_escape_hatch_budget(
            app, budget_path=budget, today=datetime.date(2026, 1, 31)
        )
        == []
    )


def test_review_by_is_a_convention_not_a_gate(tmp_path: pathlib.Path) -> None:
    # A reason without the token is never rejected (the spec's MUST NOT), and a
    # malformed date is not a well-formed token â€” neither fires, ever.
    import datetime

    app = tmp_path / "app"
    _write(
        app,
        "modules/notes/service.py",
        f"{_INTERNAL_IMPORT}  # arch-allow-no-internal-imports: no token here\n"
        f"{_INTERNAL_IMPORT}  # arch-allow-no-internal-imports: review-by:2020-13-45 broken\n"
        f"{_INTERNAL_IMPORT}  # arch-allow-no-internal-imports: review-by:someday prose\n",
    )
    budget = tmp_path / "escape-hatch-budget.json"
    budget.write_text(json.dumps({"arch-allow-no-internal-imports": 3}), encoding="utf-8")
    assert (
        check_escape_hatch_budget(
            app, budget_path=budget, today=datetime.date(2030, 1, 1)
        )
        == []
    )


def test_example_app_escape_hatch_budget_is_clean() -> None:
    # Dogfood: the example app's single opt-out (the journals read-visibility
    # predicate's owner_id comparison, ADR 0061) is governed â€” the budget agrees exactly.
    assert check_escape_hatch_budget(_EXAMPLE_APP, budget_path=_EXAMPLE_BUDGET) == []
    assert_app_clean(_EXAMPLE_APP, _EXAMPLE_CONTROL_PLANE, budget_path=_EXAMPLE_BUDGET)


def test_table_ownership_is_not_split(tmp_path: pathlib.Path) -> None:
    app = tmp_path / "app"
    # Aligned: the package whose model declares the table is the one whose history
    # creates it.
    _write(
        app,
        "modules/notes/models.py",
        "class Note(BaseTable, table=True):\n"
        "    __tablename__ = 'notes_note'\n",
    )
    _write(
        app,
        "modules/notes/migrations/versions/0001_create.py",
        "def upgrade():\n    op.create_table('notes_note')\n",
    )
    assert check_table_ownership_is_not_split(app) == []

    # A second package that owns nothing of notes' is irrelevant.
    _write(
        app,
        "modules/tasks/migrations/versions/0001_create.py",
        "def upgrade():\n    op.create_table('tasks_task')\n",
    )
    assert check_table_ownership_is_not_split(app) == []

    # Split: the model moved to tasks but notes' history still creates the table.
    # This is the state that emits no ddl at all and breaks only fresh installs.
    (app / "modules/notes/models.py").unlink()
    _write(
        app,
        "modules/tasks/models.py",
        "class Note(BaseTable, table=True):\n"
        "    __tablename__ = 'notes_note'\n",
    )
    violations = check_table_ownership_is_not_split(app)
    assert _rule_names(violations) == {"table_ownership_is_not_split"}
    assert len(violations) == 1
    assert "notes" in violations[0].message  # the creating package is named
    assert "expand/contract" in violations[0].message  # the remedy is named

    # A table declared but created by nobody yet is the normal pre-`make` state, and
    # an annotated __tablename__ is read the same way as a plain assignment.
    _write(
        app,
        "modules/tasks/models.py",
        "class Task(BaseTable, table=True):\n"
        "    __tablename__: str = 'tasks_pending'\n",
    )
    assert check_table_ownership_is_not_split(app) == []

    # A create in downgrade (reverting a drop) is not a claim of ownership, and a
    # computed __tablename__ is skipped rather than guessed at.
    _write(
        app,
        "modules/tasks/models.py",
        "class Note(BaseTable, table=True):\n"
        "    __tablename__ = _name()\n",
    )
    _write(
        app,
        "modules/notes/migrations/versions/0001_create.py",
        "def downgrade():\n    op.create_table('notes_note')\n",
    )
    assert check_table_ownership_is_not_split(app) == []

    # Neither a model nor a history that sits outside a module/capability package has
    # an owning package, so neither can claim a table. The rule is about which of two
    # packages owns a table; code that belongs to no package is not one of the two.
    _write(
        app,
        "models.py",
        "class Loose(BaseTable, table=True):\n    __tablename__ = 'loose_thing'\n",
    )
    _write(
        app,
        "migrations/versions/0001_create.py",
        "def upgrade():\n    op.create_table('loose_thing')\n",
    )
    assert check_table_ownership_is_not_split(app) == []


def test_declared_read_controls_are_forwarded(tmp_path: pathlib.Path) -> None:
    app = tmp_path / "app"
    # Two sorts declared and no endpoint forwarding one: the read layer says the field is
    # orderable, the API exposes no parameter for it, and nothing fails. A client
    # generated from this contract simply cannot sort, and a screen built on it ships
    # with every column's sorting disabled.
    _write(
        app,
        "modules/connections/service.py",
        "class ConnectionService(BaseService):\n"
        "    filterable = (FilterField('owner_id', Connection.owner_id),)\n"
        "    sortable = (\n"
        "        SortField('name', Connection.name),\n"
        "        SortField('created_at', Connection.created_at),\n"
        "    )\n",
    )
    _write(
        app,
        "modules/connections/router.py",
        "def list_connections(session, owner_id=None):\n"
        "    return service.list(session, filters={'owner_id': owner_id})\n",
    )
    flagged = check_declared_read_controls_are_forwarded(app)
    assert _rule_names(flagged) == {"declared_read_controls_are_forwarded"}
    # One finding, not one per SortField: the module and the control kind are the unit,
    # so an author reads a single actionable message rather than one per declaration.
    assert len(flagged) == 1
    assert "sort=" in flagged[0].message and "connections" in flagged[0].message

    # Forwarding it clears the rule, and the filter side was never in question here.
    _write(
        app,
        "modules/connections/router.py",
        "def list_connections(session, owner_id=None, sort=None):\n"
        "    return service.list(session, filters={'owner_id': owner_id}, sort=sort)\n",
    )
    assert check_declared_read_controls_are_forwarded(app) == []


def test_declared_read_controls_are_forwarded_judges_presence_not_names(
    tmp_path: pathlib.Path,
) -> None:
    """A computed mapping still forwards. This is the false positive the design avoids.

    The counterpart rule reads literal mapping keys and documents why a mapping built
    elsewhere is not knowable. In THIS direction that blind spot would flip from a missed
    detection into a false one — reporting a filter as dead because its name is not
    visible at the call site. The keyword survives where the value does not, which is what
    makes presence decidable and a per-name comparison unsound.
    """
    app = tmp_path / "app"
    _write(
        app,
        "modules/notes/service.py",
        "class NoteService(BaseService):\n"
        "    filterable = (FilterField('author_id', Note.author_id),)\n"
        "    sortable = (SortField('created_at', Note.created_at),)\n",
    )
    _write(
        app,
        "modules/notes/router.py",
        "def list_notes(session, **query):\n"
        "    return service.list(\n"
        "        session,\n"
        "        filters=_requested_filters(query),\n"
        "        sort=query.get('sort'),\n"
        "    )\n",
    )
    assert check_declared_read_controls_are_forwarded(app) == []

    # And the module is the unit: a declaration in one module is not satisfied by a
    # forward in another, because pairing a route to a service is not knowable from the
    # AST and crediting it across modules would hide exactly the reported defect.
    _write(
        app,
        "modules/tags/service.py",
        "class TagService(BaseService):\n"
        "    sortable = (SortField('label', Tag.label),)\n",
    )
    flagged = check_declared_read_controls_are_forwarded(app)
    assert {violation.rule for violation in flagged} == {
        "declared_read_controls_are_forwarded"
    }
    assert len(flagged) == 1 and "tags" in flagged[0].message


def test_frozen_values_hold_no_mutable_collection(tmp_path: pathlib.Path) -> None:
    app = tmp_path / "app"
    # Frozen one level deep, which is the level nobody checks: `plan.columns.append(...)`
    # succeeds, and callers skip defensive copies precisely because the type says they can.
    _write(
        app,
        "modules/imports/values.py",
        "@dataclass(frozen=True)\n"
        "class ImportPlan:\n"
        "    name: str\n"
        "    columns: list[str]\n"
        "    defaults: dict[str, str]\n"
        "\n"
        "class RouteSpec(NamedTuple):\n"
        "    path: str\n"
        "    handlers: dict[str, str]\n"
        "\n"
        "class Sealed(BaseSchema):\n"
        "    model_config = ConfigDict(frozen=True)\n"
        "    tags: set[str]\n",
    )
    flagged = check_frozen_values_hold_no_mutable_collection(app)
    assert _rule_names(flagged) == {"frozen_values_hold_no_mutable_collection"}
    # All four fields, across all three ways of declaring frozen.
    assert len(flagged) == 4
    messages = " ".join(violation.message for violation in flagged)
    assert "dataclass(frozen=True)" in messages
    assert "NamedTuple" in messages
    assert "model_config" in messages
    # The message names the counterpart rather than only refusing.
    assert "tuple[...]" in messages and "frozenset[...]" in messages


def test_frozen_values_hold_no_mutable_collection_leaves_honest_fields_alone(
    tmp_path: pathlib.Path,
) -> None:
    """The rule is about a claim that does not hold, never about mutability itself."""
    app = tmp_path / "app"
    _write(
        app,
        "modules/imports/values.py",
        "@dataclass(frozen=True)\n"
        "class Frozen:\n"
        "    columns: tuple[str, ...]\n"
        "    defaults: Mapping[str, str]\n"
        "    tags: frozenset[str]\n"
        "\n"
        "@dataclass\n"
        "class Draft:\n"
        "    columns: list[str]\n"
        "\n"
        "@dataclass(frozen=False)\n"
        "class Explicit:\n"
        "    columns: list[str]\n"
        "\n"
        "@dataclass(frozen=True)\n"
        "class Aliased:\n"
        "    columns: ColumnNames\n",
    )
    assert check_frozen_values_hold_no_mutable_collection(app) == []


def test_references_declare_delete_behaviour(tmp_path: pathlib.Path) -> None:
    app = tmp_path / "app"

    # A foreign key with no delete behaviour, in each of the three spellings a table
    # model can reach for. All three are the same defect: the action is whatever SQL
    # defaults to, and nothing in the source says that was a choice.
    undeclared = (
        'invoice_id: uuid.UUID = Field(foreign_key="invoice.id")',
        'invoice_id: uuid.UUID = Field(sa_column=Column(ForeignKey("invoice.id")))',
        'invoice_id: uuid.UUID = Ref("invoice.id")',
    )
    for source in undeclared:
        _write(
            app,
            "modules/billing/models.py",
            f"class Line(BaseTable, table=True):\n    {source}\n",
        )
        found = check_references_declare_delete_behaviour(app)
        assert _rule_names(found) == {"references_declare_delete_behaviour"}, source
        # One column, one finding: the spellings must not overlap into a double report,
        # which a rule-name set would hide.
        assert len(found) == 1, source

    # Every action is accepted -- the rule enforces that one was named, never which.
    for action in ("CASCADE", "RESTRICT", "SET_NULL", "SET_DEFAULT", "NO_ACTION"):
        _write(
            app,
            "modules/billing/models.py",
            "class Line(BaseTable, table=True):\n"
            f'    invoice_id: uuid.UUID = Ref("invoice.id", on_delete=OnDelete.{action})\n',
        )
        assert check_references_declare_delete_behaviour(app) == [], action

    # The decision counts however it is spelled: SQLModel's own shorthand and a
    # hand-built column both made it without the helper.
    declared_otherwise = (
        'invoice_id: uuid.UUID = Field(foreign_key="invoice.id", ondelete="CASCADE")',
        'invoice_id: uuid.UUID = Field(sa_column=Column(ForeignKey("invoice.id",'
        ' ondelete="RESTRICT")))',
    )
    for source in declared_otherwise:
        _write(
            app,
            "modules/billing/models.py",
            f"class Line(BaseTable, table=True):\n    {source}\n",
        )
        assert check_references_declare_delete_behaviour(app) == [], source

    # A table-level constraint is a reference too, and it is reported once.
    _write(
        app,
        "modules/billing/models.py",
        "class Line(BaseTable, table=True):\n"
        '    __table_args__ = (ForeignKeyConstraint(["invoice_id"], ["invoice.id"]),)\n'
        "    invoice_id: uuid.UUID\n",
    )
    found = check_references_declare_delete_behaviour(app)
    assert _rule_names(found) == {"references_declare_delete_behaviour"}
    assert len(found) == 1
    _write(
        app,
        "modules/billing/models.py",
        "class Line(BaseTable, table=True):\n"
        '    __table_args__ = (ForeignKeyConstraint(["invoice_id"], ["invoice.id"],\n'
        '                                           ondelete="CASCADE"),)\n'
        "    invoice_id: uuid.UUID\n",
    )
    assert check_references_declare_delete_behaviour(app) == []

    # An action that cannot fire: the target's delete is a stamp, so CASCADE never
    # cascades, SET DEFAULT never defaults, and SET NULL leaves a live pointer to a row
    # every read now hides. SET_DEFAULT belongs here and not with the accepted pair --
    # the line is whether the declaration's value depends on the action firing.
    for action in ("CASCADE", "SET_NULL", "SET_DEFAULT"):
        _write(
            app,
            "modules/billing/models.py",
            "class Invoice(BaseTable, SoftDeleteMixin, table=True):\n"
            "    number: str = Field(max_length=50)\n"
            "\n"
            "class Line(BaseTable, table=True):\n"
            f'    invoice_id: uuid.UUID = Ref("invoice.id", on_delete=OnDelete.{action})\n',
        )
        found = check_references_declare_delete_behaviour(app)
        assert _rule_names(found) == {"references_declare_delete_behaviour"}, action
        assert len(found) == 1, action
        assert "can never fire" in found[0].message, action

    # ... and the two that stay honest against the same target are accepted.
    for action in ("RESTRICT", "NO_ACTION"):
        _write(
            app,
            "modules/billing/models.py",
            "class Invoice(BaseTable, SoftDeleteMixin, table=True):\n"
            "    number: str = Field(max_length=50)\n"
            "\n"
            "class Line(BaseTable, table=True):\n"
            f'    invoice_id: uuid.UUID = Ref("invoice.id", on_delete=OnDelete.{action})\n',
        )
        assert check_references_declare_delete_behaviour(app) == [], action

    # The trait reaches through an app-owned base and through an explicit __tablename__,
    # because that is how a real app factors it (ADR 0011).
    _write(
        app,
        "modules/billing/base.py",
        "class AppTable(BaseTable, SoftDeleteMixin):\n    pass\n",
    )
    _write(
        app,
        "modules/billing/models.py",
        "class Invoice(AppTable, table=True):\n"
        '    __tablename__ = "billing_invoice"\n'
        "    number: str = Field(max_length=50)\n"
        "\n"
        "class Line(BaseTable, table=True):\n"
        '    invoice_id: uuid.UUID = Ref("billing_invoice.id", on_delete=OnDelete.CASCADE)\n',
    )
    assert _rule_names(check_references_declare_delete_behaviour(app)) == {
        "references_declare_delete_behaviour"
    }

    # A model that declares the trait's column itself behaves identically at the
    # reference end, so it counts as soft-deletable too.
    _write(
        app,
        "modules/billing/models.py",
        "class Invoice(BaseTable, table=True):\n"
        "    deleted_at: datetime | None = None\n"
        "\n"
        "class Line(BaseTable, table=True):\n"
        '    invoice_id: uuid.UUID = Ref("invoice.id", on_delete=OnDelete.CASCADE)\n',
    )
    assert _rule_names(check_references_declare_delete_behaviour(app)) == {
        "references_declare_delete_behaviour"
    }

    # A target that is not soft-deletable takes any action, and an action the rule
    # cannot resolve statically (a constant, a variable) is still a declaration.
    _write(
        app,
        "modules/billing/models.py",
        "class Invoice(BaseTable, table=True):\n"
        "    number: str = Field(max_length=50)\n"
        "\n"
        "class Line(BaseTable, table=True):\n"
        '    invoice_id: uuid.UUID = Ref("invoice.id", on_delete=CONFIGURED_ACTION)\n'
        '    other_id: uuid.UUID = Ref("invoice.id", on_delete=OnDelete.CASCADE)\n',
    )
    assert check_references_declare_delete_behaviour(app) == []

    # One column, one finding -- for the two shapes that would otherwise report it
    # twice. Neither is caught by a corpus case, which only asserts the rule fired.
    _write(
        app,
        "modules/billing/models.py",
        "class Outer(BaseTable, table=True):\n"
        "    class Inner(BaseTable, table=True):\n"
        '        invoice_id: uuid.UUID = Field(foreign_key="invoice.id")\n',
    )
    found = check_references_declare_delete_behaviour(app)
    assert _rule_names(found) == {"references_declare_delete_behaviour"}
    # The nested model is visited by the file pass in its own right, so walking into
    # it from the enclosing class would report its column once per enclosing class.
    assert len(found) == 1, found

    _write(
        app,
        "modules/billing/models.py",
        "class Line(BaseTable, table=True):\n"
        '    invoice_id: uuid.UUID = Field(foreign_key="invoice.id",\n'
        '                                  sa_column=Column(ForeignKey("invoice.id")))\n',
    )
    found = check_references_declare_delete_behaviour(app)
    assert _rule_names(found) == {"references_declare_delete_behaviour"}
    # A foreign key nested inside a foreign key is still one column.
    assert len(found) == 1, found

    # Two real columns still give two findings -- the de-duplication above must not
    # have collapsed into "one finding per class".
    _write(
        app,
        "modules/billing/models.py",
        "class Line(BaseTable, table=True):\n"
        '    a_id: uuid.UUID = Field(foreign_key="a.id")\n'
        '    b_id: uuid.UUID = Field(foreign_key="b.id")\n',
    )
    assert len(check_references_declare_delete_behaviour(app)) == 2

    # The target may be passed as a keyword, and reachability still resolves it.
    _write(
        app,
        "modules/billing/models.py",
        "class Invoice(BaseTable, SoftDeleteMixin, table=True):\n"
        '    number: str = Field(max_length=50)\n'
        "\n"
        "class Line(BaseTable, table=True):\n"
        '    invoice_id: uuid.UUID = Ref(target="invoice.id", on_delete=OnDelete.CASCADE)\n',
    )
    found = check_references_declare_delete_behaviour(app)
    assert len(found) == 1 and "can never fire" in found[0].message, found

    # A target held in a module-level constant (the shape a tree with one shared user
    # table reaches for) is a declaration the rule accepts; its table simply cannot be
    # resolved from source, so the reachability half has nothing to check.
    _write(
        app,
        "modules/billing/models.py",
        "class Invoice(BaseTable, SoftDeleteMixin, table=True):\n"
        "    number: str = Field(max_length=50)\n"
        "\n"
        "class Line(BaseTable, table=True):\n"
        '    invoice_id: uuid.UUID = Field(foreign_key=INVOICE_FK, ondelete="CASCADE")\n'
        "    other_id: uuid.UUID = Ref(INVOICE_FK, on_delete=OnDelete.CASCADE)\n",
    )
    assert check_references_declare_delete_behaviour(app) == []

    # A reference whose target this tree does not declare cannot be judged for
    # reachability, and is not guessed at.
    _write(
        app,
        "modules/billing/models.py",
        "class Line(BaseTable, table=True):\n"
        '    file_id: uuid.UUID = Ref("elsewhere.id", on_delete=OnDelete.CASCADE)\n',
    )
    assert check_references_declare_delete_behaviour(app) == []

    # Scope: a non-table schema is not a persisted reference, and a helper outside an
    # app module is not app-module code.
    _write(
        app,
        "modules/billing/schemas.py",
        "class LineRead(BaseSchema):\n"
        '    invoice_id: uuid.UUID = Field(foreign_key="invoice.id")\n',
    )
    _write(
        app,
        "helpers/legacy.py",
        "class Legacy(BaseTable, table=True):\n"
        '    invoice_id: uuid.UUID = Field(foreign_key="invoice.id")\n',
    )
    _write(
        app,
        "modules/billing/models.py",
        "class Line(BaseTable, table=True):\n"
        '    invoice_id: uuid.UUID = Ref("invoice.id", on_delete=OnDelete.CASCADE)\n',
    )
    assert check_references_declare_delete_behaviour(app) == []


# --------------------------------------------------------------------------- #
# personal_fields_are_declared (ADR 0190)
# --------------------------------------------------------------------------- #
_PERSONAL_HEADER = (
    "import datetime\n\n"
    "from sqlmodel import Field, SQLModel\n"
    "from terp.core import BaseSchema, BaseTable, BaseUpdateSchema, Personal\n\n\n"
)


def test_personal_fields_are_declared(tmp_path: pathlib.Path) -> None:
    app = tmp_path / "app"
    # Each model shape the rule reads: a table, each schema base, a plain SQLModel, and a
    # field declared on a model's own base defined in the tree.
    undeclared = {
        "table": "class Customer(BaseTable, table=True):\n    email: str = Field(max_length=320)\n",
        "schema": "class CustomerRead(BaseSchema):\n    phone_number: str\n",
        "update": "class CustomerUpdate(BaseUpdateSchema):\n    date_of_birth: datetime.date | None = None\n",
        "plain": "class Contact(SQLModel):\n    last_name: str = ''\n",
        "inherited": (
            "class PersonBase(SQLModel):\n    pass\n\n\n"
            "class Person(PersonBase):\n    national_id: str = ''\n"
        ),
    }
    for shape, body in undeclared.items():
        _write(app, "modules/crm/models.py", _PERSONAL_HEADER + body)
        found = check_personal_fields_are_declared(app)
        assert _rule_names(found) == {"personal_fields_are_declared"}, shape
        assert len(found) == 1, shape
        assert "Personal(...)" in found[0].message and "arch-allow" in found[0].message

    # Declared, on the value or inside Annotated, the rule is satisfied.
    _write(
        app,
        "modules/crm/models.py",
        "from typing import Annotated\n" + _PERSONAL_HEADER
        + "class Customer(BaseTable, table=True):\n"
        "    email: str = Personal(max_length=320, unique=True)\n"
        "    contact_email: Annotated[str, Personal(max_length=320)] = ''\n"
        "    note: str = Field(default='', max_length=200)\n",
    )
    assert check_personal_fields_are_declared(app) == []


def test_personal_fields_are_declared_reads_the_name_not_a_substring(
    tmp_path: pathlib.Path,
) -> None:
    app = tmp_path / "app"
    # The personal noun has to be the field's LAST word: an email's verification flag, a
    # count of phones or a domain an address belongs to is not the address.
    _write(
        app,
        "modules/crm/models.py",
        _PERSONAL_HEADER
        + "class Customer(BaseTable, table=True):\n"
        "    email_verified: bool = False\n"
        "    phone_count: int = 0\n"
        "    email_domain: str = Field(default='', max_length=255)\n"
        "    postcode: str = Field(default='', max_length=12)\n"
        "    company_name: str = Field(default='', max_length=200)\n",
    )
    assert check_personal_fields_are_declared(app) == []
    for name in ("email", "contact_email", "Email_Address", "e_mail", "emails", "phone",
                 "mobile_number", "telephone", "birth_date", "birthdate", "dob", "ssn", "bsn",
                 "passport_number", "national_identity_number", "first_name", "surname",
                 "home_address"):
        assert is_personal_field_name(name), name


def test_personal_fields_are_declared_leaves_non_models_alone(tmp_path: pathlib.Path) -> None:
    app = tmp_path / "app"
    # A dataclass, a settings class and a plain class cannot carry the declaration, and a
    # model field is an annotated class attribute -- a function argument is not one.
    _write(
        app,
        "modules/crm/service.py",
        "from dataclasses import dataclass\n"
        "from pydantic_settings import BaseSettings\n\n\n"
        "@dataclass\nclass Claims:\n    email: str\n\n\n"
        "class MailSettings(BaseSettings):\n    reply_email: str = ''\n\n\n"
        "class Holder:\n    email: str = ''\n\n\n"
        "def invite(email: str) -> None:\n    return None\n",
    )
    assert check_personal_fields_are_declared(app) == []


def test_personal_fields_are_declared_is_suppressed_by_a_justified_marker(
    tmp_path: pathlib.Path,
) -> None:
    app = tmp_path / "app"
    _write(
        app,
        "modules/crm/models.py",
        _PERSONAL_HEADER
        + "class Settings(BaseTable, table=True):\n"
        "    # arch-allow-personal-fields-are-declared: the organisation's shared mailbox\n"
        "    support_email: str = Field(max_length=320)\n",
    )
    assert "personal_fields_are_declared" not in _rule_names(check_app(app))
    # The marker is the not-personal declaration, so it needs its reason like any other.
    _write(
        app,
        "modules/crm/models.py",
        _PERSONAL_HEADER
        + "class Settings(BaseTable, table=True):\n"
        "    support_email: str = Field(max_length=320)  # arch-allow-personal-fields-are-declared\n",
    )
    assert "ungoverned_escape_hatch" in _rule_names(check_app(app))


def test_field_rules_read_personal_like_field(tmp_path: pathlib.Path) -> None:
    """``Personal`` forwards every keyword to ``Field``, so it is no way around a rule.

    Three rules read a field's keywords: the length cap, a unique column on a
    soft-deletable table, and an undeclared foreign key. Each reads ``Personal`` exactly
    as it reads ``Field``.
    """
    app = tmp_path / "app"
    _write(
        app,
        "modules/crm/schemas.py",
        "from terp.core import BaseSchema, Personal\n\n\n"
        "class CustomerCreate(BaseSchema):\n    email: str = Personal()\n",
    )
    assert _rule_names(check_input_str_fields_have_max_length(app)) == {
        "input_str_fields_have_max_length"
    }
    _write(
        app,
        "modules/crm/schemas.py",
        "from terp.core import BaseSchema, Personal\n\n\n"
        "class CustomerCreate(BaseSchema):\n    email: str = Personal(max_length=320)\n",
    )
    assert check_input_str_fields_have_max_length(app) == []

    _write(
        app,
        "modules/crm/models.py",
        "from terp.core import BaseTable, Personal, SoftDeleteMixin\n\n\n"
        "class Customer(BaseTable, SoftDeleteMixin, table=True):\n"
        "    email: str = Personal(max_length=320, unique=True)\n",
    )
    assert _rule_names(check_no_unique_columns_on_soft_delete_models(app)) == {
        "no_unique_columns_on_soft_delete_models"
    }

    _write(
        app,
        "modules/crm/models.py",
        "import uuid\n\nfrom terp.core import BaseTable, Personal\n\n\n"
        "class Customer(BaseTable, table=True):\n"
        "    referrer_id: uuid.UUID = Personal(foreign_key='customer.id')\n",
    )
    assert _rule_names(check_references_declare_delete_behaviour(app)) == {
        "references_declare_delete_behaviour"
    }


# --------------------------------------------------------------------------- #
# tables_declare_row_access (ADR 0238)
# --------------------------------------------------------------------------- #
_ROW_ACCESS_HEADER = (
    "from typing import ClassVar\n\n"
    "from sqlmodel import Field\n"
    "from terp.core import BaseSchema, BaseTable, OwnedMixin, Roles, RowAccess\n\n\n"
)

_OWNED = "class Claim(BaseTable, OwnedMixin, table=True):\n"
_UNOWNED = "class Category(BaseTable, table=True):\n"

#: Each refused shape, and the words its finding must say about it.
_ROW_ACCESS_REFUSED = {
    "owned-related": (_OWNED + "    row_access = RowAccess.related(read=[Relation('id')])\n", "must declare RowAccess.owner"),
    "no declaration": (_OWNED + "    note: str = Field(max_length=50)\n", "does not say who sees"),
    "an answer bound elsewhere": (
        "EVERYONE = RowAccess.shared(reason='reference data')\n\n\n"
        + _UNOWNED + "    row_access: ClassVar[RowAccess] = EVERYONE\n",
        "something other than a call",
    ),
    "an annotation with no value": (
        _OWNED + "    row_access: ClassVar[RowAccess]\n", "something other than a call"
    ),
    "a form the declaration does not have": (
        _UNOWNED + "    row_access: ClassVar[RowAccess] = RowAccess.everyone()\n",
        "something other than a call",
    ),
    "a form's name called on another class": (
        _UNOWNED + "    row_access: ClassVar[RowAccess] = Everyone.shared(reason='reference data')\n",
        "something other than a call",
    ),
    # The last binding is the one the class keeps when its body runs.
    "an answer bound again to something else": (
        _UNOWNED
        + "    row_access: ClassVar[RowAccess] = RowAccess.shared(reason='reference data')\n"
        + "    row_access = None\n",
        "something other than a call",
    ),
    "shared with no reason": (
        _UNOWNED + "    row_access: ClassVar[RowAccess] = RowAccess.shared()\n", "without a reason"
    ),
    "owner_writes with a blank reason": (
        _OWNED + "    row_access: ClassVar[RowAccess] = RowAccess.owner_writes(reason='  ')\n",
        "without a reason",
    ),
    "a reason held in a name": (
        "WHY = 'reference data'\n\n\n"
        + _UNOWNED + "    row_access: ClassVar[RowAccess] = RowAccess.shared(reason=WHY)\n",
        "without a reason",
    ),
    "a reason built at run time": (
        _OWNED
        + "    row_access: ClassVar[RowAccess] = RowAccess.owner_writes(reason=f'{__name__}')\n",
        "without a reason",
    ),
    "owner on a table without owners": (
        _UNOWNED + "    row_access: ClassVar[RowAccess] = RowAccess.owner()\n", "rows have no owner"
    ),
    "owner_writes on a table without owners": (
        _UNOWNED + "    row_access: ClassVar[RowAccess] = RowAccess.owner_writes(reason='posted')\n",
        "rows have no owner",
    ),
    "shared on a table with owners": (
        _OWNED + "    row_access: ClassVar[RowAccess] = RowAccess.shared(reason='everyone')\n",
        "composes OwnedMixin",
    ),
    # A RowAccess that is not the kernel's may answer owner() with any form.
    "a RowAccess the file defines too": (
        "class RowAccess:\n    @staticmethod\n    def owner():\n        return None\n\n\n"
        + _OWNED + "    row_access: ClassVar[RowAccess] = RowAccess.owner()\n",
        "not plainly terp.core's",
    ),
    "a RowAccess bound again to another object": (
        "RowAccess = Everyone\n\n\n" + _OWNED + "    row_access: ClassVar[RowAccess] = RowAccess.owner()\n",
        "not plainly terp.core's",
    ),
    "a RowAccess reached through another module": (
        "from app import access\n\n\n"
        + _OWNED + "    row_access: ClassVar[RowAccess] = access.RowAccess.owner()\n",
        "not plainly terp.core's",
    ),
}


@pytest.mark.parametrize(
    "source",
    [
        "from app.access import RowAccess\n",
        "from terp.core import Roles as RowAccess\n",
        "import app.access as terp\n\nRowAccess = terp.core.RowAccess\n",
    ],
)
def test_tables_declare_row_access_reads_only_the_kernels_row_access(
    tmp_path: pathlib.Path, source: str
) -> None:
    """Imported from elsewhere, or under the kernel's name from the wrong thing: refused."""
    app = tmp_path / "app"
    _write(
        app,
        "modules/claims/models.py",
        "from typing import ClassVar\n\nfrom terp.core import BaseTable, OwnedMixin\n"
        + source + "\n\n" + _OWNED + "    row_access: ClassVar[RowAccess] = RowAccess.owner()\n",
    )
    [found] = check_tables_declare_row_access(app)
    assert "not plainly terp.core's" in found.message, source


@pytest.mark.parametrize(
    ("source", "holder"),
    [
        ("from terp.core.row_access import RowAccess\n", "RowAccess"),
        ("import terp.core\n", "terp.core.RowAccess"),
        ("import terp.core.row_access\n", "terp.core.row_access.RowAccess"),
    ],
)
def test_tables_declare_row_access_admits_the_kernels_row_access_however_imported(
    tmp_path: pathlib.Path, source: str, holder: str
) -> None:
    app = tmp_path / "app"
    _write(
        app,
        "modules/claims/models.py",
        "from typing import ClassVar\n\nfrom terp.core import BaseTable, OwnedMixin\n"
        + source + "\n\n" + _OWNED + f"    row_access: ClassVar[object] = {holder}.owner()\n",
    )
    assert check_tables_declare_row_access(app) == [], source


@pytest.mark.parametrize("shape", sorted(_ROW_ACCESS_REFUSED))
def test_tables_declare_row_access(tmp_path: pathlib.Path, shape: str) -> None:
    app = tmp_path / "app"
    body, words = _ROW_ACCESS_REFUSED[shape]
    _write(app, "modules/claims/models.py", _ROW_ACCESS_HEADER + body)
    found = check_tables_declare_row_access(app)
    assert [violation.rule for violation in found] == ["tables_declare_row_access"], shape
    assert words in found[0].message, shape
    # Every refusal names the remedy and ends on the recipe that teaches it.
    assert "RowAccess." in found[0].message
    assert found[0].message.endswith("(fix recipe: terp guide ownership)"), shape


def test_tables_declare_row_access_admits_each_form_as_it_means(tmp_path: pathlib.Path) -> None:
    app = tmp_path / "app"
    _write(
        app,
        "modules/claims/models.py",
        _ROW_ACCESS_HEADER
        + _OWNED + "    row_access: ClassVar[RowAccess] = RowAccess.owner()\n\n\n"
        "class Receipt(BaseTable, OwnedMixin, table=True):\n"
        "    row_access: ClassVar[RowAccess] = RowAccess.owner(seen_by=Roles.ADMIN)\n\n\n"
        "class Notice(BaseTable, OwnedMixin, table=True):\n"
        # Adjacent literals are one constant: a sentence may run across lines.
        "    row_access: ClassVar[RowAccess] = RowAccess.owner_writes(\n"
        "        reason='a notice is posted for everyone '\n"
        "        'the policy admits to read'\n"
        "    )\n\n\n"
        + _UNOWNED + "    row_access = RowAccess.shared(reason='the catalogue everyone works from')\n\n\n"
        # A schema is not a table, so it declares nothing.
        "class ClaimRead(BaseSchema):\n    note: str\n",
    )
    assert check_tables_declare_row_access(app) == []


def test_tables_declare_row_access_follows_the_trait_through_an_app_owned_base(
    tmp_path: pathlib.Path,
) -> None:
    app = tmp_path / "app"
    _write(
        app,
        "core/records.py",
        "from terp.core import BaseTable, OwnedMixin\n\n\n"
        "class OwnedRecord(BaseTable, OwnedMixin):\n    pass\n",
    )
    notice = (
        "from typing import ClassVar\n\n"
        "from terp.core import RowAccess\n\n"
        "from app.core.records import OwnedRecord\n\n\n"
        "class Notice(OwnedRecord, table=True):\n"
        "    row_access: ClassVar[RowAccess] = RowAccess.{form}\n"
    )
    _write(app, "modules/notices/models.py", notice.format(form="owner()"))
    # A same-named table elsewhere, without owners, does not make this one unowned, and
    # this one does not make that one owned: each is read through its own bases.
    _write(
        app,
        "modules/board/models.py",
        _ROW_ACCESS_HEADER
        + "class Notice(BaseTable, table=True):\n"
        "    row_access: ClassVar[RowAccess] = RowAccess.shared(reason='a public board')\n",
    )
    assert check_tables_declare_row_access(app) == []
    _write(app, "modules/notices/models.py", notice.format(form="shared(reason='a board')"))
    [violation] = check_tables_declare_row_access(app)
    assert pathlib.PurePath(violation.path).as_posix() == "app/modules/notices/models.py"
    assert "composes OwnedMixin" in violation.message


def test_tables_declare_row_access_reads_the_table_not_its_base(tmp_path: pathlib.Path) -> None:
    app = tmp_path / "app"
    # An answer inherited from a shared base is one nobody gave for this table; and a table
    # outside `modules/` is a table all the same (ADR 0136).
    _write(
        app,
        "core/models.py",
        _ROW_ACCESS_HEADER
        + "class SharedRecord(BaseTable):\n"
        "    row_access: ClassVar[RowAccess] = RowAccess.shared(reason='reference data')\n\n\n"
        "class Tag(SharedRecord, table=True):\n    name: str = Field(max_length=50)\n",
    )
    [violation] = check_tables_declare_row_access(app)
    assert pathlib.PurePath(violation.path).as_posix() == "app/core/models.py"
    assert "'Tag' does not say who sees" in violation.message


def test_tables_declare_row_access_has_no_marker(tmp_path: pathlib.Path) -> None:
    """Its way out is its own subject, `shared(reason=...)`, which the record shows (ADR 0238)."""
    from terp.arch import RULES_WITHOUT_AN_OPT_OUT
    from terp.arch.rules.budget import _governed_tokens

    assert "tables_declare_row_access" in RULES_WITHOUT_AN_OPT_OUT
    assert "arch-allow-tables-declare-row-access" not in _governed_tokens()
    app = tmp_path / "app"
    _write(
        app,
        "modules/claims/models.py",
        _ROW_ACCESS_HEADER
        + "# arch-allow-tables-declare-row-access: reviewed\n"
        + _OWNED + "    note: str = Field(max_length=50)\n",
    )
    assert "tables_declare_row_access" in _rule_names(check_app(app))


# --------------------------------------------------------------------------- #
# the deployment declaration (ADR 0184, 0187): three rules over the PROJECT root
# --------------------------------------------------------------------------- #
# The cases live in test_deployment_declaration.py and test_deployment_truth.py; these
# hold what is particular to the harness: check_app hands both rules the project root
# beside the app root, a companion root never runs them, and neither has a marker.


def _declared_project(tmp_path: pathlib.Path, declaration: dict) -> pathlib.Path:
    from tests.architecture.deployment_fixtures import profile

    import yaml

    project = tmp_path / "project"
    (project / ".git").mkdir(parents=True)
    _write(project / "app", "__init__.py", "")
    (project / "deployment.json").write_text(json.dumps(declaration), encoding="utf-8")
    (project / "docker-compose.prod.yml").write_text(yaml.safe_dump(profile()), encoding="utf-8")
    return project


def test_deployment_declaration_is_readable(tmp_path: pathlib.Path) -> None:
    from terp.arch import check_deployment_declaration_is_readable
    from tests.architecture.deployment_fixtures import seed

    broken = seed()
    broken["units"][0]["image"] = "postgres:latest"
    project = _declared_project(tmp_path, broken)
    [violation] = check_deployment_declaration_is_readable(project)
    assert violation.rule == "deployment_declaration_is_readable"
    assert violation.path == "deployment.json" and violation.line == 0
    assert "units[0].image" in violation.message
    # check_app reaches it through the app root it scans, at the project root beside it.
    assert [v.rule for v in check_app(project / "app")] == ["deployment_declaration_is_readable"]
    # A companion root is never held to it: a project has one declaration, beside its app.
    from terp.arch import RootKind

    companion = ScanRoot(project / "app", package="app", kind=RootKind.COMPANION)
    assert "deployment_declaration_is_readable" not in {v.rule for v in check_app(companion)}


def test_deployment_declaration_tells_the_truth(tmp_path: pathlib.Path) -> None:
    from terp.arch import check_deployment_declaration_tells_the_truth
    from tests.architecture.deployment_fixtures import seed, unit

    lying = seed()
    unit(lying, "migrate")["command"] = ["terp", "migrate", "upgrade"]
    project = _declared_project(tmp_path, lying)
    [violation] = check_deployment_declaration_tells_the_truth(project)
    assert violation.rule == "deployment_declaration_tells_the_truth"
    assert "units[1].command restates" in violation.message
    assert [v.rule for v in check_app(project / "app")] == ["deployment_declaration_tells_the_truth"]
    assert check_deployment_declaration_tells_the_truth(_declared_project(tmp_path / "true", seed())) == []


def test_deployment_generated_files_match_their_render(tmp_path: pathlib.Path) -> None:
    from terp.arch import check_deployment_generated_files_match_their_render
    from tests.architecture.deployment_fixtures import seed

    generated = seed()
    generated["build"] = "generated"
    project = _declared_project(tmp_path, generated)
    (project / "pyproject.toml").write_text('[project]\nname = "demo"\n', encoding="utf-8")
    (project / "frontend").mkdir()
    (project / "frontend" / "package-lock.json").write_text("{}\n", encoding="utf-8")
    violations = check_deployment_generated_files_match_their_render(project)
    assert {v.rule for v in violations} == {"deployment_generated_files_match_their_render"}
    assert "docker-compose.prod.yml is not the render of deployment.json" in "\n".join(
        v.message for v in violations
    )
    # check_app reaches it through the app root, at the project root beside it; the profile
    # fixture is not a render, so the truth rule is silent and this one is not.
    assert "deployment_generated_files_match_their_render" in {
        v.rule for v in check_app(project / "app")
    }
    assert check_deployment_generated_files_match_their_render(
        _declared_project(tmp_path / "own", seed())
    ) == []


def test_the_declaration_rules_have_no_marker_and_no_budget_key(tmp_path: pathlib.Path) -> None:
    """A JSON file cannot carry `# arch-allow-*`; the way out is the declaration's own."""
    from terp.arch import PROJECT_ROOT_RULES, RULES_ESCAPED_BY_THEIR_DECLARATION
    from terp.arch.rules.budget import _governed_tokens

    assert RULES_ESCAPED_BY_THEIR_DECLARATION == PROJECT_ROOT_RULES
    assert not {f"arch-allow-{rule.replace('_', '-')}" for rule in PROJECT_ROOT_RULES} & _governed_tokens()
    app = tmp_path / "app"
    _write(app, "__init__.py", "")
    budget = tmp_path / "budget.json"
    budget.write_text(json.dumps({"arch-allow-deployment-declaration-is-readable": 1}), encoding="utf-8")
    violations = check_escape_hatch_budget(app, budget_path=budget)
    assert violations and all("names no rule with a governed opt-out" in v.message for v in violations)


def test_module_names_match(tmp_path: pathlib.Path) -> None:
    from terp.arch import check_module_names_match

    app = tmp_path / "app"
    path = "modules/notes/module.py"
    _write(app, path, 'module = ModuleSpec(name="memo")\n')
    assert _rule_names(check_module_names_match(app)) == {"module_names_match"}
    _write(app, path, 'module = ModuleSpec(name="notes")\n')
    assert not check_module_names_match(app)
