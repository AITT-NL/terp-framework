def capped(value: int, ceiling: int) -> int:
    # The `>` / `>=` pair the pragma would have hidden is gone: `min` has no boundary to move.
    return min(value, ceiling)
