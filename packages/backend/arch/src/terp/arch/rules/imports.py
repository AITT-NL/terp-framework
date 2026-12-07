"""Import-boundary rules: modules use only the public surface, never each other.

Pairs with the layering keystone — ``terp.core`` exposes a public surface and
forbids ``_internal`` imports, and leaf modules stay independent.
"""

from __future__ import annotations

import ast
import importlib.util
import pathlib
from collections.abc import Iterator

from terp.arch._ast import _SECURITY_SKIP_DIRS, iter_imports, iter_python_files, parse
from terp.arch.rules._support import (
    ArchViolation,
    _imported_modules,
    _module_parts,
    _module_under,
    _rel,
)
from terp.arch.rules.dependencies import declared_dependency_graph
from terp.arch.rules.patching import _dotted, _File


#: Kernel-only controls of the owner read filter (ADR 0237), refused by name wherever a kernel
#: or capability module that imported them would let an app module reach them: a module's
#: own imports are attributes of it, so ``from terp.capabilities.files.service import
#: vouched_owner_read`` would otherwise pass. Held equal to
#: ``terp.core._internal.row_reader.KERNEL_ONLY_CONTROLS`` by the harness's tests.
KERNEL_ONLY_CONTROLS = frozenset(
    {
        "bind_job_reader",
        "bind_request_reader",
        "current_row_reader",
        "owner_read_is_vouched",
        "vouched_owner_read",
    }
)


_CONTROL_REMEDY = (
    "only the kernel binds a reader or vouches for a read. Load the row through its service, "
    "or serve a file through its declared FileRef (load_for, link_for)"
)
_PUBLIC_REMEDY = "use the public terp.core surface instead"
#: The calls that import a module named by a string.
_IMPORTERS = frozenset({"import_module", "importlib.import_module", "__import__"})
#: The packages that define the control names rather than reach them: the kernel, which holds
#: them and its own internal namespace, and this checker, which keeps a copy to refuse them by.
#: A package an app's check scans cannot take either name without shadowing the framework.
_NAME_OWNERS = frozenset({"terp.core", "terp.arch"})


def _is_internal(module: str) -> bool:
    return module == "terp.core._internal" or module.startswith("terp.core._internal.")


def _static_text(node: ast.AST | None) -> str | None:
    """A string the source spells out: a literal, or literals joined with ``+``."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        left, right = _static_text(node.left), _static_text(node.right)
        if left is not None and right is not None:
            return left + right
    return None


def _strings(tree: ast.Module) -> Iterator[tuple[ast.AST, str]]:
    """Every string the source spells out: each literal, and each ``+`` of literals."""
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant | ast.BinOp):
            text = _static_text(node)
            if text is not None:
                yield node, text


def _imported_by_name(node: ast.AST) -> str | None:
    """The module a relative ``import_module(".x", "pkg")`` names, resolved; else ``None``."""
    if not (isinstance(node, ast.Call) and _dotted(node.func) in _IMPORTERS and node.args):
        return None
    name = _static_text(node.args[0])
    keywords = {keyword.arg: keyword.value for keyword in node.keywords}
    package = _static_text(node.args[1] if len(node.args) > 1 else keywords.get("package"))
    if name is None or not name.startswith(".") or package is None:
        return None
    try:
        return importlib.util.resolve_name(name, package)
    except (ImportError, ValueError):
        return None


def _internal_namespace(file: _File, node: ast.AST) -> bool:
    """Whether *node* reaches ``_internal`` on a reference into the framework."""
    if isinstance(node, ast.Attribute) and node.attr == "_internal":
        return file.refers(node.value)
    if isinstance(node, ast.Call) and _dotted(node.func) == "getattr" and len(node.args) > 1:
        return _static_text(node.args[1]) == "_internal" and file.refers(node.args[0])
    if isinstance(node, ast.Subscript) and _static_text(node.slice) == "_internal":
        return file.namespace(node.value)
    return False


def _reached_by_name(tree: ast.Module) -> Iterator[tuple[int, str]]:
    """What a module reaches of the internal namespace or a control other than by importing it.

    A name spelled as a string (``getattr(kernel, "bind_request_reader")``, ``vars(m)[...]``,
    ``import_module("terp.core._internal.row_reader")``, ``sys.modules[...]``), and the
    internal namespace reached as an attribute of the framework (``terp.core._internal``).
    A name computed at run time is beyond what the source shows; ``RESIDUALS.json`` says so.
    """
    for node, text in _strings(tree):
        if text in KERNEL_ONLY_CONTROLS:
            yield (
                node.lineno,
                f"names {text!r}, a kernel-only control of the owner read filter (ADR 0237), "
                f"as a string; {_CONTROL_REMEDY}",
            )
        elif _is_internal(text):
            yield node.lineno, f"names the internal module {text!r} as a string; {_PUBLIC_REMEDY}"
    file = _File(tree)
    for node in ast.walk(tree):
        resolved = _imported_by_name(node)
        if resolved is not None and _is_internal(resolved):
            yield node.lineno, f"imports {resolved!r} by a relative name; {_PUBLIC_REMEDY}"
        elif _internal_namespace(file, node):
            yield (
                node.lineno,
                f"reaches the framework's internal namespace (terp.core._internal) as an "
                f"attribute; {_PUBLIC_REMEDY}",
            )


def check_no_internal_imports(
    app_root: str | pathlib.Path, *, package: str = "app"
) -> list[ArchViolation]:
    """Modules may import only the public ``terp.core`` surface, never ``_internal``.

    Nor a kernel-only control re-exported by a module that imported it: such a name is
    refused wherever it is imported from, read as an attribute, or spelled as a string. And
    the internal namespace is refused however the source names it: imported, imported by a
    string, or read as an attribute of the framework. The two spelled forms are not asked of
    the kernel and of this checker, which define the names (``_NAME_OWNERS``).
    """
    root = pathlib.Path(app_root)
    violations: list[ArchViolation] = []
    for path in iter_python_files(root):
        tree = parse(path)
        rel = _rel(path, root)
        for module, line in iter_imports(tree):
            if _is_internal(module):
                violations.append(
                    ArchViolation(
                        "no_internal_imports", rel, line, f"imports {module!r}; {_PUBLIC_REMEDY}"
                    )
                )
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and not _is_internal(node.module or ""):
                reached = [alias.name for alias in node.names if alias.name in KERNEL_ONLY_CONTROLS]
            elif isinstance(node, ast.Attribute) and node.attr in KERNEL_ONLY_CONTROLS:
                reached = [node.attr]
            else:
                continue
            for name in reached:
                violations.append(
                    ArchViolation(
                        "no_internal_imports",
                        rel,
                        node.lineno,
                        f"reaches {name!r}, a kernel-only control of the owner read filter "
                        f"(ADR 0237), through a module that imported it; {_CONTROL_REMEDY}",
                    )
                )
        if package not in _NAME_OWNERS:
            violations.extend(
                ArchViolation("no_internal_imports", rel, line, message)
                for line, message in _reached_by_name(tree)
            )
    return violations


# The ORM ``Session`` ships in both SQLAlchemy and SQLModel; Terp standardises on
# the SQLModel one (it is what ``SessionDep`` hands out, what ``BaseService`` and the
# write guard wrap, and what migrations import). Importing the bare SQLAlchemy
# ``Session`` is the subtle drift that splits the codebase across two session types.
def _is_sqlalchemy_module(module: str) -> bool:
    """True for ``sqlalchemy`` and any submodule (``sqlalchemy.orm``, ``.orm.session``)."""
    return module == "sqlalchemy" or module.startswith("sqlalchemy.")


def check_session_imported_from_sqlmodel(
    app_root: str | pathlib.Path, *, package: str = "app"
) -> list[ArchViolation]:
    """The ORM ``Session`` is imported from ``sqlmodel``, never from ``sqlalchemy``.

    SQLModel re-exports SQLAlchemy's ``Session``, and the framework standardises on
    that one everywhere — ``SessionDep``, ``BaseService``, the write guard, and the
    migrations all speak ``sqlmodel.Session``. Importing ``Session`` from
    ``sqlalchemy`` / ``sqlalchemy.orm`` quietly forks the app onto a second session
    type, so the rule names the one canonical import. (Constructing a session is
    separately banned by ``no_raw_session_construction`` — this only fixes the spelling.)
    """
    root = pathlib.Path(app_root)
    violations: list[ArchViolation] = []
    for path in iter_python_files(root):
        tree = parse(path)
        rel = _rel(path, root)
        for node in ast.walk(tree):
            if (
                isinstance(node, ast.ImportFrom)
                and node.level == 0
                and node.module is not None
                and _is_sqlalchemy_module(node.module)
                and any(alias.name == "Session" for alias in node.names)
            ):
                violations.append(
                    ArchViolation(
                        "session_imported_from_sqlmodel",
                        rel,
                        node.lineno,
                        f"imports Session from {node.module!r}; import it from sqlmodel so "
                        "the app uses the one canonical session type (SessionDep / BaseService)",
                    )
                )
    return violations


def check_no_cross_module_imports(
    app_root: str | pathlib.Path, *, package: str = "app"
) -> list[ArchViolation]:
    """A module imports a sibling only across an edge it declared (ADR 0087).

    Modules are independent by default. When a real dependency exists, the
    importing module names the sibling in its own
    ``ModuleSpec(requires=("connections",))`` — one line in the manifest a reader
    already consults — and the import is then allowed. What is refused is the
    *undeclared* edge: coupling that exists in the import graph but appears
    nowhere a reader would look.

    Both absolute (``from app.modules.tasks...``) and relative
    (``from ..tasks...``) sibling imports are caught — a relative import is
    resolved to its absolute module first, so renaming the import style does not
    re-couple two leaf modules. Two sibling rules complete the contract:
    ``cross_module_imports_use_public_surface`` bounds what an edge grants, and
    ``module_dependency_graph_is_acyclic`` keeps the declared edges one-way.
    """
    root = pathlib.Path(app_root)
    prefix = f"{package}.modules."
    violations: list[ArchViolation] = []
    graph = declared_dependency_graph(root, package=package)
    for path in iter_python_files(root):
        own = _module_under(path, package)
        if own is None:
            continue
        allowed = graph.get(own, frozenset())
        tree = parse(path)
        rel = _rel(path, root)
        importing_parts = _module_parts(path, root)
        for module, line in _imported_modules(tree, importing_parts):
            if module.startswith(prefix):
                target = module[len(prefix):].split(".")[0]
                if target != own and target not in allowed:
                    violations.append(
                        ArchViolation(
                            "no_cross_module_imports",
                            rel,
                            line,
                            f"module {own!r} imports sibling module {target!r} without "
                            f"declaring it; add {target!r} to {own}'s "
                            "ModuleSpec(requires=...) to make the dependency visible, or "
                            "drop the import",
                        )
                    )
    return violations


# Background-execution engines / brokers / schedulers an app module must not reach for
# directly: a queue / broker / cron-runner belongs **behind the jobs seam**
# (``terp.core.jobs``) inside an opt-in adapter capability, never inline in domain code —
# so an engine choice (Celery / Azure Service Bus / Redis / APScheduler) stays a
# composition-root decision and background work flows through the audited, context-binding
# kernel runner. There is no legitimate non-background use of these in app code, so any
# import is flagged (a justified adapter reaches them under a budgeted ``# arch-allow-*``).
_BACKGROUND_ENGINE_MODULES = frozenset({"celery", "redis", "apscheduler"})
# Dotted broker module(s) banned by exact prefix — ``azure`` ships many unrelated SDKs,
# so only the Service Bus broker is the background runtime, not all of ``azure``.
_BACKGROUND_ENGINE_DOTTED = ("azure.servicebus",)

# httpx2 is httpx continued under a new name, API for API -- starlette imports it as
# `import httpx2 as httpx` -- so leaving it out would make the same client a way around this.
_RAW_OUTBOUND_HTTP_ROOTS = frozenset(
    {"httpx", "httpx2", "requests", "urllib3", "aiohttp", "socket"}
)
_RAW_OUTBOUND_HTTP_DOTTED = ("urllib.request", "http.client")
# The standard library's mail client reaches the network the same way and leaves the same
# choices at the call site -- whether the session is encrypted, whether the certificate is
# checked, how long a dead server may hold the caller -- so it is the same egress. It is
# listed only because a sanctioned path exists for it (terp.capabilities.mail); a protocol
# client with no capability to send the author to would be a refusal with no way through.
_RAW_OUTBOUND_MAIL_ROOTS = frozenset({"smtplib"})


def _is_raw_outbound_http_module(module: str) -> bool:
    """True for network clients that must live behind a declared egress capability."""
    if module in _RAW_OUTBOUND_HTTP_ROOTS or module in _RAW_OUTBOUND_MAIL_ROOTS:
        return True
    if any(module == dotted or module.startswith(f"{dotted}.") for dotted in _RAW_OUTBOUND_HTTP_DOTTED):
        return True
    return any(module.startswith(f"{root}.") for root in _RAW_OUTBOUND_HTTP_ROOTS)


def _raw_outbound_remedy(module: str) -> str:
    """The capability a refused network import is sent to: mail, or HTTP egress."""
    if module in _RAW_OUTBOUND_MAIL_ROOTS:
        return (
            f"imports {module!r}; outbound mail goes through the mail capability — "
            "declare the relay once with terp.capabilities.mail.configure_mail(...) and "
            "send with send_mail(session, MailMessage(...)), which requires an encrypted, "
            "certificate-verified session and delivers through the jobs seam"
        )
    return (
        f"imports {module!r}; outbound HTTP goes through the egress "
        "capability — declare an EgressPolicy (allowed hosts, timeout) "
        "and call it through terp.capabilities.egress.EgressClient, "
        "which allowlists the host, checks every resolved address "
        "against the SSRF denylist and pins the connection to it"
    )


# The stdlib concurrency modules are background *execution* when used to spawn a
# thread / process, but also ship pure **synchronization primitives** that are a
# correctness tool (a lock guarding an invariant), not background work. So an explicit
# ``from threading import RLock`` is allowed, while a bare ``import threading`` (which can
# then reach ``Thread``) or importing an execution name (``Thread`` / ``Process`` / a
# pool) is flagged — ad-hoc background work must go through the jobs seam.
_CONCURRENCY_MODULES = frozenset({"threading", "multiprocessing"})
_SYNC_PRIMITIVES = frozenset(
    {"Lock", "RLock", "Event", "Condition", "Semaphore", "BoundedSemaphore", "Barrier", "local"}
)


def _is_background_engine_module(module: str) -> bool:
    """True for a banned broker / scheduler engine module (or a submodule of one)."""
    if module in _BACKGROUND_ENGINE_MODULES:
        return True
    if any(module == dotted or module.startswith(f"{dotted}.") for dotted in _BACKGROUND_ENGINE_DOTTED):
        return True
    return any(module.startswith(f"{engine}.") for engine in _BACKGROUND_ENGINE_MODULES)


def check_no_raw_outbound_http(
    app_root: str | pathlib.Path, *, package: str = "app"
) -> list[ArchViolation]:
    """App code does not import raw HTTP clients; outbound calls use a capability.

    Direct ``httpx`` / ``httpx2`` / ``requests`` / ``urllib.request`` / ``urllib3`` /
    ``aiohttp`` imports — and the lower-level ``socket`` / ``http.client`` escape routes to the
    same network — make SSRF protection, allowlists, egress auditing, and timeout
    policy a per-call-site choice. Outbound traffic belongs behind a declared
    capability that centralizes those controls, and that capability is
    ``terp.capabilities.egress``: the allowlist, the SSRF denylist, the timeout and the
    egress record are all properties of its :class:`~terp.capabilities.egress.EgressPolicy`,
    so a call site cannot decide any of them.

    ``smtplib`` is the same egress by a different protocol, and is refused for the same
    reason: encryption, certificate verification and the timeout become per-call-site
    choices. Mail goes through ``terp.capabilities.mail``, where the relay is declared
    once and a feature calls ``send_mail``.

    Scope is the **whole scanned root**, not ``modules/`` (ADR 0136), and that is the
    change that gave this rule its reach: the raw client an app reaches for lives in a
    worker, a publisher script or a composition root far more often than in a module's
    service, and none of those were ever looked at. ``tests/`` and ``migrations/`` are
    scanned too — they are importable Python, so they are application surface as well.
    """
    root = pathlib.Path(app_root)
    violations: list[ArchViolation] = []
    for path in iter_python_files(root, skip_dirs=_SECURITY_SKIP_DIRS):
        tree = parse(path)
        rel = _rel(path, root)
        importing_parts = _module_parts(path, root)
        reported_lines: set[int] = set()
        for module, line in _imported_modules(tree, importing_parts):
            if line not in reported_lines and _is_raw_outbound_http_module(module):
                reported_lines.add(line)
                violations.append(
                    ArchViolation(
                        "no_raw_outbound_http",
                        rel,
                        line,
                        _raw_outbound_remedy(module),
                    )
                )
    return violations



def check_no_adhoc_background_runtime(
    app_root: str | pathlib.Path, *, package: str = "app"
) -> list[ArchViolation]:
    """App modules don't import a background engine / runtime directly — only adapter caps do.

    Background work (a scheduled sync, an export, a webhook) goes through the typed
    :func:`terp.core.enqueue` chokepoint and the context-binding kernel runner, so the
    engine that actually runs it — Celery, Azure Service Bus, Redis, APScheduler — stays a
    composition-root choice wired into an **opt-in adapter capability**, never an import
    baked into domain code. This rule forbids importing those broker / scheduler engines
    (and a raw ``threading`` / ``multiprocessing`` *execution* construct — ``Thread`` /
    ``Process`` / a pool, or a bare ``import threading`` that can reach one) anywhere in an
    app module; an explicit synchronization primitive (``from threading import RLock``) is a
    correctness tool, not background execution, and stays allowed. Its runtime half is the
    jobs seam itself: every job runs through :func:`terp.core.enqueue` and the active
    :class:`~terp.core.JobQueue`, so an adapter swap never touches a call site. An adapter
    capability legitimately imports its engine under a budgeted ``# arch-allow-*`` marker.
    """
    root = pathlib.Path(app_root)
    violations: list[ArchViolation] = []
    for path in iter_python_files(root):
        tree = parse(path)
        rel = _rel(path, root)
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    name = alias.name
                    if _is_background_engine_module(name):
                        violations.append(
                            ArchViolation(
                                "no_adhoc_background_runtime",
                                rel,
                                node.lineno,
                                f"imports {name!r}; a background/broker engine belongs behind "
                                "the terp.core jobs seam in an opt-in adapter capability, not "
                                "in app code",
                            )
                        )
                    elif name.split(".")[0] in _CONCURRENCY_MODULES:
                        violations.append(
                            ArchViolation(
                                "no_adhoc_background_runtime",
                                rel,
                                node.lineno,
                                f"imports {name!r}; run background work through the terp.core "
                                "jobs seam (enqueue), not an ad-hoc thread/process — import a "
                                "sync primitive by name (from threading import RLock) if you "
                                "only need a lock",
                            )
                        )
            elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                module = node.module
                if _is_background_engine_module(module):
                    violations.append(
                        ArchViolation(
                            "no_adhoc_background_runtime",
                            rel,
                            node.lineno,
                            f"imports from {module!r}; a background/broker engine belongs behind "
                            "the terp.core jobs seam in an opt-in adapter capability, not in app "
                            "code",
                        )
                    )
                elif module.split(".")[0] in _CONCURRENCY_MODULES:
                    # Allowed only when the import is exactly threading / multiprocessing AND
                    # every name pulled in is a synchronization primitive — anything else can
                    # spawn background execution, which must go through the jobs seam.
                    if module in _CONCURRENCY_MODULES and all(
                        alias.name in _SYNC_PRIMITIVES for alias in node.names
                    ):
                        continue
                    violations.append(
                        ArchViolation(
                            "no_adhoc_background_runtime",
                            rel,
                            node.lineno,
                            f"imports from {module!r}; run background work through the terp.core "
                            "jobs seam (enqueue), not an ad-hoc thread/process — only a sync "
                            "primitive (Lock/RLock/Event/…) may be imported from a concurrency "
                            "module",
                        )
                    )
    return violations
