# `frontend/token-contrast`

**The colours an app sets keep every pairing legible in every palette**

> Generated from the catalog by `tools/generate_rule_docs.py` — do not
> edit by hand; the parity test holds this page to
> `packages/frontend/eslint-boundaries/catalog/frontend/token-contrast.json`.

## Why this rule exists

The framework holds each pairing it paints, an ink on a surface, to a floor in every palette it ships: the WCAG contrast ratio, and for text the APCA lightness contrast its reading asks for. An app changes those colours in its two token sheets, the house style's and its own, and a colour chosen with one palette in mind can leave a pairing unreadable in another: a brand colour set for every palette reaches the high-contrast one, and a light one chosen for a dark palette leaves the primary button's white label faint. So the palettes are resolved from the framework's sheet and the app's two as a browser's cascade resolves them, in every state a viewer can reach (each palette by name, an earlier name included, and the one that follows a light or a dark system), and every pairing that takes a colour from an app's sheet is measured against both floors. A pairing below its floor is refused on the import of the sheet that set the colour, with the line, both colours, the figure, the floor and the palettes; for the house style's sheet the remedy is to fix the style in the tool that writes it. A colour that cannot be measured (translucent, mixed, taken from the text around it, or outside sRGB) is refused too, because a contrast nobody measured is not one that passed.

## How Terp realises this

The bootstrap (src/main.tsx) imports @terpjs/contract/tokens.css, ./house-style.css and ./theme.css, and the rule reads the three in that order, with the pairings and floors @terpjs/contract publishes in tokens.manifest.json (textPairs and their reading, nonTextPairs, each palette's minimumContrast, nonTextMinimumContrast, apca.minimumLc). A colour is read as #rrggbb, rgb(), hsl(), oklch() or oklab() inside sRGB, a CSS named colour, or var() of a token holding one, its fallback included; a declaration inside an @supports group or another media query is measured as one that may apply. Only a pairing that takes a colour from an app's sheet is reported, on that sheet's import; the framework's own palettes are held by @terpjs/contract's tests. A colour meant for some palettes goes under their selector, [data-theme='night'] { --color-brand-primary: #1e40af; }, and terp guide theming has the recipe.

## If you really need an exception

Add a justified marker on (or immediately above) the line, and record it
in your app's escape-hatch budget:

```
// terp-allow-token-contrast: <reason>
```

An unjustified marker is itself a violation, and marker counts must
exactly match the checked-in budget (which can only shrink).

## What the check is not required to catch

A check precise enough to have no false positives has limits. This
rule's limits are recorded as data (its corpus's `RESIDUALS.json`), so
where detection ends is a statement rather than a guess:

- a colour set outside the three token sheets (a stylesheet the bootstrap imports under the no-style-imports opt-out, one linked from index.html or built by script) is not resolved: the rule reads the token sheets the bootstrap imports, in that order
- a palette reached only through a data-theme value the token manifest does not name (a palette of the app's own) is not measured: the states are the manifest's palettes, their earlier names, and the palette that follows the system
- an ink an app's CSS Module sets on a surface it sets is not a pairing the manifest declares, so it is not measured here; frontend/no-style-imports holds a module's paint to the palette roles

**These are not exemptions.** The rule governs those forms exactly as it
governs any other — a checker is simply not required to find them, so
review is the control there. The list only shrinks: closing one means
adding the corpus case that contracts it.

## Enforcement

- Checked while the app runs? No — this is a property of the written source only; the build-time check is the control, by recorded decision.
- `build-time`: `@terpjs/eslint-boundaries` — `terp/token-contrast`
