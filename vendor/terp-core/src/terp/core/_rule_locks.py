"""Private single-save experiment. No transaction-wide or public export support yet."""

from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy.orm.attributes import NO_VALUE

from terp.core._commit_validation import commit_validation
from terp.core._rule_expressions import DecimalColumn, NullTest
from terp.core._rule_invariants import _bind_column, _unchanged
from terp.core._rule_records import rule_record, validate_metadata, valid_text
from terp.core._rule_transitions import Transitions
from terp.core._service_writes import _MANAGED_INPUT_COLUMNS
from terp.core.errors import ConflictError, ErrorDetail


@dataclass(frozen=True)
class LockedFields:
    """A change requires one unchanged, editable state on both sides of a save."""

    id: str
    state: str
    editable_in: frozenset[str] | set[str]
    fields: tuple[str, ...]
    says: str
    source: str | None = None

    def __post_init__(self):
        validate_metadata(self.id, self.says, self.source)
        if not valid_text(self.state) or not isinstance(
            self.editable_in, (set, frozenset)
        ):
            raise ValueError(
                f"{self.id} needs a state column and a set of editable states"
            )
        if not self.editable_in or not all(map(valid_text, self.editable_in)):
            raise ValueError(f"{self.id} needs at least one editable state")
        if (
            not isinstance(self.fields, tuple)
            or not self.fields
            or not all(map(valid_text, self.fields))
            or len(set(self.fields)) != len(self.fields)
            or self.state in self.fields
        ):
            raise ValueError(
                f"{self.id} needs distinct protected fields apart from the state"
            )
        object.__setattr__(self, "editable_in", frozenset(self.editable_in))
        object.__setattr__(self, "fields", tuple(sorted(self.fields)))


@dataclass(frozen=True)
class BoundLockedFields:
    rule: LockedFields
    table: str
    columns: dict

    @classmethod
    def bind(cls, mapper, rule, declarations, writers):
        flows = [r for r in declarations.entries if isinstance(r, Transitions)]
        matching = [r for r in flows if r.column == rule.state]
        if len(matching) != 1:
            raise ValueError(f"{rule.id} requires one transition graph on {rule.state}")
        flow = matching[0]
        if not rule.editable_in <= {flow.initial}.union(*flow.moves):
            raise ValueError(f"{rule.id} names an unknown editable state")
        if set(rule.fields).intersection({r.column for r in flows}):
            raise ValueError(f"{rule.id} cannot protect a transition column")
        columns = {}
        for field in (rule.state, *rule.fields):
            if field in writers or field in _MANAGED_INPUT_COLUMNS:
                raise ValueError(
                    f"{rule.id} cannot lock computed or managed field {field}"
                )
            bound = _bind_column(mapper, rule.id, NullTest(field))
            if (
                bound.name != field
                or mapper.columns[field].table is not mapper.local_table
            ):
                raise ValueError(f"{rule.id} needs an unambiguous local field {field}")
            if not isinstance(bound, DecimalColumn) and bound.kind != "text":
                raise ValueError(
                    f"{rule.id} supports text and exact decimal fields only"
                )
            columns[field] = bound
        return cls(rule, mapper.local_table.fullname, columns)

    @property
    def tracked_fields(self):
        return tuple(self.columns)

    def record(self):
        # The internal audit revision must not claim transaction-wide semantics.
        return rule_record(
            self.rule,
            self.table,
            "locked_fields",
            columns={k: v.record() for k, v in self.columns.items()},
            reads=list(self.tracked_fields),
            writes=[],
            dependencies={},
            body={
                "state": self.rule.state,
                "editableIn": sorted(self.rule.editable_in),
                "fields": list(self.rule.fields),
                "check": "single_save_experiment",
            },
        )

    def apply(self, session, state):
        rule = self.rule
        before, after = commit_validation.rule_input(session, state, rule.state)
        insert = before is NO_VALUE and not state.has_identity
        changed = False
        for key in rule.fields:
            previous, value = commit_validation.rule_input(session, state, key)
            column = self.columns[key]
            if value is None:
                valid = column.nullable
            elif isinstance(column, DecimalColumn):
                valid = column.decimal(value) is not None
            else:
                valid = column.accepts(value)
            if not valid:
                return ErrorDetail(
                    code="invalid_value", loc=key, msg="Invalid protected value."
                )
            if previous is NO_VALUE and not insert:
                raise ConflictError(details=[ErrorDetail(code=rule.id, msg=rule.says)])
            changed |= not _unchanged(previous, value)
        # Transitions checks the initial state and authorizes moves before this rule runs.
        if (
            changed
            and not insert
            and (before != after or before not in rule.editable_in)
        ):
            raise ConflictError(details=[ErrorDetail(code=rule.id, msg=rule.says)])
        return insert or changed
