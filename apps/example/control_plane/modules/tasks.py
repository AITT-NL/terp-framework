"""Authority the app registers for tasks."""

from __future__ import annotations

from terp.core import OperationDefinition

TASKS_LIST = OperationDefinition(id="tasks.list_tasks", label="List every task")
TASKS_CREATE = OperationDefinition(id="tasks.create_task", label="Add a new task")
TASKS_GET = OperationDefinition(id="tasks.get_task", label="View a task")
TASKS_UPDATE = OperationDefinition(id="tasks.update_task", label="Edit a task")
TASKS_DELETE = OperationDefinition(id="tasks.delete_task", label="Delete a task")

TASKS_OPERATIONS = (
    TASKS_LIST,
    TASKS_CREATE,
    TASKS_GET,
    TASKS_UPDATE,
    TASKS_DELETE,
)
TASKS_PERMISSIONS = ()
TASKS_EVENTS = ()
TASKS_JOBS = ()
TASKS_SCHEDULES = ()

# Existing migration history. Remove an entry when its table leaves.
LEGACY_TABLES = ('task',)
