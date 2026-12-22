"""Render advisory example coverage for verified rule inputs."""

from itertools import chain


def _formula(issue):
    fields = ", ".join(issue["fields"])
    problem = (
        f"the calculation exceeds the column range for {fields}"
        if issue["reason"] == "formula_out_of_range"
        else f"the recorded values disagree with the declaration for {fields}"
    )
    return f"{issue['ruleId']}: {issue['exampleId']} ({issue['status']}): {problem}."


def _transition(issue):
    return (
        f"{issue['ruleId']}: {issue['exampleId']} ({issue['status']}) expects "
        f"{issue['expected']} on {issue['from']!r} to {issue['to']!r}. "
        f"The move declaration indicates {issue['moveDecision']}."
    )


def _invariant(issue):
    return (
        f"{issue['ruleId']}: {issue['exampleId']} ({issue['status']}) expects "
        f"{issue['expected']}. The row condition indicates {issue['conditionDecision']}."
    )


def _lock(issue):
    fields = ", ".join(issue["fields"]) or "no protected field"
    move = f", moves {issue['field']}" if issue["moved"] else ""
    return (
        f"{issue['ruleId']}: {issue['exampleId']} ({issue['status']}, for {issue['exampleRuleId']}) "
        f"expects {issue['expected']} on a save that changes {fields}{move} and finds {issue['field']} at "
        f"{issue['from']!r}. The field lock indicates {issue['lockDecision']}."
    )


#: The words for each list of examples that contradict a declaration.
_CONTRADICTIONS = {
    "formula_disagreements": _formula,
    "transition_disagreements": _transition,
    "invariant_disagreements": _invariant,
    "lock_disagreements": _lock,
}


def render_examples(report, note_prefix):
    contradictions = {name for name in report if name.endswith("_disagreements")}
    if unknown := contradictions - _CONTRADICTIONS.keys():
        # Without words for them, the report would read as if every example agreed.
        raise ValueError(f"No words for {', '.join(sorted(unknown))}.")
    if not any(report.values()):
        return (
            0,
            f"{note_prefix}rule example checks not applicable.",
            {"examples_state": "not_applicable", **report},
        )
    gaps = []
    for item in chain.from_iterable(
        rows for name, rows in report.items() if name not in contradictions
    ):
        if not item["confirmed"]:
            proposed = (
                " Proposed: " + ", ".join(item["proposed"]) + "."
                if item["proposed"]
                else ""
            )
            expected = item["expected"]
            if "reason" in item:
                expected += f" ({item['reason']})"
            gaps.append(
                f"{item['ruleId']}: No confirmed example for {item['description']}. Expected outcome: {expected}.{proposed}"
            )
    details = [
        words(issue)
        for name, words in _CONTRADICTIONS.items()
        for issue in report.get(name, ())
    ]
    if details:
        label = (
            "Formula"
            if len(details) == len(report["formula_disagreements"])
            else "Rule"
        )
        message = (
            f"{note_prefix}{label} examples disagree with the declaration.\n"
            + "\n".join(details + gaps)
        )
        return 0, message, {"examples_state": "disagreements", **report}
    if gaps:
        message = f"{note_prefix}Missing confirmed rule examples.\n" + "\n".join(gaps)
        return 0, message, {"examples_state": "gaps", **report}
    return (
        0,
        "Confirmed examples cover all applicable rule example criteria.",
        {"examples_state": "covered", **report},
    )
