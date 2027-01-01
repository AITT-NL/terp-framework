# @terpjs/react-core

Stack A (React) of the Terp frontend contract: the provider/hooks that wire a tree to
`@terpjs/contract`, the auth session, the app shell + TanStack Router adapter, and the
**token-styled component surface** every app module composes its screens from.

This README is the catalog of that surface. Everything listed here is exported from
the package root (`import { … } from "@terpjs/react-core"`), except the test-setup helper
under [Testing components](#testing-components), which has a subpath of its own; each export
also carries JSDoc, so your editor shows the same guidance inline. **Never deep-import** from
`src/` or `dist/` — the boundary lint (`@terpjs/eslint-boundaries`) refuses it.

## Conventions (the lint enforces these)

- **Token-styled primitives only** — raw `<button>` / `<input>` / `<select>` /
  `<textarea>` are refused; use `Button` / `Input` / `Select` / `Textarea` plus the
  higher-level form primitives (`Checkbox`, `RadioGroup`, `Switch`).
- **Generated client + sanctioned realtime only** — raw `fetch` / `XMLHttpRequest` /
  `WebSocket` / `EventSource` / `navigator.sendBeacon` are refused; use
  `useTerpClient()` (typed from the backend OpenAPI) and `unwrap` for request/response,
  or `useRealtimeChannel()` for typed SSE/WebSocket subscriptions. The hook mints a
  one-use connection ticket through the generated client; bearer tokens never enter URLs.
- **Design tokens, not inline colours** — style with the CSS variables from
  `@terpjs/contract` (`var(--color-*)`, `var(--space-*)`, `var(--font-*)`). The full list,
  with each token's per-theme values and the foreground/background pairings the contrast gate
  enforces, is published as `@terpjs/contract/tokens.manifest.json` — read it rather than
  inferring names from the compiled sheet.
- **The accent is two tokens, and mixing them up is a contrast bug.**
  `--color-brand-primary` is the accent as a *filled surface*, and the only thing that may sit
  on it is `--color-brand-primary-contrast`. `--color-fg-accent` is the accent as *ink or a
  boundary* against one of the app's own surfaces — accent text, a selected-tab indicator, a
  focus ring, a checkbox's `accent-color`. One token cannot do both: in a dark theme the
  surface use needs a value dark enough to hold a white label and the ink use needs one light
  enough to read on a dark canvas, and there is no value satisfying both.
- **Type and shape have roles, as colour does** (ADR 0223). Every title (a page's, a
  section's, a card's, a dialog's, the app's name in the shell) reads `--font-family-heading`,
  and all but two (the sign-in title and an access screen's section titles, which keep their
  bold) read `--font-weight-heading`. Buttons, fields, navigation links, the menu trigger
  and the toolbar's, pager's and calendar's icon buttons default to `--radius-control`, which a
  multi-line field (a Textarea, a Select with `multiple` or a `size` above one, a multiple
  Combobox) takes up to the container corner, so a pill
  never clips its text (ADR 0226); the
  containers that hold content (cards, the table's frame, charts, figures, dialogs, popovers)
  read `--radius-container`. Messages, badges and the small parts (tabs, menu items, options,
  the icon buttons inside a field) keep their scale step. Each role defaults to a reference to
  the step it replaced (`var(--font-family-sans)`, `var(--font-weight-semibold)`,
  `var(--radius-md)`, `var(--radius-lg)`), so nothing changes until a house style or the app's
  `theme.css` sets one, and moving a step in `:root` still moves every role left unset. A
  component of the app's own reads the same roles in its CSS Module, so it follows the house as
  the framework's components do.
- **Component roles** (ADR 0246) let each app separate the corners of buttons
  (`--radius-button`), fields (`--radius-field`) and shell links (`--radius-nav`).
  Use `--button-label-weight` (500–900), `--field-baseline-width` (1–4px),
  `--card-padding`, `--card-border-width`, `--table-heading-case` and
  `--table-heading-spacing` for the details. Current navigation gets its own pair
  `--color-nav-current-bg` and `--color-nav-current-fg`. Tabs and ModuleNav share
  `--color-tab-current-bg` and `--color-tab-current-fg`. The indicator uses the
  checked label colour. The collapsed sidebar retains its inverted icon.
  From the app's frontend, `npx terp-look --help` lists editable starting points.
  `npx terp-look harbor` prints CSS and `npx terp-look harbor --shell` prints the
  matching shell settings. Merge only the declarations you want and run `npm run lint`.
- **App appearance.** Set any of the following options in `renderTerpApp({ ...options,
  appearance: { icons: "solid", buttonFace: "tonal", mobileMenu: "sheet" } })`.
  Standalone shells can wrap their tree in `<AppearanceProvider appearance={appearance}>`.
  Omitting a setting preserves the existing presentation.

  | Option | Choices, default first |
  |---|---|
  | `mark` | `fold`, `sails`, `arch`, `pulse`, `bloom`, `compass`, `sprout`, `orbit`, `weave` |
  | `symbols` | `standard`, `nautical`, `editorial`, `technical`, `rounded`, `geometric`, `botanical`, `orbital`, `modular` |
  | `composition` | `standard`, `dashboard`, `index`, `console`, `gallery`, `inspector`, `report`, `monitor`, `board` |
  | `signIn` | `card`, `coast`, `masthead`, `signal`, `petals`, `compass`, `leaves`, `orbit`, `weave` |
  | `hubLayout` | `cards`, `feature`, `register`, `rows`, `launcher`, `split`, `chapters`, `metrics`, `board` |
  | `formLayout` | `standard`, `panel`, `numbered`, `aligned`, `focus`, `split`, `letter`, `rail`, `columns` |
  | `detailLayout` | `standard`, `highlights`, `register`, `ledger`, `tiles`, `sidebar`, `article`, `metrics`, `bands` |
  | `listMarker` | `auto`, `plain`, `initials`, `number` |
  | `icons` | `line`, `sharp`, `duotone`, `solid` |
  | `buttonFace` | `solid`, `outline`, `tonal`, `raised` |
  | `iconSide` | `start`, `end` |
  | `navFrame` | `flush`, `floating` |
  | `navLabels` | `beside`, `below` |
  | `indicator` | `bar`, `underline`, `dot` |
  | `mobileNav` | `menu`, `top`, `bottom` |
  | `mobileMenu` | `drawer`, `sheet`, `panel` |
  | `actionAlign` | `end`, `near` the title, `below` the title |

  The shell and sign-in use `mark` where no app logo is supplied. The starter
  template uses `public/favicon.svg` for the browser tab. Replace that file with
  the output of `npx terp-look harbor --mark`. If an older template still points
  `shell.brand.logo` at the placeholder `/favicon.svg`, remove that reference
  to let the in-app mark follow the surface. Keep custom logos in place.

  Choose `signIn` for the default `LoginView`. A custom login can wrap its form
  in `LoginFrame` with the app title and logo. The frame supplies the same
  illustration, heading and responsive layout. Its children handle authentication.
  The artwork uses the palette and disappears in forced colours.

  Choose `hubLayout` independently. `feature` puts the first link beside smaller
  destinations and `split` places it above them. `register` numbers the links
  and `rows` keeps them compact. `launcher` emphasises icons, `chapters` gives
  the page title a column, `metrics` leads with each card's figure and `board`
  places its heading on a separate band. The links keep their source order.

  **Forms.** `formLayout` applies to a narrow `FormPage`. Use a direct vertical
  `Stack as="form"` with `Field` children and a final `PageActions`. The icon
  in `<Field icon="tag" label={nameLabel}>` is decorative. The visible label
  names the control. `numbered` displays field numbers, `rail` connects the
  labels, `aligned` puts labels beside inputs when space permits and `columns`
  keeps the first field full width before pairing subsequent fields.
  A stack with its own padding or cards keeps its own internal spacing.

  **Records.** Use `detailLayout` for the way a `DetailPage` displays the cards,
  activity and actions. Supply optional decorative icons with `Card.titleIcon`.
  Give the page `columns={overview.detail}` for two or three direct Cards.
  The first two share a row in the chosen ratio, or stack for `"stack"`.
  For a ratio with `sidebar` or `article`, the third panel sits beside the
  first two. A missing panel takes no space. Omit `columns` to keep your own
  arrangement. The screen still supplies the data, actions and summary.
  A `sequence` bar scrolls with the content when bottom phone links are pinned.

  `symbols` changes the drawings for common icons. Unspecified names use the
  base set. Use `iconDrawings` to replace individual names in both `NavIcon` and
  `Icon`. Each drawing is SVG path data in a 24 by 24 view box. For example,
  `iconDrawings: { plus: { path: "M10 3h4v7h7v4h-7v7h-4v-7H3v-4h7z", filled: true } }`
  supplies a filled plus with even-odd cutouts supported. Names and accessible
  labels stay with the control.

  `buttonFace` affects primary actions. Use `Button` variants `outline`, `tonal`
  or `raised` for individual actions alongside `secondary`, `ghost` and `danger`.
  Set `iconSide` on a specific button to override the app's preference. Loading
  replaces its icon on that side. The three mobile menus share keyboard handling
  and focus restoration. With two to four visible ungrouped destinations,
  `mobileNav` can also put links at the top or bottom of the screen. Larger
  and grouped sets stay in the menu. The menu remains available for account
  actions. Wide page headers respect `actionAlign`, narrow ones wrap.
- **Overview composition.** A `StatGroup` can lay figures out `inline`, in aligned
  `columns` or in individual `tiles`. Without a `layout` prop, `dashboard` and
  `monitor` use tiles, `index` and `inspector` use columns and the rest use
  inline figures. A `ResourceList` follows the composition too, from numbered
  rows in `index` to a responsive card grid in `gallery`. When each item begins
  with an internal `Link` to its record, set `recordLinks` to make the row's
  blank space open that link. Other links and actions remain independent.
  Give `ResourceList` the same display name as its content with
  `itemLabel={item => item.name}`. With `listMarker: "auto"`, the dashboard,
  gallery and monitor compositions use those initials, the index numbers its
  rows and the others leave them plain. Numbers indicate the position in the
  displayed list. Decorative initials and numbers are hidden from screen readers.

  A `DataView` with `desktopLayout="grid"` opens
  on a responsive grid of record cards. Choose `desktopLayout="list"` for horizontal
  records. The table remains available. Use `npx terp-look livery --overview` to
  print both the app appearance and screen settings. The `composition` option
  coordinates the shell, headers and collections. For previews and
  grouping, supply the screen's own `cardPreview` or `groupCardsBy` to DataView.
  On measured pages, `--page-band-max-width` can align the page action and summary
  with the body by taking the same length as `--shell-content-max-width`.
- **Full-width workspaces** can use `<CanvasHost edgeToEdge>` to remove the
  frame and span the shell's content column. With a visually hidden heading
  and no sequence bar, the host also reaches the shell header and bottom edge.
  Keep a comfortable inset around floating tools inside the drawing.
- **Phone actions** normally wrap below the navigation. Set
  `mobileHeaderActions="inline"` for one compact control that fits beside the
  menu. Check the narrowest supported viewport with long translated labels.
- **Title visibility** defaults to a visible page heading. Where the body already
  identifies the view, set `titleVisibility="visually-hidden"` on a page to keep
  the accessible heading and free the space above the body. Parent breadcrumbs,
  actions, badges, descriptions and summaries keep the band visible.
- **Page hierarchy** can be set for the whole app in `:root`. Set `--page-title-size` to
  size the current page heading independently of its breadcrumb links. Set `--page-section-gap`
  to space the direct sections of a page. The defaults are `var(--font-size-xl)` and
  `var(--space-6)`. Both the page heading and a standalone current crumb use the palette's
  `--color-fg-default`. Inline ancestors use `--color-fg-muted`. In narrow headers the
  nearest parent keeps its muted ink and gains a back chevron above the title.
  Breadcrumbs and record titles have a visible keyboard focus ring. Ordinary links
  in body copy retain their underline.
- **Static user-facing text is cataloged** — use an `{id, message}` `UiText`
  descriptor for text props and `<Trans id message />` for JSX bodies. Plain strings are
  reserved for dynamic business data, identifiers and product names. The boundary lint
  refuses bare static copy and checks every id against every target in `frontend/i18n.json`.
- **Dependency-free UI** — react-core ships no icon/toast/i18n libraries. Glyphs are
  inline SVG; transient feedback goes through `ToastProvider` / `useToast`.
- **Security defaults** — `dangerouslySetInnerHTML` and the DOM HTML-injection sinks
  (`innerHTML` / `outerHTML` / `insertAdjacentHTML` / `document.write`) are refused
  (render text, or use `Markdown` for rich content); `eval()` / `new Function()` are
  refused; `javascript:` URLs in `href`/`src` are refused; a static `target="_blank"`
  link needs `rel="noopener"`.

## Bootstrap & providers

| Export | Use |
|---|---|
| `renderTerpApp`, `collectModules`, `withAdminArea` | One-call app bootstrap: glob-import `modules/*/module.tsx`, merge the packaged admin area (opt out with `adminArea: false`, or select sections with `adminArea: { users, groups, audit, access, tenants, members }`; an app route claiming an admin path overrides that screen), build the router, mount provider + auth gate + shell. Options include `logo` (sidebar brand) and `footer`. |
| `TerpProvider`, `useAuth`, `useTerpClient` | The context root: session state + the typed API client. Drop to this + `buildAppRouter` when you need full control. |
| `useTenant` | Where the caller works in an app with tenants (ADR 0284): `current` (its id, its name and their role there), `enabled`, `several`, `choose(id)`, and `refresh()` for after a screen of your own changed who belongs where. The client names it in the `Terp-Tenant` header, and each tab keeps its own. |
| `ChooseTenant`, `SWITCH_TENANT_PATH` | "Where do you want to work?", which `RequireAuth` shows to somebody who belongs to several tenants and has not said. The router has the same choice at `/switch-tenant`, unless an app manifest claims that path. |
| `buildAppRouter`, `DEFAULT_ROLE_RANKS`, `PROFILE_PATH` | TanStack Router adapter: realises stack-agnostic module manifests (routes + nav + roles) into a real router; throws at build time on a route referencing a missing view. Mounts the built-in `ProfileView` at `/profile` unless an app manifest claims that path. A screen that throws, or a part of it that cannot be loaded, is replaced by a page that says so and offers to reload: the menu stays, and another entry leads on. The error itself goes to the console, and only development shows its text. |
| `createAuthClient` | The auth/session contract implementation (login / refresh / currentUser) over the generated client. |
| `LoginView` | The standard sign-in screen: username/password, plus optional SSO provider buttons via `ssoProviders` and a dev-only credential-fill button via `devCredentials` (gate it on `import.meta.env.DEV`). A sign-in that failed says why, in the words `useErrorMessage` has for the code; a wrong address or password always reads "Check your credentials". |
| `useSso`, `parseSsoCallback`, `fetchSsoAuthorizationUrl`, `completeSsoCallback` | The SSO login seam (ADR 0058): `useSso().begin(provider)` opens an OIDC flow; `TerpProvider` completes the `/auth/callback/{provider}` redirect landing into a normal session on boot. `renderTerpApp({ ssoProviders })` wires the buttons in one line. |
| `RequireAuth` | Renders children only with a session; pairs with the router so the app mounts only when signed in. When the server gives no answer it shows a page that says so, with a button to load it again; pass `unreachable` for your own. |
| `ThemeProvider`, `ThemeToggle`, `useTheme` | Theming over the shipped palettes — `midday`, `twilight`, `evening`, `night`, `contrast` — plus `system` to follow the OS preference (its dark half is `night`). The earlier names `light`, `dark` and `midnight` are still accepted wherever a theme is named and resolve to midday, evening and night; the toggle writes the new names, so per-palette selectors in an app's own `theme.css` must use them. Applies `data-theme` on `<html>` (the token stylesheet carries every palette) and persists the choice. `defaultTheme` is how an app ships on a named theme — declare it in `layout-contract.json` so a tool can read and rewrite it, or pass the bootstrap option; both is refused. `renderTerpApp` mounts it for every app; the built-in profile page exposes the preference under account Settings. |
| `LocaleProvider`, `defineAppLocales`, `LanguageSwitcher`, `useLocale`, `LOCALE_EN`, `LOCALE_NL` | The language seam over `UiTextProvider`: `defineAppLocales(i18n, frameworkCatalogs)` validates and merges checked-in app messages with framework chrome, the active locale persists, and the shell offers a picker. Pass `sourceLocale` with `locales`; missing/empty target messages, undocumented source copies, invalid locale selection and a non-English locale without a complete framework-string catalog throw rather than silently falling back. A framework string that counts something (`dataViewResultsRange`, `dataViewSelectAllResults`, `accessUnexplainedRoutes`) is a `PluralText`: one form per plural category, chosen by the count under the active locale's `Intl.PluralRules`, and a catalog must supply exactly the categories its locale uses (`one` and `other` for Dutch; `one`, `few`, `many` and `other` for Polish). `<html lang>` follows the active locale from mount and across every switch. |
| `UserMenu`, `userInitials` | The signed-in user's menu, pinned by `buildAppRouter` to the bottom of the sidebar: an initials avatar trigger opening the identity block, **Settings** (the built-in profile page) and sign-out. In an app with tenants it says where they work, and offers another one to who belongs to several. Collapses to the avatar in the icon rail. |
| `ProfileView` | The built-in profile / settings page (`/profile`): the server-validated identity, theme + language preferences, and sign-out. |

## Authorization gates (UI-side; the backend re-checks)

| Export | Use |
|---|---|
| `Authorized`, `useCan` | Gate UI on `can(action, module)` — write buttons, admin panels. |
| `usePermissions`, `useHasPermission` | The caller's **named** grants from `GET /me` (ADR 0096), for a screen whose write needs `definitions.publish` rather than a rank. `Authorized` takes an optional `permission` alongside `action`; both must pass, as the server's own guard does. Display only — the backend re-checks. |
| `canPerform`, `DEFAULT_RANK_THRESHOLDS` | The role-rank predicate behind the gate. |
| `visibleNav` | Filter nav items to what the current user may see. |
| `useVisibleNav` | Read the destinations the router already filtered for this user, for example to build a landing directory. |

## Page archetypes (the three-level screen pattern)

Every routed view **must** render one of the archetypes (`Page`, or `OverviewPage` /
`DetailPage` / `HubPage` / `DashboardPage` / `FormPage` / `SettingsPage` / `SplitPage` /
`WorkspacePage`, which compose it) — `buildAppRouter` refuses an unframed view in
development, and `terp verify --profile full` is red on it (ADR 0059), so every screen keeps
the breadcrumb/title/error frame. A production build shows such a view as it is.

| Export | Use |
|---|---|
| `AppShell` | The responsive level-1 frame: a home-linked brand, icon/label nav and account footer. Desktop collapses to a persisted, scrollbar-free rail with one fixed icon slot; mobile becomes a scroll-locking drawer, which gives the focus back to its button when it closes, unless something else took it. The sticky header holds the sidebar toggle and icon-only preferences. Router-agnostic link renderers receive framework-owned expanded/collapsed geometry. |
| Shell geometry (tokens, not props) | `--shell-sidebar-width-expanded` / `-collapsed`, `--shell-header-height`, `--shell-content-max-width`, `--shell-brand-size` and `--shell-gutter` (the content column's inline gutter, read by the app header, `main`, the footer and the page band, and tightened one step below the mobile breakpoint) are published contract tokens: an app moves them from its own unlayered `theme.css` with no prop at all, and the Studio gets them from the manifest. |
| `logo` / `logoDark` (shell) | The brand mark, rendered in a box of `--shell-brand-size` so an asset larger than the 4rem icon rail is scaled rather than clipped — which is why there is no separate collapsed-mark slot: `logo` is the mark, `title` is the wordmark, and the rail already hides the second. `logoDark` is for a fixed-colour mark that cannot survive a dark theme; both render and the stylesheet shows one, switched on `--appearance-show-light` / `--appearance-show-dark`, which the token build emits from each theme's declared `appearance`. Resolving it in React would be wrong: the theme is `<html data-theme>` and an app may set it with no provider mounted. |
| `density` (shell) | App-wide `"comfortable"` or `"compact"`, stamped on the shell root; every control height and cell padding follows by token inheritance. **No default** — omitting it stamps nothing, so an app's own `data-density` on `<html>` still wins. A subtree may override it: a `DataView density="comfortable"` inside a compact shell really is comfortable, because comfortable now has named tokens and a rule rather than being the absence of an attribute. |
| Skip to content | The shell renders the skip link and owns the landmarks it skips: `main` carries `tabIndex={-1}` and a per-instance id, so activating the link *moves focus* rather than only scrolling and two shells on one page get two distinct targets. It is not rendered while the mobile drawer is open — the drawer is `aria-modal` and its target sits inside the `inert` column. |
| `defaultDrawerOpen` (shell) | Opens the mobile drawer on mount. A dev/specimen affordance — an app opening it on load shows every mobile user a menu they did not ask for — and the only way to render the drawer's own geometry and backdrop at all, since below the breakpoint the sidebar exists only while the drawer is open. |
| `headerActions` (shell) | App-specific header actions. On phones the actions wrap below the home mark, section label and menu. Now forwarded by `renderTerpApp` and `buildAppRouter`; it was previously reachable only by dropping to `TerpProvider` + `buildAppRouter` by hand. |
| `permission` (nav + route) | A named grant from `CurrentUser.permissions`, **ANDed** with `role` — the same composition `Authorized` ships, because a server `Policy` carrying a `Permission` enforces the permission's role floor *and* the grant. Declared on both `NavItem` and `ModuleRoute`, so a hidden link never leaves a reachable route. Fails closed three ways: signed out, unknown name, and an app with no grant capability (empty list). Not a combinator — the server's own `AuthzRef` is one ref per read and one per write, so an any-of could express a gate no `Policy` can declare. |
| `activeNavPath` / `isNavItemActive` | Which nav item is current, as one predicate. Longest **segment-aligned** match wins across the set, because "at most one is current" cannot be decided one link at a time — a router marks every prefix-active link, so `/settings` and `/settings/users` are both current at `/settings/users`. `NavItem.exact` narrows a single item to itself. Search and hash are ignored: a tab's identity is its path, so filtering a list must not unhighlight it. |
| `groupNav` / `NavGroup` | The app declares named sections (`{ id, label, order }`); modules point items at them with `NavItem.group`, and `NavItem.order` sorts within one. A group spans modules, so no module can own its label or position — which is why this is the one part of the navigation model that is not on a module manifest. Additive: declare none and the sidebar is the flat list it is today. Absent `order` is 0 and the sort is stable (CSS `order` semantics), an item naming an undeclared group falls **open** into the ungrouped bucket rather than vanishing, a group left empty by `role`/`permission` filtering renders nothing at all, and the ungrouped bucket is emitted **last** so the packaged `/admin` entry stays where it already is. A `label: null` group renders no heading — pure positioning. Declare the groups in `layout-contract.json` under `shell.navGroups` (where `label: ""` is how a file spells `null`) so a tool can read and rewrite them, or pass the bootstrap option; both is refused. |
| `navPlacement` (shell) | Where the primary navigation lives on desktop: `"sidebar"` (default, stamps nothing) or `"header"` — a horizontal row in the header with no sidebar at all, for an app whose destinations are few enough that 15rem of permanent chrome is a tax. The header then *becomes* the sidebar surface, so every `--color-sidebar-*` an app themes carries over and no property is overridden. Below the mobile breakpoint both placements are the drawer. `defaultCollapsed` is `never` under `"header"`: with no sidebar there is nothing to collapse. Available on `AppShell`, `buildAppRouter` and `renderTerpApp`. |
| `contentWidth` (shell) | `"measured"` caps routed content at `--shell-content-max-width` while each page's own header keeps the full track — the subheader band. Default `"full"` stamps no attribute, so nothing moves until an app asks. Available on `AppShell`, `buildAppRouter` and `renderTerpApp`. |
| `NavIcon`, `Icon`, `TerpMark`, `ICON_GLYPHS`, `ICON_NAMES` | The dependency-free icon layer. `ICON_NAMES` is published by `@terpjs/contract` as data and `IconName` is derived from it, so `NavItem.icon` and `Icon`'s `name` are **checked names** — a typo is a typecheck error, not a picture of nothing. `NavIcon`'s `name` stays a plain `string` on purpose: its unknown-name behaviour is a designed, visible fallback (the label's initial in a tile), while `Icon` rendered an empty box. The glyph table is held to the name set exhaustively in both directions by `satisfies`, so a glyph without a name or a name without a glyph fails to compile. The bundled catalogue covers common UI, action, object and status glyphs (home, list, folder, users, plus, edit, trash, search, check, x, chevron-{left,right,down}, arrow-left, external, logout, user, bell, key, globe, lock, tag, mail, refresh, filter, download, upload, star, heart, database, code, truck, cart, wallet, map-pin, clock, link, grid, book, briefcase, building, clipboard, layers, send, phone, image, video, music, wrench, zap, …). `TerpMark` is the placeholder brand mark until an app passes its own `logo`. |
| `Page` | The base routed screen: a band carrying the breadcrumb trail — whose leaf **is** the view's single `h1` — plus `badges`, a `description` lead line and the `actions` cluster, then the body with loading/error slots. The band places by grid area (ADR 0135): the cluster sits beside the trail, a page with badges or a lead line spends a second row on them, and below the first cutover the cluster takes a row of its own; a page with none of that keeps the single row. A band of more than one row keeps the one-row band's inset once: each row is a control tall, with the inset above the first, between rows and below the last, so its lines sit as far from each other as from the border. Crumbs ellipsise rather than wrap, and the lead line is shown only above the second cutover. Every page renders a trail, even one of a single crumb, so an overview's title sits where a detail's does. The heading also names the browser tab, as "Orders · Order desk" with the app's `title`; while a record's name is `null` the tab shows the name the trail knows or the app's alone, and after sign-out only the app's. A page with an `error` and a name that nobody saw yet is called "Something went wrong", in its heading and in the tab. When a person comes to a page by another path, its heading takes the focus, without a scroll, so a screen reader says the page and Tab goes on from there. The focus stays where it is on a first load, when only the search part of the address changes, and while it is on something inside the page ("Next", a tab with its own address, a field that takes it), in a field, in an open menu or in a dialog. The heading takes it too when `isLoading` or an `error` took the body away, with the button that was pressed in it, and nobody has the focus after that. After the keyboard the heading shows the focus ring, after a click it does not; a visually hidden title takes the focus without a visible ring. Inside a shell the band bleeds to the content column's edge and takes `--shell-header-height`; a `measure="narrow"` frame keeps the row and drops the chrome. A page's own figures go in `summary`: a band directly under the title band, full-bleed inside a shell on the summary fill (`--color-bg-summary`, the canvas colour in each shipped palette), holding a `StatGroup`, a headline `Stat`, a `StatusHistory`, a `Badge` or a line of `Text` — data, so it is not rendered while the page loads or fails (ADR 0169 §4). A page that is one item of an ordered series — a record among results, a column among a table's columns, a step among steps — takes `sequence`: the series' `label`, `previous` / `next` as `{ label, to }` and an optional `position`, rendered as a bar after the article (ADR 0168). The steps are router links with `rel` and a direction in their accessible name, an absent neighbour leaves its cell empty so the others never move, and inside a shell the bar sits at the bottom of the content column on a short page and pins to the bottom of the viewport on a long one, so "next" is in one place for the whole series. |
| `HubPage`, `HubCard` | Responsive `auto-fit` landing grid. Cards share equal outer and internal tracks even when descriptions/stats differ; nested hubs use the ordinary breadcrumb contract via `parents`. |
| `OverviewPage` | A module's top-level listing screen (level 2); detail pages crumb back to it. |
| `DashboardPage` | "How is the whole doing" (ADR 0169 §4), where an overview answers "how is each one doing": the figures in its `summary` band, and a body of `Grid` sections — written with a template, which collapses on a phone — holding the figure and chart families side by side, the `DataView` they summarise, a `Timeline`, an `Alert` where something needs action. Under the `standard` contract the body admits `Grid`, `Stack`, `Card`, `DataView`, the figure family (`Stat`, `StatGroup`), the chart family (`TrendChart`, `BarChart`, `ProportionBar`, `StatusHistory`), `Timeline`, `Divider`, `Text`, `Alert`, `ConfirmDialog` and the framework states; the template is the guide's ask, not the contract's. |
| `DetailPage` | One record's screen (level 3); breadcrumb trail = ancestors + record title. |
| `FormPage` | A create-or-edit screen. `measure="narrow"` by default, so the whole frame — header, actions and all — caps at 32rem over a single column of controls. Its body slot takes the form container (`Stack as="form"`), plus `Grid` / `Card` / `Divider` / `Text`; a bare `Field` at the top level is refused, because a run of fields has no `<form>` and cannot be submitted. Give it `unsaved` and `saving` and it asks before typed work is lost: `unsaved={unsaved} saving={submitting}` with `useCreateDraft`, `unsaved={editor.dirty} saving={editor.saving}` with `useVersionedEditor`, or two booleans of your own. A menu entry, a crumb, Cancel and Back open a question in the app; closing or reloading the tab gets the browser's own. It does not ask while `saving`, on a change of only the search part of the address, on signing out, or when the framework starts the app again in another tenant. Move on after a good save while `saving` is still true or in the step that ends it, also from an effect on that step. The question needs the app's router, and a page without `unsaved` never asks. |
| `SettingsPage` | Preferences and account screens: `Card` sections, also `measure="narrow"`. No `DataView`, `DetailList` or `Tabs` — a settings screen whose body is a collection is an overview with the wrong chrome. `parents` is optional, unlike `FormPage`'s. |
| `SplitPage`, `SplitPane` | A list beside the record it selects. The archetype owns the pane row and admits **only** `SplitPane` in it (`HubPage`'s shape, not `DetailPage`'s), so the panes are the governed thing. `listWidth` is a step — `sm` / `md` / `lg` — not a length; a draggable divider waits for the preference seam. Each pane is a named `<section>`, and below the mobile breakpoint they stack list-first, so the reading order and the tab order agree at both widths. |
| `WorkspacePage`, `CanvasHost` | One canvas that fills the screen, for work done on a surface: a diagram of nodes and connections, a plan, a board (ADR 0179). The page keeps its band, with its trail as `parents`; below it the body takes every pixel the shell leaves, and its slot admits **one** `CanvasHost`, a framework state while it loads or fails (which fills the same box, so the frame does not jump), and a `ConfirmDialog`. The host is a named `<section>` painted from tokens, clipped, with a 24rem floor outside a shell, and it takes the full track in a measured shell. It takes **one** canvas child, drawn in an inner layer of a definite size at 100% of it, so an `<svg>` scales by its `viewBox` and a canvas library's root that sizes itself to its container gets all of it; a second child would land below the first and be clipped. A canvas that takes keyboard focus shows the framework's focus ring on the host, where the clip cannot cut it. Pass an optional `sidePanel={{ id, label, content }}` to `CanvasHost` to dock controls beside the canvas. A button in the page actions can toggle the prop between that object and `null`. The panel scrolls inside the host and sits below the drawing on narrow hosts. Nothing on the page needs a style to be sized. |
| `Breadcrumbs` | The trail itself (used by the archetypes; rarely composed directly). Ancestor crumbs use the router's `Link` by default — `renderLink` is only for rendering outside a Terp router. |
| `NavLinkContext`, `useNavLink` | The ambient link renderer `buildAppRouter` publishes (and the layout components default to); provide it yourself in a standalone story/test tree or a bespoke shell. |
| `useRouteParam` | Read one route param, fail closed: the declared param comes back as a string, an undeclared name throws a directive error instead of silently yielding `undefined`. Replaces the unchecked `useParams({ strict: false }) as {…}` cast (ADR 0092). Checked against the generated route table when the app has one. |
| `useRouteParams` | Read a whole declared route's params, typed exactly: `const { recordId } = useRouteParams("/records/:recordId")`. With a generated route table, a typo in the path *or* a param name is a typecheck error. |
| `useTerpNavigate` | Navigate by manifest path: `navigate({ to: "/records/:recordId", params: { recordId } })`. An undeclared path is a typecheck error and a parameterised route requires its params — a typo'd path used to be a dead link that shipped green. Takes the manifest's `:id` spelling and translates to the router's `$id`. |
| `useRouteSearch` | Read a declared route's query-string keys, typed: `const { status, page } = useRouteSearch("/records")` (ADR 0096). Every value is `string | undefined`, and an undeclared key is a typecheck error — so a filtered list screen stays inside the checked seam instead of reaching for the router's own `useSearch`. Declare them in the manifest: `search: ["status", "page"]`. |
| `ModuleNav` | Secondary horizontal tabs for intra-module sub-pages (real routes, not state). |
| `PageActions` | The page header's action cluster: `primary`, `secondary` nodes, `secondaryActions` descriptors and an `overflow` menu. The cluster follows the viewport AND the count — below the widest region a supporting action with an icon drops its label for it only when the slot holds more than one action, and on a phone the supporting actions fold into the overflow menu only when the slot holds more than two — while the primary action keeps its label at every width. It is the way a page's actions should be written: it wraps rather than running off the screen, and it collapses as room runs out, which a row of plain buttons cannot. Only `secondaryActions` can follow the viewport: a `secondary` node's label is inside the caller's tree and can only be shown or hidden. |

### Typed route paths and params (generated, ADR 0092)

`buildAppRouter` realises routes at runtime from manifest data, which leaves TanStack
Router's type registry empty: nothing checks a route path or a param name, so a typo'd
path is a dead link and a typo'd param silently reads `undefined`. The manifests are
static data, so the check is generated from them:

```bash
npm --prefix frontend run routes     # or: uv run terp routes
```

`terp-routes` reads every `src/modules/<name>/module.tsx` manifest and writes a
**committed** `src/routes.gen.d.ts` that augments `TerpRouteTable`:

```ts
declare module "@terpjs/react-core" {
  interface TerpRouteTable {
    "/records": Record<never, never>;
    "/records/:recordId": { recordId: string };
  }
}
```

From then on `useRouteParams("/records/:recordId")` is exact, `useRouteParam` refuses a
param no route declares, `useRouteSearch` is keyed to the route's declared query-string
keys, and `useTerpNavigate` refuses an undeclared path (or an undeclared `search` key). Regenerate
after changing a manifest route — `terp verify`'s `routes-drift` check refuses a stale
table and names the command (it runs before the typecheck, so a stale table reads as
"regenerate", not as errors in your own screens). A route whose `path` is not a plain
string literal is refused with its file and line rather than silently omitted: a partial
table would turn a real path into a type error. Routes a packaged area mounts (the admin
area) are not keyed — the file stays a pure function of the app's own manifests. Without
a generated file every helper falls back to `string`, so adopting is opt-in: add the
`routes` script, generate, commit.

### Stable links and parameter kinds (ADR 0277)

Link to the key that stays with a record across deletions and reordering. In the
module manifest, declare the kinds of all parameters on the route together.

```ts
{ path: "/records/:recordId", view: "RecordDetail", params: { recordId: "uuid" } }
```

```tsx
import { routeParam } from "@terpjs/contract";
import { useTerpNavigate } from "@terpjs/react-core";

const navigate = useTerpNavigate();
void navigate({ to: "/records/:recordId", params: { recordId: routeParam("uuid", row.id) } });
```

`useRouteParams("/records/:recordId")` returns the checked value, ready to pass
to another UUID route. Use `isRouteParam(kind, value)` when the caller can
recover from bad input. `routeParam` throws on bad input.

| Kind | Accepted URL text |
| --- | --- |
| `uuid` | Hyphenated UUID, any version |
| `integer` | Signed decimal without leading zeroes, kept as text to preserve precision |
| `slug` | ASCII letters and digits separated by single hyphens or underscores |
| `string` | Any nonempty segment except `.` and `..`, including domain names and Unicode |

Use `npm --prefix frontend run routes -- --inspect` to preview suggestions.
Review each suggestion against the domain. A name ending in `Id` can still
refer to a slug or an external key. Regenerate and typecheck after editing.
An app that exists can opt in one route at a time, together with the routes below it:
when `/records/:recordId/lines` declares nothing and its view reads
`useRouteParams("/records/:recordId")`, a wrong address there ends in an error and not in
the missing-item page. With the routes script
`terp-routes --require-params`, which the template writes, each new route with a
parameter has to declare it. A route that the committed table already holds without
a declaration stays as it is, and `npm run routes` names it.

An invalid bookmark shows a localized missing-item page, and so does an address that no route has.
For the last one a `defaultNotFoundComponent` that the app sets on its router comes first. A route can name
an `invalidParamsView` for migration, next to its `params`. Register it in the module's views, read
the original values with `useRouteParam`, validate them before use and pass
`replace: true` to navigation after a successful lookup. Only redirect when
the old address identifies a single record reliably.

`terp verify --only frontend-screens` opens a route with the id of an example row that has
the declared kind. When there is none, as for a route that takes a number, it names the
route as not opened: a link on a screen leads the check there. A link that gives the
route another kind of value is red. When the route has a recovery view, the check opens
that one through the link and names the link: a link on a screen of the app should lead
to the record. The recovery view does not count as the route.

### Slot-typed layout contracts (opt-in, ADR 0079)

An app can ratchet the archetype control further with a named **layout contract**,
declared once in a checked-in `layout-contract.json` next to the frontend sources
(`{ "contract": "standard" }`) and read by both halves: the `terp/layout-contract` lint
rule finds the file on disk, and `main.tsx` imports it —
`renderTerpApp({ layout })`. The same file carries the palette the app opens on
(`defaultTheme`) and the shell's own shape under `shell` (`density`, `navPlacement`,
`contentWidth`, the `navGroups` a module's `NavItem.group` names by id, and the `brand` marks
as paths), which is what lets a tool read and rewrite those choices instead of them living
only in TypeScript. Declaring a key in the file AND
passing the matching bootstrap option is refused when the router is composed, with both
sources named; `layoutContract: "standard"` on its own still works for an app that would
rather write code than check in a file. Each governed archetype's body slot then accepts **only** the contract's
components — `standard`: hub bodies hold `HubCard` only; overview bodies hold
`DataView` / `ResourceList` / `ModuleNav` / `Stack` / `Card` / `Divider` / `Text` plus
the framework states (`EmptyState` / `ErrorState` / `LoadingState` / `Alert`) and
`ConfirmDialog`; detail bodies hold `DetailList` / `DetailListGroup` / `Stack` / `Tabs` /
`ModuleNav` / `DataView` / `Card` / `Grid` / `Divider` / `Text` plus the same states. The asymmetry is
deliberate and pinned by tests rather than left to the table: `Grid` joins **detail**
bodies only (an overview body is a collection, and a grid of summary cards is a hub,
which has its own archetype), while `Heading` joins **neither** — a heading in a governed
body must own its section, and `Card` is how a section is owned. The plain `Page`'s body stays
unconstrained (the sanctioned home for a bespoke screen). Two rules belong to the frame rather
than to a body, so they hold on every page, the plain one included (ADR 0169 §4): a `summary`
band holds only `Stat` / `StatGroup` / `StatusHistory` / `Badge` / `Text`, and at most one figure on a page is its
`headline` — the lint counts the static JSX of a page element, taking the larger branch of a
conditional, and the runtime counts the rendered page. Only the slot's **direct** children are governed — an allowed
container's own subtree (a `Card` body, a `Stack` of rows) is the app's to compose.
Enforcement is two-layer and fail-closed: the lint rule checks static JSX
children; the archetypes verify the rendered DOM (sanctioned components stamp a
`data-terp` marker) and refuse a non-conforming view with the **same directive
message** — contract, slot, what was found, what is allowed, and the fix — so a
failing check tells the author (human or agent) exactly how to build the screen.
`LAYOUT_CONTRACTS` exports the table; no config means no checks (fully backwards
compatible). Every exported archetype must appear in it or name its reason for not
appearing — an archetype missing from the table is silently ungoverned by both halves,
which used to be a green build. The one opt-out is a justified `// terp-allow-layout-contract: <reason>`
marker, counted by the escape-hatch budget.

## Data

| Export | Use |
|---|---|
| `DataView` + family | **The single sanctioned surface for data collections**: repository-driven table/card view with search, sorting, pagination, column management, selection + batch actions, row actions, expandable rows, persisted view preferences, and pointer/keyboard row activation for overview-to-detail navigation. A collection that is one section of a page takes `title`, its heading with its count beside it once read; a column takes `status` for a dot before its word, `bar` for its numbers drawn as bars against the largest shown, or `history` for each row's recent runs as a `StatusHistory` (ADR 0169 §5, §6). See [`src/dataview/README.md`](src/dataview/README.md) for the full guide (client-side and server-side recipes). |
| `InMemoryDataViewRepository`, `HttpDataViewRepository` | Data repositories (client-side / server-side); `useServerDataView` keeps server query state in the URL. Tell a server-side one what the endpoint sorts: `sort: false`, or the ids of those columns. Only those headers are then sort buttons. |
| `InMemoryViewStateRepository`, `LocalStorageViewStateRepository` | Preference persistence seam. |
| `useResource` | Load rows and an optional total, reload, or create and reload. Pass `{ list, clearOnReload: true }` to clear both rows and total during a reload and after a failed read. The default keeps them. With `placeCreated` a created row is on screen as soon as it is saved: `create` returns the saved row, and `placeCreated(saved, page)` returns the rows to show, or `undefined` when the row may not belong on this page. The list is still read again, and the server's answer replaces it. `afterWrite` says that a change was saved and the read after it is in flight (`"refreshing"`) or failed (`"refresh_failed"`); `reload` writes nothing. |
| `useRecord` | Load one record, reload or mutate. For a validation result use `useRecord({ get, clearOnReload: true }, [id, version])` so `item` stays `null` until the latest read succeeds. Use `loading` and `error` to distinguish pending, failed and absent results. The server must still check any action. |
| `useRealtimeChannel` | The sanctioned typed SSE/WebSocket seam for the optional realtime capability: mints a short-lived one-use ticket via the authenticated generated client, validates every inbound JSON payload with the channel's runtime type guard, and exposes connection state / last message / WebSocket send. App modules never touch raw transports. |
| `useCreateDraft(initialDraft)` | An optional hook for custom create forms. Edit with `setDraft`, pass `submitting` to the button, and call `submit(value => save(value))`. It accepts one save at a time and preserves edits made during the request. `unsaved` says whether the draft differs from the one the form started with, for a `FormPage` that asks before it is left. A default that your own code puts in the draft later counts as a change. |
| `ResourceList` | The standard simple CRUD list screen: titled section, write-gated create form and row actions, loading/error/empty states, and a way to read the list again when a change was saved and that read failed. `module`, `action` (default `"write"`) and `permission` say who gets the form and the actions, as on `Authorized`; give it the `module` its rows belong to. Composable — screens needing more render their own React. |
| `routeFieldErrors` | Split a failure's `fields` into the ones this form renders (`shown`, ready for `Field`'s `error`) and whether anything was `leftover`. The branch that matters is `leftover`: a reason naming a field the form has no input for would otherwise set state nobody reads and suppress the toast on the way out, so the user presses Save and *nothing at all* happens. |
| `randomUuid` | A cryptographically random v4 UUID in every context. `crypto.randomUUID` is secure-context-only while `lib.dom` declares it unconditionally, so calling it on a plain-http origin is a synchronous `TypeError` that type-checks cleanly and never fires on localhost. Falls back to `crypto.getRandomValues` (not secure-context-gated) for the same entropy, and throws rather than reaching for `Math.random`. Reach for it wherever the client mints an id -- an `Idempotency-Key`, an optimistic row key. |
| `unwrap`, `unwrapOptional`, `ApiError` | Turn a generated-client result into data-or-throw; `ApiError` carries the envelope's `code` / `status` / `requestId`, plus `fields` — the per-field reasons of a 422, keyed by dotted path, ready to hand to `Field`'s `error` prop (`{}` when the failure names no field) — and `reasons`: each reason that has a code of its own, with its number (`{ code: "password_too_short", limit: 12 }`). `unwrapOptional` returns `null` on a 404 instead — for resources whose absence is a normal state (a `/latest` snapshot not yet published), the client-side analog of `BaseService.find` beside `get`. |
| `useFormatDate`, `useFormatDateTime`, `useFormatNumber` (and locale-explicit `formatDate` / `formatDateTime` / `formatNumber`) | Render a date or a number in the **app's** locale. `toLocaleDateString()` with no argument asks the browser, so an app shipping one language renders its own tables in whatever the visitor's OS is set to. The hooks read `LocaleProvider` and are `useCallback`-stable, so a column list built in a `useMemo` can depend on one. An absent or unparseable value renders as an em dash rather than throwing. |
| `FileUpload`, `useFileDownload` | The files-capability surface (ADR 0056/0057): a token-styled attachment picker that uploads through the typed client, and an authenticated download helper (a raw `<a href>` would carry no bearer token). |
| `useEndpointDownload`, `saveBlob` | Download an artifact the backend **generates** — an evidence bundle, a CSV export — which has no stored file id (ADR 0096). Goes through the session client, so it carries the base URL and bearer token and rejects a non-2xx instead of saving the error body under the intended filename. |

## Feedback & states

| Export | Use |
|---|---|
| `LoadingState`, `InlineSpinner` | Full loading block (announces itself) / compact inline glyph. |
| `EmptyState` | The standard "nothing here yet" block, with an `action` slot for the next step. |
| `ErrorState`, `describeError` | Human-readable failure block for a caught error. |
| `ErrorMessagesProvider`, `useErrorMessage` | Map stable backend error codes to copy; falls back to the envelope `detail`. The platform's own codes, with those of the users, tenants, sign-in and files capabilities, are worded by the active locale (`errorCode*` in `TerpStrings`), and an app's map wins over them. A weak password is worded by its reasons, with the numbers of the app's policy (`passwordToo*`). A request of `useTerpClient` that the app did not answer is worded too: no connection, an answer that breaks off, or any failure without the `detail` or `code` of the platform, such as a proxy's page while the server restarts. |
| `ToastProvider`, `useToast` | Transient success/error feedback (no toast library). |
| `ConfirmDialog` | Accessible confirmation modal (native `<dialog>`); use before any destructive action. When the action is refused, keep the dialog open and say why in it: an `Alert` in `description`, or the `error` of its `Field`. A toast is behind the dialog, where a screen reader cannot reach it, and it goes away by itself. Pass `isPending` while the request runs: the dialog then stays, also for Escape, and after a refusal the focus is on the field with the error, else on the button that was pressed. When it closes, the focus is back on what opened it. An entry of a `Menu` is gone by then, so call the menu's `close()` when the entry opens a dialog: the focus goes to the menu's button. The row menu of `DataView` and the menu of `PageActions` do that themselves. A modal is for a confirmation or an explicit post-action moment — an edit form or a detail view belongs in a routed page, or in an expanded row beside the thing it edits (ADR 0096 §4). |

## Forms & primitives

`Input`, `Select`, `Textarea` and `Combobox` give the native control a unique ID when
both `id` and `name` are missing or empty. The ID lasts for the mounted control’s lifetime.
Supply a `name` to include the value in native form submissions.

| Export | Use |
|---|---|
| `Button` | Token-styled command: `variant` (primary / secondary / danger / ghost), `size` (sm / md / lg, composing with density), `loading` (spinner in the icon slot, `aria-busy`, and disabled so a second click cannot start the request twice), `fullWidth` to fill the container instead of the label, and an optional leading `icon`. Content-sized by default. |
| `Input`, `Select`, `Textarea` | Token-styled controls with stable framework typography, independent of surrounding display text (raw elements are lint-refused). Numeric inputs suppress unthemeable browser steppers. `Input type="password"` grows a reveal toggle — the type decides, so there is no second export and no prop, and no app builds its own: a class from a CSS Module goes on a native element only (ADR 0217), never on `Input`. |
| `Select` options (`SelectOption<T>`) | Two forms. Pass `options={[{ value, label, disabled? }]}` with `onValueChange` when the choices are data — `T` is inferred from the list, so a closed enum is checked at both ends and the `event.target.value as Status` cast goes away; `placeholder` renders the disabled empty-valued leading row. Or pass `<option>` children as before. The two are mutually exclusive at the type level, so neither can silently ignore the other. |
| `Combobox` | Accessible autocomplete/typeahead single-select: filterable options, controlled or uncontrolled value, loading state, disabled state, and ARIA combobox/listbox keyboard navigation. The list opens on focus, a click or a key, but not when a refused save gives it the focus: the list would lie over the error. |
| `DatePicker`, `DateRangePicker` | Locale-aware calendar popover controls with keyboard-navigable month grids, month and year steps (Shift+PageUp/PageDown for a year), min/max bounds, and range selection for ERP date filters. |
| `DateTimeInput` | A date and time a person picks, sent as the instant it names: it shows an RFC 3339 instant as wall time in a zone (the browser's own, or `zone="Europe/Amsterdam"`) and sends what is picked as an instant with that zone's offset, which the API's timestamp fields require (ADR 0206). A wall time the clocks skip moves past the gap; one they repeat is the earlier. `Input type="datetime-local"` is lint-refused, since its value carries no offset. |
| `Checkbox` | Labelled checkbox with `checked` / `defaultChecked` and boolean `onChange`. |
| `Radio`, `RadioGroup` | Labelled radio and accessible grouped radio options with controlled or uncontrolled value. |
| `Switch` | Labelled boolean toggle (`role="switch"`) with `checked` / `defaultChecked` and boolean `onChange`. |
| `Tabs` | In-page (non-routed) tab set with `tablist` / `tab` / `tabpanel` roles, arrow-key navigation, and controlled or uncontrolled value. |
| `Avatar` | The initials tile: `from` (an email or a name) or explicit `initials`, and a closed `size` of `sm` (2rem, an account menu) or `md` (3.5rem, a profile header). `aria-hidden`, because the name it abbreviates is always rendered beside it. No `src`: `/me` carries no avatar URL, so an image slot would be a prop with nothing behind it. |
| `Badge` | Small status pill: `<Badge tone="success">Synced</Badge>` (or `label="Synced"`); `tone`: neutral / info / success / warning / danger. |
| `Meter` | One bounded value — a quota used, a score against its range — as a bar with the value printed beside it (ADR 0158). The bar **is** the native `<meter>` (`value`, `min` default 0, `max` default 1, and the optional `low` / `high` / `optimum` bands), styled from the sheet, so the browser draws the proportion and nothing renders an inline width. `label` is required and is the meter's **accessible name, not printed**: every place a quantity sits already has a visible caption — a `DetailList` term, a `Card` title, a `HubCard` title — so a meter goes inside one, and the standard layout contract refuses one loose in a body. `format` takes the `Intl.NumberFormatOptions` the `format` helpers take and defaults to a percentage, which is always the **share of the range** (`value={74} max={100}` prints `74%`, not Intl's `7,400%`); any other style prints the value itself, unclamped, so an overrun reads `120%` against a full bar. The printed copy is `aria-hidden` and handed to the element as `aria-valuetext`, so a screen reader hears it once — and so does a `HubCard` link whose stat is a meter. Bands are opt-in: with none the bar is one accent colour, and with any the fill takes success / warning / danger by region — reinforcing the printed value, never replacing words where the judgement matters. |
| `Stat` | One figure, with what it needs to be read (ADR 0169): `label`, a `value` printed in the app's locale through the `format` helpers (a string prints as written; `null` prints the dash), and optionally a `delta` — `{ value, sentiment, format?, label? }`, a pill carrying its sign whose tone is the **declared** sentiment (`"positive"` / `"negative"` / `"neutral"`, the caller's fact: more rejections is up and bad) and whose sentiment is also read out as a word — a `trend` of labelled points drawn as a sparkline (SVG geometry, coloured from the sheet) and read out as text, its data alternative, a `target` drawn as a `Meter` against its range and bands, and a `caption`. The surrounding page or card supplies the surface. `headline` emphasises the value using the accent colour and a heavier weight. The layout contract allows one headline per page. Phrasing content throughout, so it is valid inside a `HubCard`'s link. |
| `StatGroup` | Related figures wrap across the available width. Bare counts keep the label beside the value. Figures with a caption, trend, target or delta keep that detail below. Use it for the figures in a page’s `summary`. |
| `TrendChart` | Values over time (ADR 0158, ADR 0169 §6): `mark` `"line"` (the default), `"area"` or `"columns"`, an optional `comparison` series drawn dashed behind it and named in a legend, on a value axis of three round ticks. A line's axis starts where its data does; an area's and columns' keep zero, because their length is the value. Under ADR 0158's contract: SVG geometry with colour from the sheet (no inline style), numbers through the `format` helpers, no dependency, and the data as a visually hidden table that assistive technology reads in place of the hidden picture. A tile on the surface. |
| `BarChart` | Categories compared by length, in the order given — rank them first. The chart is its own table: each category a row header, its value printed, its bar a cell drawn for the eye. `max` overrides the largest value as the scale. |
| `ProportionBar` | A whole split into its parts along one bar, parted by hairlines, with a legend that says every part — its name, its count and its share. Parts that are states take their `tone`; the rest take the chart colours in order. |
| `Timeline` | Events in order on a line that joins them (ADR 0169 §5): each a `label` in words, a `when` printed in the app's locale inside a `<time>` carrying its instant, an optional `detail`, and a `tone` for its marker where the event changed a state — the label is always the word. An ordered list named by `label`. The packaged user and group screens show a record's own history with it, read from the audit trail narrowed to that record. |
| `StatusHistory` | How the recent runs of something ended, one cell per run, oldest first: each run a `{ label, outcome }`, an outcome a `{ label, tone }` declared once and reused. The latest ending is printed and every run is read out. Phrasing content, so it sits in a page's `summary` band, a collection's cell (`history` on a `DataView` column) or a hub card's link. |
| `Tooltip` | Accessible focus/hover tooltip that describes its trigger with `aria-describedby`. The bubble is portalled to the body — or into the dialog its trigger sits in, since nothing outside a modal dialog paints above it — and placed from measurements — above the trigger, or below when there is no room — and kept inside the window, so a scroll container (a DataView cell) cannot clip it and a trigger at the window's edge cannot push it off screen. |
| `Popover`, `Menu`, `MenuItem` | Shared anchored overlay and dropdown-menu primitives: body-portaled, viewport-aware panels that escape scroll/table clipping, with outside-click/Escape close, focus return, selected-item semantics, and roving keyboard navigation. |
| `Alert` | Inline banner for persistent feedback (`tone`: neutral / info / success / warning / danger); warnings and danger announce as `alert`, others as `status`. `actions` puts what the reader can do about it — one or two `Button`s — inside the alert, under its message, rather than in a row the caller builds beside it (ADR 0169 §5). |
| `Markdown` | Safe, dependency-free markdown renderer for headings, paragraphs, bold, italic, inline code, code blocks, lists, and safe links; raw HTML is rendered as text and never passed through. |
| `Field` | Label + control + hint/error wrapper for one form field. Fields side by side in a `Grid` (or a `FieldRow`) share a label line and a control line, so a label that wraps or a hint under one control moves no other field's control. The error is announced (`role="alert"`) as well as described, because `aria-describedby` alone is silent for a rejection that arrives after focus has left the control. After a refused save in a `Stack as="form"` the first field with an error, in the order of the page, takes the focus and is scrolled into view with its label and its error. Of a field that is higher than the screen the error can be out of sight. |
| `FieldRow` | Several `Field`s side by side, with their labels on one **shared line** and their bodies — each control with whatever its field says under it — on the next. (A `Grid` whose children are all fields now does this by itself; `FieldRow` is for a row that also holds an action.) A field is as tall as its label, its control *and* whatever it has to say, so neither flex alignment is right: `align="end"` lines up the messages, so a field that grows a hint lifts its own control above its neighbours' and a bare action button sinks to the depth of the longest error on the row; `align="start"` lines up the labels, which fixes the fields and leaves the button riding above the controls. A flex row can align one **edge** of a box and the thing that has to line up here is a band in the middle of it, so the row owns two rows and each field becomes a `subgrid` of them — the instrument `DetailListGroup` already uses, for the same reason. Anything that is not a field lands on the control line, which is a placement rather than a wrapper, so a remove button keeps its own element and its own name. `gap` moves the **column** gap only: the row gap is each field's internal label-to-control measure, shared by every field on the row. Below the viewport cutover it is one column at full width — three controls and an action do not fit a phone, and that is also where the alignment problem stops existing. |
| `QuietActions` | A value with an action attached, where the action is **quiet until someone reaches for it** — a copyable identifier, a row's remove, a list item's open. Five copyable digests on one card meant five copy buttons competing with the five values they applied to. The space is **reserved, not collapsed**: the action fades rather than appears, so nothing moves when a pointer arrives. Three things make it safe rather than merely quiet — the resting state sits behind `@media (hover: hover)`, so a touch screen with no hover to reveal anything gets a visible control instead of an invisible tappable one; it reveals on `:focus-within` as well as hover, because opacity does not remove an element from the tab order and a keyboard must never land on something it cannot see; and opacity is not `visibility`, so the action is announced, named and operable throughout. The actions are a slot, the same one `Card` publishes, rather than a convention about which children count. |

## Layout

Choose the layout for the user’s task. Compose existing controls and use the body of
a plain `Page` when a screen needs its own layout. A component can import a sibling
`./Board.module.css` with a static default import and use `className={styles.board}`.
Use local class selectors, a class on a native element only, and the palette's roles for paint:
`--color-fg-default`, `-muted` or `-subtle` for ink, `--color-bg-canvas`, `-surface` or
`-subtle` for a surface, a `--color-border-*` token for a border; set ink and type on an element
that holds only the app's own text. Use the spacing and type scale tokens for lengths and type.
Responsive rules can use `@media` or `@container`. Keep keyboard focus visible and
check the layout in narrow viewports and each supported theme. The following primitives implement common layouts.

| Export | Use |
|---|---|
| `Stack` | The layout primitive: a flex container with a token gap. Vertical by default (forms, sections); `direction="row"` + `justify` for toolbars; `as="form"` etc. for semantics. `as="form"` also takes care of the focus after a refused save, once for each submit: it goes to the first field with an error (any control with `aria-invalid="true"`, in a group of choices the chosen or the first one), else back to the button that was switched off while it saved, without a scroll. Somebody who types, opens a list or goes elsewhere in the meantime keeps it, and so does an app that moves it to another control itself. An error that comes after the save has ended moves nothing. The form knows that the save has ended when the promise that `onSubmit` returns is settled and the pressed button is on again, so pass an `async` function and give the button `loading` or `disabled`. `padding` insets on the same token scale; `direction` and `gap` also take a `{ narrow, wide }` pair, which changes over at the one viewport cutover the shell and the DataView already use. |
| `Grid` | The two-dimensional primitive, and the one that lifts a real ceiling — a two-column form could not be expressed at all before it. `columns` takes a fixed 1–4 or `"auto"` (the default), which reflows to whatever the **container** can hold with no breakpoint anywhere; `minColumn` is the track floor for `auto`; `gap` indexes the spacing scale; `align` is a closed four. `template` lays out a page section instead (ADR 0169 §2): `"2:1"`, `"1:2"` and `"3:1"` for a main track beside a narrower one, `"1:1"`, `"1:1:1"` and `"1:1:1:1"` for equal ones — and every template gives up its tracks at the one cutover (to one, and the four-track set to two), which a fixed count does not, so a template is how a section is laid out and `columns={4}` is not. The types refuse a template beside a count. Renders no inline style. No `span`, and therefore no twelve-column option — asymmetry is a template on the parent, so a row cannot go ragged whatever renders in it. |
| `Card` | A token-styled frame (a border, a radius, padding and the same `--color-bg-surface` and `--shadow-surface` as a standalone table) grouping one block of a page — the sanctioned visual separation between sections. Optional header, shaped like the page band: `title` (semantic `<h3>`) with the `actions` slot beside it when they fit (they wrap under it, and wrap their own buttons, when they do not), then the muted `description` on a line of its own at full width — so a sentence of description no longer wraps in a narrow column beside a button. `variant="plain"` keeps the heading and drops the box, for a titled region inside something that is already a surface — a section whose body is a `DataView` gets a border inside a border otherwise. There is no separate `Section` or `Surface`: both are this element with declarations removed. |
| `Divider` | A rule between groups, as a semantic `<hr>` so the separation reaches the accessibility tree — `Separator` under its other name, shipped once. `orientation="vertical"` takes its height from its flex or grid line rather than inventing one, so it works between the items of a row `Stack` and is zero-height in a block parent. |
| `DetailList` | Token-styled label/value pairs as a semantic `<dl>` (record metadata, expanded-row summaries). A real grid. The default `layout="stacked"` puts each label above its value — the one layout with no label-to-value spacing to get wrong; `"aligned"` puts every label in a shared column so the values line up, `"inline"` runs `Label: value` on one line, `"grid"` is the ruled grid — each pair a cell, as many to a row as fit at 11rem, divided by hairline rules, for a record whose facts are many and short (ADR 0169 §5) — and `columns` takes two pairs per row. Tracks are floored at zero and long values wrap, so a 64-character digest no longer pushes the list past its container. Both non-inline layouts mute their label to the small, regular step — at the value's own size and weight a card of labelled values is a wall of bold text — and space their rows so a pair groups; `gap` moves that distance on the spacing scale, and it is the **row** gap, since the column gap is the label-to-value distance. One pair can leave the shared column with `full`, which spans it across every track with its label above its value — the escape that stops a single wide value (a paragraph, a payload) from forcing the list to split in two, since two lists measure two label columns. `columns` also takes `"auto"`, which follows the **container** rather than the viewport: a pair is at least 9rem of label and 13rem of value, each floor capped at a share of the track so one pair always fits a narrow panel instead of overflowing it. The closed one-or-two keep the reflow at the framework's viewport cutover, where `Grid` deliberately does not for a fixed count. |
| `DetailListGroup` | Several `DetailList`s that share **one** measured label column. A card that shows a record in sections renders a list per section — the sections have their own headings and their own order, and one `<dl>` cannot carry that — and each list then measures its own label column, so the values in each land on a different vertical line: four lists, four gutters, on one card. The group owns the track list and each aligned list inside becomes a `subgrid` of it, so every label in every list is measured against the same track. Explicit rather than something `Card` infers from its children: a card that wants two different label widths has to be able to say so, and a card has no business knowing about `<dl>` tracks. Children other than lists span the whole group (a `Heading` between two sections, a `Divider`), which is the other half of why it is a wrapper. It shares the measure for `layout="aligned"` at the default single column — a `columns={2}` list keeps its own four tracks rather than being quietly folded into two — above the viewport cutover, and it degrades to exactly today's output where `subgrid` is unsupported. |
| `Heading` | A section heading inside a page body — `h2`–`h4`, with `size` a **separate** choice from `level` so a visually small `h2` is expressible without picking the wrong element. No level 1: `Page` renders the single `h1` of every routed view. |
| `Text` | Body copy with themeable ink — `tone` (default / muted / subtle), `size`, and an enumerable `measure` that caps the line length in `ch`. What a bare `<p>` in a module cannot be, since a bare element carries no marker for a rule to reach. |
| `Code` | An identifier or a snippet in the mono family. `block` wraps it in a focusable `<pre>`, which is what preserves the whitespace and what makes a long line scrollable by keyboard. |
| `Link` | A link with themeable ink, routing in-app paths through the surrounding router and degrading to a plain anchor outside one. An external `newTab` gets `rel="noreferrer"`. The boundary lint refuses a raw in-app `<a href="/…">`; this is the thing to use instead. |

Cards and full tables share the surface fill, subtle edge, container radius and resting
shadow. Use page spacing between tasks, smaller Stack gaps within a task and a Divider
where adjacent groups need an edge. A plain Card can label a standalone DataView.

Use a SplitPage for repeated selection with short details. Give a long record or a
full-width task a dedicated route.

A record reference or location in a `DetailPage` description stays visible on phones.
For a two-panel detail screen, `<Grid template="2:1" stackFirst="second">` puts the
second panel first in phone reading and keyboard order. Place reference facts in the
first panel and the task with its prerequisites in the second.

## The packaged admin area

Every Terp backend mounts the base-profile admin capabilities (users, groups +
access grants, audit); react-core ships the UI over them, so every app has a
working admin area on day one. `renderTerpApp` injects it by default: one
admin-gated **Admin** sidebar entry opens the `/admin` hub, whose cards lead to
the overviews; each overview breadcrumbs back to the hub (hub → overview →
detail, like every screen). Opt out with `adminArea: false`; ship only the
screens whose capabilities the app mounts with a sections object —
`adminArea: { groups: false }` leaves the groups out, first-class (a
dropped section loses its routes, hub card and stat call) — or override a
single screen by claiming its path from an app module.

| Export | Use |
|---|---|
| `adminModule` | The whole area as a `TerpModule` (manifest + views) — spread it manually into an L2 `buildAppRouter` composition. |
| `AdminHub` | `/admin`: cards into users / groups / audit with live totals. |
| `UsersAdmin`, `UserCreate`, `UserDetail` | `/admin/users`: clickable account overview; `/new`: dedicated provisioning page; `/$userId`: details with header actions and confirmation-gated role, status and password changes. |
| `GroupsAdmin`, `GroupCreate`, `GroupDetail` | `/admin/groups`: clickable group overview; `/new`: dedicated creation page; `/$groupId`: details with header deletion, member management and permission grants (destructive changes use confirmation dialogs; deletion cascades memberships + grants, ADR 0074). |
| `AuditLogAdmin` | `/admin/audit`: the append-only trail, rows expanding to identifiers + payload. |
| The tenants | `/admin/tenants`, `/new` and `/$tenantId`, in an app with tenants: open, close and rename one, and say who runs it. |
| Their people | `/admin/members` and `/new`: who belongs to the tenant the caller works in, with which role. Nobody changes themselves, or somebody with a higher role there. |

## Localization

| Export | Use |
|---|---|
| `UiTextProvider`, `Trans`, `useUiText`, `useStrings`, `resolveUiText`, `DEFAULT_STRINGS` | The `UiText` seam: descriptors for props, `Trans` for body copy, and framework strings through one resolver. `LocaleProvider` is the batteries-included catalog layer and refuses missing target-locale entries. A packaged module's nav label is a `FrameworkText` (`{ framework: "admin" }`), which `useUiText` reads from the active `TerpStrings` rather than the app's messages. |

## Testing components

Component tests run under vitest with `// @vitest-environment jsdom` at the top of the
file plus an explicit `afterEach(cleanup)` (the default environment is node). Run:

```bash
npm run -w @terpjs/react-core typecheck && npm run -w @terpjs/react-core test
```

jsdom has no `HTMLDialogElement.showModal/close`; `vitest.setup.ts` calls
`installDialogPolyfill()` from `@terpjs/react-core/testing` to supply them, so components may
use the native `<dialog>` freely.

### Testing an app that uses these components

A generated app's `frontend/vitest.setup.ts` installs the same polyfill, so an app's unit test
can open a `ConfirmDialog`, click Confirm or Cancel, or press Escape
(`fireEvent.keyDown(dialog, { key: "Escape" })`) and get what a browser would do — including
a pending dialog refusing to close. An app whose setup file predates it, or has diverged from
the template's, adds the call itself:

```ts
import { installDialogPolyfill } from "@terpjs/react-core/testing";

installDialogPolyfill();
```

`@terpjs/react-core/testing` is for test setup only and is not re-exported from the package
root, so none of it reaches a production bundle (ADR 0155). What the polyfill does not
reproduce — focus moving into the dialog and back to its opener, the inert page behind it — is
the Playwright suite's to test, in a real browser.

### Conversation input

Import `ConversationComposer` from `@terpjs/react-core` for a labelled
multiline draft with send, optional stop and inline error feedback. Pass the current
`draft`, `onDraftChange`, `onSend`, and the two localizable labels `messageLabel` and
`sendLabel`. Set `sendDisabled` while a submission is pending and clear the draft after
the server accepts it. The caller owns the conversation, run and provider connection.

### A conversation composed from units

Import only the parts your app uses. Each UI entry uses the public component
root, so the same tokens, stylesheet and localization context apply. The
logic-only reader can run without React. The existing composer stays at
the package root.

```ts
import { Conversation } from "@terpjs/react-core/conversations";
import { ConversationContext } from "@terpjs/react-core/conversations/context";
import { ConversationQueue } from "@terpjs/react-core/conversations/queue";
import { readConversationRun } from "@terpjs/react-core/conversations/run";
```

A plain app imports none of these entries. Implement an app-specific extension
in the app, then register it with the same map as a built-in extension.

`Conversation` accepts a labelled transcript, message content, the controlled
`composer` props, an optional working label, a resolved `plan` and an
`extensions` map of React components. It renders the points
`conversation.header`, `conversation.composer` and `conversation.footer` in
that order. Supply components by the extension names in the plan. Each receives
its point and the settings from the preset. The surface refuses an unknown
point or a missing component. Inspect `plan.omitted` for optional extensions
that the resolver could not place.

Each message has a stable `id`, a localizable `authorLabel` and `content`.
Plain text preserves line breaks and indentation and wraps long tokens.
A custom element controls its own formatting. Use localizable text for
`transcriptLabel` and the optional `workingLabel`.

The [sidebar example](../../../presets/chat-sidebar/) resolves the `recorded`
provider of `assistant@1` and two independent extensions. Use
`ConversationContext` for a context meter and `ConversationQueue` for queued
drafts. The app supplies their state, translated labels and actions. Removing
an extension from the plan removes its UI. An optional attachment extension
needs the files capability. The example records its absence in the plan.

`readConversationRun(events, matchesSchema)` replays one complete run. The
second argument is a validator for the pinned `conversation-events.schema.json`
from `@terpjs/spec`. The reader also checks bounds and stream order. It returns
a transcript, tool states, usage, interruptions and outcome. A refused stream
raises `ConversationStreamError` with the event index and rule. Use the
content appropriate to the app for each item. Keep provider connections,
credentials and persistence in the app's backend.
