# 0097 — The shell is parameterised by tokens, and navigation is ordered groups

- **Amended 2026-12-20.** On desktop the sidebar carries its own toggle when the
  header has no other controls. Header navigation and header actions keep the bar.
  On phones an explicit `mobileTitle` wins. A single destination shows the product
  name. With several destinations the active section is preferred when known.
- **Status:** Accepted
- **Amended 2026-12-10:** The title size in §2 became a role with the same default ([ADR 0223 §1](0223-type-and-shape-have-roles-as-colour-does.md#1-four-role-tokens-join-the-contract)).
- **Date:** 2026-08-21
- **Amended by:** [ADR 0225](0225-the-bootstrap-sheets-declare-tokens.md) (2026-11-28): turning
  the scrollbar gutter off (§8) is a rule on `html`, not a token, so it goes in a stylesheet of the
  app's own under the `no-style-imports` marker rather than in `theme.css`.
- **Relates:** [ADR 0094](0094-attribute-keyed-styling.md) (the attribute-versus-inline line
  every new prop here is decided against), [ADR 0093](0093-semantic-token-layer-and-named-themes.md)
  (the token vocabulary the shell's geometry joins),
  [ADR 0079](0079-slot-typed-layout-contracts.md) (the slot tables new archetypes and new
  primitives must land in, on both halves),
  [ADR 0059](0059-strict-frontend-boundary-and-escape-hatch-budget.md) (app modules may not
  write `style` or `className` — the prohibition this ADR exists to make *survivable* rather
  than to loosen), and [ADR 0096](0096-typed-seams-cover-the-common-case.md) (the checked
  route seam whose `search` behaviour the navigation active-predicate is measured against).

---

## Context

Three structural blockers were diagnosed in `@terpjs/react-core`. Two are closed: the missing
semantic token layer (0093) and inline base styles (0094). The third is still open, and it is
different in kind from both — it is a **capability** ceiling, not a quality one.

`Stack` is the entire layout vocabulary: `as`, `direction`, `gap`, `align`, `justify`, `wrap`.
No padding, no grid, no columns, and no way to change direction at a breakpoint. `HubPage`'s
fixed `auto-fit` grid is the only grid in the framework. Because app modules may not write
`style` or `className` (0059), anything not expressible as nested `Stack`s is not merely
awkward to build — it is **unbuildable**. That is not a prediction; it has been paid for. A
fifteen-field form ships as one long vertical run because two columns cannot be expressed, and
a pipeline diagram was assembled out of `Badge`s joined by literal `{"→"}` string children,
which loses the direction of flow the moment `wrap` puts an arrow on a new line.

The important property of that evidence is *where* it came from: an app whose escape-hatch
budgets are both `{}`, with zero `terp-allow-*` markers, zero raw CSS, zero inline styles and
zero `className` across roughly three thousand lines. The guard rails held perfectly. So the
shortcoming is the framework's ceiling rather than app mess, and the pain was paid in
workarounds that stayed legal — which is exactly the pain no lint report can see.

The shell is the same story from the other end. Everything worth configuring is a module
constant, or — since 0094 moved base styles into the sheet — a literal in a rule: `15rem` and
`4rem` sidebar widths, a 768px breakpoint held in a `matchMedia` string, a three-rem header.
Most consequentially there is **no content max-width and no way to add one**, so a wide table
stretches edge to edge on a large monitor with no measure control anywhere in the framework.
The header spends three rem of vertical space on two icons — no page title, no breadcrumb, no
environment banner — and `renderTerpApp` does not pass `headerActions` through at all, so even
the slot that exists is unreachable from the one-call bootstrap every app uses.

And navigation. `NavItem` is `{label, to, icon?, role?}` — flat, no nesting, no badges, no
`exact` control, and **no ordering at all**: the sidebar's order is an accident of
`import.meta.glob` key order. `ICON_GLYPHS` is a `Record<string, ReactNode>` keyed by loose
string, so `NavItem.icon` is not type-checked and a typo degrades silently to an
initial-letter tile.

## Decision

### 1. Shell geometry is contract tokens, not props

The sidebar's expanded and collapsed widths, the header's height and the content measure are
CSS lengths. As props they are four inline styles on the shell root, and 0094 §3 is explicit
that a measured value stays inline — which would mean growing the inline-style ledger by four
sites for something that is not a measured value at all but a **theming knob**.

So they become published tokens instead: the sheet reads them and an app moves them from its
own unlayered `theme.css` with no prop surface whatsoever. Three properties follow, and the
third is why this is the right shape rather than merely a tidy one. `tokens.guard.test.ts`
already refuses any `var(--x)` the contract does not declare, so the knobs cannot be invented
locally. The ledger stays where it is. And the Studio gets four more manifest-published
controls for free, because the manifest is generated from the token sources — which is the
same leverage 2b bought and the reason a knob belongs in the token layer if it can live there.

**The one exception.** The mobile breakpoint cannot be a custom property: CSS forbids custom
properties in media-query conditions, and the shell reads it through `matchMedia` in
JavaScript, not through CSS at all. So the number is a literal wherever it is used.

**Amended in 4b.** This paragraph originally concluded that the breakpoint "stays a prop", and
that the responsive primitives would therefore key on the token while the shell's own cutover
would be overridable — "two knobs, one of them global". Building it produced the opposite and
better shape, so no prop was added. The literal now lives in exactly one module
(`./breakpoints.ts`), which `AppShell`, `DataView` and the stylesheet all take it from — it had
previously been written verbatim in two components, which is the duplication the diagnosis
named — and `tokens.guard.test.ts` holds all three against the published `--breakpoint-md` and
refuses a fourth copy anywhere in the package. One cutover, one spelling, one gate.

That leaves the question of an app *overriding* it open for 4d rather than answered here. If
the shell ever takes such a prop, the responsive primitives will not follow it, because a rule
in a shipped stylesheet cannot: that divergence would be real then, and the honest place to
record it is the commit that creates it.

### 2. The content measure is a page-grid constraint gated by a shell attribute — not a portal

The ask is a full-width band carrying the page's breadcrumbs and actions, above a content
column constrained to a readable measure. The obvious implementation is a portal: the shell
renders a band and `Page` publishes into it. That is rejected, for reasons that are facts
about this codebase rather than preferences.

`Page`'s runtime slot check reads `article.children` and drops the header by `tagName`. A
wrapper around the body — `display: contents` included, since the check is a DOM traversal and
the node is in the collection whether or not it generates a box — becomes the sole body-slot
child, matches no allow table, and fails **every governed page closed**. A portal does not
leave a node behind, so it would survive that; but `createPortal` needs a container that
exists when the child renders, and the shell can only publish one through state, so the first
commit renders locally and the second flips into the band. That is a visible one-frame jump on
every navigation, traded for nothing.

The mechanism chosen needs neither. `[data-terp="page"]` is **already** a grid
(`display: grid; grid-template-columns: minmax(0, 1fr)`), so the band is the page's existing
header keeping the full track while the article's other children are constrained to the
measure — gated on an enumerable attribute the shell stamps (`full` / `measure`), with the
measure itself a token from decision 1. Three things follow. Nothing moves for any app today,
because with the attribute absent not one declaration applies. `Page` keeps its `<header>`
element, so the slot check is untouched. And it works with no shell above it at all, which a
portal would not — the workbench renders `Page` standalone, and so do the tests.

**Amended in 0.14.0, by building the band this decision only reserved room for.** The
rejection of the portal stands and every fact behind it still holds. What was wrong is the
implicit claim that the grid trick was the *whole* feature: this section shipped a header
that keeps the full track, and called that "the band". It was a width, not chrome. A reader
asking for the shape described in the first paragraph — a full-width band above a
constrained column, reading as one piece with the app header — did not get it, because a
header at track width with no border, no height and no slots is indistinguishable from a
title row.

*The band is chrome now, and it still needs no portal.* Four declarations on the page
header, keyed on being inside `appshell-main`: a negative margin of one gutter each side so
it reaches the column's edge, that same gutter back as padding, `min-height:
var(--shell-header-height)` with `border-box`, and a bottom border. So it is the app
header's own height by reading the app header's own token, rather than by agreeing with it.

*The gutter became a token, and that was forced rather than chosen.* This section's own
comment claimed a bleed "would need a negative margin and therefore an inline site". The
negative margin is right; the inline site is not — the sheet knows both variants. But it
does need the padding and the margin to agree in sign across rules three hundred lines
apart, and the release that built this had just fixed a defect of exactly that species (the
shell header at `--space-4` against main at `--space-6`, which put the breadcrumb trail 8px
off the header on every desktop shell). So `--shell-gutter` is published under decision 1,
one remap moves it for a phone, and the header, main, the footer and the band all read it.

*The keying on `appshell-main` is what preserves this section's third consequence.*
"It works with no shell above it at all" is still true and is still tested: standalone —
the workbench, the unit tests — `Page` renders the same one-row band without the bleed,
because a negative margin with no `main` to escape would drag it out of its container.

*And the row absorbed the title, which is the part this section did not anticipate.* The
frame used to spend two rows: a crumb row, then an `h1`. They said the same thing twice, and
the duplication was in the component rather than in a reviewer's eye — `Page` built its
trail as `[...breadcrumbs, { label: title }]` and then rendered `<h1>{title}</h1>`. So the
trail's leaf **is** the `h1` (`Breadcrumbs`' `currentAs`), and every page renders a trail,
even one of a single crumb: an overview's title has to sit in the same boxes as a detail's
or the name moves when you open a record. `badges` and `description` fill the room the
second row used to take.

That last part reverses 4b's type-scale decision for `page-title` specifically, and the
reversal is narrow. `xl` was right when the title was a masthead; in a band the title is
chrome, so it is semibold at the trail's own size, because it is the trail's leaf. The
scale's top step keeps its other readers and `tokens.guard.test.ts` holds that end.

**Amendment for responsive page headers.** The current crumb remains the single heading.
The default now uses `xl` through the page title role in ADR 0223. At `sm` the page
name looked like another navigation link and was smaller than the headings inside it.
When the header has at most the medium breakpoint's width, the nearest parent link
sits above the title. Both labels can wrap. The header's available width decides this,
so a capped form gets the same layout on a desktop. The Civic reference form at a
390px viewport had squeezed a 302px heading into 241px and cut both labels short.

On these pages any visible badges and record description stay with the heading.
The actions share a separate row, with the labelled buttons using the available width.
A title without parents can still share its line with an action when both fit.
In wider headers the ancestor links and heading share a baseline when they fit.
At least half the width goes to the trail. Long titles can take the next line
while the actions stay together alongside the trail.

### 3. Responsive layout props key on media queries against the token breakpoint scale

The sheet contains exactly one `@media` block today (`prefers-reduced-motion`). The shell's
768px cutover is not a media query at all: it is `matchMedia` in the component, stamped onto
the shell root as `data-variant="mobile"`, with every consequence descending from that one
attribute. That is a good pattern and it does not generalise to `Stack` and `Grid`, which have
no single owning component to hold the state and must work outside a shell.

So responsive props become attribute pairs read under media queries whose breakpoints are the
token values, written as literals because CSS cannot read a custom property in a media
condition, and pinned against the tokens by a test so the two cannot drift.

**Amended in 4b, by building it.** Two parts of this turned out to be wrong in the same
direction — the design was broader than the need.

*One breakpoint, not a scale.* `Stack`'s responsive props take `{ narrow, wide }` around a
single cutover, and that cutover is the one `AppShell` and `DataView` already use, so a
toolbar changes over at exactly the width the chrome around it does. A scale of four would be
a rule per value per breakpoint in the sheet for cases nobody has asked for, which is the
vocabulary-without-a-consumer trap. And the two halves are a **partition by construction**
rather than by a chosen epsilon: the sheet's query is
`not all and (max-width: 768px)` — literally the complement of the string the components hand
to `matchMedia`, interpolated from one module so the two cannot drift. The conventional
`767.98px` / `768px` pairing would have worked and would also have moved the shell's existing
behaviour at exactly 768px, which a Stack prop has no business doing.

*`Grid` needs no responsive prop at all,* and this is the better answer rather than a
retreat. `columns="auto"` reflows to what the **container** can hold, which is what a caller
usually means and is more nearly right than a viewport query — a grid inside a narrow panel
should go one-column whatever the window is doing. So the sheet gained exactly one `@media`
block in this phase, for `Stack`, and none for `Grid`.

Container queries are the more correct answer to the question apps will eventually ask — a
`Grid` inside a narrow panel should go one-column regardless of the viewport, and `auto`
delivers that for the column-count case without them — and they are deliberately not taken
yet. `container-type: inline-size` applies `contain: inline-size`,
which makes an element's inline size independent of its contents; putting that on `Page`'s
article or on `Card` is a layout change to be measured, not assumed, and it is not the change
this phase is making. Recorded as the option, with the measurement it owes.

**Amended again in 0.14.0, by a component that does need the block.** `DetailList` joined the
wide block, and the reason is the shape of the escape rather than a change of position. The
paragraph above says `Grid` needs no responsive prop because `columns="auto"` reflows to the
container — true, and it is the better answer wherever it is available. It is not available
here: `DetailList`'s `columns` is a closed `1 | 2` and its `aligned` layout is a track pair, so
there is no `auto` for a caller to reach for, and a component with no escape has to do the
reflow itself. So the rule stands as *`auto` where a track floor can express the intent, the
cutover where it cannot* — which is narrower than "primitives do not use media queries" and is
what was actually meant.

What it cost to have shipped without one was measured rather than argued. At a 430px viewport a
two-pairs-per-row aligned list put four tracks in ~370px, and the value's `overflow-wrap:
anywhere` — correct, and the declaration that stops an unbreakable digest overflowing its
column — then broke ordinary words mid-token. The container-query note above is unchanged and
was re-declined here on its own terms: `@container` still appears nowhere in the sheet, so
introducing it for one component is the mechanism change that paragraph says wants its own
measurement, and the existing cutover covers the width the failure was found at.

One consequence is worth recording because it is invisible in the rules themselves. The sheet
has exactly one wide block and it sits near the top, so a component whose base rules are
declared *below* it cannot rely on source order — the wide rules win on **specificity**, every
one of them carrying the marker plus at least one attribute against the base rule's marker
alone. `splitpage-panes` already worked this way; `detail-list` now does too, and
`styles.test.ts` pins the property in both directions, since a reader of either rule cannot see
it. The mirror hazard is the same tie in the other direction: a per-step `gap` rule and a
per-layout default weigh the same, so the gap rules are declared *after* the layout rules and
that order is pinned as well.

### 4. New primitives are enumerable-only, so the inline-style ledger stays at nine

`INLINE_STYLE_SITES` is exact-equality per file, so every new component fails the gate on a
single inline style unless it is added to that ledger — and the ledger admits only 0094 §3's
two permanent kinds: a measured value the sheet cannot own, and a caller's own `style`
forwarded to a root. There is no third kind, and a phase that adds a dozen components is
exactly where a third would get invented.

The target is therefore that Phase 4 and Phase 5 add **zero** entries. Two places make that a
real decision rather than a slogan.

`Grid`'s minimum column width is the obvious inline candidate: a CSS length, precisely
`Icon`'s `size` shape, which §3 puts on the inline side permanently. It becomes **enumerable**
instead — a step on a token scale — and the reasoning is the framework's own: `Stack`'s `gap`
is a token index specifically so there are no arbitrary pixel gaps, and a grid whose column
floor is an arbitrary length reintroduces exactly that. `HubPage` already hardcodes
`min(16rem, 100%)`, so the scale has both a first value and a first reader. The cost is
honest: an app wanting `17.5rem` cannot have it. That is the trade `gap` already makes.

`Stack`'s `align` and `justify` stay inline and stay at one site, because they accept any
alignment keyword CSS defines — unchanged. But this is where the collision bites: a responsive
`align` can be neither inline (there is no inline media query) nor an attribute (the value set
is open). **So responsive forms are offered for `direction` and `gap` only** — the closed sets
that something asked for — and the alignment props stay single-valued. Refusing a prop is the
right answer here; minting a rule per alignment keyword, or adding a tenth inline site, are
both worse. (This originally also named `columns`; see the amendment to decision 3 — `auto`
covers that case without a breakpoint, so the prop was never built.)

### 5. Navigation is ordered groups declared by the app, items declared by modules

`NavItem` lives in `@terpjs/contract`, on the stack-agnostic manifest — the same surface a
future non-React adapter reads — so this is a contract change and is scoped like one.

A **group** spans modules: a "Sales" group contains items contributed by several of them, so
no module can own the group's label, order, icon, accent or landing description. Groups are
therefore declared once by the app and referenced by items. Items gain `group`, `order`,
`badge`, `exact`, nesting, and a `visible: (ctx) => boolean` predicate resolved against a
`NavContext` of module grants, per-module role ranks, superuser and internal-versus-external.

**This is additive, and the argument is structural rather than hopeful.** Today's rendering is
one flat list with no header. Under the new model an item that declares no `group` falls into
the default headerless group, which renders as one flat list with no header. Items with no
`order` keep declaration order under a stable sort. `role` keeps its exact current meaning,
and `visible` is an additional AND — both must pass, so the composition fails closed.
`visibleNav` stays exported and stays working.

**Amended in 4e, by building the predicate half** (the group half is still ahead). Three
corrections, and the first was already flagged in ADR 0098 as owed.

*`visible: (ctx) => boolean` cannot exist.* This manifest is stack-agnostic, serialisable, and
emitted by a generator; a function does not survive any of those. The predicate is data:
`permission`, a named grant, ANDed with `role` exactly as this section says the composition
should work.

*The `NavContext` named here has no source.* Module grants, per-module role ranks, superuser and
internal-versus-external — `CurrentUser` carries **none** of the four. It carries `role_rank`,
`role_name` and `permissions`, and the last is the general mechanism this decision never named.
The context is therefore two fields built from what `/me` returns. The AND is not a design
choice either: a server `Policy` carrying a `Permission` enforces the permission's role floor
*and* the grant, so the client mirrors one server declaration rather than inventing a second
policy language. That is also why there is no any-of — `AuthzRef` is one ref per read and one
per write, so a combinator could express a gate no `Policy` can declare.

*"`visibleNav` stays exported and stays working" was half right.* It stays exported; its context
argument is **required**, which is a break. Optional would have been source-compatible and
silently wrong — an existing two-argument caller would fail closed on every item that gained a
`permission` and drop links from a sidebar with no error. And the gate belongs on `ModuleRoute`
as well as `NavItem`, which this section does not say: hiding a link while leaving its route
reachable by URL is the appearance of authorization rather than a weaker form of it. `role` never
had that asymmetry; `permission` does not get to introduce one.

One part is deliberately breaking, at the type level, because it is the whole point of the
fix: `icon` becomes a checked name. Contract cannot import react-core, so the name set is
published as data by the contract and react-core's union is held to it by a parity test —
the same shape as the `Theme` union's hand-written copy, for the same stated reason, in the
opposite direction. An app naming an icon outside the set gets a typecheck error instead of a
silent letter tile. Runtime behaviour is unchanged: the fallback stays.

**The icon half, amended in 4e by building it.** The decision is right and the mechanism is one
keyword smaller than described. `ICON_NAMES` is published by the contract `as const` and
`IconName` derives from it, exactly as this section says — but react-core's table is not held to
it by a *parity test*. It is held by `satisfies Record<IconName, ReactNode>`, which is exhaustive
in **both** directions at compile time: a glyph whose name is not declared is an excess-property
error and a declared name with no glyph is a missing-property error. A parity test could only run
after a build that had already succeeded, and would itself need maintaining. Both directions were
mutated and both are red.

The `as const` needs a guard of its own, because losing it is the failure that leaves everything
compiling and checking nothing: `IconName` would widen to `string` and every use of it would still
typecheck. It is guarded by a deliberate `@ts-expect-error` assigning an invalid name — remove the
`as const` and the directive becomes *unused*, which TypeScript reports as an error. That guard
cannot be built out of a scan of the name set, because the scan would be built out of the thing
being checked.

One correction to the scope. This section says the name is checked on the manifest; it also has to
be checked on `Icon`, and **not** on `NavIcon`, and the difference is the failure mode rather than
the audience. `NavIcon` falls back to the label's initial in a tile — visible, designed, and gated
by a specimen — so an unknown name there produces something and its `name` stays `string`. `Icon`
rendered *nothing*. That distinction was not academic: the workbench's own icon gallery contained
`<Icon name="close" />`, there is no `close` glyph (it is `x`), and it shipped a blank cell with a
caption under it. The baseline recorded the blank and passed for several releases, because a
missing glyph and a glyph that is not there are the same picture. Typing `Icon.name` turns that
into a build failure, and it is the clearest evidence this decision produced: the rule about legal
combinations that silently do nothing had a live instance inside the tool built to catch them.

**The group half, amended in 4e by building it.** The shape above survives — groups are declared
once by the app, referenced by items, and the model is additive — but four of the things this
section says a group *is* did not, and the ordering rule it implies is wrong in the one case every
app has.

*A group is `{ id, label, order }` and nothing else.* This section names `label`, `order`, `icon`,
`accent` and a landing `description`. `description` has nowhere to render: the sidebar shows a
label over a list and there is no group landing page to put prose on. `icon` puts a
non-interactive glyph in a column of interactive ones, which in the collapsed rail — where the
label is visually hidden and a glyph is the *only* thing a row is — makes a group indistinguishable
from a destination. `accent` is refused on design grounds and the earlier argument for refusing it
was wrong: it was rejected as an inline-style cost, but `BadgeTone` is a closed union rendered as
`data-tone` with no inline style at all, so a token-shaped `accent?: BadgeTone` would have been
free under ADR 0094. It is refused because a coloured navigation group is a theming decision an app
makes in its own `theme.css`, against tokens this framework already publishes. Recorded as a closer
call than the first refusal claimed.

*Nesting is not deferred, it is declined.* The flat list already renders a real hierarchy flat —
the packaged `/admin` ships beside the example app's `/admin/grants` — and that is precisely why
§6's predicate had to become longest segment-aligned match. Nesting would not fix that; it would
add a second place to compute it, and the two would disagree the first time a route sat under a
parent that was not its nav ancestor.

*The label is not a heading, and no lane could have told us.* `typography.tsx` refuses
`Heading level={1}` to reserve the outline for the routed view's title, and the sidebar renders
before `<main>` — so a heading per group puts chrome above every page's `h1`, on every page in the
product. axe cannot see it: `heading-order` is a best-practice rule, outside the tags the
accessibility lane runs, and `h2` followed by `h1` is a *decrease*, which that rule passes anyway.
A `<span>` with `aria-labelledby` on the `<ul>` says the same thing to a screen reader and nothing
to the outline. The id comes from `useId`, because the workbench renders three shells on one page
and a shared id makes the second shell's label resolve into the first — a wrong accessible name
rather than a missing one, which nothing reports, since `duplicate-id` is deprecated in axe and a
resolvable IDREF is not a violation whatever it points at.

*Every remaining decision is about an absence, and one of them inverts this section's own
argument.* An item naming an undeclared group falls **open** into the ungrouped bucket, because a
module ships on its own schedule and an unknown id is the normal state of an app mid-adoption. A
group left empty by `role` or `permission` filtering renders nothing at all. And the ungrouped
bucket is emitted **last** — not first, which is what "this is additive" first suggested. The
worked example for emitting it first was "declaring a group for only the admin item", and that is
the one case that cannot be constructed: the packaged admin area is appended after the app's own
manifests and no app authors its nav entry, so no app can give it a `group`. Emitting the bucket
first hoists that entry from the bottom of the sidebar to the top the moment an app declares its
first group, with no way to put it back. Emitting it last leaves it where it already is. The cost
is that an app grouping a *minority* of its items sees the ungrouped majority sink below them —
app-authored, visible on the first render, and fixed in one line by declaring a `label: null`
group, which renders no heading and is therefore pure positioning.

*Absent `order` is 0, not infinity*, and the sort is stable — CSS `order` semantics, so a manifest
that numbers nothing renders exactly as before. Groups are declared by the app on the shell
(`navGroups` on `AppShell`, `buildAppRouter` and `renderTerpApp`), not on any module manifest,
which is the structural half of "no module can own the group's label or order". A duplicate group
id is refused when the router is composed; `groupNav` itself stays total so a render can never
throw.

The header placement made one thing explicit that the sidebar-only reading hid: the separation
between groups is `margin-block-start` on an adjacent sibling, which is a block-axis margin
between stacked blocks in the sidebar and a **cross-axis** margin on a flex item in the header row.
Unscoped it grows the sticky header. The rule is therefore scoped to the sidebar marker — which
the mobile drawer also carries, correctly, since below the breakpoint a header-placement app has
only the drawer. No baseline could have caught that: the header-groups specimen was new, and a
missing baseline is *written* before it fails, so its first recording would have captured the
defect and called it the truth. It is gated by a computed-value assertion instead.

**The badge half, amended in 4e — and this one is a refusal rather than a build.** Nothing ships.
`NavItem` gains no `badge`, and the shell gains no `badges` prop. The reasoning is worth keeping
because the second half of it was not obvious and only appeared once the first half was settled.

*The manifest cannot hold it, which was the easy part.* A `ModuleManifest` is a build-time
literal — stack-agnostic, serialisable, emitted by a generator — so a live count cannot live
there by construction. What is left is a static string, and a static string is close to useless:
"New" never stops being new, and nothing ever clears it. The same reasoning that turned `visible`
into `permission` applies, and it does not rescue this field the way it rescued that one.

*A shell prop was the obvious replacement and it fails for a better reason.* `badges` keyed by
path would be reachable and serialisable-free, and one objection people reach for does **not**
apply: a key naming an item this user cannot see should render nothing, which is the same
fail-open behaviour a declared-but-unreferenced group already has. It fails because a nav badge
requires four decisions and the **shell has strictly less information than the caller for every
one of them**:

- **Tone.** `Badge` publishes five. Whether `3` is informational or dangerous is domain knowledge
  the shell does not have and cannot infer.
- **The collapsed rail.** At `--shell-sidebar-width-collapsed` the link is one centred icon with
  the label visually hidden and there is no room for a pill. Hiding the badge discards exactly the
  thing it was added for; rendering a corner dot discards the count *and* requires the shell to
  override `Badge`'s own padding and font size, which is the shell reaching into another
  component's internals — the ownership line ADR 0094 draws, in the direction it refuses.
- **`aria-live`.** A count that changes inside a `navigation` landmark either interrupts the user
  on every change or changes silently. Which is correct depends on whether the number is urgent,
  and urgency is the caller's fact.
- **The content type.** `ReactNode` lets an app pass anything and makes the rail's `title`
  fallback impossible, because a node cannot be interpolated into a string attribute. `string`
  makes the fallback possible and forces the shell to construct the `Badge`, which reopens tone.

*The seam that answers all four already exists, and is unreachable — which is the finding worth
recording.* `AppShell.renderLink` receives the item, the shell's rendered children and
`collapsed`; an app rendering its own badge there decides content, tone, rail behaviour and
politeness with the information to decide them. But `buildAppRouter` supplies that prop itself and
neither `BuildAppRouterOptions` nor `RenderTerpAppOptions` exposes it, so no app using a sanctioned
entry point can reach it. That is the shape this ADR's own Context complains about for
`headerActions` — "a slot that exists is unreachable from the one-call bootstrap every app uses" —
still true one slot over.

It is deliberately **not** fixed here. Exposing `renderLink` wholesale would let an app replace the
link that 4e's §6 work just made load-bearing: the `activeOptions: { exact: true }` plus the
shell-supplied `aria-current` are what keep exactly one item current, and an app that overrides
the renderer silently gets two again. A narrower slot — a per-item decoration that leaves the
anchor alone — is the shape that would work, and it is a decision with no asker: no capability
this framework ships produces a count, and neither the packaged admin area, the example app nor
the project template has anything to put in a badge. This section records the design so that the
first app that does have one starts from the four questions rather than from the prop.

### 6. "Active" is one predicate, and the component owns it

`ModuleNav` computes `isActive` as `pathname === item.to`, a raw string compare, while the
`Link` it renders carries `activeOptions: { exact: true }` and the router compares through
`exactPathTest`, which is `removeTrailingSlash(a) === removeTrailingSlash(b)` with
`includeSearch` defaulting to true. The two predicates therefore diverge in **both**
directions: the router is narrower on a filtered URL and broader on a slashed one. In the
second case the link gets `aria-current="page"` and `data-status="active"` from the router and
no `data-active` from the component, so the accent edge goes missing on the tab the router
calls current.

Active, for a nav tab, means: **the pathname matches with trailing slashes normalised,
ignoring the query string**, with `exact` controllable per item. A filter in the URL must not
unhighlight the tab a user is standing on. One shared predicate serves `ModuleNav` and the
sidebar.

It is keyed to the component's own `data-active` and **not** to the router's `aria-current`,
and that is not a style preference. TanStack's `useLinkProps` spreads the router's active
props **last**, after the caller's, so on a `Link` the router has the final word — which is
how the breadcrumb trail once rendered every ancestor as the current page. The boundary 0094
drew for attribute reuse is ownership, not availability, and here the component is not the
owner.

**Amended in 4e, by building it.** The decision is right that one predicate must own "active",
and right that `ModuleNav` must not style itself from an attribute its own `Link` co-authors.
Three things it says do not survive the implementation.

*The interesting problem is arity, not comparison.* This section specifies what "active" means
for one item and never asks how many items may claim it. "At most one is current" is a property
of the **set**, and `useLinkProps` computes `isActive` per link from that link's target and the
location, with no knowledge of siblings. So a nav listing `/settings` and `/settings/users` had
two links the router considered active at `/settings/users` — two `aria-current="page"`
attributes, two painted tabs, and a screen reader announcing two current pages. That shipped in
every app: the packaged `/admin` item sits beside the example app's `/admin/grants`. The rule is
therefore **longest segment-aligned match wins**, resolved once over all items by whoever renders
the set. Per-item `exact` is not the fix and was the first answer: turn it on to stop the double
and `/settings/appearance`, a real route with no nav entry, lights nothing at all.

*"A filter in the URL must not unhighlight the tab" is right, and its stated cause was not.*
`includeSearch` does default to `true`, but the comparison is
`deepEqual(current, next, { partial: !exact })` and the partial branch iterates the **link's**
search, which is empty for a bare `to` — so a query string never unhighlighted a non-exact
link. The case was reachable only on an exact one, which in the sidebar meant the `/` item alone.

*The sidebar keys on the router's `aria-current`, and that stays.* This section reads as though
the sidebar had the same ownership problem as `ModuleNav`; the sheet's comment beside that rule
already said the opposite, and calls the reuse sanctioned. What was missing was not an attribute
the shell owns — it renders the `<li>` and could have stamped it — but an **author**. The shell
now resolves the set and passes `active` on the link context, and the adapter pins every nav
`Link` to `activeOptions: { exact: true }`. That combination is what makes the router agree
rather than argue: "the router thinks this link is active" then implies its path equals the URL,
which is the longest possible match, which is always the item the shell picked. It can agree or
stay silent; it cannot name a second one. No new attribute, no new rule, and no existing baseline
moved.

Two workarounds retired with it. The adapter's hand-written `exact: item.to === "/"` is gone —
`/` prefixes every path only as a *string*, and a segment-aligned predicate makes the special
case unnecessary. And an earlier draft of the predicate special-cased the root a second time and
justified it with `/profile`; the mutation for that guard came back **green**, because the
segment test already rejected `/profile`. Normalising both operands the way the router does —
collapse repeated slashes, then drop one trailing slash — removed the case instead of keeping it.

### 7. Motion tokens get readers; four stay unread, by name

The seven motion tokens shipped in 2a and nothing read them: the sheet wrote `150ms ease`
28 times and `100ms ease` once across sixteen declarations while reading a motion token zero
times. Three of them map exactly — `--motion-duration-fast` **is** `150ms`,
`--motion-duration-instant` **is** `100ms`, `--motion-easing-standard` **is** `ease` — so
wiring those was inert by construction and is done.

The remaining four map onto no literal in the sheet. They stay unread and are named as an
exact list rather than resolved either way, because both resolutions are worse. Deleting them
is a **contract change**, since the manifest publishes them. Giving them readers means
shipping overlay entrance and exit animations, which is a behaviour change wearing a token
wiring's clothes — and one no lane could see, because the screenshot lane runs with
`animations: "disabled"`.

That last clause is the general finding, and it outlived its occasion: **every duration and
easing in the sheet is invisible to the visual lane.** Worse for a `var()` in a shorthand — an
invalid substitution makes the whole declaration invalid at computed-value time and falls back
to `transition: all 0s`, which paints identically at rest and kills every transition in the
package. A structural test proves the sheet *names* a token; only the resolved value separates
the two. Hence a fourth workbench lane that reads computed values.

### 8. The scrollbar gutter is reserved, and the harness cannot witness why

`scrollbar-gutter: stable` joins the reset layer's existing `html` rules, so the content box is
the same width on a page that overflows and one that fits and the layout stops shifting
sideways on navigation. It is layered, so an app that prefers the jump can turn it off from its
own unlayered `theme.css`.

This is the widest visual change in the phase and it is a deliberate line rather than a fix
slipped in beside a refactor: it narrows every scroll-free page by the gutter's width. Measured
in the workbench: exactly 10px, uniformly, on 162 of 164 baselines, with **zero** height
changes across 31 distinct size pairs — a uniform shave, nothing reflowed.

And the honest limit, which had to be measured to be found: **the harness's Chromium reserves
no layout space for the viewport scrollbar at all.** With the declaration removed, a solo
specimen page and the many-screens-tall catalog both report a root box of 1280 in a 1280
viewport. So there is no jump in that browser to prevent, an assertion that the two page shapes
agree passes identically before and after, and the lane can witness only the reservation
itself, not the benefit. The benefit is real for the majority of desktop users, on browsers
that take scrollbar space — just not for the lane. Making the harness model one is possible and
deliberately not done: it would give every **inner** scroll container a space-taking bar too,
starting with the DataView's horizontal overflow, which is a change to component layout wearing
a harness change's clothes.

## Consequences

- Existing apps get the layout vocabulary, the archetypes and the nav model on a version bump
  with no app-file edits, which is the propagation lever the whole direction rests on. Nothing
  here adds a build step, a CSS export or a runtime dependency; react-core still publishes
  unbuilt `src/` and imports nothing but React.
- One change moves pixels for every app: the scrollbar gutter (decision 8). The content
  measure, the archetypes and the primitives are inert until an app opts in. (This bullet read
  "Two changes ... and nothing else" and then named one, which is a sentence that survived an
  edit rather than a second change nobody can find. **Amended in 4d:** there is now a second,
  and it is not this decision's — wiring the sidebar's own colour family gives the light theme a
  faint sidebar background and dims the resting nav-link ink in every theme. See ADR 0098 §6.)
- A new archetype is not a new template preset. The four presets (`blank`, `hub`, `process`,
  `portal`) are generated *home shapes* asserted by name; an archetype is a component. None of
  the archetypes added here generates a different landing screen, so the preset list does not
  move. A preset earns its place when the create wizard would generate something new.
- Widening the layout contract is not optional. `DetailPage`'s body slot admits
  `DetailList / Stack / Tabs / ModuleNav / DataView / Card` plus the framework states, so a
  `Grid` at the top of a detail body is refused today. Shipping `Grid` without widening both
  halves of the table ships a component no governed page can use — which is every generated
  project, since only the template switches the contract on.
- The icon-name union makes one class of manifest typo a typecheck error. Pre-1.0, that is a
  minor.
- `Separator` is `Divider`, and `LoadingButton` is `Button` with a loading state. Neither ships
  twice, and the inventory list that named them separately was an inventory rather than a
  design.

## Enforcement

- `markers.test.ts` — every new component's root marker joins the pinned inventory, and both
  ratchets stay empty: no new module-scope base style object, no new unmarked styled surface.
  `INLINE_STYLE_SITES` stays at nine files, which is decision 4 stated as a gate.
- `styles.test.ts` — a base rule per new marker on an exact selector; a gap rule per
  `SpaceToken` step for any new gap-reading marker; no `!important` anywhere; the
  reduced-motion selector list still naming every element that declares a transition; and
  every `transition` timed off the motion scale rather than a literal.
- `tokens.guard.test.ts` — every `var(--x)` names a contract-declared property, in both
  directions: the new shell geometry tokens must be published to be readable, and the unread
  motion tokens are pinned as an exact list so wiring one shrinks it and publishing an eighth
  forces the decision.
- `layoutContract.test.tsx` — byte-equal parity with `@terpjs/eslint-boundaries/src/layouts.js`
  for every new archetype and every widened slot, plus the allow-table marker set pinned as an
  exact array.
- The workbench — a specimen per new component and per new shell state, several of which need a
  contrived container to be observable at all (an `auto-fit` grid is a no-op at full page width;
  a vertical divider is zero-height in a block parent), and both platform baseline sets
  recorded. Lanes run one at a time, never as one command.
- `visual/computed.spec.ts` — the fourth lane, for resolved values the other three cannot see:
  the motion scale actually substituting, reduced motion actually reaching the three shapes the
  sheet names, and the gutter actually being reserved.

## Alternatives considered and not taken

- **Props for the shell's geometry.** Four inline styles on the shell root, an unthemeable
  surface handed across a public boundary, and a ledger entry each. Tokens give an app the same
  control with no prop and no site.
- **A portal for the subheader band.** Rejected on two verified facts, not taste: the slot
  check's DOM traversal, and the container-ref ordering that makes the first commit render
  locally and the second flip.
- **Container queries for the responsive primitives.** The more correct answer, deferred with
  the measurement it owes, because `contain: inline-size` on a page article or a card is a
  layout change in its own right.
- **A general `Modal` / `Drawer` / `Sheet`.** Declined in 0.9.0 and still declined. The
  reasoning was the reporting app's own comment: it built its editor in an expanded row and
  found that the better shape, and a general modal would remove the pressure that produced it.
  Terp ships **named** overlays with fixed semantics instead — a confirmation, an explicit
  post-action moment, and a command palette, which is no more a `Modal` than `Popover` is. A
  general `Drawer` would also be the framework's second drawer, since the shell's mobile
  sidebar already is one.
- **Deleting the four unread motion tokens.** The `--color-fg-on-brand` precedent points that
  way, and the difference is that those four are already published in the manifest, so removing
  them is a contract change while wiring them is not.
