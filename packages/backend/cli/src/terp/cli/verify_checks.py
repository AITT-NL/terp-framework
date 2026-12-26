"""Named verification checks and their input scopes."""

from dataclasses import dataclass, replace


@dataclass(frozen=True)
class VerifyCheck:
    """One named check of a profile: a command tagged with an issue category.

    ``scope`` lists the ``/``-separated path globs that can affect the check's
    verdict (``dir/**`` = the whole subtree) — the input claim a change-aware
    driving tool uses to prove a rerun unnecessary. ``requires`` is a
    human-readable precondition (e.g. a running workbench) surfaced in the
    manifest, never checked here: the check itself fails visibly when unmet.
    """

    id: str
    category: str
    command: str
    scope: tuple[str, ...] = ()
    requires: str = ""
    #: In-process checks (the architecture gate) run as a callable instead of a
    #: subprocess — same verdict surface, no interpreter round-trip.
    # "subprocess" | "architecture" | "api-docs-drift" | "routes-drift"
    # | "platform-install" | "env-seams" | "api-client" | "package-boundaries"
    # | "dependency-hygiene" | "workbench" | "deployment" | "locks" | "generated"
    # | "deploy-safety" | "api-contract" | "dependency-audit-npm"
    # | "production-readiness" | "conformance" | "rules" | "authz-surface"
    # | "diff-mutation" | "frontend-diff-mutation" | "backend-reads" | "frontend-screens"
    # | "backend-calls"
    runner: str = "subprocess"


AUTHZ_SURFACE = VerifyCheck(
    id="authz-surface",
    category="architecture",
    command="terp verify --profile full --only authz-surface",
    scope=("app/**", "control_plane/**", "authz-surface.json"),
    runner="authz-surface",
)

RULES_SURFACE = VerifyCheck(
    id="rules-surface",
    category="architecture",
    command="terp verify --profile full --only rules-surface",
    scope=("**",),
    runner="rules",
)

RULES_APPROVALS = VerifyCheck(
    id="rules-approvals",
    category="architecture",
    command="terp verify --profile full --only rules-approvals",
    scope=("**",),
    runner="rules",
)

RULE_EXAMPLES = VerifyCheck(
    id="rule-examples",
    category="backend-tests",
    command="terp verify --only rule-examples",
    scope=("**",),
    runner="rules",
)

RULE_BOUNDS = VerifyCheck(
    id="rule-bounds",
    category="architecture",
    command="terp verify --only rule-bounds",
    scope=("**",),
    runner="rules",
)

#: Each module's decision set against the rules its tables declare, and the project's default
#: level against the app's own modules (ADR 0233). It composes the app, as the access check does.
DECISIONS = VerifyCheck(
    id="decisions",
    category="architecture",
    command="terp verify --profile full --only decisions",
    scope=("**",),
    runner="rules",
)

#: Which decisions made in code their confirmed examples verify at this revision (ADR 0236). It
#: composes the app and runs the tests marked ``terp_decision_example``.
DECISION_EXAMPLES = VerifyCheck(
    id="decision-examples",
    category="backend-tests",
    command="terp verify --profile full --only decision-examples",
    scope=("**",),
    runner="rules",
)

#: The delegated generic AppSec baseline (ADR 0085): ruff's ``S`` rules, as the project selects them.
APPSEC_BASELINE = VerifyCheck(
    id="appsec-baseline",
    category="architecture",
    command="uv run ruff check .",
    scope=("app/**", "control_plane/**", "tests/**"),
)

#: Does a Python call leave out what its function needs (ADR 0256)? The counterpart of
#: ``frontend-typecheck`` for the calls that fail whenever their line runs, and for nothing else.
BACKEND_CALLS = VerifyCheck(
    id="backend-calls",
    category="build",
    command="terp verify --only backend-calls",
    scope=("**/*.py", "pyproject.toml", "uv.lock"),
    runner="backend-calls",
)

# "Is every distribution this app imports actually declared?" — the question no
# Terp rule can answer. The import-name to distribution-name mapping (`yaml` comes
# from PyYAML) needs installed metadata, and `terp.arch` reads source, never
# `pyproject.toml`; hand-rolling the mapping inside the gate would be a worse copy
# of a solved problem. So it is delegated, following the appsec-baseline precedent
# (ADR 0085, ADR 0033) — and it is BLOCKING, unlike the advisory run the platform
# does over its own packages. The failure it catches is a green gate over an
# undeclared driver import on a path no test reaches: the app works on the machine
# where a transitive dependency happens to be installed and fails on a clean one.
# Advisory is not a control.
#
# `full`, not `quick`: the question is a shipping property, not a per-turn one.
# Conditional on the app declaring `[tool.deptry]`, so an app that never
# adopted it is unaffected — and declared-but-unrunnable is a RED, not a skip.
DEPENDENCY_HYGIENE = VerifyCheck(
    id="dependency-hygiene",
    category="architecture",
    command="uv run deptry .",
    scope=("pyproject.toml", "uv.lock", "**/*.py"),
    runner="dependency-hygiene",
)

#: Does every read of the app open, with nothing saved and with example rows (ADR 0257)? It
#: composes the app on a scratch database and asks each GET operation once.
BACKEND_READS = VerifyCheck(
    id="backend-reads",
    category="backend-tests",
    command="terp verify --only backend-reads",
    # Every Python file, not only `app/`: a router reads what `control_plane/` declares.
    scope=("app/**", "**/*.py", "pyproject.toml", "uv.lock"),
    runner="backend-reads",
)

QUICK_RULE_CHECKS = (RULE_BOUNDS, RULE_EXAMPLES)
RULE_CHECKS = (RULES_SURFACE, RULES_APPROVALS, DECISIONS, *QUICK_RULE_CHECKS)

RELEASE_RULE_CHECKS = (
    RULES_SURFACE,
    DECISIONS,
    *QUICK_RULE_CHECKS,
    replace(
        RULES_APPROVALS, command="terp verify --profile release --only rules-approvals"
    ),
)

#: A change adds no mutant its tests miss, on the Python lines it writes (ADR 0232). It reads
#: the change from Git and the whole tree it copies, so its scope is everything.
DIFF_MUTATION = VerifyCheck(
    id="diff-mutation",
    category="backend-tests",
    command="terp verify --profile full --only diff-mutation",
    scope=("**",),
    runner="diff-mutation",
)

#: The same question of the TypeScript lines a change writes under ``frontend/src``, with
#: Stryker; it needs the frontend's install, so its scope is the frontend and the Git change.
FRONTEND_DIFF_MUTATION = VerifyCheck(
    id="frontend-diff-mutation",
    category="frontend-tests",
    command="terp verify --profile full --only frontend-diff-mutation",
    scope=("**",),
    runner="frontend-diff-mutation",
)

#: Both halves, in the order a profile runs them.
DIFF_MUTATIONS = (DIFF_MUTATION, FRONTEND_DIFF_MUTATION)


# The frontend's unit-test seam, and the counterpart to `backend-tests`. Until it existed
# the only frontend test layer was the Playwright suite in `conformance/`, which needs a
# running stack and answers "does the app work"; nothing ran the layer between a type check
# and a browser. So presentation logic with branches -- an empty state, a formatter, a
# plural rule, a column definition -- had nowhere to be tested that CI executes, and the
# `test-adequacy` assurance lane composed nothing for the frontend because nothing existed
# to compose.
#
# Conditional on the app declaring a `test` script, so an app rendered before the seam is
# unaffected rather than newly red -- and, following `dependency-hygiene`, a declared but
# unrunnable script is a RED rather than a skip. An app that says it has tests and cannot
# run them is the case this is here to catch.
FRONTEND_TESTS = VerifyCheck(
    id="frontend-tests",
    category="frontend-tests",
    command="npm --prefix frontend test",
    scope=("frontend/**", "app/**"),
    runner="frontend-tests",
)


#: Does every screen of the app open, on the app's own API with example rows (ADR 0257)? It starts
#: the app's own entry file in the frontend's Vitest and takes its router to every route. Then
#: somebody with the lowest role presses the buttons on its pages (ADR 0272).
FRONTEND_SCREENS = VerifyCheck(
    id="frontend-screens",
    category="frontend-tests",
    command="terp verify --profile full --only frontend-screens",
    scope=("frontend/**", *BACKEND_READS.scope),
    runner="frontend-screens",
)

#: What runs the frontend's code, in the order a profile runs it.
FRONTEND_SUITES = (FRONTEND_TESTS, FRONTEND_SCREENS)


#: The runners :func:`run_named_check` answers for.
NAMED_RUNNERS = frozenset({
    "backend-calls", "backend-reads", "diff-mutation", "frontend-diff-mutation", "frontend-screens", "rules",
})


def run_named_check(check, root, profile, note):
    """The runners that live beside their checks here rather than in ``verify``."""
    if check.runner == "backend-calls":
        from terp.cli.backend_calls import run_backend_calls

        return run_backend_calls(root)
    if check.runner == "backend-reads":
        from terp.cli.backend_reads import verify_backend_reads

        return verify_backend_reads(root, note)
    if check.runner == "diff-mutation":
        from terp.cli.diff_mutation import run_diff_mutation

        return run_diff_mutation(root)
    if check.runner == "frontend-diff-mutation":
        from terp.cli.diff_mutation_frontend import run_frontend_diff_mutation

        return run_frontend_diff_mutation(root)
    if check.runner == "frontend-screens":
        from terp.cli.frontend_screens import verify_frontend_screens

        return verify_frontend_screens(root, note)
    if check.id == "decisions":
        from terp.cli.decisions import verify_decisions

        return verify_decisions(root, note)
    if check.id == "decision-examples":
        from terp.cli.decision_examples import verify_decision_examples

        return verify_decision_examples(root, note)
    from terp.cli.rules_approvals import run_rule_check

    return run_rule_check(check.id, root, profile, note)

