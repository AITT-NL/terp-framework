"""The access boundary chosen for tickets via the tenant-private profile."""

import uuid

from fastapi.testclient import TestClient
from starlette.middleware import Middleware

from terp.capabilities.tenancy import TenantMiddleware

from terp.core import Principal, Roles, create_app

from app.modules.tickets import models
from app.modules.tickets.module import module


def test_access_through_the_module_routes(terp_module_db) -> None:
    terp_module_db(models.Ticket)
    author = Principal(id=uuid.uuid4(), role=Roles.EDITOR)
    peer = Principal(id=uuid.uuid4(), role=author.role)
    caller = author
    home_tenant = uuid.uuid4()
    tenant = home_tenant
    app = create_app(
        [module], principal_provider=lambda: caller,
        middleware=[Middleware(TenantMiddleware, resolve_tenant=lambda request: tenant)],
    )
    client = TestClient(app)
    collection = "/api/v1/tickets/"
    created = client.post(collection, json={"name": "First"})
    assert created.status_code == 201
    original = created.json()
    path = f"{collection}{original['id']}"
    edit = {"name": "Edited", "version": original["version"]}
    visible = client.get(collection)
    assert visible.status_code == 200
    assert visible.json()["items"] == [original]
    assert visible.json()["total"] == 1
    assert client.get(path).json() == original

    def assert_hidden() -> None:
        page = client.get(collection)
        assert page.status_code == 200
        assert page.json()["items"] == []
        assert page.json()["total"] == 0
        assert client.get(path).status_code == 404
        assert client.patch(path, json=edit).status_code == 404
        assert client.delete(path).status_code == 404

    # Change only the tenant. Even the original author cannot reach this row here.
    tenant = uuid.uuid4()
    assert_hidden()
    tenant = home_tenant

    # A peer has exactly the author's role in the same workspace.
    caller = peer

    page = client.get(collection)
    assert page.status_code == 200
    assert page.json()["total"] == 1
    assert page.json()["items"] == [original]
    assert client.get(path).json() == original
    updated = client.patch(path, json=edit)
    assert updated.status_code == 200
    assert updated.json()["name"] == edit["name"]
    assert client.get(path).json() == updated.json()

    caller = Principal(id=caller.id, role=Roles.VIEWER)
    saved = updated.json()
    assert client.get(path).json() == saved
    refused = client.patch(path, json={"name": "Refused", "version": saved["version"]})
    assert refused.status_code == 403
    assert refused.json()["code"] == "permission_denied"
    assert client.get(path).json() == saved

    caller = author
    assert client.delete(path).status_code == 204
    assert client.get(path).status_code == 404
