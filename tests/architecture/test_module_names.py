"""ADR 0243. Reject the same drift in the source tree and at composition."""

from types import ModuleType, SimpleNamespace

import pytest


@pytest.mark.parametrize(
    "change", ["spec", "registry", "migration", "operation", "table", "valid"]
)
def test_name_agreement_at_build_and_boot(tmp_path, change):
    from terp.arch import check_module_names_match
    from terp.core import ControlPlane, ModuleSpec, OperationDefinition
    from terp.core.module_names import ModuleOwnership

    name = "memo" if change == "spec" else "notes"
    registry = "memo" if change == "registry" else "notes"
    label = "memo" if change == "migration" else "notes"
    operation = "memo.create" if change == "operation" else "notes.create"
    table = "memo__note" if change == "table" else "notes__note"
    app = tmp_path / "app"
    folder = app / "modules/notes"
    folder.mkdir(parents=True)
    (folder / "module.py").write_text(
        f"from control_plane.modules import {registry} as registry\n"
        f'module = ModuleSpec(name="{name}", ownership=ModuleOwnership(__package__, registry, migration_label="{label}"))\n'
    )
    (folder / "models.py").write_text(f'class Note:\n    __tablename__ = "{table}"\n')
    plane = tmp_path / "control_plane/modules"
    plane.mkdir(parents=True)
    (plane / f"{registry}.py").write_text(
        f'CREATE = OperationDefinition("{operation}", "Create")\n'
        f"{registry.upper()}_OPERATIONS = (CREATE,)\n"
    )
    file = ModuleType(f"control_plane.modules.{registry}")
    setattr(
        file,
        f"{registry.upper()}_OPERATIONS",
        (OperationDefinition(operation, "Create"),),
    )
    spec = ModuleSpec(
        name=name,
        ownership=ModuleOwnership("app.modules.notes", file, migration_label=label),
        services=(SimpleNamespace(model=SimpleNamespace(__tablename__=table)),),
    )
    built = [v.message for v in check_module_names_match(app)]
    boot = ControlPlane().validation_errors([spec])
    for errors in (built, boot):
        if change == "valid":
            assert not errors
        else:
            assert errors and "memo" in errors[0] and "notes" in errors[0]


def test_boot_reports_job_mismatch_with_the_other_declarations():
    from uuid import uuid4

    from terp.core import (
        BaseSchema,
        ControlPlane,
        JobCatalog,
        JobDefinition,
        Policy,
        ModuleSpec,
        create_app,
    )
    from terp.core.module_names import ModuleOwnership

    def send(context, payload):
        pass

    registry = ModuleType("control_plane.modules.notes")
    ownership = ModuleOwnership("app.modules.notes", registry, "notes")
    job = JobDefinition("notes.send", BaseSchema, send)
    registry.NOTES_JOBS = (job,)
    spec = ModuleSpec(name="notes", ownership=ownership, policy=Policy.default())
    plane = ControlPlane(jobs=JobCatalog((job,)), job_system_actor_id=uuid4())
    create_app([spec], control_plane=plane)
    registry.NOTES_JOBS = (JobDefinition("tasks.send", BaseSchema, send),)
    with pytest.raises(RuntimeError, match=r"tasks.send.*notes"):
        create_app([spec], control_plane=plane)


def test_invalid_ownership_and_exception_list():
    from terp.core.module_names import ModuleOwnership

    registry = ModuleType("wrong._notes")
    registry.LEGACY_TABLES = ["note"]
    problems = ModuleOwnership(
        "app.modules._notes", registry, "_notes"
    ).validation_errors("_notes", [])
    assert len(problems) == 3
    assert "public identifier" in problems[0]
    assert "control_plane.modules" in problems[1]
    assert "LEGACY_TABLES" in problems[2]


@pytest.mark.parametrize(
    "table,ok",
    [
        ("sales_order__line", False),
        ("sales_order_line", False),
        ("sales__", False),
        ("sales__line", True),
        ("sale", True),
    ],
)
def test_new_table_separator_and_old_history(tmp_path, table, ok):
    from terp.arch import check_module_names_match
    from terp.core.module_names import ModuleOwnership

    directory = tmp_path / "app/modules/sales"
    versions = directory / "migrations/versions"
    versions.mkdir(parents=True)
    (versions / "create.py").write_text("def upgrade():\n    op.create_table('sale')\n")
    (directory / "module.py").write_text(
        "from control_plane.modules import sales\n"
        "module = ModuleSpec(name='sales', ownership=ModuleOwnership(__package__, sales, migration_label='sales'))\n"
    )
    (directory / "models.py").write_text(
        f"class Sale:\n    __tablename__ = {table!r}\n"
    )
    plane = tmp_path / "control_plane/modules"
    plane.mkdir(parents=True)
    registry = ModuleType("control_plane.modules.sales")
    registry.LEGACY_TABLES = ("sale",) if table == "sale" else ()
    (plane / "sales.py").write_text(f"LEGACY_TABLES = {registry.LEGACY_TABLES!r}\n")
    service = SimpleNamespace(model=SimpleNamespace(__tablename__=table))
    owner = ModuleOwnership("app.modules.sales", registry, "sales")
    assert bool(check_module_names_match(tmp_path / "app")) != ok
    assert bool(owner.validation_errors("sales", [service])) != ok


def test_bad_registry_source(tmp_path):
    from terp.arch import check_module_names_match

    module = tmp_path / "app/modules/_notes/module.py"
    module.parent.mkdir(parents=True)
    module.write_text("module = ModuleSpec(name='_notes')\n")
    plane = tmp_path / "control_plane/modules/_notes.py"
    plane.parent.mkdir(parents=True)
    plane.write_text("LEGACY_TABLES = ['note']\n")

    def issues():
        return " ".join(v.message for v in check_module_names_match(tmp_path / "app"))

    errors = issues()
    assert "underscore" in errors and "ownership" in errors and "tuple" in errors
    module.write_text(
        "module = ModuleSpec(name='_notes', ownership=ModuleOwnership('bad', registry))\n"
    )
    plane.write_text("LEGACY_TABLES = ('removed',)\n")
    errors = issues()
    assert (
        "__package__" in errors and "no longer owns" in errors and "history" in errors
    )


def test_bind_existing_module_without_renaming_tables(tmp_path):
    from terp.arch import check_module_names_match
    from terp.cli.module_commands import plan

    module = tmp_path / "custom/modules/notes/module.py"
    versions = module.parent / "migrations/versions"
    versions.mkdir(parents=True)
    plane = tmp_path / "control_plane/modules/notes.py"
    plane.parent.mkdir(parents=True)
    (plane.parent.parent / "app_modules.py").write_text(
        '"""Registries."""\nfrom terp.core import ModuleAuthority\nfrom control_plane.modules import notes as _notes\nauthority = ModuleAuthority.from_modules(_notes)\n'
    )
    plane.write_text("NOTES_OPERATIONS = ()\n")
    module.write_text("# custom\nmodule = ModuleSpec(\n    name='notes',\n)\n")
    (module.parent / "models.py").write_text(
        "class Note:\n    __tablename__ = 'note'\n"
    )
    with pytest.raises(ValueError, match="note.*history"):
        plan(tmp_path, "notes")
    (versions / "create.py").write_text("def upgrade():\n    op.create_table('note')\n")
    changes = plan(tmp_path, "notes")
    assert changes.keys() == {module, plane}
    assert "# custom" in changes[module]
    assert "LEGACY_TABLES = ('note',)" in changes[plane]
    for path, content in changes.items():
        path.write_text(content)
    assert not check_module_names_match(tmp_path / "custom")
    with pytest.raises(ValueError, match="manually"):
        plan(tmp_path, "notes")
    module.write_text("module = ModuleSpec(name='notes')\n")
    plane.write_text("NOTES_OPERATIONS = ()\n")
    (module.parent / "models.py").write_text(
        "class Note:\n    __tablename__ = 'notes__note'\n"
    )
    assert plan(tmp_path, "notes").keys() == {module}
    for source in [
        "custom()",
        "module = custom()",
        "module = ModuleSpec (name='notes')",
    ]:
        module.write_text(source)
        with pytest.raises(ValueError, match="manually"):
            plan(tmp_path, "notes")
    module.rename(module.with_suffix(".bak"))
    module.symlink_to(module.with_suffix(".bak"))
    with pytest.raises(ValueError, match="symbolic"):
        plan(tmp_path, "notes")


def test_scaffold_keeps_the_entire_owner_before_the_last_separator(tmp_path):
    from terp.cli.scaffold import new_module
    from terp.arch import check_module_names_match

    folder = tmp_path / "control_plane"
    folder.mkdir()
    (folder / "app_modules.py").write_text(
        "authority = ModuleAuthority.from_modules()\n"
    )
    new_module("sales__orders", root=tmp_path)
    assert (
        "sales__orders__sales_order"
        in (tmp_path / "app/modules/sales__orders/models.py").read_text()
    )
    assert not check_module_names_match(tmp_path / "app")


def test_registered_file_must_match_the_manifest_at_boot():
    from terp.core import ControlPlane, ModuleAuthority, ModuleSpec, Policy, create_app
    from terp.core.module_names import ModuleOwnership

    registry = ModuleType("control_plane.modules.notes")
    for kind in ("OPERATIONS", "PERMISSIONS", "EVENTS", "JOBS", "SCHEDULES"):
        setattr(registry, "NOTES_" + kind, ())
    authority = ModuleAuthority.from_modules(registry)
    plane = ControlPlane(module_authority=authority)

    def spec(file):
        return ModuleSpec(
            name="notes",
            policy=Policy.default(),
            ownership=ModuleOwnership("app.modules.notes", file, "notes")
            if file
            else None,
        )

    create_app([spec(registry)], control_plane=plane)
    with pytest.raises(RuntimeError, match=r"notes.*ownership"):
        create_app([spec(None)], control_plane=plane)
    with pytest.raises(RuntimeError, match=r"notes.*register"):
        create_app([spec(ModuleType(registry.__name__))], control_plane=plane)
    with pytest.raises(RuntimeError, match=r"notes.*register"):
        create_app(
            [spec(registry)],
            control_plane=ControlPlane(module_authority=ModuleAuthority()),
        )
    # Unmigrated applications can still use the shared catalog.
    create_app([spec(None)], control_plane=ControlPlane())


def test_no_opaque_or_missing_ownership_in_a_registered_module(tmp_path):
    from terp.arch import check_module_names_match

    module = tmp_path / "app/modules/notes/module.py"
    module.parent.mkdir(parents=True)
    file = tmp_path / "control_plane/modules/notes.py"
    file.parent.mkdir(parents=True)
    file.write_text("NOTES_OPERATIONS = ()\n")
    for code in [
        "module = make_spec()",
        "module = ModuleSpec(name=NAME)",
        "module = ModuleSpec('notes')",
    ]:
        module.write_text(code)
        assert any(
            "ownership" in err.message
            for err in check_module_names_match(tmp_path / "app")
        )


@pytest.mark.parametrize("name", ["Notes", "class", "café"])
def test_name_must_also_be_usable_as_a_manifest_and_import(tmp_path, name):
    from terp.arch import check_module_names_match
    from terp.core.module_names import ModuleOwnership

    directory = tmp_path / "app/modules" / name
    directory.mkdir(parents=True)
    (directory / "module.py").write_text(f"module = ModuleSpec(name={name!r})")
    registry = ModuleType("control_plane.modules." + name)
    assert check_module_names_match(tmp_path / "app")
    assert ModuleOwnership("app.modules." + name, registry, name).validation_errors(
        name, ()
    )


@pytest.mark.parametrize(
    "registry",
    [
        "",
        "authority = ModuleAuthority.from_modules()\n",
        "from custom import ModuleAuthority\nfrom control_plane.modules import notes as _notes\nauthority = ModuleAuthority.from_modules(_notes)\n",
        "from terp.core import ModuleAuthority\nfrom control_plane.modules import notes as _notes\nauthority = ModuleAuthority.from_modules(_notes, choose())\n",
        "from control_plane.modules import notes as _notes, tasks as _notes\nauthority = ModuleAuthority.from_modules(_notes)\n",
        "from control_plane.modules import orders as _notes\nauthority = ModuleAuthority.from_modules(_notes)\n",
        "from control_plane.modules import notes as _notes\n_notes = other\nauthority = ModuleAuthority.from_modules(_notes)\n",
        "authority = ModuleAuthority.from_modules(_notes)\nfrom control_plane.modules import notes as _notes\n",
    ],
)
def test_migration_requires_existing_registry_to_be_bound_before_write(
    tmp_path, registry
):
    from terp.cli import main

    cp = tmp_path / "control_plane"
    (cp / "modules").mkdir(parents=True)
    (cp / "modules/notes.py").write_text("NOTES_OPERATIONS = ()\n")
    if registry:
        if "import ModuleAuthority" not in registry:
            registry = "from terp.core import ModuleAuthority\n" + registry
        (cp / "app_modules.py").write_text(registry)
    path = tmp_path / "app/modules/notes/module.py"
    path.parent.mkdir(parents=True)
    path.write_text("module = ModuleSpec(name='notes')\n")
    before = {p: p.read_bytes() for p in tmp_path.rglob("*.py")}
    with pytest.raises(SystemExit, match="register.*notes"):
        main(["module", "migrate", "notes", "--root", str(tmp_path), "--apply"])
    assert before == {p: p.read_bytes() for p in tmp_path.rglob("*.py")}


def test_migrations_ancestor_cannot_hide_a_new_table(tmp_path):
    from terp.arch.rules.migrations import _declared_tablenames

    root = tmp_path / "migrations/receiver/app/modules/notes"
    (root / "migrations").mkdir(parents=True)
    (root / "models.py").write_text("class Note:\n    __tablename__='notes__note'\n")
    (root / "migrations/history.py").write_text("__tablename__='example'\n")
    assert [row[0] for row in _declared_tablenames(root)] == ["notes__note"]


@pytest.mark.parametrize(
    "name", ["warehouse_inventory_transaction_items", "x" * 61, "x" * 181]
)
def test_scaffold_refuses_identifiers_that_would_fail_at_deploy(tmp_path, name):
    from terp.cli.scaffold import new_module

    plane = tmp_path / "control_plane"
    plane.mkdir()
    (plane / "app_modules.py").write_text(
        "authority = ModuleAuthority.from_modules()\n"
    )
    with pytest.raises(SystemExit, match="63|180"):
        new_module(name, root=tmp_path)
    assert not (tmp_path / "app").exists()


def test_bind_keeps_a_table_named_by_its_class_alone(tmp_path):
    """SQLModel names a table model with no __tablename__ by its class, lowercased."""
    from terp.arch import check_module_names_match
    from terp.cli.module_commands import plan

    module = tmp_path / "custom/modules/notes/module.py"
    versions = module.parent / "migrations/versions"
    versions.mkdir(parents=True)
    plane = tmp_path / "control_plane/modules/notes.py"
    plane.parent.mkdir(parents=True)
    (plane.parent.parent / "app_modules.py").write_text(
        '"""Registries."""\nfrom terp.core import ModuleAuthority\nfrom control_plane.modules import notes as _notes\nauthority = ModuleAuthority.from_modules(_notes)\n'
    )
    plane.write_text("NOTES_OPERATIONS = ()\n")
    module.write_text("module = ModuleSpec(\n    name='notes',\n)\n")
    (module.parent / "models.py").write_text(
        "class Note(BaseTable, table=True):\n    title: str\n"
    )
    (versions / "create.py").write_text("def upgrade():\n    op.create_table('note')\n")
    changes = plan(tmp_path, "notes")
    assert "LEGACY_TABLES = ('note',)" in changes[plane]
    for path, content in changes.items():
        path.write_text(content)
    assert not check_module_names_match(tmp_path / "custom")
