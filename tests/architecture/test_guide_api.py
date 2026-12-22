"""``terp guide api``: the module author's surface, rendered from the installed objects.

The page exists so an author answers a signature question without reading the framework's
source. It is only worth that while every name on it resolves, says something, and reads
as code an author can copy, so those are what these tests hold.
"""

from __future__ import annotations

import pathlib
import sys

import pytest

_CLI_SRC = pathlib.Path(__file__).resolve().parents[2] / "packages" / "backend" / "cli" / "src"
sys.path.insert(0, str(_CLI_SRC))

from terp.cli import guide, guide_api, main  # import after sys.path setup

_NAMES = [name for _title, names in guide_api.SECTIONS for name in names]


def test_selected_entries_show_the_installed_signatures_in_request_order(capsys) -> None:
    names = ["Measure", "Dimension", "FilterField", "BaseService.aggregate", "AggregateGroup", "totals_by_id"]
    main(["guide", "api", "--only", *names, "Measure"])
    text = capsys.readouterr().out
    assert text.count("Measure(") == 1
    assert text.index("Measure(name:") < text.index("Dimension(name:") < text.index("FilterField(name:")
    assert "InstrumentedAttribute" in text
    assert "AggregateGroup  (fields: dimensions, measures, series)" in text
    assert "totals_by_id(session:" in text and "BaseService.aggregate(" in text
    assert "BaseService.create" not in text
    assert len(text) < len(guide("api")) // 5
    assert "totals_by_id(session" in guide("aggregates")


@pytest.mark.parametrize("args", [
    ["service", "--only", "Measure"],
    ["api", "--list", "--only", "Measure"],
    ["api", "--since", "0.1.0", "--only", "Measure"],
    ["api", "--format", "json", "--only", "Measure"],
    ["api", "--only", "Measure", "BaseService.__dict__"],
])
def test_only_refuses_unrelated_options_and_unknown_names(args, capsys) -> None:
    with pytest.raises(SystemExit, match="guide api"):
        main(["guide", *args])
    assert not capsys.readouterr().out


@pytest.mark.parametrize("name", _NAMES)
def test_every_name_on_the_page_explains_itself(name: str) -> None:
    # A blank line under a name sends the author back to the source the page replaces.
    assert guide_api.summary(guide_api.resolve(name)).strip()


def test_the_page_shows_each_name_with_its_call_shape() -> None:
    text = guide("api")
    for name in _NAMES:
        assert f"\n{name}" in text, name
    assert "BaseService.create(self, session: Session, data: CreateT) -> ModelT" in text
    assert "-> 409 conflict" in text
    assert "SessionDep = Annotated[Session, Depends(get_session)]" in text
    assert "OnDelete: CASCADE, RESTRICT" in text
    assert "BaseTable  (fields: " in text
    assert "LockedFields(id: str, state: str, editable_in:" in text


def test_the_page_prints_code_not_reprs() -> None:
    # A memory address or a dataclass factory marker is nothing an author can type, and a
    # string default without its quotes reads as a name.
    text = guide("api")
    assert " at 0x" not in text
    assert "<factory>" not in text
    assert "kind: str = 'user'" in text


def test_the_page_stays_a_quick_read() -> None:
    # The point is a page read in one go instead of a source tree; past this it is a manual.
    assert len(guide("api")) < 12_000


def test_a_name_terp_core_does_not_export_is_refused() -> None:
    with pytest.raises(LookupError, match="'NoSuchName', which terp.core does not export"):
        guide_api.resolve("NoSuchName.method")


def test_the_page_states_what_the_signatures_do_not() -> None:
    # Local models given only signatures stored padded strings, blanked a field on an omitted
    # PATCH value and wrote filters by hand (framework #415's trials). The page says each.
    from terp.core import BaseSchema, BaseUpdateSchema

    text = " ".join(guide("api").split())
    for base in (BaseSchema, BaseUpdateSchema):
        stripped = f"{base.__name__} strips outer whitespace" in text or (
            "BaseSchema and BaseUpdateSchema strip outer whitespace" in text
        )
        assert stripped == bool(base.model_config.get("str_strip_whitespace")), base.__name__
    forbids = BaseUpdateSchema.model_config.get("extra") == "forbid"
    assert ("BaseUpdateSchema refuses unknown fields" in text) == forbids
    assert "omission keeps the stored value, and null is a value" in text
    assert 'mode="before"' in text
    assert 'filterable = (FilterField("code", Product.code),)' in text
