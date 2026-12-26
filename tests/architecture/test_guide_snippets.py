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
from terp.cli.rule_examples import verify_examples
from terp.core.rules import example_content_hash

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
    assert {topic for topic, _ in _blocks()} == {"dataview", "frontend"}, f"marked guide snippets in {_SNIPPETS}"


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


def test_the_route_test_recipe_passes_against_a_scaffolded_module(tmp_path: Path) -> None:
    """The recipe `terp guide testing` opens with is a test that passes, as printed.

    Agents building on a fresh app read the testing guide to learn how to send requests
    as different callers. The guide used to send them to a conftest.py that exists only in
    this repository, so they went looking for it on disk. The recipe it prints now is run
    here as a consumer runs it: written beside a module `terp new module` scaffolded, in a
    pytest process of its own, with terp-core's plugin supplying the database fixture.
    """
    from terp.cli import new_module

    blocks = dict(
        re.findall(
            r"^(\S+\.py)\n\n```python\n(.*?)^```$",
            guide("testing"),
            re.MULTILINE | re.DOTALL,
        )
    )
    assert set(blocks) == {"tests/invoices/test_invoices_routes.py"}
    new_module("invoices", root=tmp_path)
    recipe = tmp_path / "tests" / "invoices" / "test_invoices_routes.py"
    recipe.write_text(blocks["tests/invoices/test_invoices_routes.py"], encoding="utf-8")

    result = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", str(recipe)],
        cwd=tmp_path,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "1 passed" in result.stdout


def test_the_field_lock_recipe_passes_against_a_scaffolded_module(tmp_path: Path) -> None:
    """The model, the request test and the refusal `terp guide field-locks` prints, as printed.

    The scaffold's DTOs and manifest get what the guide says in prose: the fields, typed
    ``Decimal``, and both rule ids in ``Decisions``.
    """
    from terp.cli import new_module

    text = guide("field-locks")
    blocks = dict(re.findall(r"^(\S+\.py)\n\n```python\n(.*?)^```$", text, re.MULTILINE | re.DOTALL))
    recipe = "tests/quotes/test_quotes_terms.py"
    assert set(blocks) == {"app/modules/quotes/models.py", recipe}
    (refusal,) = re.findall(r"^    (\{\"code\": \"conflict\".*?)\n\n", text, re.MULTILINE | re.DOTALL)
    shown = json.loads(refusal)

    new_module("quotes", root=tmp_path)
    module = tmp_path / "app" / "modules" / "quotes"
    (tmp_path / "app/modules/quotes/models.py").write_text(blocks["app/modules/quotes/models.py"], encoding="utf-8")
    (module / "schemas.py").write_text(
        """import uuid
from decimal import Decimal

from sqlmodel import Field
from terp.core import BaseSchema, BaseUpdateSchema


class QuoteCreate(BaseSchema):
    name: str = Field(max_length=200)
    note: str = Field(default="", max_length=200)
    revenue: Decimal = Decimal(0)


class QuoteUpdate(BaseUpdateSchema):
    name: str | None = Field(default=None, max_length=200)
    note: str | None = Field(default=None, max_length=200)
    revenue: Decimal | None = None
    status: str | None = Field(default=None, max_length=16)


class QuoteRead(QuoteCreate):
    id: uuid.UUID
    version: int
    status: str
""",
        encoding="utf-8",
    )
    manifest = (module / "module.py").read_text(encoding="utf-8")
    assert "decisions=Decisions()," in manifest
    (module / "module.py").write_text(
        manifest.replace("Decisions(),", 'Decisions("quotes.status-flow", "quotes.terms-locked"),'), encoding="utf-8"
    )
    code = "    assert refused.status_code == 409\n"
    assert blocks[recipe].count(code) == 1
    (tmp_path / recipe).write_text(
        blocks[recipe].replace(
            code, f"{code}    shown = {shown!r}\n    assert {{key: refused.json()[key] for key in shown}} == shown\n"
        ),
        encoding="utf-8",
    )

    result = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", str(tmp_path / recipe)],
        cwd=tmp_path,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "1 passed" in result.stdout

    # The example the guide proposes answers the question the check asks for that state.
    (printed,) = re.findall(r'^    (\{"id": "quotes.approved-revenue".*?)\n\n', text, re.MULTILINE | re.DOTALL)
    example = json.loads(printed)
    example["contentHash"] = example_content_hash(example)
    (tmp_path / "rules-examples.json").write_text(json.dumps({"schemaVersion": 1, "examples": [example]}), encoding="utf-8")
    code, _, report = verify_examples(tmp_path, "note: ")
    assert code == 0 and "lock_disagreements" not in report
    assert {row["from"]: row["proposed"] for row in report["field_locks"]} == {
        "approved": ["quotes.approved-revenue"],
        "draft": [],
    }


_SERVICE_HOOKS = (
    "create", "update", "delete", "get", "find", "list", "business_filters", "_save",
    "_remove", "_after_write",
)
_OVERRIDE = re.compile(rf"def ({'|'.join(_SERVICE_HOOKS)})\((self[^)]*)\):")
_SUPER_CALL = re.compile(rf"super\(\)\.({'|'.join(_SERVICE_HOOKS)})\(([^)]*)\)")


def _guide_texts() -> dict[str, str]:
    from terp.cli import guide_topics

    return {topic: guide(topic) for topic in guide_topics() if topic != "changelog"}


def test_a_guide_overrides_a_service_method_with_its_own_signature() -> None:
    """An override a guide prints takes the parameters BaseService passes, in its order.

    An author copies an override as printed. The secrets guide once printed
    ``def create(self, db, *, obj_in, actor)`` and the outbox guide an ``_after_write``
    whose ``action`` was keyword-only, so either one, copied, failed with a TypeError
    on every write that reached it.
    """
    import ast
    import inspect

    from terp.core import BaseService

    found = 0
    for topic, text in _guide_texts().items():
        for override in _OVERRIDE.finditer(text):
            found += 1
            name, parameters = override.groups()
            written = ast.parse(f"def f({parameters}): pass").body[0].args  # type: ignore[attr-defined]
            shape = [
                *((arg.arg, "positional") for arg in written.args),
                *((arg.arg, "keyword") for arg in written.kwonlyargs),
            ]
            real = [
                (parameter.name, "keyword" if parameter.kind is parameter.KEYWORD_ONLY else "positional")
                for parameter in inspect.signature(getattr(BaseService, name)).parameters.values()
            ]
            assert shape == real, f"terp guide {topic}: def {name}({parameters})"
        for call in _SUPER_CALL.finditer(text):
            found += 1
            name, arguments = call.groups()
            sent = ast.parse(f"f({arguments})").body[0].value  # type: ignore[attr-defined]
            try:
                inspect.signature(getattr(BaseService, name)).bind(
                    None, *sent.args, **{keyword.arg: None for keyword in sent.keywords}
                )
            except TypeError as refused:
                pytest.fail(f"terp guide {topic}: super().{name}({arguments}): {refused}")
    assert found, "no guide prints a service override any more; retire this test"


def test_a_guide_calls_the_write_chokepoint_with_every_argument() -> None:
    """``self._save`` and ``self._remove`` are printed as they are called.

    A call that leaves an argument out as dots is copied without it, and fails at its first use.
    """
    import ast
    import inspect

    from terp.core import BaseService

    calls = [
        (topic, *call.groups())
        for topic, text in _guide_texts().items()
        for call in re.finditer(r"self\.(_save|_remove)\(([^)]*)\)", text)
    ]
    assert {name for _, name, _ in calls} == {"_save", "_remove"}
    for topic, name, arguments in calls:
        sent = ast.parse(f"f({arguments})", mode="eval").body
        assert isinstance(sent, ast.Call)
        # An option, which stands after the `*` and has a value of its own, may be left out.
        wanted = [
            parameter
            for parameter in inspect.signature(getattr(BaseService, name)).parameters.values()
            if parameter.kind is not parameter.KEYWORD_ONLY or parameter.default is parameter.empty
        ]
        assert len(sent.args) == len(wanted) - 1, f"terp guide {topic}: self.{name}({arguments})"
