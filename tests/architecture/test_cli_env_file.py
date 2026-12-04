"""``terp env`` — the inner loop's own command over ``.app.env``.

Both halves of the platform had a values story for a *deployed* environment and
neither had one for the machine the code is written on: the documented route was
``cp .app.env.example .app.env`` plus a text editor, and the only seam was a
hand-maintained file. These assertions hold the two rules that make the command a
seam rather than a shortcut — the manifest is the allow-list, and a secret's value
is never printed — plus the parity with ``env-seams`` that makes the example file
generated rather than maintained.
"""

from __future__ import annotations

import json
import pathlib
import sys

import pytest

_REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(_REPO_ROOT / "packages" / "backend" / "cli" / "src"))

from terp.cli import main
from terp.cli.envfile import MASKED, run_env_command
from terp.cli.envseams import run_env_seams_check

_MANIFEST = {
    "type": "object",
    "properties": {
        "VENDOR_API_URL": {
            "type": "string",
            "title": "Where the vendor API lives",
            "default": "http://api:8000",
            "resolvedBy": "container",
        },
        "VENDOR_TOKEN": {"type": "string", "format": "secret"},
    },
    "required": [],
}


def _project(tmp_path: pathlib.Path, manifest: dict | str | None = None) -> pathlib.Path:
    if manifest is not None:
        body = manifest if isinstance(manifest, str) else json.dumps(manifest)
        (tmp_path / "environment.schema.json").write_text(body, encoding="utf-8")
    return tmp_path


def _env(root: pathlib.Path) -> str:
    return (root / ".app.env").read_text(encoding="utf-8")


# --------------------------------------------------------------------------- #
# the manifest is the allow-list
# --------------------------------------------------------------------------- #
def test_an_undeclared_name_is_refused(tmp_path: pathlib.Path) -> None:
    """A value under a name the manifest does not declare reaches no deployed
    environment: a deploy tool renders declarations and nothing else. Writing it
    silently would be the local file quietly disagreeing with every other one."""
    root = _project(tmp_path, _MANIFEST)
    with pytest.raises(SystemExit, match="not declared"):
        run_env_command(action="set", root=str(root), names=["SNEAKY=1"])
    assert not (root / ".app.env").exists(), "a refusal writes nothing at all"


def test_declare_makes_the_name_real_in_the_same_breath(
    tmp_path: pathlib.Path,
) -> None:
    """The difference between a guard and an obstacle: the one flag that turns a
    refusal into a declaration, so the manifest and the file stay in step."""
    root = _project(tmp_path, _MANIFEST)
    run_env_command(action="set", root=str(root), names=["SNEAKY=1"], declare=True)

    manifest = json.loads((root / "environment.schema.json").read_text(encoding="utf-8"))
    assert manifest["properties"]["SNEAKY"] == {"type": "string"}
    assert "SNEAKY=1" in _env(root)
    # ...and it leaves the declarations that were already there alone.
    assert "VENDOR_API_URL" in manifest["properties"]


def test_a_manifest_the_reader_refuses_stops_everything(
    tmp_path: pathlib.Path,
) -> None:
    """A deploy tool's reader fails closed on the WHOLE file, so a manifest with
    one defect declares nothing at all. Editing values against it would be
    arranging furniture in a house with no walls."""
    root = _project(tmp_path, '{"properties": {"lower_case": {"type": "string"}}}')
    with pytest.raises(SystemExit, match="not usable as written"):
        run_env_command(action="list", root=str(root))


# --------------------------------------------------------------------------- #
# a secret's value is never printed
# --------------------------------------------------------------------------- #
def test_a_secret_is_masked_on_the_way_in_and_on_the_way_out(
    tmp_path: pathlib.Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """`"format": "secret"` means the value belongs in a sealed store or the
    developer's own file — not in terminal scrollback, a screen share or a CI log.
    It still has to REACH the file, which is the distinction being tested."""
    root = _project(tmp_path, _MANIFEST)
    run_env_command(action="set", root=str(root), names=["VENDOR_TOKEN=sk-live-abc"])
    written = capsys.readouterr().out
    assert MASKED in written and "sk-live-abc" not in written

    run_env_command(action="list", root=str(root))
    listed = capsys.readouterr().out
    assert MASKED in listed and "sk-live-abc" not in listed

    assert "sk-live-abc" in _env(root), (
        "the value must still be delivered — .app.env is gitignored, the terminal is not"
    )


def test_a_plain_value_is_shown(tmp_path: pathlib.Path, capsys) -> None:
    root = _project(tmp_path, _MANIFEST)
    run_env_command(action="set", root=str(root), names=["VENDOR_API_URL=http://api:9000"])
    run_env_command(action="list", root=str(root))
    assert "http://api:9000" in capsys.readouterr().out


# --------------------------------------------------------------------------- #
# init / unset / check
# --------------------------------------------------------------------------- #
def test_the_live_file_is_written_owner_only(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`.app.env` holds real secret values, so it is not left world-readable.

    Every other file in this seam is safe at default permissions: the example is
    committed with its secrets blank, and a deployed environment keeps its values
    in a sealed store. This one holds the developer's actual credentials, and the
    deploy path already writes the same content owner-only — a local file readable
    by every other account on the machine is the weaker default for the more
    sensitive copy.

    The mode is asserted two ways on purpose. Recording the ``chmod`` call proves
    the code asks for owner-only on EVERY platform, which is the part that can
    regress; reading the mode back proves the ask lands, but only where the OS has
    the bits to answer with. Windows' ``chmod`` only toggles the read-only flag, so
    a 0o600 file still reports 0o666 there — asserting the mode alone would make
    this test silently vacuous on the machine much of this code is written on.
    """
    root = _project(tmp_path, _MANIFEST)
    asked: list[tuple[str, int]] = []
    real_chmod = pathlib.Path.chmod

    def recording_chmod(self: pathlib.Path, mode: int, **kwargs: object) -> None:
        asked.append((self.name, mode))
        real_chmod(self, mode, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(pathlib.Path, "chmod", recording_chmod)

    run_env_command(action="set", root=str(root), names=["VENDOR_TOKEN=live-secret"])
    assert (".app.env", 0o600) in asked

    path = root / ".app.env"
    assert path.is_file()
    if sys.platform != "win32":
        assert path.stat().st_mode & 0o777 == 0o600

    # And it stays owner-only when a later write replaces the file.
    asked.clear()
    run_env_command(action="unset", root=str(root), names=["VENDOR_TOKEN"])
    assert (".app.env", 0o600) in asked


def test_init_writes_the_declarations_with_their_defaults(
    tmp_path: pathlib.Path, capsys
) -> None:
    root = _project(tmp_path, _MANIFEST)
    run_env_command(action="init", root=str(root))
    body = _env(root)
    assert "VENDOR_API_URL=http://api:8000" in body
    assert "VENDOR_TOKEN=" in body, "a secret gets its name, never a default"
    assert "VENDOR_TOKEN" in capsys.readouterr().out, "and is named as still to fill in"


def test_init_writes_a_number_default_as_its_text(tmp_path: pathlib.Path) -> None:
    """A default is read as its text, so it starts the file as written: converted, ``1E400``
    would start it as ``inf``."""
    root = _project(
        tmp_path,
        '{"type": "object", "properties": {"SOME_RATIO": {"type": "string", "default": 0.5}, '
        '"SOME_CEILING": {"type": "string", "default": 1E400}}, "required": []}',
    )
    run_env_command(action="init", root=str(root))
    assert "SOME_RATIO=0.5" in _env(root)
    assert "SOME_CEILING=1E400" in _env(root)


def test_init_refuses_to_clobber_an_existing_file(tmp_path: pathlib.Path) -> None:
    root = _project(tmp_path, _MANIFEST)
    (root / ".app.env").write_text("VENDOR_API_URL=mine\n", encoding="utf-8")
    with pytest.raises(SystemExit, match="already exists"):
        run_env_command(action="init", root=str(root))
    assert _env(root) == "VENDOR_API_URL=mine\n"


def test_unset_reports_what_was_not_there(tmp_path: pathlib.Path, capsys) -> None:
    root = _project(tmp_path, _MANIFEST)
    run_env_command(action="set", root=str(root), names=["VENDOR_API_URL=x"])
    capsys.readouterr()
    run_env_command(action="unset", root=str(root), names=["VENDOR_API_URL", "ABSENT"])
    assert "not set anyway: ABSENT" in capsys.readouterr().out
    assert "VENDOR_API_URL" not in _env(root)


def test_check_names_both_directions_of_disagreement(
    tmp_path: pathlib.Path, capsys
) -> None:
    root = _project(tmp_path, _MANIFEST)
    (root / ".app.env").write_text("VENDOR_API_URL=x\nSTRAY=1\n", encoding="utf-8")
    assert run_env_command(action="check", root=str(root)) == 1
    out = capsys.readouterr().out
    assert "VENDOR_TOKEN: declared but not set" in out
    assert "STRAY" in out and "reaches no deployed environment" in out


def test_a_file_the_parser_cannot_read_is_never_rewritten(
    tmp_path: pathlib.Path,
) -> None:
    """Rewriting from a partial parse would silently drop whatever failed, which
    is the class of bug this whole seam exists to remove."""
    root = _project(tmp_path, _MANIFEST)
    broken = 'VENDOR_API_URL="unterminated\n'
    (root / ".app.env").write_text(broken, encoding="utf-8")
    with pytest.raises(SystemExit, match="cannot be read"):
        run_env_command(action="set", root=str(root), names=["VENDOR_API_URL=x"])
    assert _env(root) == broken


# --------------------------------------------------------------------------- #
# the generator half of the env-seams parity check
# --------------------------------------------------------------------------- #
def test_example_satisfies_the_check_that_demands_it(tmp_path: pathlib.Path) -> None:
    """The point of `example`: an app satisfies the parity check by running a
    command instead of hand-maintaining a third file."""
    root = _project(tmp_path, _MANIFEST)
    assert run_env_seams_check(root)[0] == 1, "no example file yet, so env-seams is red"

    run_env_command(action="example", root=str(root))

    exit_code, output = run_env_seams_check(root)
    assert exit_code == 0, output


def test_a_generated_example_never_carries_a_secret_value(
    tmp_path: pathlib.Path,
) -> None:
    """This file is committed. The name tells a reader what to supply; supplying
    it here would put the credential in git."""
    root = _project(tmp_path, _MANIFEST)
    run_env_command(action="set", root=str(root), names=["VENDOR_TOKEN=sk-live-abc"])
    run_env_command(action="example", root=str(root))

    example = (root / ".app.env.example").read_text(encoding="utf-8")
    assert "sk-live-abc" not in example
    assert "VENDOR_TOKEN=" in example
    assert "VENDOR_API_URL=http://api:8000" in example, "a default is a helpful example"


def test_env_is_not_in_any_verify_profile() -> None:
    """`env-seams` already gates the seam; this is a developer's command, and a
    gate that edits your files is not a gate."""
    from terp.cli.verify import PROFILES

    for profile, checks in PROFILES.items():
        for check in checks:
            assert not check.command.startswith("terp env "), f"{profile}/{check.id}"


def test_the_cli_exposes_every_subcommand(tmp_path: pathlib.Path) -> None:
    root = _project(tmp_path, _MANIFEST)
    with pytest.raises(SystemExit) as excinfo:
        main(["env", "init", "--root", str(root)])
    assert excinfo.value.code == 0
    assert (root / ".app.env").is_file()


# --------------------------------------------------------------------------- #
# what the first review of this command found
# --------------------------------------------------------------------------- #
def test_required_is_read_from_the_document_not_the_property(
    tmp_path: pathlib.Path, capsys
) -> None:
    """The dialect puts required names in a DOCUMENT-level array. Reading them off
    each property meant `check` never reported a required-and-empty variable and
    exited 0 — a green for the one thing it exists to catch."""
    root = _project(
        tmp_path,
        {
            "type": "object",
            "properties": {"VENDOR_API_URL": {"type": "string"}},
            "required": ["VENDOR_API_URL"],
        },
    )
    (root / ".app.env").write_text("VENDOR_API_URL=\n", encoding="utf-8")

    assert run_env_command(action="check", root=str(root)) == 1
    assert "required by the manifest and empty" in capsys.readouterr().out


def test_example_refuses_an_unusable_manifest(tmp_path: pathlib.Path) -> None:
    """An unusable manifest declares NOTHING, so rendering from it would replace
    the committed example with a header and report success — the loudest possible
    way to lose a file."""
    root = _project(tmp_path, '{"properties": {"lower_case": {"type": "string"}}}')
    (root / ".app.env.example").write_text("KEEP=me\n", encoding="utf-8")

    with pytest.raises(SystemExit, match="not usable as written"):
        run_env_command(action="example", root=str(root))

    assert (root / ".app.env.example").read_text(encoding="utf-8") == "KEEP=me\n"


@pytest.mark.parametrize(
    ("name", "reason"),
    [
        ("SECRET_KEY", "platform-owned"),
        ("lower_case", "UPPER_SNAKE"),
        ("VITE_THING", "build-time"),
    ],
)
def test_declare_will_not_brick_the_manifest(
    tmp_path: pathlib.Path, name: str, reason: str
) -> None:
    """`--declare` writes to the file whose reader fails closed on the WHOLE file.
    One name it refuses and every declaration is dropped, the app's secrets
    included. A convenience flag that can do that is not a convenience."""
    root = _project(tmp_path, _MANIFEST)
    before = (root / "environment.schema.json").read_text(encoding="utf-8")

    with pytest.raises(SystemExit, match=reason):
        run_env_command(
            action="set", root=str(root), names=[f"{name}=x"], declare=True
        )

    assert (root / "environment.schema.json").read_text(encoding="utf-8") == before


def test_a_generated_example_quotes_the_way_the_live_file_does(
    tmp_path: pathlib.Path,
) -> None:
    """A default containing ` #` would otherwise be truncated the moment the
    example is copied to .app.env, and a non-string default would render as
    Python's `True`."""
    root = _project(
        tmp_path,
        {
            "type": "object",
            "properties": {
                "TRICKY": {"type": "string", "default": "keep # this"},
                "FLAGGED": {"type": "boolean", "default": True},
            },
            "required": [],
        },
    )
    run_env_command(action="example", root=str(root))

    example = (root / ".app.env.example").read_text(encoding="utf-8")
    assert 'TRICKY="keep # this"' in example
    assert "FLAGGED=True" in example

    # ...and copying it through is lossless.
    from terp.cli.envseams import parse_dotenv

    values, problems = parse_dotenv(example)
    assert problems == []
    assert values["TRICKY"] == "keep # this"


def test_a_multi_line_value_round_trips_instead_of_blocking(
    tmp_path: pathlib.Path,
) -> None:
    """A certificate or a private key is the ordinary case here, and `parse_dotenv`
    legitimately produces such a value from a quoted escape. Refusing it on write
    would make a file this tool can READ one it will not touch, permanently."""
    from terp.cli.envseams import parse_dotenv

    root = _project(
        tmp_path,
        {
            "type": "object",
            "properties": {"PEM_KEY": {"type": "string", "format": "secret"}},
            "required": [],
        },
    )
    secret_key = "-----BEGIN\nMIIB-----"
    run_env_command(action="set", root=str(root), names=[f"PEM_KEY={secret_key}"])

    values, problems = parse_dotenv(_env(root))
    assert problems == [] and values["PEM_KEY"] == secret_key

    # ...and the file stays workable afterwards, which is the half that bit.
    run_env_command(action="set", root=str(root), names=["PEM_KEY=plain"])
    assert parse_dotenv(_env(root))[0]["PEM_KEY"] == "plain"


def test_a_null_default_is_empty_not_the_string_none(
    tmp_path: pathlib.Path, capsys
) -> None:
    """`str(None)` is "None", which is truthy — so it would read as "already filled
    in" in the still-to-fill list and keep `check` green on a variable nobody set."""
    root = _project(
        tmp_path,
        {
            "type": "object",
            "properties": {"OPT": {"type": "string", "default": None}},
            "required": [],
        },
    )
    run_env_command(action="init", root=str(root))
    assert "OPT=None" not in _env(root)
    assert "OPT" in capsys.readouterr().out, "and it is named as still to fill in"

    run_env_command(action="example", root=str(root))
    assert "OPT=None" not in (root / ".app.env.example").read_text(encoding="utf-8")


def test_example_refuses_to_wipe_a_committed_file_with_nothing(
    tmp_path: pathlib.Path,
) -> None:
    """`manifest_findings` is empty for a manifest that is merely ABSENT, so the
    usability guard does not cover this — and this command overwrites a COMMITTED
    file. Replacing it with a header and reporting success is the loudest possible
    way to lose it."""
    root = _project(tmp_path, {"type": "object", "properties": {}, "required": []})
    (root / ".app.env.example").write_text("KEEP=me\n", encoding="utf-8")

    with pytest.raises(SystemExit, match="declares no variables"):
        run_env_command(action="example", root=str(root))
    assert (root / ".app.env.example").read_text(encoding="utf-8") == "KEEP=me\n"

    # ...and the same when there is no manifest at all.
    (root / "environment.schema.json").unlink()
    with pytest.raises(SystemExit, match="declares no variables"):
        run_env_command(action="example", root=str(root))
    assert (root / ".app.env.example").read_text(encoding="utf-8") == "KEEP=me\n"


# --------------------------------------------------------------------------- #
# the paths a person actually hits by mistake
# --------------------------------------------------------------------------- #
def test_a_manifest_with_no_required_array_asks_for_nothing(
    tmp_path: pathlib.Path,
) -> None:
    """`required` is optional, and an unreadable or absent manifest asks for
    nothing rather than raising — `check` still has the file to report on."""
    from terp.cli.envfile import _required_names

    assert _required_names(tmp_path) == set(), "no manifest at all"
    (tmp_path / "environment.schema.json").write_text("{ not json", encoding="utf-8")
    assert _required_names(tmp_path) == set(), "unreadable"
    (tmp_path / "environment.schema.json").write_text(
        '{"properties": {}, "required": "NOPE"}', encoding="utf-8"
    )
    assert _required_names(tmp_path) == set(), "not a list"


def test_declare_creates_the_manifest_when_there_is_none(
    tmp_path: pathlib.Path,
) -> None:
    """An app that has not declared anything yet still gets a first variable."""
    run_env_command(
        action="set", root=str(tmp_path), names=["FIRST=1"], declare=True
    )
    manifest = json.loads(
        (tmp_path / "environment.schema.json").read_text(encoding="utf-8")
    )
    assert manifest["properties"]["FIRST"] == {"type": "string"}
    assert "FIRST=1" in _env(tmp_path)


def test_declare_writes_every_number_back_as_it_was_written(tmp_path: pathlib.Path) -> None:
    """`--declare` rewrites the manifest. Converted and written back, ``1E400`` would come out
    as ``Infinity``, which the verdict refuses and no JSON reader takes, and an integer longer
    than Python converts would stop the command; each number keeps its text instead, and the
    rest of the file is written as it always was."""
    from terp.cli.envfindings import manifest_findings

    numbers = ["1E400", "-0", "1e3", "1.0", "0.5", "7" * 4301]
    # A title and a key beyond ASCII (made with chr, so this file holds no such character), and
    # an empty object and an empty list, each written as json.dumps(indent=2) writes them.
    titled = {"type": "string", "title": "Wh" + chr(0xE9) + "re the vendor API lives " + chr(0x1F600)}
    manifest = {
        **_MANIFEST,
        "properties": {**_MANIFEST["properties"], "VENDOR_API_URL": {**_MANIFEST["properties"]["VENDOR_API_URL"], **titled}},
        "$r" + chr(0xE9) + "f": {},
        "$none": [],
    }
    body = json.dumps(manifest, ensure_ascii=False)[:-1] + ', "$comment": [' + ", ".join(numbers) + "]}"
    root = _project(tmp_path, body)
    run_env_command(action="set", root=str(root), names=["SNEAKY=1"], declare=True)

    # What json.dumps(indent=2) writes for the declared document, with each number's own text
    # where a placeholder stands.
    declared = {
        **manifest,
        "properties": {**manifest["properties"], "SNEAKY": {"type": "string"}},
        "$comment": [f"number-{index}" for index in range(len(numbers))],
    }
    expected = json.dumps(declared, indent=2) + "\n"
    for index, number in enumerate(numbers):
        expected = expected.replace(f'"number-{index}"', number)
    assert (root / "environment.schema.json").read_text(encoding="utf-8") == expected
    assert manifest_findings(root) == []
    assert "SNEAKY=1" in _env(root)


def test_the_required_names_are_read_past_a_number_python_cannot_convert(tmp_path: pathlib.Path) -> None:
    from terp.cli.envfile import _required_names

    (tmp_path / "environment.schema.json").write_text(
        '{"type": "object", "properties": {"MY_VAR": {"type": "string"}}, "required": ["MY_VAR"], '
        '"$comment": ' + "7" * 4301 + "}",
        encoding="utf-8",
    )
    assert _required_names(tmp_path) == {"MY_VAR"}
    (tmp_path / "environment.schema.json").write_text("[" * 100_000, encoding="utf-8")
    assert _required_names(tmp_path) == set(), "nested past Python's reader: nothing, not a traceback"


def test_declare_refuses_to_exceed_the_dialect_limit(tmp_path: pathlib.Path) -> None:
    """The reader drops the WHOLE file past the property cap, so adding the one
    that crosses it would cost every declaration already there."""
    from terp.cli.envschema import MAX_PROPERTIES

    properties = {f"VAR_{index}": {"type": "string"} for index in range(MAX_PROPERTIES)}
    root = _project(
        tmp_path, {"type": "object", "properties": properties, "required": []}
    )
    with pytest.raises(SystemExit, match="over the dialect's limit"):
        run_env_command(
            action="set", root=str(root), names=["ONE_TOO_MANY=1"], declare=True
        )


def test_an_unknown_action_is_refused(tmp_path: pathlib.Path) -> None:
    root = _project(tmp_path, _MANIFEST)
    with pytest.raises(SystemExit, match="unknown action"):
        run_env_command(action="frobnicate", root=str(root))


def test_set_and_unset_need_something_to_do(tmp_path: pathlib.Path) -> None:
    root = _project(tmp_path, _MANIFEST)
    with pytest.raises(SystemExit, match="expected NAME=value"):
        run_env_command(action="set", root=str(root), names=["JUST_A_NAME"])
    with pytest.raises(SystemExit, match="nothing to set"):
        run_env_command(action="set", root=str(root), names=[])
    with pytest.raises(SystemExit, match="nothing to unset"):
        run_env_command(action="unset", root=str(root), names=[])


def test_init_needs_something_to_write(tmp_path: pathlib.Path) -> None:
    root = _project(tmp_path, {"type": "object", "properties": {}, "required": []})
    with pytest.raises(SystemExit, match="nothing to"):
        run_env_command(action="init", root=str(root))


def test_list_says_so_when_there_is_nothing_at_all(
    tmp_path: pathlib.Path, capsys
) -> None:
    root = _project(tmp_path, {"type": "object", "properties": {}, "required": []})
    assert run_env_command(action="list", root=str(root)) == 0
    assert "declares nothing" in capsys.readouterr().out


def test_list_names_a_value_that_reaches_no_environment(
    tmp_path: pathlib.Path, capsys
) -> None:
    root = _project(tmp_path, _MANIFEST)
    (root / ".app.env").write_text("STRAY=1\n", encoding="utf-8")
    run_env_command(action="list", root=str(root))
    assert "not declared" in capsys.readouterr().out


def test_check_is_green_on_an_app_that_agrees_with_its_manifest(
    tmp_path: pathlib.Path, capsys
) -> None:
    root = _project(tmp_path, _MANIFEST)
    run_env_command(
        action="set",
        root=str(root),
        names=["VENDOR_API_URL=http://api:8000", "VENDOR_TOKEN=x"],
    )
    capsys.readouterr()
    assert run_env_command(action="check", root=str(root)) == 0
    assert "supplies every declared variable" in capsys.readouterr().out


# --------------------------------------------------------------------------- #
# the per-service render
#
# A declaration scoped with "services" is rendered into `.app.<service>.env`, which only
# the services that forward that file ever see. The routing rule is `rendered_files`, and
# it is shared with `env-seams` on purpose: the checker asks it which file a value has to
# arrive through and the renderer asks it which file to write into, so a second copy of
# that answer would be the "rendered into one file, forwarded from another" failure with
# the disagreement inside one repository instead of between two.
# --------------------------------------------------------------------------- #
_SCOPED_MANIFEST = {
    "type": "object",
    "properties": {
        "SHARED_URL": {"type": "string", "default": "http://api:8000"},
        "SYNC_PASSWORD": {"type": "string", "format": "secret", "services": ["worker"]},
        "BOTH_TOKEN": {"type": "string", "format": "secret", "services": ["worker", "beat"]},
    },
    "required": [],
}


def _files(root: pathlib.Path) -> dict[str, str]:
    """Every rendered env file present, by name."""
    return {
        path.name: path.read_text(encoding="utf-8")
        for path in sorted(root.glob(".app*.env"))
    }


def test_init_writes_one_file_per_service_plus_the_shared_one(
    tmp_path: pathlib.Path,
) -> None:
    root = _project(tmp_path, _SCOPED_MANIFEST)

    assert run_env_command(action="init", root=str(root)) == 0

    written = _files(root)
    assert set(written) == {".app.env", ".app.worker.env", ".app.beat.env"}
    # Each name lands in the file(s) it is routed to, and in no others. The negative
    # half is the point of the field: a credential in the shared file is a credential
    # every backend service reads.
    assert "SHARED_URL=http://api:8000" in written[".app.env"]
    assert "SYNC_PASSWORD" not in written[".app.env"]
    assert "SYNC_PASSWORD=" in written[".app.worker.env"]
    assert "SYNC_PASSWORD" not in written[".app.beat.env"]
    # Scoped to two services, so it exists twice: compose forwards one file per service.
    assert "BOTH_TOKEN=" in written[".app.worker.env"]
    assert "BOTH_TOKEN=" in written[".app.beat.env"]
    assert "BOTH_TOKEN" not in written[".app.env"]


def test_init_refuses_when_any_target_already_exists_and_names_it(
    tmp_path: pathlib.Path,
) -> None:
    """A partial init would re-render half a seam whose other half is filled in by hand,
    and the surviving file is exactly where the secrets are."""
    root = _project(tmp_path, _SCOPED_MANIFEST)
    (root / ".app.worker.env").write_text("SYNC_PASSWORD=mine\n", encoding="utf-8")

    with pytest.raises(SystemExit, match="app.worker.env already exists"):
        run_env_command(action="init", root=str(root))

    # Nothing else was written: the refusal lands before the first write, not between
    # them, so there is no half-rendered seam to reason about afterwards.
    assert set(_files(root)) == {".app.worker.env"}


def test_a_scoped_value_is_set_in_its_service_file_not_the_shared_one(
    tmp_path: pathlib.Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root = _project(tmp_path, _SCOPED_MANIFEST)
    run_env_command(action="init", root=str(root))
    capsys.readouterr()

    run_env_command(action="set", root=str(root), names=["SYNC_PASSWORD=hunter2"])

    written = _files(root)
    assert "SYNC_PASSWORD=hunter2" in written[".app.worker.env"]
    assert "hunter2" not in written[".app.env"]
    out = capsys.readouterr().out
    # A declared secret, so the echo is masked and names the file instead of the value.
    assert "hunter2" not in out
    assert MASKED in out
    assert ".app.worker.env" in out


def test_setting_a_two_service_name_writes_both_files(
    tmp_path: pathlib.Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root = _project(tmp_path, _SCOPED_MANIFEST)
    run_env_command(action="init", root=str(root))
    capsys.readouterr()

    run_env_command(action="set", root=str(root), names=["BOTH_TOKEN=abc"])

    written = _files(root)
    assert "BOTH_TOKEN=abc" in written[".app.worker.env"]
    assert "BOTH_TOKEN=abc" in written[".app.beat.env"]


def test_setting_a_shared_name_reads_exactly_as_it_did(
    tmp_path: pathlib.Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The file is named only when it is not the shared one, so an app that scopes
    nothing sees no new output from a command it was already using."""
    root = _project(tmp_path, _SCOPED_MANIFEST)
    run_env_command(action="init", root=str(root))
    capsys.readouterr()

    run_env_command(action="set", root=str(root), names=["SHARED_URL=http://api:9000"])

    assert capsys.readouterr().out.strip() == "SHARED_URL=http://api:9000"


def test_unset_removes_the_value_from_every_file_holding_it(
    tmp_path: pathlib.Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """An unset whose value survives in one file is a credential the developer believes
    they have deleted."""
    root = _project(tmp_path, _SCOPED_MANIFEST)
    run_env_command(action="init", root=str(root))
    run_env_command(action="set", root=str(root), names=["BOTH_TOKEN=abc"])
    capsys.readouterr()

    run_env_command(action="unset", root=str(root), names=["BOTH_TOKEN"])

    written = _files(root)
    assert "BOTH_TOKEN" not in written[".app.worker.env"]
    assert "BOTH_TOKEN" not in written[".app.beat.env"]
    assert "removed 1 of 1" in capsys.readouterr().out


def test_check_judges_each_name_against_its_own_file(
    tmp_path: pathlib.Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """A shared name is not missing from the worker's file: nothing routes it there.

    Without the per-file judgement a correctly scoped app reads as broken in proportion
    to how many services it has, which would make the field unusable in practice.
    """
    root = _project(tmp_path, _SCOPED_MANIFEST)
    run_env_command(action="init", root=str(root))
    run_env_command(
        action="set", root=str(root), names=["SYNC_PASSWORD=x", "BOTH_TOKEN=y"]
    )
    capsys.readouterr()

    assert run_env_command(action="check", root=str(root)) == 0
    out = capsys.readouterr().out
    assert "supplies every declared variable" in out
    assert "SHARED_URL" not in out


def test_check_names_the_file_an_empty_required_value_is_missing_from(
    tmp_path: pathlib.Path, capsys: pytest.CaptureFixture[str]
) -> None:
    manifest = dict(_SCOPED_MANIFEST, required=["SYNC_PASSWORD"])
    root = _project(tmp_path, manifest)
    run_env_command(action="init", root=str(root))
    capsys.readouterr()

    assert run_env_command(action="check", root=str(root)) == 1
    out = capsys.readouterr().out
    assert "SYNC_PASSWORD: required by the manifest and empty here" in out
    assert ".app.worker.env" in out


def test_check_holds_the_loop_to_what_the_loop_needs(
    tmp_path: pathlib.Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """ADR 0180: `.app.env` is the development loop's file. A value only a deployment
    needs is not missing here, however empty; one the loop needs by name is."""
    manifest = {
        "type": "object",
        "properties": {
            "JOB_SYSTEM_ACTOR_ID": {"type": "string", "requiredIn": ["production"]},
            "LOCAL_ONLY": {"type": "string", "requiredIn": ["local"]},
        },
        "required": [],
    }
    root = _project(tmp_path, manifest)
    run_env_command(action="init", root=str(root))
    capsys.readouterr()

    assert run_env_command(action="check", root=str(root)) == 1
    out = capsys.readouterr().out
    assert "LOCAL_ONLY: required by the manifest and empty here" in out
    assert "JOB_SYSTEM_ACTOR_ID: required" not in out


def test_list_groups_by_file_only_when_there_is_more_than_one(
    tmp_path: pathlib.Path, capsys: pytest.CaptureFixture[str]
) -> None:
    scoped = tmp_path / "scoped"
    scoped.mkdir()
    _project(scoped, _SCOPED_MANIFEST)
    run_env_command(action="init", root=str(scoped))
    capsys.readouterr()
    run_env_command(action="list", root=str(scoped))
    grouped = capsys.readouterr().out
    assert ".app.worker.env" in grouped
    assert ".app.beat.env" in grouped

    plain = tmp_path / "plain"
    plain.mkdir()
    _project(plain, _MANIFEST)
    run_env_command(action="init", root=str(plain))
    capsys.readouterr()
    run_env_command(action="list", root=str(plain))
    # One file, so no heading: the grouping answers a question a single-file app never
    # asked, and furniture in front of an unchanged list is a regression in output.
    assert ".app.env" not in capsys.readouterr().out


def test_the_example_file_stays_one_file_for_a_scoped_app(
    tmp_path: pathlib.Path,
) -> None:
    """The committed template is the file a HUMAN maintains; the split is a rendering
    concern. A template per service multiplies what is maintained for no new statement."""
    root = _project(tmp_path, _SCOPED_MANIFEST)

    assert run_env_command(action="example", root=str(root)) == 0

    assert sorted(p.name for p in root.glob(".app*.example")) == [".app.env.example"]
    example = (root / ".app.env.example").read_text(encoding="utf-8")
    for name in ("SHARED_URL", "SYNC_PASSWORD", "BOTH_TOKEN"):
        assert name in example
    # Still blank for the declared secret, which is the rule that makes one committed
    # file safe to carry a scoped name at all.
    assert "SYNC_PASSWORD=\n" in example


def test_init_says_nothing_to_fill_in_when_every_default_is_supplied(
    tmp_path: pathlib.Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """A manifest of fully-defaulted, non-secret declarations is ready as written.

    The "still to fill in" line is the one piece of `init` output that is advice rather
    than a fact, so printing it with nothing after the colon would send a reader looking
    for work that does not exist.
    """
    root = _project(
        tmp_path,
        {
            "type": "object",
            "properties": {
                "SHARED_URL": {"type": "string", "default": "http://api:8000"},
                "POLL_SECONDS": {"type": "string", "default": "5"},
            },
            "required": [],
        },
    )

    assert run_env_command(action="init", root=str(root)) == 0

    out = capsys.readouterr().out
    assert "wrote .app.env with 2 declared variable(s)" in out
    assert "still to fill in" not in out


# --------------------------------------------------------------------------- #
# the files this seam has a stake in, which is not the same set as the manifest's
#
# Reading only the files the DECLARATIONS imply makes every value the manifest does not
# route invisible -- and those are the ones `check` exists to find. Three shapes of that,
# each of which the first version of the multi-file rewrite got wrong.
# --------------------------------------------------------------------------- #
def test_a_stray_value_is_reported_when_every_declaration_is_scoped(
    tmp_path: pathlib.Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """`.app.env` is read ALWAYS, not only when something is routed to it.

    An app whose declarations are all scoped routes nothing to the shared file, so a
    version that read only the routed files reported this app as clean while an
    undeclared value -- in practice a misspelling of a declared name -- sat in it.
    """
    root = _project(
        tmp_path,
        {
            "type": "object",
            "properties": {
                "SYNC_PASSWORD": {
                    "type": "string",
                    "format": "secret",
                    "services": ["worker"],
                }
            },
            "required": [],
        },
    )
    (root / ".app.worker.env").write_text("SYNC_PASSWORD=x\n", encoding="utf-8")
    (root / ".app.env").write_text("SYNC_PASWORD=oops\n", encoding="utf-8")

    assert run_env_command(action="check", root=str(root)) == 1
    out = capsys.readouterr().out
    assert "SYNC_PASWORD" in out
    assert "not declared" in out


def test_a_stray_value_is_reported_when_the_manifest_declares_nothing(
    tmp_path: pathlib.Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """An empty manifest routes nothing anywhere, and still has to read the one file."""
    root = _project(tmp_path, {"type": "object", "properties": {}, "required": []})
    (root / ".app.env").write_text("STRAY=1\n", encoding="utf-8")

    assert run_env_command(action="check", root=str(root)) == 1
    out = capsys.readouterr().out
    assert "STRAY: set here but not declared" in out


def test_a_render_left_behind_by_a_removed_scope_is_still_seen(
    tmp_path: pathlib.Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """A `.app.worker.env` whose scope has been removed still holds its credential.

    Nothing routes to it any more, so a set of files derived from the manifest does not
    contain it -- and a command that cannot see the file can neither report it nor clear
    it. That is the one case where the stale copy is a live secret.
    """
    root = _project(
        tmp_path,
        {
            "type": "object",
            "properties": {"SYNC_PASSWORD": {"type": "string", "format": "secret"}},
            "required": [],
        },
    )
    (root / ".app.env").write_text("SYNC_PASSWORD=current\n", encoding="utf-8")
    (root / ".app.worker.env").write_text("SYNC_PASSWORD=stale\n", encoding="utf-8")

    assert run_env_command(action="check", root=str(root)) == 1
    out = capsys.readouterr().out
    # Declared, but routed elsewhere: "not declared" would send the reader to the
    # manifest to add something already in it.
    assert "rendered into .app.env" in out
    assert ".app.worker.env" in out

    # And `unset` can actually clear it, which is what the docstring promises.
    capsys.readouterr()
    run_env_command(action="unset", root=str(root), names=["SYNC_PASSWORD"])
    assert "stale" not in (root / ".app.worker.env").read_text(encoding="utf-8")


def test_an_unscoped_check_message_is_the_one_main_already_shipped(
    tmp_path: pathlib.Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """No file context on a single-file app, because there is nothing to disambiguate.

    The multi-file rewrite briefly said "not declared for this file" to every app,
    scoped or not, which is the wording regression the no-op promise exists to prevent.
    """
    root = _project(tmp_path, _MANIFEST)
    (root / ".app.env").write_text(
        "VENDOR_API_URL=http://api:8000\nVENDOR_TOKEN=x\nSTRAY=1\n", encoding="utf-8"
    )

    assert run_env_command(action="check", root=str(root)) == 1
    out = capsys.readouterr().out
    assert "STRAY: set here but not declared, so it reaches no deployed environment" in out
    assert "for this file" not in out
    assert "(.app.env)" not in out


def test_list_shows_a_stray_value_under_the_file_holding_it(
    tmp_path: pathlib.Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Which file it is in is the first thing needed in order to delete it."""
    root = _project(
        tmp_path,
        {
            "type": "object",
            "properties": {
                "SYNC_PASSWORD": {
                    "type": "string",
                    "format": "secret",
                    "services": ["worker"],
                }
            },
            "required": [],
        },
    )
    (root / ".app.worker.env").write_text("SYNC_PASSWORD=x\nSTRAY=1\n", encoding="utf-8")

    run_env_command(action="list", root=str(root))

    lines = [line for line in capsys.readouterr().out.splitlines() if line.strip()]
    worker = lines.index("  .app.worker.env")
    stray = next(i for i, line in enumerate(lines) if "STRAY" in line)
    assert stray > worker, "the stray value is listed under the file that holds it"
    assert "not declared" in lines[stray]
