from sqlalchemy import text

from terp.core import db
from terp.core.config import settings


def purge():
    with db.maintenance_engine(settings.DATABASE_URL).connect() as connection:
        connection.execute(text('DELETE FROM notes'))
