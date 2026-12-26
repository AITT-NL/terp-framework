"""What a module says about roles inside it: whether an administrator may assign them (ADR 0121)."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class ModuleAccess:
    """Whether a module takes part in per-module role assignment, and what it is called.

    Secure by default through absence: a ``ModuleSpec`` with no ``access`` declaration does
    not take part, which is today's behaviour — global rank only (ADR 0121). Opting in is a
    deliberate, greppable line, and a capability that never considered the question is safe
    by omission rather than dangerous by omission.

    ``label`` exists because the pane renders it to an administrator who cannot read the
    source, the same reason ADR 0102 gives every route a sentence. A module that opts in
    **must** carry one: not a coverage-gated requirement like a permission's label, but a
    constructor invariant, because the field is new and has no existing call sites to break —
    a module cannot ask to appear in an editor and decline to say what it is called.

    There is no ``summary``. One was declared, projected into the API and typed into the
    generated client, and rendered by nobody — a field whose only consumers were its own
    serialisation. "Name the consumer or drop it" applies to a field the pane *might* want as
    much as to one nothing could ever want, so it comes back with the screen that shows it.

    ``platform_only`` is the refusal. Per-module ``admin`` in the wrong module is a way
    around the ladder rather than a use of it: admin in ``users`` provisions users, and
    admin in ``access`` grants anything to anyone. The four capabilities that administer the
    platform's own authority declare it, with a reason, in the shape ``Policy.public``
    already uses for its own justified exception.

    It is enforced at the **decision point**, not only at the writer, and the difference was a
    real defect for two commits. ``validate_assignment`` refuses to create a row naming a
    refusing module, and that was briefly the whole enforcement — while the guard read whatever
    was in the table, so any other write path turned a refused declaration into admin in
    ``users`` or ``access``. ``create_app`` now hands a module-rank resolver only to a module
    that declared itself assignable, so a row for any other module is never read at all: the
    declaration gates rather than advises, and a row every view calls stale genuinely does
    nothing.

    This docstring said "not yet an enforced gate" while that was true and kept saying it after
    assignment shipped. Recorded because the rule here is that a false claim in a docstring is a
    defect in its own right, and this one described the exact gap it was sitting on.
    """

    label: str = ""
    assignable: bool = False
    platform_reason: str | None = None

    def __post_init__(self) -> None:
        if self.platform_reason is not None:
            if not self.platform_reason.strip():
                raise ValueError(
                    "ModuleAccess.platform_only(reason=...) requires a non-empty "
                    "justification (fix recipe: terp guide permissions)"
                )
            if self.assignable:
                raise ValueError(
                    "ModuleAccess cannot be both assignable and platform_only — a module "
                    "that administers the platform's own authority is never a per-module "
                    "role (fix recipe: terp guide permissions)"
                )
        if self.assignable and not self.label.strip():
            raise ValueError(
                "an assignable ModuleAccess requires a label: the permission editor renders "
                "it to someone who cannot read the source, so a module cannot ask to appear "
                "there and decline to say what it is called "
                "(fix recipe: terp guide permissions)"
            )

    @classmethod
    def platform_only(cls, *, reason: str) -> ModuleAccess:
        """Refuse per-module assignment, with a mandatory, greppable justification."""
        return cls(platform_reason=reason)

    @property
    def is_platform_only(self) -> bool:
        return self.platform_reason is not None


__all__ = ["ModuleAccess"]
