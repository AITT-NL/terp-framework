def capped(value: int, ceiling: int) -> int:
    if value > ceiling:  # pragma: no mutate
        return ceiling
    return value
