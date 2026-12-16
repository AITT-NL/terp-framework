"""Authority the app registers for projects."""

from __future__ import annotations

from terp.core import OperationDefinition

PROJECTS_LIST = OperationDefinition(
    id="projects.list_projects", label="List every project"
)
PROJECTS_CREATE = OperationDefinition(
    id="projects.create_project", label="Start a new project"
)
PROJECTS_GET = OperationDefinition(id="projects.get_project", label="View a project")
PROJECTS_UPDATE = OperationDefinition(
    id="projects.update_project", label="Edit a project"
)
PROJECTS_DELETE = OperationDefinition(
    id="projects.delete_project", label="Delete a project"
)

PROJECTS_OPERATIONS = (
    PROJECTS_LIST,
    PROJECTS_CREATE,
    PROJECTS_GET,
    PROJECTS_UPDATE,
    PROJECTS_DELETE,
)
PROJECTS_PERMISSIONS = ()
PROJECTS_EVENTS = ()
PROJECTS_JOBS = ()
PROJECTS_SCHEDULES = ()

# Existing migration history. Remove an entry when its table leaves.
LEGACY_TABLES = ('project',)
