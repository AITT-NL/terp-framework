"""The starting rows of the outside tests. A program of its own: ``outside_app.started`` runs it.

It applies the migrations to the empty database in ``DATABASE_URL`` and writes rows whose ids and
moments never change, so a case can name them.
"""

from __future__ import annotations

import pathlib
import uuid
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta

from pwdlib.hashers.argon2 import Argon2Hasher
from sqlmodel import SQLModel, create_engine

import app.main
from app.auth import tenant_id_for_email
from app.modules.journals.models import Journal
from app.modules.notes.models import Note
from app.modules.projects.models import Project
from app.modules.quotes.models import Quote
from outside_app import PASSWORD, PEOPLE, email_of, fixed_id, fixed_names
from terp.capabilities.access.models import Grant, ModuleRole
from terp.capabilities.audit.models import AuditEvent
from terp.capabilities.auth import refresh_token_digest
from terp.capabilities.groups.models import Group, GroupMember
from terp.capabilities.identity.models import RefreshToken, User
from terp.core import settings
from terp.migrations import upgrade

FIRST_DAY = datetime(2026, 1, 5, 9, 0, tzinfo=UTC)
PAST = FIRST_DAY + timedelta(days=1)
#: Far enough away that a session with this end is a running one on any day the tests are played.
FAR = datetime(2126, 1, 5, 9, 0, tzinfo=UTC)

WHO = {person: uuid.UUID(key) for person, key in fixed_names().items()}

#: Sessions by the text a client presents. A case sends the cookie ``outside-session-<name>``.
SESSIONS = {
    "open": {"user_id": WHO["editor"]},
    "spent": {"user_id": WHO["editor"], "used_at": FIRST_DAY},
    "spent-next": {"user_id": WHO["editor"], "family": "spent"},
    "expired": {"user_id": WHO["editor"], "expires_at": PAST},
    "revoked": {"user_id": WHO["editor"], "revoked_at": FIRST_DAY},
    "ended": {"user_id": WHO["editor"], "expires_at": PAST, "family_expires_at": PAST},
    "of-a-closed-account": {"user_id": WHO["gone"]},
    "from-before-a-reset": {"user_id": WHO["editor2"], "token_version": 7},
}


def _tenant(organisation: str) -> uuid.UUID:
    return tenant_id_for_email(f"somebody@{organisation}.test")


def _rows() -> Iterator[tuple[type[SQLModel], str, list[dict]]]:
    """Every table with the kind its ids name and its rows, in the order they were made."""
    # The hash that hash_password makes, but for the salt: a case that shows it is the same every run.
    hashed = Argon2Hasher().hash(PASSWORD, salt=b"outside-tests")
    acme, globex = _tenant("acme"), _tenant("globex")
    sales, empty, planners = (uuid.UUID(fixed_id("group", number)) for number in (1, 2, 3))
    yield User, "person", [
        {"email": email_of(person), "role": rank, "is_active": person != "gone", "hashed_password": hashed}
        for person, (rank, _) in PEOPLE.items()
    ]
    yield Journal, "journal", [
        {"title": f"Journal {number}", "entry": f"Of {owner}", "owner_id": WHO[owner], "visibility": visibility}
        for number, (owner, visibility) in enumerate(
            [
                ("editor", "private"),
                ("editor", "shared"),
                ("editor2", "private"),
                ("editor2", "shared"),
                ("admin", "private"),
                ("elsewhere", "private"),
            ],
            1,
        )
    ]
    yield Note, "note", [
        {"title": f"Note {number}", "body": "", "created_by_id": WHO["editor"], "modified_by_id": WHO["editor"]}
        for number in range(1, 4)
    ]
    yield Project, "project", [
        {"name": f"Project {number}", "tenant_id": tenant} for number, tenant in enumerate([acme, acme, globex], 1)
    ]
    yield Quote, "quote", [
        {
            "note": status,
            "status": status,
            "revenue": 100,
            "material_cost": 40,
            "labour_cost": 20,
            "margin": 40,
            "tenant_id": tenant,
        }
        for status, tenant in [("draft", acme), ("approved", acme), ("ordered", acme), ("draft", globex)]
    ]
    yield Group, "group", [
        {"id": sales, "name": "Sales", "description": "May remove notes"},
        {"id": empty, "name": "Empty", "description": ""},
        {"id": planners, "name": "Planners", "description": "Edit projects"},
    ]
    yield GroupMember, "membership", [
        {"group_id": sales, "user_id": WHO["member"]},
        {"group_id": planners, "user_id": WHO["planner"]},
    ]
    yield Grant, "grant", [
        {"subject_id": sales, "permission": "notes.delete"},
        {"subject_id": WHO["editor2"], "permission": "quotes.approve"},
    ]
    yield ModuleRole, "module role", [
        {"subject_id": WHO["writer"], "module": "notes", "role_rank": 20},
        {"subject_id": planners, "module": "projects", "role_rank": 20},
    ]
    yield RefreshToken, "token", [
        {
            "token_hash": refresh_token_digest(f"outside-session-{name}"),
            "family_id": uuid.UUID(fixed_id("session", list(SESSIONS).index(values.get("family", name)) + 1)),
            "token_version": 0,
            "expires_at": FAR,
            "family_expires_at": FAR,
        }
        | {column: value for column, value in values.items() if column != "family"}
        for name, values in SESSIONS.items()
    ]
    yield AuditEvent, "event", [
        {
            "action": action,
            "target_type": kind,
            "target_id": fixed_id(kind.lower(), 1),
            "actor_id": WHO[actor],
            "request_id": f"request-{actor}",
        }
        for action, kind, actor in [("created", "Journal", "editor"), ("created", "Note", "editor"), ("updated", "Note", "admin")]
    ]


def main() -> None:
    url = str(settings.DATABASE_URL)
    upgrade(url, app_root=pathlib.Path(app.main.__file__).parent, package="app")
    moment = FIRST_DAY
    with create_engine(url).begin() as connection:
        for model, kind, rows in _rows():
            table = model.__table__
            for number, values in enumerate(rows, 1):
                made = {"id": uuid.UUID(fixed_id(kind, number)), "created_at": moment, "updated_at": moment}
                row = model(**(made | values))
                columns = [column for column in table.columns.keys() if hasattr(row, column)]
                connection.execute(table.insert().values({column: getattr(row, column) for column in columns}))
                moment += timedelta(minutes=1)


if __name__ == "__main__":
    main()
