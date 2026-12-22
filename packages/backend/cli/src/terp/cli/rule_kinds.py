"""The refusal of a rule kind that a rule tool has no branch for."""


def unhandled_kind(rule, tool):
    """The error for *rule*. A tool names the kinds it handles, and any other ends here."""
    return ValueError(
        f"{tool} does not handle the rule kind {rule['kind']!r} of {rule['id']}."
    )
