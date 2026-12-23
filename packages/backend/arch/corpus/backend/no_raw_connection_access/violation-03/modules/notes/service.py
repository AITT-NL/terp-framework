from sqlalchemy import text

from terp.core.db import get_engine


def purge():
    with get_engine().begin() as connection:
        connection.execute(text('DELETE FROM notes'))
