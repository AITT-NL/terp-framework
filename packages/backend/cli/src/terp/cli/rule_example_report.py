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
        rows for name, rows in report.items() if name != "formula_disagreements"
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
    if issues := report["formula_disagreements"]:
        details = []
        for issue in issues:
            fields = ", ".join(issue["fields"])
            problem = (
                f"the calculation exceeds the column range for {fields}"
                if issue["reason"] == "formula_out_of_range"
                else f"the recorded values disagree with the declaration for {fields}"
            )
            details.append(
                f"{issue['ruleId']}: {issue['exampleId']} ({issue['status']}): {problem}."
            )
        message = (
            f"{note_prefix}Formula examples disagree with the declaration.\n"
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
