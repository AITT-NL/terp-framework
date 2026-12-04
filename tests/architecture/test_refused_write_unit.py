"""A write refused inside a write unit refuses the unit, even when a caller catches it (ADR 0230).

A nested ``_save`` stages its row and its audit record before anything can refuse it: a
declared rule, a hook, the audit sink. A hook that catches the refusal and carries on used
to leave all of that in the session, and the outermost write committed it. Commit
validation refuses an unaccepted row only in local development and tests, and a row
refused after its acceptance (by its own hook) not even there, so staging and production
committed what had been refused.
"""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from sqlmodel import Field, Session, SQLModel, create_engine, select

from terp.core import (
    AuditAction,
    BaseSchema,
    BaseService,
    BaseTable,
    BaseUpdateSchema,
    ConflictError,
)
from terp.core._commit_validation import commit_validation
from terp.core._internal.session_guard import WriteGuardedSession, enter_write_unit


class _UnitWidget(BaseTable, table=True):
    __tablename__ = "test_refused_unit_widget"

    name: str = Field(max_length=50, unique=True)


class _UnitWidgetCreate(BaseSchema):
    name: str = Field(max_length=50)


class _UnitWidgetUpdate(BaseUpdateSchema):
    name: str | None = None


class _Refused(Exception):
    pass


class _Widgets(BaseService[_UnitWidget, _UnitWidgetCreate, _UnitWidgetUpdate]):
    """Each write's hook writes the next name in ``chain``; the last one is refused."""

    model = _UnitWidget
    chain: tuple[str, ...] = ()
    caught_by: str = ""

    def _after_write(self, session: Session, entity: _UnitWidget, action: AuditAction) -> None:
        if entity.name not in self.chain:
            return
        if entity.name == self.chain[-1]:
            raise _Refused(f"{entity.name} refused after it was staged")
        following = self.chain[self.chain.index(entity.name) + 1]
        try:
            self._save(session, _UnitWidget(name=following), AuditAction.CREATED)
        except _Refused:
            if entity.name != self.caught_by:
                raise
            # The hook decides to carry on without the refused write.


@pytest.fixture(params=["report", "refuse"])
def session(request: pytest.FixtureRequest) -> Iterator[WriteGuardedSession]:
    """A guarded session committing as staging and production do (``report``: the
    commit check only logs) and as local development does (``refuse``)."""
    engine = create_engine("sqlite://")
    SQLModel.metadata.create_all(engine, tables=[_UnitWidget.__table__])
    with commit_validation.pytest_mode(request.param), WriteGuardedSession(engine) as guarded:
        yield guarded
    engine.dispose()


def _names(session: Session) -> list[str]:
    return sorted(session.exec(select(_UnitWidget.name)).all())


def test_a_refusal_a_hook_catches_still_refuses_the_write(session: WriteGuardedSession) -> None:
    widgets = _Widgets()
    widgets.chain, widgets.caught_by = ("order", "line"), "order"
    with pytest.raises(_Refused, match="line refused") as refused:
        widgets.create(session, _UnitWidgetCreate(name="order"))
    assert any("ADR 0230" in note for note in refused.value.__notes__)
    assert _names(session) == []


def test_a_refusal_two_writes_deep_is_held_once(session: WriteGuardedSession) -> None:
    widgets = _Widgets()
    widgets.chain, widgets.caught_by = ("order", "line", "tax"), "order"
    with pytest.raises(_Refused, match="tax refused") as refused:
        widgets.create(session, _UnitWidgetCreate(name="order"))
    assert sum("ADR 0230" in note for note in refused.value.__notes__) == 1
    assert _names(session) == []


def test_a_released_savepoint_carries_the_refusal_to_the_commit(
    session: WriteGuardedSession,
) -> None:
    widgets = _Widgets()
    widgets.chain = ("line", "tax")
    with enter_write_unit(session):
        widgets._save(session, _UnitWidget(name="order"), AuditAction.CREATED)
        with session.begin_nested():
            with pytest.raises(_Refused):
                widgets._save(session, _UnitWidget(name="line"), AuditAction.CREATED)
        with pytest.raises(_Refused, match="tax refused"):
            session.commit()
    session.rollback()
    assert _names(session) == []


def test_a_rolled_back_savepoint_takes_the_refusal_with_it(session: WriteGuardedSession) -> None:
    widgets = _Widgets()
    widgets.chain = ("line", "tax")
    with enter_write_unit(session):
        widgets._save(session, _UnitWidget(name="order"), AuditAction.CREATED)
        savepoint = session.begin_nested()
        with pytest.raises(_Refused):
            widgets._save(session, _UnitWidget(name="line"), AuditAction.CREATED)
        savepoint.rollback()
        session.commit()
    assert _names(session) == ["order"]


class _Conflicting(_Widgets):
    """Writing "order" or deleting "gone" adds a second "taken", and carries on without it."""

    def _after_write(self, session: Session, entity: _UnitWidget, action: AuditAction) -> None:
        if entity.name in ("order", "gone"):
            try:
                self._save(session, _UnitWidget(name="taken"), AuditAction.CREATED)
            except ConflictError:
                pass


@pytest.mark.parametrize("operation", ["create", "delete"])
def test_a_caught_conflict_answers_as_the_conflict_not_as_a_failed_transaction(
    session: WriteGuardedSession, operation: str
) -> None:
    """The failed flush leaves a transaction SQLAlchemy will not commit; the client still
    gets the 409 the refusal is, not the 500 of a transaction rolled back underneath it."""
    widgets = _Widgets()
    widgets.create(session, _UnitWidgetCreate(name="taken"))
    gone = widgets.create(session, _UnitWidgetCreate(name="gone"))
    with pytest.raises(ConflictError):
        if operation == "create":
            _Conflicting().create(session, _UnitWidgetCreate(name="order"))
        else:
            _Conflicting().delete(session, gone.id)
    assert _names(session) == ["gone", "taken"]
