"""create the tenancy tables

Revision ID: 5c1e0d7ab264
Revises:
Create Date: 2026-12-26 11:20:00.000000

"""
from __future__ import annotations

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa
import sqlmodel


# revision identifiers, used by Alembic.
revision: str = '5c1e0d7ab264'
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table('tenancy_tenant',
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.Column('version', sa.Integer(), nullable=False),
    sa.Column('name', sqlmodel.sql.sqltypes.AutoString(length=200), nullable=False),
    sa.Column('is_active', sa.Boolean(), nullable=False),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_tenancy_tenant'))
    )
    with op.batch_alter_table('tenancy_tenant', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_tenancy_tenant_name'), ['name'], unique=True)

    op.create_table('tenancy_member',
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.Column('version', sa.Integer(), nullable=False),
    sa.Column('tenant_id', sa.Uuid(), nullable=False),
    sa.Column('subject_id', sa.Uuid(), nullable=False),
    sa.Column('role', sa.Integer(), nullable=False),
    sa.ForeignKeyConstraint(['tenant_id'], ['tenancy_tenant.id'], name=op.f('fk_tenancy_member_tenant_id_tenancy_tenant'), ondelete='NO ACTION'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_tenancy_member')),
    sa.UniqueConstraint('tenant_id', 'subject_id', name='uq_tenancy_member_tenant_subject')
    )
    with op.batch_alter_table('tenancy_member', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_tenancy_member_subject_id'), ['subject_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_tenancy_member_tenant_id'), ['tenant_id'], unique=False)


def downgrade() -> None:
    with op.batch_alter_table('tenancy_member', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_tenancy_member_tenant_id'))
        batch_op.drop_index(batch_op.f('ix_tenancy_member_subject_id'))

    op.drop_table('tenancy_member')
    with op.batch_alter_table('tenancy_tenant', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_tenancy_tenant_name'))

    op.drop_table('tenancy_tenant')
