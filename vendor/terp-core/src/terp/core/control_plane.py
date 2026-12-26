"""The app-level control plane: one validated authority map per application."""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from types import ModuleType

from terp.core.audit import AuditPolicy
from terp.core.events import EventCatalog, EventDefinition
from terp.core.jobs import JobCatalog, JobDefinition
from terp.core.module_spec import ModuleSpec, Policy
from terp.core.operations import OperationCatalog, OperationDefinition
from terp.core.passwords import PasswordPolicy
from terp.core.permissions import Permission, PermissionModel
from terp.core.routing import declared_route_policy, iter_declaring_routes
from terp.core.scheduling import ScheduleCatalog, ScheduleDefinition
from terp.core.security import SecurityConfig


def _in_own_roles(spec: ModuleSpec, policy: Policy) -> ModuleSpec:
    """A copy of *spec* that knows its manifest, which is how a check finds the module's files."""
    answer = replace(spec, policy=policy)
    object.__setattr__(answer, "_manifest", spec)
    return answer


@dataclass(frozen=True)
class ControlPlane:
    """Central authority configuration consumed by ``create_app``.

    Permissions, security, audit, the event catalog, and the job catalog are the
    registries wired into the runtime path today. Realtime and database registries
    attach to this aggregate in later slices.
    """

    permissions: PermissionModel = field(default_factory=PermissionModel.default)
    security: SecurityConfig = field(default_factory=SecurityConfig.default)
    audit: AuditPolicy = field(default_factory=AuditPolicy.default)
    events: EventCatalog = field(default_factory=EventCatalog.default)
    passwords: PasswordPolicy = field(default_factory=PasswordPolicy.default)
    jobs: JobCatalog = field(default_factory=JobCatalog.default)
    operations: OperationCatalog = field(default_factory=OperationCatalog.default)
    schedules: ScheduleCatalog = field(default_factory=ScheduleCatalog.default)
    job_system_actor_id: uuid.UUID | None = None
    #: Updated templates name the registry files the app chose. A legacy app can opt in one module at a time.
    #: Each registered module's permissions, events, jobs and schedules are added to the catalogs
    #: passed here; its operations reach the operation catalog through control_plane/operations.py.
    module_authority: ModuleAuthority | None = None

    def __post_init__(self) -> None:
        # The template passes module_authority alone, so the catalogs an app put on this call
        # itself (as earlier guides said, `ControlPlane(jobs=job_catalog)`) survive a template
        # update. A definition the app already spliced in is the same object: not added twice.
        authority = self.module_authority
        if authority is None:
            return
        # Each catalog holds its definitions under its own name: `jobs.jobs`, `events.events`.
        for name in ("permissions", "events", "jobs", "schedules"):
            catalog = getattr(self, name)
            held = tuple(getattr(catalog, name))
            have = {id(item) for item in held}
            missing = tuple(item for item in getattr(authority, name) if id(item) not in have)
            if missing:
                object.__setattr__(self, name, replace(catalog, **{name: (*held, *missing)}))

    @classmethod
    def default(cls) -> ControlPlane:
        """Compatibility control plane for existing apps."""
        return cls()

    def resolved(self, specs: Sequence[ModuleSpec]) -> list[ModuleSpec]:
        """*specs* with each policy in this app's own roles (ADR 0283). Idempotent."""
        return [
            spec
            if spec.policy is None or (policy := spec.policy.resolved(self.permissions)) is spec.policy
            else _in_own_roles(spec, policy)
            for spec in specs
        ]

    def validation_errors(self, specs: Sequence[ModuleSpec]) -> tuple[str, ...]:
        """Return every control-plane reference error in *specs*."""
        specs = self.resolved(specs)
        errors: list[str] = []
        registered = (
            {file.__name__.split(".")[-1]: file for file in self.module_authority.registries}
            if self.module_authority is not None else None
        )
        for spec in specs:
            if registered is not None:
                if spec.ownership is None and spec.name in registered:
                    errors.append(f"Module {spec.name!r} has a registered file. Declare ownership in ModuleSpec.")
                elif spec.ownership is not None and registered.get(spec.name) is not spec.ownership.registry:
                    errors.append(
                        f"Module {spec.name!r} must use the exact file the app registers in control_plane/app_modules.py."
                    )
            if spec.ownership is not None:
                errors.extend(spec.ownership.validation_errors(spec.name, spec.services))
            errors.extend(self._policy_errors(spec))
            errors.extend(self._event_errors(spec))
            errors.extend(self._job_errors(spec))
            errors.extend(self._permission_errors(spec))
        errors.extend(self._schedule_errors())
        return tuple(errors)

    def production_problems(self) -> list[str]:
        """Reasons this control plane is unsafe to boot in production.

        There is exactly one today, and it is the promise this aggregate makes on its
        own field. ``job_system_actor_id`` is documented as the stand-in actor a job runs
        as when no user originated it, *so that a job's writes are never silently
        unstamped* — in :func:`terp.core.create_app`, again in
        :mod:`terp.core.scheduling` for a schedule, and a third time in ``terp guide
        jobs``. The field is optional and defaults to ``None``, so an app that declares a
        job or a schedule and never sets it passes every other boot check and then writes
        rows whose ``created_by_id`` answers **nobody** — the one answer a provenance
        column must not give, and one no unit test catches, because an unattributed row
        is still a row.

        Reported here rather than refused in :meth:`validation_errors`, and rather than
        papered over with a reserved sentinel actor. Development and test deliberately
        run without a system principal and keep booting (``create_app`` warns instead);
        production writing unattributable rows is the case the promise was made for. A
        sentinel default was the other candidate and is worse: the column is FK-less, so
        a constant would store fine and resolve to no principal anywhere, turning "no
        actor" into "an actor that cannot be looked up" — the same defect, harder to
        see. Mirrors :meth:`~terp.core.SecurityConfig.production_problems` and
        :meth:`~terp.core.PasswordPolicy.production_problems`.
        """
        if self.job_system_actor_id is not None:
            return []
        declared = len(self.jobs.jobs) + len(self.schedules.schedules)
        if declared == 0:
            return []
        subject = "declaration" if declared == 1 else "declarations"
        return [
            f"the control plane carries {declared} background {subject} (jobs and "
            "schedules) and no job_system_actor_id, so every write a job makes is "
            "stamped with no actor at all; pass "
            "ControlPlane(job_system_actor_id=<the app's system principal>) so the "
            "provenance trail names something, or drop the declarations if this app "
            "runs no background work"
        ]

    def _policy_errors(self, spec: ModuleSpec) -> list[str]:
        """Policy references must resolve to the declared role/permission, by value.

        Two different failures, reported differently because the fix differs. An
        *undeclared* reference is a name the model does not register. A *shadow* is a name
        it does register, cited with a different rank floor — which boots clean, enforces
        the floor the policy carries, and is displayed everywhere as the floor that was
        declared.
        """
        # A route's own policy replaces the module's, so the same permission may not be held by
        # another role there (ADR 0283).
        routes = () if spec.router is None else iter_declaring_routes(spec.router.routes)
        cited = [spec.policy, *(declared_route_policy(route.endpoint) for route in routes)]
        errors = [
            f"module {spec.name!r} policy cites {requirement.label!r} with another held_from than "
            "the control plane declares, so a role would get in without the grant the "
            "declaration asks, or be refused where it asks none. Reference the declared object."
            for requirement in dict.fromkeys(
                self.permissions.held_otherwise(
                    asked
                    for policy in cited
                    if policy is not None and not policy.is_public
                    for asked in (policy.read_requirement, policy.write_requirement)
                )
            )
        ]
        if spec.policy is None or spec.policy.is_public:
            return errors
        requirements = (spec.policy.read_requirement, spec.policy.write_requirement)
        errors.extend(
            f"module {spec.name!r} policy references undeclared {requirement.label!r}"
            for requirement in self.permissions.missing_requirements(requirements)
        )
        # Deduplicated because a policy very commonly cites the same authority for both
        # reads and writes, and this message is long enough that saying it twice in one
        # semicolon-joined BootError buries the second half of the error.
        shadowed = dict.fromkeys(self.permissions.shadowed_requirements(requirements))
        errors.extend(
            f"module {spec.name!r} policy cites {requirement.label!r} with rank floor "
            f"{requirement.min_rank}, but the control plane declares it at "
            f"{self.permissions.declared_rank(requirement)}. At least one declared role "
            "sits between the two, so the policy admits or refuses someone the "
            "declaration does not — it would be enforced at the floor it carries while "
            "every view reports the declared one. Reference the declared object from the "
            "control plane rather than constructing another."
            for requirement in shadowed
        )
        return errors

    def _event_errors(self, spec: ModuleSpec) -> list[str]:
        """Every emitted/subscribed event must be the registered catalog entry (no drift)."""
        errors: list[str] = []
        for relation, definitions in (("emits", spec.emits), ("subscribes", spec.subscribes)):
            for definition in self.events.missing_events(definitions):
                errors.append(
                    f"module {spec.name!r} {relation} event {definition.name!r} "
                    "that is not registered in the events catalog; declare it or "
                    "reference the existing catalog constant"
                )
        return errors

    def _permission_errors(self, spec: ModuleSpec) -> list[str]:
        """Every permission a module claims must be the registered entry (no drift).

        The same guarantee, in the same words, that ``_event_errors`` and ``_job_errors``
        already make for their catalogs. Matched by value, so a module cannot claim
        ``notes.delete`` with a floor or a label the control plane does not declare and then
        have a permission editor render its version of the row.
        """
        return [
            f"module {spec.name!r} claims permission {permission.name!r} that is not "
            "registered in the control plane's PermissionModel, or is registered with a "
            "different minimum role or label; declare it there or reference the existing "
            "constant"
            for permission in self.permissions.missing_permissions(spec.permissions)
        ]

    def _job_errors(self, spec: ModuleSpec) -> list[str]:
        """Every declared job must be the registered catalog entry (no drift, like events)."""
        return [
            f"module {spec.name!r} declares job {definition.name!r} that is not "
            "registered in the jobs catalog; declare it or reference the existing "
            "catalog constant"
            for definition in self.jobs.missing_jobs(spec.jobs)
        ]

    def _schedule_errors(self) -> list[str]:
        """Every schedule must enqueue a job registered in the jobs catalog (no drift).

        The boot half of the scheduler seam: a :class:`~terp.core.ScheduleDefinition` carries
        a typed :class:`~terp.core.JobDefinition`, and that job must be the canonical catalog
        entry — so a schedule can never trigger a job the app does not declare (validated
        against the same :class:`~terp.core.JobCatalog`, by value, like the jobs check).
        """
        return [
            f"schedule {schedule.name!r} enqueues job {schedule.job.name!r} that is not "
            "registered in the jobs catalog; declare the job or reference the existing "
            "catalog constant"
            for schedule in self.schedules.missing_jobs(self.jobs)
        ]



@dataclass(frozen=True)
class ModuleAuthority:
    """The five catalogs' inputs from the files the app explicitly registers.

    There is no discovery. An extra file or a business module cannot register
    itself. The catalogs still own uniqueness and value checks.
    """

    registries: tuple[ModuleType, ...] = ()
    operations: tuple[OperationDefinition, ...] = ()
    permissions: tuple[Permission, ...] = ()
    events: tuple[EventDefinition, ...] = ()
    jobs: tuple[JobDefinition, ...] = ()
    schedules: tuple[ScheduleDefinition, ...] = ()

    @classmethod
    def from_modules(cls, *files: ModuleType) -> ModuleAuthority:
        """Read all five typed sets from each control_plane.modules.<name>."""
        seen = set()
        for file in files:
            parent, _, name = file.__name__.rpartition(".")
            if parent != "control_plane.modules" or name.startswith("_") or name in seen:
                raise ValueError(
                    f"Register {file.__name__!r} once, from control_plane.modules.<name>"
                )
            seen.add(name)

        def collect(kind, expected):
            for file in files:
                key = file.__name__.split(".")[-1].upper() + "_" + kind
                values = vars(file).get(key)
                if not isinstance(values, tuple) or not all(isinstance(v, expected) for v in values):
                    raise ValueError(f"{file.__name__}.{key} must be a tuple of {expected.__name__}")
                yield from values

        return cls(
            registries=files,
            operations=tuple(collect("OPERATIONS", OperationDefinition)),
            permissions=tuple(collect("PERMISSIONS", Permission)),
            events=tuple(collect("EVENTS", EventDefinition)),
            jobs=tuple(collect("JOBS", JobDefinition)),
            schedules=tuple(collect("SCHEDULES", ScheduleDefinition)),
        )


__all__ = ["ControlPlane", "ModuleAuthority"]
