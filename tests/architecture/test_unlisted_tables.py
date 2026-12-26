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
from sqlalchemy import select
from sqlalchemy.orm import registry

from terp.cli.access import build_access_graph, build_access_graph_for_app
from terp.core import (
    EDITOR,
    SIGNED_IN,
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
            policy=manifest.pop("policy", Policy.default()),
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


def _hold(monkeypatch: pytest.MonkeyPatch, folder: str) -> None:
    """Put the model of the rates in the package of one module."""
    monkeypatch.setattr(_Rate, "__module__", f"shop.modules.{folder}.models")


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
    warnings = _warnings(rates, nightly)
    assert "background jobs" in warnings["billing"][0] and warnings["nightly"] == []


def test_modules_with_jobs_that_require_each_other_get_an_answer(mount: Mount) -> None:
    rates = mount("billing", requires=("nightly",))
    nightly = mount("nightly", jobs=(_JOB,), requires=("billing",))
    assert "cycle" in _start(rates, nightly)


def test_a_table_with_owners_is_listed_beside_a_job(mount: Mount) -> None:
    assert "Add DraftsService to services=(...)" in _start(mount("billing", _Drafts, jobs=(_JOB,)))
    assert _start(mount("billing", _Drafts, jobs=(_JOB,), services=(_Drafts,))) == ""


@pytest.mark.parametrize("owned", [True, False])
def test_a_table_that_another_module_lists_is_in_the_report(mount: Mount, owned: bool) -> None:
    """A service of its own on a capability's table, or on that of a module it requires."""
    owner = mount("billing", _Rates, owned=owned, services=(_Rates,))
    reader = mount("quotes", _Rates, owned=owned, requires=("billing",))
    for specs in ((owner, reader), (reader, owner)):
        assert _start(*specs) == ""
        assert _warnings(*specs) == {"billing": [], "quotes": []}


def test_a_table_of_another_module_that_nobody_lists_is_named_in_the_report(mount: Mount) -> None:
    """The module cannot list it: the check of the names says that the table is not its own."""
    assert "belongs to 'quotes'" in _start(mount("quotes", _Rates, owned=True, services=(_Rates,)))
    reader = mount("quotes", _Rates, owned=True)
    assert _start(reader) == ""
    (warning,) = _warnings(reader)["quotes"]
    assert "'billing__rate'" in warning and "belongs to 'quotes'" in warning


@pytest.mark.parametrize("file", ["tests.test_rates", "migrations.fill"])
def test_a_test_or_a_migration_serves_no_table(mount: Mount, file: str) -> None:
    assert _start(mount("billing", _Rates, file=file)) == ""


def test_a_service_in_the_file_of_the_package_itself_is_seen(mount: Mount, monkeypatch: pytest.MonkeyPatch) -> None:
    spec = mount("billing")
    package = ModuleType("shop.modules.billing")
    package.Rates = type("Rates", (_Rates,), {"__module__": package.__name__})
    monkeypatch.setitem(sys.modules, package.__name__, package)
    assert "Add Rates to services=(...)" in _start(spec)


@pytest.mark.parametrize("owned", [True, False])
def test_a_module_for_everybody_with_an_account_is_looked_at(mount: Mount, owned: bool) -> None:
    """The app reads such a policy in its own roles, in a copy of the manifest (ADR 0283)."""
    everybody = Policy(read=SIGNED_IN, write=EDITOR)
    refusal = _start(mount("billing", _Rates, owned=owned, policy=everybody))
    assert "module 'billing' uses the table 'billing__rate'" in refusal


def test_the_report_of_a_running_app_looks_at_a_module_for_everybody(mount: Mount) -> None:
    module = mount("billing", _Rates, policy=Policy(read=SIGNED_IN, write=EDITOR), jobs=(_JOB,))
    app = create_app([module], control_plane=_PLANE)
    warnings = {found["name"]: found["warnings"] for found in build_access_graph_for_app(app)["modules"]}
    assert any("billing__rate" in warning for warning in warnings["billing"])


@pytest.mark.parametrize("owned", [True, False])
def test_a_module_in_a_folder_with_another_name_is_looked_at(mount: Mount, owned: bool) -> None:
    assert "Add RatesService" in _start(mount("billing", _Rates, name="invoicing", owned=owned))


@pytest.mark.parametrize("older_first", [True, False])
@pytest.mark.parametrize(("name", "said"), [("billing", "Add RatesService"), ("invoicing", "")])
def test_a_module_that_two_files_hold_is_the_one_of_the_folder_with_its_name(
    mount: Mount, monkeypatch: pytest.MonkeyPatch, name: str, said: str, older_first: bool
) -> None:
    """Which file is loaded first decides nothing. Without a folder of that name it is neither."""
    older = ModuleType("shop.modules.accounts.module")
    if older_first:
        monkeypatch.setitem(sys.modules, older.__name__, older)
    older.module = mount("billing", _Rates, name=name)
    monkeypatch.setitem(sys.modules, older.__name__, older)
    refusal = _start(older.module)
    assert said in refusal and bool(refusal) is bool(said)


def test_one_service_is_named_for_a_table_the_one_the_others_derive_from(mount: Mount) -> None:
    spec = mount("billing", _Rates)
    code = sys.modules["shop.modules.billing.service"]
    for name in ("AllRates", "ZeroRates"):
        setattr(code, name, type(name, (code.RatesService,), {"__module__": code.__name__}))
    refusal = _start(spec)
    assert "Add RatesService to" in refusal and refusal.count("billing__rate") == 1


def test_an_object_that_pretends_to_be_a_class_is_not_a_service(mount: Mount) -> None:
    class Stand:
        __class__ = property(lambda self: type)

    spec = mount("billing")
    code = sys.modules["shop.modules.billing.service"]
    code.stand = Stand()
    code.stand.__module__ = code.__name__
    assert _start(spec) == ""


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


def test_the_module_that_holds_the_model_lists_the_table(mount: Mount, monkeypatch: pytest.MonkeyPatch) -> None:
    """Listed by two modules, a table has no module that owns it, and its status moves are gone."""
    _hold(monkeypatch, "billing")
    billing, audit = mount("billing", _Rates), mount("audit", _Rates)
    for specs in ((billing, audit), (audit, billing)):
        refusal = _start(*specs)
        assert "Add RatesService to services=(...) in the ModuleSpec of 'billing'" in refusal
        assert "'audit'" not in refusal
    assert _start(mount("billing", _Rates, services=(_Rates,)), audit) == ""


def test_a_table_its_own_module_cannot_list_is_not_asked_of_another(
    mount: Mount, monkeypatch: pytest.MonkeyPatch
) -> None:
    _hold(monkeypatch, "billing")
    specs = mount("billing", _Rates, jobs=(_JOB,)), mount("audit", _Rates)
    assert _start(*specs) == ""
    warnings = _warnings(*specs)
    assert "background jobs" in warnings["billing"][0] and warnings["audit"] == []


@pytest.mark.parametrize("jobs", [(), (_JOB,)])
def test_a_module_without_a_service_on_its_own_table_is_named(
    mount: Mount, monkeypatch: pytest.MonkeyPatch, jobs: tuple[JobDefinition, ...]
) -> None:
    """Only another module has a service. It is not told to list the table, also not beside a job."""
    _hold(monkeypatch, "billing")
    specs = mount("audit", _Rates), mount("billing", jobs=jobs)
    refusal = _start(*specs)
    assert "ModuleSpec of 'audit'" not in refusal
    if jobs:
        assert refusal == ""
        (warning,) = _warnings(*specs)["audit"]
        assert "background jobs reach module 'billing'" in warning
    else:
        assert "Add a service for it to services=(...) in the ModuleSpec of 'billing'" in refusal


def test_modules_that_share_a_table_of_none_of_them_are_named_together(mount: Mount) -> None:
    specs = mount("audit", _Rates), mount("billing", _Rates), mount("quotes", _Rates)
    for given in (specs, specs[::-1]):
        refusal = _start(*given)
        assert refusal.count("billing__rate") == 1
        assert "in the ModuleSpec of one of the modules that use it: 'audit', 'billing', 'quotes'" in refusal


def test_of_two_modules_that_share_a_table_the_one_that_can_list_it_is_named(mount: Mount) -> None:
    specs = mount("audit", _Rates, jobs=(_JOB,)), mount("billing", _Rates)
    refusal = _start(*specs)
    assert "Add RatesService to services=(...) in the ModuleSpec of 'billing'" in refusal
    assert "'audit'" not in refusal


def test_a_test_of_one_module_is_told_to_mount_the_one_with_the_job(mount: Mount) -> None:
    """The app starts. Its part does not, and following the message would stop the app."""
    rates, nightly = mount("billing", _Rates), mount("nightly", jobs=(_JOB,), requires=("billing",))
    assert _start(rates, nightly) == ""
    assert "also mount the modules whose background jobs reach it" in _start(rates)


def test_a_service_that_a_function_made_is_named_as_the_file_names_it(mount: Mount) -> None:
    spec = mount("billing")
    code = sys.modules["shop.modules.billing.service"]
    made = {"__module__": code.__name__, "__qualname__": "make.<locals>.Service"}
    code.RateService = type("Service", (_Rates,), made)
    refusal = _start(spec)
    assert "through shop.modules.billing.service.RateService," in refusal
    assert "Add RateService to services=(...)" in refusal


def test_a_second_name_for_a_service_is_not_the_one_named(mount: Mount) -> None:
    spec = mount("billing", _Rates)
    code = sys.modules["shop.modules.billing.service"]
    code.AllRates = code.RatesService
    assert "Add RatesService to services=(...)" in _start(spec)


def test_a_model_on_a_select_is_not_a_table(mount: Mount) -> None:
    class Cheap:
        row_access = RowAccess.shared(reason="Everybody calculates with the rates.")

    mapped = registry()
    mapped.map_imperatively(Cheap, select(_Rate.__table__).subquery())
    try:
        cheap = type("Cheap", (BaseService,), {"model": Cheap})
        assert _start(mount("billing", cheap)) == ""
    finally:
        mapped.dispose()


def test_a_table_that_two_models_share_is_listed_once(mount: Mount) -> None:
    class Fee(BaseTable, table=True):
        __tablename__ = "billing__fee"
        row_access: ClassVar[RowAccess] = RowAccess.shared(reason="Everybody calculates with the fees.")

    class SameFee(BaseTable, table=True):
        __tablename__ = "billing__fee"
        __table_args__: ClassVar[dict[str, bool]] = {"extend_existing": True}
        row_access: ClassVar[RowAccess] = RowAccess.shared(reason="Everybody calculates with the fees.")

    fees = type("Fees", (BaseService,), {"model": Fee})
    same = type("SameFees", (BaseService,), {"model": SameFee})
    assert "billing__fee" in _start(mount("billing", same))
    assert _start(mount("billing", fees, same, services=(fees,))) == ""
