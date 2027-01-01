# Design brief

Status: not written yet

Write this before the first screen, or, in an app that already has screens of its own (the
template's start page at `/` does not count), from the screens it has, and keep it true: every screen is built against it, and a change to the design changes this
file in the same diff. When it is written, replace the status line above with the date you wrote
it. `uv run terp guide design` is the recipe.

This brief is prose for a person and an agent, and no program reads it. The look itself is what
the token sheets set (the framework's `tokens.css`, then the house style's
`frontend/src/house-style.css`, then this app's `frontend/src/theme.css`) and what
`frontend/layout-contract.json` says: name their tokens and keys here, and never copy their values into this file (as a YAML or JSON token block, say), because a
second copy of the look is one that nothing applies and nothing keeps in step.

## Who uses it

The people who open this app, and the two or three tasks they open it for.

## Screens

One line per screen: its route, its archetype (OverviewPage, DetailPage, FormPage, HubPage,
DashboardPage, SplitPage, WorkspacePage, SettingsPage, or a Page of its own), its one primary
action, its headline figure if it has one, and what its body shows.

## Direction

The look, stated as tokens: the house style this app inherits, and what it sets itself in
`frontend/src/theme.css` (the heading face and weight, page-title size, spacing between
sections, corners of controls and containers, and the palette's brand colour) and in
`frontend/layout-contract.json` (the palette it opens on, density, where the navigation sits, the content width). Note the directions that
were offered, the one that was picked, and why.

Use header navigation for a few short destinations and a sidebar for grouped areas. At phone
width, check that the primary action, current destination and record title are easy to find.
On an overview, give related counts short labels and put the detail link in the record title.
Check a populated list at desktop width and at 390px and 320px in Midday and Night.
Try the longest translated section and action labels. Tab through a form in system
high-contrast mode and check that each focused field has a visible outline.
Name the fields someone needs to choose a record. Cards keep each visible column with its
label. Use `mobileSlot: "hidden"` for secondary details that belong only in the table.
Put the address or reference needed to identify a record in the DetailPage description.
For a decision beside reference facts, use a two-panel Grid with `stackFirst="second"` to
lead with the decision on phones. Place its action after the information needed to take it.
Check a search with zero matches and reach the next action with the keyboard.

### Component choices

Describe how people recognise the current destination, distinguish actions from fields
and scan a record or a dense table. Use `StatGroup` with `layout="columns"` to
compare counts or `layout="tiles"` for separate figures. Choose `desktopLayout="grid"`
on a `DataView` when people recognise records by a few labelled facts. Keep the table
for comparing a column across many rows. For a list of records with labelled fields
choose `desktopLayout="list"`. Decide whether creating a record belongs at the title or
in the collection toolbar. Try the app's icon style, action emphasis and mobile menu
together. Run `npx terp-look atlas --overview` to see the `appearance` options for
`renderTerpApp` and the layout choices for the screen. From
`frontend/`, use `npx terp-look --help` to compare starting points. Use `--radius-button`,
`--radius-field` and `--radius-nav` for independent shapes. Pair the current link's
`--color-nav-current-bg` and `--color-nav-current-fg`. Record the intent here and keep
the values in the sheets.

Choose a mark, a symbol set and a page composition. Compare the list, detail and
form in greyscale. A reader should be able to pick out the current destination
and the primary action by shape and position. For a side preview use `cardPreview`
on a list. For a status board, supply `groupCardsBy` on a grid.
The browser tab uses `public/favicon.svg`. Replace that asset with your own or use
`npx terp-look grove --mark`. The shell and sign-in use `appearance.mark`. For
custom artwork set `shell.brand.logo` and optionally `logoDark` in the layout contract.

### Shared styling rules

| Element | Framework default |
| --- | --- |
| Cards, standalone tables and responsive record cards | `--color-bg-surface`, `--color-border-subtle`, `--border-width-thin`, `--radius-container`, `--shadow-surface` |
| Header and row dividers, secondary buttons, framed icon actions, labelled search | The same subtle hairline. Controls use `--radius-control`. |
| Text fields, selects and choice controls | The same hairline width with `--color-border-strong`. Check its 3:1 contrast on both canvas and surface. |
| Sections and groups | Page supplies `--page-section-gap`. Use a smaller Stack gap within one task. Add a Divider or a surface where spacing alone leaves grouping unclear. |

Change a role once in `frontend/src/theme.css` to update its readers. Check rest, hover,
keyboard focus, selection and error states together. Framework tests cover the shared
styles and app lint checks token contrast. Review the grouping with real content.

Choose SplitPage for rapid selection when a short detail benefits from a visible list.
Use separate overview and detail routes for long records or work needing its own page.
Give each region one frame. Pair a standalone table with a plain Card heading, or put an
embedded table inside a boxed Card. Keep theme and language in account Settings. Apps
that supply their own `/profile` screen should include both preference controls there.

## Voice

How the app speaks to the people who use it: formally or not (in Dutch `u` or `je`, in German
`Sie` or `du`), the words of their work it uses and the ones it avoids, and how a button, an
empty list and an error say what happens next. A sentence or two, and an example label or
message if it helps.

## Not this

What this app must not look like, in a sentence or two.

### First screens

Preview sign-in and the module index before choosing a composition. The
`signIn` illustration, `hubLayout` and `listMarker` can change independently.
Compare `formLayout` and `detailLayout` with realistic field names, validation
errors, a new record without history and an existing record with activity.
Check a long product name, an empty list and the keyboard path to the
primary task. Give each destination an icon with a distinct meaning.
