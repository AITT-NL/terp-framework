"""``tasks`` manifest."""

from __future__ import annotations

from terp.core import ModuleSpec, Policy

from terp.core.module_names import ModuleOwnership
from control_plane.modules import tasks as registry
from app.modules.tasks import event_handlers  # noqa: F401  (registers subscribers)
from app.modules.tasks.router import router
from app.modules.tasks.service import TaskService
from control_plane.modules.notes import NOTE_CREATED

module = ModuleSpec(
    ownership=ModuleOwnership(__package__, registry, migration_label="tasks"),
    name="tasks",
    router=router,
    services=(TaskService,),
    policy=Policy.default(),
    subscribes=[NOTE_CREATED],
)
