"""Totals for a page of already visible parent ids, through the child service's scoped read."""

from __future__ import annotations

import uuid
from collections.abc import Mapping
from decimal import Decimal
from itertools import batched

from sqlalchemy.orm.attributes import InstrumentedAttribute
from sqlmodel import Session

from terp.core.aggregation_types import value_type
from terp.core.base_service import BaseService
from terp.core.config import settings
from terp.core.errors import ValidationFailedError


def totals_by_id(
    session: Session,
    service: BaseService,
    *,
    measure: str,
    by: str,
    filters: Mapping[str, list[uuid.UUID] | tuple[uuid.UUID, ...]],
) -> dict[uuid.UUID, int | float | Decimal]:
    """Return one sum or count per requested UUID, including zero for missing groups.

    Pass one declared IN filter on the same column as the dimension. This bounds
    the groups in each batch by the number of ids, even on a wide parent page.
    The caller obtains parent ids through its own scoped read. The child service
    independently scopes its rows. Never expose a raw id lookup as authorization.
    """
    if len(filters) != 1:
        raise ValidationFailedError("Supply one IN filter for the page of ids.")
    ((name, ids),) = filters.items()
    stats = service.statistics()
    figures = {item.name: item for item in stats.measures}
    dimensions = {item.name: item for item in stats.dimensions}
    fields = {item.name: item for item in stats.filterable}
    figure = figures.get(measure)
    dimension = dimensions.get(by)
    field = fields.get(name)
    if (
        figure is None
        or figure.op not in ("sum", "count", "count_distinct")
        or (
            figure.column is not None
            and (
                not isinstance(figure.column, InstrumentedAttribute)
                or figure.column.class_ is not service.model
            )
        )
    ):
        raise ValidationFailedError("Totals require a declared sum, count or distinct count.")
    if (
        dimension is None
        or not isinstance(dimension.column, InstrumentedAttribute)
        or dimension.column.class_ is not service.model
        or value_type(dimension.column) is not uuid.UUID
        or field is None
        or field.op != "in"
        or field.column is not dimension.column
    ):
        raise ValidationFailedError(
            "Use a UUID dimension and an IN filter on the same model column."
        )
    if stats.max_groups < 1:
        raise ValidationFailedError("The group limit must be positive.")
    if (
        not isinstance(ids, (list, tuple))
        or len(ids) > settings.PAGINATION_MAX_LIMIT
        or any(not isinstance(key, uuid.UUID) for key in ids)
    ):
        raise ValidationFailedError("Supply at most one page of UUIDs as a list or tuple.")

    totals: dict[uuid.UUID, int | float | Decimal] = dict.fromkeys(ids, 0)
    for batch in batched(totals, stats.max_groups):
        remaining = set(batch)
        groups, _ = service.aggregate(session, measures=[measure], by=[by], filters={name: batch})
        for group in groups:
            key = group.dimensions[by]
            value = group.measures[measure]
            if (
                not isinstance(key, uuid.UUID)
                or key not in remaining
                or isinstance(value, bool)
                or not isinstance(value, (int, float, Decimal))
            ):
                raise ValidationFailedError(
                    "A group did not match the requested ids and numeric measure."
                )
            remaining.remove(key)
            totals[key] = value
    return totals
