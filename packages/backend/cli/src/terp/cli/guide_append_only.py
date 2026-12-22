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
- append_only is ALL OR NOTHING per table. "The amounts are editable until the invoice
  is posted" is a lock on fields by status: declare LockedFields (see: field-locks).
- "Set once, then fixed", with no status behind it, has no built-in seam yet. It lives
  in the service's own update path. Write the refusal as a typed ConflictError so it
  reads like the built-in one:
      def update(self, session, entity_id, data):
          entity = self.get(session, entity_id)
          if entity.reference and data.reference not in (None, entity.reference):
              raise ConflictError("Een ingevuld kenmerk kan niet meer wijzigen.")
          return super().update(session, entity_id, data)
- The neighbouring guarantees, so you pick the right one:
      append_only          the ROW cannot change after insert
      LockedFields         some FIELDS change only in some statuses (see: field-locks)
      @read_only           the ROUTE writes nothing, though its verb is unsafe
      ModuleSpec(read_only=True)  no ROUTE in the module writes (see: policy)
      SoftDeleteMixin      the row survives its own delete (see: soft-delete)
      OnDelete.RESTRICT    another row cannot be deleted while this one points at it
      BaseUpdateSchema     a concurrent writer cannot lose your edit (OCC, 409)
"""
