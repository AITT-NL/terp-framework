"""Cli proposal contracts, offline except for a stubbed model answer."""

from __future__ import annotations

import json
import runpy

import pytest

from terp.cli import agent, main
from terp.cli.agent import guidance, validator

_FUNCTION = """
def validate(value):
    if not isinstance(value, str) or not value.strip():
        raise ValueError("missing")
    return value.strip()
"""


@pytest.fixture
def schema(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    main(["agent", "create", "module", "rooms"])
    capsys.readouterr()
    return tmp_path / "app/modules/rooms/schemas.py"


def test_installed_context_and_profiles(schema, capsys):
    main(["agent", "context"])
    reference = capsys.readouterr().out.strip()
    assert "BaseService.list" in reference and "filters=" in reference
    assert "extra=ignore" in reference and "extra=forbid" in reference
    args = ["agent", "implement", "rooms", "Trim names", "--validator", "name"]
    main([*args, "--model", "vendor/Qwen3.8", "--dry-run", "--max-tokens", "2048"])
    request = json.loads(capsys.readouterr().out)
    assert request["chat_template_kwargs"] == {"enable_thinking": False}
    assert request["max_tokens"] == 2048
    assert reference in request["messages"][0]["content"]
    assert list(json.loads(request["messages"][1]["content"])["sources"]) == ["schemas.py"]
    assert guidance.inference("vendor/inkling-2-mini", "auto", 1024)["reasoning_effort"] == "low"
    assert guidance.inference("qwen3", "generic", 128) == {"max_tokens": 128}
    assert guidance.inference("qwenish", "auto", 128) == {"max_tokens": 128}
    with pytest.raises(ValueError, match="max-tokens"):
        guidance.inference("a", "auto", 9000)
    with pytest.raises(SystemExit, match="Omit"):
        main([*args, "--model", "a", "--file", "schemas.py"])
    with pytest.raises(SystemExit, match="exactly one"):
        main([*args[:-1], "unknown", "--model", "a"])


def test_two_file_prompt_names_both_blocks(schema, capsys):
    main(["agent", "implement", "rooms", "List rooms by name", "--dry-run", "--model", "a",
          "--file", "router.py", "--file", "service.py"])
    prompt = json.loads(capsys.readouterr().out)["messages"][0]["content"]
    assert "2 complete file blocks" in prompt
    assert '<file name="router.py">' in prompt and '<file name="service.py">' in prompt


def test_one_function_becomes_two_validators_in_a_diff(schema, monkeypatch, capsys):
    before = schema.read_text(encoding="utf-8")
    monkeypatch.setattr(agent, "complete", lambda *args: _FUNCTION)
    main(["agent", "repair", "rooms", "Reject blanks", "--validator", "name", "--model", "a"])
    patch = capsys.readouterr().out
    assert patch.count("+    def validate_name") == 2
    assert schema.read_text(encoding="utf-8") == before
    # Exercise only this test's known, literal fixture.
    schema.write_text(validator.render(before, "name", _FUNCTION), encoding="utf-8")
    types = runpy.run_path(str(schema))
    for cls in ("RoomCreate", "RoomUpdate"):
        extra = {} if cls == "RoomCreate" else {"version": 1}
        assert types[cls](name="  room ", **extra).name == "room"
        with pytest.raises(ValueError):
            types[cls](name="  ", **extra)
    assert types["RoomUpdate"](version=1).model_dump(exclude_unset=True) == {"version": 1}


@pytest.mark.parametrize("answer", [
    "def validate(", "def validate(value): pass", _FUNCTION + "other = 1",
    "def validate(value) -> str: return value", "def validate(value): yield 1; return value",
    "@other\n" + _FUNCTION.strip(), "def validate(value):\n    import os\n    return value",
])
def test_invalid_function(schema, answer):
    with pytest.raises(ValueError):
        validator.render(schema.read_text(encoding="utf-8"), "name", answer)


def test_refuse_ambiguous_edits(schema):
    src = schema.read_text(encoding="utf-8")
    for field in ("other", "class", "x.y"):
        with pytest.raises(ValueError):
            validator.render(src, field, _FUNCTION)
    duplicate = src.replace("    name: str", "    name: str\n    name: str", 1)
    for code in (src + "validate_name = 0\n", src.replace("RoomUpdate", "FileUpdate"), src + src, duplicate):
        with pytest.raises(ValueError):
            validator.render(code, "name", _FUNCTION)
    with pytest.raises(ValueError, match="imports"):
        validator.render(src + "\nimport os\n", "name", _FUNCTION)
