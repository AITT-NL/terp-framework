from types import SimpleNamespace
import uuid
import pytest
from fastapi.testclient import TestClient
from starlette.middleware import Middleware
from terp.capabilities.tenancy import TenantMiddleware
from terp.core import Principal, Roles, create_app
from app.modules.tickets import models
from app.modules.tickets.module import module

url = "/api/v1/tickets/"


@pytest.fixture
def api(terp_module_db):
    terp_module_db(models.Ticket)
    state = SimpleNamespace(
        tenant=uuid.uuid4(), caller=Principal(id=uuid.uuid4(), role=Roles.EDITOR)
    )
    app = create_app(
        [module],
        principal_provider=lambda: state.caller,
        middleware=[
            Middleware(TenantMiddleware, resolve_tenant=lambda request: state.tenant)
        ],
    )
    with TestClient(app, raise_server_exceptions=False) as client:
        state.client = client
        yield state


def create(api, name, notes=""):
    r = api.client.post(url, json={"name": name, "notes": notes})
    assert r.status_code == 201
    return r.json()


class TestValidate:
    @pytest.mark.parametrize("name", ["", " \t\u2003\n ", "x" * 201, None, 5, True])
    def test_bad_name(self, api, name):
        client = api.client
        assert client.post(url, json={"name": name}).status_code == 422
        row = create(api, "safe")
        path = url + row["id"]
        assert (
            client.patch(
                path, json={"name": name, "version": row["version"]}
            ).status_code
            == 422
        )
        assert client.get(path).json() == row

    def test_trim_before_length_and_preserve_others(self, api):
        name = "a " * 99 + "ab"
        row = create(api, "\n " + name + " \t", " \t ")
        assert row["name"] == name and row["notes"] == ""
        path = url + row["id"]
        assert api.client.patch(path, json={"name": "abc"}).status_code == 422
        new = api.client.patch(
            path, json={"notes": "  more  ", "version": row["version"]}
        ).json()
        assert new["name"] == name and new["notes"] == "more"
        edit = api.client.patch(
            path, json={"name": "  x  y  ", "version": new["version"]}
        ).json()
        assert edit["name"] == "x  y" and edit["notes"] == "more"


class TestPreview:
    @pytest.mark.parametrize(
        "notes",
        ["", " \r\n\t ", "  A\u2003\u2003B\nC ", "a" * 32, "🐟" * 33, " a   b " * 40],
    )
    def test_preview(self, api, notes):
        row = create(api, "preview", notes)
        norm = " ".join(notes.split())
        expected = norm if len(norm) <= 32 else norm[:31] + "…"
        path = url + row["id"]
        for item in [
            row,
            api.client.get(path).json(),
            api.client.get(url).json()["items"][0],
        ]:
            assert item["notes_preview"] == expected and item["notes"] == notes
        edited = api.client.patch(
            path, json={"version": row["version"], "notes": " ok "}
        ).json()
        assert edited["notes_preview"] == "ok" and edited["notes"] == " ok "

    def test_read_only(self, api):
        c = api.client
        assert create(api, "  label  ")["name"] == "label"
        assert (
            c.post(url, json={"name": "example", "other": "extra"}).status_code == 201
        )
        assert (
            c.post(url, json={"name": "a", "notes_preview": "fake"}).status_code == 422
        )
        row = create(api, "original")
        assert (
            c.patch(
                url + row["id"],
                json={"version": row["version"], "notes_preview": "fake"},
            ).status_code
            == 422
        )
        assert (
            "notes_preview"
            in c.get("/openapi.json").json()["components"]["schemas"]["TicketRead"][
                "properties"
            ]
        )


class TestFilter:
    def test_paged_exact(self, api):
        for name in ["Kit", "kit", "K it", "Kit", "Kitten", "Kit", "a_b%", "azb9"]:
            create(api, name)

        def page(**params):
            r = api.client.get(url, params=params)
            assert r.status_code == 200
            return r.json()

        assert page()["total"] == 8
        selected = page(name="Kit", skip=1, limit=1)
        assert selected["total"] == 3 and len(selected["items"]) == 1
        assert selected["items"][0]["name"] == "Kit"
        assert page(name="Kit", skip=3, limit=1)["items"] == []
        assert page(name="a_b%")["total"] == 1
        assert page(name=" Kit")["total"] == 0
        assert page(name="missing")["total"] == 0

    def test_scope_and_roles(self, api):
        home = api.tenant
        create(api, "same", "secret")
        api.tenant = uuid.uuid4()
        assert api.client.get(url, params={"name": "same"}).json()["total"] == 0
        create(api, "same", "away")
        api.tenant = home
        api.caller = Principal(id=uuid.uuid4(), role=Roles.VIEWER)
        page = api.client.get(url, params={"name": "same"}).json()
        assert page["total"] == 1 and [r["notes"] for r in page["items"]] == ["secret"]
        assert api.client.post(url, json={"name": "same"}).status_code == 403

    def test_query_limits(self, api):
        for name in ("", "x" * 201):
            assert api.client.get(url, params={"name": name}).status_code == 422
        assert api.client.get(url, params={"name": "x" * 200}).status_code == 200
        params = api.client.get("/openapi.json").json()["paths"][url]["get"][
            "parameters"
        ]
        assert any(p["name"] == "name" and not p["required"] for p in params)
