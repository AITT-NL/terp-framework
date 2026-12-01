"""Stage exact synthetic rows for database fixtures that own their stored representation."""

from collections.abc import Iterable

from sqlmodel import Session, SQLModel

from terp.core._internal.session_guard import record_write


def seed_row(session: Session, row: SQLModel) -> None:
    """Accept an insert only. A later edit to this row still needs its own writer."""
    session.add(row)
    record_write(session, row, "append")


def seed_rows(session: Session, rows: Iterable[SQLModel]) -> None:
    for row in rows:
        seed_row(session, row)
