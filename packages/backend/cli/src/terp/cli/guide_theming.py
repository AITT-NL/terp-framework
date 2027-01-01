"""The ``terp guide theming`` topic: tokens and palettes, the type and shape roles, the
brand mark and contrast.

Its own module, as the security and testing topics are: ``terp/cli/__init__.py`` is over
the size cap and recorded in ``packages/backend/OVERSIZED.json``, a shrink-only ratchet, so
a topic that grows moves out of it rather than growing it.
"""

from __future__ import annotations

TOPIC = """\
Theming and branding (design tokens, palettes, the brand mark)

- Use the shared tokens for palette, typography and spacing. For a custom screen, use a
  plain Page and import styles from "./Board.module.css". Apply className={styles.board}
  and define .board in that file. Global stylesheets belong to the bootstrap token pipeline.
- THE SHIPPED PALETTES, plus "system":
      midday  twilight  evening  night  contrast
  Named for the time of day they suit: midday is the light set, twilight a dimmed dark,
  evening the slate dark, night the near-black dark. `contrast` is a high-contrast light
  set. A palette chosen by name is `data-theme` on <html>; the theme control in account Settings
  offers all five plus "system" (follow the viewer's own platform preference) and persists
  the choice. "system" is also where an app opens until someone picks, unless it declares
  `defaultTheme`, and it sets no `data-theme` at all: a light platform shows the tokens under
  `:root` (midday's), and a dark one those under `:root:not([data-theme])` inside
  `@media (prefers-color-scheme: dark)` (night's).
  `light`, `dark` and `midnight` are the EARLIER names of midday, evening and night. They
  are still accepted wherever a theme is named (defaultTheme, a stored choice, data-theme)
  and resolve to the new name -- but the theme toggle now writes the new names, so a
  selector in your own theme.css must use them: `[data-theme="dark"]` no longer matches.
- TO CHANGE HOW YOUR APP LOOKS, redefine tokens in `frontend/src/theme.css`. It is
  imported last and therefore wins the cascade. Declare only what you are changing;
  everything else falls back to the framework's value.

  The order is tokens.css, then house-style.css, then theme.css. The middle one belongs
  to your organisation's styling tool, which rewrites it wholesale — never edit it. To
  depart from a house style, declare the token in theme.css; nothing takes that back.

      :root { --color-brand-primary: #1e40af; }
      [data-theme="evening"] { --color-brand-primary: #1e3a8a; }
      [data-theme="night"], [data-theme="midnight"] { --color-brand-primary: #cedafe; }
      @media (prefers-color-scheme: dark) {
        :root:not([data-theme]) { --color-brand-primary: #cedafe; }
      }

  A token under `:root` is shown in every palette chosen by name and on a light platform
  before anyone picks one — what you want for spacing, corners and typography. A colour
  there is the high-contrast palette's too, so it must reach that palette's 7:1, as
  #1e40af does. For one palette, use its selector; for what a dark platform shows before
  anyone picks, `:root:not([data-theme])` inside the dark scheme's group.

  theme.css and house-style.css DECLARE TOKENS AND NOTHING ELSE, and the boundary lint
  reads both from src/main.tsx (ADR 0225): custom properties under :root or a palette's
  [data-theme] selector (and :root:not([data-theme]) inside a prefers-color-scheme group),
  @font-face for a face you serve yourself, and @media and @supports groups of those. A rule
  on a component's marker, a property that is not a token, !important or a url() in a token is
  refused with its line. When no token can express what you need, put the rule in a
  stylesheet of your own and import it in src/main.tsx under a justified
  `// terp-allow-no-style-imports: <reason>` marker, which the escape-hatch budget counts.
- THE PAGE'S BACKGROUNDS MOVE AS A SET (ADR 0169). `--color-bg-canvas` is the page,
  `--color-bg-surface` is the fill for peer surfaces such as cards, tables and charts.
  `--color-bg-subtle` distinguishes a subordinate region such as a table heading. Pick
  these colours together and check the field boundary against the surface and canvas.

      [data-theme="midday"] {
        --color-bg-canvas: #e8eef8;
        --color-bg-subtle: #f4f7fc;
        --color-bg-surface: #ffffff;
        --color-border-strong: #767d83;
      }
      @media (prefers-color-scheme: light) {
        :root:not([data-theme]) {
          --color-bg-canvas: #e8eef8;
          --color-bg-subtle: #f4f7fc;
          --color-bg-surface: #ffffff;
          --color-border-strong: #767d83;
        }
      }

  Light surfaces go under midday's selector and the light scheme's group rather than
  under `:root`, which would set them under every dark palette's light text as well.

  The figures below the page title share the canvas colour in every shipped palette.
  Their background has its own token, `--color-bg-summary`. Set it per palette when a
  house style needs a distinct summary surface. Check its labels, values and accent ink
  against that surface.

- STARTING POINTS. Run npx terp-look --help from frontend/. Harbor has a spacious
  header, Civic has serif titles and strong field baselines, Dispatch uses compact
  tables and Livery has rounded buttons and borderless cards. Atlas pairs solid icons
  with a list and a side preview. Grove pairs a floating header with wide cards.
  Orbit highlights progress. Weave groups cards on a board. Supply cardPreview on
  a list or groupCardsBy on a grid to bind those views to the app's records.
  For example, npx terp-look dispatch prints CSS for src/theme.css.
  npx terp-look dispatch --shell prints layout keys to merge into layout-contract.json.
  npx terp-look dispatch --brand '#e35214' --nav '#182b52' derives separate colours
  for actions and navigation. The Contrast palette keeps its own colours.
  npx terp-look livery --overview prints overview.ts. Pass appearance to renderTerpApp
  for symbols, buttons, navigation, mobile menus, page composition and title actions.
  npx terp-look atlas --mark prints an SVG for the browser tab in public/favicon.svg.
  The shell and sign-in follow appearance.mark. Custom logos take priority. In older
  apps remove the placeholder shell.brand.logo reference to /favicon.svg to use the
  theme-aware mark. Leave deliberate custom artwork in place. On a screen pass
  overview.summary to StatGroup's layout, overview.records to DataView's desktopLayout
  and overview.gridColumns to gridColumns. For createAt="toolbar" put the create action
  in DataView's toolbarTrailing slot. Otherwise place it in the page actions.
  The commands print to stdout. Keep the existing contract, brand and navigation groups.
  Run npm run lint against the combined sheets.

- COMPONENT ROLES (ADR 0246). These apply throughout the app, including in modules.
  --radius-button, --radius-field and --radius-nav inherit --radius-control until
  you set them separately. Multi-line fields still cap at --radius-container.
  --button-label-weight sets numeric weight (500 to 900). --field-baseline-width
  sets the bottom edge (1px to 4px). --card-padding and --card-border-width
  affect boxed Card sections. --table-heading-case and --table-heading-spacing
  control case and letter spacing, including sortable headings.
  Pair --color-nav-current-bg with --color-nav-current-fg for the current link in
  the header, drawer or expanded sidebar. The collapsed icon keeps the inverted
  sidebar pair. Set --color-tab-current-bg and --color-tab-current-fg together
  for selected tabs and module links. The marks follow their label ink.
  Declare paint per palette and form once on :root.

- PAGE HIERARCHY. Set --page-title-size in :root to size the title at the end of the
  breadcrumb trail independently of its links and other small text. Set --page-section-gap
  to adjust the room between direct sections while keeping a grid's internal spacing.
  The summary stays flush with the title band and the sequence bar follows the section gap.
  The defaults are var(--font-size-xl) and var(--space-6). For a compact heading,
  set --page-title-size to var(--font-size-sm). Check long names and actions on a
  phone and in a capped form, where the parent link sits above the title.

- TYPE AND SHAPE CARRY AN IDENTITY, not only colour (ADR 0223). They have roles, each
  defaulting to the scale step its readers used before, so an app that sets none looks
  exactly as it did:

      --font-family-heading   the face of every title: a page, a section, a card, a
                              dialog, the app's own name in the shell
      --font-weight-heading   their weight (the sign-in title and an access screen's
                              section titles keep their bold)
      --radius-control        what a person presses or types into: buttons, fields, the
                              navigation's items, the menu trigger (a multi-line field: a
                              textarea, a list-box select or a multiple combobox, takes
                              it up to the container corner, and no rounder)
      --radius-container      what holds content: cards, the table's frame, charts,
                              figures, dialogs, popovers

  Set a role to give its readers a value of their own. Move the step under it in `:root`
  (`--radius-md`, `--radius-lg`, `--font-family-sans`, `--font-weight-semibold`) to move
  everything that reads that step, the roles included for as long as you leave them unset.
  A role is resolved on the root, which is where theme.css declares everything: a step set
  under :root or a palette's selector reaches the roles. (A step declared again below the
  root, in a stylesheet under the marker or under a palette selector on an element of your
  own, does not reach a role's readers there: set the role there as well.)

      :root {
        --font-family-heading: ui-serif, Georgia, "Times New Roman", serif;
        --font-weight-heading: 500;
        --radius-control: var(--radius-full);   /* pill-shaped buttons and one-line fields */
        --radius-container: var(--radius-sm);   /* nearly square cards */
      }

  A component of your own takes the same roles in its CSS Module (`font-family:
  var(--font-family-heading)` on its title, `border-radius: var(--radius-container)` on
  its frame), so it follows a house style the way the framework's own components do.

  A FACE is a font stack, and the browser takes the first face in it that it finds, so end
  it in a generic family (`serif`, `sans-serif`, `system-ui`) that every system resolves.
  Faces a reader's system already has need nothing loaded, but not every system has the
  same ones: `ui-serif` and `ui-rounded` exist only on some platforms, which is why the
  stack above goes on to Georgia and then `serif`. YOUR OWN TYPEFACE is a file the app
  serves itself: put the .woff2 in `frontend/public/fonts/` and declare it in theme.css,
  above the role that names it:

      @font-face {
        font-family: "Brand Sans";
        src: url("/fonts/brand-sans.woff2") format("woff2");
        font-weight: 400 700;
        font-display: swap;
      }
      :root { --font-family-heading: "Brand Sans", var(--font-family-sans); }

  The app's security policy admits fonts from its own origin only (`font-src 'self'`),
  so a font service's stylesheet or file URL is refused in the browser: download the
  file, and check that its licence lets you ship it. A house style can name a family but
  never load one, because its values refuse `url(`; the file is each app's own reviewed
  change. A lighter heading weight reads less firmly at small sizes and no contrast
  pairing records that, so look at the headings in every shipped theme after changing it.

- TO SHIP ON A PALETTE OTHER THAN midday, name it in the layout declaration — never by
  restyling one palette to imitate another:

      frontend/layout-contract.json -> { "defaultTheme": "night" }

  Legal values are the palettes named above, plus "system". Passing `defaultTheme` as a bootstrap
  option as well is refused (terp guide layouts). Your organisation's styling tool may
  seed this key; changing it here makes it yours and later rollouts leave it alone.

  ONE more line for a palette that is dark. A person's own choice is read from
  localStorage before the first paint by `frontend/public/theme-bootstrap.js`, which the
  template wires into index.html — so a viewer who picks dark does not get a white flash
  on reload. A DECLARED default is not a person's choice and that script leaves it alone,
  so declare it on the document as well and the app opens in its own palette with no
  flash either:

      frontend/index.html -> <html lang="en" data-theme="night">

  Both halves are the same fact, in the two places that can each answer at a different
  moment: the attribute is there before anything runs, and the script overrides it only
  for someone who has chosen otherwise.
- THE BRAND MARK is a path, not JSX. Put the file in `frontend/public/` (Vite serves
  that directory at the site root) and declare it:

      "shell": { "brand": { "logo": "/logo.svg", "logoDark": "/logo-dark.svg" } }

  `logoDark` is picked automatically under a dark palette — most company logos have
  fixed colours and cannot survive one, and several of the shipped palettes are dark.
  The shell sizes the mark itself, in a box of `--shell-brand-size`; move that token in
  theme.css rather than scaling the image. An app that wants an inline SVG or a
  component can still pass the `logo` bootstrap option instead — declaring both is
  refused. The browser TAB mark is separate and cannot be declared: a browser reads it
  from `index.html` before any app code runs, so edit the <link rel="icon"> there.
- WHICH TOKENS EXIST is published, not guessed: @terpjs/contract ships
  tokens.manifest.json (every token, its category, its per-palette values, and whether
  a palette may vary it). Spacing, corners, typography, motion and z-index are
  theme-INVARIANT by design — declare them once in `:root`. An app whose spacing
  changed when someone switched palette is not what anyone means by a theme.
- CONTRAST is measurable, so measure it. @terpjs/contract holds every pairing the shipped
  palettes paint to two models (ADR 0170): the WCAG ratio, and APCA lightness contrast at
  the level the text's reading asks for -- Lc 90 for body text, 75 for secondary text a
  reader still has to take in (a label, a hint, a link, a badge), 60 for a count or a
  position. The manifest publishes both: each of `textPairs` names its `reading`, and
  `apca.minimumLc` the floors. WCAG's ratio alone passes light text on a dark ground that
  reads poorly, which is why both are held. In module code the same split is `Text`'s
  tone: `muted` for anything read, `subtle` only for what orients.

  THE BOUNDARY LINT MEASURES YOUR COLOURS (ADR 0239). It reads tokens.css, house-style.css
  and theme.css in the order src/main.tsx imports them, resolves them as a browser's
  cascade does in every palette (each by name, its earlier name included, and the one
  that follows a light or a dark system), and measures every pairing the manifest
  declares wherever one of its two colours comes from your sheets. A colour that leaves a
  pairing under either floor is refused on the sheet's import, with its line, both
  colours, the figure, the floor and the palettes; a colour reached through var() is
  refused where it is set. Give the colour its palette's selector, or set the token it
  is painted with beside it. A value the lint cannot measure is refused too, because a
  contrast nobody measured is not one that passed: it reads #rrggbb, rgb(), hsl(),
  oklch() and oklab() with a number in each channel, inside sRGB, the named colours and
  var() of a token holding one, and not a translucent colour, currentColor, color-mix(),
  light-dark(), a relative colour, or var() or calc() inside a channel. A pairing a
  person has judged by eye goes under a justified
  `// terp-allow-token-contrast: <reason>` marker on that import, which the escape-hatch
  budget counts.
- Use `--border-width-thin` and `--color-border-subtle` for ordinary card and table
  frames, dividers, secondary buttons, framed icon actions and the labelled search box.
  Fields and choice controls use the same width and `--color-border-strong`. The app's
  contrast lint measures this edge against its actual canvas and surface at 3:1.
  Focus, invalid and selected states keep their semantic signals.
- Cards and standalone tables share `--radius-container` and `--shadow-surface`
  (var(--shadow-sm) by default). To flatten them, set `--shadow-surface: none`
  in theme.css. Popovers and dialogs have their own elevation and boundary.
"""
