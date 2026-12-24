"""A filter or sort declaration that cannot work is refused when the service is defined.

``filterable``, ``sortable`` and ``default_sort`` say what a caller may ask of a list. A wrong one
used to be found by the first request: words where ``SortField`` belongs were a 500 on every list that
sorts, and a default order that ``sortable`` does not declare was a 400 on every list that named no
order. Of two filters with one name only the last applied, and nothing said so. The class is now
refused when it is defined, in one message that names every mistake and what to write. A
declaration that works stays accepted, in each form that worked before.
"""

from __future__ import annotations

import json
import pathlib
import subprocess
import sys
import uuid
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from functools import cached_property
from typing import Any

import pytest
from sqlalchemy import func, literal, text
from sqlalchemy.ext.hybrid import hybrid_property
from sqlalchemy.orm import aliased, relationship
from sqlmodel import Field, Relationship, Session, SQLModel, create_engine, select

import terp.core
from terp.capabilities.eventbus import LifecycleEventMap
from terp.cli import deployment_app, main
from terp.core import (
    BaseSchema,
    BaseService,
    BaseTable,
    BaseUpdateSchema,
    FilterField,
    Measure,
    OnDelete,
    Ref,
    SortField,
)
from tests.architecture.deployment_fixtures import project, seed

from .quote_rules.quote_app.modules.quotes.models import RuleQuote
from .write_fixtures import seed_rows


class _Loan(BaseTable, table=True):
    __tablename__ = "read_declaration_loan"

    title: str = Field(max_length=50)
    status: str = Field(default="open", max_length=20)
    due_on: date


_Loan.initial = hybrid_property(lambda self: self.title[:1], expr=lambda cls: func.substr(cls.title, 1, 1))


class _Reminder(BaseTable, table=True):
    __tablename__ = "read_declaration_reminder"

    title: str = Field(max_length=50)
    loan_id: uuid.UUID = Ref("read_declaration_loan.id", on_delete=OnDelete.RESTRICT)
    loan: _Loan | None = Relationship(sa_relationship=relationship(_Loan))


class _LoanCreate(BaseSchema):
    title: str
    status: str = "open"
    due_on: date


class _LoanUpdate(BaseUpdateSchema):
    title: str | None = None


HEAD = "app.modules.loans.service.LoanService cannot work as it is declared:"
TITLE = SortField("title", _Loan.title)
DUE = SortField("due_on", _Loan.due_on)
OPEN = FilterField("status", _Loan.status)


def _service(**declared: Any) -> type[BaseService]:
    names = {"__module__": "app.modules.loans.service", "model": _Loan, **declared}
    return type("LoanService", (BaseService,), names)


def _refusal(**declared: Any) -> str:
    with pytest.raises(TypeError) as refused:
        _service(**declared)
    return str(refused.value)


def _says(*sentences: str) -> str:
    return "\n- ".join((HEAD, *sentences))


# ---- what is refused, and what the message says -----------------------------------------------


@pytest.mark.parametrize(
    ("declared", "sentence"),
    [
        (
            {"sortable": "due_on"},
            "sortable is 'due_on', not a tuple of SortField: "
            'write sortable = (SortField("due_on", _Loan.due_on),)',
        ),
        (
            {"filterable": {"status": "eq"}},
            "filterable is {'status': 'eq'}, not a tuple of FilterField: "
            'write filterable = (FilterField("status", _Loan.status),)',
        ),
        (
            {"sortable": DUE},
            "sortable is SortField('due_on', ...) without the comma that makes it a tuple: "
            'write sortable = (SortField("due_on", _Loan.due_on),)',
        ),
        (
            {"filterable": OPEN},
            "filterable is FilterField('status', ...) without the comma that makes it a tuple: "
            'write filterable = (FilterField("status", _Loan.status),)',
        ),
        (
            {"sortable": (field for field in (DUE,)), "default_sort": ("-due_on",)},
            "sortable is a generator, which is empty after its first use: write tuple(...) around it",
        ),
        (
            {"filterable": map(FilterField, ("status",), (_Loan.status,))},
            "filterable is a map, which is empty after its first use: write tuple(...) around it",
        ),
        (
            {"sortable": None},
            "sortable is None, not a tuple of SortField: "
            'write sortable = (SortField("created_at", _Loan.created_at),)',
        ),
        (
            {"filterable": _Loan.status},
            "filterable is _Loan.status, not a tuple of FilterField: "
            'write filterable = (FilterField("status", _Loan.status),)',
        ),
    ],
    ids=["text", "dictionary", "one sort", "one filter", "generator", "map", "none", "column"],
)
def test_a_declaration_that_is_no_collection_of_fields_is_refused(declared, sentence) -> None:
    assert _refusal(**declared) == _says(sentence)


@pytest.mark.parametrize(
    ("declared", "sentence"),
    [
        (
            {"sortable": ("due_on",)},
            "sortable holds 'due_on', which is not a SortField: "
            'write SortField("due_on", _Loan.due_on)',
        ),
        (
            {"filterable": ("overdue",)},
            "filterable holds 'overdue', which is not a FilterField: "
            'write one such as FilterField("created_at", _Loan.created_at)',
        ),
        (
            {"sortable": ({"label": "Due", "field": "due_on"},)},
            "sortable holds {'label': 'Due', 'field': 'due_on'}, which is not a SortField: "
            'write SortField("due_on", _Loan.due_on)',
        ),
        (
            {"sortable": (("late", "asc"),)},
            "sortable holds ('late', 'asc'), which is not a SortField: "
            'write one such as SortField("created_at", _Loan.created_at)',
        ),
        (
            {"sortable": (_Loan.due_on,)},
            "sortable holds _Loan.due_on, which is not a SortField: "
            'write SortField("due_on", _Loan.due_on)',
        ),
        (
            {"sortable": (OPEN,)},
            "sortable holds FilterField('status', ...), which is not a SortField: "
            'write SortField("status", _Loan.status)',
        ),
        (
            {"filterable": (DUE,)},
            "filterable holds SortField('due_on', ...), which is not a FilterField: "
            'write FilterField("due_on", _Loan.due_on)',
        ),
    ],
    ids=["a column's name", "another word", "dictionary", "pair", "column", "a filter", "a sort"],
)
def test_an_item_that_is_no_field_is_refused(declared, sentence) -> None:
    assert _refusal(**declared) == _says(sentence)


@pytest.mark.parametrize(
    ("declared", "sentence"),
    [
        (
            {"filterable": (FilterField("state", "status"),)},
            "filterable gives 'state' the column 'status', which is no column expression: "
            "write _Loan.status in its place",
        ),
        (
            {"sortable": (SortField("due_on", "deadline"),)},
            "sortable gives 'due_on' the column 'deadline', which is no column expression: "
            "write _Loan.due_on in its place",
        ),
        (
            {"filterable": (FilterField("overdue", None),)},
            "filterable gives 'overdue' the column None, which is no column expression: "
            "write one such as _Loan.created_at in its place",
        ),
    ],
    ids=["text", "the field's name is the column", "nothing"],
)
def test_a_column_that_is_no_column_expression_is_refused(declared, sentence) -> None:
    assert _refusal(**declared) == _says(sentence)


@pytest.mark.parametrize(
    ("declared", "sentence"),
    [
        (
            {"sortable": ("loan",)},
            "sortable holds 'loan', which is not a SortField: "
            'write one such as SortField("created_at", _Reminder.created_at)',
        ),
        (
            {"filterable": ("loan",)},
            "filterable holds 'loan', which is not a FilterField: "
            'write one such as FilterField("created_at", _Reminder.created_at)',
        ),
        (
            {"default_sort": ("-loan",)},
            "default_sort names 'loan', which sortable does not declare (it declares nothing): "
            "remove it, or declare it in sortable",
        ),
        (
            {"sortable": (SortField("loan", _Reminder.loan),), "default_sort": ("-loan",)},
            "sortable gives 'loan' the column _Reminder.loan, which is no column expression: "
            "write one such as _Reminder.created_at in its place",
        ),
        (
            {"sortable": (SortField("loan", aliased(_Reminder).loan),)},
            "sortable gives 'loan' the column aliased(_Reminder).loan, which is no column expression: "
            "write one such as _Reminder.created_at in its place",
        ),
    ],
    ids=["a sort's name", "a filter's name", "the default order", "a sort", "a sort by an alias"],
)
def test_no_list_can_be_ordered_by_a_relationship(declared, sentence) -> None:
    """The line to write is never the relationship either: whoever follows it gets a list that opens."""
    assert _refusal(model=_Reminder, **declared) == _says(sentence)


_HALF_LOADED = """
from sqlmodel import Relationship

from terp.core import BaseService, BaseTable, SortField


class Loan(BaseTable, table=True):
    reader: "Reader" = Relationship()


class LoanService(BaseService):
    model = Loan
    sortable = (SortField("reader", Loan.reader),)
"""


def test_a_relationship_is_judged_before_its_other_model_is_imported() -> None:
    """In a process of its own, because a model that is never complete stops every other one."""
    ran = subprocess.run([sys.executable, "-c", _HALF_LOADED], capture_output=True, text=True)
    assert ran.stderr.endswith(
        "__main__.LoanService cannot work as it is declared:\n"
        "- sortable gives 'reader' the column Loan.reader, which is no column expression: "
        "write one such as Loan.created_at in its place\n"
    )


@pytest.mark.parametrize(
    "column",
    [
        _Loan.due_on.desc(),
        _Loan.due_on.asc(),
        _Loan.due_on.nulls_last(),
        _Loan.__table__.c.due_on.desc().nulls_first(),
    ],
    ids=["descending", "ascending", "nulls last", "both, on the table"],
)
def test_a_sort_whose_column_carries_an_order_is_refused(column) -> None:
    """The list adds the order that was asked for, and the database reads no second one."""
    assert _refusal(sortable=(SortField("due", column),), default_sort=("-due",)) == _says(
        "sortable gives 'due' a column with an order of its own: write the column without .asc(), "
        ".desc(), .nulls_first() or .nulls_last(), because the request or default_sort says the order"
    )


def test_a_name_and_a_column_that_changed_places_are_both_named() -> None:
    assert _refusal(sortable=(SortField(_Loan.due_on, "due_on"),)) == _says(
        "sortable gives _Loan.due_on the column 'due_on', which is no column expression: "
        "write _Loan.due_on in its place",
        "sortable names a field _Loan.due_on, which is not a text: write the name a request asks for",
    )


def test_raw_sql_is_no_column_expression() -> None:
    message = _refusal(sortable=(SortField("title", text("title")),))
    assert "sortable gives 'title' the column <sqlalchemy" in message
    assert message.endswith("which is no column expression: write _Loan.title in its place")


@pytest.mark.parametrize(
    ("declared", "sentence"),
    [
        (
            {
                "filterable": (
                    FilterField("due", _Loan.due_on, op="gte"),
                    OPEN,
                    FilterField("due", _Loan.due_on, op="lte"),
                )
            },
            "filterable declares 'due' 2 times, and only the last one applies: "
            "give each a name of its own, or remove what you do not need",
        ),
        (
            {"sortable": (DUE, DUE, TITLE, DUE)},
            "sortable declares 'due_on' 3 times, and only the last one applies: "
            "give each a name of its own, or remove what you do not need",
        ),
    ],
    ids=["filters", "sorts"],
)
def test_two_fields_with_one_name_are_refused(declared, sentence) -> None:
    assert _refusal(**declared) == _says(sentence)


@pytest.mark.parametrize(
    ("declared", "sentence"),
    [
        (
            {"sortable": (SortField("-due", _Loan.due_on),), "default_sort": ("-due",)},
            "sortable names a field '-due', which no request can ask for, because the minus sign "
            'asks for the descending order: name it "due", and write "-due" in default_sort '
            "where that order is meant",
        ),
        (
            {"sortable": (DUE, SortField("-due_on", _Loan.due_on))},
            "sortable names a field '-due_on', which no request can ask for, because the minus sign "
            "asks for the descending order: remove it, because 'due_on' sorts both ways",
        ),
        (
            {"sortable": (SortField(3, _Loan.due_on),)},
            "sortable names a field 3, which is not a text: write the name a request asks for",
        ),
    ],
    ids=["a minus sign", "both directions", "a number"],
)
def test_a_sort_that_no_request_can_ask_for_is_refused(declared, sentence) -> None:
    assert _refusal(**declared) == _says(sentence)


@pytest.mark.parametrize(
    ("order", "sentence"),
    [
        (
            ("-created_at",),
            "default_sort names 'created_at', which sortable does not declare (it declares "
            "'due_on', 'title'): add SortField(\"created_at\", _Loan.created_at) to sortable",
        ),
        (
            "-created_at",
            "default_sort names 'created_at', which sortable does not declare (it declares "
            "'due_on', 'title'): add SortField(\"created_at\", _Loan.created_at) to sortable",
        ),
        (
            ("-titel",),
            "default_sort names 'titel', which sortable does not declare (it declares "
            "'due_on', 'title'): write \"-title\"",
        ),
        (
            ("titel",),
            "default_sort names 'titel', which sortable does not declare (it declares "
            "'due_on', 'title'): write \"title\"",
        ),
        (
            ("metadata",),
            "default_sort names 'metadata', which sortable does not declare (it declares "
            "'due_on', 'title'): name one that is declared",
        ),
        (
            (3,),
            "default_sort holds 3, which is not a text: write the name of a field in sortable, "
            'such as "-title"',
        ),
        (
            (_Loan.due_on,),
            "default_sort holds _Loan.due_on, which is not a text: write the name of a field in "
            'sortable, such as "-title"',
        ),
        (
            {"due_on": "desc"},
            "default_sort is {'due_on': 'desc'}, not a tuple of names: "
            'write default_sort = ("-title",)',
        ),
        (
            7,
            'default_sort is 7, not a tuple of names: write default_sort = ("-title",)',
        ),
        (
            (name for name in ("title",)),
            "default_sort is a generator, which is empty after its first use: "
            "write tuple(...) around it",
        ),
    ],
    ids=[
        "a column", "a column, as one text", "a near name", "a near name, ascending",
        "an attribute that is no column", "a number", "a column object", "dictionary",
        "no collection", "generator",
    ],
)
def test_a_default_order_that_cannot_be_applied_is_refused(order, sentence) -> None:
    assert _refusal(sortable=(TITLE, DUE), default_sort=order) == _says(sentence)


def test_a_default_order_without_any_sort_field_is_refused() -> None:
    assert _refusal(default_sort=("-due_on", "-late")) == _says(
        "default_sort names 'due_on', which sortable does not declare (it declares nothing): "
        'add SortField("due_on", _Loan.due_on) to sortable',
        "default_sort names 'late', which sortable does not declare (it declares nothing): "
        "remove it, or declare it in sortable",
    )


def test_every_mistake_of_a_class_is_in_one_message() -> None:
    assert _refusal(
        filterable=(FilterField("status", "status"), "title"),
        sortable=("title", "due_on"),
        default_sort=("-title", "-created_at"),
        measures=(Measure("loans"), Measure("loans")),
    ) == _says(
        "filterable gives 'status' the column 'status', which is no column expression: "
        "write _Loan.status in its place",
        "filterable holds 'title', which is not a FilterField: "
        'write FilterField("title", _Loan.title)',
        "sortable holds 'title', which is not a SortField: write SortField(\"title\", _Loan.title)",
        "sortable holds 'due_on', which is not a SortField: "
        'write SortField("due_on", _Loan.due_on)',
        "default_sort names 'created_at', which sortable does not declare (it declares "
        "'due_on', 'title'): add SortField(\"created_at\", _Loan.created_at) to sortable",
        "LoanService declares 'loans' more than once among its statistics.",
    )


def test_a_long_value_is_cut_short() -> None:
    message = _refusal(sortable=("x" * 500,))
    assert f"sortable holds '{'x' * 76}..., which is not a SortField" in message


# ---- a base without a model, and a value that needs an instance -------------------------------


def test_a_base_without_a_model_may_name_an_order_its_services_declare() -> None:
    class NewestFirst(BaseService):
        default_sort = ("-created_at",)

    class Declares(NewestFirst):
        model = _Loan
        sortable = (SortField("created_at", _Loan.created_at),)

    assert Declares.default_sort == ("-created_at",)
    with pytest.raises(TypeError) as refused:

        class Forgets(NewestFirst):
            model = _Loan

    assert 'add SortField("created_at", _Loan.created_at) to sortable' in str(refused.value)


def test_a_base_without_a_model_is_still_held_to_the_shape() -> None:
    assert _refusal(model=None, sortable=("due_on",), default_sort=(3,)) == _says(
        "sortable holds 'due_on', which is not a SortField: "
        'write one such as SortField("due_on", Invoice.due_on)',
        "default_sort holds 3, which is not a text: write the name of a field in sortable, "
        'such as "-due_on"',
    )


@pytest.mark.parametrize("kind", [property, cached_property])
def test_a_value_that_needs_an_instance_is_not_judged(session, kind) -> None:
    computed = {
        "filterable": kind(lambda self: (OPEN,)),
        "sortable": kind(lambda self: (TITLE,)),
        "default_sort": kind(lambda self: ("-title",)),
    }
    assert _titles(session, _service(**computed), filters={"status": "open"}) == ["c", "a"]
    fixed_order = {"sortable": kind(lambda self: (TITLE,)), "default_sort": ("-title",)}
    assert _titles(session, _service(**fixed_order)) == ["c", "b", "a"]


# ---- what worked stays accepted ---------------------------------------------------------------


@pytest.fixture
def session() -> Iterator[Session]:
    engine = create_engine("sqlite://")
    SQLModel.metadata.create_all(engine, tables=[_Loan.__table__, _Reminder.__table__])
    service = _service()()
    with Session(engine) as open_session:
        for title, status, day in (("b", "closed", 3), ("a", "open", 2), ("c", "open", 1)):
            service.create(
                open_session, _LoanCreate(title=title, status=status, due_on=date(2026, 1, day))
            )
        yield open_session


def _titles(session: Session, service: type[BaseService], **asked: Any) -> list[str]:
    rows, _ = service().list(session, skip=0, limit=10, **asked)
    return [row.title for row in rows]


@dataclass(frozen=True)
class _LabelledSort(SortField):
    label: str = ""


class _Overdue(FilterField):
    """A filter with a comparison of its own, which reads no single column."""

    def condition(self, value: object):
        return _Loan.due_on < value


@pytest.mark.parametrize(
    "declared",
    [
        {"filterable": [OPEN], "sortable": [TITLE], "default_sort": ["-title"]},
        {"filterable": {OPEN}, "sortable": {TITLE}, "default_sort": "-title"},
        {
            "filterable": {"a": OPEN}.values(),
            "sortable": {"a": TITLE}.values(),
            "default_sort": {"-title": 1}.keys(),
        },
        {"filterable": (OPEN,), "sortable": (_LabelledSort("title", _Loan.title, "Title"),), "default_sort": ("-title",)},
        {"filterable": (OPEN,), "sortable": (SortField("t", func.lower(_Loan.title)),), "default_sort": ("-t",)},
        {"filterable": (OPEN,), "sortable": (SortField("t", _Loan.initial),), "default_sort": ("-t",)},
        {"filterable": (OPEN,), "sortable": (SortField("t", _Loan.title.label("shown")),), "default_sort": ("-t",)},
        {"filterable": (OPEN,), "sortable": (SortField("t", _Loan.__table__.c.title),), "default_sort": ("-t",)},
        {"filterable": (OPEN,), "sortable": (SortField("title,due", _Loan.title),), "default_sort": "-title,due"},
    ],
    ids=[
        "lists", "sets and one text", "views of a dictionary", "a field of its own class",
        "function", "hybrid", "label", "column of the table", "a comma in the name",
    ],
)
def test_a_declaration_that_works_is_accepted_and_applied(session, declared) -> None:
    assert _titles(session, _service(**declared), filters={"status": "open"}) == ["c", "a"]


def test_no_default_order_is_oldest_first(session) -> None:
    for order in (None, (), ""):
        assert _titles(session, _service(sortable=(TITLE,), default_sort=order)) == ["b", "a", "c"]


def test_a_filter_with_a_comparison_of_its_own_needs_no_column(session) -> None:
    late = _service(filterable=(_Overdue("overdue", None),))
    assert _titles(session, late, filters={"overdue": date(2026, 1, 2)}) == ["c"]


def test_a_filter_by_a_related_row_is_accepted(session) -> None:
    """A service's own code may pass the row itself, which a relationship is compared with."""
    first, second = session.exec(select(_Loan).order_by(_Loan.title)).all()[:2]
    seed_rows(
        session,
        [
            _Reminder(title="call", loan_id=first.id),
            _Reminder(title="write", loan_id=second.id),
        ],
    )
    related = _service(model=_Reminder, filterable=(FilterField("loan", _Reminder.loan),))
    assert _titles(session, related, filters={"loan": second}) == ["write"]


def test_a_column_of_another_table_is_accepted() -> None:
    other = aliased(_Loan)
    fields = (SortField("parent", other.title), SortField("same", literal(1)))
    assert _service(sortable=fields, default_sort=("parent",)).sortable == fields


# ---- one kind of error, which the checks may show ----------------------------------------------


def test_the_refusal_is_a_type_error_with_a_name_of_its_own() -> None:
    refusal = getattr(terp.core, "ServiceDeclarationError", None)
    assert isinstance(refusal, type) and issubclass(refusal, TypeError)
    assert "ServiceDeclarationError" in terp.core.__all__
    for declared, sentence in (
        ({"sortable": ("due_on",)}, "sortable holds 'due_on'"),
        ({"measures": (Measure("loans"), Measure("loans"))}, "LoanService declares 'loans' more than once"),
        ({"event_map": LifecycleEventMap()}, "LoanService declares 'event_map', which no base it inherits reads"),
    ):
        with pytest.raises(TypeError) as refused:
            _service(**declared)
        assert type(refused.value) is refusal
        assert f"\n- {sentence}" in str(refused.value)


def test_an_input_that_exposes_a_calculated_field_is_refused_in_the_same_message() -> None:
    class PricedQuote(BaseSchema):
        margin: Decimal

    with pytest.raises(TypeError) as refused:

        class QuoteService(BaseService[RuleQuote, PricedQuote, BaseUpdateSchema]):
            model = RuleQuote
            default_sort = ("-margin",)

    assert type(refused.value).__name__ == "ServiceDeclarationError"
    assert type(refused.value.__cause__) is TypeError
    schema, order = str(refused.value).split("\n- ")[1:]
    assert schema.startswith("PricedQuote exposes margin, computed by quote.margin.")
    assert order.endswith('add SortField("margin", RuleQuote.margin) to sortable')


_ENTRY = """
from terp.core import BaseService

print("loading the service")


class LoanService(BaseService):
    sortable = ("due_on",)
"""
_SENTENCE = (
    "read_declaration_entry.LoanService cannot work as it is declared:\n"
    "- sortable holds 'due_on', which is not a SortField: "
    'write one such as SortField("due_on", Invoice.due_on)'
)


def _verify(root: pathlib.Path, monkeypatch, capsys, entry: str) -> dict[str, Any]:
    """The report of the two checks of the quick profile that keep an exception's text back."""
    files = {
        "read_declaration_entry.py": entry,
        "frontend/package.json": json.dumps({"scripts": {"generate": "openapi-typescript"}}),
        "frontend/node_modules/typescript/package.json": "{}",
    }
    root = project(root, seed(), files=files)
    subprocess.run(["git", "init", "-q", str(root)], check=True)
    monkeypatch.setattr(sys, "path", [str(root), *sys.path])
    monkeypatch.delitem(sys.modules, "read_declaration_entry", raising=False)
    monkeypatch.setattr(deployment_app, "APP_REF", "read_declaration_entry:build")
    monkeypatch.setattr(
        "terp.cli.openapi._load_app",
        lambda _reference: __import__("read_declaration_entry"),
    )
    with pytest.raises(SystemExit) as stopped:
        main(
            ["verify", "--profile", "quick", "--root", str(root),
             "--only", "deployment", "--only", "api-client", "--format", "json"]
        )
    assert stopped.value.code == 1
    checks = json.loads(capsys.readouterr().out)["checks"]
    assert [check["ok"] for check in checks] == [False, False]
    return {check["id"]: check["output_tail"] for check in checks}


def test_verify_shows_the_whole_sentence(tmp_path, monkeypatch, capsys) -> None:
    said = _verify(tmp_path, monkeypatch, capsys, _ENTRY)
    assert set(said) == {"deployment", "api-client"}
    for output in said.values():
        assert _SENTENCE in output


def test_verify_still_keeps_the_text_of_another_error_back(tmp_path, monkeypatch, capsys) -> None:
    said = _verify(tmp_path, monkeypatch, capsys, "raise TypeError('sensitive text')\n")
    for output in said.values():
        assert "TypeError" in output and "sensitive text" not in output
