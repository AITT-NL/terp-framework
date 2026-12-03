"""Example-app grants for deleting notes and changing quote status.

``notes`` is an ordinary CRUD module: ``Policy.default()`` lets a VIEWER read and an
EDITOR write. That tier answers "may this person change notes?" — and for deletion it
answers the wrong question. Destroying a note is not the same decision as editing one,
and an app that cannot separate them has to choose between letting every editor delete
or letting nobody. So deletion is gated on :data:`NOTES_DELETE_PERMISSION` *in addition*
to the module's write tier: an editor may write, and may delete only if someone has said
so (``terp grant add <who> notes.delete``).

The ``min_role`` floor is EDITOR to match the module's write tier. A route-level
``require_permission`` checks only the grant, so the floor is not consulted on this
route — it is what makes ``terp grant`` warn when the permission is granted to a subject
who could not write a note anyway, which is a grant that would sit in the table and
never fire.

Approving or reopening a quote requires ``quotes.approve``. Ordering an approved
quote requires ``quotes.place``. The quote model binds each grant to its move.
"""

from __future__ import annotations

from terp.core import EDITOR, LabelCoverage, Permission, PermissionModel

#: Deleting a note — the destructive half of ``notes``, separated from "may write".
NOTES_DELETE_PERMISSION = Permission(
    "notes.delete",
    min_role=EDITOR,
    label="Delete a note someone else wrote",
)

QUOTES_APPROVE = Permission("quotes.approve", min_role=EDITOR, label="Approve or reopen a quote")
QUOTES_PLACE = Permission("quotes.place", min_role=EDITOR, label="Place an approved quote")

permission_model = PermissionModel(
    permissions=(NOTES_DELETE_PERMISSION, QUOTES_APPROVE, QUOTES_PLACE),
    label_coverage=LabelCoverage.STRICT,
)

__all__ = ["NOTES_DELETE_PERMISSION", "QUOTES_APPROVE", "QUOTES_PLACE", "permission_model"]
