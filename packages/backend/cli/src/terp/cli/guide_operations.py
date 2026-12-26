"""The operations guide and module catalog upgrade path."""

TOPIC = """\
Route operations (what a route does for the person calling it, ADR 0102)

- After a template update, terp new module notes creates control_plane/modules/notes.py.
  The app registers the file in control_plane/app_modules.py. It exports NOTES_OPERATIONS,
  NOTES_PERMISSIONS, NOTES_EVENTS, NOTES_JOBS and NOTES_SCHEDULES as tuples. Import each
  constant from its declaring file. ModuleOwnership binds __package__, the registry and
  migration_label to ModuleSpec.name. All four names must agree (ADR 0243). For example,
  notes owns notes.write and notes__note. The final double underscore separates the owner
  from the table suffix. Keep pre-existing table names only in the registry's LEGACY_TABLES
  tuple and remove retired entries. Never rename stored permissions, jobs or histories by
  changing source alone. A name from another file cannot satisfy that import.
- Import authority from control_plane.app_modules and pass module_authority=authority
  to ControlPlane. This is the ModuleAuthority.from_modules(...) registry for the app.
  It adds each registered module's permissions, events, jobs and schedules to the
  catalogs on that call, your own job or event catalog included, so you never splice
  them in by hand. Operations reach the catalog through control_plane/operations.py.
  At startup a registered module must use the same declaration file in its ModuleOwnership.
  If they differ, correct the registration or the module import. Older apps can omit
  module_authority while updating the template.
- To migrate literal operations in control_plane/app_operations.py, preview the diff with
  terp module migrate notes. Add --apply after review, then run terp inspect module notes,
  terp check and the module tests. Existing imports keep working through re-exports.
  If the original template catalog is empty, the command registers an existing module
  with empty sets. It never grants operations by default during migration.
  Move custom permission, job, schedule and event catalogs explicitly. Preserve stored names.
- For existing module translations, preview npx terp-migrate-locale-keys in frontend/.
  Review each new key, repeat with --apply, check any dynamic references and run npm run lint.
- Declare typed operations in your control plane (never bare strings or a value built
  inline at the call site):
      NOTES_DELETE = OperationDefinition(id="notes.delete_note", label="Delete a note")
      operation_catalog = OperationCatalog([NOTES_DELETE])
      control_plane = ControlPlane(operations=operation_catalog, ...)
- Fold in a mounted capability by SPLATTING its set, never by naming its operations
  (ADR 0126). Each capability that declares operations exports one:
      from terp.capabilities.access import ACCESS_OPERATIONS
      operation_catalog = OperationCatalog([*ACCESS_OPERATIONS, NOTES_DELETE])
  Naming them one at a time makes your control plane an inventory of somebody else's
  router: the day a release adds a route there, your catalog is missing its operation
  and create_app REFUSES THE BOOT — at every coverage level, including OFF, because the
  no-drift check sits above the coverage dial. The splat grows with the capability.
- Apply it to a hand-written route with @operation(...), below the route decorator:
      @router.delete("/{note_id}", status_code=204)
      @operation(NOTES_DELETE)
      def delete_note(note_id: uuid.UUID, session: SessionDep) -> None: ...
- A canonical CRUD factory takes one per generated route instead of a decorator:
      router = build_crud_router(
          NoteService(), read_schema=NoteRead, create_schema=NoteCreate,
          update_schema=NoteUpdate, delete_operation=NOTES_DELETE,
      )
- What it does NOT change: authorization. A route's requirement still comes from its
  module's Policy and any route-level permission dependency — the same promise
  read_only makes. Declaring what a route does narrows nothing about who may call it.
- Coverage is the app's own choice, on OperationCatalog(coverage=...): OFF (default,
  nothing required), WARN (the boot check logs every undeclared route but still boots),
  or STRICT (a mounted route with no declared operation fails the boot). The build-time
  rule (routes_declare_operation) is binary, not three-way: it reports nothing under
  OFF or WARN and only starts requiring a declared operation on every route once the
  app has opted into STRICT — WARN's own signal comes from the boot check's log line,
  not from this rule.
- The label feeds OpenAPI too: a declared operation sets the route's summary and
  operation_id, so a hand-written summary= beside a declared operation is refused (two
  answers to the same promise).
"""
