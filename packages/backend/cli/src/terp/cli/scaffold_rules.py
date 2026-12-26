"""What a new module says about business rules, in the file where its author writes one (ADR 0233)."""

from enum import Enum

from terp.core.decisions import DecisionLevel


class RuleComments(Enum):
    """The two sets of comments a module may have: what is written today, and what 0.54.0 wrote.

    ``terp rules exact-filter`` and ``order-number`` compare whole files and write them again, so
    a module keeps the set it has. All its files have the same one. Its list goes with them:
    0.54.0 wrote one that does not name its module (``scaffold_frontend.list_gate``), and no
    ``tenancy=PER_TENANT`` in a manifest.
    """

    TODAY = "today"
    RELEASE_054 = "0.54.0"


#: What the manifest says at each level (ADR 0233), and the comment that teaches it.
_DECISIONS = {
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

# Frozen text of 0.54.0, which wrote no comment about rules in models.py and service.py. The
# other two levels say in module.py what they said then.
_DECLARATION_FIRST_054 = """\
Declaration-first (`terp guide business-rules`). For example, on a table with
    # a decimal discount_pct, import Invariant, Rules and col from terp.core in models.py.
    # rules: ClassVar[Rules] = Rules(
    #     Invariant("quotes.discount", col("discount_pct") <= 25, says="Discounts cannot exceed 25%."),
    # )
    # List each rule ID here as in Decisions("quotes.discount"). Use Custom(...) for code decisions."""


def manifest_rules(level: DecisionLevel, comments: RuleComments) -> tuple[str, str]:
    """The decisions a new manifest declares, and the comment above them."""
    expression, comment = _DECISIONS[level]
    if comments is RuleComments.RELEASE_054 and level is DecisionLevel.DECLARATION_FIRST:
        return expression, _DECLARATION_FIRST_054
    return expression, comment


def table_rule(name: str, level: DecisionLevel, comments: RuleComments) -> str:
    """What a new table says about a rule on it.

    The rule loads as it stands once its comment marks are gone. The tables of a code-only
    module declare no rule, so they show none.
    """
    if level is DecisionLevel.CODE_ONLY or comments is RuleComments.RELEASE_054:
        return ""
    named = " Name the rule's id in module.py." if level is DecisionLevel.DECLARATION_FIRST else ""
    return f'''\
    # A rule about one row goes here, so that every write keeps it (terp guide business-rules).
    # Import Invariant, Rules and col from terp.core.{named}
    # rules: ClassVar[Rules] = Rules(
    #     Invariant("{name}.name", col("name").not_equals(""), says="The name is filled in."))
'''


def batch_writes(comments: RuleComments) -> str:
    """How a service writes several rows at once, in the text at the top of its file."""
    if comments is RuleComments.RELEASE_054:
        return "For an atomic batch, see ``write_transaction(session)`` in ``terp guide service``."
    return (
        "Use ``create_many`` for independent inserts. Combine other writes in\n"
        "``write_transaction(session)`` as shown in ``terp guide service``."
    )


def service_rules(level: DecisionLevel, comments: RuleComments) -> str:
    """Where a rule goes that an author is about to write in the service."""
    if level is DecisionLevel.CODE_ONLY or comments is RuleComments.RELEASE_054:
        return ""
    return """\
    # A rule about one row goes on its table in models.py, so that every write keeps it
    # (terp guide business-rules). A rule about other rows, or about today, goes here
    # (terp guide service).
"""
