"""An additive order number proposal for a generated tenant-private module."""

import ast
import hashlib
import keyword
import re
from pathlib import Path

from terp.cli import scaffold
from terp.cli.filter_view import catalog
from terp.cli.order_view import messages, render
from terp.cli.profiles import PROFILES
from terp.cli.proposal import _need, review, shapes, stock_schemas
from terp.cli.scaffold_frontend import frontend_files, list_gate, list_label
from terp.cli.scaffold_rules import RuleComments
from terp.core.decisions import DecisionLevel


def add_order_parser(children):
    parser = children.add_parser(
        "order-number",
        help="Preview an optional order number on a stock tenant-private list",
    )
    parser.add_argument("module")
    parser.add_argument(
        "--apply",
        metavar="PREVIEW_SHA256",
        help="Write the reviewed files without running a migration",
    )


# The original migration is data. Never import or execute a project's migration
# during preview. Compare its entire syntax tree except the generated docstring.
_INITIAL = """\
from __future__ import annotations

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa
import sqlmodel

revision: str = '{parent}'
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

expand_only = False

def upgrade() -> None:

    op.create_table('{table}',
    sa.Column('tenant_id', sa.Uuid(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.Column('version', sa.Integer(), nullable=False),
    sa.Column('name', sqlmodel.sql.sqltypes.AutoString(length=200), nullable=False),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_{table}'))
    )
    with op.batch_alter_table('{table}', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_{table}_name'), ['name'], unique=False)
        batch_op.create_index(batch_op.f('ix_{table}_tenant_id'), ['tenant_id'], unique=False)

def downgrade() -> None:

    with op.batch_alter_table('{table}', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_{table}_tenant_id'))
        batch_op.drop_index(batch_op.f('ix_{table}_name'))

    op.drop_table('{table}')

"""

_MIGRATION = '''\
"""Add the optional order number, retaining every existing row."""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision: str = "{revision}"
down_revision: str = "{parent}"
branch_labels = None
depends_on = None

# Leave rollout approval to the owner after a rehearsal against the previous client.
expand_only = False


def upgrade() -> None:
    op.add_column("{table}", sa.Column("order_number", sa.String(length=64), nullable=True))


def downgrade() -> None:
    table = sa.table("{table}", sa.column("order_number"))
    populated = sa.select(table.c.order_number).where(table.c.order_number.is_not(None)).limit(1)
    if op.get_bind().execute(populated).first() is not None:
        raise RuntimeError("Order numbers exist. Preserve the column or restore a reviewed backup.")
    with op.batch_alter_table("{table}") as batch:
        batch.drop_column("order_number")
'''


def _check_initial(source, table, parent):
    actual = ast.parse(source)
    if ast.get_docstring(actual) is not None:
        actual.body.pop(0)
    expected = ast.parse(_INITIAL.format(table=table, parent=parent))
    _need(ast.dump(actual) == ast.dump(expected), "history")


def _schema(original):
    annotation = "    order_number: str | None"
    value = " = Field(default=None, max_length=64)"
    # Only called with a known scaffold. Add the field to both input types
    # and the read type without rewriting any existing field.
    result = []
    for line in original.splitlines(keepends=True):
        result.append(line)
        if line.startswith("    name: "):
            default = "" if line == "    name: str\n" else value
            result.append(annotation + default + "\n")
    _need(len(result) == len(original.splitlines()) + 3, "custom")
    return "".join(result)


def propose(args):
    name = args.module
    _need(
        re.fullmatch(r"[a-z][a-z0-9_]{0,62}", name) and not keyword.iskeyword(name),
        "identifier",
    )
    backend = Path("app/modules") / name
    frontend = Path("frontend/src/modules") / name
    versions = backend / "migrations/versions"
    _need(versions.resolve() == Path.cwd() / versions and versions.is_dir(), "history")
    initial = list(versions.glob("*_update_" + name + ".py"))
    _need(len(initial) == 1, "history")
    parent = initial[0].name.split("_")[0]
    _need(
        re.fullmatch("[a-f0-9]{12}", parent)
        and initial[0].name == f"{parent}_update_{name}.py",
        "history",
    )
    revision = hashlib.sha256(f"{name}/{parent}/order_number/v1".encode()).hexdigest()[
        :12
    ]
    target = versions / f"{revision}_add_order_number.py"
    existing = target.exists() or target.is_symlink()
    _need(
        set(versions.glob("*.py")) == set(initial + ([target] if existing else [])),
        "history",
    )
    model, pascal = scaffold._model_name(name), scaffold._pascal(name)
    profile = PROFILES["tenant-private"]
    view, form = pascal + "List", pascal + "CreateForm"
    screens = (form + ".tsx", form + ".test.tsx", view + ".tsx", view + ".test.tsx")
    paths = [
        initial[0],
        backend / "module.py",
        backend / "service.py",
        backend / "router.py",
        frontend / "module.tsx",
        frontend / "title.ts",
        backend / "models.py",
        backend / "schemas.py",
        *(frontend / file for file in screens),
    ]
    i18n = Path("frontend/i18n.json")
    localized = i18n.exists() or i18n.is_symlink()
    if localized:
        paths.append(i18n)
    if existing:
        paths.append(target)

    def edit(before):
        history, manifest, service, router, routes, title = before[:6]
        listing = before[10]
        # The module and router must agree on whether the app registers the module,
        # and the module, table and service on its decision level and on the release whose
        # comments they have. A code-only module has the same table in both, and its
        # manifest, its service and its list say which one wrote it.
        shape = next(
            (
                (level, registered, comments)
                for level in DecisionLevel
                for registered in shapes(name)
                for comments in RuleComments
                if router == scaffold._router_py(model, name, "app", registered)
                and manifest == scaffold._module_py(name, "app", profile, level, registered, comments)
                and service == scaffold._service_py(model, name, "app", profile, level, comments)
                and list_gate(name, profile.write_action, comments) in listing
            ),
            None,
        )
        _need(shape is not None, "custom")
        level, registered, comments = shape
        stock = frontend_files(
            name, pascal, model, profile.write_action, comments, existing_list=listing,
        )
        _need(
            routes == stock["module.tsx"] and title == stock["title.ts"],
            "custom",
        )
        table = scaffold._table_name(name, registered)
        _check_initial(history, table, parent)
        migration = _MIGRATION.format(table=table, parent=parent, revision=revision)
        language, translated = catalog(
            name, before[12] if localized else None, messages_for=messages
        )
        models = scaffold._models_py(model, name, profile, level, registered, comments)
        schemas = next(
            (
                source
                for source in stock_schemas(model)
                if before[7] == (_schema(source) if existing else source)
            ),
            None,
        )
        _need(schemas is not None, "custom")
        original = [models, schemas, *(stock[file] for file in screens)]
        result = [
            models
            + "    order_number: str | None = Field(default=None, max_length=64)\n",
            _schema(schemas),
            *render(
                name, model, pascal, language, stock,
                list_gate(name, profile.write_action, comments), list_label(comments, listing),
            ),
        ]
        _need(before[6:12] == (result if existing else original), "custom")
        if existing:
            _need(before[-1] == migration, "history")
        return [*before[:6], *result, *([translated] if localized else []), migration]

    fields = dict(
        module=name,
        field="order_number",
        nullable=True,
        max_length=64,
        parent=parent,
        revision=revision,
    )
    return review(
        fields,
        paths,
        edit,
        [
            "Rehearse upgrade and recovery on a disposable database with earlier rows",
            "Verify old clients and order number creation, editing and clearing",
            "terp verify --profile full",
        ],
        args.apply,
        create=None if existing else target,
    )
