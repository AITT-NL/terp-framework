"""Does the production profile run a process for the work the control plane declares?

The profile half of ``terp verify --only production-readiness`` (ADR 0227). Without a process
for it, declared work does not happen while the API starts and reports healthy, and nothing
at boot says so; it is reported apart from the boot refusals, each problem with its own
consequence.

What is required follows the engines installed in the gate's environment, which is the
app's (``uv run terp verify``), so it is what the image installs:

* a declared job needs ``terp jobs worker --forever`` where ``terp-cap-outbox`` is
  installed, a Celery worker where ``terp-cap-jobs-celery`` is, either where both are, and
  nothing where neither is: the default queue then runs a job inline, where it is enqueued;
* a declared schedule needs ``terp jobs scheduler``, whichever queue its job goes to, and
  that needs ``terp-cap-scheduler-apscheduler``: without it the scheduler stops at start, and
  the remedy starts with installing it. Celery beat knows nothing of the control plane's
  schedules (ADR 0280), so an app's own beat does not count.

A service counts only when a plain ``docker compose up`` starts it and keeps it running: not
one under ``profiles``, scaled to 0 (``scale`` or ``deploy.replicas``), with a string command
Compose cannot split, nor ``terp jobs worker`` as an argument list without ``--forever``
that nothing restarts after a clean exit (``deploy.restart_policy`` before ``restart``, as
Compose reads them), which is a single drain. A shell string is read only for the words: one
that names ``terp jobs worker`` counts, as older profiles wrapped a single drain in a shell
loop, and what that shell really runs is a residual this check cannot read. A ``celery``
command is read by its subcommand, past its options and their values (``-A worker.app beat``
runs no worker). A shell string may start several: ``celery … beat & celery … worker`` runs a
worker, and after one left in the foreground the shell starts nothing more.

Independent of declared work, ``compose.runtime-role.yml`` must not name a service the
profile does not define: Compose refuses that stack. It is how a generated build meets a
template update whose overlay names a ``worker`` its own profile has not rendered yet.

The profile is what ``deployment.json`` names, its overrides merged over it, or
``docker-compose.prod.yml`` where nothing is declared (:mod:`terp.cli.deployed_profile`), as
``deploy-safety`` reads it. A project with neither is deployed some other way, and which
process runs its work is the deploy tool's business (ADR 0184): a note, never a red. A file
that does not parse is a red, as in ``deploy-safety``, and so is one that holds no mapping,
which the loader refuses as Compose would; one with no services runs none.
"""

from __future__ import annotations

import importlib.util
import pathlib
import re
import shlex
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Any

from terp.cli.deployed_profile import (
    DEFAULT_PROFILE,
    DeployedProfile,
    deployed_profile,
    read_compose,
)
from terp.core import ControlPlane

#: The overlay that gives the profile's services the runtime role (ADR 0227).
RUNTIME_ROLE_OVERLAY = "compose.runtime-role.yml"

#: The module each engine installs, as the gate's environment is asked for it.
OUTBOX = "terp.capabilities.outbox"
CELERY_JOBS = "terp.capabilities.jobs_celery"
APSCHEDULER = "terp.capabilities.scheduler_apscheduler"

_SHELL_WORDS = {
    "terp-worker": re.compile(r"\bterp\s+jobs\s+worker\b"),
    "terp-scheduler": re.compile(r"\bterp\s+jobs\s+scheduler\b"),
}
#: Celery's options before its subcommand that take the next word as their value.
_CELERY_VALUED = frozenset(
    {"-A", "--app", "-b", "--broker", "--result-backend", "--loader", "--config", "--workdir"}
)
#: A daemon of its own: the shell goes on to the next command.
_CELERY_DETACHED = frozenset({"-D", "--detach"})
#: What a shell string holds besides its commands: a comment, a continued line, and a
#: redirection whose ``&`` ends no command.
_SHELL_ASIDES = re.compile(r"(?:^|(?<=\s))#[^\n]*|\\\n|[0-9]*[<>]&[0-9-]*|&>>?")
#: One command of a shell string, and what ends it.
_SHELL_COMMAND = re.compile(r"([^;&|\n]+)(&&|\|\||[;&|\n]|$)")
_LOOPING_RESTARTS = ("always", "unless-stopped")
_SHOWN = 5
#: Each role's Terp command.
_COMMANDS = {
    "worker": '["terp", "jobs", "worker", "--forever"]',
    "scheduler": '["terp", "jobs", "scheduler"]',
}
_APSCHEDULER_DIST = "terp-cap-scheduler-apscheduler"


def installed(module: str) -> bool:
    """Whether *module* is installed in this environment, found without importing it."""
    try:
        return importlib.util.find_spec(module) is not None
    except (ImportError, ValueError):
        return False


def _restarts(service: dict[str, Any]) -> bool:
    """Whether Compose starts *service* again after a clean exit."""
    deploy = service.get("deploy")
    policy = deploy.get("restart_policy") if isinstance(deploy, dict) else None
    if isinstance(policy, dict):  # set, it is read instead of `restart`
        return policy.get("condition", "any") == "any"
    return service.get("restart") in _LOOPING_RESTARTS


def _celery(words: Sequence[str]) -> str | None:
    """The long-running Celery process *words* start, ``worker`` or ``beat``, if any.

    After the ``celery`` executable come its options, then the subcommand, read as a whole
    word. An option's value (``-A worker.celery``) is skipped, so a name that merely contains
    the word is not read as the subcommand.
    """
    for start, word in enumerate(words):
        if pathlib.PurePosixPath(word).name != "celery":
            continue
        at = start + 1
        while at < len(words) and words[at].startswith("-"):
            at += 2 if words[at] in _CELERY_VALUED else 1
        if at < len(words) and words[at] in ("worker", "beat"):
            return words[at]
    return None


def _shell_runs_celery_worker(text: str) -> bool:
    """Whether the shell string *text* gets to a Celery worker.

    Neither a worker nor beat ends, so after the first one that stays in the foreground the
    shell starts nothing more.
    """
    for command, end in _SHELL_COMMAND.findall(_SHELL_ASIDES.sub(" ", text)):
        words = command.split()
        process = _celery(words)
        if process == "worker":
            return True
        if process and end not in ("&", "|") and _CELERY_DETACHED.isdisjoint(words):
            return False
    return False


def _runs(service: dict[str, Any]) -> set[str]:
    """The processes *service* keeps running under a plain ``docker compose up``."""
    deploy = service.get("deploy")
    replicas = deploy.get("replicas") if isinstance(deploy, dict) else None
    if service.get("profiles") or service.get("scale") == 0 or replicas == 0:
        return set()
    argv: list[str] = []
    for key in ("entrypoint", "command"):
        value = service.get(key)
        if isinstance(value, list):
            argv.extend(str(item) for item in value)
        elif isinstance(value, str):
            try:
                argv.extend(shlex.split(value))  # how Compose splits a string command
            except ValueError:  # unbalanced quotes: Compose refuses the service, too
                return set()
    found = {name for name, words in _SHELL_WORDS.items() if words.search(" ".join(argv))}
    # The argument list first; failing that, a shell string inside it (`sh -c "celery …"`).
    process = _celery(argv)
    if process == "worker" or (
        process is None and any(_shell_runs_celery_worker(word) for word in argv if " " in word)
    ):
        found.add("celery-worker")
    at = next(
        (
            index
            for index, word in enumerate(argv)
            if pathlib.PurePosixPath(word).name == "terp"
            and argv[index + 1 : index + 3] == ["jobs", "worker"]
        ),
        None,
    )
    if at is not None and "--forever" not in argv[at + 3 :] and not _restarts(service):
        found.discard("terp-worker")  # a single drain that exits, and stays exited
    return found


def _services(compose: dict[str, Any]) -> dict[str, Any]:
    services = compose.get("services")
    return services if isinstance(services, dict) else {}


def _named(names: Sequence[str]) -> str:
    shown = ", ".join(names[:_SHOWN])
    return f"{shown} and {len(names) - _SHOWN} more" if len(names) > _SHOWN else shown


def _remedy(role: str, *, terp: bool = True, celery: bool = False, install: bool = False) -> str:
    """How to add the *role* service, led by the engine that is installed."""
    argv, said = _COMMANDS[role], []
    if terp:
        lead = (
            f"Install {_APSCHEDULER_DIST} (`uv add {_APSCHEDULER_DIST}`), then add"
            if install
            else "Add"
        )
        said.append(
            f"{lead} a service on the backend image with `command: {argv}` (an image's CMD "
            "is not read: the command must be written in the profile), re-render the "
            "template (`copier update`), whose profile runs both the worker and the "
            f'scheduler, or, under "build": "generated", declare a unit with "role": "{role}" '
            "in deployment.json and run `uv run terp deployment render`."
        )
    if celery:
        said.append(
            f"{'Or run' if terp else 'Run'} a Celery worker as a service: "
            "`celery -A <your celery app> worker`."
        )
    return " ".join(said)


def _overlay_problem(project_root: pathlib.Path, profile: DeployedProfile) -> str | None:
    """The services the runtime-role overlay names and the profile does not define.

    A declaration may list the overlay among its overrides, which merges it into the
    profile, so what it names itself defines nothing.
    """
    path = project_root / RUNTIME_ROLE_OVERLAY
    if not path.is_file():
        return None
    overlay, unreadable = read_compose(path)
    if unreadable:
        return f"profile: {unreadable}"
    defined = {
        service
        for name, compose in profile.files.items()
        if name != RUNTIME_ROLE_OVERLAY
        for service in _services(compose)
    }
    missing = [name for name in _services(overlay) if name not in defined]
    if not missing:
        return None
    listed = ", ".join(f"`{name}`" for name in missing)
    return (
        f"profile: {RUNTIME_ROLE_OVERLAY} names {listed}, which {profile.label} does not "
        f'define, so Compose refuses the stack (service "{missing[0]}" has neither an image '
        'nor a build context specified). Under "build": "generated", declare the missing '
        'units in deployment.json and run `uv run terp deployment render`; under "build": '
        f'"own", re-render the template (`copier update`), add the services to {profile.label}, '
        "or point the overlay at your own service names and remove its entries for services "
        "you do not run."
    )


def _runners(*named: tuple[str, bool]) -> str:
    return " or ".join(name for name, present in named if present)


def _worker_problem(label: str, jobs: Sequence[str], *, outbox: bool, celery: bool) -> str:
    runners = _runners(("`terp jobs worker --forever`", outbox), ("a Celery worker", celery))
    return (
        f"jobs: the control plane declares {len(jobs)} job(s) ({_named(jobs)}) and no service "
        f"in {label} runs {runners}, so a job enqueued on the app's durable queue is "
        "never run, and nothing at boot says so. "
        + _remedy("worker", terp=outbox, celery=celery)
    )


def _scheduler_problem(label: str, schedules: Sequence[str], *, apscheduler: bool) -> str:
    return (
        f"schedules: the control plane declares {len(schedules)} schedule(s) "
        f"({_named(schedules)}) and no service in {label} runs `terp jobs scheduler`, "
        "so no declared schedule ever fires, and nothing at boot says so. "
        + _remedy("scheduler", install=not apscheduler)
    )


@dataclass(frozen=True)
class DeclaredWork:
    """What the deployed profile does for the declared work.

    *problems* is what it lacks, *runs* the processes it was found to run, *note* the reason
    this half was not judged, and *label* the files that were read.
    """

    problems: list[str] = field(default_factory=list)
    runs: list[str] = field(default_factory=list)
    note: str | None = None
    label: str = DEFAULT_PROFILE


def declared_work(project_root: pathlib.Path, plane: ControlPlane) -> DeclaredWork:
    """Hold the profile *project_root* deploys against the work *plane* declares."""
    from terp.cli.verify import NOTE_PREFIX

    jobs = [job.name for job in plane.jobs.jobs]
    schedules = [schedule.name for schedule in plane.schedules.schedules]
    outbox, celery = installed(OUTBOX), installed(CELERY_JOBS)
    apscheduler = installed(APSCHEDULER)
    need_worker = bool(jobs) and (outbox or celery)
    needed = [
        role
        for role, need in (("the worker", need_worker), ("the scheduler", bool(schedules)))
        if need
    ]
    if not needed and not (project_root / RUNTIME_ROLE_OVERLAY).is_file():
        return DeclaredWork()
    profile = deployed_profile(project_root)
    if profile is None:
        note = (
            f"{NOTE_PREFIX}no {DEFAULT_PROFILE} - whether a service runs {' and '.join(needed)} "
            "the declared work needs was not judged: which process runs it is the deploy "
            "tool's business (ADR 0184)"
        )
        return DeclaredWork(note=note if needed else None)
    label = profile.label
    if profile.problem:
        return DeclaredWork([f"profile: {profile.problem}"], label=label)
    services = _services(profile.compose)
    problems = [problem for problem in (_overlay_problem(project_root, profile),) if problem]
    running = set().union(*(_runs(s) for s in services.values() if isinstance(s, dict)))
    drains = {*(["terp-worker"] if outbox else []), *(["celery-worker"] if celery else [])}
    runs: list[str] = []
    if need_worker and running & drains:
        runs.append("worker")
    elif need_worker:
        problems.append(_worker_problem(label, jobs, outbox=outbox, celery=celery))
    if schedules and "terp-scheduler" not in running:
        problems.append(_scheduler_problem(label, schedules, apscheduler=apscheduler))
    elif schedules and apscheduler:
        runs.append("scheduler")
    elif schedules:
        problems.append(
            f"schedules: {label} runs `terp jobs scheduler` for {len(schedules)} "
            f"declared schedule(s) ({_named(schedules)}) and {_APSCHEDULER_DIST} is not "
            "installed, so that scheduler stops at start (and, under a restart policy, "
            "restarts in a loop) and no schedule fires. Install it (`uv add "
            f"{_APSCHEDULER_DIST}`)."
        )
    return DeclaredWork(problems, runs, label=label)


def declared_work_verdict(
    project_root: pathlib.Path, plane: ControlPlane
) -> Callable[[int, str], tuple[int, str]]:
    """Fold this half into the production-readiness lane's verdict on the boot half.

    The returned function takes the boot half's ``(exit_code, output)``. What the profile
    lacks follows the boot refusals as a section of its own, since the boot refusals'
    sentence (each raises ``BootError``) is not true of it, and with no boot refusal it is
    the whole output. The note that this half was not judged is kept in either verdict; a
    green otherwise names the processes it found.
    """
    work = declared_work(project_root, plane)
    red = (
        f"{work.label} would not run this app as declared (ADR 0227):\n"
        + "\n".join(f"  {problem}" for problem in work.problems)
        if work.problems
        else ""
    )

    def finish(exit_code: int, output: str) -> tuple[int, str]:
        if exit_code or red:
            parts = (output if exit_code else "", red, work.note or "")
            return exit_code or 1, "\n".join(part for part in parts if part)
        if work.note is not None:
            return 0, f"{work.note}\n{output}"
        if work.runs:
            return 0, f"{output}, and {work.label} runs the " + " and the ".join(work.runs)
        return 0, output

    return finish


__all__ = [
    "APSCHEDULER",
    "CELERY_JOBS",
    "OUTBOX",
    "RUNTIME_ROLE_OVERLAY",
    "DeclaredWork",
    "declared_work",
    "declared_work_verdict",
    "installed",
]
