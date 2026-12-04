"""Exact boundary values for standalone and compound decimal comparisons."""

from decimal import Context, Decimal

from terp.core.rules import DecimalColumn


def decimal_column(field, metadata):
    return DecimalColumn(
        name=field,
        precision=metadata["precision"],
        scale=metadata["scale"],
        personal=metadata["personal"],
        nullable=metadata["nullable"],
    )


def decimal_targets(column, operator, limit):
    """Yield the inclusive limit and, when representable, its first outside value."""
    context = Context(prec=column.precision + 1)
    unit = Decimal((0, (1,), -column.scale))
    limit = context.quantize(limit, unit)
    yield limit, True, f"{column.name} at {limit:f}"
    if operator == "<=":
        outside = context.add(limit, unit)
        side = "above"
    else:
        outside = context.subtract(limit, unit)
        side = "below"
    if column.decimal(outside) is not None:
        yield (
            outside,
            False,
            f"{column.name} at {outside:f} (the first value {side} {limit:f})",
        )
