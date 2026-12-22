"""Transaction-wide field locks. Publication requires a supported public rule kind."""

from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy.orm.attributes import NO_VALUE

from terp.core._commit_validation import commit_validation
from terp.core._rule_expressions import DecimalColumn, NullTest
from terp.core._rule_invariants import _bind_column
from terp.core._lock_history import advance, conflict
from terp.core._rule_records import rule_record, validate_metadata, valid_text
from terp.core._rule_transitions import Transitions
from terp.core._service_writes import _MANAGED_INPUT_COLUMNS
from terp.core.errors import ErrorDetail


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
        # Internal revision for audit. Public readers reject this experimental kind.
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
                "check": "transaction_history_v1",
            },
        )

    def _verify_origin(self, session, state, before):
        """A reattached or manually marked clean instance is not proof of the old state."""
        from sqlmodel import select
        from terp.core.errors import NotFoundError, StaleDataError

        model = state.class_
        columns = tuple(getattr(model, key) for key in self.tracked_fields)
        statement = select(*columns, model.version).where(model.id == state.identity[0])
        if hasattr(model, "tenant_id"):
            statement = statement.where(model.tenant_id == state.object.tenant_id)
        stored = session.exec(statement).one_or_none()
        if stored is None:
            raise NotFoundError()
        if stored[-1] != state.object.version:
            raise StaleDataError()
        if tuple(stored[:-1]) != before:
            raise conflict(self)

    def apply(self, session, state):
        rule = self.rule
        pairs = tuple(
            commit_validation.rule_input(session, state, key) for key in self.tracked_fields
        )
        before, after = zip(*pairs, strict=True)
        for key, value in zip(rule.fields, after[1:], strict=True):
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
        if state.has_identity and any(value is NO_VALUE for value in before):
            raise conflict(self)
        previous = commit_validation.last_lock(session, state, rule.state, rule.id)
        if state.has_identity and previous is None:
            self._verify_origin(session, state, before)
        return advance(self, previous, before, after)
