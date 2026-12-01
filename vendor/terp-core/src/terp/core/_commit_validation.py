"""Validate the ORM changes in the outer SQLModel transaction before it commits."""

import logging
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from functools import partial
from typing import Literal

from sqlalchemy import Connection, event
from sqlalchemy.orm import SessionTransaction, UOWTransaction
from sqlmodel import Session

from terp.core._write_journal import WriteJournal, _findings, _TransactionWrites
from terp.core.config import get_settings


_logger = logging.getLogger("terp.core.writes")


class UnvalidatedWriteError(RuntimeError):
    """An ORM row differs from the last state accepted by its writer."""


def _begin_before_sqlite_savepoint(connection: Connection, name: str | None) -> None:
    # The stdlib driver's legacy mode can release a first SAVEPOINT as a real commit.
    # Start the parent transaction only when needed, preserving normal read locking.
    if not connection.connection.driver_connection.in_transaction:
        connection.exec_driver_sql("BEGIN")


class CommitValidation(WriteJournal):
    def __init__(self) -> None:
        super().__init__()
        self.test_mode: Literal["refuse", "report"] | None = None
        self.reports: list[Callable[[list[str]], None]] = []
        event.listen(Session, "before_commit", self._before_commit)
        event.listen(Session, "after_flush_postexec", self._final_flush)
        event.listen(Session, "after_begin", self._begin)
        event.listen(Session, "after_commit", self._committed)

    @contextmanager
    def pytest_mode(self, mode: Literal["refuse", "report"]) -> Iterator[None]:
        previous = self.test_mode
        self.test_mode = mode
        try:
            yield
        finally:
            self.test_mode = previous

    def _refuse(self) -> bool:
        if self.test_mode is not None:
            return self.test_mode == "refuse"
        return get_settings().ENVIRONMENT == "local"

    def _begin(self, session: Session, tx: SessionTransaction, connection: Connection) -> None:
        if tx.parent is None and connection.dialect.driver == "pysqlite":
            # Two sessions can share an externally managed Connection. Each owns
            # its listener for exactly the lifetime of its own transaction.
            listener = partial(_begin_before_sqlite_savepoint)
            event.listen(connection, "savepoint", listener)
            self._journal(session, tx).sqlite_listeners.callback(event.remove, connection, "savepoint", listener)

    def _before_commit(self, session: Session) -> None:
        if session.in_nested_transaction():
            return  # A released savepoint contributes to the parent's journal.
        journal = self._journal(session)
        if journal.refusal:
            raise UnvalidatedWriteError(journal.refusal)
        if self._refuse():
            session.flush()  # arch-allow-mutations-emit-audit: materialize pending changes in their owning transaction
            self._check(journal)
            journal.validating = True

    def _final_flush(self, session: Session, flush: UOWTransaction) -> None:
        # A later commit listener can still stage work for SQLAlchemy's final flush.
        journal = self._journal(session)
        if journal.validating:
            self._check(journal)

    def _check(self, journal: _TransactionWrites) -> None:
        if rows := _findings(journal.changes):
            journal.refusal = "Unvalidated ORM write: " + ", ".join(rows)
            raise UnvalidatedWriteError(journal.refusal)

    def _committed(self, session: Session) -> None:
        journal = self._journal(session)
        changes = journal.changes
        if nested := session.get_nested_transaction():
            self._journal(session, nested.parent).changes.extend(changes)
        elif changes and (self.reports or not journal.validating):
            rows = _findings(changes)
            if rows and self.test_mode is None:
                _logger.warning("Unvalidated ORM write: %s", ", ".join(rows))
            if rows or any(c.operation in ("insert", "update", "delete") for c in changes):
                for report in self.reports:
                    report(rows)


# Register once on SQLModel's session class, including for processes without an app.
commit_validation = CommitValidation()
