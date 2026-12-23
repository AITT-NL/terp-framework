import logging

from app.logs import bound

log = bound(logging.getLogger(__name__))


def archive(session, note):
    log.bind(note=note.id).info('archived')
    return session.get(type(note), note.id)
