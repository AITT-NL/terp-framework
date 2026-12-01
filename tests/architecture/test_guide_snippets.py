"""The in-terminal guide's code snippets must be real, compiled code.

`terp guide <topic>` is the first thing an author is told to reach for, so a snippet
in it that does not compile is a defect in the platform, not a typo in a docstring.
This happened: the ``dataview`` topic taught a constructor arity, a ``keyField`` prop
and a column shape that had all never existed, while the package README next to it was
correct throughout — the worst possible split.

The fix is a fixture the workspace typecheck compiles
(``packages/frontend/react-core/src/guide/guideSnippets.tsx``): the blocks it marks with
``terp-guide-snippet`` are the exact lines the guide prints. This test is the other half
— it pins guide text to compiled code, so a snippet can only rot if someone edits both.
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

import pytest

from terp.cli import _GUIDE_TOPICS, guide

_SNIPPETS = (
    Path(__file__).resolve().parents[2]
    / "packages"
    / "frontend"
    / "react-core"
    / "src"
    / "guide"
    / "guideSnippets.tsx"
)

_BLOCK = re.compile(
    r"// terp-guide-snippet: (?P<topic>\w+)\n(?P<body>.*?)^\s*// terp-guide-snippet-end",
    re.DOTALL | re.MULTILINE,
)


def _blocks() -> list[tuple[str, str]]:
    return [(m["topic"], m["body"]) for m in _BLOCK.finditer(_SNIPPETS.read_text(encoding="utf-8"))]


def test_the_snippet_fixture_exists_and_is_marked_up() -> None:
    assert _blocks(), f"no marked guide snippets in {_SNIPPETS}"


@pytest.mark.parametrize("topic,body", _blocks())
def test_guide_snippets_are_compiled_code(topic: str, body: str) -> None:
    assert topic in _GUIDE_TOPICS, f"snippet marked for unknown guide topic {topic!r}"
    guide_lines = {line.strip() for line in _GUIDE_TOPICS[topic].splitlines()}
    for line in body.splitlines():
        stripped = line.strip()
        if stripped:
            assert stripped in guide_lines, (
                f"`terp guide {topic}` no longer prints the compiled line {stripped!r}. "
                f"The guide and {_SNIPPETS.name} must move together — a guide snippet "
                "that nothing compiles is how the DataView topic came to teach an API "
                "that never existed."
            )


def test_business_rule_recipe_binds_the_printed_model_and_grant(tmp_path: Path) -> None:
    for topic in (None, "module", "service", "rules", "testing"):
        assert "terp guide business-rules" in guide(topic)

    blocks = dict(
        re.findall(
            r"^(\S+\.py)\n\n```python\n(.*?)^```$",
            guide("business-rules"),
            re.MULTILINE | re.DOTALL,
        )
    )
    assert set(blocks) == {
        "control_plane/quote_permissions.py",
        "app/modules/quotes/models.py",
    }
    for name, source in blocks.items():
        path = tmp_path / name
        path.parent.mkdir(parents=True)
        for folder in path.relative_to(tmp_path).parents:
            if folder != Path("."):
                (tmp_path / folder / "__init__.py").touch()
        path.write_text(source, encoding="utf-8")

    # Inspection in a consumer process binds the actual recipe against the public API.
    result = subprocess.run(
        [
            sys.executable,
            "-I",
            "-c",
            "from terp.cli import main; main()",
            "inspect",
            "schema",
            "--format",
            "surface",
        ],
        cwd=tmp_path,
        check=True,
        capture_output=True,
        text=True,
    )
    rules = {row["id"]: row for row in json.loads(result.stdout)["rules"]}
    assert set(rules) == {
        "quotes.discount-ceiling",
        "quotes.draft-archive",
        "quotes.margin",
        "quotes.status-flow",
    }
    assert rules["quotes.status-flow"]["body"]["moves"] == [
        {"from": "draft", "to": "approved", "permission": "quotes.approve"}
    ]
    assert set(rules["quotes.margin"]["reads"]) == {
        "revenue",
        "material_cost",
        "labour_cost",
    }
    assert rules["quotes.margin"]["writes"] == ["margin"]
