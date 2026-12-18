"""One declaration shape in every reader, including the independent spec package."""

import json

from schema_subset import _validate
from terp_spec import spec_dir


def test_unit_manifest_examples():
    schema = json.loads((spec_dir() / "unit-manifest.schema.json").read_text())
    examples = json.loads((spec_dir() / "unit-manifest.fixtures.json").read_text())
    assert {item["kind"] for item in examples["valid"]} == set(schema["properties"]["kind"]["enum"])
    for item in examples["valid"]:
        assert not _validate(item, schema, "unit"), item
    for item in examples["invalid"]:
        assert _validate(item, schema, "unit"), item
