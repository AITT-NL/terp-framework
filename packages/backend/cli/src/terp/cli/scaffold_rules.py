"""What a new module says about business rules, in the file where its author writes one (ADR 0233)."""

from terp.core.decisions import DecisionLevel

#: What the manifest says at each level (ADR 0233), and the comment that teaches it.
DECISIONS = {
    DecisionLevel.DECLARATION_FIRST: (
        "Decisions()",
        "Name the id of each rule in models.py here, and each decision made in code as Custom(...).",
    ),
    DecisionLevel.SELECTIVE: (
        "Decisions.selective()",
        "Selective (`terp guide business-rules`): declared rules and code, with no claim that\n"
        "    # the rules are all of its logic. Decisions(...) names each decision instead.",
    ),
    DecisionLevel.CODE_ONLY: (
        "Decisions.code_only()",
        "Code-only (`terp guide business-rules`): its business logic is reviewed in its code,\n"
        "    # and its tables declare no rule.",
    ),
}


def table_rule(name: str, level: DecisionLevel) -> str:
    """What a new table says about a rule on it.

    The rule loads as it stands once its comment marks are gone. The tables of a code-only
    module declare no rule, so they show none.
    """
    if level is DecisionLevel.CODE_ONLY:
        return ""
    named = " Name the rule's id in module.py." if level is DecisionLevel.DECLARATION_FIRST else ""
    return f'''\
    # A rule about one row goes here, so that every write keeps it (terp guide business-rules).
    # Import Invariant, Rules and col from terp.core.{named}
    # rules: ClassVar[Rules] = Rules(
    #     Invariant("{name}.name", col("name").not_equals(""), says="The name is filled in."))
'''


def service_rules(level: DecisionLevel) -> str:
    """Where a rule goes that an author is about to write in the service."""
    if level is DecisionLevel.CODE_ONLY:
        return ""
    return """\
    # A rule about one row goes on its table in models.py, so that every write keeps it
    # (terp guide business-rules). A rule about other rows, or about today, goes here
    # (terp guide service).
"""
