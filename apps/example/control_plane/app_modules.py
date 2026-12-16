"""App-owned registration. Only these control-plane files supply authority."""

from terp.core import ModuleAuthority

from control_plane.modules import notes as _notes
from control_plane.modules import tasks as _tasks
from control_plane.modules import journals as _journals
from control_plane.modules import projects as _projects
from control_plane.modules import quotes as _quotes

authority = ModuleAuthority.from_modules(
    _notes,
    _tasks,
    _journals,
    _projects,
    _quotes,
)
