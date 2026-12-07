"""A module's decision set says what its owner reviews, and the boot holds it to its rules (ADR 0233)."""

import functools
import inspect
import types
from dataclasses import replace
from decimal import Decimal
from typing import ClassVar

import pytest
from fastapi import APIRouter
from sqlalchemy.orm import registry
from sqlmodel import Field

from terp.core import (
    BaseSchema,
    BaseService,
    BaseTable,
    BaseUpdateSchema,
    BootError,
    ControlPlane,
    Custom,
    Decisions,
    Derived,
    Invariant,
    ModuleSpec,
    Policy,
    RowAccess,
    Rules,
    col,
    create_app,
)
from terp.core.decisions import DecisionLevel, decision_problems, implementation_ref
from terp.core.operations import OperationCatalog, OperationDefinition
from terp.core.routing import operation

ESTIMATE = OperationDefinition("orders.estimate", "Estimate an order's freight")
CATALOG = OperationCatalog(operations=(ESTIMATE,))


class OrderBase(BaseTable, registry=registry()):
    pass


class Order(OrderBase, table=True):
    __tablename__ = "decision_order"
    row_access: ClassVar[RowAccess] = RowAccess.shared(
        reason="a test's orders, read and changed by every caller the policy admits"
    )
    discount_pct: Decimal = Field(default=Decimal(0), max_digits=5, decimal_places=2)
    revenue: Decimal = Field(default=Decimal(0), max_digits=12, decimal_places=2)
    cost: Decimal = Field(default=Decimal(0), max_digits=12, decimal_places=2)
    margin: Decimal = Field(default=Decimal(0), max_digits=12, decimal_places=2)
    rules: ClassVar[Rules] = Rules(
        Invariant(
            "orders.discount-ceiling",
            col("discount_pct") <= Decimal("25.00"),
            says="A discount above 25% is refused.",
        ),
        Derived(
            "orders.margin",
            "margin",
            col("revenue") - col("cost"),
            says="Margin is revenue less cost.",
        ),
    )


class OrderCreate(BaseSchema):
    discount_pct: Decimal = Decimal(0)


class OrderPatch(BaseUpdateSchema):
    discount_pct: Decimal | None = None


class Orders(BaseService[Order, OrderCreate, OrderPatch]):
    model = Order

    def freight(self, weight: int) -> int:
        return weight * 2


class FreightRead(BaseSchema):
    freight: int


def freight_for(weight: int) -> int:
    return weight * 2


router = APIRouter()


@router.get("/estimate", response_model=FreightRead)
@operation(ESTIMATE)
def estimate(weight: int = 1) -> FreightRead:
    return FreightRead(freight=freight_for(weight))


FREIGHT = Custom(
    "orders.freight-estimate",
    says="Freight is twice the weight.",
    operation=ESTIMATE,
    implementation=freight_for,
)
BOTH = ("orders.discount-ceiling", "orders.margin")


def orders(decisions=None, **changes):
    return replace(
        ModuleSpec(name="orders", services=(Orders,), policy=Policy.default(), router=router),
        decisions=decisions,
        **changes,
    )


def boot(*specs):
    return create_app(list(specs), control_plane=ControlPlane(operations=CATALOG))


def refusal(*specs) -> str:
    with pytest.raises(BootError) as raised:
        boot(*specs)
    return str(raised.value)


def test_a_declaration_first_set_naming_each_rule_and_a_custom_decision_boots():
    app = boot(orders(Decisions(*BOTH, FREIGHT)))
    (spec,) = [s for s in app.state.terp_module_specs if s.name == "orders"]
    assert spec.decisions.level is DecisionLevel.DECLARATION_FIRST
    assert spec.decisions.rule_ids == BOTH and spec.decisions.custom == (FREIGHT,)


def test_a_rule_the_set_leaves_out_refuses_the_boot_and_names_it():
    found = refusal(orders(Decisions("orders.margin")))
    assert "module 'orders' is declaration-first and does not name rule orders.discount-ceiling" in found
    assert "add 'orders.discount-ceiling' to its Decisions(...)" in found
    assert "orders.margin" not in found.split("problem(s):")[1].split("does not name")[0]


def test_a_rule_nobody_declares_refuses_the_boot():
    found = refusal(orders(Decisions(*BOTH, "orders.rebate-ceiling")))
    assert "names orders.rebate-ceiling in its decisions, and no table declares a rule by that id" in found


def test_a_level_turns_no_rule_off():
    found = refusal(orders(Decisions.code_only()))
    for key in BOTH:
        assert f"module 'orders' is code-only, and decision_order, which it writes, declares rule {key}" in found


def test_a_selective_module_and_one_with_no_set_are_not_asked_about():
    boot(orders(Decisions.selective()))
    boot(orders())


def test_one_id_names_one_decision():
    clash = Custom("orders.margin", says="Margin in code.", operation=ESTIMATE, implementation=freight_for)
    found = refusal(orders(Decisions("orders.discount-ceiling", clash)))
    assert "describes orders.margin as custom code, and orders.margin is a declared rule on decision_order" in found


def test_a_custom_decision_names_an_operation_its_module_serves():
    elsewhere = OperationDefinition("orders.other", "Something else")
    stray = replace(FREIGHT, operation=elsewhere)
    found = refusal(orders(Decisions(*BOTH, stray)))
    assert "as made by operation 'orders.other', which no route of 'orders' declares" in found


def test_a_decision_belongs_to_one_module():
    billing = ModuleSpec(
        name="billing",
        policy=Policy.default(),
        router=router,
        decisions=Decisions(FREIGHT),
    )
    found = refusal(orders(Decisions(*BOTH, FREIGHT)), billing)
    assert "orders.freight-estimate is named by modules billing, orders" in found


def test_a_rule_on_another_modules_table_is_named_there():
    tableless = ModuleSpec(name="pricing", policy=Policy.default(), decisions=Decisions("orders.margin"))
    found = refusal(orders(Decisions.selective()), tableless)
    assert "module 'pricing' names orders.margin, a rule on decision_order, which module(s) orders write" in found


def test_a_module_with_no_tables_holds_decisions_made_in_code():
    pricing = ModuleSpec(name="pricing", policy=Policy.default(), router=router, decisions=Decisions(FREIGHT))
    boot(orders(Decisions(*BOTH), router=None), pricing)


def test_a_module_with_no_routes_makes_no_decision_in_code():
    found = refusal(ModuleSpec(name="pricing", policy=Policy.default(), decisions=Decisions(FREIGHT)))
    assert "as made by operation 'orders.estimate', which no route of 'pricing' declares" in found


def test_a_level_the_project_gives_is_held_like_a_declared_one():
    specs = [orders()]
    assert decision_problems(specs, {"orders": DecisionLevel.SELECTIVE}) == []
    (missing,) = decision_problems(specs, {"orders": DecisionLevel.DECLARATION_FIRST})
    assert "declaration-first by the project's default" in missing and "declares no decision set" in missing
    code_only = decision_problems(specs, {"orders": DecisionLevel.CODE_ONLY})
    assert len(code_only) == 2 and all("is code-only" in line for line in code_only)
    assert decision_problems(specs) == []


def test_the_set_refuses_what_it_cannot_name():
    with pytest.raises(ValueError, match="names orders.margin twice"):
        Decisions("orders.margin", "orders.margin")
    with pytest.raises(TypeError, match="a declared rule's id or a Custom entry"):
        Decisions("Orders Margin")
    with pytest.raises(TypeError, match="names its operation by the OperationDefinition"):
        Custom("orders.x", says="X.", operation="orders.estimate", implementation=freight_for)

    def nested() -> None: ...

    for unnamed in (nested, lambda: None, len):
        with pytest.raises(TypeError, match="module-level function or a method"):
            Custom("orders.x", says="X.", operation=ESTIMATE, implementation=unnamed)
    with pytest.raises(ValueError, match="nonempty owner sentence"):
        Custom("orders.x", says=" ", operation=ESTIMATE, implementation=freight_for)
    with pytest.raises(TypeError, match="ModuleSpec.decisions takes Decisions"):
        ModuleSpec(name="orders", decisions=("orders.margin",))


def _logged(function):
    @functools.wraps(function)
    def wrapper(*args, **kwargs):
        return function(*args, **kwargs)

    return wrapper


@_logged
def handling_for(weight: int) -> int:
    return weight + 1


class Rates:
    @staticmethod
    def flat() -> int:
        return 1

    @classmethod
    def tiered(cls) -> int:
        return 2


def test_the_implementation_is_named_where_it_is_written():
    module = __name__
    assert implementation_ref(freight_for) == f"{module}:freight_for"
    assert implementation_ref(Orders.freight) == f"{module}:Orders.freight"
    assert implementation_ref(Rates.flat) == f"{module}:Rates.flat"
    assert implementation_ref(Rates.tiered) == f"{module}:Rates.tiered"
    renamed = types.FunctionType(freight_for.__code__, globals(), "freight_for")
    renamed.__qualname__ = "no_such_function"
    copied = types.FunctionType(freight_for.__code__, globals(), "freight_for")
    assert implementation_ref(renamed) is None and implementation_ref(copied) is None
    handling = Custom("orders.handling", says="Handling adds one.", operation=ESTIMATE, implementation=handling_for)
    assert handling.record()["implementation"] == f"{module}:handling_for"
    written = inspect.unwrap(handling_for).__code__.co_firstlineno
    assert handling.record()["source"].endswith(f"test_decision_sets.py:{written}")
    record = FREIGHT.record()
    assert record["implementation"] == f"{module}:freight_for"
    assert record["operation"] == "orders.estimate" and record["kind"] == "custom"
    assert record["source"].endswith(f"test_decision_sets.py:{freight_for.__code__.co_firstlineno}")
