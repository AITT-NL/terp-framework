"""index when a session ends

Revision ID: 5e7a1c93d0b6
Revises: d4e6f8a0b2c1
Create Date: 2026-12-24 02:00:00.000000

"""
from __future__ import annotations

from collections.abc import Sequence

from alembic import op


# revision identifiers, used by Alembic.
revision: str = '5e7a1c93d0b6'
down_revision: str | None = 'd4e6f8a0b2c1'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

#: Only an index, so the release before this one runs on the migrated database as well.
expand_only = True


def upgrade() -> None:
    op.create_index(
        op.f('ix_identity_refresh_token_family_expires_at'),
        'identity_refresh_token',
        ['family_expires_at'],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(
        op.f('ix_identity_refresh_token_family_expires_at'), table_name='identity_refresh_token'
    )
