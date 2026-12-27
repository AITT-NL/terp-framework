"""DataView collection guidance for ``terp guide dataview``."""

TOPIC = """\
Data collections (DataView)

In a multilingual app, translate the generated module title in frontend/i18n.json first.
For an untouched generated module with a list screen, preview an exact name filter
from the Git root with `terp rules exact-filter tickets --field name`. Review the
JSON diff, then repeat with --apply REVISION. The name query is optional and
matches literally, including spaces, case, % and _. Clearing it omits the query.
Add --sort-name asc or --sort-name desc for name order across all pages.
The database determines text ordering. Ties use creation time and record ID.
On a previously generated filter, omit this option to preserve the order or
use --sort-name default to restore the original creation order. Changing the
order requires a new preview and confirmation.
Regenerate the typed client with `terp verify --profile full --only api-client`
before checking the app. A customized list or service needs an individual review.

To add an optional order number instead, run `terp rules order-number tickets`.
This needs a stock tenant-private module with its original list and a single
generated initial migration. Review before repeating with --apply REVISION.
Applying only writes files. Rehearse the migration and recovery on a disposable
database with existing rows. Confirm old clients, tenant isolation and clearing
the field, then run the full profile. A populated column blocks downgrade.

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
      const repo = useMemo(
        () =>
          new HttpDataViewRepository<InvoiceRead>({
            getRowId: (i) => i.id,
            search: false, // the endpoint has no search: no search box
            sort: ["due_on"], // the columns it sorts; false when it sorts none
            request: async ({ skip, limit, sort }, signal) => {
              const page = unwrap(
                await client.GET("/api/v1/invoices/", {
                  params: { query: { skip, limit, sort } },
                  signal,
                }),
              );
              return { items: page.items, total: page.total };
            },
          }),
        [client],
      );
  and keep query state in the URL with useServerDataView. Always say `sort`: only the columns
  it names get a sort button. Left out, every header is one, also where the request drops the
  sort and no row moves. The names are the service's SortFields (terp guide service).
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
