"""The `terp guide append-only` topic."""

TOPIC = """\
Rows that cannot change, and rows that cannot go (append_only)

- A ledger row, an immutable revision, a captured snapshot: the guarantee is real
  only when it is STATED. Without this, immutability is achieved by not exposing an
  update route, which is a guarantee made of missing code -- it holds until someone
  adds a line, and no rule and no review step notices when they do.
      class LedgerEntryService(BaseService[LedgerEntry, LedgerEntryCreate, Never]):
          model = LedgerEntry
          append_only = True
- The write chokepoint then refuses every non-CREATED write -- update(), delete(),
  and any bespoke _save() -- with the uniform 409. There is nothing to remember at
  the call sites, and no route can opt back in.
- It is a property of the SERVICE, so it covers the API, a worker, a job and a
  fixture equally. It is not a database grant: a migration or a psql session can
  still write the table. Pair it with the audit trail if you need to know that
  nothing did.
- append_only is ALL OR NOTHING per table. "Editable until the invoice is posted"
  and "set once, then fixed" are narrower questions with no built-in seam yet; they
  live in the service's own update path today. Write the refusal as a typed
  ConflictError so it reads like the built-in one:
      def update(self, session, entity_id, data):
          entity = self.get(session, entity_id)
          if entity.posted_at is not None:
              raise ConflictError("Een geboekte factuur kan niet meer wijzigen.")
          return super().update(session, entity_id, data)
- The neighbouring guarantees, so you pick the right one:
      append_only          the ROW cannot change after insert
      @read_only           the ROUTE writes nothing, though its verb is unsafe
      ModuleSpec(read_only=True)  no ROUTE in the module writes (see: policy)
      SoftDeleteMixin      the row survives its own delete (see: soft-delete)
      OnDelete.RESTRICT    another row cannot be deleted while this one points at it
      BaseUpdateSchema     a concurrent writer cannot lose your edit (OCC, 409)
"""
