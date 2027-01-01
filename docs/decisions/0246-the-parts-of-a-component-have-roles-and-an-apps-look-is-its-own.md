# 0246 — The parts of a component have roles, and an app's look is its own

- **Status:** Accepted on 2026-12-19. The owner decided that a value of the wrong type
  is reported for a release before it is refused (§4). The first component roles and
  reusable starting looks are implemented. The app lint reporting period and look
  versions remain pending.
- **Date:** 2026-12-19.
- **Amends:** [ADR 0059](0059-strict-frontend-boundary-and-escape-hatch-budget.md) ("every
  violation an error, always": this record's checks report first),
  [ADR 0123](0123-marketing-websites-are-not-a-terp-application-kind.md) §2 (what a
  business app's uniformity is), [ADR 0169](0169-a-page-is-composed-from-the-shape-of-its-data.md)
  §1 (who owns how a block looks),
  [ADR 0172](0172-a-block-at-rest-is-flat-and-a-shadow-means-a-layer.md) (the resting elevation
  it left to be decided), [ADR 0217](0217-app-components-can-own-a-scoped-stylesheet.md) (the
  property its styling rules protect),
  [ADR 0223](0223-type-and-shape-have-roles-as-colour-does.md) ("No colour"),
  [ADR 0224](0224-a-frontend-starts-from-a-design-brief.md) (the brief gains a look part),
  [ADR 0225](0225-the-bootstrap-sheets-declare-tokens.md) ("It does not check token names"),
  [ADR 0226](0226-reference-directions-hold-the-vocabulary-to-looks-that-are-not-the-default.md)
  ("None sets a colour", and the gaps table) and
  [ADR 0239](0239-the-colours-an-app-sets-are-measured-in-every-palette.md) (the pairs it
  measures). Each carries an "Amended by" note that says how.
- **Relates:** [ADR 0093](0093-semantic-token-layer-and-named-themes.md) (the semantic colour
  layer, and the propagation lever), [ADR 0094](0094-attribute-keyed-styling.md)
  (attribute-keyed styling), [ADR 0098](0098-archetypes-measures-and-the-density-island.md) (the
  density island), [ADR 0099](0099-the-component-gap-and-what-is-not-in-it.md) (a component, and
  so a role, needs a consumer),
  [ADR 0103](0103-the-ideology-one-pattern-enforced-escapable-by-proof.md) (a restriction that
  removes a capability is a defect),
  [ADR 0111](0111-flexibility-is-bounded-by-legibility-not-by-capability.md) (a restriction names
  the property it protects), [ADR 0160](0160-app-code-does-not-write-framework-markers.md) (app
  code does not write framework markers),
  [ADR 0167](0167-the-themes-are-named-for-the-time-of-day.md) (a rename keeps an alias),
  [ADR 0170](0170-text-is-held-to-the-contrast-its-reading-asks-for.md) (the contrast floors),
  [ADR 0235](0235-the-contracts-are-published-from-this-repository.md) (the check report's
  schema is a published contract),
  [ADR 0243](0243-a-module-is-a-declared-unit.md) (a module is a declared unit; under this
  record, the framework components in a module take the look of the app it joins), and in
  terp-studio ADRs 0015, 0057, 0112 and 0113 (house styles, their drafting, the type and shape
  roles, and the directions).

## Context

ADR 0223 opened with "Apps built on Terp read as one app in different colours", and gave type
and shape roles. Apps now read as one app in different colours and corners. Whatever an app
sets reaches every component at once. What would make an app its own is fixed by decision: how
its cards, buttons, fields, navigation and tables look.

This was measured on main (97f2a6d3), in the stylesheet react-core injects. The count covers
declarations of paint, edge, type, spacing, size and motion, outside focus, forced-colours and
reduced-motion rules, and leaves out neutral keywords such as `0`, `auto`, `none` and
`transparent`. There are 1,241 such declarations:

| What they read | Share |
|---|---|
| A role | 30% |
| A shared scale step | 48% |
| A primitive colour | 6% |
| Nothing: a literal value | 16% |

The roles are wide. A family here is every marker that shares a first word, such as `card`,
`card-header` and `card-title`. The sheet has 65 families:

| Token | Families that read it |
|---|---|
| `--color-fg-muted` | 29 |
| `--color-border-subtle` | 23 |
| `--color-bg-surface` | 17 |
| `--radius-container` | 17 |

So an app that gives its cards another fill gives it to 16 other families too.

This is a decision, not a gap:

- ADR 0217 protects "framework controls that look and behave the same in every app".
- ADR 0169 §1: "the framework owns how each one looks. There are no style variants per block".
- ADR 0223: "within one app every card still looks like every other card".
- ADR 0123 §2: "visual uniformity is a feature, because the people using them learn one shell".
- ADR 0225 refused the one route around these, a `theme.css` rule on a marker, because a marker
  "is not a contract".

An app's own components paint in neutrals only: three inks, three surfaces and three borders
(ADR 0217). They get no brand, accent or status colour, and no shadow.

What exists is little used:
- The framework's own apps hold one CSS module.
- The template's `theme.css` and `house-style.css` hold only comments.
- The Studio's directions set corners, the heading face, density and content width, and never
  a colour (terp-studio ADR 0113).

ADR 0226 built three looks far from the default and recorded six things they could not say.
- One is closed: the page title.
- Four of the other five are parts of a component: the chips in a pill-shaped field, a
  container's edge, a button label's voice, and the mark on the current navigation item.
- The fifth is a third density step.

The same structure lies behind the complaint that upgrades change an app's UI.
- Every app repaints on upgrade (ADR 0093).
- Between 0.52.0 and main, the redesign changed 45 tokens. In the component sheet it changed,
  removed or added 317 declarations, touching 94 of the sheet's 295 markers. An app that set
  its own tokens keeps only the token half of its look.
- No app can be offered a choice between looks while a redesign rewrites rules. Old values on
  new rules make a mix nobody designed. That is why pinning a palette was given up on
  2026-12-18, in draft #445. That draft was numbered 0245 and closed without landing, so the
  number is not used.

The owner's aim, stated on 2026-12-19, has three parts:
- an app built on Terp has its own design;
- the framework's enforcement stays as it is;
- an app's owner chooses when its look moves.

## Decision

### 1. One look within an app; across apps, the app's own

Framework controls behave the same in every app, and look the same within one app. How they
look across apps is the app's, set through declared roles.

- **ADR 0217's protected property becomes:** paint that follows the palettes, so every theme
  holds its contrast; and framework controls that behave the same in every app and look the
  same within one.
- **ADR 0123 §2's uniformity** is the shell and its behaviour, which people learn once. It is
  not one appearance across every organisation.
- **ADR 0169 §1 keeps what it rations.** The framework owns each block's anatomy, its default
  and the ranking of emphasis, and there is still no variant per block. The values a part is
  painted and shaped with are the app's.

What does not move:
- markers stay private (ADR 0160);
- `theme.css` and `house-style.css` hold tokens only (ADR 0225);
- no class lands on a framework component (ADR 0217).

### 2. Two kinds of role

**Paint roles are palette tokens.** They cover a part's fill, ink and edge.
- They are named `--color-<part>-…`, and each is declared in every palette block, as the
  `--color-sidebar-*` tokens already are.
- Each defaults to a reference to the token its readers read today.
- An app sets them per palette, as it sets every colour. A dark platform before a palette is
  chosen is covered by `:root:not([data-theme])` in the dark scheme's group.
- Why per palette: a role declared once on `:root` resolves against the root's palette. In the
  check below, a card inside a `data-theme="night"` subtree then painted the light palette's
  surface.

**Form roles are theme-invariant,** as ADR 0223's are. They cover a part's weight, case,
tracking, edge width, corner, elevation and inner spacing.
- Most are not declared. Each reader carries today's value as its fallback, for example
  `var(--container-padding, var(--space-4))` on a card and
  `var(--container-padding, var(--space-3))` on a tile.
- So an unset role renders as today, by construction, whatever each reader rendered before.
- A fallback resolves on the element itself. It therefore follows a density or a step that is
  declared lower in the document.
- A role is declared only when all its readers share one default that is the same wherever it
  is read. `--shadow-surface` is declared already (§5).

### 3. A role changes how a part looks, never whether it is there

- **A role sets a look property only.** No role reaches `display`, `visibility`, `position`,
  `opacity`, `content`, `pointer-events` or `z-index`. So an app cannot hide, move or fake
  framework UI through a role.
- **State marks stay.** These are focus, selection, the current item, an invalid or disabled
  control, and a hover edge.
  - A mark may take another form from a closed set: a fill, an inset rail or an underline.
    `none` is not one of the forms.
  - Its paint is a pair held to 3:1 against what it sits beside.
- **A boundary holds 3:1.** A field's or control's edge width has a floor, unless the field's
  fill is held to 3:1 against the container it sits on.
- **Fills are opaque and paired.** A fill behind text is opaque, and every fill is paired with
  every ink painted on it. A new paint role inherits every pair of the token it defaults to.
- **Elevation takes the shadow scale only:** `none`, `--shadow-sm`, `--shadow-md` or
  `--shadow-lg`. A free shadow can lay an opaque sheet over the page.
- **Small text has a weight floor.** A weight role on text below the body size cannot go below
  it, so the APCA reading its pairs are measured at (ADR 0170) stays true.
- **Density keeps the sizes it governs.** A size that density governs is not a role. In the
  check below, a role set on `:root` from the density token held 36px inside a compact
  subtree, where the framework's rule gives 32px.
- **A value has a type.** A value of the wrong type is reported for one release, then refused
  (§4). In the check, a wrong value did not fall back to the default; it dropped the property,
  and the card was left transparent.

### 4. Names, types and pairs are the contract's

- **The manifest.** For each role, the token manifest records its kind, its part, its type, and
  its readers with each reader's fallback. `token-pairs.json` stays the one source of pairs.
- **Value checks.** The bootstrap sheets' reader (ADR 0225) checks a role's value against its
  type. It admits `var()`, `calc()`, `min()`, `max()`, `clamp()` and `light-dark()`. A value of
  the wrong type is reported, with the type it needs, in the first release that checks it, and
  refused from the next. It already does nothing in a browser, so the release of reports only
  gives an app's owner the time to correct it before an upgrade fails the lint.
- **Name checks.** A name under a contract prefix that the manifest does not list is reported,
  together with the closest token the manifest does list. The same goes for a name the
  framework no longer reads. Whether such a name is ever refused is decided after a release of
  reports. An app's own names stay admitted.
- **What "reported" means.** The lint prints the finding, with its line and remedy, and counts
  it toward neither its exit code nor the check report's verdict. This is an exception to
  ADR 0059's "every violation an error, always", for this record's two checks only: they read
  sheets an app already has, so they report before they refuse. Today every finding the lint
  prints fails it, and the check report's schema has no place for one that does not, so the
  checks bring that place with them.
- **Contrast.** `terp/token-contrast` measures every declared pair a role is placed in
  (ADR 0239). The contract test follows whole-value `var(--token)` references within a
  palette. The Studio audit needs the same resolution for both defaults and overrides.
  Missing and cyclic references cannot pass as measured colours.

### 5. The vocabulary comes from looks

No role ships without a consumer (ADR 0099).
1. A person specifies three reference looks, each unlike the default and unlike the others.
2. They are built with today's tokens in the workbench, as ADR 0226 built its three.
3. What they cannot say becomes the vocabulary. It is written into this record as an amendment,
   with each role's kind, part, readers, fallbacks, type and pairs.
4. The looks join ADR 0226's three as reference directions in the workbench. Unlike those, they
   may set colours, through paint roles.

The expected groups are a hypothesis, not a decision:
- containers;
- controls;
- fields, with the chips inside them;
- the current item's mark in navigation and tabs;
- the shell header (`--shell-header-…`);
- tables;
- labels;
- overlays.

**Resting elevation (amended 2026-12-20).** The resting role anticipated by ADR 0172,
`--shadow-surface`, now points to `--shadow-sm`. Cards, the sign-in form, tables and
simple narrow forms get a slight separation from the page. A style can set the role
to `none` to keep these surfaces flat without affecting dialogs or popovers.

### 6. A redesign changes values, so an app can choose its look

From the first role on, these rules hold:
- A look change in react-core goes through a role's value wherever a role exists.
- A new role enters with today's rendering as its fallback.
- Changing which rule reads a role, or a reader's fallback, is a look change.
- Every look change is written in the changelog. There is no other announcement.

The aim this serves is a **look version**.
- A release that changes look values publishes them as a version.
- The proposed declaration selects a set of design values. The owner chooses when to
  switch between supported sets. It cannot freeze the layout or the rendered pixels.
- A version holds values only. Structure, behaviour, new components and fixes still come with
  the upgrade, and the changelog lists them.
- Accessibility is not optional. Every kept version is measured each release, and one that
  fails is corrected or retired, with a note in the changelog.
- No version is kept for a set time.

How a version reaches the page is decided, and checked in a browser, when it is built. Two
candidates:
- a fourth bootstrap sheet between `tokens.css` and `house-style.css`;
- blocks in `tokens.css` scoped by an attribute on the document.

One constraint is known already: a version's blocks name the palettes they hold. A block keyed
on `:root` overrides a palette added later, because both have the same specificity.

## Reference look findings

The first [workbench](../../apps/workbench/README.md#compare-reference-looks) experiment
rendered the same collection, record, form and hub under three briefs. The following
measurements and gaps describe that experiment before the first component roles landed.

The table gives CSS pixels measured at a desktop width of 1280 in Chromium. A row is a
body row on Overview. A card and field are the review card and its input on Record.

| Look | Title | Primary button height | Table row | Card corner | Input corner |
|---|---:|---:|---:|---:|---:|
| Default | 24 | 36 | 49 | 12 | 7 |
| Civic | 36 | 48 | 49 | 0 | 0 |
| Dispatch | 20 | 32 | 40 | 0 | 0 |
| Livery | 32 | 40 | 49 | 16 | 12 |

| Brief | Already possible | Where the brief still differs |
|---|---|---|
| Civic, public casework | Violet primary actions, square controls and heavy serif headings | The active item needs white on violet. A field needs a 3px baseline without thickening the other edges. A title band that combines two headers changes the shell. |
| Dispatch, operations | A near-black sidebar in both palettes, a cyan primary action and compact controls | Compact rows still measure 40px against the requested 28px. The active mark follows the label colour. The brief requests cyan. A clock, alarm acknowledgement and flashing rows are application behaviour. |
| Livery, customer service | A berry sidebar, generous cards and heavy headings | A pale selected tab needs its own dark text. The 12px button corner also rounds inputs that should stay at 8px. Cards still have a 1px edge. |

The checks led to some deliberate compromises. Night's primary fills are lighter than the
briefs requested to keep the dark labels legible at the secondary reading floor. The
reference faces use available fonts. The examples keep the framework status colours,
preserve the density floor and approximate asymmetric or cut corners with a single radius.

### Proposed first roles

Test the current navigation item first. The idle item uses sidebar muted text. The current
item and hovered links both read sidebar foreground, and hover mixes the accent with
transparency. Changing the shared foreground to white for Civic also makes the wordmark
and hover text white against a light surface. The two paints therefore need to move together.

| Candidate | Kind and reader | Default | Required checks |
|---|---|---|---|
| `--color-nav-current-bg` | Opaque palette colour on the current shell link | `var(--color-sidebar-accent)` | Pair with current foreground. Check the mark against the sidebar and the focused link against its fill. |
| `--color-nav-current-fg` | Opaque palette colour on that link's label and icon | `var(--color-sidebar-fg)` | Hold the label to the palette text floor and secondary Lc, the icon to 3:1. Hover and the wordmark must stay unchanged. |
| `--radius-field` | Nonnegative length for inputs, selects, textareas and comboboxes | Each reader's existing control corner | Retain the container cap for multi-line fields. Check wrapped chips, compact controls and focus outlines. |
| `--button-label-weight` | Weight for button text | `var(--font-weight-medium)` | Preserve the small-text weight floor, fit and emphasis order. Leave field labels alone. |

Civic's proposed white on `#74389c` measures 7.53:1 and absolute Lc 90.5. Livery's
`#8f0f4b` on `#fbe3ee` measures 7.41:1 and Lc 76.0. The proposed dark Livery selection
against its sidebar measures only 1.02:1. The default now draws a mark in the label
colour over the selected fill and reverses the sidebar colours for the collapsed icon.
Selected tabs and module links use a dot in their label colour. Any new pair
must preserve those contrasts. Field baselines and card edges deserve separate trials. The
existing density controls own row height. Chamfers, motion sequences and merged headers
do not justify individual style controls on this evidence.

### First implementation (2026-12-30)

The [role list](../../packages/frontend/contract/component-roles.json) records thirteen
roles with their readers and value types. Four colours cover the current navigation
item and selected tabs or module links. Each pair is part of the contrast checks in
every palette. The other roles cover navigation and control corners, button label
weight, field baselines, card edges and padding, and table heading case and spacing.
Their defaults preserve the original measurements.

Harbor joins the original three looks as a spacious example with header navigation.
The workbench and `terp-look` use the same generator. An app takes editable declarations
and shell settings. It can change one group at a time and keep those choices in source
control. Selecting a brand computes fills and ink separately against the published
contrast pairs. The Contrast palette keeps its own colours.

The first comparison still put the same line of figures above the same table in
all four looks. A screen now chooses how to group figures with `StatGroup.layout`
and how to open a collection with `DataView.desktopLayout`. The latter can start
with a grid of the existing record cards. The user can still select a table.
The exported `overview.ts` carries these two choices separately from the shell
contract. The card padding and border roles also reach the grid, and the border
role reaches figure tiles. On measured pages the `--page-band-max-width` geometry
token lets a house style align actions and figures with the end of the body.
Its default leaves the full width available.

Atlas and Grove exercise two more layouts, a list of horizontal records and
a two-column grid. Wider cards can lay out their fields in a row. A column
limit applies only where those cards fit. The same collection and toolbar
stay mounted when a user changes presentation.

The editor also exports `appearance` for the React bootstrap. An icon drawing,
the order of a button's contents, and where a mobile menu opens are component
choices. Keeping those choices with the components preserves their accessible
names, focus behaviour and role checks. A screen decides which action belongs
to the collection and whether the detail panels need a grid. The existing
layout contract continues to own navigation placement and density.

### Recognising an app without colour

Comparing the same task in greyscale exposed repeated brand artwork, navigation
symbols and page structures. The shell and sign-in now use a transparent mark
unless the app supplies artwork. The tab asset and the in-app path come from
one set of drawings. A family can replace common symbols, and the app can supply
individual paths by icon name. Named icons outside that selection keep their
base drawing. A user can still recognise the same action throughout an app.

The page composition changes the relationship between heading, figures,
records and actions where space permits. Orbit emphasises progress. Weave
groups a grid by a localised label, while Atlas can show a preview beside a
list. Grouping and preview work on the loaded page and require the screen
to provide the labels or content. A narrow list expands the preview in place.
A narrow board stacks groups with their counts. A short set of ungrouped
destinations can sit above or below the work. The shell uses the same filtered
links and active destination as the menu.

A template using its tab artwork as a fixed navigation logo lost contrast
on five dark navigation surfaces in the midday palette. The starter now
leaves the shell mark free to inherit the local foreground. Explicit brand
artwork still wins. The starter lists and figures also inherit their
composition, so a module can pick it up without a screen rewrite.

The narrow breadcrumb uses a chevron and the same ink as its wide counterpart.
It keeps keyboard focus visible. Record titles, tabs and module navigation
have their own context and state cues. Links in running text keep their underline.

### Recognising the first screen

The sign-in card and the same few grids still resembled each other across
looks. The gallery compares the same fixture, screen and viewport with all
colour removed. Sign-in, hub layout and list markers are now independent
choices. The sign-in artwork reads the local palette and carries no
information. The real form and the workbench share the frame. Only the
application mounts the authentication flow.

The hub keeps the same ordered list of links as its layout changes. A
module supplies the visible label for decorative initials instead of the
component trying to extract text from an arbitrary record renderer.

### Upgrade decision

Keep look versioning deferred. A version of values can reproduce the chosen paint only
while the readers and fallbacks still mean the same thing. A single container padding
value, for example, cannot recover both an earlier card padding and a different tile
padding if their readers change. Before introducing a version key, replay an actual
redesign against an older value set with house styles and explicit application overrides.
Compare the same routes at matched widths and palettes, and separately record layout,
behaviour and accessibility changes. An app with a custom profile still needs the two
settings controls regardless of the value set.

## The check

The check ran on main's sheet in headless Chromium, with reduced motion so that no transition
was caught midway.

- **Nothing changes until a role is set.** The 39 card and button look declarations were
  wrapped as `var(--role, <value>)`. They computed exactly as the original did in midday, night
  and contrast, at rest, and on a hovered button.
- **A set role moves only its own readers.** Roles set in an unlayered `:root` block, the way
  `theme.css` sets tokens, moved only cards and buttons. They also followed a palette chosen on
  `<html>`.
- **Paint must be declared per palette.** A role declared once on `:root`, with a reference as
  its default, painted a card in a `night` subtree with the light surface. Declared in every
  palette block, the dark scheme's one included, the subtree kept its own surface.
- **Density sizes cannot be roles.** A role set on `:root` from `--density-control-min-height`
  held 36px inside a `data-density="compact"` subtree, the attribute a compact DataView stamps.
  The framework's rule gives 32px there.
- **A wrong value does not fall back.** `--card-background: 12px` left the card transparent, and
  `--button-font-weight: purple` gave 400.

## What it does not do

- **No variant per block.** Within one app, every card still looks like every other card.
- **No class on a framework component, and no rule on a marker.** The markers stay
  react-core's own, so an upgrade can move them.
- **No look version for the redesign on main.** It rewrote rules, and only values can be
  versioned.
- **No colour in the Studio's directions.** They may carry form treatments. Colour stays with
  the house style (terp-studio ADR 0113).
- **No structure through a role.** Layout, archetypes, navigation placement and density stay in
  the layout declaration.
- **No change to an app's own CSS modules yet.** Whether a module may read the part roles, or
  paint a brand or status fill beside its ink, is a decision of its own. A fill under a
  framework control changes what that control's focus ring and edges sit on.

## Consequences

- **Nothing renders differently until an app sets a role.**
  - The Linux screenshot baselines are the gate for every change that adds a role.
  - The win32 baselines were last recorded on 2026-11-23, and no CI job renders them.
- **This record's checks fail no app's lint without a release of reports first.** The check
  report's schema (`app-check-report.schema.json`) gains a place for a reported finding, so it
  is a change to the published contracts, versioned as ADR 0235 says.
- **New tests.**
  - The computed lane gains two cases: a palette subtree, and a dark platform with no palette
    chosen. Beside them, it checks reach and isolation for each role, and the state marks of §3.
  - `roles.test.ts` records each role's readers.
  - `tokens.manifest.test.js` records the new fields.
- **Build order.** The roles land by part group, in changes merged one at a time, because each
  one regenerates `tokens.css` and the manifest.
  1. Names, types, pairs and measurers.
  2. The groups.
  3. The reference looks, as tests.
- **Guidance.**
  - `terp guide theming` lists the roles.
  - The design brief (ADR 0224) gains a look part that names a treatment per part group.
  - The template's styling guidance names the roles.
- **The Studio follows when it moves its framework pin.**
  - Its catalog groups roles by part, from the manifest.
  - Its editor gets a colour picker that accepts references, keeps an explicit pin equal to the
    default, checks types, and reports a name its manifest does not list before it applies a
    style.
  - Its contrast report resolves references.
  - Its preview renders through the app, since the Studio does not import react-core.
  - Its own ADRs 0015, 0057, 0112 and 0113 are amended there.
- **A role is renamed with an alias,** as the palettes were (ADR 0167).
- **Upgrades.** An app that sets its roles keeps those parts of its look through a redesign that
  changes values. Structure still moves, and the changelog says how.

## Alternatives considered

- **Opening the markers to app rules, in a checked vocabulary.**
  - Markup would become a contract. An upgrade that moves it would break a look without a word,
    which is the complaint about upgrades again.
  - A rule's contrast depends on where its element sits, which no pair records.
  - The Studio edits values, not rules.
- **A token per family from the start.** It multiplies both the vocabulary and the pairs. A
  family token comes when a look asks for one.
- **Variants per block.** ADR 0169 §1 rations emphasis, and a per-block menu has no notion of
  rank.
- **Pinning a dated look.** This was given up for palettes on 2026-12-18, because palettes
  moved together with rewrites of rules. It returns as §6's look versions once a look is
  values.
- **Copying components into apps.** A fix would stop reaching the app (ADR 0093's lever), and
  the app would own component code.
- **Leaving it to the escape.** A stylesheet under the counted marker can restyle anything, and
  a person decides each one. If an app's identity had to go through it, every app would be an
  exception.
