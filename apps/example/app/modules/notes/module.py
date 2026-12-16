"""``notes`` manifest — the entire public surface a module exposes.

``Policy.default()`` gives secure-by-default authz: authenticated reads (VIEWER),
mutations require EDITOR. The composition root mounts the router behind a guard
derived from this policy.

The delete route then adds a **named permission** on top of that write tier (see
``control_plane/modules/notes.py``), which is why ``requires`` names the ``access``
capability: the route imports ``require_permission`` from it, and the declared edge
(ADR 0087) is what says out loud that this module does not work without it. The boot
refuses to mount a module whose declared dependency is not installed, so the
requirement cannot silently degrade into an unguarded delete.

``permissions`` claims that permission for this module, which is what puts it on the
``notes`` row of a permission editor rather than leaving its module to be guessed from the
dotted prefix. The boot cross-checks the claim against the control plane by value.
"""

from __future__ import annotations

from terp.core import ModuleAccess, ModuleSpec, Policy

from terp.core.module_names import ModuleOwnership
from control_plane.modules import notes as registry
from app.modules.notes.router import router
from app.modules.notes.service import NoteService
from control_plane.modules.notes import NOTE_CREATED
from control_plane.modules.notes import NOTES_DELETE_PERMISSION

module = ModuleSpec(
    ownership=ModuleOwnership(__package__, registry, migration_label="notes"),
    name="notes",
    router=router,
    services=(NoteService,),
    requires=("access",),
    permissions=(NOTES_DELETE_PERMISSION,),
    access=ModuleAccess(label="Notes", assignable=True),
    policy=Policy.default(),
    emits=[NOTE_CREATED],
)
