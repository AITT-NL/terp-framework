from sqlalchemy import text


def purge(session):
    with session.bind.begin() as connection:
        connection.execute(text('DELETE FROM notes'))
