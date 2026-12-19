# 0239 — The colours an app sets are measured in every palette

- **Status:** Accepted on 2026-12-09 and built in the same change. The owner asked for it after
  comparing the design recipe with a frontend-design skill published for coding agents and a
  design-file format whose linter checks contrast where Terp did not. Held by
  `packages/frontend/eslint-boundaries/src/tokenContrast.test.js` (the cascade it runs equals
  Chromium's in every state a viewer can reach, the framework's tokens.css keeps the shape that
  comparison was made on, every message is pinned with its floors and palettes, a figure is cut
  and never rounded, the house style's finding names its tool, an unmeasurable colour is refused,
  the marker waives one sheet's import and nothing else, a bootstrap without the framework's
  sheet is still measured, and a manifest it cannot read is a finding), `colors.test.js` (every
  colour it reads equals the pixel Chromium paints for the same text, and every colour it refuses
  says why), `findings.test.js` ("rechecks the bootstrap when only the installed contract's palettes
  change", and "... only the code that measures it changes"), `@terpjs/contract`'s `contrast.test.js` (the measures the contract's palettes and this
  rule share), `test_template.py` and `test_cli_guide.py` (the colour examples the template and
  the guide show are, exactly, the corpus cases `compliant-03` and `compliant-04`), the
  `token-contrast` corpus cases and the rule's recorded residuals.
- **Date:** 2026-12-09.
- **Amended by:**
  [ADR 0246](0246-the-parts-of-a-component-have-roles-and-an-apps-look-is-its-own.md) (proposed on
  2026-12-19): the pairs grow with each paint role, which inherits every pair of the token it
  defaults to.
- **Relates:** [ADR 0170](0170-text-is-held-to-the-contrast-its-reading-asks-for.md) (the two
  measures and the floors by reading, which this holds an app's colours to),
  [ADR 0225](0225-the-bootstrap-sheets-declare-tokens.md) (the two sheets
  read as token sheets, whose grammar this reads), [ADR 0224](0224-a-frontend-starts-from-a-design-brief.md)
  (which recorded that no control measured a brand colour an app sets),
  [ADR 0122](0122-the-catalog-is-frozen-at-its-breadth-and-grows-in-legibility.md) (a new rule
  needs a consumer outside the catalog; decision 6 names it), and
  [ADR 0103](0103-the-ideology-one-pattern-enforced-escapable-by-proof.md) (enforced, and
  escapable by a counted marker).

## Context

The framework measures its own palettes. `@terpjs/contract` declares every pairing a component
paints, an ink on a surface, in its token manifest, and its tests hold each one to the WCAG ratio
(4.5:1, 7:1 in the high-contrast palette, 3:1 for what is not text) and, for text, to the APCA
lightness contrast its reading asks for (ADR 0170), in every palette it ships.

An app changes those colours. The organisation's styling tool writes `house-style.css`, the app
writes `theme.css`, and both load after the framework's sheet and win the cascade, per token.
Nothing measured the result, and ADR 0224 wrote the gap down. It was not only a gap in principle.
The framework's own examples, which an agent copies, taught colours that fail:

- The template's `theme.css` and `terp guide theming` showed a dark palette given a light brand
  colour, `[data-theme="evening"] { --color-brand-primary: #60a5fa; }`. On it the primary
  button's white label is 2.54:1 and Lc 54.67, against floors of 4.5:1 and Lc 75. The
  `no-style-imports` catalog entry and its compliant corpus case carried the same colour in the
  night palette, and a lighter one, `#93c5fd`, in the house style's evening palette (1.80:1).
- The same comment's first example put a brand colour under `:root`, `#2563eb`. A token under
  `:root` reaches every palette chosen by name, so that colour is the high-contrast palette's too,
  where the label is 5.16:1 against the 7:1 that palette promises.
- The guide's example of moving the page's backgrounds as a set declared light surfaces under
  `:root`, which put every dark palette's light text on a white surface.

Each reads as plausible, none shows a fault until it is looked at in the palette it breaks, and
the manifest already holds everything needed to find it. The review that found these was
prompted by a frontend-design skill published for coding agents in November 2026
(`google-gemini/demolab`, `gemini-frontend-design`) and a widely used design-file format for
coding agents (`google-labs-code/design.md`), whose linter checks a design's colour pairs for
WCAG contrast. Terp, which has the pairings and the floors, did not apply them to an app.

## Decision

### 1. `terp/token-contrast` measures every pairing an app's colour is painted in

The rule reads the three sheets the bootstrap imports, `@terpjs/contract/tokens.css`,
`./house-style.css` and `./theme.css`, in that order, with the pairings and floors from the token
manifest the app has installed. For every state a viewer can reach, it resolves each paired token
to the colours it can paint, and measures every pairing that takes a colour from one of the app's
two sheets: a text pairing against its palette's ratio and its reading's Lc, a non-text pairing
against the non-text ratio. A pairing whose two colours both come from the framework's sheet is
the framework's, held by its own tests, and is not reported here.

A bootstrap that leaves the framework's sheet out is measured all the same, on the sheets it
imports, because the components paint the manifest's pairings with whatever those sheets declare.
A manifest the rule cannot read from the app's install is itself a finding, on the bootstrap's
first import, since nothing else would say the colours went unmeasured. The rule is silent only
where the bootstrap imports the framework's sheet and that import does not resolve, which the
bundler refuses.

The states are each palette by name, each earlier name by itself (an `index.html` written before a
rename still says `data-theme="midnight"`, which the pre-paint script leaves standing, and a
selector matches the attribute's exact value), each under a light and a dark system (a
`prefers-color-scheme` group may restrict a token to either), and no palette chosen, where the
palette follows a light or a dark system.

### 2. The cascade is the browser's, and is held to one

The three sheets are unlayered, so the rule resolves them as a browser does: the declaration that
applies with the highest specificity wins, and the later one between equals. `:root` and a
palette's `[data-theme]` selector weigh one class, `:root[data-theme]` and `:root:not([data-theme])`
two. A `prefers-color-scheme` group applies in its scheme; any other `@media` or `@supports` group
makes its declarations ones that may apply, so each is measured beside the one that applies
without it, because whenever it applies it is what is painted. `var()` is followed through the
same cascade, its fallback included, and a loop is read as one.

That is a claim about browsers, so it is checked against one. The tests pin the colour of every
token, in every state, that Chromium painted for the same sheets, and hold `@terpjs/contract`'s
real sheet to the selector shapes those sheets use. The selectors read are exactly the ones
`terp/no-style-imports` admits in the two sheets, from the same grammar, so a declaration one rule
admits is one the other resolves.

### 3. A colour is measured as a screen paints it, or refused

The rule reads `#rrggbb` (and the short and opaque-alpha forms), `rgb()` and `hsl()` in either
syntax, `oklch()` and `oklab()`, each with a number in every channel and inside sRGB, and the CSS
named colours, as Chromium reads them, and holds each to the pixel Chromium paints for the same
text. It does not guess at the rest: a translucent colour or `transparent` (what shows through
decides its contrast), `currentColor` (it differs from one element to the next), a colour outside
sRGB (each screen maps it its own way), a channel that holds `var()` or `calc()`, a relative
colour (`oklch(from ...)`), and `color-mix()`, `light-dark()`, `lab()`, `hwb()` and the like are
each refused with the reason, and so is a `var()` of a property nobody declared. A contrast nobody
measured is not one that passed.

The two measures are the contract's own. The WCAG ratio and the APCA lightness contrast are
published once, as `@terpjs/contract/contrast`: the contract's tests hold its palettes to them,
its build writes the manifest's `apca.version` from them, and this rule imports them, so the rule
cannot measure an app's colour otherwise than the contract measures its own. `@terpjs/eslint-boundaries`
therefore depends on `@terpjs/contract`, as `@terpjs/react-core` already does.

Figures are cut to two places, never rounded, so 4.499:1 reads as 4.49:1 and never as the floor.
The rule refuses to measure at all when the manifest the app has installed names another APCA
build than the measures it imports, since the floors were set for that build.

### 4. One finding per declaration, on the import of the sheet that set it

A finding is reported on the bootstrap's import of the sheet that holds the declaration, and says
what a person needs to change it: the sheet and its line, the token and its value, then each
pairing it falls short in, by name and in words (`primary-button-label (primary button label:
--color-brand-primary-contrast #ffffff on --color-brand-primary #60a5fa)`), with each figure
that falls short, the floor it must reach, and the palettes it falls short in. The first few
pairings are spelled out and the rest counted. A palette's floor is never folded into another's,
so the high-contrast palette's 7:1 is listed as its own. An earlier name is named only when it
stands alone.

The declaration reported is the app's one that set the colour, which is not always the paired
token's own. A colour read through `var()` is followed to the declaration that holds it: the house
style may point a paired token at a colour of its own that `theme.css` then overrides, and the
framework may point one at a token the app sets. Of the app's declarations on the way, the later
sheet's is taken, since `theme.css` is where an app departs from its house style, and within one
sheet the one nearest the colour; the pairing names the tokens the colour was read through
(`--color-brand-primary #60a5fa through --brand-base`). A pairing whose colours are read through
the framework's declarations alone is the framework's.

The remedy depends on who owns the sheet, as in ADR 0225. For `theme.css` it is to choose colours
that reach the floor in every palette the app shows. A colour under `:root` is shown in every
palette chosen by name, the high-contrast one included, and on a light system before any is
chosen; a colour meant for some palettes goes under their selector, beside the token it is painted
with when that one must move too, and the palette shown before any is chosen takes its own under
`:root:not([data-theme])` inside the light or the dark scheme's group. For `house-style.css` it is
to fix the style in the tool that writes the file and apply it again, and to depart from it in
`theme.css`.

### 5. The escape is a counted marker on that import

A pairing a person has judged by eye goes under `// terp-allow-token-contrast: <reason>` on the
import of the sheet, counted in the escape-hatch budget and decided by a person (ADR 0059). It
waives that sheet's findings and no other's.

### 6. A new rule, with a consumer

ADR 0122 asks a new rule to name a failure it would have caught in a real application. The
Context names several, in the examples the framework itself handed to every agent that themed an
app; each is now refused, and each example now shows a colour that passes. The rule does not widen
what the catalog governs so much as apply a measure the framework already holds itself to: the
pairings, the floors and the palettes are the manifest's, and the rule adds only the app's colours
to them.

### 7. The framework's examples are measured cases, and paint where an app opens

The colour examples the template's `theme.css` and `terp guide theming` show are each, exactly, a
compliant `token-contrast` corpus case (`compliant-03`, `compliant-04`), held equal by
`test_template.py` and `test_cli_guide.py`, so what an agent copies is what the lint measures
against the real palettes. They also show where a generated app opens. It declares no
`defaultTheme`, so it opens on "system", which sets no `data-theme` on `<html>`: a light system
shows the tokens under `:root`, a dark one those under `:root:not([data-theme])` inside the dark
scheme's group. An example that gives a colour only to palettes chosen by name passes every floor
and paints nothing until someone picks one, which no floor can catch, so `tokenContrast.test.js`
holds each case to paint its own colours in both of those states.

## What it does not do

- **It does not read a colour set elsewhere.** A stylesheet imported under the `no-style-imports`
  marker, one linked from `index.html` or built by script, and an app's CSS Modules are outside
  it; a module's paint is held to the palette roles by `no-style-imports`, whose pairs the
  palettes already measure. Each limit is recorded as a residual.
- **It does not measure a palette of the app's own.** The states are the manifest's palettes and
  their earlier names; a `data-theme` value the manifest does not name is not one of them.
- **It does not judge a colour that passes.** A brand colour that reaches every floor may still be
  the wrong one for the app; that is the design brief's to say (ADR 0224).
- **It does not measure at runtime.** A palette's colours are fixed in the emitted stylesheet, and
  a browser paints what it is given: there is no seam that could refuse a pairing, only one that
  could observe it.

## Consequences

- An app whose sheets set a colour that falls short in any palette fails its boundary lint, which
  Studio's per-turn gate runs, with the finding on the sheet's import. An app that set the
  framework's former example colours sees exactly that finding after upgrading, and the remedy
  names the change.
- A house style that falls short is refused in every app that applies it, with the remedy sent to
  the styling tool. The tool can measure before it writes, with the manifest it already reads.
- The findings cache keys on the installed `@terpjs/contract`'s sheet and manifest and on the
  measures the rule imports, as well as the app's sheets, so a new release of the palettes or the
  measures is measured on the next run.
- `@terpjs/eslint-boundaries` depends on `@terpjs/contract` for its measures, in the same-release
  range every internal dependency carries. The sheet and manifest are read from the app's own
  install, and a skew between that copy's APCA build and the measures is refused by name.
