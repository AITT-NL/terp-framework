# @terpjs/workbench

Every component `@terpjs/react-core` ships, in every variant it has, in every theme, on one
page — plus the visual baselines taken from it.

Private and never published. It exists because two things were missing: a catalog (the
react-core README lists components in prose, so "what does this look like, and what states
does it have" had no answer short of reading the source), and a way to *see* a styling change
(the package ships no runnable surface, so a token or component edit was reviewed by reading
a diff).

```bash
npm run dev        # the workbench at http://localhost:5175
npm run visual     # all five lanes at once — see the flake note before trusting a red run
npm run visual:screens  # one lane at a time, which is what CI does and what is reliable
npm run visual:a11y
npm run visual:keyboard
npm run visual:computed
npm run visual:directions
npm run visual:update   # re-record the screenshots, after an intended change
npm run typecheck
```

`npm run visual` is the convenient command and **not** the trustworthy one on a busy
machine: it starts all five lanes in one Playwright process, which is itself the
contention condition described under "No retries" below. CI never runs it — the workflow
runs each lane as its own command, on runners of their own, with the accessibility lane split
across four of them by Playwright's `--shard`. Reach for the per-lane scripts when a result
has to mean something.

`SPECIMEN_GROUPS` in `src/specimens.tsx` is the whole inventory — one group per section of the
catalog page — and `ALL_SPECIMENS` flattens it. **No total is written down here, and that is
deliberate.** One was, and it rotted: this paragraph claimed 107 specimens and 759 checks
while the suite held 127 and 914. `review.test.tsx`'s header carried a tally of its own tests
that was wrong four commits later, and the sheet's count of the sites wearing `iconbutton`
said sixteen when a seventeenth had shipped. Three times, in one
release, for one reason: a running count in prose disagrees with the thing it counts and
nothing goes red when it does. What is stable is the SHAPE of each lane, so that is what this
says. `N` below is `ALL_SPECIMENS.length`.

- **accessibility** (`visual/a11y.spec.ts`) — every specimen in **every** shipped theme, plus
  one standalone check that the contrast allowance list has not grown a theme added after the
  lane existed. `1 + 5N`.
- **screenshots** (`visual/specimens.spec.ts`) — every specimen in the **two default** themes
  (see "Which themes get which lane" below), plus four standalone checks: every specimen
  present exactly once, every specimen with asynchronous content declaring what to wait for,
  the `LINUX_ONLY` set matching exactly what the win32 baselines are missing, and the CI image
  tag still naming the Playwright version in `package-lock.json`. `4 + 2N`, and off linux the
  `LINUX_ONLY` names are skipped rather than compared.
- **keyboard** (`visual/keyboard.spec.ts`) — where a keystroke sends focus, which neither a
  resting screenshot nor a static tree can say. One test per property, not per specimen. Where it
  goes when another page is opened is tested on `/?app` (`src/RoutedApp.tsx`), a small app with
  the real router and the browser's own addresses. So is where it goes after a refused save: its page
  "New order" is a form longer than the screen, and gets its answer when the test gives it.
- **computed** (`visual/computed.spec.ts`) — the resolved values no picture and no static tree can see,
  including every duration, easing and cursor that the screenshot lane's
  `animations: "disabled"` hides. One test per property. What a dialog does when a person answers it
  is tested here and in the keyboard lane on `/?questions` (`src/Questions.tsx`), a page that asks from
  a button, the menu of a page and the menu of a row, and gets its answer when the test gives it.
- **directions** (`visual/directions.spec.ts`) — the type and shape roles resolved under three
  reference looks that are not the default (`visual/reference-directions.ts`, ADR 0226), each
  injected as an app's `theme.css` arrives: the buttons, fields, cards, empty states, record
  cards and titles it reads each take their role, whatever the look sets it to, and every
  multi-line field takes the capped corner. Three tests per look, and no baselines.

### Compare reference looks

For a portable copy, run `npm run build:editor -w terp-workbench` at the
repository root. Open `apps/workbench/dist/terp-editor.html` in a browser.
The file includes its fonts, styles, icons and example records. It starts
in the form gallery and works offline. A regular workbench build replaces
the contents of `dist`, so build the editor last if you need both.

Open **Compare looks** or visit
[`?review=overview-page&look=harbor`](http://localhost:5175/?review=overview-page&look=harbor).
Select **Compare** for a gallery of the same sample screen in all eight starting
looks. Pick a screen, try **Phone** or **Grayscale**, then open a tile with a click
or the keyboard. The snapshots use the original sample records. Closing the
gallery returns to your working screen, including unsaved edits. Selecting a
different screen opens that screen, so save first.

Use **Preview screen** to jump directly to a screen. **Sign in** previews the
framework's `LoginFrame` with read-only controls. **Open workspace preview** opens
the home screen. Real apps keep their own sign-in flow, validation and providers.

Try a search, open a record and edit its configuration. Sample records live in session
storage. Switch styles while working to see what changes on the same screen.

| Starting look | Suits | What to look for |
|---|---|---|
| Harbor | A small set of everyday tasks | Separate figure tiles, horizontal navigation, spacious rows and rounded actions |
| Civic | Reading and writing longer records | Numbered rows, a centred masthead, serif titles and square controls |
| Dispatch | Monitoring a busy queue | Compact table, sharp icons and a create action in the toolbar |
| Livery | Customer service | A grid of record cards, raised buttons and a floating berry sidebar |
| Atlas | Tracking cases across systems | A list beside a live preview with an edit action |
| Grove | Reviewing a few items at a time | A floating header with a summary beside the records and a centred form |
| Orbit | Scanning operational metrics | Progress indicators, centred navigation and source cards |
| Weave | Handling work by status | A board with a count for each group on the current page |

Open **Records → Directory** to see a searchable `ResourceList` and figures as
they appear in a starter module. Switch between Civic, Dispatch and Livery to
compare a numbered register, compact rows and a card grid with the same data.

Use **Page layout** to change the composition and start with its suggested screen
settings. You can then change them individually. **Brand mark** changes both the
preview logo and the browser tab. **Symbol set** chooses the drawings and **Icon style**
controls how they are rendered. Each family supplies common navigation, action and data
icons. Other names use the base set.

**Customize** lets you combine colours, typography, shapes and spacing.
In **Sign-in, home & lists**, choose the signed-out design, the layout of a
`HubPage` and the markers of a `ResourceList` separately. Choose **card** to
leave out the illustration. The **feature** and **split** home layouts give
prominence to the first visible destination. **List markers** can show initials
when the list provides `itemLabel`, or row numbers starting at one on each page. Move the
navigation, choose the width and density, then try **Summary** and **Desktop records**.
Under **Forms & records**, try the same form with numbered fields, a separate
introduction or a column of icons. **Record style** controls how a detail page
presents its sections and history. **Grids & actions → Detail layout** sets
the column ratio or stacks the panels. The two settings are independent.
Open a sample record and compare the seven runs in the activity log. Use the
previous and next links to visit other records. A new draft has no history.

Under **Navigation & mobile** choose a frame, label placement and current link marker.
Choose **Preview width** to try a drawer, bottom sheet or centred panel on a 320px
or 390px phone. **Phone links** places two to four ungrouped destinations at the
top, at the bottom or inside the menu. The full menu stays available. In Atlas,
expand a record to see details below it. In Weave, scroll through status groups.
Open a form on desktop, edit it and change **Preview width**. **Exit preview**
returns to that form with the values you entered on the phone. Starting from a
list returns you to the list and keeps its search. Use **Create** or **Save
changes** to update the list. Unsubmitted edits live in memory for the current
screen. Reloading the editor or leaving that screen discards them. The gallery
always uses separate samples. **Grids & actions** also sets the column limit,
the location of the create action and title alignment.

Open **Library** to try icons and buttons in the selected palette. Filter the icons by
name or select a sample to copy its JSX. Supply a localised `label` for a button.
The icon style, primary button and icon position affect the application. Sample size
only changes the button examples. **Component details** controls individual edges,
corners and labels. Choose **Inherit**
to remove a single override. The address tracks the mix so you can share it or reload.
Switch to a different starting look and choose **Restore custom** to bring back your
most recent mix in this tab. **Reset** returns to the selected starting point.

**Export** offers four files. The commands below print the matching starting values
from an app's installed frontend.

| File | Command | Where to use it |
|---|---|---|
| `theme.css` | `npx terp-look harbor` | Merge into `frontend/src/theme.css` and run `npm run lint` in the frontend. |
| `shell.json` | `npx terp-look harbor --shell` | Merge into `frontend/layout-contract.json`. Keep your brand and navigation groups. |
| `favicon.svg` | `npx terp-look harbor --mark` | Replace `frontend/public/favicon.svg` to update the browser tab and any logo that uses it. |
| `overview.ts` | `npx terp-look harbor --overview` | Pass `appearance` to `renderTerpApp`. Import `overview` on screens that use its layouts. |

```tsx
import { appearance, overview } from "./overview";

// In the bootstrap, keep the app's client, layout, modules and other options.
renderTerpApp({ ...options, appearance });

// In the overview component, put the action in exactly one place.
const inToolbar = overview.createAt === "toolbar";
return (
  <OverviewPage title={title} actions={inToolbar ? undefined : create}
    summary={<StatGroup layout={overview.summary}>{figures}</StatGroup>}>
    <DataView desktopLayout={overview.records} gridColumns={overview.gridColumns}
      toolbarTrailing={inToolbar ? create : undefined}
      repository={repository} columns={columns} />
  </OverviewPage>
);
```

The starter uses the favicon for the browser tab and `appearance.mark` for the
shell and sign-in. An existing `shell.brand.logo` or `logoDark` takes precedence.
If an older starter still points at `/favicon.svg`, remove that placeholder
reference to let the in-app mark follow the surface.
For a Weave board, supply `groupCardsBy` on the grid. For the Atlas preview, supply
`cardPreview` on the list. The [DataView guide](../../packages/frontend/react-core/src/dataview/README.md)
explains how to bind these to the app's own fields.

For two or three direct `Card` children, set `columns={overview.detail}` on
`DetailPage`. With a ratio, `sidebar` and `article` place the third panel beside
the first two. Omit the third when there is no history. A custom arrangement
can still use `Grid` or `Stack` directly. [ReviewWorkflow.tsx](src/ReviewWorkflow.tsx)
provides the example data, chart points and history actions. A record screen
in your app supplies its own values and chooses which of these to show.

For custom colours try `npx terp-look harbor --brand '#e35214' --nav '#182b52'`.
Midday and Night supply the full palettes, including their aliases and system preferences.
Twilight and Evening retain their own surfaces and pick up the dark accents and navigation.
Contrast retains its colours. To set the opening palette, opt into `defaultTheme`
when exporting. This key goes at the top level of `layout-contract.json`. Leave it
unchecked if the app already sets a default in code. The table/card toggle previews
the user's view choice. **Desktop records** sets the initial layout in `overview.ts`.

The catalogue and individual specimens also accept a starting look, for example
`?only=field-states&look=dispatch&theme=night`.

The [component roles](../../packages/frontend/contract/component-roles.json) implement the
first part of [ADR 0246](../../docs/decisions/0246-the-parts-of-a-component-have-roles-and-an-apps-look-is-its-own.md#reference-look-findings).
`npm run visual:directions` checks the sheets with the app lint and exercises navigation,
accessibility, customisation and export in Chromium.

Each `npm run visual:*` prints its own lane's total, and CI runs each lane as its own command
(the accessibility lane as four shards, each printing its part), so the numbers are always one
command away and never a claim in a file.

One specimen earns a note, because it is the only one whose subject is a token
rather than a component: `dataview-compact`. Comfortable density is the token sheet's
`:root` value, so every other DataView specimen renders identical geometry whether the
density tokens are read or hardcoded — which is exactly how four of them came to be
published with no reader at all. Stamping `data-density="compact"` is what makes them
observable: the compact view comes out 36px shorter than `dataview-full`, 32 of that from
cell padding and 4 from the search input's control height, which no DataView rule sets.

## The keyboard lane

`visual/keyboard.spec.ts`, and it is deliberately tiny. The screenshots capture the resting
state and axe reads a static tree, so neither says anything about where focus GOES when a key is
pressed — and stage 4 found two defects of exactly that shape while migrating overlays: a
calendar cursor that moved `tabIndex` without moving DOM focus, and a menu whose Tab handler
closed the panel while leaving focus on the node it was about to unmount.

One of those two cannot be gated by a unit test at all, which is why this is a browser lane
rather than more jsdom. The repaired calendar was still wrong across a month boundary, because
that move re-keys the week rows and unmounts the focused cell — and the browser then moves focus
to `<body>`, while jsdom leaves it on the detached node. The same unit test passes against the
bug and against the fix; measured both ways before this file existed.

It holds cases where a keystroke's effect on focus IS the contract, and nothing else. Anything
about appearance belongs in a baseline; anything about the static tree belongs to axe.

## The computed lane

`visual/computed.spec.ts`, and it exists because of a blind spot in the sentence above. "Anything
about appearance belongs in a baseline" is only true of appearance a baseline can *see*, and this
config sets `animations: "disabled"` — deliberately, so the spinner keyframes do not make every
run differ. The cost of that, which was not written down anywhere until now: **every duration and
easing in the sheet is invisible to the screenshot lane.** A transition at 150ms, at 400ms, or
gone entirely produces byte-identical baselines. axe reads a static tree and says nothing about
computed style either.

Phase 4 walked straight into it. Wiring the published motion scale into the sheet replaced 29
literal `150ms ease` / `100ms ease` pairs with `var()` reads, and a `var()` inside a shorthand
fails in one specific way: if the substitution is invalid, the whole declaration becomes invalid
at computed-value time and falls back to the property's **initial** value — `transition: all 0s
ease 0s`. Every element still paints identically at rest, every baseline still passes, axe still
finds nothing, and every transition in the package is silently dead. A structural test over the
sheet proves it *names* a token; only reading what the browser resolved can tell the difference.
Verified both ways before this file was trusted: a typo'd token name resolves
`transition-property` to `all`, and the lane fails on that assertion rather than on the number,
which is why the number is not the only thing asserted.

Its reduced-motion test gates a measurement the sheet had only claimed. That block's comment
says "measured, not assumed: under `prefers-reduced-motion` the sidebar, a nav link and a hub
card title all compute `transition-duration` 0s" — and nothing checked it. The three shapes
matter: `[data-terp]` reaches a marked element, while a nav link and a breadcrumb link are bare
`<a>`s that the block reaches only through selectors of their own. Reduced motion had already
been silently ignored once for exactly that reason.

Its third test is the honest half of `scrollbar-gutter: stable`, and it is worth reading before
writing anything else here, because the obvious version of it is vacuous and looks fine.
**This Chromium reserves no layout space for the viewport scrollbar at all.** With the
declaration removed, a solo specimen page and the many-screens-tall catalog both report a root
box of 1280 in a 1280 viewport, and the specimen card comes out at 1232 on both — so there is
no sideways jump in this browser to prevent, and an assertion that the two page shapes agree
passes identically before and after. It measures the browser, not the sheet. What is checkable
is the reservation itself: with the declaration the root box is 1270 on both shapes. The "no
jump" property is left to the browsers that take scrollbar space, which is most desktop Chrome
and Firefox on Windows and Linux — the users, just not the lane.

Two traps that cost time there, recorded so they cost it once. `documentElement.clientWidth`
cannot see any of this: for the root element it reports the viewport, so it reads 1280 whether
or not a gutter is reserved. Use `getBoundingClientRect()`. And making the harness model a
space-taking scrollbar is possible — Chromium takes a flag — and is deliberately not done,
because it would also give every **inner** scroll container a space-taking bar, starting with
the DataView's horizontal overflow, which is a change to component layout wearing a harness
change's clothes.

Its fourth test reads the three button cursors, which are the plainest case of a declaration no
lane can see: Playwright does not paint a pointer into a screenshot and axe does not read one,
so `cursor: pointer`, `not-allowed` and `progress` had no gate of any kind. The pair worth
checking is the last two. A loading button IS disabled — the component sets both — and the
disabled rule lives in `terp.state`, so a `data-loading` rule in `terp.base` loses on layer
order and the cursor silently stays `not-allowed`: it tells a user "you may not" where the truth
is "not yet". Verified by moving the rule into `terp.base`, where the resolved value comes back
`not-allowed` and both this lane and `styles.test.ts` fail.

Same scoping discipline as the keyboard lane: cases where the **resolved value** is the contract,
and nothing else.

## Why it is not inside react-core

`@terpjs/react-core` sets no `files` field, so npm packs everything in its directory — a
workbench living there would ship to every consumer. Keeping it outside also means it imports
react-core *by package name*, exactly as an app does, so it exercises the public export
surface rather than reaching into `src/`. Three of the first specimens written here failed to
typecheck against the real component props, which is the surface doing its job.

## Adding a specimen

Add an entry to `SPECIMEN_GROUPS` in `src/specimens.tsx`. The page and the visual suite both
render from that list, so there is nothing else to wire — a new entry gets a section on the
page, a baseline in each default theme, and an axe run in every theme.

Three rules, because both consumers depend on them:

- **Deterministic.** No `Date.now()`, no random ids, no live data. A specimen that renders
  differently on two runs makes its baseline worthless and trains people to re-record.
- **Controlled, not interactive.** Render stateful controls at a fixed value, so the shot is
  the state named in the title. Interaction belongs in an e2e suite.
- **One concern per specimen.** `button-variants` and `button-disabled` are separate so a
  disabled-state change cannot mask a variant change inside one baseline.

And two flags, both of which change how the lanes capture a specimen and both of which keep
it off the catalog page. `overlay: true` for a specimen that renders something open — see
"Overlays paint outside their box" below. And `viewport: { width, height }` for one whose
subject only exists at a width the pinned 1280x900 is not — see "A viewport of its own".

## How the visual suite is kept honest

**One screenshot per specimen, not per page.** A page-sized baseline is the obvious thing to
write and the wrong thing to have: any change anywhere re-records it, so the diff never names
a component and reviewers learn to accept the update. Per-specimen shots mean a `Card`
padding change fails `card-titled` and `card-bare` in both themes and nothing else.

**And one specimen per render, because clipping is not isolation.** Screenshotting one
element out of a full catalog page looks like it delivers the paragraph above, and does not.
A specimen sits wherever the specimens above it leave it, and that offset is usually
fractional — `text-inputs` sat at `y=2186.890625`. The fractional part decides the subpixel
phase every 1px border and glyph inside that box is rasterised at, so **adding a specimen
anywhere above re-records unrelated baselines below.** Measured, not inferred: adding fifteen
specimens moved `text-inputs` to `y=2457.703125` and repainted 4846 of its pixels, moved
`app-shell` and repainted 15222, and left `button-variants` — sitting at an integer `y=168` —
untouched. Six baselines changed for a change to none of their components.

That is the per-specimen promise failing in precisely the situation it exists for, and it
fails toward the same habit the pinned threshold exists to prevent: a reviewer who sees six
unrelated baselines move alongside a new specimen learns to accept baseline updates
wholesale. So the visual suite navigates to `?only=<id>`, which renders that specimen alone
at a fixed origin. Each test already did its own navigation, so this costs nothing, and a
specimen's baseline now depends on that specimen and nothing else. Verified by mutation both
ways: inserting a specimen above everything now changes no other baseline, and the
one-Tailwind-step token check below still fails the specimens it should.

Both lanes navigate that way. The a11y lane did keep loading the whole catalog for a while,
which cost it 250 full-page renders per run and eventually started timing out under parallel
load — a failure that reads as an accessibility violation and is a cold page. axe measures the
same thing either way, because the solo page reuses the same background and specimen card and
the run is scoped to one specimen regardless.

The bare address still renders the whole catalog. That is what a human opens, and what the
"every specimen is present exactly once" check reads.

**A baseline gates what a rule DOES, which is not always what it SAYS.** `Grid`'s auto-fit
tracks are the clean example, and the gap was measured rather than reasoned about. An auto-fit
grid quantises: a track floor only changes the rendered column count when it crosses a
threshold for the container's width. At `grid-min-column`'s 66rem, moving the `md` floor from
20rem to 22rem drops it from three columns to two and repaints 63,524 pixels — while moving it
from 20rem to **21rem changes nothing at all**, and all ten grid baselines pass.

So five specimens prove the attribute selects a different floor, and none of them proves *which*
floor. The values are pinned in `styles.test.ts` instead, which is the same division of labour
the shell declarations already use. Worth knowing before writing a specimen for anything
threshold-shaped — a media query, a `clamp()`, a `min()` — because the picture will look like
coverage either way.

## Overlays paint outside their box

Four framework surfaces are invisible to a per-specimen lane by default, and each escapes by a
different mechanism. `Popover` portals its panel to `document.body`, so the panel is not even a
descendant of the specimen. `ConfirmDialog` opens a native `<dialog>` with `showModal()`, which
renders in the top layer. The toast viewport is `position: fixed` at the corner of the screen.
And the plainest case is the one a maintainer is most likely to miss: an anchored panel that is
merely `position: absolute` inside the specimen — the `Combobox` listbox — still paints past the
element's bounding box, so it needs the flag exactly as much as a portal does. The screenshot lane clips to the specimen element's bounding box and the axe lane
scopes to it with `.include()`, so for all three the shot comes out as the trigger with nothing
next to it — and for `ConfirmDialog` as a *dimmed empty card*, because the `::backdrop` covers
the clip while the dialog does not. That is worse than having no specimen, because it looks
like coverage.

`overlay: true` changes three things:

- **The screenshot becomes a viewport shot** rather than an element shot. Nothing is lost:
  `?only=` has already reduced the page to one specimen at one fixed origin, and the viewport
  is pinned at 1280×900 with `deviceScaleFactor: 1`, so the baseline still depends on this
  specimen and nothing else. The per-specimen promise is kept by the address rather than by the
  clip.
- **axe widens from the specimen element to `body`**, which is where the portalled panel
  actually lives. `body` and not the whole page on purpose, so the document-level rules
  (`html-has-lang`, `document-title`) stay out — they belong to this app's shell, and the lane
  is a gate on react-core.
- **The catalog page shows a link instead of the node.** An open `ConfirmDialog` locks
  `document.body` scroll and makes every other specimen inert, and that page is both what a
  person browses and what the "every specimen is present exactly once" check reads. Open menus
  would also fight over focus, since a `Menu` moves focus to its first item on mount. The card
  and its `data-specimen` handle stay, so the presence check still counts it.

Verified by mutation, and by the half that matters: an unlabelled `<img>` placed inside the
portalled `Popover` panel is a real `image-alt` failure at WCAG 2.0 A, and the element-scoped
run reports **zero violations** for it in all five themes while the `body`-scoped run fails all
five. The widening is not tidiness; without it an open-panel specimen is a green run that
examined the trigger.

One sensitivity these specimens inherit rather than introduce: an open calendar renders a whole
month, so its baseline depends on the recording machine's timezone in the same way the closed
trigger's formatted date already did. Within one platform's baseline set that is stable, which
is the same footing the rest of the set stands on.

**The theme is in the URL.** The page reads `?theme=<name>` and sets `data-theme` on
`<html>` directly rather than going through `ThemeProvider`, which persists to
`localStorage` — a toggled theme would leak between runs and make a baseline depend on run
order. An address that fully determines the render is the whole trick. The theme names come
from the contract's published token manifest (`src/themes.ts`), so a theme added there is
renderable here with no edit to this app.

Two of them earn a different note, about what a MISSING specimen costs. The card layout
had none — the switch is internal state, driven by a media query at 768px or a toolbar
click, and the viewport is pinned at 1280 — so a pairing it renders had never been
measured by anything. The first card specimen failed `color-contrast` immediately, on
muted card text over a status-toned card, a defect that had shipped since the layout
existed. Note what axe could and could not do with it: it named **one** of the four
theme/tone combinations that fail, because a specimen renders two tones and the other
two failures live in tones it does not paint. Fixing what axe named would have left
three real failures standing. So the sub-components are rendered directly, at fixed
props — they are all exported — rather than by growing test-only props on `DataView`.

**Six specimens sit behind the auth seam** — four components' worth (`UserMenu`,
`ProfileView`, `ResourceList`'s write gate, `LoginView`), with `UserMenu` and `ResourceList`
contributing two each. They mount a `TerpProvider` against the dev server, whose
`workbench-mock-auth` middleware (`vite.config.ts`) answers the boot refresh and `/me` with
one fixed administrator — the determinism rule applied to the session, so these render
identically on every run with no backend. `ModuleNav` is the one component that needs a
router (it reads the live pathname to mark the active tab); its specimen supplies a memory
router pinned to one path, which is also what puts the active state in the picture.

## A viewport of its own

The config pins the viewport at 1280x900 so a baseline cannot depend on a window size. That is
right, and it also puts a whole class of declaration out of reach of both lanes: anything that
only applies at a width the pin is not. `styles.test.ts` said so about the shell in as many
words — the mobile variant needs 768 or less, the sidebar's `flex-shrink` bites only between
the breakpoint and wide — and asserted those rules as **text**, because "no baseline can hold
it" was true.

`viewport: { width, height }` on a specimen holds them. The per-specimen promise is untouched,
because the size is declared next to the node rather than being a property of the machine or
the run, and Playwright gives each test its own context so one specimen's viewport cannot leak
into another's. Verified: adding the first two viewport specimens left all 164 existing
baselines byte-identical.

Two of them exist now, and both were confirmed to paint their subject rather than assumed to:

- `app-shell-mobile` at 420x900 — the shell below its own breakpoint, drawer closed, which is
  the first picture of the mobile variant anywhere. Moving `appshell-main`'s tightened padding
  one step to the desktop value repaints 1,309 pixels here, in both themes, and nothing else.
- `app-shell-narrow` at 820x900 — the band just above the breakpoint, where the sidebar's
  `flex-shrink: 0` is the only thing keeping the rail at 15rem. Removing it repaints 124,797
  pixels here and leaves the other three shell specimens untouched.

The second one carries a lesson worth keeping: a narrower window was **not enough**. A flex row
under no pressure never asks an item whether it may shrink, so the specimen needs content with
a real min-content width — it renders a wide `DataView` — and with a short paragraph instead it
would have been a green baseline over an unexercised declaration, which is the shape this whole
file exists to distrust.

Like `overlay`, a viewport specimen renders a link on the catalog page instead of its node. At
the catalog's width the render would be the *wrong* composition under a title announcing the
right one, and a reader takes a picture at its word.

What a viewport cannot fix, and it is worth knowing before reaching for one: the mobile drawer's
own geometry and its backdrop are still text-only assertions, because on mobile the sidebar
renders only while the drawer is **open** and `drawerOpen` is internal state with no way in —
the same wall `defaultCollapsed` was added to get past for the icon rail, where four rules had
shipped unpainted behind it.

## Which themes get which lane

The two lanes cover different theme sets on purpose, and the asymmetry is the point.

**axe runs in every theme.** A new palette is exactly where an undeclared foreground/background
pairing goes wrong, and the static gate in `@terpjs/contract` can only measure pairings someone
thought to declare. This lane earned that scope immediately: it found five real defects in the
themes added in Phase 2c that the static gate could not see — the accent used as *text* on a
surface (selected tabs, active nav, the spinner) and `--color-neutral-500` as muted copy. Both
were fixed in the palettes rather than recorded as allowances.

**Screenshots cover the base theme and the OS-dark theme only** — what an app renders when
nobody chooses. Named themes differ from those in colour values alone; markup and geometry are
identical. A third, fourth and fifth set of per-specimen shots would therefore re-prove the
geometry the first two already prove, while tripling what a reviewer has to accept for a
one-line padding change — the same argument that made these shots per-specimen instead of
per-page. Widening it is a one-word change in `src/themes.ts` if Phase 3 turns out to need
per-theme geometry evidence.

**No retries.** A visual test that passes on retry is a flaky baseline, and hiding that behind
a retry is how a suite stops being evidence. Which means a flake has to be treated as a defect in
the harness, and one is on record: at 285 axe runs under eight parallel workers, three
contrast-theme input specimens failed `color-contrast` together on one full run, and all three
passed in isolation and on the next full run. axe resolves the computed foreground and background
of what the browser actually painted, so until layout and text rendering have finished it is
measuring a moving target — and the way that surfaces is a contrast violation on a specimen whose
colours are fine. The axe lane now awaits `document.fonts.ready` before analysing, which the
screenshot lane had always done and this one had not. Stated honestly: a flake that does not
reproduce cannot be shown to be fixed. If it returns, that asymmetry is no longer the explanation
and the next thing to suspect is the worker count.

It returned, and the worker count is the explanation. Recording it because the paragraph above
asked for exactly this and could not supply it: the flake now has a **reproducible trigger**.
Running the win32 suite and the linux suite at the same time on one 8-core machine — each
Playwright picking its own default of half the cores, so sixteen browser workers and two dev
servers over eight cores — failed `color-contrast` on four light-theme specimens together
(`actions/button-variants`, `actions/button-disabled`, `actions/button-with-icon`,
`actions/popover`). The same lane, in the same container, on the same commit, run alone: **391
passed**. Nothing in the palettes changed between the two runs.

So the shape is confirmed and the earlier diagnosis stands — axe measures what the browser has
painted so far, and a machine too busy to finish painting yields a contrast reading for a
specimen whose colours are fine. `document.fonts.ready` narrowed the window; it cannot close it,
because fonts being loaded is not the same as layout being settled. Two consequences worth
carrying: a red `color-contrast` result is only evidence when the lane had the machine to
itself, and the rule against running the Python suite and a browser lane together is really a
rule against running a browser lane beside **anything** heavy, including another browser lane.
Neither is a reason to add retries — a lane that needs a retry to pass is not evidence, and the
fix here is scheduling rather than tolerance.

It returned a third time, and the trigger is narrower than "two suites": **one** bare
`npx playwright test` is enough. That command runs every lane in a single Playwright
process — 759 tests over eight workers, the screenshot lane's dev server and page loads
competing with the axe lane's — and it failed `color-contrast` on three twilight specimens
together (`chrome/page-loading`, `chrome/page-error`, `chrome/hub-card-bare`). The axe lane
alone, same commit: all 81 twilight runs passed. The *identical* full command, run again:
573 passed. Same shape as before, one worker pool rather than two.

Which makes the scheduling rule concrete rather than advisory, and it had been missing its
commands: CI already runs the lanes as separate steps, so it never meets this
condition, while the README's own headline command did. There are per-lane scripts now.
A rule with no command behind it is only obeyable by remembering it.

**Recording the linux set from an uncommitted change:** export the worktree with
`git stash create` and `git archive`, and **stage first**. `git stash create` builds its commit
from the index and the worktree, so a file that is merely untracked is not in it — the export
then omits a brand-new module and the container fails with `Cannot find module`, several
minutes in, on a run that looked like it was going to work. `git add -A` before creating the
stash commit is the whole fix. The export must come from git rather than a copy for the reason
the image matters at all: a `node_modules` built on win32 does not run in the container.

**And once, in the SCREENSHOT lane** — the first time the flake has appeared outside axe, so
it is recorded rather than absorbed. On a full linux run in the container,
`dark/user-menu-open` failed by 95,396 pixels (ratio 0.09); the same test passed on the
recording run twenty minutes earlier, and all six `user-menu` cases passed in isolation
immediately after. A diff that size on a viewport shot is roughly the panel's own area, so the
panel was absent or elsewhere rather than a glyph being off.

Two explanations are already ruled out, which is the useful part. It is not a regression from
the change in flight: `UserMenu` does not use `DetailList`, so nothing that commit touched
reaches it. And it is not a paint at a stale position: `Popover` positions its panel in a
`useLayoutEffect`, which runs before paint, so an unpositioned panel is never painted by
construction — and `toHaveScreenshot` compares consecutive shots for stability on top of that.

No retry was added and no fix is claimed: a flake that does not reproduce cannot be shown to be
fixed, which is the same honesty the axe flake above was first recorded with. If it returns, the
next thing to suspect is the interaction between the portalled panel and the viewport-shot path
that `overlay: true` takes — every other specimen is an element shot, and this is the only
family where the subject is outside the element being measured.

**Baselines are split by platform** (`visual/__screenshots__/<platform>/`). Font
rasterisation and antialiasing differ between Windows and Linux by far more than any
tolerance that would still catch a real change, so a single shared set leaves whichever
platform did not record it permanently red. Each platform records and compares its own.

The `linux` set is complete, which is what lets every lane run in CI
(`.github/workflows/frontend.yml`). The `win32` set is **not**, and the specimens it is missing
are named in `LINUX_ONLY` in `visual/specimens.spec.ts`, skipped off linux, and held to the
directory contents by a test there — because the default for a missing baseline is to *write* it
and then fail, and this directory is in no ignore file while the recipe below says `git add -A`.
Together that turns "nobody could record this" into a committed baseline nobody verified, which
looks exactly like a real recording in review. Those specimens were authored on a machine where
Chrome and chrome-headless-shell are blocked by group policy, leaving the container as the only
recorder; recording their `win32` halves needs a working Windows browser and removing them from
the set in the same commit.

Both sets are recorded at the Playwright version `package-lock.json` pins — the `linux` set in
`mcr.microsoft.com/playwright:v<version>-noble`, which CI also runs the screenshot lane **inside**
rather than on the bare runner (the other four lanes too, for the browser build the image
carries), and the `win32` set on a Windows machine with the matching browser installed.

Naming a version here was itself a drift source: this paragraph said `v1.62.0` for the length of
a release that compared in `v1.63.0`. The number lives in `package-lock.json`, the workflow reads
it, and `specimens.spec.ts` refuses a mismatch between the two — so prose that repeats it can
only ever go stale.

Running the lane **inside** the image rather than on the bare runner is the load-bearing half of
the linux side: a GitHub runner shares Ubuntu's kernel with the image but not its font packages,
and fonts are the entire reason the sets are split in the first place. Comparing in the
environment that recorded is what makes the lane reproducible instead of hopeful.

The `win32` side has no such gate, and that is worth knowing rather than assuming. CI compares
`linux` only, so nothing fails when the Windows set falls behind — it did, by seventeen days and
one browser bump, and the lane that would have said so is the one nobody runs. Re-recording it
fixes the day; it does not fix the mechanism. See the issue linked from the page-band ADR.

The image tag tracks the Playwright version pinned in `package-lock.json`. Bumping one
without the other records against one browser build and compares against another, which
shows up as every baseline failing at once — a symptom worth recognising, because the
instinct it provokes is to re-record, and re-recording would bury the mismatch.

Before this, only `win32` was recorded and the lane was local-only, so a component
migration's zero-diff evidence was something a human produced on one machine. Phase 3's
fifty commits were gated that way; the `linux` set is what turns the same claim into
something CI can make.

**Two comparison knobs, both pinned.** `threshold` decides whether a single pixel counts as
different at all — a normalised YIQ colour distance — and `maxDiffPixels` decides how many
counted pixels are tolerable. They are not interchangeable, and pinning one while inheriting
the other is how this gate went blind for a while: only the pixel allowance was set, so
Playwright's default `threshold: 0.2` applied, and a status token moving one Tailwind step
(`#16a34a` → `#15803d`) produced **zero** differing pixels. Every baseline passed a change that
visibly repaints every badge in every app. Phase 2d found it by repainting ten specimens and
being told nothing had moved.

Now `threshold: 0.02` with `maxDiffPixels: 0`. Zero-tolerance is viable because within one
platform the render is deterministic — verified over three consecutive runs — and cross-platform
drift is already handled by separate baseline sets rather than by a tolerance.

Verified by mutation rather than assumed, and note what the *earlier* mutation missed: swapping
`--color-brand-primary` from `#2563eb` to `#dc2626` fails `light-button-variants` on 2679 pixels,
but blue-to-red clears a 0.2 threshold easily, so it only ever proved the gate catches *large*
changes. The check that matters is the small one: reverting the light success token by a single
Tailwind step now fails `badge-tones`, `alert-tones` and `detail-list`, and under the old
settings failed nothing at all.

## Accessibility

`visual/a11y.spec.ts` runs axe over every specimen in every shipped theme at WCAG 2.0/2.1 A
and AA —
realising the `a11y` lane the Terp Standard recommends and nothing implemented. Scoped per
specimen for the same reason the screenshots are: a page-wide run produces a list of
violations with no owner, and the first thing anyone does with an unattributed list is stop
reading it.

Every rule is held at zero, `color-contrast` included: `KNOWN_CONTRAST_FAILURES` is `[]` and
has been since 0.7.0 emptied it, as has `BELOW_AA` in `tokens.contrast.test.js`. The list
remains in the file as a shrink-only ratchet, and a companion test refuses to let a theme
added after the lane existed record an allowance at all — so the empty list is enforced, not
merely current.

The two lanes measure the same pairings from different ends, which is corroboration rather
than duplication, and axe reaches further: when the lists were last non-empty the static gate
named five pairings and axe found them in nine specimens, because every specimen containing a
primary button failed in dark and every one containing a `Badge` failed in light.

Writing this found a defect in the workbench rather than the framework: three specimens
rendered `Input`, `Select` and `Textarea` bare, with no accessible name, which is a genuine
WCAG failure. `field-states` passed throughout, because a `Field` supplies the name — so the
suite was right and the specimens were wrong. They now carry `aria-label`.

## Running the browser on a locked-down Windows machine

If `npm run visual` fails with `browserType.launch: spawn UNKNOWN`, the Playwright browsers
are installed under `%LOCALAPPDATA%\ms-playwright` and local policy is refusing to execute
them from there. The binary is present and complete; it simply cannot be spawned. Install them
somewhere policy allows and point Playwright at it:

```powershell
$env:PLAYWRIGHT_BROWSERS_PATH = "<a path outside AppData>"
npx playwright install chromium
```

Linux CI is unaffected and needs none of this.
