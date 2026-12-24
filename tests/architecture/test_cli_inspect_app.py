"""``terp inspect control-plane --app``: what the composed app does, beside what it declares.

The control plane holds the general limits. A module can have its own, and only the composed
app knows which: its document is read from the layers ``create_app`` installed, so it cannot
say anything else than what a request meets.
"""

from __future__ import annotations

import importlib
import json
import os
import pathlib
import subprocess
import sys
import types

import pytest
from fastapi import APIRouter, FastAPI, Request
from starlette.testclient import TestClient

_REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]
_CLI_SRC = _REPO_ROOT / "packages" / "backend" / "cli" / "src"
sys.path.insert(0, str(_CLI_SRC))
_EXAMPLE = _REPO_ROOT / "apps" / "example"

import terp.cli.control_plane_view as view
from terp.cli import main
from terp.core import (
    BootError,
    ControlPlane,
    ModuleSpec,
    Policy,
    RateLimit,
    SecurityConfig,
    SecurityHeaders,
    create_app,
    get_settings,
    route_policy,
)

_APP = ("--app", "exports_app:build")

#: Every setting the document may show. A new one is added here on purpose, after a look at
#: whether its value may be read by everybody who may read the document.
_SETTINGS_SHOWN = {
    "ENVIRONMENT",
    "REFRESH_COOKIE_NAME",
    "REFRESH_COOKIE_PATH",
    "REFRESH_COOKIE_SAMESITE",
    "refresh_cookie_secure",
    "REFRESH_TOKEN_TTL_SECONDS",
    "REFRESH_FAMILY_TTL_SECONDS",
    "REFRESH_ROTATION_GRACE_SECONDS",
    "PAGINATION_DEFAULT_LIMIT",
    "PAGINATION_MAX_LIMIT",
}


def _notes(**declared: object) -> ModuleSpec:
    """A module that takes a body from anybody, so a request meets the limits alone."""
    router = APIRouter()
    reason = "a fixture that asks this route without a token"

    @router.post("/")
    @route_policy(Policy.public_write(reason=reason))
    async def take(request: Request) -> dict:
        return {"received": len(await request.body())}

    return ModuleSpec(
        name="notes", router=router, policy=Policy.public_write(reason=reason), **declared
    )


@pytest.fixture
def compose(monkeypatch: pytest.MonkeyPatch):
    """Compose an app and give it the name ``--app`` asks for."""

    def _compose(*specs: ModuleSpec, **security: object) -> FastAPI:
        plane = ControlPlane(security=SecurityConfig(**security))
        app = create_app(list(specs or [_notes()]), control_plane=plane)
        module = types.ModuleType("exports_app")
        module.build = lambda: app
        monkeypatch.setitem(sys.modules, "exports_app", module)
        return app

    return _compose


@pytest.fixture
def shown(capsys: pytest.CaptureFixture[str]):
    """What ``terp inspect control-plane`` prints with these arguments."""

    def _shown(*args: str) -> str:
        try:
            main(["inspect", "control-plane", *args])
        except SystemExit as refused:
            message = refused.code if isinstance(refused.code, str) else capsys.readouterr().err
            raise AssertionError(f"refused: {message}") from refused
        return capsys.readouterr().out

    return _shown


def _refusal(*args: str) -> str:
    with pytest.raises(SystemExit) as refused:
        main(["inspect", "control-plane", *args])
    return str(refused.value)


def _in_the_example(
    script: str, *flags: str, folder: pathlib.Path = _EXAMPLE, **settings: str
) -> subprocess.CompletedProcess[str]:
    """Run *script* in *folder*, the example app's root, in a process that has only *settings*."""
    kept = {name: os.environ[name] for name in ("PATH", "HOME", "LANG") if name in os.environ}
    return subprocess.run(  # fixed argv, no shell
        [sys.executable, *flags, "-c", script],
        cwd=folder,
        env={**kept, **settings},
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )


def test_the_composed_app_shows_every_module_it_mounts() -> None:
    script = (
        "from terp.cli import main\n"
        "main(['inspect', 'control-plane', '--app', 'app.main:build', '--format', 'json'])"
    )
    ran = _in_the_example(script, ENVIRONMENT="local")
    assert ran.returncode == 0, ran.stderr[-600:]
    document = json.loads(ran.stdout)
    modules = {module["name"] for module in document["modules"]}
    assert {"notes", "quotes", "tasks", "auth", "me", "users", "files", "webhooks"} <= modules
    limits = document["security"]["rate_limit"]
    assert limits["by_path"]["/api/v1/auth/login"] == {
        "enabled": True, "requests": 30, "window_seconds": 60,
    }
    assert limits["requests"] == 1_200
    sizes = document["security"]["max_request_bytes_by_path"]
    assert sizes["/api/v1/auth"] == 65_536
    assert sizes["/api/v1/files"] > document["security"]["max_request_bytes"]
    assert document["files"] == {"allowed_content_types": None}


@pytest.mark.parametrize("elsewhere", [False, True], ids=["at-the-root", "from-another-folder"])
def test_the_command_finds_the_app_at_the_root_it_is_given(
    elsewhere: bool, tmp_path: pathlib.Path
) -> None:
    """As the installed ``terp`` runs: Python does not put the working folder on its path.

    ``-P`` gives the same; without it ``python -c`` would find the app by itself.
    """
    root = ["--app-root", str(_EXAMPLE)] if elsewhere else []
    command = ["inspect", "control-plane", "--app", "app.main:build", "--format", "json", *root]
    ran = _in_the_example(
        f"from terp.cli import main\nmain({command!r})",
        "-P",
        folder=tmp_path if elsewhere else _EXAMPLE,
        ENVIRONMENT="local",
    )
    assert ran.returncode == 0, ran.stderr[-600:]
    assert "notes" in {module["name"] for module in json.loads(ran.stdout)["modules"]}


def test_a_limit_the_document_names_is_the_one_a_caller_meets(compose, shown) -> None:
    app = compose(
        _notes(),
        rate_limit_overrides={"/api/v1/notes": RateLimit(requests=3, window_seconds=600)},
    )
    document = json.loads(shown(*_APP, "--format", "json"))
    assert document["security"]["rate_limit"]["by_path"] == {
        "/api/v1/notes": {"enabled": True, "requests": 3, "window_seconds": 600}
    }
    client = TestClient(app)
    answers = [client.post("/api/v1/notes/", content=b"a") for _ in range(4)]
    assert [answer.status_code for answer in answers] == [200, 200, 200, 429]
    assert {answer.headers["X-RateLimit-Limit"] for answer in answers} == {"3"}
    assert "    /api/v1/notes 3/600s\n" in shown(*_APP)


def test_a_path_without_a_limit_is_shown_as_one(compose, shown) -> None:
    compose(rate_limit_overrides={"/api/v1/notes": RateLimit.disabled()})
    document = json.loads(shown(*_APP, "--format", "json"))
    assert document["security"]["rate_limit"]["by_path"] == {
        "/api/v1/notes": {"enabled": False, "requests": 0, "window_seconds": 60}
    }
    assert "    /api/v1/notes DISABLED\n" in shown(*_APP)


def test_a_body_the_document_allows_is_taken_and_one_byte_more_is_not(compose, shown) -> None:
    app = compose(_notes(max_request_bytes=20), max_request_bytes=10)
    security = json.loads(shown(*_APP, "--format", "json"))["security"]
    assert security["max_request_bytes_by_path"] == {"/api/v1/notes": 20}
    client = TestClient(app)
    taken, refused = (client.post("/api/v1/notes/", content=b"a" * size) for size in (20, 21))
    assert (taken.status_code, refused.status_code) == (200, 413)
    assert "    /api/v1/notes 20 bytes\n" in shown(*_APP)


def test_a_rate_limit_that_is_switched_off_has_no_paths(compose, shown) -> None:
    compose(
        rate_limit=RateLimit.disabled(),
        rate_limit_overrides={"/api/v1/notes": RateLimit(requests=3)},
    )
    limits = json.loads(shown(*_APP, "--format", "json"))["security"]["rate_limit"]
    assert limits == {"enabled": False, "requests": 0, "window_seconds": 60, "by_path": None}
    text = shown(*_APP)
    assert "  rate_limit DISABLED\n" in text and "/api/v1/notes 3/60s" not in text


def test_the_headers_are_the_ones_an_answer_carries(compose, shown) -> None:
    app = compose(headers=SecurityHeaders(cache_control=None, x_frame_options="SAMEORIGIN"))
    security = json.loads(shown(*_APP, "--format", "json"))["security"]
    assert "headers" in security, sorted(security)
    headers = security["headers"]
    assert "Cache-Control" not in headers and headers["X-Frame-Options"] == "SAMEORIGIN"
    assert headers.pop("Strict-Transport-Security").startswith("max-age=")
    answer = TestClient(app).post("/api/v1/notes/", content=b"a")
    assert {name: answer.headers[name] for name in headers} == headers
    text = shown(*_APP)
    assert "  headers, outside local\n" in text
    assert "    X-Frame-Options: SAMEORIGIN\n" in text and "Cache-Control" not in text


@pytest.mark.parametrize(("exposed", "words"), [(False, "not served"), (True, "served")])
def test_the_document_says_whether_production_serves_the_api_docs(
    compose, shown, exposed: bool, words: str
) -> None:
    compose(expose_api_docs=exposed)
    assert json.loads(shown(*_APP, "--format", "json"))["security"].get("expose_api_docs") is exposed
    assert f"  API docs in production: {words}\n" in shown(*_APP)


def test_the_settings_of_this_process_are_shown_with_its_environment(compose, shown) -> None:
    compose()
    document = json.loads(shown(*_APP, "--format", "json"))
    current = get_settings()
    assert document.get("environment") == current.ENVIRONMENT
    assert document["sessions"] == {
        "cookie": {
            "name": "terp_refresh",
            "path": "/api/v1/auth",
            "same_site": "strict",
            "secure": current.refresh_cookie_secure,
        },
        "idle_seconds": 7 * 24 * 3600,
        "absolute_seconds": 14 * 24 * 3600,
        "reuse_grace_seconds": 60,
    }
    assert document["pages"] == {"default": 50, "max": 200}
    text = shown(*_APP)
    assert f"\nSettings, as this process runs, in environment {current.ENVIRONMENT}\n" in text
    assert "  refresh cookie terp_refresh  path=/api/v1/auth  same_site=strict  secure=" in text
    assert "  a session ends after 604800s without use and 1209600s in any case; " in text
    assert "  a page holds 50 rows, at most 200" in text


@pytest.mark.parametrize(
    ("allowed", "words"),
    [(None, "every type"), (("application/pdf", "image/*"), "application/pdf, image/*")],
)
def test_the_file_types_an_upload_accepts_are_shown(
    compose, shown, allowed: tuple[str, ...] | None, words: str
) -> None:
    from terp.capabilities.files import configure_allowed_content_types, content_types

    compose()
    if allowed is not None:
        configure_allowed_content_types(allowed)
    try:
        document = json.loads(shown(*_APP, "--format", "json"))
        assert document.get("files") == {
            "allowed_content_types": None if allowed is None else list(allowed)
        }
        assert f"\n  an upload may be: {words}\n" in shown(*_APP)
    finally:
        content_types.reset_allowed_content_types()


def test_an_app_without_the_files_capability_shows_nothing_about_uploads(
    compose, shown, monkeypatch: pytest.MonkeyPatch
) -> None:
    compose()
    monkeypatch.delitem(sys.modules, "terp.capabilities.files", raising=False)
    document = json.loads(shown(*_APP, "--format", "json"))
    assert "pages" in document and "files" not in document
    assert "an upload may be" not in shown(*_APP)


def test_without_app_the_document_names_no_limits_by_path_and_the_text_says_where(
    shown, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The declared plane alone cannot know them, and silence would read as "there are none"."""
    module = types.ModuleType("exports_plane")
    module.plane = ControlPlane.default()
    monkeypatch.setitem(sys.modules, "exports_plane", module)
    document = json.loads(shown("--object", "exports_plane:plane", "--format", "json"))
    assert {"environment", "sessions", "pages"} <= set(document)
    assert "files" not in document
    security = document["security"]
    assert "by_path" not in security["rate_limit"]
    assert "max_request_bytes_by_path" not in security
    assert security["headers"]["Strict-Transport-Security"]
    text = shown("--object", "exports_plane:plane")
    assert "  a module may have limits of its own: --app app.main:build shows them\n" in text


@pytest.mark.parametrize(
    "beside", [("--module", "exports_app:build"), ("--object", "control_plane:control_plane")]
)
def test_app_is_refused_beside_a_module_or_an_object(compose, beside: tuple[str, str]) -> None:
    compose()
    assert _refusal(*_APP, *beside) == (
        "--app reads the control plane and every module from the composed app; "
        "leave out --module and --object"
    )


def test_an_app_that_refuses_to_start_says_why_in_its_own_words(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def build() -> FastAPI:
        raise BootError("module 'notes' has no policy")

    module = types.ModuleType("exports_app")
    module.build = build
    monkeypatch.setitem(sys.modules, "exports_app", module)
    assert _refusal(*_APP) == "the app does not start: module 'notes' has no policy"


def test_an_app_nobody_told_where_it_runs_gets_that_sentence_and_no_traceback() -> None:
    ran = _in_the_example(
        "from terp.cli import main\n"
        "main(['inspect', 'control-plane', '--app', 'app.main:build'])",
        DATABASE_URL="postgresql+psycopg://db.example.invalid/app",
    )
    assert ran.returncode == 1, ran.stderr[-600:]
    assert "the app does not start: ENVIRONMENT is not set" in ran.stderr
    assert "Traceback" not in ran.stderr


def test_an_app_create_app_did_not_compose_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    module = types.ModuleType("exports_app")
    module.build = FastAPI
    monkeypatch.setitem(sys.modules, "exports_app", module)
    assert _refusal(*_APP) == (
        "'exports_app:build' was not composed by terp.core.create_app; "
        "name the app's own factory, for example --app app.main:build"
    )


def test_the_diagram_shows_the_modules_of_the_composed_app(compose, shown) -> None:
    compose()
    assert 'module_notes(["notes"])' in shown(*_APP, "--format", "mermaid")


# --------------------------------------------------------------------------- #
# Nothing secret: a setting is shown because somebody put it on the list
# --------------------------------------------------------------------------- #
def test_the_view_reads_no_setting_that_is_not_on_the_list(
    compose, shown, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Not what is printed today, but what is read at all: a new setting fails this first."""
    compose()
    real, read = get_settings(), set()

    class _Watched:
        def __getattribute__(self, name: str) -> object:
            read.add(name)
            return getattr(real, name)

    monkeypatch.setattr(view, "get_settings", _Watched, raising=False)
    for fmt in ("json", "text", "mermaid"):
        shown(*_APP, "--format", fmt)
    assert read == _SETTINGS_SHOWN


def _paths(value: object, at: str = "") -> set[str]:
    """Every key in *value*, by its path."""
    if not isinstance(value, dict):
        return set()
    return {path for key, held in value.items() for path in {f"{at}{key}"} | _paths(held, f"{at}{key}.")}


#: The keys the document had before ``--app``: a reader of another version finds them all.
_KEPT = {
    "roles", "permissions", "modules", "events", "jobs", "schedules", "job_system_actor",
    "audit", "audit.enabled", "audit.disabled_reason", "audit.retention_days", "audit.redact_keys",
    "passwords", "passwords.min_length", "passwords.min_character_classes",
    "passwords.denylist_size", "passwords.relaxed_reason",
    "security", "security.cors", "security.cors.mode", "security.cors.configured",
    "security.rate_limit", "security.rate_limit.enabled", "security.rate_limit.requests",
    "security.rate_limit.window_seconds", "security.max_request_bytes",
    "security.trusted_proxy_hops", "security.request_id_header",
}
_ADDED = {
    "environment", "pages", "pages.default", "pages.max",
    "sessions", "sessions.cookie", "sessions.cookie.name", "sessions.cookie.path",
    "sessions.cookie.same_site", "sessions.cookie.secure", "sessions.idle_seconds",
    "sessions.absolute_seconds", "sessions.reuse_grace_seconds",
    "files", "files.allowed_content_types",
    "security.expose_api_docs", "security.headers", "security.rate_limit.by_path",
    "security.max_request_bytes_by_path",
}


def test_the_document_holds_the_keys_it_had_and_the_named_ones_and_no_other(
    compose, shown
) -> None:
    importlib.import_module("terp.capabilities.files")  # installed, as in an app with uploads
    compose()
    document = json.loads(shown(*_APP, "--format", "json"))
    paths = {path for path in _paths(document) if not path.startswith("security.headers.")}
    assert paths == _KEPT | _ADDED


def test_no_document_holds_a_key_or_the_address_of_the_database() -> None:
    marks = {name: f"mark-{number}-" + "m" * 40 for number, name in enumerate(
        ("SECRET_KEY", "SECRET_KEY_FALLBACKS", "SECRET_KEY_DECRYPT_FALLBACKS", "DATABASE_URL")
    )}
    script = (
        "from terp.cli import main\n"
        "for command in (['access', '--app', 'app.main:build'], ['schema'],\n"
        "                ['control-plane', '--app', 'app.main:build']):\n"
        "    for form in ('json', 'text'):\n"
        "        main(['inspect', *command, '--format', form])\n"
        "        print('---', command[0], form)\n"
    )
    ran = _in_the_example(script, **{
        **marks,
        "ENVIRONMENT": "local",
        "DATABASE_URL": f"postgresql+psycopg://user:{marks['DATABASE_URL']}@db.example.invalid/app",
    })
    assert ran.returncode == 0, ran.stderr[-600:]
    assert ran.stdout.count("\n--- ") == 6
    for name, mark in marks.items():
        assert mark not in ran.stdout, f"a document shows {name}"
    assert "db.example.invalid" not in ran.stdout
