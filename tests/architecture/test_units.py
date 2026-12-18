"""Both the generic graph and a manifest derived from real module inspection."""

import json
from pathlib import Path

import pytest
from terp_spec import spec_dir

from terp.cli.units import resolve, swap, validate

fixtures = json.loads((spec_dir() / "unit-manifest.fixtures.json").read_text())
conversation, assistant, recorded, notes, upload, sidebar = fixtures["valid"]
notes = {k: v for k, v in notes.items() if k != "requiredKinds"}


def test_contract_and_graph():
    for item in fixtures["invalid"]:
        with pytest.raises(ValueError, match="Invalid unit"):
            validate(item)
    result = resolve(fixtures["valid"], cut=["notes"])
    assert result == resolve(reversed(fixtures["valid"]), cut=["notes"])
    assert result["omitted"] == {"upload": "missing unit files"}
    assert result["settings"] == {"notes": {}}
    assert result["providers"] == {"assistant@1": "recorded"}
    assert result["order"] == [
        "assistant",
        "recorded",
        "conversation",
        "notes",
        "sidebar",
    ]
    assert result["crossing"] == [["notes", "conversation"], ["sidebar", "notes"]]
    result = resolve(
        [*fixtures["valid"], dict(schemaVersion=1, name="files", kind="capability")]
    )
    assert not result["omitted"] and result["settings"]["upload"] == {"limit": 2}
    assert ["upload", "conversation"] in result["edges"]


@pytest.mark.parametrize(
    ("extra", "message"),
    [
        (dict(assistant, contract="other@1"), "own contract"),
        (dict(assistant, suite="other.check"), "own suite"),
        (dict(conversation, points=["other.composer"]), "prefix"),
        (dict(notes, tables=["note", "other__item"]), "other__item"),
        (dict(notes, legacyTables=["note", "removed"]), "removed"),
        (dict(notes, legacyTables=[]), "note"),
        (dict(notes, tables=["note", "notes__"]), "notes__"),
        (notes, "Duplicate"),
        (dict(recorded, name="alternate"), "Choose one provider"),
        (
            dict(sidebar, name="another", members={"notes": {"visible": True}}),
            "Conflicting",
        ),
        (dict(schemaVersion=1, name="a", kind="module", requires=["a"]), "cycle"),
        (dict(upload, name="mandatory", optional=False), "files"),
        (
            dict(upload, name="other", optional=False, requires=["upload"]),
            "missing unit upload",
        ),
        (
            dict(
                upload,
                name="other",
                optional=False,
                requires=[],
                fills=["conversation.missing"],
            ),
            "point conversation.missing",
        ),
    ],
)
def test_bad_unions(extra, message):
    with pytest.raises(ValueError, match=message):
        resolve([*fixtures["valid"], extra])


def test_transitive_omission_is_reported():
    other = dict(upload, name="other", requires=["upload"])
    assert (
        resolve([*fixtures["valid"], other])["omitted"]["other"]
        == "missing unit upload"
    )
    for subset, reason in [
        ([recorded], "interface assistant@1"),
        ([conversation], "provider of assistant@1"),
    ]:
        with pytest.raises(ValueError, match=reason):
            resolve(subset)
    with pytest.raises(ValueError, match="upload"):
        resolve(fixtures["valid"], cut=["upload"])


@pytest.mark.parametrize("both_legacy", [True, False])
def test_compare_every_recorded_table_with_the_entire_other_input(both_legacy):
    shared = "other__item"
    a = dict(notes, tables=[shared], legacyTables=[shared], requires=[])
    b = dict(a, name="other", legacyTables=[shared] if both_legacy else [])
    for left, right in ((a, b), (b, a)):
        with pytest.raises(ValueError, match="other__item.*notes.*other"):
            resolve([left, right])


def test_conformance_of_both_providers_is_required():
    seen = []

    def run(suite, provider):
        seen.append((suite, provider["name"]))
        return True

    new = dict(recorded, name="alternate")
    result = swap(fixtures["valid"], "recorded", new, run)
    assert seen == [("assistant.events", "recorded"), ("assistant.events", "alternate")]
    assert result["providers"] == {"assistant@1": "alternate"}
    for failed in ["alternate", "recorded"]:
        with pytest.raises(ValueError, match=failed):
            swap(
                fixtures["valid"],
                "recorded",
                new,
                lambda suite, provider: provider["name"] != failed,
            )
    with pytest.raises(ValueError, match="same interfaces"):
        swap(fixtures["valid"], "recorded", dict(new, provides=["assistant@2"]), run)


def test_cli_round_trip(tmp_path, capsys, monkeypatch):
    from terp.cli import main, unit_commands

    paths = []
    for unit in fixtures["valid"]:
        path = tmp_path / (unit["name"] + ".json")
        path.write_text(json.dumps(unit))
        paths.append(str(path))
    main(["unit", "resolve", *paths, "--cut", "notes"])
    assert json.loads(capsys.readouterr().out) == resolve(
        fixtures["valid"], cut=["notes"]
    )
    with pytest.raises(SystemExit, match="missing"):
        main(["unit", "resolve", paths[0]])
    report = {
        "module": "notes",
        "tables": ["note"],
        "migration": {"label": "notes"},
        "authority": [],
        "edges": [
            {
                "kind": "subscription",
                "from": {"module": "origin"},
                "to": {"module": "notes"},
            }
        ],
    }
    monkeypatch.setattr(unit_commands, "inspect_module", lambda root, name: report)
    args = ["unit", "manifest", "notes", "--app-root", str(tmp_path)]
    with pytest.raises(SystemExit, match="Bind"):
        main(args)
    (tmp_path / "registry.py").write_text("LEGACY_TABLES = ('note',)\n")
    report["authority"] = ["registry.py"]
    main(args)
    assert json.loads(capsys.readouterr().out)["requires"] == ["origin"]
    module = tmp_path / "app/modules/notes/module.py"
    module.parent.mkdir(parents=True)
    module.write_text("module = ModuleSpec(name='mismatch')\n")
    with pytest.raises(SystemExit, match="mismatch"):
        main(args)


def test_real_manifest(monkeypatch, tmp_path):
    from terp.cli import footprint, unit_commands
    from terp.cli.decisions import run_python

    monkeypatch.setattr(footprint, "_report", lambda args: args.names)
    assert unit_commands.inspect_module(tmp_path, "notes") == "notes"
    root = Path(__file__).parents[2] / "apps/example"
    done = run_python(
        root, "-c", "from terp.cli import main; main(['unit','manifest','notes'])"
    )
    assert done.returncode == 0, done.stderr
    item = json.loads(done.stdout)
    assert item == dict(
        notes,
        requires=["access", "eventbus"],
        requiredKinds={"access": "capability", "eventbus": "capability"},
        tables=["note"],
    )


def test_conversation_preset_and_ui_use_the_same_plan():
    root = Path(__file__).parents[2] / "packages/frontend/react-core/src"
    preset = Path(__file__).parents[2] / "presets/chat-sidebar"
    fixture = preset / "units"
    manifests = [
        json.loads(p.read_bytes())
        for p in fixture.glob("*.json")
    ]
    plan = resolve(manifests)
    assert plan == json.loads((preset / "plan.json").read_bytes())
    assert plan["omitted"] == {"attachment": "missing unit files"}
    assert plan["placements"]["conversation.composer"] == ["message_queue"]
    with_files = resolve(
        [*manifests, dict(schemaVersion=1, kind="capability", name="files")]
    )
    assert "attachment" in with_files["placements"]["conversation.composer"]
    assert not with_files["omitted"]
    wrong_kind = resolve(
        [*manifests, dict(schemaVersion=1, kind="module", name="files")]
    )
    assert wrong_kind["omitted"] == {
        "attachment": "missing capability files (found module)"
    }
    source = (root / "conversations" / "conversationRun.ts").read_text()
    assert "import " not in source


def test_settings_are_compared_as_json_including_nested_booleans():
    first = dict(sidebar, members={"notes": {"visible": [True], "limit": 2}})
    other = dict(sidebar, name="also", members={"notes": {"limit": 2, "visible": [1]}})
    units = fixtures["valid"][:-1]
    for pair in [(first, other), (other, first)]:
        with pytest.raises(ValueError, match="Conflicting preset settings for 'notes'"):
            resolve([*units, *pair])
    other["members"]["notes"]["visible"] = [True]
    assert (
        resolve([*units, other, first])["settings"]["notes"]
        == first["members"]["notes"]
    )


@pytest.mark.parametrize(
    "source,issue",
    [
        ('{"name":"old","schemaVersion":1,"kind":"module","name":"new"}', "Duplicate"),
        (
            '{"schemaVersion":1,"kind":"preset","name":"x","members":{"a":{"max":NaN}}}',
            "JSON",
        ),
        (
            '{"schemaVersion":1,"kind":"preset","name":"x","members":{"a":{"max":1e9999}}}',
            "JSON",
        ),
        (
            '{"schemaVersion":1,"kind":"preset","name":"x","members":{"a":{"limit":1,"limit":2}}}',
            "Duplicate",
        ),
        ("[]", "object"),
    ],
)
def test_cli_refuses_ambiguous_documents(tmp_path, source, issue):
    from terp.cli import main

    path = tmp_path / "module.json"
    path.write_text(source)
    with pytest.raises(SystemExit, match=issue):
        main(["unit", "resolve", str(path)])


def test_order_does_not_depend_on_the_order_of_input_files():
    from itertools import permutations

    expected = resolve(fixtures["valid"], cut=["conversation", "sidebar"])
    for ordered in permutations(fixtures["valid"]):
        assert resolve(ordered, cut=["sidebar", "conversation"]) == expected


def test_expected_dependency_kind_prevents_an_unrelated_module_satisfying_a_capability():
    item = dict(upload, requiredKinds={"files": "capability"})
    files = dict(schemaVersion=1, name="files", kind="module")
    graph = [conversation, assistant, recorded, files]
    assert resolve([*graph, item])["omitted"] == {
        "upload": "missing capability files (found module)"
    }
    with pytest.raises(ValueError, match="capability files"):
        resolve([*graph, dict(item, optional=False)])
    real = dict(files, kind="capability")
    assert ["upload", "files"] in resolve([*graph[:-1], real, item])["edges"]
    with pytest.raises(ValueError, match="requires"):
        validate(dict(item, requires=[]))
    with pytest.raises(ValueError, match="Invalid unit"):
        validate(dict(item, requiredKinds={"files": "not_a_kind"}))
