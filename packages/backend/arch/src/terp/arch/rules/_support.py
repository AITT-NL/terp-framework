# arch-allow-no-oversized-python-files: the shared substrate every rule module imports -- violation type, path helpers, the marker and suppression machinery. Splitting it would put the escape-hatch contract in two places
"""Shared machinery for the ``terp.arch`` rule modules.

The :class:`ArchViolation` value type, the scan constants, the small AST/path
helpers, and the ``# arch-allow-*`` escape-hatch marker machinery — everything the
individual rule modules in this package build on. Rule functions live in the
themed sibling modules (``imports`` / ``authz`` / ``http`` / ``persistence`` /
``events`` / ``traits`` / ``budget``); this module holds no rules itself.
"""

from __future__ import annotations

import ast
import io
import pathlib
import re
import tokenize
from collections.abc import Iterable
from dataclasses import dataclass

from terp.arch._ast import _SECURITY_SKIP_DIRS, base_name, iter_python_files, parse

_HTTP_METHODS = frozenset({"get", "post", "put", "patch", "delete"})
_SESSION_CONSTRUCTORS = frozenset({"Session", "create_engine", "sessionmaker"})
_POLICY_AUTHZ_KEYWORDS = frozenset({"read", "write", "read_role", "write_role"})

# The body-mutating HTTP verbs: a route on one of these is a write surface, so its
# module ``Policy`` must require a write tier above the read floor (VIEWER).
_MUTATING_HTTP_METHODS = frozenset({"post", "put", "patch", "delete"})


# The decorator attributes yielded as route registrations: the body verbs, `api_route`,
# the two safe verbs `head` / `options`, and `websocket`. Each consuming rule filters
# further to the forms it governs, so the *shapes* are found once here while the
# *policy* stays in the rule. `head` / `options` were dropped once already (they had no
# reader before `safe_methods_are_read_only` migrated onto this helper) and are back now
# that it does: a handler reachable only through `@router.head` / `@router.options` is
# exactly the safe-method surface that rule exists to police, and its pre-migration walk
# read those two decorators directly rather than through this constant. `websocket` was
# missing outright until `routes_declare_operation` needed it: that rule has no narrower
# verb filter the way the HTTP-only rules do, so a `@router.websocket(...)` handler with
# no `@operation(...)` was invisible to it even under strict coverage -- caught only by
# the runtime boot check, never by this build-time gate. Every existing HTTP-only
# consumer already narrows `route.verb` down to `_HTTP_METHODS` (or a subset) itself, so
# adding `websocket` here is transparent to them: a websocket registration now reaches
# their filter and is discarded there, same as it always was for `head` / `options`.
_ROUTE_DECORATOR_ATTRS = _HTTP_METHODS | frozenset({"api_route", "head", "options", "websocket"})


@dataclass(frozen=True)
class RouteRegistration:
    """One place a module registers an HTTP route, in either form the platform allows.

    A module may declare a route with a decorator (``@router.get("/x")``) or
    imperatively (``router.add_api_route("/x", handler, ...)``), and a rule that
    checks only the first is silently blind to half the surface. Every route rule
    therefore had to walk the tree for both shapes itself, and that walk was written
    out five times in ``http.py`` alone plus once in ``authz.py``, and those copies do
    not all match: ``list_routes_paginate`` governs ``@router.api_route(...)`` and
    ``routes_declare_response_model`` does not. Nothing in the Standard entry for
    either rule records that as a decision, and it costs nothing at runtime — both
    rules pair with a fail-closed boot check that walks every composed route,
    imperative and nested-router forms included — so the difference is a gap in the
    *early warning* rather than in the guarantee.

    ``verb`` is the decorator's attribute (``get`` / ``api_route`` / …) and is
    ``None`` for the imperative form, so a rule still decides for itself which forms
    it governs.
    """

    lineno: int
    keywords: tuple[ast.keyword, ...]
    handler: ast.FunctionDef | ast.AsyncFunctionDef | None
    verb: str | None
    path: str | None
    #: For the imperative form, the name of the endpoint passed as the second
    #: argument — the only link back to the handler's signature. ``None`` for a
    #: decorator (where ``handler`` is already the function) or a computed endpoint.
    endpoint_name: str | None = None

    @property
    def imperative(self) -> bool:
        """Whether this route was registered through ``add_api_route``."""
        return self.verb is None

    @property
    def label(self) -> str:
        """What a violation message should call this route.

        The handler's name where there is one, because that is what the author will
        search for; otherwise the literal path, and ``<route>`` when even that is
        computed — the same fallback the hand-written walks used.
        """
        if self.handler is not None:
            return self.handler.name
        return self.path if self.path is not None else "<route>"


def _first_literal_path(args: list[ast.expr]) -> str | None:
    """The route's path when it is a literal, else ``None`` (a computed path)."""
    if args and isinstance(args[0], ast.Constant) and isinstance(args[0].value, str):
        return args[0].value
    return None


def iter_route_registrations(tree: ast.AST) -> Iterable[RouteRegistration]:
    """Yield every HTTP route *tree* registers, in either form.

    Order is ``ast.walk`` order, which is what the hand-written walks produced, so a
    rule's findings keep the sequence they had.
    """
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
            for decorator in node.decorator_list:
                if not isinstance(decorator, ast.Call):
                    continue
                if not isinstance(decorator.func, ast.Attribute):
                    continue
                if decorator.func.attr not in _ROUTE_DECORATOR_ATTRS:
                    continue
                yield RouteRegistration(
                    lineno=decorator.lineno,
                    keywords=tuple(decorator.keywords),
                    handler=node,
                    verb=decorator.func.attr,
                    path=_first_literal_path(decorator.args),
                )
        elif (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == "add_api_route"
        ):
            endpoint = node.args[1] if len(node.args) >= 2 else None
            yield RouteRegistration(
                lineno=node.lineno,
                keywords=tuple(node.keywords),
                handler=None,
                verb=None,
                path=_first_literal_path(node.args),
                endpoint_name=endpoint.id if isinstance(endpoint, ast.Name) else None,
            )


# Raw session-write verbs and the conventional session variable names a module
# would call them on. ``mutations_emit_audit`` flags ``session.commit()`` and
# friends so every persistence goes through the audited ``BaseService`` chokepoint.
# The verb set covers the ORM unit-of-work writers *and* the bulk/flush helpers; a
# write smuggled through ``execute`` / ``exec`` with a DML statement is detected
# separately (see ``_SESSION_EXECUTORS`` / ``_DML_CHAIN_ROOTS``).
_SESSION_MUTATORS = frozenset(
    {
        "add",
        "add_all",
        "delete",
        "merge",
        "commit",
        "flush",
        "bulk_save_objects",
        "bulk_insert_mappings",
        "bulk_update_mappings",
    }
)
_SESSION_VAR_NAMES = frozenset({"session", "db", "sess", "db_session"})

# The annotations that make a parameter a session handle, so a write on it is
# flagged regardless of the variable's *name* (``def f(s: SessionDep): s.add(...)``
# no longer evades the rule just by renaming the variable).
_SESSION_TYPES = frozenset({"Session", "SessionDep", "WriteSessionDep"})

# ``session.execute(...)`` / ``session.exec(...)`` are reads when handed a
# ``select(...)`` but writes when handed a DML statement; flag only the latter.
_SESSION_EXECUTORS = frozenset({"execute", "exec"})
_DML_CHAIN_ROOTS = frozenset({"insert", "update", "delete", "text"})

# Framework-managed row-scope columns: a module must never filter, set, or compare
# these by hand. ``BaseService.base_query`` applies the soft-delete predicate and
# the tenancy scoped service applies the tenant predicate, centrally.
_MANAGED_SCOPE_COLUMNS = frozenset({"deleted_at", "tenant_id"})

# Framework-managed actor-stamp columns: a module must never set these by hand.
# ``BaseService._save`` fills them from the request actor (ADR 0012) — a hand-set
# value would forge or clobber provenance.
_MANAGED_ACTOR_COLUMNS = frozenset({"created_by_id", "modified_by_id"})

# Framework-managed ownership column: a module must never filter, set, or compare
# this by hand. ``BaseService`` stamps ``owner_id`` from the request actor on create
# and authorizes every update/delete of an owned row centrally (ADR 0029) — a
# hand-rolled ``entity.owner_id == principal.id`` check is the easy-to-get-wrong
# pattern the object-authz seam replaces (and it is distinct from the actor columns,
# so it carries its own rule).
_MANAGED_OWNERSHIP_COLUMNS = frozenset({"owner_id"})

# Hand-rolled lease columns: the shape a module reaches for when it needs "this row is
# being worked on by someone, until some time". Declaring them on its own table is the
# thing the lease seam replaces (ADR 0095), and the reason it is refused rather than
# merely discouraged is that a hand-rolled lease has no *fence*: expiry alone lets a
# paused worker wake up and write over the successor that took its work. Matched on the
# persisted column name, so a read DTO exposing a lease field is unaffected.
_HANDROLLED_LEASE_COLUMNS = frozenset(
    {
        "locked_by",
        "locked_until",
        "locked_at",
        "leased_by",
        "leased_until",
        "lease_expires_at",
        "lease_expiry",
        "heartbeat_at",
        "last_heartbeat_at",
        "claim_expires_at",
    }
)

# Framework-managed columns a client ``*Create`` / ``*Update`` input schema must
# never declare: the primary key, the audit timestamps, the optimistic-concurrency
# ``version``, plus the scope/actor/owner columns the framework fills centrally.
# Because ``BaseService.create`` / ``update`` copy a schema's fields onto the model,
# exposing any of these would re-open an over-posting (mass-assignment) hole — the
# runtime ``BaseService`` strips the same set, the two halves of one control.
_MANAGED_INPUT_COLUMNS = (
    frozenset({"id", "created_at", "updated_at", "version"})
    | _MANAGED_SCOPE_COLUMNS
    | _MANAGED_ACTOR_COLUMNS
    | _MANAGED_OWNERSHIP_COLUMNS
    | frozenset({"token_version"})
)

# A read / response DTO must never carry a credential-shaped field -- serializing one
# leaks a secret out of the API boundary. Matched as an underscore-delimited word so a
# benign name (``sort_key`` / ``version``) is never caught, while every common spelling
# is: ``password`` / ``passwd`` / ``pwd`` / ``passphrase`` / ``hashed_password`` /
# ``*_password``, anything with a ``secret`` component (``secret`` / ``secret_key`` /
# ``client_secret`` / ``mfa_secret``), an ``api_key`` / ``private_key``, a ``salt``, or a
# ``credential`` / ``credentials``. A bearer ``token`` is matched only as a *trailing*
# word (``token`` / ``access_token`` / ``refresh_token``) so the benign metadata
# ``token_type`` (e.g. "bearer") / ``token_version`` (the revocation epoch) is not caught.
# ``version`` / ``token_version`` are integer counters, not secrets, and are excluded.
_SENSITIVE_FIELD_RE = re.compile(
    r"(?:^|_)(?:password|passwd|pwd|passphrase|secret|salt|api_key|apikey"
    r"|private_key|privatekey|credentials?)(?:$|_)"
    r"|(?:^|_)token$"
)
_SENSITIVE_FIELD_EXCLUSIONS = frozenset({"token_version", "version"})


def _is_sensitive_field_name(name: str) -> bool:
    """True for a credential-shaped field name a response DTO must not expose."""
    lowered = name.lower()
    return lowered not in _SENSITIVE_FIELD_EXCLUSIONS and bool(
        _SENSITIVE_FIELD_RE.search(lowered)
    )


# Escape-hatch opt-out markers: ``# arch-allow-<rule>: <justification>``. A marker
# suppresses exactly the rule it names, on the line it annotates (or the line
# immediately below — the spec's \"on or immediately above\" contract), and only when
# a non-empty justification follows the colon (an unjustified opt-out fails closed).
# Markers are read from real COMMENT tokens only — marker-shaped text inside a
# string literal neither suppresses nor counts (no smuggled opt-outs).
# The bare-token form is used to *count* markers for the budget ratchet (design §8).
_ALLOW_TOKEN_RE = re.compile(r"arch-allow-[a-z0-9]+(?:-[a-z0-9]+)*")
_ALLOW_MARKER_RE = re.compile(
    r"#\s*(?P<token>arch-allow-[a-z0-9]+(?:-[a-z0-9]+)*)\s*(?::\s*(?P<why>\S[^\n]*)?)?"
)


def _file_comments(text: str) -> list[tuple[int, str]]:
    """``(line, comment_text)`` for every real comment token in *text*.

    Tokenizes rather than line-scans so marker-shaped text inside a string or
    docstring is never mistaken for a comment. A file that cannot be tokenized
    yields no comments — fail closed: its markers are neither honoured nor
    counted (the file will fail the AST-based rules anyway).
    """
    comments: list[tuple[int, str]] = []
    try:
        for token in tokenize.generate_tokens(io.StringIO(text).readline):
            if token.type == tokenize.COMMENT:
                comments.append((token.start[0], token.string))
    except (tokenize.TokenError, IndentationError, SyntaxError):
        return []
    return comments


@dataclass(frozen=True)
class ArchViolation:
    """A single architecture-rule breach, with a precise, fixable message."""

    rule: str
    path: str
    line: int
    message: str
    waivable: bool = True  # False: no marker excuses it, though its rule has one for others

    def __str__(self) -> str:
        return f"{self.path}:{self.line}: [{self.rule}] {self.message}"


# --------------------------------------------------------------------------- #
# internal helpers
# --------------------------------------------------------------------------- #
def _class_names_reaching(root: pathlib.Path, trait: str) -> frozenset[str]:
    """*trait* and the class names that compose it directly or transitively (tree-wide).

    A trait is commonly factored into an app-owned base (``class AppTable(BaseTable,
    SoftDeleteMixin)`` — the pattern ADR 0011 recommends), so a table inheriting *that*
    base composes the trait too even though it is absent from its own bases. This walks
    the whole tree once, records each class's base names, and computes the closure from
    *trait*, so a rule sees the inherited case as well as the direct one. The one walk
    every rule asking "does this class reach a trait" shares (soft delete, ownership).
    Name-based, like the sibling rules: a base defined outside the tree is not followed,
    and a name defined twice merges its bases (a class reaches the trait if *any*
    definition does).
    """
    bases_of: dict[str, set[str]] = {}
    for path in iter_python_files(root):
        for node in ast.walk(parse(path)):
            if isinstance(node, ast.ClassDef):
                bases_of.setdefault(node.name, set()).update(
                    base_name(base) for base in node.bases
                )
    tainted: set[str] = {trait}
    changed = True
    while changed:
        changed = False
        for name, bases in bases_of.items():
            if name not in tainted and bases & tainted:
                tainted.add(name)
                changed = True
    return frozenset(tainted)


def _rel(path: pathlib.Path, app_root: pathlib.Path) -> str:
    """Path relative to the app package's parent (keeps the ``app/`` prefix)."""
    try:
        return str(path.relative_to(app_root.parent))
    except ValueError:
        return str(path)


def _module_under(path: pathlib.Path, package: str) -> str | None:
    """Return the ``modules/<name>`` a file belongs to, or ``None``.

    Keyed on the ``modules/`` path segment alone: *package* is accepted so every rule
    shares one call shape, and is deliberately **not** consulted. Two things follow,
    and both have been misread before (ADR 0136).

    A file outside a ``modules/`` tree returns ``None`` — a composition root, a
    sibling package, a capability's own source. That is the right answer for a rule
    about a *module's* shape (one module may not import another; a grantable module
    must be named) and the wrong one for a rule about the code's *safety*, which does
    not stop caring at a directory boundary. Four security rules read this as a
    package filter and so scanned nothing outside the module tree — including, when
    the capability suite scans a capability root, nothing at all, while still
    asserting an empty violation list. Rules of the second kind now iterate the whole
    root and never call this; ``test_arch_harness`` pins each one against a fixture
    placed outside ``modules/`` so the distinction cannot quietly collapse again.
    """
    parts = path.parts
    if "modules" in parts:
        index = parts.index("modules")
        if index + 1 < len(parts):
            return parts[index + 1]
    return None


def _module_parts(path: pathlib.Path, app_root: pathlib.Path) -> list[str]:
    """The dotted-module parts of *path*, rooted at the package dir (keeps the prefix).

    ``app/modules/notes/service.py`` → ``["app", "modules", "notes", "service"]``;
    an ``__init__.py`` resolves to its package (the trailing name is dropped).
    """
    try:
        rel = path.relative_to(app_root.parent)
    except ValueError:
        rel = path
    parts = list(rel.with_suffix("").parts)
    if parts and parts[-1] == "__init__":
        parts = parts[:-1]
    return parts


def _resolve_relative_import(
    importing_parts: list[str], level: int, module: str | None
) -> str:
    """Resolve a relative ``from ... import`` to its absolute dotted module.

    *importing_parts* is the importing file's dotted parts (including its own
    module name). ``level`` 1 is the current package, 2 its parent, etc. — so a
    ``from ..tasks.service import X`` in ``app.modules.notes.service`` resolves to
    ``app.modules.tasks.service``, which the cross-module rule can then inspect.
    """
    base = importing_parts[: -level] if level <= len(importing_parts) else []
    if module:
        base = [*base, *module.split(".")]
    return ".".join(base)


def _imported_modules(
    tree: ast.Module, importing_parts: list[str]
) -> list[tuple[str, int]]:
    """Every imported absolute module in *tree*, with **relative** imports resolved.

    ``import a.b`` yields ``a.b``; ``from a.b import c`` yields ``a.b``; and a
    relative ``from ..sibling import x`` is resolved against *importing_parts* to
    its absolute module — so relative imports can no longer evade the boundary
    rules the way a bare ``iter_imports`` (absolute-only) would let them.
    """
    imported: list[tuple[str, int]] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                imported.append((alias.name, node.lineno))
        elif isinstance(node, ast.ImportFrom):
            if node.level == 0:
                if node.module:
                    imported.append((node.module, node.lineno))
                    for alias in node.names:
                        imported.append((f"{node.module}.{alias.name}", node.lineno))
            else:
                resolved = _resolve_relative_import(importing_parts, node.level, node.module)
                imported.append((resolved, node.lineno))
                for alias in node.names:
                    imported.append((f"{resolved}.{alias.name}", node.lineno))
    return imported


# Sequence containers whose element carries the input-cap obligation: a
# ``list[str]`` / ``tuple[str, ...]`` field is as unbounded as a bare ``str``, so a
# ``max_length`` (which bounds the collection's size) is still required. ``dict`` is
# intentionally excluded -- ``max_length`` is not the right bound for a mapping.
_STR_CONTAINER_TYPES = frozenset(
    {"list", "set", "frozenset", "tuple", "Sequence", "MutableSequence", "Iterable", "Collection"}
)


def _is_str_annotation(annotation: ast.expr | None) -> bool:
    """True for the input-cap-relevant string forms.

    Matches ``str``, ``str | None``, and a sequence container of those
    (``list[str]``, ``tuple[str, ...]``, ``Sequence[str] | None``) -- every shape
    where a client supplies unbounded text a ``max_length`` should cap. A ``dict``
    is deliberately not matched (``max_length`` is the wrong bound for a mapping).
    """
    if isinstance(annotation, ast.Name):
        return annotation.id == "str"
    if isinstance(annotation, ast.BinOp) and isinstance(annotation.op, ast.BitOr):
        return _is_str_annotation(annotation.left) or _is_str_annotation(annotation.right)
    if isinstance(annotation, ast.Subscript) and base_name(annotation.value) in _STR_CONTAINER_TYPES:
        slice_ = annotation.slice
        elements = slice_.elts if isinstance(slice_, ast.Tuple) else [slice_]
        return any(_is_str_annotation(element) for element in elements)
    return False


# Tuple spellings that reach the contract as a positional array. ``typing.Tuple``
# is included: the deprecated alias serializes identically, so allowing it would
# leave the hole open under a different name.
_TUPLE_ANNOTATION_NAMES = frozenset({"tuple", "Tuple"})


def _tuple_annotation_name(annotation: ast.expr) -> str | None:
    """The *fixed-length* tuple spelling *annotation* carries, at any depth.

    Only the fixed-length form is an offence, because only it serialises as a
    positional array (``prefixItems``). A variadic ``tuple[X, ...]`` emits
    byte-identical schema to ``list[X]`` — it is the immutable spelling of a
    homogeneous sequence — and a bare ``tuple`` emits an untyped homogeneous
    array; neither is positional, so neither is flagged. Their *element* types
    are still walked: ``tuple[tuple[str, int], ...]`` hides a positional shape
    inside a compliant one.

    A fixed tuple is contract-visible wherever it sits — wrapped in a container
    (``list[tuple[str, int]]``), behind a union (``tuple[str, str] | None``), or
    as a mapping's value — because the positional shape reaches the generated
    client either way. Returning the spelling (rather than a bool) lets the
    violation message quote what the author actually wrote.
    """
    if isinstance(annotation, ast.BinOp) and isinstance(annotation.op, ast.BitOr):
        return _tuple_annotation_name(annotation.left) or _tuple_annotation_name(
            annotation.right
        )
    if isinstance(annotation, ast.Subscript):
        slice_ = annotation.slice
        elements = slice_.elts if isinstance(slice_, ast.Tuple) else [slice_]
        if (name := base_name(annotation.value)) in _TUPLE_ANNOTATION_NAMES:
            variadic = (
                len(elements) == 2
                and isinstance(elements[-1], ast.Constant)
                and elements[-1].value is Ellipsis
            )
            if not variadic:
                return name
        for element in elements:
            if found := _tuple_annotation_name(element):
                return found
    return None


#: The calls that declare a model field: SQLModel's ``Field``, and ``terp.core.Personal``,
#: which is ``Field`` with the personal-data declaration added and forwards every keyword to
#: it (ADR 0190). A rule that reads a field's keywords reads both, or ``Personal`` would be
#: a way around it.
_FIELD_FACTORIES = frozenset({"Field", "Personal"})


def _has_max_length(value: ast.expr | None) -> bool:
    """True when *value* is a ``Field(..., max_length=...)`` (or ``Personal``) call."""
    if not isinstance(value, ast.Call) or base_name(value.func) not in _FIELD_FACTORIES:
        return False
    return any(keyword.arg == "max_length" for keyword in value.keywords)


def _is_table_model_class(node: ast.ClassDef) -> bool:
    """True when *node* declares an ORM table (``class X(..., table=True)``).

    The single source of truth for "is this a persisted model" across the rules:
    ``table_models_use_base_table`` (every table extends ``BaseTable``) and
    ``response_model_not_table_model`` (a table model must not be serialized out).
    """
    return any(
        keyword.arg == "table"
        and isinstance(keyword.value, ast.Constant)
        and keyword.value.value is True
        for keyword in node.keywords
    )


def _service_model(node: ast.ClassDef) -> str | None:
    """Return the model name a service binds via ``model = <Name>``."""
    for stmt in node.body:
        if isinstance(stmt, ast.Assign):
            for target in stmt.targets:
                if (
                    isinstance(target, ast.Name)
                    and target.id == "model"
                    and isinstance(stmt.value, ast.Name)
                ):
                    return stmt.value.id
    return None


def _annotated_session_params_for_function(node: ast.FunctionDef | ast.AsyncFunctionDef) -> set[str]:
    """Session-typed parameter names for one function scope only."""
    names: set[str] = set()
    params = (
        *node.args.posonlyargs,
        *node.args.args,
        *node.args.kwonlyargs,
    )
    for param in params:
        if param.annotation is not None and base_name(param.annotation) in _SESSION_TYPES:
            names.add(param.arg)
    return names


def _has_http_route_decorator(node: ast.FunctionDef | ast.AsyncFunctionDef) -> bool:
    """True when *node* carries an HTTP route decorator (``@router.get`` / ``.post`` / ...)."""
    for decorator in node.decorator_list:
        target = decorator.func if isinstance(decorator, ast.Call) else decorator
        if isinstance(target, ast.Attribute) and target.attr in _HTTP_METHODS:
            return True
    return False


def _annotation_type_name(annotation: ast.expr | None) -> str | None:
    """The principal class name of a parameter annotation, unwrapping the ordinary
    wrappers so a request-body DTO is recognized in every common form.

    ``LoginRequest`` / ``schemas.LoginRequest`` -> ``"LoginRequest"``;
    ``Annotated[LoginRequest, Body()]`` -> ``"LoginRequest"``; ``LoginRequest |
    None`` / ``Optional[LoginRequest]`` -> ``"LoginRequest"``. A non-DTO annotation
    (``SessionDep``, ``int``) yields a name with no matching ``ClassDef``, which the
    caller harmlessly ignores.
    """
    if annotation is None:
        return None
    if isinstance(annotation, ast.Subscript):
        head = base_name(annotation.value)
        if head in {"Annotated", "Optional"}:
            inner = annotation.slice
            first = inner.elts[0] if isinstance(inner, ast.Tuple) and inner.elts else inner
            return _annotation_type_name(first)
        return head
    if isinstance(annotation, ast.BinOp) and isinstance(annotation.op, ast.BitOr):
        return _annotation_type_name(annotation.left) or _annotation_type_name(annotation.right)
    return base_name(annotation)


def _request_body_model_names(trees: Iterable[ast.AST]) -> set[str]:
    """Names of classes used as an HTTP request body anywhere in the app.

    A class is a request body when it annotates a route handler's parameter
    (``def provision(payload: UserProvision)``, including the ``Annotated[...]`` /
    ``T | None`` / qualified ``module.T`` forms) or is passed to
    ``build_crud_router(create_schema=/update_schema=...)``. Non-body params
    (``session: SessionDep``, ``count: int``) resolve to names with no matching
    ``ClassDef`` and are harmlessly ignored by the caller -- so the set lets the
    input rules treat off-convention input DTOs (``LoginRequest``) as inputs, not
    only the ``*Create`` / ``*Update`` ones.
    """
    names: set[str] = set()
    for tree in trees:
        for node in ast.walk(tree):
            if isinstance(
                node, ast.FunctionDef | ast.AsyncFunctionDef
            ) and _has_http_route_decorator(node):
                params = (*node.args.posonlyargs, *node.args.args, *node.args.kwonlyargs)
                names.update(
                    name
                    for param in params
                    if (name := _annotation_type_name(param.annotation)) is not None
                )
            elif isinstance(node, ast.Call) and base_name(node.func) == "build_crud_router":
                names.update(
                    keyword.value.id
                    for keyword in node.keywords
                    if keyword.arg in {"create_schema", "update_schema"}
                    and isinstance(keyword.value, ast.Name)
                )
    return names


def _response_model_names(trees: Iterable[ast.AST]) -> set[str]:
    """Names of classes serialized out of the boundary via ``response_model=``.

    Covers decorator routes (``@router.get(..., response_model=NoteRead)``),
    imperative ``add_api_route(..., response_model=...)``, and the
    ``build_crud_router(read_schema=...)`` factory. ``Page[NoteRead]`` resolves to
    ``NoteRead`` (``base_name`` unwraps the subscript), so a paginated read DTO is
    recognized. Lets the sensitive-field rule treat *any* outbound DTO as a response,
    even one named off-convention or an input DTO mistakenly reused as a response.
    """
    names: set[str] = set()
    for tree in trees:
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            is_crud_factory = base_name(node.func) == "build_crud_router"
            for keyword in node.keywords:
                if keyword.arg == "response_model" or (is_crud_factory and keyword.arg == "read_schema"):
                    if (name := base_name(keyword.value)) is not None:
                        names.add(name)
    return names


def _is_text_dml(expr: ast.Call) -> bool:
    """True for ``text('INSERT ...')`` / ``text('UPDATE ...')`` / etc."""
    if base_name(expr.func) != "text" or not expr.args:
        return False
    first = expr.args[0]
    if not isinstance(first, ast.Constant) or not isinstance(first.value, str):
        # Dynamic SQL through text(...) is not statically knowable; fail closed.
        return True
    leading = first.value.lstrip().split(None, 1)[0].lower() if first.value.strip() else ""
    return leading in {"insert", "update", "delete", "merge", "replace", "create", "drop", "alter", "truncate"}


def _is_dml_expression(expr: ast.expr) -> bool:
    """Return whether *expr* is a statically recognizable SQL DML statement."""
    current = expr
    while isinstance(current, ast.Call):
        if not isinstance(current.func, ast.Attribute):
            name = base_name(current.func)
            if name == "text":
                return _is_text_dml(current)
            return name in _DML_CHAIN_ROOTS
        current = current.func.value
    return False


def _rule_token(rule: str) -> str:
    """The opt-out marker that suppresses *rule* (``no_x`` → ``arch-allow-no-x``)."""
    return "arch-allow-" + rule.replace("_", "-")


@dataclass(frozen=True)
class _AllowMarker:
    """An ``# arch-allow-*`` comment found on a single source line."""

    token: str
    justified: bool


def _scan_allow_markers(root: pathlib.Path) -> dict[str, dict[int, _AllowMarker]]:
    """Map each app file (rel path) → {line: marker} for every ``arch-allow-*`` comment.

    Only real comment tokens are scanned (see :func:`_file_comments`): a
    marker-shaped string literal is not an opt-out. The scan covers the
    *security* surface (``tests/`` and ``migrations/`` included) — markers must
    be visible wherever a rule can fire, e.g. a destructive-migration opt-out
    inside a revision file.
    """
    markers: dict[str, dict[int, _AllowMarker]] = {}
    for path in iter_python_files(root, skip_dirs=_SECURITY_SKIP_DIRS):
        per_line: dict[int, _AllowMarker] = {}
        for lineno, comment in _file_comments(path.read_text(encoding="utf-8")):
            match = _ALLOW_MARKER_RE.search(comment)
            if match:
                per_line[lineno] = _AllowMarker(match.group("token"), bool(match.group("why")))
        if per_line:
            markers[_rel(path, root)] = per_line
    return markers


def _apply_suppressions(
    violations: list[ArchViolation],
    markers: dict[str, dict[int, _AllowMarker]],
    *,
    unwaivable: frozenset[str] = frozenset(),
) -> list[ArchViolation]:
    """Drop violations suppressed by a justified ``arch-allow-<rule>`` marker.

    The marker sits on the violating line or the line immediately above it (the escape-hatch
    contract's two sanctioned positions). A marker that names the violated rule but carries no
    justification does **not** suppress (fail-closed); it is re-reported under
    ``ungoverned_escape_hatch`` — the catalogued fail-closed governance condition — so the only
    fix is to add a reason, never to silently opt out. A rule in *unwaivable* has no marker at
    all: its violations, and any one not *waivable*, are never suppressed, whatever sits above.
    """
    result: list[ArchViolation] = []
    for violation in violations:
        if violation.rule in unwaivable or not violation.waivable:
            result.append(violation)
            continue
        per_line = markers.get(violation.path, {})
        marker = per_line.get(violation.line) or per_line.get(violation.line - 1)
        if marker is None or marker.token != _rule_token(violation.rule):
            result.append(violation)
            continue
        if marker.justified:
            continue  # explicit, justified, budgeted opt-out
        result.append(
            ArchViolation(
                "ungoverned_escape_hatch",
                violation.path,
                violation.line,
                f"{marker.token!r} suppresses {violation.rule!r} but gives no reason; "
                "add ': <justification>' — an unjustified opt-out does not apply",
            )
        )
    return result
