"""Declare a row's initial status and the moves a service may save."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from types import MappingProxyType

from sqlalchemy.orm import InstanceState, Mapper
from sqlalchemy.orm.attributes import NO_VALUE
from sqlmodel import Session

from terp.core._commit_validation import commit_validation
from terp.core._rule_expressions import plain_text_type
from terp.core._rule_records import rule_record, valid_text, validate_metadata
from terp.core._service_writes import _MANAGED_INPUT_COLUMNS
from terp.core.errors import ConflictError, ErrorDetail, PermissionDeniedError
from terp.core.permissions import Permission
from terp.core._transition_authority import allows_transition
from terp.core.personal import personal_fields


def _state_name(value: object) -> bool:
    return type(value) is str and valid_text(value) and "\x00" not in value


@dataclass(frozen=True)
class Transitions:
    """Accept an initial state and explicit (from, to) moves on one text field.
    Every create and update that sets the field is checked: a new row in another state is
    a 400 validation_failed, an undeclared move a 409 conflict, and a move mapped to a
    Permission a 403 without its role floor and subject grant. None needs only the
    authorization of the enclosing write.
    """

    id: str
    column: str
    initial: str
    moves: Mapping[tuple[str, str], Permission | None]
    says: str
    source: str | None = None

    def __post_init__(self) -> None:
        validate_metadata(self.id, self.says, self.source)
        if not valid_text(self.column) or not _state_name(self.initial):
            raise ValueError(f"{self.id} needs a column and an initial text state")
        if not isinstance(self.moves, Mapping):
            raise TypeError(f"{self.id} needs a mapping of (from, to) moves")
        moves = dict(self.moves)
        for edge, permission in moves.items():
            if (
                not isinstance(edge, tuple)
                or len(edge) != 2
                or not all(map(_state_name, edge))
            ):
                raise ValueError(
                    f"{self.id} needs a pair of text states for every move"
                )
            if permission is not None and not isinstance(permission, Permission):
                raise TypeError(
                    f"{self.id} needs a declared Permission for a move-specific permission"
                )
            if permission is not None and edge[0] == edge[1]:
                raise ValueError(
                    f"{self.id} cannot require a permission for an unchanged state"
                )
        object.__setattr__(self, "moves", MappingProxyType(moves))


@dataclass(frozen=True)
class BoundTransitions:
    rule: Transitions
    table: str
    name: str
    personal: bool

    @classmethod
    def bind(cls, mapper: Mapper, rule: Transitions) -> BoundTransitions:
        column = mapper.columns.get(rule.column)
        if column is None:
            raise ValueError(
                f"{rule.id} names unknown column {rule.column!r} on {mapper.local_table.name}"
            )
        sql_type = plain_text_type(column.type)
        if (
            sql_type is None
            or column.nullable
            or column.primary_key
            or column.foreign_keys
            or column.onupdate is not None
            or column.server_onupdate is not None
            or column.name in _MANAGED_INPUT_COLUMNS
            or rule.column in _MANAGED_INPUT_COLUMNS
        ):
            raise ValueError(
                f"{rule.id} needs a non-nullable, row-owned text column {rule.column}"
            )
        states = {rule.initial}.union(*rule.moves)
        if sql_type.length is not None and any(
            len(state) > sql_type.length for state in states
        ):
            raise ValueError(f"{rule.id} declares a state too long for {rule.column}")
        return cls(
            rule,
            mapper.local_table.fullname,
            column.name,
            rule.column in personal_fields(mapper.class_),
        )

    @property
    def tracked_fields(self) -> tuple[str]:
        return (self.rule.column,)

    def record(self) -> dict:
        moves = []
        for (start, end), permission in sorted(self.rule.moves.items()):
            move = {"from": start, "to": end}
            if permission is not None:
                move["permission"] = permission.name
            moves.append(move)
        return rule_record(
            self.rule,
            self.table,
            "transitions",
            columns={
                self.name: {
                    "type": "text",
                    "nullable": False,
                    "personal": self.personal,
                }
            },
            reads=[self.name],
            writes=[],
            dependencies={},
            body={
                "column": self.name,
                "initial": self.rule.initial,
                "moves": moves,
            },
        )

    def apply(self, session: Session, state: InstanceState) -> ErrorDetail | bool:
        """A refusal, or whether this rule judged the write: a new row, or a move."""
        rule = self.rule
        previous, current = commit_validation.rule_input(session, state, rule.column)
        detail = ErrorDetail(code=rule.id, loc=rule.column, msg=rule.says)
        if previous is NO_VALUE and not state.has_identity:
            return True if type(current) is str and current == rule.initial else detail
        if type(previous) is str and type(current) is str:
            if current == previous:
                return False
            if (previous, current) in rule.moves:
                permission = rule.moves[previous, current]
                if permission is not None:
                    model = state.class_
                    if not allows_transition(session, model, permission):
                        raise PermissionDeniedError(details=[detail])
                    commit_validation.require_at_commit(
                        session, lambda active: allows_transition(active, model, permission)
                    )
                return True
        raise ConflictError(details=[detail])
