"""An app starts unless it can be told what to write: the tables no module lists (ADR 0238).

A module package can hold a service whose table its manifest leaves out, and the access report
then says nothing about those rows. The start refuses that where listing the service is the
answer. Where the start would refuse the listed service as well, the app keeps starting and the
report names the table.
"""

from __future__ import annotations

import sys
from collections.abc import Callable
from types import ModuleType
from typing import ClassVar

import pytest
from pydantic import BaseModel

from terp.cli.access import build_access_graph
from terp.core import (
    BaseSchema,
    BaseService,
    BaseTable,
    BaseUpdateSchema,
    BootError,
    ControlPlane,
    JobCatalog,
    JobDefinition,
    ModuleSpec,
    OwnedMixin,
    Policy,
    RowAccess,
    create_app,
)
from terp.core.module_names import ModuleOwnership


class _Rate(BaseTable, table=True):
    __tablename__ = "billing__rate"
    row_access: ClassVar[RowAccess] = RowAccess.shared(reason="Everybody calculates with the rates.")


class _Draft(BaseTable, OwnedMixin, table=True):
    __tablename__ = "billing__draft"
    row_access: ClassVar[RowAccess] = RowAccess.owner()


class _Rates(BaseService[_Rate, BaseSchema, BaseUpdateSchema]):
    model = _Rate


class _Drafts(BaseService[_Draft, BaseSchema, BaseUpdateSchema]):
    model = _Draft


class _Day(BaseModel):
    day: str


_JOB = JobDefinition(name="billing.refresh", payload_schema=_Day, handler=lambda ctx, payload: None)
_PLANE = ControlPlane(jobs=JobCatalog([_JOB]))

Mount = Callable[..., ModuleSpec]


@pytest.fixture
def mount(monkeypatch: pytest.MonkeyPatch) -> Mount:
    """Make the package of one app module, with a service in its file ``service``."""

    def build(
        folder: str, *bases: type, name: str = "", owned: bool = False, file: str = "service", **manifest: object
    ) -> ModuleSpec:
        package = f"shop.modules.{folder}"
        registry = ModuleType(f"control_plane.modules.{folder}")
        home, code = ModuleType(package + ".module"), ModuleType(f"{package}.{file}")
        for base in bases:
            own = type(base.__name__.strip("_") + "Service", (base,), {"__module__": code.__name__})
            setattr(code, own.__name__, own)
        for loaded in (registry, home, code):
            monkeypatch.setitem(sys.modules, loaded.__name__, loaded)
        home.module = ModuleSpec(
            name=name or folder,
            policy=Policy.default(),
            ownership=ModuleOwnership(package, registry, folder) if owned else None,
            **manifest,
        )
        return home.module

    return build


def _start(*specs: ModuleSpec) -> str:
    """What stops an app of these modules from starting, or nothing."""
    try:
        create_app(list(specs), control_plane=_PLANE)
    except BootError as refusal:
        return str(refusal)
    return ""


def _warnings(*specs: ModuleSpec) -> dict[str, list[str]]:
    graph = build_access_graph(_PLANE, specs)
    return {module["name"]: module["warnings"] for module in graph["modules"]}


@pytest.mark.parametrize("owned", [True, False])
def test_the_refusal_says_what_to_write(mount: Mount, owned: bool) -> None:
    refusal = _start(mount("billing", _Rates, owned=owned))
    assert "module 'billing' uses the table 'billing__rate' through shop.modules.billing.service.RatesService" in refusal
    assert "Add RatesService to services=(...) in the ModuleSpec of 'billing'" in refusal
    assert "terp guide access" in refusal


@pytest.mark.parametrize("owned", [True, False])
def test_a_module_with_a_job_keeps_starting_with_a_table_it_cannot_list(mount: Mount, owned: bool) -> None:
    """Listed, the service on a shared table is what the ownership check of jobs refuses."""
    assert "binds unowned model" in _start(
        mount("billing", _Rates, owned=owned, jobs=(_JOB,), services=(_Rates,))
    )
    spec = mount("billing", _Rates, owned=owned, jobs=(_JOB,))
    assert _start(spec) == ""
    (warning,) = _warnings(spec)["billing"]
    assert "'billing__rate'" in warning and "RatesService" in warning and "background jobs" in warning


def test_a_job_that_reaches_the_module_counts_as_well(mount: Mount) -> None:
    rates = mount("billing", _Rates)
    nightly = mount("nightly", jobs=(_JOB,), requires=("billing",))
    assert _start(rates, nightly) == ""
    assert "background jobs" in _warnings(rates, nightly)["billing"][0]


def test_a_table_with_owners_is_listed_beside_a_job(mount: Mount) -> None:
    assert "Add DraftsService to services=(...)" in _start(mount("billing", _Drafts, jobs=(_JOB,)))
    assert _start(mount("billing", _Drafts, jobs=(_JOB,), services=(_Drafts,))) == ""


@pytest.mark.parametrize("owned", [True, False])
def test_a_table_that_another_module_lists_is_in_the_report(mount: Mount, owned: bool) -> None:
    """A service of its own on a capability's table, or on that of a module it requires."""
    owner = mount("billing", _Rates, owned=owned, services=(_Rates,))
    reader = mount("quotes", _Rates, owned=owned, requires=("billing",))
    assert _start(owner, reader) == ""
    assert _warnings(owner, reader) == {"billing": [], "quotes": []}


def test_a_table_of_another_module_that_nobody_lists_is_named_in_the_report(mount: Mount) -> None:
    """The module cannot list it: the check of the names says that the table is not its own."""
    assert "belongs to 'quotes'" in _start(mount("quotes", _Rates, owned=True, services=(_Rates,)))
    reader = mount("quotes", _Rates, owned=True)
    assert _start(reader) == ""
    (warning,) = _warnings(reader)["quotes"]
    assert "'billing__rate'" in warning and "belongs to 'quotes'" in warning


def test_a_test_double_is_not_a_table_the_app_serves(mount: Mount) -> None:
    assert _start(mount("billing", _Rates, file="tests.test_rates")) == ""


def test_a_module_in_a_folder_with_another_name_is_looked_at(mount: Mount) -> None:
    assert "RatesService" in _start(mount("billing", _Rates, name="invoicing"))


def test_what_is_loaded_later_does_not_stop_the_next_start(
    mount: Mount, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An API composes the app once, a worker twice. A file loaded in between may not decide."""
    spec = mount("billing", _Rates, services=(_Rates,))
    assert _start(spec) == ""
    late = ModuleType("shop.modules.billing.export")
    late.ExportService = type("ExportService", (_Drafts,), {"__module__": late.__name__})
    monkeypatch.setitem(sys.modules, late.__name__, late)
    assert _start(spec) == ""
    with pytest.raises(ValueError, match="ExportService"):
        build_access_graph(_PLANE, [spec])
