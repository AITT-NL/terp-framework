"""``terp guide api``: the module author's surface, generated from the installed objects.

An author who cannot recall a signature reads the framework's source, and a session spent
reading the write chokepoint is a session not spent on the module. This page answers the
recall question instead: each name a module file uses, with its call shape and the first
paragraph of its docstring, rendered from the installed ``terp.core`` so it is always the
version the app runs on.
"""

from __future__ import annotations

import enum
import inspect
import re
import textwrap
import typing

# The names, grouped by the module file that uses them. Each one is a ``terp.core`` export,
# or ``<export>.<method>`` for a method an author calls or overrides.
SECTIONS: tuple[tuple[str, tuple[str, ...]], ...] = (
    (
        "Models (models.py)",
        (
            "BaseTable", "OwnedMixin", "SoftDeleteMixin", "ActorStampedMixin", "UtcDateTime",
            "Personal", "Ref", "OnDelete", "RowAccess.owner", "RowAccess.owner_writes",
            "RowAccess.shared",
        ),
    ),
    ("Business rules (models.py)", ("Rules", "Invariant", "Transitions", "LockedFields", "Derived", "col")),
    ("Schemas (schemas.py)", ("BaseSchema", "BaseUpdateSchema", "Instant", "Page")),
    (
        "Service (service.py)",
        (
            "BaseService.create", "BaseService.update", "BaseService.delete",
            "BaseService.get", "BaseService.find", "BaseService.list",
            "BaseService.business_filters", "BaseService._save", "BaseService._remove",
            "BaseService._after_write", "FilterField", "SortField", "current_actor_id",
        ),
    ),
    (
        "Errors (raise them in the service)",
        (
            "NotFoundError", "ConflictError", "StaleDataError", "ValidationFailedError",
            "PermissionDeniedError",
        ),
    ),
    (
        "Routes (router.py)",
        ("SessionDep", "PaginationDep", "OperationDefinition", "operation", "read_only"),
    ),
    (
        "Module and access (module.py, the control plane)",
        (
            "ModuleSpec", "Policy", "Policy.default", "Policy.public", "Permission",
            "Decisions", "Custom", "Roles", "Principal",
        ),
    ),
    ("Composition (app/main.py, tests)", ("create_app",)),
)

_WIDTH = 88
#: Parameters kept for apps that pass them already. The page is for what somebody writes now.
_SUPERSEDED = {"tenant_scoped"}
_ADDRESS = re.compile(r"<(?:function|class) ([\w.]+)(?: at 0x[0-9a-fA-F]+)?>")


class _Text:
    """Text that ``inspect`` prints as itself: an annotation or a default, unquoted."""

    def __init__(self, text: str) -> None:
        self._text = text

    def __repr__(self) -> str:
        return self._text


def _shown(value: object) -> _Text:
    """*value* as a reader writes it: a dependency by its function, no memory address."""
    dependency = getattr(value, "dependency", None)
    text = f"Depends({dependency.__name__})" if callable(dependency) else repr(value)
    return _Text(_ADDRESS.sub(lambda found: found.group(1).rsplit(".", 1)[-1], text))


def _annotation(annotation: object) -> object:
    """An annotation as the source spells it (they are strings under deferred annotations)."""
    if annotation is inspect.Parameter.empty:
        return annotation
    return _Text(annotation) if isinstance(annotation, str) else _shown(annotation)


def _call_shape(obj: object) -> str:
    """The parameters and return type of *obj*, its annotations as the source spells them."""
    signature = inspect.signature(obj)  # type: ignore[arg-type]
    parameters = [
        parameter.replace(
            annotation=_annotation(parameter.annotation),
            default=_Text("...")
            if repr(parameter.default) == "<factory>"
            else _shown(parameter.default)
            if parameter.default is not inspect.Parameter.empty
            else inspect.Parameter.empty,
        )
        for parameter in signature.parameters.values()
        if parameter.name not in _SUPERSEDED
    ]
    returns = signature.return_annotation
    shape = signature.replace(
        parameters=parameters,
        return_annotation=inspect.Signature.empty if isinstance(obj, type) else _annotation(returns),
    )
    return str(shape)


def _heading(name: str, obj: object) -> str:
    """The first line of an entry: how the name is written where it is used."""
    if typing.get_origin(obj) is typing.Annotated:
        base, *metadata = typing.get_args(obj)
        shown = ", ".join(repr(_shown(item)) for item in metadata)
        return f"{name} = Annotated[{base.__name__}, {shown}]"
    if isinstance(obj, type) and issubclass(obj, enum.Enum):
        return f"{name}: " + ", ".join(member.name for member in obj)
    if isinstance(obj, type) and hasattr(obj, "model_fields"):
        fields = ", ".join(obj.model_fields)
        return f"{name}  (fields: {fields})" if fields else name
    heading = f"{name}{_call_shape(obj)}"
    status = getattr(obj, "status_code", None)
    return f"{heading}  -> {status} {obj.code}" if status else heading  # type: ignore[attr-defined]


def summary(obj: object) -> str:
    """The first paragraph of the docstring that explains *obj*, on one line."""
    if typing.get_origin(obj) is typing.Annotated:
        base, *metadata = typing.get_args(obj)
        explained = getattr(metadata[0], "dependency", metadata[0])
        obj = explained if explained.__doc__ else base
    doc = inspect.getdoc(obj) or ""
    return " ".join(doc.split("\n\n")[0].split())


def resolve(dotted: str) -> object:
    """The object *dotted* names on ``terp.core``; an unknown name is an error, never a gap."""
    import terp.core

    head, _, attribute = dotted.partition(".")
    if head not in terp.core.__all__:
        raise LookupError(f"terp guide api names {head!r}, which terp.core does not export")
    obj = getattr(terp.core, head)
    return getattr(obj, attribute) if attribute else obj


def clean_doc(text: str) -> str:
    """Strip RST inline markup (``literals`` and ``:role:`targets```) for plain output."""
    text = re.sub(r":[a-zA-Z]+:`~?(?:[\w.]+\.)?(\w+)`", r"\1", text)
    return text.replace("``", "")


def selected(names: list[str]) -> str:
    """Render only requested entries, resolving names from the guide's own vocabulary."""
    known = {name for _, entries in SECTIONS for name in entries}
    known.update(("AggregateGroup", "Dimension", "Measure", "BaseService.aggregate", "totals_by_id"))
    lines = []
    for name in dict.fromkeys(names):
        if name not in known:
            raise SystemExit(f"Unknown API guide entry {name!r}. Check 'terp guide api' or 'terp guide aggregates'.")
        obj = resolve(name)
        lines.extend((_heading(name, obj), "    " + clean_doc(summary(obj))))
    return "\n".join(lines) + "\n"


def habits() -> list[str]:
    """What the signatures do not show, the schema bases' settings read from the installed ones.

    Local models given the signatures alone stored padded strings, blanked a field on a PATCH
    that omitted it and wrote a filter by hand (framework #415's trials).
    """
    from terp.core import BaseSchema, BaseUpdateSchema

    bases = (BaseSchema, BaseUpdateSchema)
    stripped = [base.__name__ for base in bases if base.model_config.get("str_strip_whitespace")]
    strict = [base.__name__ for base in bases if base.model_config.get("extra") == "forbid"]
    said = []
    if stripped:
        verb = "strips" if len(stripped) == 1 else "strip"
        said.append(f"{' and '.join(stripped)} {verb} outer whitespace from strings.")
    if strict:
        verb = "refuses" if len(strict) == 1 else "refuse"
        said.append(f"{' and '.join(strict)} {verb} unknown fields.")
    said += [
        "A PATCH sets only the fields sent: omission keeps the stored value, and null is a value.",
        'A validator raises ValueError, and mode="before" sees the raw input.',
        'An exact filter: filterable = (FilterField("code", Product.code),) on the service,',
        'then list(..., filters={"code": code}), where None omits it.',
    ]
    body = textwrap.fill(" ".join(said), _WIDTH, initial_indent="    ", subsequent_indent="    ")
    return ["", "What the signatures do not show", body]


def render() -> str:
    """Render the page, its docstrings without their reST markup."""
    lines = [
        "The module author's API, generated from the installed terp.core",
        "",
        "Each name a module file uses: how to call or override it, then the first paragraph",
        "of its docstring. Every name imports from terp.core, at the version this app runs on.",
        "Recipes and reasons are in the topic guides",
        "(terp guide service, business-rules, permissions, testing).",
        "One entry: terp guide api --only FilterField.",
        *habits(),
    ]
    for title, names in SECTIONS:
        lines += ["", title]
        for name in names:
            obj = resolve(name)
            lines.append(textwrap.fill(_heading(name, obj), _WIDTH, subsequent_indent="      "))
            lines.append(textwrap.fill(clean_doc(summary(obj)), _WIDTH, initial_indent="    ",
                                       subsequent_indent="    "))
    return "\n".join(lines) + "\n"
