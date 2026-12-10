from alembic import op
import sqlalchemy as sa
revision = 'a'
down_revision = None

def upgrade():
    op.create_table("article", sa.Column("shelf", sa.String()), sa.Column("series", sa.String()),
                    sa.Column("state", sa.String()), sa.Column("edition", sa.Integer()))
    with op.batch_alter_table("article", schema=None) as batch:
        batch.create_index("old", ["shelf", "series"], unique=True,
                           postgresql_where=sa.text("state = 'open'"), sqlite_where=sa.text("state = 'open'"))
