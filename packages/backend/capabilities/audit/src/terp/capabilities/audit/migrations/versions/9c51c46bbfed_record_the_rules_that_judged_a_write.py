"""record the rules that judged a write

Revision ID: 9c51c46bbfed
Revises: 3a9d71c5e40f
Create Date: 2026-12-05 12:00:00.000000

ADR 0230: an audit record names the declared business rules that judged its write, each
by id with the content hash of its revision. A row written before this revision did not
record its rules, so it keeps NULL rather than a claim nobody made.
"""
from __future__ import annotations

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '9c51c46bbfed'
down_revision: str | None = '3a9d71c5e40f'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # A plain ADD COLUMN, never batch mode: SQLite's batch recreates the table, and the
    # append-only triggers (3a9d71c5e40f) would go with the table they were created on.
    op.add_column('audit_event', sa.Column('rules', sa.JSON(), nullable=True))


def downgrade() -> None:
    # SQLite drops a column in place (3.35+) and keeps the triggers, as PostgreSQL does.
    op.drop_column('audit_event', 'rules')
