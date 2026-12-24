"""The public-safe reference app renders, stays current with the template, and is in CI.

``apps/reference`` is the stand-in for a real client application in every lane: this
repository's CI and any downstream test lane. It is produced, never
committed as a render, by ``tools/render_reference_app.py``: the template with pinned
answers, a ``pyproject.toml`` grown at named anchors, and an overlay. The app's own suite
runs in ``template-acceptance``; what is held here is what needs no copier and no
Docker, so it fails at the commit that breaks it:

* the overlay's copies of template-owned files are re-read whenever the template moves
  (``template-baseline.json``) -- the ``copier update`` conflict a client app would meet;
* every anchor the renderer edits still exists in the template it renders;
* the renderer refuses, by name, every shape it does not understand;
* the CI lane that runs the app is still there.
"""

from __future__ import annotations

import ipaddress
import json
import pathlib
import re
import shutil
import socket
import sys
import threading

import pytest
import yaml

from terp.capabilities.egress import EgressClient, EgressFailedError, EgressPolicy

_REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(_REPO_ROOT / "tools"))

import render_reference_app as reference

_TEMPLATE_PYPROJECT = reference.TEMPLATE_PROJECT / "pyproject.toml.jinja"
_FRAMEWORK_CI = _REPO_ROOT / ".github" / "workflows" / "ci.yml"


def _template_pyproject() -> str:
    """The template's pyproject, close enough to a render for the anchors to be judged.

    The Jinja tags sit on lines of their own, and the anchors the renderer edits are
    plain lines between them, so the source text carries every anchor a render would.
    """
    return _TEMPLATE_PYPROJECT.read_text(encoding="utf-8")


# --------------------------------------------------------------------------- #
# The overlay stays current with the template                                 #
# --------------------------------------------------------------------------- #


def test_every_template_file_the_overlay_replaces_is_at_its_recorded_digest() -> None:
    recorded = json.loads(reference.BASELINE.read_text(encoding="utf-8"))["files"]
    current = reference.template_digests()
    moved = sorted(name for name in current if recorded.get(name) != current[name])
    unrecorded_extra = sorted(set(recorded) - set(current))
    assert not moved and not unrecorded_extra, (
        "the template changed a file the reference app keeps its own copy of: "
        f"{moved or unrecorded_extra}. Carry the change into apps/reference/overlay/<file> "
        "(or decide it does not apply to the reference app), then run "
        "`python tools/render_reference_app.py --record-baseline`."
    )


def test_the_baseline_covers_the_files_a_client_app_changes_first() -> None:
    # The composition root, the control plane and both compose profiles are the files a
    # grown app always edits. If one dropped out of the baseline, a template change to it
    # would stop reaching the reference app with nothing saying so.
    replaced = set(reference.replaced_template_files())
    assert {
        "app/main.py",
        "control_plane/__init__.py",
        "docker-compose.yml",
        "docker-compose.prod.yml",
    } <= replaced
    # And the files copier hands to the app on the first render are not in it: an
    # upgrade never rewrites them, so there is nothing to carry.
    assert not replaced & {"workbench.json", "environment.schema.json", "deployment.json"}


def test_a_line_ending_is_not_a_template_change(tmp_path: pathlib.Path) -> None:
    unix, windows = tmp_path / "unix", tmp_path / "windows"
    unix.write_bytes(b"one\ntwo\n")
    windows.write_bytes(b"one\r\ntwo\r\n")
    assert reference._digest(unix) == reference._digest(windows)


def test_template_source_finds_plain_and_jinja_sources_and_nothing_else() -> None:
    assert reference.template_source("control_plane/__init__.py") == (
        reference.TEMPLATE_PROJECT / "control_plane" / "__init__.py.jinja"
    )
    assert reference.template_source("workbench.json") == (
        reference.TEMPLATE_PROJECT / "workbench.json.jinja"
    )
    assert reference.template_source("app/main.py") == (
        reference.TEMPLATE_PROJECT / "app" / "main.py.jinja"
    )
    assert reference.template_source("monitor/watch.py") is None


def test_record_baseline_writes_what_the_check_reads(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    baseline = tmp_path / "template-baseline.json"
    monkeypatch.setattr(reference, "BASELINE", baseline)
    assert reference.main(["--record-baseline"]) == 0
    assert json.loads(baseline.read_text(encoding="utf-8"))["files"] == reference.template_digests()


# --------------------------------------------------------------------------- #
# The renderer                                                                 #
# --------------------------------------------------------------------------- #


def test_the_template_carries_every_anchor_the_renderer_edits() -> None:
    grown = reference.extend_pyproject(_template_pyproject())
    version = re.search(r'"terp-core==([^"]+)"', grown).group(1)
    for name in reference.ADDED_DISTRIBUTIONS:
        assert f'"{name}=={version}",' in grown
    assert f'companions = ["{reference.COMPANION}"]' in grown
    assert f'packages = ["app", "control_plane", "{reference.COMPANION}"]' in grown
    assert f'known_first_party = ["app", "control_plane", "{reference.COMPANION}"]' in grown
    assert f'"{reference.IMPORT_LINTER}"]' in grown
    assert grown.rstrip().endswith('forbidden_modules = ["monitor"]')


@pytest.mark.parametrize(
    ("damage", "message"),
    [
        (lambda text: text.replace('"terp-core==', '"terp-kernel=='), "no terp-core pin"),
        (lambda text: text.replace('"terp-cap-audit==', '"terp-cap-trail=='), "terp-cap-audit"),
        (lambda text: text.replace("\ndev = [", "\ndevelopment = ["), "dependency group"),
        (lambda text: text.replace('app_packages = ["control_plane"]', "app_packages = []"), "app_packages"),
        (
            lambda text: text.replace(
                'packages = ["app", "control_plane"]',
                'packages = ["app", "control_plane"]\n# packages = ["app", "control_plane"]',
            ),
            "found 2",
        ),
        (lambda text: text + "\n[tool.importlinter]\n", "already declares"),
    ],
    ids=["no-pin", "no-audit-line", "no-dev-group", "no-app-packages", "ambiguous", "importlinter"],
)
def test_a_template_of_another_shape_is_refused_by_name(damage, message) -> None:
    with pytest.raises(reference.RenderError, match=message):
        reference.extend_pyproject(damage(_template_pyproject()))


def _fake_copier(rendered_pyproject: str):
    """A runner that does what `copier copy` does to DEST, as far as the renderer reads it."""
    calls: list[list[str]] = []

    def _run(command: list[str], *, check: bool) -> None:
        assert check
        calls.append(command)
        dest = pathlib.Path(command[-1])
        dest.mkdir(parents=True)
        (dest / "pyproject.toml").write_text(rendered_pyproject, encoding="utf-8")

    return calls, _run


def test_render_runs_copier_with_the_pinned_answers_then_grows_and_overlays(
    tmp_path: pathlib.Path,
) -> None:
    calls, run = _fake_copier(_template_pyproject())
    dest = tmp_path / "app"
    written = reference.render(dest, copier=["copier"], run=run)

    assert calls == [
        [
            "copier",
            "copy",
            "--defaults",
            "--trust",
            "--data-file",
            str(reference.ANSWERS),
            str(reference.TEMPLATE),
            str(dest),
        ]
    ]
    assert 'companions = ["monitor"]' in (dest / "pyproject.toml").read_text(encoding="utf-8")
    assert written == reference.overlay_files()
    for relative in written:
        assert (dest / relative).read_bytes() == (reference.OVERLAY / relative).read_bytes()


def test_render_refuses_a_directory_that_exists(tmp_path: pathlib.Path) -> None:
    with pytest.raises(reference.RenderError, match="already exists"):
        reference.render(tmp_path, run=lambda *args, **kwargs: None)


def test_the_answers_are_ones_the_template_asks_for() -> None:
    questions = yaml.safe_load((reference.TEMPLATE / "copier.yml").read_text(encoding="utf-8"))
    answers = yaml.safe_load(reference.ANSWERS.read_text(encoding="utf-8"))
    assert set(answers) <= {key for key in questions if not key.startswith("_")}
    # File storage is the one toggle the app's own code depends on.
    assert answers["use_files"] is True


def test_main_renders_and_reports(tmp_path: pathlib.Path, capsys: pytest.CaptureFixture) -> None:
    _calls, run = _fake_copier(_template_pyproject())
    assert reference.main([str(tmp_path / "app"), "--copier", "copier"], run=run) == 0
    assert "rendered the reference app" in capsys.readouterr().out


def test_main_names_a_template_it_cannot_grow(
    tmp_path: pathlib.Path, capsys: pytest.CaptureFixture
) -> None:
    _calls, run = _fake_copier("[project]\nname = 'not-the-template'\n")
    assert reference.main([str(tmp_path / "app")], run=run) == 1
    assert "no terp-core pin" in capsys.readouterr().err


def test_main_needs_a_destination() -> None:
    with pytest.raises(SystemExit) as raised:
        reference.main([])
    assert raised.value.code == 2


def test_the_overlay_carries_no_build_output(tmp_path: pathlib.Path, monkeypatch) -> None:
    # A stray __pycache__ from running the overlay's code in place must not be copied
    # into a render as if it were source.
    overlay = tmp_path / "overlay"
    shutil.copytree(reference.OVERLAY, overlay)
    (overlay / "app" / "__pycache__").mkdir(parents=True)
    (overlay / "app" / "__pycache__" / "main.cpython-314.pyc").write_bytes(b"\0")
    monkeypatch.setattr(reference, "OVERLAY", overlay)
    assert not any("__pycache__" in name for name in reference.overlay_files())


# --------------------------------------------------------------------------- #
# The lane                                                                     #
# --------------------------------------------------------------------------- #


def _acceptance() -> dict:
    workflow = yaml.safe_load(_FRAMEWORK_CI.read_text(encoding="utf-8"))
    return workflow["jobs"]["template-acceptance"]


def test_template_acceptance_renders_and_runs_the_reference_app() -> None:
    job = _acceptance()
    assert {"variant": "reference", "copier-args": ""} in job["strategy"]["matrix"]["include"]
    steps = [str(step.get("run", "")) for step in job["steps"]]
    joined = "\n".join(steps)
    # Rendered by the tool every lane uses, not restated in the workflow.
    assert "tools/render_reference_app.py /tmp/acceptance-app" in joined
    # Its deploy declaration by name (ADR 0184), then the whole quick profile, so the
    # check list stays `terp verify`'s own.
    assert "terp verify --only deployment" in joined
    assert "terp verify --profile quick" in joined
    assert (reference.OVERLAY / "deployment.json").is_file(), "the reference app is declared"
    # And the stack itself, through the app's own procedure rather than a copy of it.
    assert "scripts/check_stack.py --workbench" in joined
    # Then a dependency change under `watch`, after the stack is up: the one place the
    # compose a lane runs is held to bringing every backend service back on the new image.
    assert joined.index("scripts/check_stack.py --workbench") < joined.index(
        "scripts/check_stack.py --rebuilds"
    )


def test_the_reference_lane_verifies_the_lock_and_manifest_an_app_would_commit() -> None:
    """The `locks` check holds a managed app's lock to its manifest, and this app is managed.

    The lane installs this commit's packed tarballs, which writes `file:` specs into the
    manifest and the lock alike. It puts the manifest's `^<version>` back and then brings the
    lock to that manifest offline, before anything verifies, so `terp verify` judges the pair
    an app commits with the tool its image installs with. The answer to a workflow artefact
    is a faithful workflow, never a lenient check.
    """
    # By name: the api-only variant holds its render to the same profile (ADR 0202), with
    # no manifest to put back.
    (verify,) = [
        str(step.get("run", ""))
        for step in _acceptance()["steps"]
        if str(step.get("name", "")).startswith("Hold the reference app to its own verify profile")
    ]
    pins = verify.index("<<'PINS'")
    resync = verify.index("install --package-lock-only --offline")
    assert pins < resync < verify.index("uv run terp verify --only deployment")
    assert 'for workspace in frontend conformance' in verify


def test_the_stack_check_starts_every_service_the_app_adds() -> None:
    # The check is the overlay's own file; the services it starts are the ones the
    # reference app exists to carry beside the template's API.
    script = (reference.OVERLAY / "scripts" / "check_stack.py").read_text(encoding="utf-8")
    assert 'WORKBENCH_SERVICES = ("api", "worker", "scheduler", "monitor", "mailcatcher")' in script
    compose = yaml.safe_load((reference.OVERLAY / "docker-compose.yml").read_text(encoding="utf-8"))
    prod = yaml.safe_load((reference.OVERLAY / "docker-compose.prod.yml").read_text(encoding="utf-8"))
    for service in ("worker", "scheduler", "monitor"):
        # On the backend image in both profiles, so a deploy pins them with the API.
        assert compose["services"][service]["image"] == compose["services"]["api"]["image"]
        assert prod["services"][service]["image"] == prod["services"]["api"]["image"]
        # And nothing waits on them: none of them may turn readiness red.
        for other in (*compose["services"].values(), *prod["services"].values()):
            assert service not in (other.get("depends_on") or {}), f"something depends on {service}"
    # And none of them carries an HTTP probe. Before ADR 0187 each inherited the backend
    # image's, turned unhealthy, and made every `docker compose up --wait` of this profile
    # fail; disabling the probe per service made Compose refuse to wait on it instead. The
    # image carries no probe now: the api unit has one of its own, the worker and the
    # scheduler are checked on the heartbeat their own loop writes (ADR 0191), and the
    # companion, which writes none, has no check and is ready once it runs.
    for service in ("worker", "scheduler"):
        test = prod["services"][service]["healthcheck"]["test"]
        assert test[:5] == ["CMD", "python", "-I", "-S", "-c"] and test[-1] == service
        assert "socket" not in test[5] and "heartbeat" in test[5]
    assert "healthcheck" not in prod["services"]["monitor"]
    assert "healthcheck" in prod["services"]["api"]
    assert "mailcatcher" not in prod["services"], "the production relay is a real, encrypted one"


def test_the_reference_declaration_adopts_generated_with_no_build_file_change() -> None:
    """ADR 0187's generated lane, without copier: the overlay's own declaration, read in the
    generated state, renders the profile the app commits and the template's two Dockerfiles,
    byte for byte. So `terp deployment adopt --build generated` on a render changes
    deployment.json and the answers file and no build file, which the lane asserts with git.
    It restates no command the generator renders itself (the migration step, the scheduler)
    and says where the files volume is mounted, which generated requires."""
    from terp.arch.deployment import generate, published_table, published_tables, read

    raw = json.loads((reference.OVERLAY / "deployment.json").read_text(encoding="utf-8"))
    assert raw["build"] == "own"
    declared, findings = read({**raw, "build": "generated"}, published_table())
    assert findings == [], findings
    answers = yaml.safe_load(reference.ANSWERS.read_text(encoding="utf-8"))
    files, refused = generate(
        declared, answers["project_slug"], tables=published_tables(), frontend_lock=True
    )
    assert refused == [], refused
    assert files["docker-compose.prod.yml"] == (
        reference.OVERLAY / "docker-compose.prod.yml"
    ).read_bytes()
    for path in ("Dockerfile.prod", "frontend/Dockerfile.prod"):
        assert files[path] == (reference.TEMPLATE_PROJECT / path).read_bytes()


def test_template_acceptance_runs_the_reference_app_generated() -> None:
    job = _acceptance()
    include = job["strategy"]["matrix"]["include"]
    assert {"variant": "reference-generated", "copier-args": ""} in include
    by_name = {step.get("name", ""): step for step in job["steps"]}
    render = by_name["Render the reference app (template + apps/reference)"]
    assert render["if"] == "startsWith(matrix.variant, 'reference')"
    [lane] = [step for name, step in by_name.items() if name.endswith("(reference-generated)")]
    assert lane["if"] == "matrix.variant == 'reference-generated'"
    run = lane["run"]
    order = [
        "commit -qm render",
        "uv run terp deployment adopt --build generated",
        "git diff --exit-code -- Dockerfile.prod frontend/Dockerfile.prod docker-compose.prod.yml",
        'test "$changed" = ".copier-answers.yml deployment.json "',
        "uv run terp verify --only generated",
        "uv run pytest",
        "docker compose -f docker-compose.prod.yml config -q",
    ]
    positions = [run.index(part) for part in order]
    assert positions == sorted(positions), "adopt, prove no build file moved, then hold it"
    steps = list(by_name)
    assert steps.index("Build the generated frontend against the packed tarballs") < steps.index(
        lane["name"]
    ), "the web unit renders only beside frontend/package-lock.json, which that step writes"


def _overlay_module(relative: str):
    """One of the overlay's files as a module; the ones read here do nothing at import."""
    import importlib.util

    path = reference.OVERLAY / relative
    spec = importlib.util.spec_from_file_location(f"reference_{path.stem}", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _stack_check():
    return _overlay_module("scripts/check_stack.py")


def _compose_services(relative: str) -> dict:
    return yaml.safe_load((reference.OVERLAY / relative).read_text(encoding="utf-8"))["services"]


def test_the_stack_check_s_upstream_answers_the_app_s_own_client_under_its_own_policy(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture
) -> None:
    """The one outbound call of the app, answered inside the stack with nothing of the app changed.

    The check requires a stored 200, and took it from the real example.com: a 403 to one CI
    runner made the lane red with nothing wrong in Terp (#438). The stand-in is an operator's
    proxy (ADR 0242), so the URL, the policy and the client here are the ones that ship.
    """
    stand_in = _overlay_module("scripts/upstream_stand_in.py")
    app = _overlay_module("app/modules/notices/upstream.py")
    assert app.UPSTREAM_POLICY.allowed_hosts == (stand_in.HOST,)

    def no_dns(host: str) -> list[str]:
        raise socket.gaierror(socket.EAI_NONAME, f"{host}: this test asks no name server")

    with stand_in.StandIn(("127.0.0.1", 0), tmp_path) as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            monkeypatch.setenv("HTTPS_PROXY", f"http://127.0.0.1:{server.server_port}")
            monkeypatch.setenv("SSL_CERT_FILE", str(tmp_path / stand_in.AUTHORITY))
            answer = EgressClient(app.UPSTREAM_POLICY, resolve=no_dns).get(app.UPSTREAM_URL)
            assert (answer.status_code, answer.content) == (200, stand_in.PAGE)
            assert _stack_check().UPSTREAM_LINE in capsys.readouterr().err

            # It plays that one host. Asked for any other it refuses, and connects nowhere.
            other = EgressClient(EgressPolicy(allowed_hosts=("other.example.test",)), resolve=no_dns)
            with pytest.raises(EgressFailedError) as refused:
                other.get("https://other.example.test/")
            assert "403" in str(refused.value.__cause__)
        finally:
            server.shutdown()
    # What the worker is given is a certificate: no key outlives the start.
    assert [path.name for path in tmp_path.iterdir()] == [stand_in.AUTHORITY]
    assert "PRIVATE KEY" not in (tmp_path / stand_in.AUTHORITY).read_text(encoding="ascii")


def test_the_stack_check_adds_its_upstream_beside_the_compose_file_an_app_ships() -> None:
    stand_in = _overlay_module("scripts/upstream_stand_in.py")
    services, own = _compose_services(_stack_check().UPSTREAM_FILE), _compose_services("docker-compose.yml")

    assert set(services) == {"upstream", "worker"} and "upstream" not in own
    # The image the check has just built, so the stand-in is this checkout's file.
    assert services["upstream"]["image"] == own["api"]["image"]
    (directory,) = services["upstream"]["volumes"]
    assert services["upstream"]["command"] == ["python", "scripts/upstream_stand_in.py", directory]
    assert services["worker"]["environment"] == {
        "HTTPS_PROXY": f"http://upstream:{stand_in.PORT}",
        "SSL_CERT_FILE": f"{directory}/{stand_in.AUTHORITY}",
    }
    # The name is looked up before the proxy is asked, so the worker is told an address the
    # policy lets through. No name server has a part in the check.
    (host,) = services["worker"]["extra_hosts"]
    name, _, address = host.partition(":")
    assert name == stand_in.HOST and ipaddress.ip_address(address).is_global
    # Compose reads this name without being asked, so a developer's worker would lose its way out.
    assert not (reference.OVERLAY / "docker-compose.override.yml").exists()


@pytest.mark.parametrize("override", [(), ("docker-compose.override.yml",), ("compose.override.yaml",)])
def test_the_stack_check_leaves_the_stack_as_its_compose_files_describe_it(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch, override: tuple[str, ...]
) -> None:
    """Only the worker is ever started from the check's own file, and beside it Compose reads what
    it reads for the rest: a developer's override keeps its say over the whole stack. Passed, the
    worker is the ordinary one again and the stand-in is gone: `--rebuilds` and a person's
    `docker compose down` then meet no service the compose files do not name. Failed, both stay,
    because their logs are the evidence, and the next check clears them."""
    check = _stack_check()
    # Of two, Compose reads the first in its own order; the last one here is never it.
    for name in (*override, *(("docker-compose.override.yaml",) if override else ())):
        (tmp_path / name).write_text("services: {}\n", encoding="utf-8")
    files = ("docker-compose.yml", *override, check.UPSTREAM_FILE)
    with_upstream = tuple(part for name in files for part in ("-f", name))
    ran: list[tuple[str, ...]] = []

    def compose(*args: str, capture: bool = False) -> str:
        ran.append(args)
        if "ps" in args:
            return " ".join(check.WORKBENCH_SERVICES)
        return f"{check.UPSTREAM_LINE} {check.SCHEDULE_NAME} {check.MONITOR_LINE}"

    (tmp_path / ".env").write_text("API_PORT=1\n", encoding="utf-8")
    monkeypatch.setattr(check, "_compose", compose)
    monkeypatch.setattr(check, "check", lambda *args, **kwargs: [])
    check.check_workbench(tmp_path, timeout=1)
    up = ("up", "-d", "--wait", "--wait-timeout", "600")
    cleared = (*with_upstream, "rm", "--stop", "--force", "--volumes", "upstream")
    changes = [command for command in ran if {"up", "rm", "run"} & set(command)]
    assert changes == [
        (*up, "--build", *check.WORKBENCH_SERVICES),
        cleared,
        ("run", "--rm", "--no-deps", "seed"),
        (*with_upstream, *up, "--no-deps", "upstream", "worker"),
        (*up, "--no-deps", "worker"),
        cleared,
    ]

    def fails(*args: object, **kwargs: object) -> list[str]:
        raise check.StackCheckFailed("the requested snapshot being stored did not happen")

    ran.clear()
    monkeypatch.setattr(check, "check", fails)
    with pytest.raises(check.StackCheckFailed):
        check.check_workbench(tmp_path, timeout=1)
    assert [command for command in ran if {"up", "rm", "run"} & set(command)] == changes[:4]


def test_the_rebuild_check_waits_through_a_stack_being_recreated() -> None:
    """A rebuild recreates every backend container, so the check reads the stack while some
    of it, the API included, is missing, and may read nothing at all while `ps` refuses
    mid-rename. That is "not yet". On Docker Desktop (Compose 2.40) the check read the API
    missing and failed with KeyError: 'api' instead of waiting for it."""
    check = _stack_check()

    def running(image: str, ident: str = "old") -> dict:
        return {"id": ident, "image": image, "status": "running", "exit": 0}

    before = {name: running("sha256:old") for name in check.BACKEND_SERVICES}
    before["migrate"] = {"id": "m1", "image": "sha256:old", "status": "exited", "exit": 0}
    assert check.rebuilt_stack(before, {}) is None
    assert check.rebuilt_stack(before, {"worker": running("sha256:old")}) is None
    rebuilt = {name: running("sha256:new", "new") for name in check.BACKEND_SERVICES}
    migrated = {"id": "m2", "image": "sha256:new", "status": "exited", "exit": 0}
    assert check.rebuilt_stack(before, rebuilt) is None, "migrate has not run again"
    assert check.rebuilt_stack(before, {**rebuilt, "migrate": migrated}) is not None
    partial = {name: entry for name, entry in rebuilt.items() if name != "monitor"}
    assert check.rebuilt_stack(before, {**partial, "migrate": migrated}) is None


def test_the_rebuild_check_watches_exactly_the_services_on_the_backend_image(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`--rebuilds` hands `watch` the backend's services, and all of them.

    The whole project failed in CI: a rebuild converges every service `watch` was given, the
    lane never builds the frontend image, so creating `web` failed the convergence and
    `watch` started nothing (api, scheduler, migrate and seed recreated and never run; the
    check gave up after 600 s). Fewer than all of them would let a service on the image go
    unchecked, which is the defect the check exists to catch; so the list is the compose
    file's, and a service added on the image has to join it.
    """
    check = _stack_check()
    compose = yaml.safe_load((reference.OVERLAY / "docker-compose.yml").read_text(encoding="utf-8"))
    image = compose["services"]["api"]["image"]
    on_image = {name for name, service in compose["services"].items() if service.get("image") == image}

    assert set(check.ON_BACKEND_IMAGE) == on_image
    assert set(check.BACKEND_SERVICES) == on_image - {"migrate", "seed"}
    assert "web" not in check.ON_BACKEND_IMAGE

    started: list[list[str]] = []
    monkeypatch.setattr(check.subprocess, "Popen", lambda argv, **kwargs: started.append(argv))
    check._start_watch(tmp_path / "watch.log")
    assert started == [["docker", "compose", "watch", "--no-up", *check.ON_BACKEND_IMAGE]]
