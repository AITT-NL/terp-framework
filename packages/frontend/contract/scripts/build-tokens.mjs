/**
 * Token build: the theme registry in `themes.json` plus one source per theme -> the compiled
 * stylesheet `src/tokens.css` and the published `src/tokens.manifest.json` (design §7.1, item 2).
 *
 * The output is one stylesheet with a block per theme:
 *   1. `:root`                       — the base theme, and the only block carrying geometry.
 *   2. `[data-theme='<name>']`       — one per non-base theme, colours only, an explicit choice.
 *   3. `@media (prefers-color-scheme: dark)` scoped to `:root:not([data-theme])`
 *      — the OS preference selects the registry's `systemDark` theme when nothing is pinned.
 *
 * The media selector matches only an *unpinned* root. It used to be
 * `:root:not([data-theme='light'])`, which was equivalent while `light` and `dark` were the
 * only themes and became a defect the moment a third existed: it matches
 * `[data-theme='contrast']`, outranks it on specificity (two compound parts against one), and
 * so laid the dark colours over a theme the app had explicitly pinned whenever the OS
 * preferred dark.
 *
 * Apps opt in/out per user via the `data-theme` attribute on <html> (react-core's
 * `ThemeProvider` manages it); with no attribute the OS preference wins. Regenerate with
 * `npm run -w @terpjs/contract tokens`; the frontend CI gate fails on drift.
 */
import { mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";

import StyleDictionary from "style-dictionary";

import { APCA_VERSION } from "../src/contrast.js";

const packageRoot = resolve(dirname(fileURLToPath(import.meta.url)), "..");
const buildDir = mkdtempSync(join(tmpdir(), "terp-tokens-"));

const read = (name) => JSON.parse(readFileSync(join(packageRoot, name), "utf8"));

/**
 * WCAG 2.1 AA for normal-size text — the floor every theme is held to unless `themes.json`
 * raises it. Declared here because the manifest publishes an effective floor per theme and
 * the contrast gate reads it back; the constant has one home, on the writing side.
 */
const AA_NORMAL_TEXT = 4.5;

/**
 * WCAG 2.1 SC 1.4.11, non-text contrast: the bar for a control's visual boundary and for a
 * state or focus indicator. Published once at the top level rather than per theme, and that is
 * the claim: it is FLAT across every theme, including the one that raises its text floor to
 * AAA, because WCAG defines no AAA tier for non-text contrast. A consumer holding the
 * `nonTextPairs` section to a theme's raised text floor would be enforcing a standard nobody
 * wrote; one holding it to nothing would read the section as decorative.
 */
const UI_COMPONENT = 3;

/**
 * The APCA lightness contrast (Lc) each way of reading a text pairing must reach, beside the
 * WCAG ratio rather than instead of it (ADR 0170). WCAG 2's ratio flatters light text on a dark
 * ground, so a dark theme can pass AA everywhere and still set its secondary text at a level
 * APCA rates as hard to read; Lc is measured the way a reader perceives it in both polarities.
 *
 * Published with the algorithm's version because an Lc means nothing without its constants:
 * a consumer measuring with another APCA build would hold the same palette to different
 * numbers. The floors are APCA's own levels: 90 its preferred level for fluent text, 75 its
 * minimum for body text, 60 its minimum for content text that is not read as body text, which
 * is how this sheet reads a count or a position. Every theme is held to them, the
 * high-contrast one included, because the reading belongs to the text and not to the palette.
 */
const APCA = {
  version: APCA_VERSION,
  minimumLc: { body: 90, secondary: 75, incidental: 60 },
};

const registry = read("themes.json");
const themes = registry.themes;
const base = themes.find((theme) => theme.name === registry.base);
const overlays = themes.filter((theme) => theme.name !== registry.base);

// The generator is the first thing to read the registry, so it is the right place to refuse a
// registry that cannot produce a coherent sheet. Each of these would otherwise emit something
// that looks fine and behaves wrongly in the browser.
if (!base) throw new Error(`themes.json: base theme "${registry.base}" is not in the list`);
if (!themes.some((theme) => theme.name === registry.systemDark)) {
  throw new Error(`themes.json: systemDark "${registry.systemDark}" is not in the list`);
}
if (registry.systemDark === registry.base) {
  throw new Error("themes.json: systemDark must not be the base theme");
}
// Every name a theme answers to: its own, then the names it had before a rename. An alias is a
// data-theme value like any other, so it must be one, and no two themes may claim one name --
// the selector would then paint whichever block came last.
const namesOf = (theme) => [theme.name, ...(theme.aliases ?? [])];
const claimed = new Map();
for (const theme of themes) {
  for (const name of namesOf(theme)) {
    if (claimed.has(name)) {
      throw new Error(`themes.json: "${name}" names both ${claimed.get(name)} and ${theme.name}`);
    }
    claimed.set(name, theme.name);
  }
}
for (const theme of themes) {
  for (const name of namesOf(theme)) {
    if (!/^[a-z][a-z0-9-]*$/.test(name)) {
      throw new Error(`themes.json: "${name}" is not usable as a data-theme value`);
    }
  }
  if (theme.appearance !== "light" && theme.appearance !== "dark") {
    throw new Error(`themes.json: ${theme.name} appearance must be "light" or "dark"`);
  }
}

async function buildCss(sourceFile, outputFile) {
  const sd = new StyleDictionary({
    source: [join(packageRoot, sourceFile)],
    platforms: {
      css: {
        transformGroup: "css",
        buildPath: buildDir + "/",
        files: [
          {
            destination: outputFile,
            format: "css/variables",
            options: { outputReferences: true },
          },
        ],
      },
    },
  });
  await sd.buildAllPlatforms();
  return readFileSync(join(buildDir, outputFile), "utf8");
}

/** The bare `--x: y;` declaration lines of a generated `:root { ... }` block. */
function declarations(css) {
  return css
    .split("\n")
    .filter((line) => line.trimStart().startsWith("--"))
    .join("\n");
}

/** Every theme's compiled declaration lines, keyed by theme name, in registry order. */
const compiled = new Map();
for (const theme of themes) {
  compiled.set(
    theme.name,
    declarations(await buildCss(theme.source, `tokens.${theme.name}.css`)),
  );
}
rmSync(buildDir, { recursive: true, force: true });

/**
 * The appearance switch: the one theme fact CSS can consume but cannot select on.
 *
 * `color-scheme` already records whether a theme reads light or dark, and it is the right
 * answer for native chrome — but there is no selector for it, so nothing in a stylesheet can
 * branch on it. Anything that must render one way under a light theme and another under a dark
 * one therefore needs the same fact in custom-property form. Its first consumer is `AppShell`'s
 * brand mark: the bundled icons all stroke in `currentColor`, but a company logo usually cannot,
 * and a dark-ink one is invisible on three of the five shipped themes.
 *
 * Derived rather than declared per theme, and that is the whole reason it lives here. A
 * stylesheet enumerating which themes are dark is a list that rots the first time one is added,
 * silently — the wrong mark, on the new theme only. `appearance` is required by `themes.json`,
 * validated above, and named in the registry's own comment as one of the four things a theme
 * file cannot imply. So a sixth theme cannot forget to answer.
 *
 * Values are `block` / `none` rather than any particular layout keyword: a consumer centres
 * from the BOX around the thing it is showing, so a theme never has to know what layout that
 * consumer uses.
 *
 * Deliberately NOT in the token manifest, and the two gates that had to be widened for it say
 * why in their own files: it is a mechanism, not a design knob, and a theme editor offering
 * `block` / `none` as an editable pair offers a way to break the switch.
 */
const appearanceSwitch = (appearance) =>
  `  --appearance-show-light: ${appearance === "light" ? "block" : "none"};
  --appearance-show-dark: ${appearance === "dark" ? "block" : "none"};`;

const themeBlocks = overlays
  .map(
    (theme) => `
/* ${theme.label}: an explicit choice via <html data-theme="${theme.name}">${
      theme.aliases?.length ? `, or its earlier name${theme.aliases.length > 1 ? "s" : ""} ${theme.aliases.map((alias) => `"${alias}"`).join(", ")}` : ""
    }.
   ${theme.description} */
${namesOf(theme).map((name) => `[data-theme='${name}']`).join(",\n")} {
  color-scheme: ${theme.appearance};
${appearanceSwitch(theme.appearance)}
${compiled.get(theme.name)}
}
`,
  )
  .join("");

const systemDark = themes.find((theme) => theme.name === registry.systemDark);

/**
 * Inter's other subsets, each with the unicode-range its file was cut for.
 *
 * `fonts/inter-latin-wght.woff2` is `inter-latin-wght-normal.woff2` from
 * `@fontsource-variable/inter` 5.2.5, byte for byte. The six files named here are that
 * release's other subsets of the same build (Inter 4.001), and their ranges are that release's
 * `wght.css`. Without them a letter the Latin file lacks, such as the ł, ř or ğ of a name, is
 * drawn in the system font in the middle of a word set in Inter.
 *
 * The Latin face keeps no unicode-range and is written last. A browser tries the face written
 * last first, so every character the Latin file holds is still drawn from it, and a page
 * fetches another subset only for a character the Latin file lacks.
 */
const INTER_SUBSETS = [
  ["cyrillic-ext", "U+0460-052F, U+1C80-1C8A, U+20B4, U+2DE0-2DFF, U+A640-A69F, U+FE2E-FE2F"],
  ["cyrillic", "U+0301, U+0400-045F, U+0490-0491, U+04B0-04B1, U+2116"],
  ["greek-ext", "U+1F00-1FFF"],
  ["greek", "U+0370-0377, U+037A-037F, U+0384-038A, U+038C, U+038E-03A1, U+03A3-03FF"],
  [
    "vietnamese",
    "U+0102-0103, U+0110-0111, U+0128-0129, U+0168-0169, U+01A0-01A1, U+01AF-01B0, " +
      "U+0300-0301, U+0303-0304, U+0308-0309, U+0323, U+0329, U+1EA0-1EF9, U+20AB",
  ],
  [
    "latin-ext",
    "U+0100-02BA, U+02BD-02C5, U+02C7-02CC, U+02CE-02D7, U+02DD-02FF, U+0304, U+0308, " +
      "U+0329, U+1D00-1DBF, U+1E00-1E9F, U+1EF2-1EFF, U+2020, U+20A0-20AB, U+20AD-20C0, " +
      "U+2113, U+2C60-2C7F, U+A720-A7FF",
  ],
];

const interFace = (subset, unicodeRange) => `@font-face {
  font-family: Inter;
  src: url("./fonts/inter-${subset}-wght.woff2") format("woff2");
  font-style: normal;
  font-weight: 100 900;
  font-display: swap;${unicodeRange === undefined ? "" : `\n  unicode-range: ${unicodeRange};`}
}`;

const output = `/**
 * Do not edit directly, this file was auto-generated.
 */

/* Inter, in seven subsets of one build. A page fetches a subset only when it shows a character
   in that subset's unicode-range. The Latin face has no unicode-range and comes last, and a
   browser tries the face defined last first: the Latin file draws every character it holds,
   and another subset is fetched only for a character it lacks. */
${INTER_SUBSETS.map(([subset, unicodeRange]) => interFace(subset, unicodeRange)).join("\n\n")}

${interFace("latin")}

:root {
  /* Opts native chrome (scrollbars, the <select> option popup, form controls,
     text-field carets) into the ${base.appearance} palette so it never renders as foreign
     OS-${base.appearance === "light" ? "dark" : "light"} chrome. Each theme block below sets its own. */
  color-scheme: ${base.appearance};
  /* The appearance as something a stylesheet can branch on — see appearanceSwitch above.
     color-scheme records the same fact and no selector can read it. */
${appearanceSwitch(base.appearance)}
${compiled.get(base.name)}
}
${themeBlocks}
/* ${systemDark.label}: the OS preference, unless the app pinned any theme explicitly. */
@media (prefers-color-scheme: dark) {
  :root:not([data-theme]) {
    color-scheme: ${systemDark.appearance};
${appearanceSwitch(systemDark.appearance).replace(/^ {2}/gm, "    ")}
${compiled.get(systemDark.name).replace(/^ {2}/gm, "    ")}
  }
}
`;

writeFileSync(join(packageRoot, "src", "tokens.css"), output);
console.log(`wrote src/tokens.css (${themes.length} themes)`);

/**
 * The manifest: the same tokens as machine-readable data, so a consumer does not have to
 * parse a stylesheet to find out what exists.
 *
 * Three consumers need it and none of them could get it before. A theme editor had to
 * hard-code its own token list, because `tokens.json` is Style-Dictionary-shaped and is not
 * exported from the package — only the compiled CSS is. An agent editing a theme by hand had
 * to infer names from whatever it found in `node_modules`, with no way to tell which tokens
 * are safe to theme or which must stay legible against which. And a human had no list at all.
 *
 * Everything here is derived, never restated: the token set comes from the theme sources, the
 * category from the token's own path, `themeable` from whether any non-base theme overrides it,
 * and the pairings from `token-pairs.json` — the same file the contrast gate reads. Nothing in
 * this file can disagree with the stylesheet beside it, because both are generated from the
 * same input in the same run.
 */
function cssName(path) {
  return `--${path.join("-")}`.replace(/([a-z0-9])([A-Z])/g, "$1-$2").toLowerCase();
}

/**
 * A source value as the stylesheet declares it.
 *
 * A token may name another by reference: ADR 0223's roles default to a step of their scale
 * (`"{radius.md}"`), so a theme that moves the step moves the role with it until it sets the
 * role itself. `outputReferences` emits that reference into the sheet as `var(--radius-md)`,
 * and the manifest has to say the same, for two reasons. Its test holds every recorded value
 * to the sheet's own declaration. And the source's `{…}` syntax is Style Dictionary's, which no
 * consumer reads: a tool that scopes the shipped values onto an element, as the Studio's
 * preview does, would be handed a declaration the browser drops.
 */
function cssValue(value) {
  return String(value).replace(/\{([^{}]+)\}/g, (_, reference) => `var(${cssName(reference.split("."))})`);
}

/**
 * Every leaf `{ value }` in a token tree, as `[cssName, { value, category }]`.
 *
 * The category is the source tree's own top-level family, not a re-split of the CSS name:
 * `zIndex.base` is in the `zIndex` family even though it flattens to `--z-index-base`, and
 * splitting the CSS name would have called that family `z`.
 */
function flatten(node, path = []) {
  if (node && typeof node === "object" && "value" in node) {
    return [[cssName(path), { value: cssValue(node.value), category: path[0] }]];
  }
  if (!node || typeof node !== "object") return [];
  return Object.entries(node).flatMap(([key, child]) => flatten(child, [...path, key]));
}

const sources = new Map(
  themes.map((theme) => [theme.name, new Map(flatten(read(theme.source)))]),
);
const baseTokens = sources.get(base.name);
const pairs = read("token-pairs.json");

// Part roles share one fallback across readers. Derive it from the declaration
// so the published value and the CSS cannot drift apart (ADR 0246).
const roles = read("component-roles.json");
function componentRole(name, fallback) {
  const role = roles[name];
  if (!role) return {};
  const kind = name.startsWith("--color-") ? "paint" : "form";
  return { role: { kind, ...role, fallback } };
}

const manifest = {
  $comment:
    "Generated by scripts/build-tokens.mjs from themes.json, the per-theme token sources, component-roles.json and " +
    "token-pairs.json. Do not edit directly; regenerate with `npm run -w @terpjs/contract " +
    "tokens`. CI fails on drift.",
  // The themes a `values` key can name, so a consumer can build a theme picker from this file
  // alone rather than hard-coding the list it happens to know about.
  base: registry.base,
  systemDark: registry.systemDark,
  themes: themes.map(({ name, label, appearance, description, minimumContrast, aliases }) => ({
    name,
    label,
    // The names this theme had before a rename. Accept them wherever a theme is named, and map
    // them to `name`; the stylesheet already paints them as this theme.
    aliases: aliases ?? [],
    appearance,
    description,
    // The ratio this theme's declared text pairings must reach, published as a NUMBER on every
    // theme rather than only on the one that raises it. A consumer that saw the field only on
    // `contrast` would have to know WCAG's AA constant to interpret its absence, and would then
    // be free to interpret it differently from the gate — which is the one thing this file
    // exists to prevent. `tokens.contrast.test.js` reads this value instead of re-deriving it,
    // so the published floor IS the enforced floor.
    minimumContrast: minimumContrast ?? AA_NORMAL_TEXT,
  })),
  tokens: [...baseTokens.entries()].map(([name, token]) => ({
    name,
    category: token.category,
    ...componentRole(name, token.value),
    // Only the themes that actually declare the token, base always included. A theme absent
    // here inherits the base value — the cascade the sheet performs, stated as data. A token
    // present under the base alone is theme-invariant by design (space, radius, font, motion,
    // z-index): declared once and inherited. Saying so is what stops an editor from offering a
    // per-theme control that would have no effect.
    values: Object.fromEntries(
      themes
        .map((theme) => [theme.name, sources.get(theme.name).get(name)?.value])
        .filter(([, value]) => value !== undefined),
    ),
    themeable: overlays.some((theme) => sources.get(theme.name).has(name)),
  })),
  // The floor for the `nonTextPairs` section below — flat across themes, unlike the per-theme
  // text floor above. Named at the top level so the two sections cannot be read as sharing a bar.
  nonTextMinimumContrast: UI_COMPONENT,
  // The second bar a text pairing is held to, keyed by the `reading` each pairing declares.
  apca: APCA,
  textPairs: pairs.textPairs,
  // Both sections, because a consumer that can only see the text pairings would read the
  // absence of a boundary pairing as "no requirement" rather than "held elsewhere".
  nonTextPairs: pairs.nonTextPairs,
};

writeFileSync(
  join(packageRoot, "src", "tokens.manifest.json"),
  `${JSON.stringify(manifest, null, 2)}\n`,
);
console.log(
  `wrote src/tokens.manifest.json (${manifest.tokens.length} tokens, ` +
    `${manifest.themes.length} themes, ${manifest.textPairs.length} text pairs, ` +
    `${manifest.nonTextPairs.length} non-text pairs)`,
);
