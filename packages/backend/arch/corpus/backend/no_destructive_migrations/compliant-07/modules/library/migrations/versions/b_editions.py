from alembic import op
import sqlalchemy as sa
revision = 'z'
down_revision = 'a'
TABLE = "article"
def upgrade():
    scoped = sa.text("state = 'open' AND edition IS NOT NULL")
    other = sa.text("edition IS NULL AND state = 'open'")
    op.create_index("edition", TABLE, ["edition", "shelf", "series"], unique=True,
                    sqlite_where=scoped, postgresql_where=scoped)
    op.create_index("other", TABLE, ["series", "shelf"], unique=True, sqlite_where=other, postgresql_where=other)
    op.drop_index("old", table_name=TABLE)
