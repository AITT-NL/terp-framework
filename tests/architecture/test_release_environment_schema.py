"""The signed release carries the app's environment schema (ADR 0229).

A deploy tool gives an app's services the variables the app declares, and no others: a
target's own fields and the platform's generated secrets are not the app's. Which names the
app declares is the release's own word, so ``terp release sign`` carries
``environment.schema.json`` at the signed commit into the manifest, as it carries the API
contract (ADR 0194), and refuses a schema its readers would refuse.
"""

from __future__ import annotations

from typing import Any

import pytest

from terp.cli.envschema import APP_ENV_SCHEMA_FILE
from terp.cli.release import manifest
from terp.cli.release._common import ReleaseError, canonical, sha256
from tests.architecture.test_api_contract import _tree

_SCHEMA = b'{"type": "object", "properties": {"SOME_API_BASE_URL": {"type": "string", "format": "plain"}}}\n'


def test_a_release_carries_the_environment_schema_its_commit_holds_and_nothing_without_one() -> None:
    assert manifest.carried_environment_schema(_tree({})) == {}
    assert manifest.carried_environment_schema(_tree({APP_ENV_SCHEMA_FILE: _SCHEMA})) == {
        "environmentSchema": {"path": APP_ENV_SCHEMA_FILE, "sha256": sha256(_SCHEMA), "content": _SCHEMA.decode()}
    }


def test_an_environment_schema_committed_as_a_link_is_refused_rather_than_carried_as_its_text() -> None:
    """A link's blob is the path it points to. Carried, the release would declare nothing, while
    the gate had read the file at the other end."""
    with pytest.raises(ReleaseError, match="committed as a symbolic link") as refused:
        manifest.carried_environment_schema(_tree({APP_ENV_SCHEMA_FILE: b"config/env.json"}, mode="120000"))
    assert f"commit {APP_ENV_SCHEMA_FILE} itself" in str(refused.value)


@pytest.mark.parametrize(
    ("content", "finding"),
    [
        (b'{"type": "object", "properties": {"lower": {"type": "string"}}}', "'lower' is not a valid variable name"),
        (b"\xff", "is not valid JSON"),
        # Python's own reader keeps the last of the two and read a variable declared plain; the
        # strict reader a deploy tool holds the carried file to refuses it, and the runner will.
        (
            b'{"type": "object", "properties": {"SOME_TOKEN": {"type": "string", "format": "secret"}, '
            b'"SOME_TOKEN": {"type": "string", "format": "plain"}}}',
            "- SOME_TOKEN is written twice in one object",
        ),
        (
            b'{"type": "object", "properties": {"SOME_TOKEN": {"type": "string", "format": "secret", "default": NaN}}}',
            "- SOME_TOKEN.default is NaN, which is not a JSON number",
        ),
    ],
)
def test_an_environment_schema_its_readers_refuse_is_never_signed(content: bytes, finding: str) -> None:
    """Studio's reader refuses the whole file on one defect, so a carried schema it refuses would
    give the app none of its variables. ``sign`` reads the tagged tree itself and takes the gate's
    document as the gate's word alone (ADR 0228), so it holds the schema to the verdict too."""
    with pytest.raises(ReleaseError) as refused:
        manifest.carried_environment_schema(_tree({APP_ENV_SCHEMA_FILE: content}))
    message = str(refused.value)
    assert finding in message
    assert "terp verify --only env-seams" in message


def _manifest_with(schema: Any) -> bytes:
    carried = {"path": "deployment.json", "sha256": sha256(b"{}"), "content": "{}"}
    return canonical(
        {
            "schemaVersion": 1,
            "inputs": {
                "releaseTag": "r1",
                "build": "own",
                "spec": {"release": "0.40.0"},
                "declaration": carried,
                "profiles": [],
                "datastores": {},
                "environmentSchema": schema,
            },
            "outputs": {"images": {}, "services": {}},
            "collected": {},
        }
    )


def test_a_carried_environment_schema_is_held_to_its_sha_like_every_carried_file() -> None:
    good = {"path": APP_ENV_SCHEMA_FILE, "sha256": sha256(b"{}"), "content": "{}"}
    assert manifest.parse(_manifest_with(good))["inputs"]["environmentSchema"] == good
    with pytest.raises(ReleaseError, match="is not the content its SHA-256 names"):
        manifest.parse(_manifest_with({**good, "content": "[]"}))
    with pytest.raises(ReleaseError, match="inputs.environmentSchema is missing"):
        manifest.parse(_manifest_with(APP_ENV_SCHEMA_FILE))
