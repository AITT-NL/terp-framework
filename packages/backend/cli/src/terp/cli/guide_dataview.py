"""DataView collection guidance for ``terp guide dataview``."""

TOPIC = """\
Data collections (DataView)

- DataView is the single sanctioned surface for data collections — a raw <table> is
  refused by the boundary lint. It gives search, sorting, pagination, column management,
  selection + batch actions, row actions, expandable rows, and persisted view
  preferences, driven by a repository port.
- Client-side (small collections — rows already in memory). The repository owns row
  identity and value access; the component never reads a field itself:
      const repo = useMemo(
        () =>
          new InMemoryDataViewRepository(rows, {
            getRowId: (r) => r.id,
            getValue: (r, col) => r[col as keyof Row],
            searchFields: ["title", "status"],
          }),
        [rows],
      );
      <DataView repository={repo} columns={columns} viewId="notes.list" />
- Server-side (large collections — let the backend paginate/sort/filter):
      const repo = useMemo(() => new HttpDataViewRepository({...}), [client]);
  and keep query state in the URL with useServerDataView.
- Columns declare {id, header, accessor?, cell?, enableSorting?, meta?} — `id` is the
  column key the repository's getValue receives, `accessor` reads the value and `cell`
  renders it; header text is UiText. There is no `keyField` prop: row identity is
  `getRowId` on the repository. Row actions and batch actions are declared as data
  (the component renders the token-styled controls).
- On a phone, visible columns are labelled card fields. Mark the record name with
  mobileSlot: "title", the state with "status", and table-only detail with "hidden".
  A status dot and its text suit ordinary states. Use a Badge in the cell renderer when
  an exceptional state needs emphasis. Give bars a meaningful maximum or show a count.
  A filtered tab's summary should use the same query scope as its collection.
- Persist per-user view preferences via the ViewStateRepository seam
  (LocalStorageViewStateRepository for the browser; InMemoryViewStateRepository in tests).
- For a simple titled CRUD list (no tables), ResourceList over useResource is the
  lighter standard screen; reach for DataView when the collection needs table powers.
"""
