"""The compose files a deployment of this app runs, read once for every check that asks.

``deployment.json`` names them: ``compose.file``, with ``compose.overrides`` merged over it in
order (ADR 0184). An app without that file, or with an unmanaged deployment, has the
template's ``docker-compose.prod.yml`` or no compose profile at all. ``deploy-safety`` and the
process half of ``production-readiness`` read the files through here, so both judge what
ships, as the truth check of ``terp verify --only deployment`` does.

A declaration that cannot be read, and a declared file that is missing or is no compose file,
are a *problem* and never "nothing to check": the app says it deploys something.
"""

from __future__ import annotations

import pathlib
from dataclasses import dataclass, field
from typing import Any

#: The profile the template writes, and the one read where nothing is declared.
DEFAULT_PROFILE = "docker-compose.prod.yml"


@dataclass(frozen=True)
class DeployedProfile:
    """What a deployment runs: its files by name, and the profile they merge into."""

    names: tuple[str, ...]
    #: The merged profile, ``!reset`` and ``!override`` applied. Empty beside a problem.
    compose: dict[str, Any] = field(default_factory=dict)
    #: Each file as it is written, for a question about the text and not about what runs.
    files: dict[str, dict[str, Any]] = field(default_factory=dict)
    problem: str | None = None

    @property
    def label(self) -> str:
        """The files in the order they are merged, as the deployment check names them."""
        return " + ".join(self.names)


def _unestablished(label: str, message: str) -> str:
    said = " ".join(message.removeprefix("compose.file ").split())
    return f"what {label} deploys cannot be established: {said}"


def read_compose(path: pathlib.Path) -> tuple[dict[str, Any], str | None]:
    """One compose file, or why nothing can be said about it."""
    from terp.arch.deployment.profile import profile_from_text

    compose, findings = profile_from_text(path.read_text(encoding="utf-8"), path.name)
    return compose, _unestablished(path.name, findings[0].message) if findings else None


def deployed_profile(project_root: pathlib.Path) -> DeployedProfile | None:
    """The profile *project_root* deploys, or ``None`` where no compose file does."""
    from terp.arch.deployment import DEPLOYMENT_FILE, Declaration, readable, resolve_profile

    declared, unread = readable(project_root)
    if unread:
        said = f"{unread[0].message}. `terp verify --only deployment` reports everything it finds"
        return DeployedProfile((DEPLOYMENT_FILE,), problem=_unestablished(DEPLOYMENT_FILE, said))
    if isinstance(declared, Declaration):
        names = declared.profile_files
        compose, findings = resolve_profile(project_root, declared)
        if findings:
            label = " + ".join(names)
            return DeployedProfile(names, problem=_unestablished(label, findings[0].message))
    elif (project_root / DEFAULT_PROFILE).is_file():
        names = (DEFAULT_PROFILE,)
        compose, problem = read_compose(project_root / DEFAULT_PROFILE)
        if problem:
            return DeployedProfile(names, problem=problem)
    else:
        return None
    return DeployedProfile(names, compose, {n: read_compose(project_root / n)[0] for n in names})


__all__ = ["DEFAULT_PROFILE", "DeployedProfile", "deployed_profile", "read_compose"]
