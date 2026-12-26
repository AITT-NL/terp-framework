"""Plan before copying. The receiving app owns the source and grants the authority."""

import json
from importlib.metadata import version

import pytest

from terp.cli import main
from terp.cli import module_transfer as transfer


def write(root, key, text):
    path = root / key
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    return path


def snapshot(root):
    return {p.relative_to(root): p.read_bytes() for p in root.rglob("*") if p.is_file()}


@pytest.fixture
def project(tmp_path, monkeypatch):
    source, bundle, target = (tmp_path / n for n in ("source", "bundle", "target"))
    folder = "app/modules/notes/"
    module = folder + "module.py"
    registry = "control_plane/modules/notes.py"
    write(
        source,
        module,
        "from control_plane.modules import notes as registry\n"
        "module = ModuleSpec(name='notes', ownership=ModuleOwnership(__package__, registry, migration_label='notes'))\n",
    )
    model = folder + "models.py"
    write(
        source,
        model,
        "import terp.capabilities.access\nclass Note:\n    __tablename__ = 'notes__note'\n",
    )
    write(source, registry, "NOTES_OPERATIONS = ()\n")
    test = "tests/test_notes_api.py"
    write(source, test, "def test_note(): pass\n")
    view = "frontend/src/modules/notes/module.tsx"
    write(source, view, "export const note = 1;\n")
    report = {
        "module": "notes",
        "backend": [module, model],
        "authority": [registry],
        "frontend": [view],
        "tests": [test],
        "migration": {"label": "notes"},
        "edges": [],
        "tables": ["notes__note"],
        "authz": [],
        "regenerate": ["openapi.json"],
        "budgets": [],
    }
    monkeypatch.setattr(transfer, "inspect_module", lambda root, name: report)
    monkeypatch.setattr(transfer, "spec_wiring", lambda *args: set())
    for root in (source, target):
        for name in ("@terpjs/contract", "@terpjs/react-core"):
            write(root, f"frontend/node_modules/{name}/package.json", json.dumps({
                "name": name, "version": version("terp-core"),
            }))
        locale = {
            "sourceLocale": "en",
            "locales": {"en": {}, "nl": {"messages": {"other.title": "Andere"}}},
        }
        if root == source:
            locale["locales"]["nl"]["messages"]["notes.title"] = "Notes"
            locale["locales"]["nl"]["allowIdentical"] = ["notes.title"]
        write(root, "frontend/i18n.json", json.dumps(locale))
    write(
        target,
        "app/main.py",
        "def build():\n    modules = [login_module]\n    return create_app(modules)\n",
    )
    write(
        target,
        "control_plane/app_modules.py",
        "authority = ModuleAuthority.from_modules()\n",
    )
    write(
        target,
        "pyproject.toml",
        '[project]\ndependencies=["terp-cap-access","terp-core"]\n',
    )
    write(
        target,
        "frontend/package.json",
        json.dumps({"scripts": {"routes": "terp-routes"}}),
    )
    monkeypatch.setattr(transfer, "_run_npm", lambda argv, **kw: (0, ""))
    return source, bundle, target


def exported(project):
    source, bundle, target = project
    data, _ = transfer.export_plan(source, bundle, "notes")
    transfer._write(bundle, data)
    return bundle, target


def test_round_trip(project, capsys):
    source, bundle, target = project
    export = ["module", "export", "notes", str(bundle), "--root", str(source)]
    install = ["module", "add", str(bundle), "--root", str(target)]
    shared = write(source, "tests/conftest.py", "def app_client(): pass\n")
    write(source, "tests/test_notes_api.py", "def test_note(app_client): pass\n")
    original = snapshot(source)
    main(export)
    assert not bundle.exists()
    preview = json.loads(capsys.readouterr().out)
    assert not preview["apply"]
    assert preview["review"]["sharedFixtures"] == ["app_client"]
    main(export + ["--apply"])
    assert snapshot(source) == original
    assert "other.title" not in (bundle / "transfer.json").read_text()
    with pytest.raises(SystemExit, match="new directory"):
        main(export + ["--apply"])
    old = snapshot(target)
    main(install)
    assert old == snapshot(target)
    main(install + ["--apply"])
    for file in original:
        if "node_modules" not in file.parts and file.as_posix() not in (
            "frontend/i18n.json",
            shared.relative_to(source).as_posix(),
        ):
            assert (target / file).read_bytes() == original[file]
    assert "notes_module" in (target / "app/main.py").read_text()
    assert (
        "import notes as _notes"
        in (target / "control_plane/app_modules.py").read_text()
    )
    assert json.loads((target / "frontend/i18n.json").read_bytes())["locales"]["nl"][
        "messages"
    ] == {"notes.title": "Notes", "other.title": "Andere"}
    with pytest.raises(SystemExit, match="already exists"):
        main(install + ["--apply"])


def test_refuse_before_edit(project):
    bundle, target = exported(project)
    write(target, "pyproject.toml", "[project]\n")
    original = snapshot(target)
    with pytest.raises(ValueError, match="missing unit access"):
        transfer.add_plan(target, bundle)
    assert snapshot(target) == original
    write(bundle, "tests/test_notes_api.py", "changed")
    with pytest.raises(ValueError, match="changed"):
        transfer.add_plan(target, bundle)


@pytest.mark.parametrize(
    "file,issue",
    [
        ("app/modules/notes/../bad.py", "Unsafe"),
        ("tests/test_unrelated.py", "outside"),
        ("app/modules/notes/.git/config", "Unsafe"),
        ("frontend/src/modules/notes/a\\b", "Unsafe"),
        ("/absolute/example", "Unsafe"),
    ],
)
def test_refuse_external_files(tmp_path, file, issue):
    with pytest.raises(ValueError, match=issue):
        transfer._payload(tmp_path, "app", "notes", [file])


def test_defend_every_boundary(project):
    bundle, target = exported(project)
    other = target.parent / "link"
    other.symlink_to(bundle)
    with pytest.raises(ValueError, match="symbolic"):
        transfer.add_plan(target, other)
    (target / "tests").symlink_to(bundle)
    with pytest.raises(ValueError, match="symbolic"):
        transfer.add_plan(target, bundle)
    (target / "tests").unlink()
    write(target, "tests/test_notes_api.py", "mine")
    with pytest.raises(ValueError, match="overwrite"):
        transfer.add_plan(target, bundle)
    with pytest.raises(ValueError, match="Missing source"):
        transfer._payload(target, "app", "notes", [])
    info = json.loads((bundle / "transfer.json").read_text())
    write(bundle, "transfer.json", json.dumps(dict(info, package="wrong")))
    with pytest.raises(ValueError, match="Expected a module"):
        transfer.add_plan(target, bundle)


def test_missing_or_mismatched_metadata(project):
    source, _, target = project
    catalog = source / "frontend/i18n.json"
    incoming = transfer._locales(source, "notes")
    catalog.unlink()
    with pytest.raises(ValueError, match="i18n"):
        transfer._locales(source, "notes")
    for changed, issue in [
        (dict(incoming, sourceLocale="de"), "source locales"),
        (dict(incoming, locales={}), "locale sets"),
    ]:
        with pytest.raises(ValueError, match=issue):
            transfer._merge_locales(target, "notes", changed)
    incoming["locales"]["nl"]["messages"]["other.id"] = "bad"
    with pytest.raises(ValueError, match="translation"):
        transfer._merge_locales(target, "notes", incoming)


def test_preflight_wiring_and_mount():
    requirements = transfer._wiring(
        "module = ModuleSpec(name='notes', permissions=(READ,), emits=[WRITE], access=ModuleAccess(assignable=True))"
    )
    assert requirements == [
        "event_dispatcher",
        "module_rank_resolver",
        "permission_enforcer",
    ]
    for text, keys, issue in [
        (
            "modules = []\napp = create_app(modules)",
            requirements,
            "module_rank_resolver",
        ),
        ("modules = dynamic()", [], "explicit"),
        ("modules = [build()]", [], "computed"),
    ]:
        with pytest.raises(ValueError, match=issue):
            transfer._mount(text, "app", "notes", keys)


def test_rollback_on_failed_write(tmp_path):
    path = write(tmp_path, "app/main.py", "original")
    write(tmp_path, "tests/existing.py", "preserve")
    old = snapshot(tmp_path)
    with pytest.raises(FileExistsError):
        transfer._write(
            tmp_path,
            {
                "app/main.py": b"edit",
                "app/modules/new/test.py": b"new",
                "tests/existing.py": b"bad",
            },
        )
    assert snapshot(tmp_path) == old and path.read_text() == "original"
    assert not (tmp_path / "app/modules").exists()


def test_recheck_source_without_executing_it(project, monkeypatch):
    bundle, target = exported(project)
    unit = json.loads((bundle / "unit.json").read_text())
    files = json.loads((bundle / "transfer.json").read_text())["files"]

    def verify(**changes):
        transfer._verify_source(bundle, "app", dict(unit, **changes), files)

    with pytest.raises(ValueError, match="Undeclared"):
        verify(requires=[])
    with pytest.raises(ValueError, match="capability kinds"):
        verify(requiredKinds={})
    with pytest.raises(ValueError, match="inventory"):
        verify(tables=[])
    extra = write(
        bundle, "app/modules/notes/extra.py", "raise RuntimeError('must never import')"
    )
    with pytest.raises(ValueError, match="Unlisted"):
        verify()
    extra.unlink()
    write(bundle, "app/modules/notes/module.py", "module=ModuleSpec(name='wrong')\n")
    with pytest.raises(ValueError, match="wrong"):
        verify()
    write(
        target, "app/modules/existing/module.py", "module=ModuleSpec(name='existing')\n"
    )
    monkeypatch.setattr(transfer, "manifest", lambda root, report: unit)
    assert list(transfer._installed(target, "app"))[-1] == unit


@pytest.mark.parametrize(
    "body",
    [
        "modules = []\napp = create_app([login])",
        "modules = []\ncheck = current()\napp = custom_factory(modules)",
        "modules = []\ndef build(): return create_app(modules)",
        "modules = []\nmodules.clear()\napp = create_app(modules)",
        "if debug:\n    modules = []\napp = create_app(modules)",
        "modules = []\napp = create_app(modules)\nother = create_app(modules)",
        "modules = []\napp = create_app(modules)\ndef build(): return create_app([], permission_enforcer=other)",
        "modules = []\napp = create_app(modules, permission_enforcer=None)",
    ],
)
def test_preflight_validates_the_actual_mount(project, body, monkeypatch):
    bundle, target = exported(project)
    write(target, "app/main.py", body)
    old = snapshot(target)
    monkeypatch.setattr(
        transfer,
        "_wiring",
        lambda _: ["permission_enforcer"] if "permission_enforcer" in body else [],
    )
    with pytest.raises(ValueError, match="create_app"):
        transfer.add_plan(target, bundle)
    assert snapshot(target) == old


def test_mount_keyword_and_comment():
    text = "# notes_module is planned\nmodules = []\napp = create_app(specs=modules, permission_enforcer=check)"
    assert b"[notes_module," in transfer._mount(
        text, "app", "notes", ["permission_enforcer"]
    )
    assert transfer._wiring("module = ModuleSpec(permissions=(), emits=[])") == []


@pytest.mark.parametrize("file", ["unit.json", "transfer.json", "frontend/i18n.json"])
def test_add_rejects_duplicate_members_before_writing(project, file):
    bundle, target = exported(project)
    path = (target if file.startswith("frontend/") else bundle) / file
    path.write_text('{"extra":1,"extra":2,' + path.read_text()[1:])
    old = snapshot(target)
    with pytest.raises(ValueError, match="Duplicate"):
        transfer.add_plan(target, bundle)
    assert snapshot(target) == old


@pytest.mark.parametrize(
    "value,issue", [([], "Invalid transfer"), ({}, "Translation inventory")]
)
def test_bad_translation_inventory(project, value, issue):
    bundle, target = exported(project)
    info = json.loads((bundle / "transfer.json").read_text())
    write(bundle, "transfer.json", json.dumps(dict(info, locales=value)))
    with pytest.raises(ValueError, match=issue):
        transfer.add_plan(target, bundle)


@pytest.mark.parametrize("command", ["terp-routes", "terp-routes --require-params"])
def test_frontend_collision_stops_add_before_files_change(project, monkeypatch, command):
    bundle, target = exported(project)
    write(target, "frontend/package.json", json.dumps({"scripts": {"routes": command}}))
    calls = []

    def collision(argv, **kwargs):
        calls.append((argv, kwargs["cwd"]))
        return (2, "Path / already owned by home")

    monkeypatch.setattr(transfer, "_run_npm", collision)
    before = snapshot(target)
    with pytest.raises(SystemExit, match="already owned by home"):
        main(["module", "add", str(bundle), "--root", str(target), "--apply"])
    assert snapshot(target) == before
    assert calls == [
        (
            [
                "npm",
                "--prefix",
                "frontend",
                "--ignore-scripts",
                "run",
                "routes",
                "--",
                "--check-add",
                str(bundle / "frontend/src/modules/notes/module.tsx"),
            ],
            target,
        )
    ]


def test_route_check_needs_a_single_manifest_and_the_standard_parser(project):
    source, bundle, target = project
    with pytest.raises(ValueError, match="one frontend manifest"):
        transfer._check_routes(target, bundle, "notes", {})
    write(target, "frontend/package.json", '{"scripts":{"routes":"custom"}}')
    with pytest.raises(ValueError, match="custom frontend"):
        transfer._check_routes(
            target, bundle, "notes", {"frontend/src/modules/notes/module.ts": b""}
        )


def test_realtime_is_a_frontend_review_item_not_a_backend_requirement(project):
    source, bundle, target = project
    client = "frontend/src/modules/notes/Notices.tsx"
    write(source, client, 'import { useRealtimeChannel } from "@terpjs/react-core";')
    report = transfer.inspect_module(source, "notes")
    report["frontend"].append(client)
    data, review = transfer.export_plan(source, bundle, "notes")
    assert review["realtimeClients"] == [client]
    assert "realtime" not in json.loads(data["unit.json"])["requires"]
    transfer._write(bundle, data)
    _, preview = transfer.add_plan(target, bundle)
    assert preview["realtimeClients"] == [client]


def test_verify_uses_real_export_and_preview_in_separate_apps(project, monkeypatch, capsys):
    import subprocess

    source, bundle, target = project
    before = [snapshot(root) for root in (source, target)]
    calls = []

    def export(argv, **kwargs):
        calls.append((argv, kwargs))
        path = argv[argv.index("notes") + 1]
        main(["module", "export", "notes", path, "--apply", "--root", str(source)])
        capsys.readouterr()
        return subprocess.CompletedProcess(argv, 0)

    monkeypatch.setattr(subprocess, "run", export)
    main(["module", "verify", "notes", "--root", str(source), "--portable", str(target)])
    report = json.loads(capsys.readouterr().out)
    assert report["status"] == "preflight-only"
    assert report["module"] == "notes"
    assert "frontend/src/modules/notes/module.tsx" in report["files"]
    assert "app/main.py" in report["files"]
    assert report["review"]["order"] == ["access", "notes"]
    assert report["review"]["regenerate"] == ["openapi.json"]
    assert [snapshot(root) for root in (source, target)] == before
    (argv, kwargs), = calls
    assert "-I" in argv and "-B" in argv and kwargs["cwd"] == source
    from pathlib import Path
    assert not Path(argv[argv.index("notes") + 1]).exists()


def test_verify_refuses_to_claim_success_after_export_failure(project, monkeypatch):
    import subprocess

    source, _, target = project
    args = ["module", "verify", "notes", "--root", str(source), "--portable"]
    with pytest.raises(SystemExit, match="different"):
        main(args + [str(source)])
    with pytest.raises(SystemExit, match="directory"):
        main(args + [str(target / "absent")])
    monkeypatch.setattr(
        subprocess, "run",
        lambda *args, **kw: subprocess.CompletedProcess(args, 1, stderr="No such module"),
    )
    with pytest.raises(SystemExit, match="No such module"):
        main(args + [str(target)])

def test_refuse_different_framework_release(project):
    bundle, target = exported(project)
    write(target, "pyproject.toml", '[project]\ndependencies=["terp-cap-access","terp-core==0.0.1"]\n')
    original = snapshot(target)
    with pytest.raises(ValueError, match="terp-core"):
        transfer.add_plan(target, bundle)
    assert snapshot(target) == original


def test_skip_inactive_dependency_and_recognize_normalized_names(project):
    bundle, target = exported(project)
    write(target, "pyproject.toml", """[project]
dependencies = ["terp-cap-access; python_version < '2'", "terp-core"]
""")
    before = snapshot(target)
    with pytest.raises(ValueError, match="missing unit access"):
        transfer.add_plan(target, bundle)
    assert snapshot(target) == before
    write(target, "pyproject.toml", '[project]\ndependencies=["Terp_cap_Access"]\n')
    assert transfer.add_plan(target, bundle)[1]["order"] == ["access", "notes"]


def test_preview_stops_if_the_installed_capability_is_missing(project, monkeypatch):
    from terp.cli import module_compatibility as check

    bundle, target = exported(project)
    for versions, issue in [
        ({}, "Install terp-core"),
        ({"terp-core": "1", "terp-cli": "2"}, "Installed terp-cli"),
        ({"terp-core": "1"}, "Install terp-cap-access"),
    ]:
        monkeypatch.setattr(check, "installed_terp_versions", lambda: versions)
        with pytest.raises(ValueError, match=issue):
            transfer.add_plan(target, bundle)


@pytest.mark.parametrize("side", ["producer", "receiver"])
@pytest.mark.parametrize("package", ["@terpjs/contract", "@terpjs/react-core"])
def test_frontend_installation_must_match_the_active_release(project, side, package):
    source, bundle, target = project
    root = source if side == "producer" else target
    file = root / "frontend/node_modules" / package / "package.json"
    if root == target:
        exported(project)
    for broken in [None, {"name": "other"}, {"name": package, "version": "0.0.0"}]:
        if broken is None:
            file.unlink()
        else:
            file.write_text(json.dumps(broken))
        before = snapshot(target)
        with pytest.raises(ValueError, match=package):
            if root == target:
                transfer.add_plan(target, bundle)
            else:
                transfer.export_plan(source, bundle, "notes")
        assert snapshot(target) == before


def test_receiver_checks_the_transfer_record_and_does_not_trust_preview_text(project):
    bundle, target = exported(project)
    path = bundle / "transfer.json"
    meta = json.loads(path.read_text())
    actual = meta.pop("compatibility")
    assert actual["terp-core"] == actual["@terpjs/contract"] == actual["@terpjs/react-core"]
    before = snapshot(target)
    path.write_text(json.dumps(meta))
    with pytest.raises(ValueError, match="Re-export"):
        transfer.add_plan(target, bundle)
    meta["compatibility"] = {"terp-core": "0.0.1"}
    path.write_text(json.dumps(meta))
    with pytest.raises(ValueError, match="Align releases"):
        transfer.add_plan(target, bundle)
    meta["compatibility"] = actual
    meta["review"]["compatibility"] = {}
    path.write_text(json.dumps(meta))
    assert transfer.add_plan(target, bundle)[1]["compatibility"] == actual
    assert snapshot(target) == before


def test_backend_only_needs_no_node_installation(tmp_path):
    from terp.cli.module_compatibility import compatibility

    assert compatibility(tmp_path, tmp_path / "pyproject.toml", False) == {
        "terp-core": version("terp-core")
    }


def test_same_named_app_module_cannot_supply_a_capability(project, monkeypatch):
    bundle, target = exported(project)
    write(target, "pyproject.toml", "[project]\n")
    monkeypatch.setattr(
        transfer,
        "_installed",
        lambda *_: iter([dict(schemaVersion=1, name="access", kind="module")]),
    )
    before = snapshot(target)
    with pytest.raises(SystemExit, match="capability access"):
        main(["module", "add", str(bundle), "--root", str(target), "--apply"])
    assert snapshot(target) == before


def test_add_requires_actual_mounts_for_spec_requires(project, monkeypatch):
    source, _, target = project
    report = transfer.inspect_module(source, "notes")
    report["edges"] = [
        {
            "kind": "requires",
            "from": {"module": "notes"},
            "to": {"module": "stockrooms"},
        }
    ]
    bundle, _ = exported(project)
    original = transfer._installed

    def installed(*args):
        yield from original(*args)
        yield dict(schemaVersion=1, kind="module", name="stockrooms")

    monkeypatch.setattr(transfer, "_installed", installed)
    before = snapshot(target)
    with pytest.raises(SystemExit, match="mount.*stockrooms"):
        main(["module", "add", str(bundle), "--root", str(target), "--apply"])
    assert before == snapshot(target)
