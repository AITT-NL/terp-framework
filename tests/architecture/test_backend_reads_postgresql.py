"""Reads that are right on PostgreSQL, opened by ``backend-reads`` on SQLite (ADR 0257).

SQLite has no date and no exact number. The check gives SQL functions the type PostgreSQL gives
them, so an ordinary figure of a dashboard opens. What still cannot run here is named.
"""

from __future__ import annotations

import functools
import pathlib
import tempfile

import pytest

from tests.architecture.backend_reads_apps import entry, project, reads, split, write

METERS = '''
from app.modules.meters.figures import mean_amount


class Meter(BaseTable, table=True):
    __tablename__ = "meter"
    row_access: ClassVar[RowAccess] = SHARED
    amount: decimal.Decimal = Field(max_digits=8, decimal_places=2)
    ratio: float


class MeterTotal(BaseTable, table=True):
    """A view that the migration makes on PostgreSQL only."""

    __tablename__ = "meter_total"
    row_access: ClassVar[RowAccess] = SHARED
    total: decimal.Decimal


class MeterCreate(BaseSchema):
    amount: decimal.Decimal = Field(ge=0, max_digits=8, decimal_places=2)
    ratio: float


class MeterRead(MeterCreate):
    id: uuid.UUID


class Meters(BaseService[Meter, MeterCreate, BaseUpdateSchema]):
    model = Meter


class Figure(BaseSchema):
    value: float


class Share(sa.types.TypeDecorator):
    """A type of the app's own over a plain float."""

    impl = sa.Float
    cache_ok = True


class Tenths(sa.types.TypeDecorator):
    """An amount that the app reads in tenths."""

    impl = sa.Numeric
    cache_ok = True

    def process_result_value(self, value, dialect):
        return value if value is None else value.quantize(decimal.Decimal("0.1"))


VAT = decimal.Decimal("1.21")


@router.post("/", response_model=MeterRead, status_code=201)
def create(session: WriteSessionDep, data: MeterCreate):
    return Meters().create(session, data)


@router.get("/mean", response_model=Figure)
def mean(session: SessionDep):
    found = session.exec(select(func.coalesce(func.avg(Meter.amount), 0))).one()
    return Figure(value=found.quantize(decimal.Decimal("0.01")))


@router.get("/mean-with-vat", response_model=Figure)
def mean_with_vat(session: SessionDep):
    return Figure(value=mean_amount(session, Meter) * VAT)


@router.get("/mean-ratio", response_model=Figure)
def mean_ratio(session: SessionDep):
    found = session.exec(select(func.avg(Meter.ratio), func.avg(sa.type_coerce(Meter.ratio, Share)))).one()
    return Figure(value=sum((each or 0.0) * 1.5 for each in found))


@router.get("/tenths", response_model=Figure)
def tenths(session: SessionDep):
    found = session.exec(select(func.avg(Meter.amount, type_=Tenths))).one()
    return Figure(value={None: 0, "1.0": 1}[found and str(found)])


@router.get("/by-day", response_model=Figure)
def by_day(session: SessionDep):
    today = datetime.datetime.now(datetime.UTC).date()
    days = {today - datetime.timedelta(days=n): 0 for n in range(-1, 30)}
    day = func.date(Meter.created_at)
    for when, count in session.exec(select(day, func.count()).group_by(day)).all():
        days[when] += count
    return Figure(value=sum(days.values()))


@router.get("/by-month", response_model=Figure)
def by_month(session: SessionDep):
    return Figure(value=len({day.replace(day=1) for day in session.exec(select(func.date(Meter.created_at))).all()}))


@router.get("/each-function", response_model=Figure)
def each_function(session: SessionDep):
    amount, line = Meter.amount, {"order_by": Meter.id}
    found = session.exec(select(
        func.abs(amount), func.ceil(amount), func.floor(amount), func.round(amount), func.nullif(amount, -1),
        func.first_value(amount).over(**line), func.last_value(amount).over(**line),
        func.lag(amount).over(**line), func.lead(amount).over(**line),
    )).all()
    # Only an exact number has quantize: a whole number, which SQLite gives for 1.00, has not.
    exact = [each.quantize(VAT) for row in found for each in row if each is not None]
    return Figure(value=sum(exact, decimal.Decimal(0)))


@router.get("/total", response_model=Figure)
def total(session: SessionDep):
    return Figure(value=len(session.exec(select(MeterTotal.total)).all()))


module = ModuleSpec(name="meters", router=router, services=(Meters,), policy=Policy.default())
'''

FIGURES = '''
"""The query stands in a file of its own, which no error of its caller shows."""

import decimal

from sqlmodel import func, select


def mean_amount(session, model):
    return session.exec(select(func.avg(model.amount))).one() or decimal.Decimal(0)
'''

@functools.cache
def dashboard() -> tuple[int, str]:
    """One round over a module of figures."""
    with tempfile.TemporaryDirectory() as folder:
        root = project(pathlib.Path(folder), {
            "meters": ("meter", METERS, 'sa.Column("amount", sa.Numeric(8, 2), nullable=False),\n'
                       '        sa.Column("ratio", sa.Float(), nullable=False),'),
        })
        made = root / "app/modules/meters/migrations/versions/meters0001_create.py"
        write(root, {
            "app/modules/meters/figures.py": FIGURES,
            str(made.relative_to(root)): made.read_text(encoding="utf-8").replace("\n\ndef downgrade", """
    if op.get_bind().dialect.name == "postgresql":
        op.execute("CREATE VIEW meter_total AS SELECT sum(amount) AS total FROM meter")


def downgrade"""),
        })
        return reads(root)


@pytest.mark.parametrize("read", [
    "mean", "mean-with-vat", "mean-ratio", "tenths", "by-day", "by-month", "each-function",
])
def test_a_figure_that_is_right_on_postgresql_opens(read):
    _, output = dashboard()
    assert f"GET /api/v1/meters/{read}" not in output, output


def test_a_view_only_postgresql_has_is_named_and_the_rows_beside_it_are_saved():
    """Every table is asked which of them holds a new row, and the view is not there to be asked."""
    code, output = dashboard()
    assert code == 0 and "with 2 example row(s)" in output, output
    assert "cannot do this: no such table: meter_total" in entry(split(output)[1], "GET /api/v1/meters/total"), output
