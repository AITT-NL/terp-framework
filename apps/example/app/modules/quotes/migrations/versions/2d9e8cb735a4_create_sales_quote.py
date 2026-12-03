"""Create the tenant-scoped quote table."""

from alembic import op
import sqlalchemy as sa

revision = "2d9e8cb735a4"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "sales_quote",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("note", sa.String(500), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("discount_pct", sa.Numeric(5, 2), nullable=False),
        sa.Column("revenue", sa.Numeric(12, 2), nullable=False),
        sa.Column("material_cost", sa.Numeric(12, 2), nullable=False),
        sa.Column("labour_cost", sa.Numeric(12, 2), nullable=False),
        sa.Column("margin", sa.Numeric(12, 2), nullable=False),
    )
    op.create_index("ix_sales_quote_tenant_id", "sales_quote", ["tenant_id"])
    op.create_index("ix_sales_quote_deleted_at", "sales_quote", ["deleted_at"])


def downgrade() -> None:
    op.drop_table("sales_quote")
