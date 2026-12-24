"""The generated SPA image on a real Docker engine (ADR 0062, ADR 0187).

The generator's tests hold the text of ``frontend/Dockerfile.prod``. Only an engine shows what
the image serves, so this builds the render for an app with an SPA. The frontend is a few files
and a lock with no package in it, so the build fetches nothing but the two pinned base images,
and the server configuration is the template's own ``frontend/nginx.conf``:

* the image runs as ``nginx``, and its own ``HEALTHCHECK`` turns it healthy;
* only the bundle is served: ``/50x.html`` is the SPA's document, as any path it has no file
  for is, and never the base image's page, which carries an inline style the policy blocks;
* no response names an nginx version, neither the ``Server`` header nor an error page nginx
  writes itself, with the template's ``nginx.conf`` and with one that predates
  ``server_tokens off``: the image sets it at http level on its own;
* a request body of any size reaches the API as it arrives, and the API has the one limit on it
  (ADR 0251). The API here is real: this tree's core and files capability, served as the backend
  image serves an app. A file of almost 25 MiB arrives byte for byte through an nginx that has no
  disk to keep it on; the API's own 413 reaches the client fifty times out of fifty; uploads that
  stand still hold up nobody; and an app's own number still wins, wherever it wrote it.

Selected with ``-m release_lane``, with the rest of the lane; skipped without an engine, and
failed instead where ``TERP_REQUIRE_RELEASE_LANE`` is set.
"""

from __future__ import annotations

import hashlib
import http.client
import json
import os
import pathlib
import random
import time
import urllib.error
import urllib.request
from collections import Counter
from collections.abc import Iterator

import pytest

from terp.arch.deployment import reader
from terp.arch.deployment.generator import FRONTEND_DOCKERFILE, generate
from terp.arch.deployment.tables import published_tables
from tests.release_lane import lane as rl

pytestmark = pytest.mark.release_lane

#: A declaration whose render holds the SPA's file: a web unit that names no recipe.
DECLARATION = rl.REPO_ROOT / "tests" / "architecture" / "generator_goldens" / "static-site" / "deployment.json"

#: The template's server configuration, which the image serves as an envsubst template.
NGINX_CONF = rl.REPO_ROOT / "template" / "project" / "frontend" / "nginx.conf"

#: What the image sets at http level on its own, so an ``nginx.conf`` that predates it has it too.
SET_BY_THE_IMAGE = ("server_tokens", "client_max_body_size", "proxy_request_buffering")

#: What only the bundle's own document says.
MARKER = "<p>lane spa</p>"

#: The frontend: ``npm run build`` copies ``src/`` to ``dist/``, which is all a build has to do.
FRONTEND = {
    "frontend/package.json": json.dumps(
        {"name": "lane-spa", "private": True, "scripts": {"build": "node build.mjs"}}, indent=2
    ) + "\n",
    "frontend/package-lock.json": json.dumps(
        {"name": "lane-spa", "lockfileVersion": 3, "requires": True, "packages": {"": {"name": "lane-spa"}}},
        indent=2,
    ) + "\n",
    "frontend/build.mjs": 'import { cpSync } from "node:fs";\ncpSync("src", "dist", { recursive: true });\n',
    "frontend/src/index.html": (
        '<!doctype html><html lang="en"><head><meta charset="utf-8"><title>spa</title>'
        f'<script src="/assets/app.js" defer></script></head><body>{MARKER}</body></html>\n'
    ),
    "frontend/src/assets/app.js": 'document.documentElement.dataset.ready = "yes";\n',
}

MIB = 1024 * 1024
#: The general limit on a request body, and the files capability's own (its file and its form).
GENERAL_LIMIT, FILES_LIMIT = MIB, 25 * MIB + 64 * 1024
SIGNED_IN = {"Authorization": "Bearer lane"}

#: The API behind the image: the files capability, and one module that keeps the general limit.
#: It looks its caller up in the database before it reads a body, as an app's sign-in does.
API_MAIN = """
import os
import uuid

from fastapi import APIRouter
from sqlmodel import SQLModel, create_engine, select
from starlette.requests import HTTPConnection

from terp.capabilities.files import FILES_OPERATIONS, File
from terp.capabilities.files import module as files
from terp.core import (
    ADMIN, BaseSchema, ControlPlane, ModuleSpec, OperationCatalog, Policy, Principal, RateLimit,
    SecurityConfig, SessionDep, create_app,
)

ADMINISTRATOR = Principal(id=uuid.uuid4(), role=ADMIN)


class Remark(BaseSchema):
    text: str


router = APIRouter()


@router.post("/", response_model=Remark)
def remark(payload: Remark) -> Remark:
    return payload


def caller(connection: HTTPConnection, session: SessionDep) -> Principal | None:
    session.exec(select(File.id)).first()
    return ADMINISTRATOR if connection.headers.get("authorization") == "Bearer lane" else None


SQLModel.metadata.create_all(create_engine(os.environ["DATABASE_URL"]))
app = create_app(
    [files, ModuleSpec(name="remarks", router=router, policy=Policy.default())],
    control_plane=ControlPlane(
        operations=OperationCatalog(operations=FILES_OPERATIONS),
        security=SecurityConfig(rate_limit=RateLimit(requests=1_000_000, window_seconds=60)),
    ),
    principal_provider=caller,
)
"""


@pytest.fixture(scope="module")
def engine() -> None:
    missing = rl.missing_tools()
    if missing:
        rl.unavailable(f"the SPA image needs {', '.join(missing)}")


def _dockerfile() -> bytes:
    """``frontend/Dockerfile.prod`` as the generator renders it for an app with an SPA."""
    raw = json.loads(DECLARATION.read_text(encoding="utf-8"))
    tables = published_tables()
    declared, findings = reader.read(raw, tables.datastores, tables.system_packages)
    assert findings == [] and declared is not None
    rendered, refused = generate(declared, "lane", tables=tables, frontend_lock=True, site_lock=True)
    assert refused == []
    return rendered[FRONTEND_DOCKERFILE]


def _predating() -> str:
    """The template's ``nginx.conf`` as an app holds it from before the image set anything."""
    text = NGINX_CONF.read_text(encoding="utf-8")
    assert text.count("server_tokens") == 1, "the template names server_tokens once"
    return "".join(
        line for line in text.splitlines(keepends=True) if not any(name in line for name in SET_BY_THE_IMAGE)
    )


def _image(root: pathlib.Path, tag: str, nginx_conf: str) -> None:
    for path, text in {**FRONTEND, "frontend/nginx.conf": nginx_conf}.items():
        target = root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")
    (root / FRONTEND_DOCKERFILE).write_bytes(_dockerfile())
    built = rl.run(
        ["docker", "build", "--progress=plain", "-f", FRONTEND_DOCKERFILE, "-t", tag, "."],
        cwd=root, env={**os.environ, "DOCKER_BUILDKIT": "1"}, check=False,
    )
    assert built.returncode == 0, built.stdout[-6000:] + built.stderr[-6000:]


def _get(port: int, path: str, headers: dict[str, str] | None = None) -> tuple[int, dict[str, str], str]:
    url = urllib.request.Request(f"http://127.0.0.1:{port}{path}", headers=headers or {})
    try:
        with urllib.request.urlopen(url, timeout=10) as answer:  # noqa: S310 - the test's own loopback container
            return answer.status, dict(answer.headers), answer.read().decode()
    except urllib.error.HTTPError as refused:
        return refused.code, dict(refused.headers), refused.read().decode()


@pytest.fixture(scope="module", params=["template", "predating"])
def image(
    request: pytest.FixtureRequest, engine: None, tmp_path_factory: pytest.TempPathFactory
) -> Iterator[tuple[str, str]]:
    """The image's tag, built around the template's ``nginx.conf`` and around an older one."""
    kind = str(request.param)
    tag = f"{rl.prefix()}spa:{kind}"
    config = NGINX_CONF.read_text(encoding="utf-8") if kind == "template" else _predating()
    _image(tmp_path_factory.mktemp(f"spa-{kind}"), tag, config)
    try:
        yield kind, tag
    finally:
        rl.run(["docker", "image", "rm", "-f", tag], check=False)


@pytest.fixture(scope="module")
def spa(image: tuple[str, str]) -> Iterator[tuple[str, int]]:
    kind, tag = image
    name = f"{rl.prefix()}spa-{kind}"
    try:
        # Nothing listens on the upstream, so /api/ answers with nginx's own 502 page.
        yield name, rl.publish(name, 8080, ["-e", "API_UPSTREAM=127.0.0.1:9", tag], "/")
    finally:
        rl.run(["docker", "rm", "-f", "-v", name], check=False)


@pytest.fixture(scope="module")
def api(engine: None, tmp_path_factory: pytest.TempPathFactory) -> Iterator[str]:
    """The network on which :data:`API_MAIN` answers as ``api:8000``, the image's default upstream."""
    root, name = tmp_path_factory.mktemp("spa-api"), f"{rl.prefix()}spa-api"
    for package in ("terp-core", "terp-cap-files"):
        rl.run(["uv", "build", "--wheel", "--quiet", "--package", package, "--out-dir", str(root / "wheels")], cwd=rl.REPO_ROOT)
    (root / "main.py").write_text(API_MAIN, encoding="utf-8")
    (root / "Dockerfile").write_text(
        f"FROM {rl.python_image()}\n"
        "COPY wheels /wheels\n"
        "RUN pip install --no-cache-dir --root-user-action=ignore /wheels/*.whl 'uvicorn[standard]'\n"
        "WORKDIR /srv\n"
        "COPY main.py ./\n"
        "ENV DATABASE_URL=sqlite:////srv/app.db\n"
        'CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000", "--loop", "asyncio"]\n',
        encoding="utf-8",
    )
    try:
        rl.run(["docker", "build", "--progress=plain", "-t", name, "."], cwd=root)
        rl.run(["docker", "network", "create", name])
        rl.publish(name, 8000, ["--network", name, "--network-alias", "api", name], "/health/live")
        yield name
    finally:
        rl.run(["docker", "rm", "-f", "-v", name], check=False)
        rl.run(["docker", "network", "rm", name], check=False)
        rl.run(["docker", "image", "rm", "-f", name], check=False)


@pytest.fixture(scope="module")
def proxied(image: tuple[str, str], api: str) -> Iterator[int]:
    """The port of the image in front of the real API, on a disk with room for 1 MiB."""
    kind, tag = image
    name = f"{rl.prefix()}spa-{kind}-proxied"
    try:
        disk = ["--mount", f"type=tmpfs,dst=/tmp,tmpfs-size={MIB}"]
        yield rl.publish(name, 8080, ["--network", api, *disk, tag], "/")
    finally:
        rl.run(["docker", "rm", "-f", "-v", name], check=False)


def _begin(port: int, path: str, headers: dict[str, str]) -> http.client.HTTPConnection:
    """A POST whose head is sent, on a connection of its own."""
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=60)
    connection.putrequest("POST", path)
    for header, value in {**SIGNED_IN, **headers}.items():
        connection.putheader(header, value)
    connection.endheaders()
    return connection


def _answer(connection: http.client.HTTPConnection) -> tuple[int, str]:
    answer = connection.getresponse()
    try:
        return answer.status, answer.read().decode()
    finally:
        connection.close()


def _post(port: int, path: str, media_type: str, body: bytes, *, chunked: bool) -> tuple[int, str]:
    """One POST, sent whole before its answer is read, as most HTTP clients do."""
    framing = {"Transfer-Encoding": "chunked"} if chunked else {"Content-Length": str(len(body))}
    connection = _begin(port, path, {"Content-Type": media_type, **framing})
    for start in range(0, len(body), 65536):
        piece = body[start : start + 65536]
        connection.send(b"%x\r\n%s\r\n" % (len(piece), piece) if chunked else piece)
    if chunked:
        connection.send(b"0\r\n\r\n")
    return _answer(connection)


def _said(body: str) -> str:
    """What an error answer says: the API's own ``detail``, or the head of a page nginx wrote."""
    return str(json.loads(body)["detail"]) if body.startswith("{") else body[:120]


def _form(data: bytes) -> tuple[str, bytes]:
    """The media type and the body of a form whose one part is the file *data*."""
    head = (
        '--lane\r\nContent-Disposition: form-data; name="file"; filename="lane.bin"\r\n'
        "Content-Type: application/octet-stream\r\n\r\n"
    )
    return "multipart/form-data; boundary=lane", head.encode() + data + b"\r\n--lane--\r\n"


def test_the_spa_image_runs_as_nginx_and_turns_healthy(spa: tuple[str, int]) -> None:
    name, _port = spa
    assert rl.run(["docker", "exec", name, "id", "-un"]).stdout.strip() == "nginx"
    deadline, status = time.monotonic() + 90, "starting"
    while status == "starting" and time.monotonic() < deadline:
        status = rl.run(["docker", "inspect", "--format", "{{.State.Health.Status}}", name]).stdout.strip()
        time.sleep(1)
    assert status == "healthy", "the image's own HEALTHCHECK is what `docker compose up --wait` reads"


def test_the_spa_image_runs_two_nginx_workers(spa: tuple[str, int]) -> None:
    """Two, whatever the server has (ADR 0263): the base image starts one for every processor."""
    name, _port = spa
    listed = rl.run(["docker", "exec", name, "ps", "-o", "args"]).stdout.splitlines()
    assert len([line for line in listed if line.startswith("nginx: worker process")]) == 2, listed


def test_only_the_bundle_is_served(spa: tuple[str, int]) -> None:
    """The base image's ``50x.html`` is gone, so its path is one the bundle has no file for."""
    name, port = spa
    for path in ("/", "/50x.html", "/some/client/route"):
        status, headers, body = _get(port, path)
        assert (status, MARKER in body) == (200, True), (path, body[:300])
        assert "Content-Security-Policy" in headers, path
    listed = rl.run(["docker", "exec", name, "ls", "-A", "/usr/share/nginx/html"]).stdout.split()
    assert sorted(listed) == ["assets", "index.html"], "the bundle, and nothing the base image put there"


def test_no_response_names_an_nginx_version(spa: tuple[str, int]) -> None:
    """``server_tokens off`` is the image's own, so a config that predates it names none
    either: not in the ``Server`` header, and not on an error page nginx writes itself."""
    _name, port = spa
    for path in ("/", "/api/v1/health"):
        status, headers, body = _get(port, path)
        assert headers["Server"] == "nginx", (path, headers["Server"])
        assert "nginx/" not in body, (path, body[:300])
    status, _headers, body = _get(port, "/api/v1/health")
    assert status == 502 and "<center>nginx</center>" in body, (status, body[:300])


@pytest.mark.parametrize("chunked", [False, True], ids=["declared", "chunked"])
def test_a_large_file_reaches_the_api_byte_for_byte(proxied: int, chunked: bool) -> None:
    """2 MiB, and as much as the files capability takes. This nginx has 1 MiB of disk, so it
    can have kept neither: what it cannot pass on while it arrives, it cannot pass on at all."""
    for size in (2 * MIB, 25 * MIB):
        data = random.Random(size).randbytes(size)
        status, body = _post(proxied, "/api/v1/files/", *_form(data), chunked=chunked)
        assert status == 201, (size, status, body[:300])
        stored = json.loads(body)
        assert (stored["size"], stored["sha256"]) == (size, hashlib.sha256(data).hexdigest())


@pytest.mark.parametrize("chunked", [False, True], ids=["declared", "chunked"])
def test_a_body_over_the_limit_gets_the_api_s_own_answer_every_time(proxied: int, chunked: bool) -> None:
    """The API answers before the body is in, which a proxy can turn into a 502 of its own. Fifty
    times out of fifty it does not, just over the general limit and well over it."""
    for over in (1, 2 * MIB):
        text = json.dumps({"text": "x" * (GENERAL_LIMIT + over - len('{"text": ""}'))}).encode()
        assert len(text) == GENERAL_LIMIT + over
        answers: Counter[tuple[int, str]] = Counter()
        for _ in range(50):
            status, body = _post(proxied, "/api/v1/remarks/", "application/json", text, chunked=chunked)
            answers[status, _said(body)] += 1
        assert answers == {(413, f"Request body exceeds the {GENERAL_LIMIT}-byte limit."): 50}


@pytest.mark.parametrize("chunked", [False, True], ids=["declared", "chunked"])
def test_a_file_over_what_the_files_capability_takes_is_refused_by_it(proxied: int, chunked: bool) -> None:
    status, body = _post(proxied, "/api/v1/files/", *_form(bytes(FILES_LIMIT)), chunked=chunked)
    assert (status, _said(body)) == (413, f"Request body exceeds the {FILES_LIMIT}-byte limit.")


def test_uploads_that_stand_still_hold_up_nobody(proxied: int) -> None:
    """Twenty clients that sent 2 of their 3 MiB and stopped: more than the API has database
    connections (15). Anybody else is answered, and each of the twenty is stored once it goes on."""
    media_type, body = _form(bytes(3 * MIB))
    waiting = []
    for _ in range(20):
        waiting.append(_begin(proxied, "/api/v1/files/", {"Content-Type": media_type, "Content-Length": str(len(body))}))
        waiting[-1].send(body[: 2 * MIB])
    assert _get(proxied, "/api/v1/files/", SIGNED_IN)[0] == 200
    finished: Counter[int] = Counter()
    for connection in waiting:
        connection.send(body[2 * MIB :])
        finished[_answer(connection)[0]] += 1
    assert finished == {201: 20}


@pytest.mark.parametrize(
    "line", ["    server_name _;", "        proxy_pass http://${API_UPSTREAM};"], ids=["server-block", "api-location"]
)
def test_an_app_s_own_limit_still_wins(image: tuple[str, str], api: str, tmp_path: pathlib.Path, line: str) -> None:
    """An app keeps the ``nginx.conf`` it was made with, and ``copier update`` merges the
    template's into it. So this is the template's file with one line of an app's own, in either
    of the two places it can stand: nginx starts with it, and that number is the one that holds."""
    kind, tag = image
    text = NGINX_CONF.read_text(encoding="utf-8")
    assert text.count(f"{line}\n") == 1
    own = line[: len(line) - len(line.lstrip())] + "client_max_body_size 2m;"
    config = tmp_path / "nginx.conf"
    config.write_text(text.replace(f"{line}\n", f"{line}\n{own}\n"), encoding="utf-8")
    name = f"{rl.prefix()}spa-{kind}-own"
    runs_with = ["--network", api, "-v", f"{config}:/etc/nginx/templates/default.conf.template:ro", tag]
    tested = rl.run(["docker", "run", "--rm", *runs_with, "nginx", "-t"], check=False)
    assert tested.returncode == 0, tested.stderr[-1000:]
    try:
        port = rl.publish(name, 8080, runs_with, "/")
        assert _post(port, "/api/v1/files/", *_form(bytes(3 * MIB // 2)), chunked=False)[0] == 201
        status, body = _post(port, "/api/v1/files/", *_form(bytes(3 * MIB)), chunked=False)
        assert status == 413 and "<center>nginx</center>" in body, (status, body[:300])
    finally:
        rl.run(["docker", "rm", "-f", "-v", name], check=False)
