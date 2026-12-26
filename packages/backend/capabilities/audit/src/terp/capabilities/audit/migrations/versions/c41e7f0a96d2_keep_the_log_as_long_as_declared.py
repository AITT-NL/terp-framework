"""keep the audit log as long as the app declares

Revision ID: c41e7f0a96d2
Revises: 9c51c46bbfed
Create Date: 2026-12-24 20:00:00.000000

ADR 0268: the database lets a row of ``audit_event`` be deleted when it is older than the
number of days in ``audit_retention``, and only from the moment that table names. It refuses
every other deletion and every change of a row, as before (ADR 0076). ``terp migrate upgrade``
records the number, as the owner of the tables; no other role can. Without a recorded number
nothing may be deleted.
"""
from __future__ import annotations

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'c41e7f0a96d2'
down_revision: str | None = '9c51c46bbfed'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# The trigger names the table by its schema, so it reads the same table in both layouts
# (ADR 0070). Functions and operators are named in full as well, so its answer does not depend
# on the search path of a session. It counts hours, because a number of days taken from `now()`
# is an hour more or less where the time zone of the session changed its clock in between.
_POSTGRES_UPGRADE = """
CREATE FUNCTION terp_audit_event_keep() RETURNS trigger AS $$
DECLARE
    past pg_catalog.bool;
BEGIN
    EXECUTE pg_catalog.format(
        'SELECT EXISTS (SELECT 1 FROM %I.audit_retention'
        ' WHERE starts_at OPERATOR(pg_catalog.<=) pg_catalog.now()'
        ' AND $1 OPERATOR(pg_catalog.<) (pg_catalog.now() OPERATOR(pg_catalog.-)'
        ' pg_catalog.make_interval(hours => days OPERATOR(pg_catalog.*) 24)))',
        TG_TABLE_SCHEMA
    ) INTO past USING OLD.created_at;
    IF past THEN
        RETURN OLD;
    END IF;
    RAISE EXCEPTION 'audit_event is append-only (ADR 0076)';
END;
$$ LANGUAGE plpgsql;

CREATE FUNCTION terp_audit_retention_owner_only() RETURNS trigger AS $$
BEGIN
    IF NOT pg_catalog.pg_has_role(
        current_user,
        (SELECT relowner FROM pg_catalog.pg_class WHERE oid OPERATOR(pg_catalog.=) TG_RELID),
        'MEMBER'
    ) THEN
        RAISE EXCEPTION 'only the owner of the tables records how long the audit log is kept, with terp migrate upgrade (ADR 0268)';
    END IF;
    IF TG_OP OPERATOR(pg_catalog.=) 'DELETE' THEN
        RETURN OLD;
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER trg_audit_retention_owner_only
    BEFORE INSERT OR UPDATE OR DELETE ON audit_retention
    FOR EACH ROW EXECUTE FUNCTION terp_audit_retention_owner_only();

DROP TRIGGER trg_audit_event_no_delete ON audit_event;

CREATE TRIGGER trg_audit_event_no_delete
    BEFORE DELETE ON audit_event
    FOR EACH ROW EXECUTE FUNCTION terp_audit_event_keep();
"""

_POSTGRES_DOWNGRADE = """
DROP TRIGGER trg_audit_event_no_delete ON audit_event;

CREATE TRIGGER trg_audit_event_no_delete
    BEFORE DELETE ON audit_event
    FOR EACH ROW EXECUTE FUNCTION terp_audit_event_append_only();

DROP FUNCTION terp_audit_event_keep();

DROP TABLE audit_retention;

DROP FUNCTION terp_audit_retention_owner_only();
"""

_SQLITE_UPGRADE = """
DROP TRIGGER trg_audit_event_no_delete;

CREATE TRIGGER trg_audit_event_no_delete
    BEFORE DELETE ON audit_event
    WHEN NOT EXISTS (
        SELECT 1 FROM audit_retention
        WHERE starts_at <= datetime('now')
        AND OLD.created_at < datetime('now', '-' || days || ' days')
    )
BEGIN
    SELECT RAISE(ABORT, 'audit_event is append-only (ADR 0076)');
END;
"""

_SQLITE_DOWNGRADE = """
DROP TRIGGER trg_audit_event_no_delete;

CREATE TRIGGER trg_audit_event_no_delete
    BEFORE DELETE ON audit_event
BEGIN
    SELECT RAISE(ABORT, 'audit_event is append-only (ADR 0076)');
END;

DROP TABLE audit_retention;
"""


def _statements(script: str) -> list[str]:
    """Split *script* on blank lines (each block is one statement, `;`-safe for triggers)."""
    return [block.strip() for block in script.split("\n\n") if block.strip()]


def upgrade() -> None:
    op.create_table('audit_retention',
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('version', sa.Integer(), nullable=False),
    sa.Column('days', sa.Integer(), nullable=False),
    sa.Column('starts_at', sa.DateTime(timezone=True), nullable=False),
    sa.CheckConstraint('days BETWEEN 1 AND 365000', name=op.f('ck_audit_retention_days')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_audit_retention'))
    )
    dialect = op.get_context().dialect.name
    if dialect == "postgresql":
        for statement in _statements(_POSTGRES_UPGRADE):
            op.execute(statement)
    elif dialect == "sqlite":
        for statement in _statements(_SQLITE_UPGRADE):
            op.execute(statement)
    # Any other (unverified) dialect has no trigger to replace: see revision 3a9d71c5e40f.


def downgrade() -> None:
    dialect = op.get_context().dialect.name
    if dialect == "postgresql":
        for statement in _statements(_POSTGRES_DOWNGRADE):
            op.execute(statement)
    elif dialect == "sqlite":
        for statement in _statements(_SQLITE_DOWNGRADE):
            op.execute(statement)
    else:
        op.drop_table('audit_retention')
