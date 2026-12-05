"""The words in a string or a docstring are not a pragma: "# pragma: no mutate".

Only a real comment token is read, so prose about the rule, as here, is not a finding.
"""

EXPLAINED = "a line marked # pragma: no mutate is left out of the mutation question"


def capped(value: int, ceiling: int) -> int:
    return min(value, ceiling)
