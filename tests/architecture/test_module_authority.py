"""One reviewed file per module, registered only by its app (ADR 0243)."""

import pytest

from terp.arch.rules.authz import check_policy_refs_resolve
from terp.arch.rules.operations import check_operations_reference_catalog
from terp.cli.scaffold import new_module


@pytest.mark.parametrize(
    "check,reference",
    [
        (check_policy_refs_resolve, "Policy(read={})"),
        (check_policy_refs_resolve, "require_permission(permission={})"),
        (check_operations_reference_catalog, "operation(definition={})"),
        (check_operations_reference_catalog, "build_crud_router(list_operation={})"),
    ],
)
@pytest.mark.parametrize(
    "binding,expr",
    [
        ("from control_plane.modules.{} import READ as grant", "grant"),
        ("from control_plane.modules import {} as grants", "grants.READ"),
        ("import control_plane.modules.{} as grants", "grants.READ"),
        ("import control_plane.modules.{}", "control_plane.modules.{}.READ"),
    ],
)
def test_registry_references_resolve_in_the_imported_file(
    tmp_path, check, reference, binding, expr
):
    folder = tmp_path / "control_plane/modules"
    folder.mkdir(parents=True)
    (folder / "orders.py").write_text("READ = declared\n")
    (folder / "notes.py").write_text("OTHER = declared\n")
    app = tmp_path / "app"
    app.mkdir()
    for module in ("notes", "orders", "absent"):
        (app / "router.py").write_text(
            binding.format(module) + "\n" + reference.format(expr.format(module)) + "\n"
        )
        result = check(app)
        if module == "orders":
            assert not result
        else:
            (issue,) = result
            assert module + ".py" in issue.message and "READ" in issue.message


@pytest.mark.parametrize("name", ["_", "_2fa", "__init__"])
def test_private_module_never_writes_files(tmp_path, name):
    with pytest.raises(SystemExit, match=f"{name}.*underscore"):
        new_module(name, root=tmp_path)
    assert not list(tmp_path.iterdir())


def test_explicit_sets_and_catalog_refusals():
    from types import ModuleType

    from terp.core import ModuleAuthority, OperationCatalog, OperationDefinition

    file = ModuleType("control_plane.modules.orders")
    assert ModuleAuthority.from_modules() == ModuleAuthority()
    with pytest.raises(ValueError, match="ORDERS_OPERATIONS"):
        ModuleAuthority.from_modules(file)
    file.ORDERS_OPERATIONS = ("orders.list",)
    with pytest.raises(ValueError, match="OperationDefinition"):
        ModuleAuthority.from_modules(file)
    order = OperationDefinition("orders.list", "List orders")
    file.ORDERS_OPERATIONS = (order,)
    file.ORDERS_JOBS = file.ORDERS_EVENTS = file.ORDERS_PERMISSIONS = (
        file.ORDERS_SCHEDULES
    ) = ()
    assert ModuleAuthority.from_modules(file).operations == (order,)
    for invalid in [
        (file, file),
        (ModuleType("app.modules.orders"),),
        (ModuleType("control_plane.modules.__init__"),),
    ]:
        with pytest.raises(ValueError, match="Register"):
            ModuleAuthority.from_modules(*invalid)
    with pytest.raises(ValueError, match="orders.list"):
        OperationCatalog((order, *ModuleAuthority.from_modules(file).operations))


def test_the_caps_that_publish_jobs_export_their_whole_set():
    from terp.capabilities import leases, mail, sync, webhooks

    assert leases.LEASES_JOBS == (leases.LEASE_REAP,)
    assert mail.MAIL_JOBS == (mail.MAIL_SEND,)
    assert sync.SYNC_JOBS == (sync.SYNC_PULL, sync.SYNC_PUSH)
    assert webhooks.WEBHOOKS_JOBS == (webhooks.WEBHOOK_DELIVER,)


def test_scaffold_registers_operations_once_and_preserves_a_custom_catalog(tmp_path):
    import shutil
    import sys
    from pathlib import Path

    from terp.cli.decisions import run_python

    cp = tmp_path / "control_plane"
    cp.mkdir()
    (cp / "__init__.py").touch()
    template = Path(__file__).parents[2] / "template/project/control_plane"
    shutil.copyfile(template / "app_modules.py", cp / "app_modules.py")
    (cp / "operations.py").write_text("# owned by template\n")
    for name in ("operations", "orders"):
        files = new_module(name, root=tmp_path)
        assert cp / "modules" / (name + ".py") in files
        for file in files:
            compile(file.read_text(), str(file), "exec")
    assert (cp / "operations.py").read_text() == "# owned by template\n"
    assert not check_operations_reference_catalog(tmp_path / "app")
    done = run_python(
        tmp_path,
        "-c",
        """\
from control_plane.app_modules import authority
from terp.core import ControlPlane, OperationCatalog, create_app
from app.modules.operations.module import module as a
from app.modules.orders.module import module as b
assert len(authority.operations) == 10
app = create_app([a, b], control_plane=ControlPlane(operations=OperationCatalog(authority.operations)))
assert len({op.id for op in authority.operations}) == 10
""",
    )
    assert done.returncode == 0, (sys.version, done.stderr)


@pytest.mark.parametrize(
    "old", ["", "_orders", "_orders,", "\n    _orders  # keep\n", "\n    _orders,\n"]
)
def test_scaffold_preserves_hand_written_arguments(old):
    from terp.cli.scaffold_authority import registration

    before = f"authority = ModuleAuthority.from_modules({old})\n"
    result = registration(before, "notes")
    assert result.count("_notes") == 2
    assert result.count("_orders") == old.count("_orders")
    assert ("# keep" in result) == ("# keep" in old)


def test_scaffold_does_not_overwrite_authority(tmp_path):
    from terp.cli.scaffold_authority import registration

    for source in (
        "authority = custom()\n",
        "from registry import grant as _orders\n",
        "authority = ModuleAuthority.from_modules(_orders)\n",
    ):
        with pytest.raises(SystemExit, match="app_modules.py"):
            registration(source, "orders")
    cp = tmp_path / "control_plane"
    (cp / "modules").mkdir(parents=True)
    (cp / "app_modules.py").touch()
    file = cp / "modules/orders.py"
    file.write_text("KEEP = 42\n")
    with pytest.raises(SystemExit, match="orders.py"):
        new_module("orders", root=tmp_path)
    assert file.read_text() == "KEEP = 42\n"
    assert not (tmp_path / "app").exists()


def test_package_reexport(tmp_path):
    registry = tmp_path / "control_plane/auth"
    registry.mkdir(parents=True)
    (registry / "__init__.py").write_text("from .billing import READ\n")
    app = tmp_path / "app"
    app.mkdir()
    (app / "router.py").write_text(
        "from control_plane.auth import READ\nrequire_permission(READ)\n"
    )
    assert not check_policy_refs_resolve(app)


def test_migration_preview_preserves_ids_and_existing_imports(tmp_path, capsys):
    from terp.cli import main
    from terp.cli.decisions import run_python

    cp = tmp_path / "control_plane"
    cp.mkdir()
    (cp / "__init__.py").touch()
    source = cp / "app_operations.py"
    source.write_text(
        "from terp.core import OperationDefinition\n"
        "READ = OperationDefinition('notes.read', 'Read')  # preserved\n"
        "OTHER = OperationDefinition(id='tasks.list', label='Tasks')\n"
        "WRITE = OperationDefinition(\n    id='notes.write', label='Write'\n)\n"
        "APP_OPERATIONS: tuple = (WRITE, OTHER, READ)\n"
    )
    command = ["module", "migrate", "notes", "--root", str(tmp_path)]
    with pytest.raises(SystemExit, match="Update the project template"):
        main(command)
    (cp / "modules").mkdir()
    (cp / "modules/__init__.py").touch()
    (cp / "app_modules.py").write_text(
        "from terp.core import ModuleAuthority\nauthority = ModuleAuthority.from_modules()\n"
    )
    files = {f: f.read_bytes() for f in cp.rglob("*.py")}
    main(command)
    assert "control_plane/modules/notes.py" in capsys.readouterr().out
    assert {f: f.read_bytes() for f in cp.rglob("*.py")} == files
    main(command + ["--apply"])
    assert "# preserved" in (cp / "modules/notes.py").read_text()
    done = run_python(
        tmp_path,
        "-c",
        """\
from control_plane.app_operations import READ, WRITE, OTHER, APP_OPERATIONS
from control_plane.app_modules import authority
from control_plane.modules import notes
assert (READ, WRITE) == (notes.READ, notes.WRITE)
assert APP_OPERATIONS == (OTHER,)
assert authority.operations == (WRITE, READ)
""",
    )
    assert done.returncode == 0, done.stderr
    with pytest.raises(SystemExit, match="overwrite"):
        main(command + ["--apply"])
    (cp / "modules/tasks.py").symlink_to(source)
    with pytest.raises(SystemExit, match="symbolic"):
        main(["module", "migrate", "tasks", "--root", str(tmp_path), "--apply"])


@pytest.mark.parametrize(
    "source,issue",
    [
        ("APP_OPERATIONS = dynamic()", "tuple"),
        ("APP_OPERATIONS = ()", "No registered"),
        (
            "A = OperationDefinition('notes.a', label())\nAPP_OPERATIONS = (A,)",
            "literal",
        ),
        (
            "A = OperationDefinition('notes.a', 'A'); start()\nAPP_OPERATIONS = (A,)",
            "own line",
        ),
        (
            "A = OperationDefinition('notes.a', 'A')\nCOPY = (A,)\nAPP_OPERATIONS = (A,)",
            "unambiguously",
        ),
    ],
)
def test_migration_refuses_custom_catalogs(source, issue):
    from terp.cli.module_commands import _split

    with pytest.raises(ValueError, match=issue):
        _split(source, "notes")


def test_scaffold_refuses_symlinked_registry(tmp_path):
    cp = tmp_path / "control_plane"
    cp.mkdir()
    (cp / "app_modules.py").symlink_to(tmp_path / "other.py")
    with pytest.raises(SystemExit, match="symbolic link"):
        new_module("notes", root=tmp_path)
    assert not (tmp_path / "app").exists()


def test_import_of_missing_permissions_registry_still_fails_without_a_policy(tmp_path):
    app = tmp_path / "app"
    app.mkdir()
    (app / "router.py").write_text("import control_plane.permissions as grants\n")
    (finding,) = check_policy_refs_resolve(app)
    assert "control_plane/permissions.py" in finding.message


def test_unrelated_local_import_cannot_redirect_a_registry_check(tmp_path):
    registry = tmp_path / "control_plane/modules"
    registry.mkdir(parents=True)
    (registry / "orders.py").write_text("READ = declared\n")
    (registry / "notes.py").write_text("OTHER = declared\n")
    app = tmp_path / "app"
    app.mkdir()
    (app / "router.py").write_text(
        "from control_plane.modules import notes as reg\n"
        "@operation(reg.READ)\n"
        "def view(): pass\n"
        "def other():\n"
        "    from control_plane.modules import orders as reg\n"
        "    return require_permission(reg.READ)\n"
        "def third():\n"
        "    from elsewhere import reg\n"
        "from control_plane.modules import orders as reg\n"
        "operation(reg.READ)\n"
    )
    (issue,) = check_operations_reference_catalog(app)
    assert "notes.py" in issue.message
    assert not check_policy_refs_resolve(app)


@pytest.mark.parametrize("name", ["Orders", "café", "orderItems"])
def test_scaffold_refuses_names_the_manifest_cannot_encode(tmp_path, name):
    with pytest.raises(SystemExit, match="lowercase"):
        new_module(name, root=tmp_path)
    assert not list(tmp_path.iterdir())


def test_empty_old_template_migrates_once_without_inventing_operations(tmp_path):
    from terp.cli import main

    cp = tmp_path / "control_plane"
    (cp / "modules").mkdir(parents=True)
    (cp / "app_modules.py").write_text("authority = ModuleAuthority.from_modules()\n")
    old = "from terp.core import OperationDefinition\nAPP_OPERATIONS: tuple[OperationDefinition, ...] = ()\n"
    (cp / "app_operations.py").write_text(old)
    module = tmp_path / "app/modules/orders/module.py"
    module.parent.mkdir(parents=True)
    module.write_text("module = ModuleSpec(name='orders')\n")
    main(["module", "migrate", "orders", "--root", str(tmp_path), "--apply"])
    assert "ORDERS_OPERATIONS = ()" in (cp / "modules/orders.py").read_text()
    assert (cp / "app_operations.py").read_text() == old
    assert (cp / "app_modules.py").read_text().count("_orders") == 2


def test_migration_refuses_an_annotation_that_cannot_move(tmp_path):
    from terp.cli.module_commands import _split

    with pytest.raises(ValueError, match="annotation"):
        _split(
            "from elsewhere import Op\nA: Op = OperationDefinition('notes.get','get')\nAPP_OPERATIONS=(A,)\n",
            "notes",
        )


def test_scaffold_preflights_every_path_before_registering(tmp_path):
    cp = tmp_path / "control_plane"
    cp.mkdir()
    original = "authority = ModuleAuthority.from_modules()\n"
    (cp / "app_modules.py").write_text(original)
    (tmp_path / "tests").write_text("not a directory")
    with pytest.raises((SystemExit, OSError)):
        new_module("notes", root=tmp_path)
    assert not (tmp_path / "app").exists()
    assert not (cp / "modules/notes.py").exists()
    assert (cp / "app_modules.py").read_text() == original


def test_module_write_restores_both_new_files_and_shared_edits(tmp_path, monkeypatch):
    from terp.cli import module_files

    a, b = tmp_path / "catalog", tmp_path / "mount"
    a.write_bytes(b"original")
    b.write_bytes(b"unchanged")
    original_replace = module_files.os.replace

    def fail_second(source, target):
        if target == b:
            raise OSError("injected write failure")
        original_replace(source, target)

    monkeypatch.setattr(module_files.os, "replace", fail_second)
    files = {a: b"replaced", b: b"later", tmp_path / "new/child/source.py": b"file"}
    with pytest.raises(OSError, match="injected"):
        module_files.apply_files(tmp_path, files, shared={a, b})
    assert {path.name: path.read_bytes() for path in tmp_path.iterdir()} == {
        "catalog": b"original",
        "mount": b"unchanged",
    }
    with pytest.raises(FileExistsError, match="overwrite"):
        module_files.apply_files(tmp_path, files)
    with pytest.raises(ValueError, match="unsafe"):
        module_files.apply_files(tmp_path, {tmp_path / "../elsewhere": b"file"})


@pytest.mark.parametrize(
    "old",
    [
        "(_orders)",
        "((_orders)),",
        "\n    (\n        _orders  # keep\n    )\n",
        "_é, (_orders)",
    ],
)
def test_scaffold_grouped_name_is_still_one_registry_per_argument(old):
    import ast
    from terp.cli.scaffold_authority import registration

    before = f"authority = ModuleAuthority.from_modules({old})\n"
    result = registration(before, "notes")

    def arguments(text):
        return [ast.unparse(arg) for arg in ast.parse(text).body[-1].value.args]

    assert arguments(result) == [*arguments(before), "_notes"]
    assert result.count("# keep") == old.count("# keep")


def test_mkdir_failure_rolls_back_only_directories_that_were_created(
    tmp_path, monkeypatch
):
    from pathlib import Path
    from terp.cli.module_files import apply_files

    mkdir = Path.mkdir
    leaf = tmp_path / "nested/last"

    def fail(path, *args, **kwargs):
        if path == leaf:
            raise OSError("no space")
        return mkdir(path, *args, **kwargs)

    monkeypatch.setattr(Path, "mkdir", fail)
    with pytest.raises(OSError, match="no space"):
        apply_files(
            tmp_path, {tmp_path / "app/new/a.py": b"data", leaf / "b.py": b"data"}
        )
    assert not list(tmp_path.iterdir())


def test_rollback_reports_cleanup_failure_and_continues(tmp_path, monkeypatch):
    from pathlib import Path
    from terp.cli.module_files import apply_files

    mkdir = Path.mkdir

    def fail(path, *args, **kwargs):
        if path.name == "last":
            (path.parent / "other").write_text("preserve")
            raise OSError("no space")
        return mkdir(path, *args, **kwargs)

    monkeypatch.setattr(Path, "mkdir", fail)
    with pytest.raises(OSError, match="no space") as caught:
        apply_files(tmp_path, {tmp_path / "one/a": b"x", tmp_path / "two/last/b": b"y"})
    assert (tmp_path / "two/other").read_text() == "preserve"
    assert not (tmp_path / "one").exists()
    assert "two" in caught.value.__notes__[0]


@pytest.mark.parametrize(
    "kind", ["OPERATIONS", "PERMISSIONS", "EVENTS", "JOBS", "SCHEDULES"]
)
def test_split_preserves_public_constant_names(kind):
    from terp.cli.module_commands import _split

    name = "NOTES_" + kind
    with pytest.raises(ValueError, match=name):
        _split(
            f"{name} = OperationDefinition('notes.read','Read')\nAPP_OPERATIONS = ({name},)\n",
            "notes",
        )


@pytest.mark.parametrize(
    "check,call",
    [
        (check_policy_refs_resolve, "require_permission(reg.READ)"),
        (check_operations_reference_catalog, "operation(definition=reg.READ)"),
    ],
)
def test_method_globals_skip_class_bindings_and_annotations_are_not_values(
    tmp_path, check, call
):
    folder = tmp_path / "control_plane/modules"
    folder.mkdir(parents=True)
    (folder / "orders.py").write_text("READ: Permission = declared\n")
    (folder / "notes.py").write_text("READ: Permission\n")
    app = tmp_path / "app"
    app.mkdir()
    (app / "router.py").write_text(
        "from control_plane.modules import notes as reg\n"
        f"{call}\n"
        "class Route:\n"
        "    from control_plane.modules import orders as reg\n"
        f"    def show(self, default={call}):\n"
        f"        return {call}\n"
    )
    issues = check(app)
    assert len(issues) == 2 and all("notes.py" in issue.message for issue in issues)


def test_registry_resolves_unpacking_and_ignores_dynamic_callees(tmp_path):
    import ast
    from terp.arch.rules._registry import Registry

    plane = tmp_path / "control_plane"
    plane.mkdir()
    (plane / "permissions.py").write_text("READ, WRITE = grants\n")
    root = tmp_path / "app"
    tree = ast.parse("from control_plane import permissions as p\np.READ\nget().WRITE")
    registry = Registry(root, tree)
    assert registry.problem(tree.body[1].value) is None
    assert registry.problem(tree.body[2].value) is None


def test_scaffold_exposes_failed_cleanup(tmp_path, monkeypatch):
    from terp.cli import module_files

    def fail(*args, **kwargs):
        error = OSError("no space")
        error.add_note("Could not roll back one")
        raise error

    monkeypatch.setattr(module_files, "apply_files", fail)
    with pytest.raises(SystemExit, match="Could not roll back one"):
        new_module("notes", root=tmp_path)


def test_module_authority_adds_each_module_set_to_the_catalogs_the_app_passes() -> None:
    """The template passes module_authority alone, so an app's own catalogs survive an update.

    Earlier guides had an app put its job catalog on the ControlPlane call itself, in the
    template-owned file. Module sets are added to whatever catalogs the call carries, and a
    definition the app already spliced in by hand is the same object, so it is not added twice.
    """
    from pydantic import BaseModel
    from terp.core import (
        EDITOR,
        ControlPlane,
        EventCatalog,
        EventDefinition,
        JobCatalog,
        JobDefinition,
        Misfire,
        ModuleAuthority,
        Permission,
        PermissionModel,
        ScheduleCatalog,
        ScheduleDefinition,
    )

    class Payload(BaseModel):
        pass

    def handler(context: object, payload: object) -> None:
        return None

    app_job = JobDefinition(name="app.sweep", payload_schema=Payload, handler=handler)
    module_job = JobDefinition(name="notes.reindex", payload_schema=Payload, handler=handler)
    module_event = EventDefinition(name="notes.changed", payload_schema=Payload)
    module_permission = Permission("notes.write", min_role=EDITOR)
    module_schedule = ScheduleDefinition(
        name="notes.nightly", job=module_job, cron="0 2 * * *", misfire=Misfire.SKIP
    )
    authority = ModuleAuthority(
        operations=(),
        permissions=(module_permission,),
        events=(module_event,),
        jobs=(module_job,),
        schedules=(module_schedule,),
    )

    plane = ControlPlane(module_authority=authority, jobs=JobCatalog((app_job,)))
    assert plane.jobs.jobs == (app_job, module_job)
    assert plane.events.events == (module_event,)
    assert plane.schedules.schedules == (module_schedule,)
    assert tuple(plane.permissions.permissions) == (module_permission,)

    spliced = ControlPlane(
        module_authority=authority,
        permissions=PermissionModel(permissions=(module_permission,)),
        events=EventCatalog((module_event,)),
        jobs=JobCatalog((app_job, module_job)),
        schedules=ScheduleCatalog((module_schedule,)),
    )
    assert spliced.jobs.jobs == (app_job, module_job)
    assert spliced.events.events == (module_event,)
    assert spliced.schedules.schedules == (module_schedule,)
    assert tuple(spliced.permissions.permissions) == (module_permission,)

    assert ControlPlane(jobs=JobCatalog((app_job,))).jobs.jobs == (app_job,)


def test_the_template_control_plane_call_sets_no_catalog_an_app_sets() -> None:
    """`copier update` merges this template-owned call with the app's edits to it.

    Earlier guides had an app add `jobs=job_catalog` (and its own events, schedules or
    permissions) to this call. A template line setting the same keyword merges cleanly
    beside the app's and repeats the keyword, so the app no longer imports. Module sets
    arrive through `module_authority` instead.
    """
    import pathlib
    import re

    template = (
        pathlib.Path(__file__).resolve().parents[2]
        / "template/project/control_plane/__init__.py.jinja"
    ).read_text(encoding="utf-8")
    call = template[template.index("control_plane = ControlPlane(") :]
    keywords = re.findall(r"^    ([a-z_]+)=", call[: call.index("\n)\n")], re.MULTILINE)
    assert "module_authority" in keywords
    assert not {"events", "jobs", "schedules"} & set(keywords)
    assert "    permissions=PermissionModel.default(),\n" in call
