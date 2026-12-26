"""The ``terp guide aggregates`` recipes for scoped statistics and per-row totals."""

TOPIC = """\
Aggregates: counts and sums declared on the service, like filters (ADR 0204)

- The problem: a statistics screen counts and sums the rows its lists read. A hand-built
  select(func.count(...)).group_by(...) over a soft-delete or tenant model is what
  reads_use_base_query refuses, and the workaround (an aggregate over a subquery of
  base_query()) makes every module solve calendar days, bounds and grouping on its own.
- Declare what may be counted and summed, and by what, beside filterable and sortable:
      from terp.core import Dimension, FilterField, Measure, TimeBucket
      class InvoiceService(BaseService[Invoice, InvoiceCreate, InvoiceUpdate]):
          model = Invoice
          filterable = (FilterField("customer_id", Invoice.customer_id),)
          measures = (Measure("invoices"), Measure("revenue", Invoice.amount, op="sum"))
          dimensions = (Dimension("status", Invoice.status),)
          time_buckets = (TimeBucket("issued", Invoice.issued_at, steps=("day", "month")),)
  op is one of count, count_distinct, sum, avg, min, max. A dimension groups by a
  column's own values; an expression is a column the model declares, or a database view.
  sum and avg add numbers; min and max order numbers, text and times; a dimension is text,
  a number, a date, an enum or an id. Anything else (a sum of text, a max of a UUID or a
  boolean, a group keyed by JSON) is refused when the class is defined: the database could
  not answer it on any request.
- To show one sum or count on each visible parent row, declare the child service's
  dimension and IN filter on the same mapped UUID column. Pass the ids from the
  scoped parent page, never arbitrary client input. For example, on InvoiceService,
  keep the revenue measure above and declare the controls needed for this read:
      dimensions = (Dimension("customer", Invoice.customer_id),)
      filterable = (FilterField("customers", Invoice.customer_id, op="in"),)
  Then read all totals before constructing the response rows:
      from terp.core import totals_by_id
      totals = totals_by_id(session, InvoiceService(), measure="revenue", by="customer",
                            filters={"customers": [row.id for row in customers]})
  Use totals[row.id] on the read schema only. Missing groups yield zero and an empty
  page runs no queries. Each batch respects max_groups and the child's scope. A page
  may contain up to PAGINATION_MAX_LIMIT ids. For individual groups use the attributes
  group.dimensions and group.measures, each a dictionary. Check installed signatures:
      terp guide api --only Measure Dimension FilterField BaseService.aggregate totals_by_id
- In service code, pass one name directly or a sequence for each argument.
      service.aggregate(session, measures="revenue", by="status", sort="-revenue")
  Use sort=["status", "-revenue"] for two keys. A comma in a string stays
  part of the name. The same sort convention applies to service.list().
- The route takes the capped query and returns a page typed by the declarations:
      from terp.core import Page, SessionDep, StatisticsQueryDep
      @router.get("/statistics", response_model=Page[InvoiceService.statistics_model()])
      def invoice_statistics(query: StatisticsQueryDep, session: SessionDep, customer_id: uuid.UUID | None = None):
          return InvoiceService().aggregate_page(session, query, filters={"customer_id": customer_id})
  The caller asks ?measures=invoices&measures=revenue&by=status&sort=-revenue, and for a
  series &bucket=issued&start=2026-01-01&end=2026-12-31&zone=Europe/Amsterdam&step=month.
- Each group carries its dimensions, its measures and, with a step, its series: one point
  per calendar step of the zone, empty steps counting zero, each with its local date (label
  a step by date, not by re-zoning start). total counts the groups, so "the top eight" is
  limit=8 and the rest are still counted. A Numeric sum arrives as a decimal string.
- A day is the zone's own, so a day that daylight saving shortens keeps its real length. A
  week starts on Monday; a series may start or end part way through a week or month.
- Everything undeclared is refused with a 400 that lists what is declared: a measure, a
  dimension, a time bucket, a step, a sort key, a filter. A page holds at most max_groups
  (100); a series at most the bucket's max_buckets (366); a page at most max_points (10,000)
  groups times steps. Each cap refuses, never clamps, and names what would fit.
- Personal data stays personal. A Dimension or a TimeBucket over a field declared
  Personal(...), and a sum, avg, min or max over one, is refused when the class is defined:
  over a group of one each is that person's value. That holds wherever the declared column
  reads it, under a function, a cast, a label, an alias, the Core table or a subquery's
  column, and literal SQL or a bare column name is refused as possibly personal. count and
  count_distinct may run over personal data. A statistic is never narrowed by a filter over
  a personal field, however its column reads it (counts under a contains filter would spell
  out an address); the list keeps its filter.
- A read that is not a service's (a capability's own table) uses the same seam directly:
      from terp.core import Statistics, aggregate, group_model
      STATS = Statistics(measures=(Measure("events"),), dimensions=(...,), time_buckets=(...,))
      groups, total = aggregate(session, select(AuditEvent), STATS, measures=["events"], ...)
- The runtime half: the request session scopes every ORM read, aggregates included, wherever
  it names an entity (a loader option, a VALUES row and a column property too), and refuses
  with UnscopedReadError (a 500) every read it cannot scope. That is a SELECT that reads a
  row-scoped table through Core (Model.__table__.c.x, a Core join, subquery, alias or sample
  of it, table("name") in any case or schema), because there is no mapped entity in that
  SELECT to take the scope of. It is literal SQL wherever it is written (text(), a literal
  column, a prefix, a suffix or a hint, unless it is only a name), a FROM element the
  session does not know, and a row-scoped model in a full join. A many-to-many whose link table is row-scoped is refused too: map
  the link as an association object.
- A bucket's column is a UtcDateTime (the column rule requires one), which stores the UTC
  instant on every dialect, SQLite included (ADR 0205), so the steps are exact on both.
"""
