"""The ``terp guide frontend`` topic: what a module's screens compose and what the lint refuses."""

TOPIC = """\
Frontend module screens (@terpjs/react-core)

- A module's frontend slot is frontend/src/modules/<name>/ with a module.tsx manifest;
  everything composes the token-styled @terpjs/react-core surface. The full catalog (with
  per-export "Use" guidance) is the @terpjs/react-core README; each export also carries
  JSDoc, so your editor shows the same guidance inline.
- The boundary lint (@terpjs/eslint-boundaries) refuses, fail-closed, in every file under
  frontend/src/ — a component beside the modules is held exactly like one inside them:
    raw <button>/<input>/<select>/<textarea>   ->  Button / Input / Select / Textarea
    raw <table>                                ->  DataView          (terp guide dataview)
    raw <dialog>                               ->  ConfirmDialog
    raw <form>                                 ->  Stack as="form"   (terp guide forms)
    raw fetch / XMLHttpRequest                 ->  useTerpClient() + unwrap (typed client)
    WebSocket / EventSource / sendBeacon       ->  the generated client (one egress path)
    inline style / global classes              ->  primitives or a sibling CSS Module
    <a href="/...">                            ->  the router's Link (no reload)
    deep imports (@terpjs/*/src, @terpjs/*/dist)   ->  import from the package root only
    data-terp / data-terp-* anywhere in src    ->  compose the component that renders it
  The data-terp markers are react-core's own: its stylesheet and the runtime layout check
  trust them. A framework screen you replace (renderTerpApp({ login })) is yours, so its
  tests find it by role and accessible name, not by the framework screen's markers.
  The bootstrap (src/main.tsx) is the one file that imports global stylesheets, and only the token
  pipeline's three: @terpjs/contract/tokens.css, ./house-style.css and ./theme.css. A
  library's stylesheet is refused there too: it would paint outside the palettes. A
  stylesheet loaded through import() or import.meta.glob is refused the same way.
  Modules stay independent: a module never imports a sibling, and code outside the modules
  (a shared helper) never imports from one, since shared code is what modules depend on.
  The bootstrap finds the modules with import.meta.glob, which is not an import.
- Frontend security defaults (each its own lint rule, same error-only footing):
  dangerouslySetInnerHTML and DOM HTML-injection sinks (innerHTML/outerHTML/
  insertAdjacentHTML/document.write) are refused — render text, or Markdown from
  @terpjs/react-core for rich text; eval() / new Function() are refused; javascript:
  URLs in href/src are refused; a static target="_blank" link needs rel="noopener".
- Every routed view renders a page archetype (Page / OverviewPage / DetailPage / HubPage /
  DashboardPage / FormPage / SettingsPage / SplitPage / WorkspacePage); buildAppRouter
  refuses an unframed view in development, and `terp verify --profile full` is red on it.
  A production build shows it as it is, so put the page around the loading and error
  states too (isLoading / error on the page), or they show without a title. An app can
  ratchet further with an opt-in slot-typed layout contract (terp guide layouts).
- A screen that throws, or a part of it that cannot be loaded, is replaced by a page that
  says so and offers to reload. The menu stays, so do not write an error boundary for this.
  The error goes to the console; only development shows its text.
  `terp verify --profile full` names it.
- Route paths and params are CHECKED, from generated types (ADR 0092). The router is built
  at runtime from the manifests, so nothing type-checks a path or a param name until you
  generate the table from those manifests:
      uv run terp routes            -> writes the committed frontend/src/routes.gen.d.ts
  Then read and navigate through the checked seams:
      const { recordId } = useRouteParams("/records/:recordId");   // exact, per route
      const recordId = useRouteParam("recordId");                  // one param
      navigate({ to: "/records/:recordId", params: { recordId } }); // useTerpNavigate()
  Paths use the manifest spelling (":id", not "$id"). Regenerate after changing a manifest
  route — `terp verify` refuses a stale table (the routes-drift check) and names the
  command. A path that is not a plain string literal is refused, with its file and line:
  a partial table would turn a real path into a type error.
- A route with a parameter DECLARES what the parameter is (ADR 0277), and a new route
  without it is refused by the same check. The kinds are uuid, integer, slug and string:
      { path: "/records/:recordId", view: "RecordDetail", params: { recordId: "uuid" } }
  Link to the key that stays with the record, which is its id and never its place in a
  list. An id from the API is any text to the type check, so check it where you navigate,
  with routeParam from @terpjs/contract:
      navigate({ to: "/records/:recordId", params: { recordId: routeParam("uuid", row.id) } });
  An address with another kind of value shows "This item could not be found." in place of
  your view, and so does an address that no route has. Name a view as invalidParamsView on
  the route to help with old addresses.
- User-facing text props are UiText (a plain string, or {id, message} for localization).
- The title of the page is the title of the browser tab too, with the name of the app after it:
  "Order 1001 · Order desk". So give each page a title of its own, and a record its name
  (title={order?.name ?? null}, null while it loads). Do not set document.title yourself.
- Opening another page puts the focus on its heading, for the keyboard and a screen reader. A
  screen that starts with one field may take the focus instead (autoFocus on the Input). It
  goes to the heading too when a page with isLoading took away the button that was pressed.
- Data always flows through the generated client: useTerpClient() (typed from the backend
  OpenAPI export) and unwrap(...) which throws a typed ApiError carrying code/status.
  A parameter goes in params:
      client.GET("/api/v1/invoices/", { params: { query: { skip: 0, limit: 20 } } })
      client.GET("/api/v1/invoices/{item_id}", { params: { path: { item_id: id } } })
  Never write `as any` on a client call: if the type check refuses the call, its address or
  its parameter is wrong.
- A form on a page of its own is a FormPage, and it asks before typed work is lost when you tell
  it that there is some. Do this for each form:
      const { draft, setDraft, unsaved, submitting, submit } = useCreateDraft({ name: "" });
      <FormPage title="New invoice" parents={[...]} unsaved={unsaved} saving={submitting}>
  With useVersionedEditor: unsaved={editor.dirty} saving={editor.saving}. With state of your
  own: two booleans. Then a menu entry, Cancel and Back open a question, and closing the tab
  gets the browser's own. After a good save go to the next page while saving is still true, or
  right after it ends: await submit(save); await navigate(...). With unsaved alone the question
  also comes after a good save. A change of only the search part of the address never asks.
- The one governed opt-out is a justified `// terp-allow-<rule>: <reason>` marker whose
  counts must exactly match the app's checked-in escape-hatch-budget.json (a ratchet).
- Unit tests sit beside the code as src/**/*.test.tsx and run with
  npm --prefix frontend test (vitest in jsdom; `terp verify` runs it too). jsdom has no
  <dialog> modal API, so frontend/vitest.setup.ts calls installDialogPolyfill() from
  @terpjs/react-core/testing: a test can open a ConfirmDialog and confirm it, cancel it or
  press Escape. Focus and the inert page behind a modal are not emulated there; they
  belong to the browser suite in conformance/.
- Run the lint locally: npm --prefix frontend run lint (part of the gate).

What a person may not do is not offered

The server refuses it in any case. The screen asks first, so that nobody meets a button that
ends in a refusal. `terp verify` presses your buttons as somebody with the lowest role. A
disabled button, or a sentence in its place, is fine too.

- The route of a form, in module.tsx, names the role:
      { path: "/invoices/new", view: "InvoiceForm", role: "editor" },
- Every button that writes, and every link to such a route, stands in Authorized:
      <Authorized action="write" module="invoices">
        <Link to="/invoices/new">New invoice</Link>
      </Authorized>
  Where the server asks for a permission, name it too:
      <Authorized action="write" module="invoices" permission="invoices.approve">
        <Button onClick={approve}>Approve</Button>
      </Authorized>
  In a condition:
      const mayWrite = useCan("write", "invoices");
- action is what the module's Policy asks: "write" for EDITOR, "admin" for ADMIN.
- Link and Button do not hide themselves. The menu hides an entry that names a role. A route and
  an entry also take permission:.
- ResourceList asks the same for its create form and its row actions: give it module="invoices",
  and action or permission where the Policy asks more.
- The role of a route or an entry is the app-wide one. Where people have a role in the module
  itself (terp guide permissions), leave it out there and keep Authorized.
- A button that is switched off for another reason, such as a form that is not complete yet, says
  why in visible text beside it. A tooltip on it reaches only somebody with a mouse: a disabled
  button takes no focus.
"""
