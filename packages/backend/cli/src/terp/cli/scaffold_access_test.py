"""Generate executable access expectations from the chosen module profile."""

from terp.cli.profiles import ModuleProfile


_HIDDEN = '''
    def assert_hidden() -> None:
        page = client.get(collection)
        assert page.status_code == 200
        assert page.json()["items"] == []
        assert page.json()["total"] == 0
        assert client.get(path).status_code == 404
        assert client.patch(path, json=edit).status_code == 404
        assert client.delete(path).status_code == 404
'''

_SHARED = '''
    page = client.get(collection)
    assert page.status_code == 200
    assert page.json()["total"] == 1
    assert page.json()["items"] == [original]
    assert client.get(path).json() == original
    updated = client.patch(path, json=edit)
    assert updated.status_code == 200
    assert updated.json()["name"] == edit["name"]
    assert client.get(path).json() == updated.json()
'''

_READ_ONLY = '''
    page = client.get(collection)
    assert page.status_code == 200
    assert page.json()["items"] == [original]
    assert client.get(path).json() == original
    # The peer reads the author's row but may not change or delete it.
    refused = client.patch(path, json=edit)
    assert refused.status_code == 403
    assert refused.json()["code"] == "permission_denied"
    refused = client.delete(path)
    assert refused.status_code == 403
    assert refused.json()["code"] == "permission_denied"
    assert client.get(path).json() == original
'''


def access_test(model: str, name: str, package: str, profile: ModuleProfile, registered: bool = False) -> str:
    owned = "OwnedMixin" in profile.model_mixins
    tenant = "TenantScopedMixin" in profile.model_mixins
    # Under RowAccess.owner() a peer does not see the author's row; under the wider forms it does.
    private = profile.row_access == "owner"
    role = "ADMIN" if profile.name == "role-gated" else "EDITOR"
    tenant_imports = ""
    setup = ""
    middleware = ""
    if tenant:
        tenant_imports = (
            "from starlette.middleware import Middleware\n\n"
            "from terp.capabilities.tenancy import TenantMiddleware\n"
        )
        setup = "    home_tenant = uuid.uuid4()\n    tenant = home_tenant\n"
        middleware = ",\n        middleware=[Middleware(TenantMiddleware, resolve_tenant=lambda request: tenant)]"
    registry = (
        f"from control_plane.modules.{name} import {name.upper()}_OPERATIONS\n"
        "from terp.core import ControlPlane, OperationCatalog\n" if registered else ""
    )
    plane = (
        f"control_plane=ControlPlane(operations=OperationCatalog({name.upper()}_OPERATIONS)), "
        if registered else ""
    )
    code = f'''"""The access boundary chosen for {name} via the {profile.name} profile."""

import uuid

from fastapi.testclient import TestClient
{tenant_imports}
from terp.core import Principal, Roles, create_app
from terp.core.testing import assert_permission_matrix

{registry}from {package}.modules.{name} import models
from {package}.modules.{name}.module import module


def test_access_through_the_module_routes(terp_module_db) -> None:
    terp_module_db(models.{model})
    author = Principal(id=uuid.uuid4(), role=Roles.{role})
    peer = Principal(id=uuid.uuid4(), role=author.role)
    caller = author
{setup}    app = create_app(
        [module], {plane}principal_provider=lambda: caller{middleware},
    )
    client = TestClient(app)
    collection = "/api/v1/{name}/"
    created = client.post(collection, json={{"name": "First"}})
    assert created.status_code == 201
    original = created.json()
    path = f"{{collection}}{{original['id']}}"
    edit = {{"name": "Edited", "version": original["version"]}}
    visible = client.get(collection)
    assert visible.status_code == 200
    assert visible.json()["items"] == [original]
    assert visible.json()["total"] == 1
    detail = client.get(path)
    assert detail.json() == original
'''
    if private or tenant:
        code += _HIDDEN
    if tenant:
        code += '''
    # Change only the tenant. Even the original author cannot reach this row here.
    tenant = uuid.uuid4()
    assert_hidden()
    tenant = home_tenant
'''
    code += '''
    # A peer has exactly the author's role in the same workspace.
    caller = peer
'''
    if private:
        code += "    assert_hidden()\n"
    else:
        code += _READ_ONLY if owned else _SHARED
    if owned:
        code += '''
    caller = author
    assert client.get(path).json() == original
    updated = client.patch(path, json=edit)
    assert updated.status_code == 200
    assert updated.json()["name"] == edit["name"]
'''
    # Use the same identity and a current version so the refusal isolates the module policy.
    lower_role = "EDITOR" if role == "ADMIN" else "VIEWER"
    code += f'''
    saved = updated.json()
    # A missing name leaves it alone. An explicit null cannot clear a required column.
    version = {{"version": saved["version"]}}
    assert client.patch(path, json={{**version, "name": None}}).status_code == 422
    assert client.get(path).json() == saved
    schema = client.get("/openapi.json").json()["components"]["schemas"]["{model}Update"]
    assert "name" not in schema.get("required", [])
    assert schema["properties"]["name"].get("type") == "string"
    assert schema["properties"]["name"]["maxLength"] == 200
    unchanged = client.patch(path, json=version)
    assert unchanged.status_code == 200
    assert unchanged.json()["name"] == saved["name"]
    saved = unchanged.json()

    caller = Principal(id=caller.id, role=Roles.{lower_role})
    assert client.get(path).json() == saved
    refused = client.patch(path, json={{"name": "Refused", "version": saved["version"]}})
    assert refused.status_code == 403
    assert refused.json()["code"] == "permission_denied"
    assert client.get(path).json() == saved

    denied_create = client.post(collection, json={{"name": "Denied"}})
    denied_delete = client.delete(path)
    caller = author
    deleted = client.delete(path)
    assert_permission_matrix(app, "{name}", {{
        ("GET", "/"): {{"author": (200, visible)}},
        ("POST", "/"): {{"author": (201, created), "lower role": (403, denied_create)}},
        ("GET", "/{{item_id}}"): {{"author": (200, detail)}},
        ("PATCH", "/{{item_id}}"): {{"writer": (200, updated), "lower role": (403, refused)}},
        ("DELETE", "/{{item_id}}"): {{"author": (204, deleted), "lower role": (403, denied_delete)}},
    }})
    assert client.get(path).status_code == 404
'''
    return code
