"""Hold shipped routes, freshly rendered starters and instructions to the same API."""

import ast
from pathlib import Path

import pytest

from terp.cli import new_module


ROOT = Path(__file__).resolve().parents[2]
ADOPTION = {
    # feature: (existing consumer, executable example)
    "create_many": (
        "packages/backend/cli/src/terp/cli/guide_service.py", "tests/architecture/test_declared_transitions.py",
    ),
    "write_transaction": (
        "packages/backend/cli/src/terp/cli/guide_service.py", "tests/architecture/test_declared_transitions.py",
    ),
    "WriteSessionDep": (
        "apps/example/app/modules/notes/router.py", "tests/architecture/test_crud_router.py",
    ),
    "assert_permission_matrix": (
        "apps/example/tests/test_quotes_rules.py", "tests/architecture/test_crud_router.py",
    ),
    "RowAccess.related": (
        "packages/backend/cli/src/terp/cli/guide_ownership.py", "tests/architecture/test_related_rows.py",
    ),
    "idempotent_replay": (
        "packages/backend/cli/src/terp/cli/__init__.py", "tests/architecture/test_idempotent_creation.py",
    ),
    "available_transitions": (
        "apps/example/app/modules/quotes/router.py", "apps/example/tests/test_quotes_rules.py",
    ),
    'icon="tag"': (
        "apps/example/frontend/src/modules/tasks/TasksList.tsx",
        "packages/frontend/react-core/src/Field.test.tsx",
    ),
    "itemLabel": (
        "apps/example/frontend/src/modules/projects/ProjectsList.tsx",
        "packages/frontend/react-core/src/ResourceList.test.tsx",
    ),
    "useVersionedEditor": (
        "apps/example/frontend/src/modules/notes/NoteEditor.tsx",
        "packages/frontend/react-core/src/useVersionedEditor.test.tsx",
    ),
    "clearOnReload": (
        "packages/frontend/react-core/src/admin/UserDetail.tsx",
        "packages/frontend/react-core/src/useResource.races.test.tsx",
    ),
}


@pytest.fixture(scope="module")
def starter(tmp_path_factory):
    path = tmp_path_factory.mktemp("starter")
    (path / "frontend/src/modules").mkdir(parents=True)
    return new_module("tickets", root=path)


@pytest.mark.parametrize("feature", ADOPTION)
def test_record_feature_reaches_users(feature, starter):
    consumer, example = ADOPTION[feature]
    for name in (consumer, example, "AGENTS.md", "template/AGENTS.md", "template/project/AGENTS.md.jinja"):
        assert feature in (ROOT / name).read_text(), name
    assert any(feature in file.read_text() for file in starter), feature


def _unprotected(source):
    for fn in ast.parse(source).body:
        if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        if not any(isinstance(d, ast.Call) and isinstance(d.func, ast.Attribute)
                   and d.func.attr in {"post", "put", "patch", "delete"} for d in fn.decorator_list):
            continue
        if any(arg.arg == "session" and isinstance(arg.annotation, ast.Name)
               and arg.annotation.id == "WriteSessionDep" for arg in fn.args.args):
            continue
        for call in ast.walk(fn):
            if (isinstance(call, ast.Call) and isinstance(call.func, ast.Attribute)
                    and call.func.attr in {"create", "update", "model_validate"}):
                yield fn.name


def test_projected_mutations_use_the_transaction_in_shipped_and_generated_routes(starter):
    routers = [
        *ROOT.glob("apps/**/modules/*/router.py"),
        *ROOT.glob("packages/backend/capabilities/*/src/terp/capabilities/*/router.py"),
        *(file for file in starter if file.name == "router.py"),
    ]
    assert routers
    for path in routers:
        assert not list(_unprotected(path.read_text())), path
    assert list(_unprotected(
        "@router.patch('/')\ndef edit():\n    return Read.model_validate(service.update(session))"
    )) == ["edit", "edit"]


def test_resource_label_reaches_rendered_module_and_shipped_lists(starter):
    source = next(path for path in starter if path.name == "TicketsList.tsx").read_text()
    assert "itemLabel={(item) => item.name}" in source
    assert "renderItem={(item) => <strong>{item.name}</strong>}" in source
    for module in ("notes", "projects", "tasks", "journals"):
        path = ROOT / "apps/example/frontend/src/modules" / module / f"{module.title()}List.tsx"
        assert "itemLabel=" in path.read_text()
