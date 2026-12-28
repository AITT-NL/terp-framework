"""Validate the ORM changes in the outer SQLModel transaction before it commits."""

import logging
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from functools import partial
from typing import Literal

from sqlalchemy import Connection, event
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import SessionTransaction, UOWTransaction
from sqlmodel import Session

from terp.core._driver_errors import refusal_record, refusal_sentence
from terp.core._lock_history import verify_locks
from terp.core._write_journal import WriteJournal, _findings, _TransactionWrites
from terp.core.config import get_settings
from terp.core.errors import ConflictError, PermissionDeniedError
from terp.core.request_authorization import write_checks


_logger = logging.getLogger("terp.core.writes")

_REFUSED_IN_UNIT = (
    "A write refused inside a write unit refuses the unit (ADR 0230): if it is caught, the "
    "unit's commit raises it again. Check before writing, or roll back a savepoint around it."
)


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
        if tx.parent is None and connection.dialect.name == "postgresql":
            self._journal(session, tx).late_constraints.append(
                partial(connection.exec_driver_sql, "SET CONSTRAINTS ALL IMMEDIATE")
            )

    def refuse_unit(self, session: Session, refusal: Exception) -> None:
        """Hold a nested write's *refusal* against the transaction it staged its work in.

        The transaction's commit raises it again, whatever the environment; rolling back a
        savepoint around the write discards it with the work (ADR 0230)."""
        if not isinstance(session, Session) or session.get_transaction() is None:
            return  # A session double, or a write that refused before staging anything.
        journal = self._journal(session)
        if journal.refused is None:
            refusal.add_note(_REFUSED_IN_UNIT)
            journal.refused = refusal

    def raise_refused(self, session: Session) -> None:
        """Raise the refusal held against the session's transaction, if there is one.

        The outermost write asks before it commits: a nested write whose flush failed leaves
        a transaction SQLAlchemy will not prepare, so its commit never reaches the check."""
        if not isinstance(session, Session) or session.get_transaction() is None:
            return
        if (refused := self._journal(session).refused) is not None:
            raise refused

    def commit(self, session: Session, *, strict: bool = False) -> None:
        self.raise_refused(session)
        # A public transaction wrapper must never allow a dirty, unsaved object
        # through, even on deployments where ordinary validation runs in report mode.
        if strict and session.in_transaction():
            self._journal(session).validating = True
        try:
            session.commit()
        except IntegrityError as exc:
            if not strict:
                raise  # The service that saves one row answers for it, and knows its values.
            # A constraint that is checked at the commit. A trigger's words can be made of a row,
            # and nobody here knows which of its values are personal, so they are left out.
            record = refusal_record(exc, ())
            del record["integrity_error"]
            raise ConflictError(refusal_sentence(record), log_context=record) from exc

    def require_at_commit(self, session: Session, check: Callable[[Session], bool]) -> None:
        self._journal(session).checks.append(check)

    def _before_commit(self, session: Session) -> None:
        if session.in_nested_transaction():
            return  # A released savepoint contributes to the parent's journal.
        journal = self._journal(session)
        if journal.refused is not None:
            raise journal.refused
        if journal.refusal:
            raise UnvalidatedWriteError(journal.refusal)
        validate = journal.validating or self._refuse()
        for _ in range(100):  # As often as SQLAlchemy lets a flush listener stage more rows.
            session.flush()  # arch-allow-mutations-emit-audit: materialize pending changes in their owning transaction
            if not journal.effects or not (session.new or session.dirty or session.deleted):
                break
        journal.committing = True
        self._authorize(session, journal)
        if validate:
            self._check(journal)
            journal.validating = True
        if journal.effects:
            # What the database would refuse at the commit, it refuses here: no effect has run yet.
            for check_now in journal.late_constraints:
                check_now()
            for effect in journal.effects:
                effect()

    @staticmethod
    def _authorize(session: Session, journal: _TransactionWrites) -> None:
        # A supplied check runs without the service's write privileges.
        from terp.core.base_service import _checking_grants

        with _checking_grants():
            if not all(check(session) for check in (*write_checks(session), *journal.checks)):
                raise PermissionDeniedError()
        verify_locks(journal.changes)

    def _final_flush(self, session: Session, flush: UOWTransaction) -> None:
        # A later commit listener can still stage work for SQLAlchemy's final flush.
        journal = self._journal(session)
        if journal.committing:
            self._authorize(session, journal)
        if journal.validating:
            self._check(journal)

    def _check(self, journal: _TransactionWrites) -> None:
        if rows := _findings(journal.changes):
            journal.refusal = "Unvalidated ORM write: " + ", ".join(rows)
            raise UnvalidatedWriteError(journal.refusal)

    def _committed(self, session: Session) -> None:
        journal = self._journal(session)
        changes = journal.changes
        rollback = journal.rollback.pop_all()
        if nested := session.get_nested_transaction():
            parent = self._journal(session, nested.parent)
            parent.rollback.callback(rollback.close)
            parent.changes.extend(changes)
            parent.checks.extend(journal.checks)
            parent.effects.extend(journal.effects)
            parent.origins.update(journal.origins)
            parent.refused = parent.refused or journal.refused
        elif changes and (self.reports or not journal.validating):
            rows = _findings(changes)
            if rows and self.test_mode is None:
                _logger.warning("Unvalidated ORM write: %s", ", ".join(rows))
            if rows or any(c.operation in ("insert", "update", "delete") for c in changes):
                for report in self.reports:
                    report(rows)


# Register once on SQLModel's session class, including for processes without an app.
commit_validation = CommitValidation()
