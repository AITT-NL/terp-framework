# DataView

The single sanctioned surface for rendering data collections in a Terp app: a
repository-driven, token-styled table/card view with search, sorting, pagination,
column management (show/hide, reorder, resize), selection with batch actions, per-row
actions, expandable rows, a responsive card layout and persisted view preferences.

`DataView` never fetches, never touches `localStorage`, and never knows whether data
is client-side or server-side. All data access goes through a **data repository** and
all preference persistence through a **view-state repository** — adding a new data
source or preference store never requires modifying any component file (dependency
inversion / open-closed).

`variant="embedded"` removes pagination and view controls. When its repository
is non-searchable and no selection, filter, or custom controls exist, DataView
also omits the toolbar band entirely so related empty collections add no blank
chrome.

## Quick start (client-side data)

```tsx
import { useState } from "react";
import {
  ConfirmDialog,
  DataView,
  InMemoryDataViewRepository,
  LocalStorageViewStateRepository,
} from "@terpjs/react-core";
import type { DataViewColumn } from "@terpjs/react-core";

interface Ticket { id: string; title: string; status: string; created: string }

const columns: DataViewColumn<Ticket>[] = [
  { id: "title", header: "Title", accessor: (t) => t.title, meta: { mobileSlot: "title" } },
  { id: "status", header: "Status", accessor: (t) => t.status, meta: { mobileSlot: "status" } },
  { id: "created", header: "Created", accessor: (t) => t.created, meta: { mobileSlot: "date", width: "sm" } },
];

const repository = new InMemoryDataViewRepository(tickets, {
  getRowId: (t) => t.id,
  // Annotate the field parameter and `searchFields` is checked at compile time —
  // a misspelled entry otherwise resolves to undefined for every row, so search
  // silently never matches it. searchFields entries are the names getValue
  // understands (typically column ids).
  getValue: (t, col: keyof Ticket & string) => t[col],
  searchFields: ["title", "status"],
});

function TicketList() {
  const [deleting, setDeleting] = useState<Ticket | null>(null);
  return (
    <>
      <DataView<Ticket>
        viewId="tickets.list"                                   // stable key for persisted preferences
        repository={repository}
        viewStateRepository={new LocalStorageViewStateRepository()}
        columns={columns}
        getRowLabel={(t) => t.title}                         // required with onRowClick (a11y name)
        onRowClick={(t) => navigate(t.id)}
        enableSelection
        batchActions={[{ label: "Archive", onClick: archive, onSelectAll: archiveAll, inline: true }]}
        rowActions={(t) => [
          { label: "Delete", variant: "destructive", onClick: setDeleting, disabled: t.status === "closed" },
        ]}
        searchDebounceMs={300}
        pageSizeOptions={[10, 25, 50, 100]}
        renderExpanded={(t) => <TicketPreview ticket={t} />}
      />
      <ConfirmDialog                                            // a delete asks first
        open={deleting !== null}
        onOpenChange={(open) => { if (!open) setDeleting(null); }}
        onConfirm={() => {
          if (deleting !== null) remove(deleting);
          setDeleting(null);
        }}
        title="Delete this ticket?"
        description={deleting?.title}
        confirmLabel="Delete"
        destructive
      />
    </>
  );
}
```

## Opening a record

For a detail route, mark the record name with `meta: { mobileSlot: "title" }` and render
a Terp `Link` to that record as the first element in the cell. It can also be the first
child of a `Stack` with a description below. Clicking the row or its responsive card
opens the same destination. The title remains a keyboard link. Secondary links, actions,
selection and expansion work independently. For a command such as opening a dialog,
use `onRowClick` and `getRowLabel`.

## Server-side data

Server-side views keep sorting/filter/pagination in the URL via `useServerDataView`
(deep-linkable, survives reloads); the repository maps the emitted `DataViewQuery` to
API parameters through an injectable request adapter. Say what the endpoint can do: `search`
and `sort` decide which controls the list offers.

```tsx
import { DataView, HttpDataViewRepository, useServerDataView, unwrap } from "@terpjs/react-core";

const repository = new HttpDataViewRepository<InvoiceRead>({
  getRowId: (i) => i.id,
  search: false,                  // this endpoint has no search, so there is no search box
  sort: ["due_on", "amount"],     // it sorts these two columns; `false` where it sorts none
  request: async ({ skip, limit, sort }, signal) => {
    const page = unwrap(
      await client.GET("/api/v1/invoices/", { params: { query: { skip, limit, sort } }, signal }),
    );
    return { items: page.items, total: page.total };
  },
});

function InvoicesPage() {
  const serverQuery = useServerDataView({ initialPageSize: 25 });
  return <DataView repository={repository} columns={columns} serverQuery={serverQuery} />;
}
```

`sort` arrives as `["due_on"]`, or `["-due_on"]` for the last one first: the form a service's
`list(sort=...)` takes. Its names are column ids, so give a column the name of its `SortField`
on the server. When the request does not pass `sort` on, write `sort: false`. Without it every
header is a button that turns an arrow and moves no row.

With `search: false`, leave `search` out of the request, as above. A link can still hold one
(`?q=...`), and a request that passes it on searches a list where nobody can see or clear it.
Pass it on only when the page has a search field of its own: bind that to `serverQuery.search`
and `serverQuery.onSearchChange`.

## The repository interfaces

### `DataViewRepository<T>` (data access)

| Member | Meaning |
|---|---|
| `query(q, signal?)` | Return one `{ rows, totalCount }` page for a `DataViewQuery` (pagination, sorting, filters, search, searchBroadened). |
| `getRowId(row)` | Stable row identity — selection/expansion survive re-sorts and refetches. |
| `capabilities.serverSide` | `true` → the repo does sorting/filtering/paging per query; `false` → it owns a full client-side data set. |
| `capabilities.search` | Whether the toolbar search box renders. Without it a list forgets a search the view had saved. |
| `capabilities.searchScope` | Whether the broadened "search everything" toggle is supported. |
| `capabilities.sort?` | The ids of the columns that can be sorted, or `false` for none. Only their headers are sort buttons. Left out, every header is one unless its column has `enableSorting: false`. |
| `getFacetedValues?(columnId)` | Optional: distinct values of a column (client-side facets). |

Implementations shipped: `InMemoryDataViewRepository` (wraps a plain array;
filter/search/sort/page client-side) and `HttpDataViewRepository` (maps the query to
`skip = pageIndex * pageSize`, `limit = pageSize`, sort/filter/search params and
delegates the transport to an injectable adapter).

### `ViewStateRepository` (persisted preferences)

`load(viewId)` / `save(viewId, state)` for everything the user customises: column
visibility, order, resized widths, and — for client-side views — sorting, filters and
search. Implementations shipped: `LocalStorageViewStateRepository` (schema-validated,
versioned envelope; corrupt data falls back to defaults) and
`InMemoryViewStateRepository` (tests, or views without a `viewId`).

## Behaviour notes

- **Default cell rendering** is shared by the table and the card layouts, so a column reads
  the same on a desktop and a phone: `null` / `undefined` render nothing, a `Date` renders
  through the app's locale, and anything else is `String(value)`. Pass `cell` to override.
- **Dates and numbers** in a `cell` renderer should go through `useFormatDate` /
  `useFormatDateTime` / `useFormatNumber`; `toLocaleDateString()` with no argument asks the
  visitor's browser rather than the app, and a repo-wide check refuses it.
- **A sort that is not possible does nothing**: when a link or a saved view holds a sort on a
  column that `capabilities.sort` leaves out, the list neither shows nor sends it.
  `enableSorting: false` turns off one header, and forgets a sort the view had saved on it. An
  app can still order a server list by such a column, through `serverQuery`. When the
  repository says `sort`, name that id there too, also when it is not a column.
- **System columns** are auto-injected in a fixed order — expand toggle, selection
  checkbox, user columns, row-actions (sr-only header) — pinned to narrow widths and
  never hideable/reorderable/resizable.
- **Column resizing**: drag the header handle; widths update live with no persistence
  writes per pointermove and are persisted once, on pointer-up. Width precedence:
  pinned system columns → user-resized → declared `meta.width` step → auto.
- **Declared column tracks**: `meta.width` is a step (`"xs"` / `"sm"` / `"md"`), not a
  length, and it binds as a **minimum** — under `table-layout: auto` a specified width is
  only a preference the algorithm shrinks to fit, so the px hint this replaced did nothing
  at all. A user resize replaces the step outright rather than competing with it: a resized
  column stops carrying the attribute, so the floor can never spring a drag back.
- **A titled collection** (ADR 0169 §5): `title` renders the collection's heading — an
  `<h3>`, the level a `Card` gives a section — with its count beside it once the repository has
  said how many there are: not while the first page loads, and not over an error. The count is
  part of the heading's name ("Members 12") and prints in the app's locale. Use it for a
  collection that is one section of a page; an overview whose page title already names the
  collection leaves it off.
- **Cell presentations** (ADR 0169 §5), on a column and the same in the table and the cards:
  `status: (row) => tone | null` puts a dot of that tone before the cell's text — the quiet
  form of a status column, where most rows are fine and a pill on every one is noise; the text
  is the word the dot stands for, so an empty cell gets none. `bar: true` (or
  `{ max, format }`) draws the column's number as a `Meter` scaled to the largest value among
  the rows shown — or to `max` — with the value printed beside it in the app's locale; a row
  whose value is not a number renders as text, and a `cell` renderer is not used for a bar. A
  percent column is drawn against 100%, its rates' own range, because a `Meter` prints a
  percentage as the share of its range; a `max` beside a percent format is refused.
  `history: (row) => runs` draws each row's recent runs as a `StatusHistory` — one cell per run,
  the latest ending in words — for a collection of things that run; a row with no runs renders
  none.
- **Row tone**: `getRowTone={(row) => tone | null}` marks the *row* as being in a
  state (a refused link, a failed run) — the right altitude when the verdict belongs
  to the record, not to one of its cells. The row/card is tinted with the tone's soft
  token (the same one `Badge` uses) and stamped `data-tone`; a toned row's tint
  outranks the selection tint. Keep cell-level `Badge`s for statuses that belong to a
  column.
- **Select-all-across-pages**: after selecting the whole page the toolbar offers
  "Select all N results"; batch actions then invoke their `onSelectAll` variant. The
  mode resets whenever the page selection is broken.
- **Desktop layout**. Set `desktopLayout="grid"` to open a list as a grid of cards.
  Each card uses the same labelled fields, selection, links and actions as the phone
  layout. Set `gridColumns` to `"two"`, `"three"` or `"four"` to limit the number
  across. The default `"auto"` and every limited grid fit the available space.
  Use `desktopLayout="list"` for one record per row with labelled fields beside
  the title on wide cards. Custom `renderCard` content owns its internal layout.
  The default is `"table"`. Use `toolbarTrailing` for a create action beside the view controls.
  Changing this prop starts the new layout and retains search, sorting and selection.
- **Status board**. Combine `desktopLayout="grid"` with
  `groupCardsBy={row => row.statusLabel}`. Return a localised `UiText` for each
  group. Cards keep their query order within groups. Columns follow the first
  occurrence of each displayed label. Counts describe only the current result page.
- **Side preview**. Combine `desktopLayout="list"` with
  `cardPreview={{ label: row => row.previewLabel, render: row => <RecordPreview row={row} /> }}`.
  Give each button a localised name that identifies the record. The preview
  follows the chosen row ID and falls back to the first visible result. The
  title still opens the record. In a narrow list, use the same preview button
  to expand or collapse details below a record. On phones, a board stacks the
  groups vertically and retains their counts. Both layouts keep the table
  switch available.
- **Responsive**: auto-switches to the stacked card layout at the mobile breakpoint
  until the user chooses a layout explicitly (manual choice wins). Cards are composed
  from the visible columns. The `title` slot names the record, with the first column as
  fallback. Status fields come first, followed by the remaining fields in column order,
  each paired with its label. Use `mobileSlot: "hidden"` for a table-only field and
  `renderCard(row)` as a full escape hatch; selection, actions and expansion keep
  working in card view. Column visibility is a display preference. The server controls
  which fields a user may receive.
- **Density**: `density="compact"` stamps `data-density="compact"` on the root, which
  re-scopes the live density tokens for the whole subtree — cell padding here, plus the
  control heights `Button`, `Input` and `Select` already read, so the toolbar tightens
  with the table. Left out, a view follows the shell. `density="comfortable"` keeps one view
  comfortable inside a compact shell.
- **Variants**: `variant="embedded"` renders a plain compact view (no view toggle, no
  page-size selector, no pagination footer, all rows) for panels/detail sections.
- **i18n**: no hard-coded user-facing strings. The defaults are framework strings — the
  `dataView*` keys of `TerpStrings` — so a DataView follows the app's `LocaleProvider` like
  the rest of the chrome, and `LOCALE_NL` translates them. The `strings` prop overrides a key
  for one instance and wins over the locale; every value is a `UiText` resolved through the
  active resolver.

## Files

- `DataView.tsx` — composition only
- `DataViewToolbar` / `DataViewPagination` / `DataViewColumnSettings` /
  `DataViewRowActions` / `DataViewExpandableRow` / `DataViewCardList` / `DataViewTable`
- `repositories/` — the interfaces' implementations
- `hooks/` — `useDataViewState`, `useServerDataView`, `useViewSearch`, `useDataViewQuery`
