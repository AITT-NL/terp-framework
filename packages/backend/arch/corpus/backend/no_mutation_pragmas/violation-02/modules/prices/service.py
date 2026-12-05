"""The block and the start .. end forms take a whole run of lines out, so they count too."""


def banded(value: int) -> str:
    # pragma: no mutate start
    if value < 10:
        return "low"
    # pragma: no mutate end
    return "high"
