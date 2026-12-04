"""Render advisory example coverage for verified rule inputs."""

from itertools import chain


def render_examples(report, note_prefix):
    if not any(report.values()):
        return (
            0,
            f"{note_prefix}rule example checks not applicable.",
            {"examples_state": "not_applicable", **report},
        )
    gaps = []
    for item in chain.from_iterable(
        rows for name, rows in report.items() if not name.endswith("_disagreements")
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
    details = []
    for issue in report["formula_disagreements"]:
        fields = ", ".join(issue["fields"])
        problem = (
            f"the calculation exceeds the column range for {fields}"
            if issue["reason"] == "formula_out_of_range"
            else f"the recorded values disagree with the declaration for {fields}"
        )
        details.append(
            f"{issue['ruleId']}: {issue['exampleId']} ({issue['status']}): {problem}."
        )
    for issue in report.get("transition_disagreements", ()):
        details.append(
            f"{issue['ruleId']}: {issue['exampleId']} ({issue['status']}) expects "
            f"{issue['expected']} on {issue['from']!r} to {issue['to']!r}. "
            f"The move declaration indicates {issue['moveDecision']}."
        )
    for issue in report.get("invariant_disagreements", ()):
        details.append(
            f"{issue['ruleId']}: {issue['exampleId']} ({issue['status']}) expects "
            f"{issue['expected']}. The row condition indicates {issue['conditionDecision']}."
        )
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
