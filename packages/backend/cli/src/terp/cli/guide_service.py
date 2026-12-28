"""The `terp guide service` topic."""

TOPIC = """\
Services (BaseService)

For a row invariant, a calculated column or a status change, start with terp guide business-rules.
For fields that nobody may change in some states, such as after approval, see terp guide field-locks.

- Subclass BaseService[Model, Create, Update] and set `model`. You get
  create/update/delete/get/list — all audited, OCC-checked and scope-honored.
- `get` raises NotFoundError; `find` returns Model | None through the SAME row scope.
  Use `find` when absence is one input among several — a validator collecting every
  finding, a pre-flight report — instead of try/except around `get`:
      snapshot = self._snapshots.find(session, snapshot_id)   # None is an answer
- A save that leaves a required column empty is a 422 required_value that names the field,
  before the database sees the row. Defaults and values your service sets first count, so
  write no check of your own for it. A column that a database trigger fills declares
  server_default=FetchedValue().
- A value its column cannot hold (a number too large, a text with a zero character) is a 422
  value_not_storable at its field in the same way. A declared filter on a whole-number column
  never refuses a whole number for its size: it answers with the rows for which it is true.
- A write of your own ends in self._save(session, row, AuditAction.UPDATED) or
  self._remove(session, row), never in a raw session write, so it stays audited. Import
  AuditAction from terp.core.
- Ask the database nothing for an empty list of ids: return early.
- A rule about which rows may go overrides delete: read the row, refuse, else call super().
  A rule about a change does the same in update, where the version that is sent decides:
      def delete(self, session, entity_id):
          if self.get(session, entity_id).status == "paid":
              raise ConflictError("A paid invoice stays.")
          super().delete(session, entity_id)
  Somebody can save the row between that check and the removal. The removal is then refused
  with a 409 stale_data, because get and find note the version of the row they hand out.
  They note it until the transaction ends, so keep the check and the removal in one. Other
  reads (a list, base_query(), a get of your own without super()) note nothing: hold such a
  row in a variable until the removal.
  The FIRST read by id in a transaction counts, and a job is one transaction. To remove a
  row that somebody else saved since then, call session.refresh(row) on the row in hand and
  check it again. With no row in hand, lock it, select(...).with_for_update(), and read it
  by id after that, or catch the 409 and look again. A second get or a list is not enough.
  While a variable still holds the old row, get gives you that one.
- A rule that counts OTHER rows ("a tool with an open loan stays") needs more, because a
  loan can arrive after the count. If the tool is really removed, let the reference refuse:
  declared RESTRICT or NO_ACTION (terp guide references), it answers 409 conflict.
  A SoftDeleteMixin row is only stamped, so no reference refuses. Nor does one that is
  declared CASCADE or SET_NULL. Then save the fact on the tool itself: lending sets
  tool.status in the same write_transaction as the loan, and the rule reads that status.
  Of two people who save one row at the same moment, the second gets a 409 stale_data.
- A standalone service write commits once. To make several writes atomic, pass
  the same session to every service and choose the boundary explicitly. For
  example, return the IDs while the rows are still loaded.

```python
from terp.core import write_transaction

def create_batch(service, session, items):
    with write_transaction(session):
        return [row.id for row in service.create_many(session, items)]
```

  Use create_many for independent inserts. Every row goes through the audited
  service with its normal rules, actor, owner and hooks. Standard inserts flush
  in groups of up to 16 (batch_size). Queries or hooks can flush sooner. Services
  overriding create or _save keep their own per-row calls. A group never commits
  separately. Use individual calls when later writes depend on earlier ones. Read
  the rows inside write_transaction, as here: after a commit each one is queried again.
  Nested calls join the outer transaction. For an HTTP response that must
  serialize before commit, use WriteSessionDep on the route. Let errors escape
  the outer unit. Retry only a replayable operation, from
  outside that unit, with fresh scoped reads. Keep external effects in a
  transactional outbox. One that cannot be taken back and may run twice, such as
  deleting an object that goes with its row, can wait for the commit instead:
  before_write_commit(session, effect) from terp.core.db, called in _after_write.
  Only database-backed audit rolls back with the rows.
  Choose the batch size for your workload. Splitting a job across transactions
  allows earlier batches to remain committed if a later one fails.
- Add an always-on read filter by overriding business_filters() — it returns
  conditions and CANNOT drop soft-delete / tenant scope:
      def business_filters(self):
          return (Invoice.status == "open",)
- A per-call filter/sort (a query parameter) is DECLARED, not hand-written. Name the
  allowed columns on the service and pass the values through — an undeclared field is
  refused (400), and the caller sends values, never operators:
      class InvoiceService(BaseService[Invoice, InvoiceCreate, InvoiceUpdate]):
          model = Invoice
          filterable = (FilterField("status", Invoice.status),
                        FilterField("q", Invoice.title, op="contains"))
          sortable = (SortField("due_on", Invoice.due_on),)
          default_sort = ("-due_on",)
      # route: status: str | None = None  ->  typed, and it shows up in OpenAPI
      rows, total = service.list(session, skip=..., limit=..., filters={"status": status},
                                 sort=sort)
  Every name in default_sort must be in sortable, created_at too: for newest first, add
  SortField("created_at", Invoice.created_at) and write default_sort = ("-created_at",).
  Without default_sort the order is oldest first. The minus sign belongs in default_sort,
  never in the name of a SortField, and its column carries no .desc() or .nulls_last().
  A wrong shape, a name used twice, a sort by a relationship and a default order that
  sortable does not declare are refused when the class is defined, and the message says
  what to write. An accepted class is no proof that its list opens: request it in a test.
  None values are dropped, so an absent optional parameter needs no branching. Filters
  compose ON TOP of base_query(), so row scope and business_filters() still apply —
  they cannot widen a read. Don't write a list() override to do this by hand. A
  timestamp filter's parameter is typed Instant (taken_after: Instant | None = None), so a
  bound without a UTC offset is a 422 at the parameter, and one your own code hands the
  filter is a 400, so the bound always names an instant (ADRs 0206, 0208). A calendar
  day on a timestamp column needs the zone whose day it is: declare it,
  FilterField("taken_on", Reading.taken_at, zone="Europe/Amsterdam"), with a route
  parameter taken_on: date | None = None, and the day is compared as the whole of it
  (eq that day, gte from its start, lte through its end); without a zone a day is a 400.
- On a large table, prefer keyset pagination: a route takes CursorPaginationDep and
  returns CursorPage[ReadDTO] from self.list_by_cursor(session, pagination=...) —
  no OFFSET scan, and the exact COUNT runs only when the caller asks
  (include_total=true).
- EVERY read (search, "my items", reports) builds on base_query() — never a raw
  select(Model) and never session.get(Model, id). A scope-trait model
  (SoftDeleteMixin/TenantScopedMixin) read via a bare select() or a primary-key
  get() drops soft-delete/tenant scope (cross-tenant leak); the gate's
  reads_use_base_query rule forbids both, and the request session re-scopes the
  user-facing read methods (exec/scalars/scalar/get) as a backstop. Read a single
  row with self.get(session, id) — NOT session.get(Model, id).
- Soft-delete: mix SoftDeleteMixin into the model; delete() soft-deletes and reads
  exclude it automatically. Never write deleted_at by hand. Never override base_query.
- Provenance is automatic: compose ActorStampedMixin and BaseService fills
  created_by_id / modified_by_id from the request actor on every write — never set them
  by hand (the no_manual_actor_stamping rule forbids it). A Read DTO may still expose
  them to surface "who created / last changed this".
- A table nothing may change after insert (a ledger row, an immutable revision, a
  snapshot) DECLARES it — immutability that lives in "we didn't mount an update route"
  evaporates the day someone mounts one:
      class SyncRevisionService(BaseService[SyncRevision, ..., ...]):
          model = SyncRevision
          append_only = True
  update() / delete() and any bespoke _save of an existing row then fail closed with a
  uniform 409, at the write chokepoint, whatever the route surface looks like.
- A JSON column takes a typed value object with no extra annotation: the write
  chokepoint dumps exactly the JSON-backed fields in pydantic's json mode, so a UUID /
  datetime / Enum inside the document is encoded rather than dying at flush with
  "Object of type UUID is not JSON serializable". Non-JSON columns still receive their
  native Python value.
- Dropping to raw SQL? Not for a read on the request session: it refuses a raw text(...)
  statement outside the write chokepoint and literal SQL in a SELECT, since it can scope
  neither (ADR 0204). Where raw SQL belongs (a migration), keep the text(...) argument a
  STATIC literal and pass data through bound parameters — a dynamically built statement
  (f-string, concatenation, .format, %, or a variable) is refused by the no_dynamic_sql
  rule (SQL injection):
      op.execute(text("UPDATE ... SET status = :status").bindparams(status="active"))
- A pure validator that needs a fact from ANOTHER module's table does not get a
  session of its own. Keep the validator pure — it takes facts, not a database — and
  let the calling service look the fact up before it runs. Thread the dependency in
  the constructor, once, rather than reaching for a session mid-validation:
      class SyncService(BaseService[Sync, SyncCreate, SyncUpdate]):
          model = Sync
          def __init__(self, *, operations: OperationSnapshotService) -> None:
              self._operations = operations
          def publish(self, session, sync):
              vocabulary = self._operations.current(session)     # the fact
              run_invariants(sync, vocabulary=vocabulary)        # still pure
  The sibling service is a declared edge (ModuleSpec(requires=...)), so the dependency
  is visible in the manifest. A validator that opened its own session would be
  unreviewable, untestable without a database, and outside the write chokepoint.
- Refusing? Raise a typed AppError, never HTTPException. The envelope (status, a
  stable machine-readable code, the body shape) belongs to terp.core, and a raise
  that names a status and a message itself is a second error contract for that one
  response, which no schema describes and no client can dispatch on. Refused by the
  errors_use_the_typed_envelope rule:
      raise NotFoundError("Order not found")
      raise ConflictError("This order is already approved.")
      raise ValidationFailedError("The period is closed.")
- And never put the caught exception's own text in that message. A driver names the
  table and often the statement, a filesystem error names an absolute path, a
  connection error names an internal host — none of it chosen, reviewed or versioned,
  all of it forwarded verbatim to whoever made the request. Refused by the
  no_exception_text_in_responses rule. The split is: written message in the body,
  exception in the log.
      except IntegrityError as exc:
          raise ConflictError(
              "This code is already in use.",                  # what the caller reads
              log_context={"cause": str(exc)},                 # the rule; never serialised
          ) from exc                                           # keeps the traceback
  `from exc` and `log_context=` are both untouched by the rule, on purpose: they are
  where the diagnosis is supposed to go.
"""
