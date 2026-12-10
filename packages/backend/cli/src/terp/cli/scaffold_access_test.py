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


def access_test(model: str, name: str, package: str, profile: ModuleProfile) -> str:
    owned = "OwnedMixin" in profile.model_mixins
    tenant = "TenantScopedMixin" in profile.model_mixins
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
    code = f'''"""The access boundary chosen for {name} via the {profile.name} profile."""

import uuid

from fastapi.testclient import TestClient
{tenant_imports}
from terp.core import Principal, Roles, create_app

from {package}.modules.{name}.models import {model}
from {package}.modules.{name}.module import module


def test_access_through_the_module_routes(terp_module_db) -> None:
    terp_module_db({model})
    author = Principal(id=uuid.uuid4(), role=Roles.{role})
    peer = Principal(id=uuid.uuid4(), role=author.role)
    caller = author
{setup}    app = create_app(
        [module], principal_provider=lambda: caller{middleware},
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
    assert client.get(path).json() == original
'''
    if owned or tenant:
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
    code += "    assert_hidden()\n" if owned else _SHARED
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
    caller = Principal(id=caller.id, role=Roles.{lower_role})
    saved = updated.json()
    assert client.get(path).json() == saved
    refused = client.patch(path, json={{"name": "Refused", "version": saved["version"]}})
    assert refused.status_code == 403
    assert refused.json()["code"] == "permission_denied"
    assert client.get(path).json() == saved

    caller = author
    assert client.delete(path).status_code == 204
    assert client.get(path).status_code == 404
'''
    return code
