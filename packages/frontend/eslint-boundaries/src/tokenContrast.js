import fs from "node:fs";
import { createRequire } from "node:module";
import path from "node:path";

import { APCA_VERSION, apcaContrast, contrastRatio } from "@terpjs/contract/contrast";
import postcss from "postcss";

import { BOOTSTRAP_SHEETS, PALETTE_SELECTOR, UNPINNED, isBootstrapFile, unescapeCss } from "./bootstrapSheets.js";
import { hexOf, readColour } from "./colors.js";

/**
 * `terp/token-contrast` (ADR 0239): the palettes an app shows keep the framework's pairings
 * legible.
 *
 * The framework measures its own palettes (`tokens.contrast.test.js`): every pairing a component
 * paints, an ink on a surface, held to the WCAG ratio and, for text, to the APCA Lc its reading
 * asks for, in every palette. An app changes those colours in its two token sheets, the
 * organisation's `house-style.css` and its own `theme.css`, and nothing measured the result:
 * a brand colour set for a dark palette could leave the primary button's white label at 2.5:1.
 * This rule resolves the three sheets the bootstrap imports, in the order it imports them, the
 * way a browser's cascade does, for every state a viewer can see (each palette chosen by name,
 * and the one that follows a light or a dark system when none is chosen), and measures every
 * pairing the token manifest declares wherever one of its two colours comes from an app's sheet.
 *
 * A pairing below its floor is refused on the import of the sheet that set the colour, with the
 * sheet's line, both colours, the measured contrast, the floor and the palettes. So is a colour
 * that cannot be measured, because a contrast nobody measured is not one that passed. The escape
 * is the catalog's marker on that import, counted and decided by a person.
 */

export const TOKENS_SHEET = "@terpjs/contract/tokens.css";
export const TOKENS_MANIFEST = "@terpjs/contract/tokens.manifest.json";

const SCHEME = /^\(\s*prefers-color-scheme\s*:\s*(light|dark)\s*\)$/i;
const VAR = /^var\(\s*(--[A-Za-z0-9_-]+)\s*(?:,\s*([\s\S]*))?\)$/i;

/** How far a value may refer through other tokens before this check stops resolving it. */
const MAX_REFERENCES = 8;

/**
 * The selector parts a token sheet declares on, with each one's specificity (classes × 10), in
 * the grammar terp/no-style-imports admits: any other part is refused there, with its line.
 */
function selectorPart(selector) {
  const text = selector.trim();
  if (text === ":root") return { kind: "root", specificity: 10 };
  if (text === UNPINNED) return { kind: "unpinned", specificity: 20 };
  if (!PALETTE_SELECTOR.test(text)) return null;
  const name = text.slice(text.indexOf("=") + 1, -1).replace(/^['"]|['"]$/g, "");
  return { kind: "palette", name, specificity: text.startsWith(":root") ? 20 : 10 };
}

/**
 * Every custom property a sheet declares, with where it applies: the selector parts it is
 * declared on, the colour scheme a `prefers-color-scheme` group restricts it to, and whether any
 * other group (`@supports`, another media query) makes it apply only sometimes.
 */
export function declarationsOf(text, sheet) {
  const found = [];
  const walk = (container, scheme, sometimes) => {
    for (const node of container.nodes ?? []) {
      if (node.type === "atrule") {
        const name = node.name.toLowerCase();
        if (!node.nodes || (name !== "media" && name !== "supports")) continue;
        const wanted = name === "media" ? SCHEME.exec(node.params.trim())?.[1]?.toLowerCase() : undefined;
        if (wanted) walk(node, scheme === null || scheme === wanted ? wanted : "never", sometimes);
        else walk(node, scheme, true);
        continue;
      }
      if (node.type !== "rule") continue;
      const parts = node.selectors.map(selectorPart).filter(Boolean);
      if (parts.length === 0) continue;
      for (const declaration of node.nodes ?? []) {
        if (declaration.type !== "decl" || !declaration.prop.startsWith("--")) continue;
        found.push({
          sheet,
          line: declaration.source.start.line,
          token: unescapeCss(declaration.prop),
          value: declaration.value.replace(/\/\*[\s\S]*?\*\//g, " ").trim(),
          parts,
          scheme,
          sometimes,
        });
      }
    }
  };
  walk(postcss.parse(text), null, false);
  return found;
}

/**
 * Every state a viewer can see, with the floor its palette promises: each palette by name, in a
 * light and a dark system (a group may restrict a token to either), and none chosen, when the
 * palette follows the system. A palette's earlier name is a state of its own: an app's
 * index.html written before a rename still says `data-theme="midnight"`, which the pre-paint
 * script leaves standing, and a selector matches the attribute's exact value, never the palette
 * it stands for.
 */
export function statesOf(manifest) {
  const floorOf = (name) => manifest.themes.find((theme) => theme.name === name)?.minimumContrast ?? 4.5;
  const states = [];
  for (const theme of manifest.themes) {
    for (const attribute of [theme.name, ...(theme.aliases ?? [])]) {
      for (const scheme of ["light", "dark"]) {
        states.push({ attribute, palette: theme.name, scheme, floor: floorOf(theme.name) });
      }
    }
  }
  states.push({ attribute: null, palette: manifest.base, scheme: "light", floor: floorOf(manifest.base) });
  states.push({ attribute: null, palette: manifest.systemDark, scheme: "dark", floor: floorOf(manifest.systemDark) });
  return states;
}

/**
 * The cascade, as a browser runs it over the three unlayered sheets: in one state, the
 * declarations of *token* that can win. The one that certainly applies and outranks the rest
 * (specificity, then the later in the order the bootstrap imports) is a candidate; so is each
 * declaration that only sometimes applies and would outrank it, because whenever it applies it
 * is the one painted. `unset` says the token may have no declaration at all.
 */
function contenders(token, state, index) {
  const rank = (declaration) => {
    if (declaration.scheme === "never" || (declaration.scheme && declaration.scheme !== state.scheme)) return null;
    let best = null;
    for (const part of declaration.parts) {
      const applies = part.kind === "root"
        || (part.kind === "unpinned" && state.attribute === null)
        || (part.kind === "palette" && part.name === state.attribute);
      if (applies && (best === null || part.specificity > best)) best = part.specificity;
    }
    return best;
  };
  const ranked = (index.get(token) ?? [])
    .map((declaration) => ({ declaration, specificity: rank(declaration) }))
    .filter(({ specificity }) => specificity !== null);
  const outranks = (a, b) =>
    a.specificity > b.specificity || (a.specificity === b.specificity && a.declaration.order > b.declaration.order);
  let winner = null;
  for (const entry of ranked) {
    if (!entry.declaration.sometimes && (winner === null || outranks(entry, winner))) winner = entry;
  }
  const declarations = winner ? [winner.declaration] : [];
  for (const entry of ranked) {
    if (entry.declaration.sometimes && (winner === null || outranks(entry, winner))) declarations.push(entry.declaration);
  }
  return { declarations, unset: winner === null };
}

/**
 * The colours a value can paint in one state, following `var()` through the same cascade. Each
 * carries `via`, the declarations it was read through after the value's own, nearest last, so a
 * colour can be traced to the declaration that set it.
 */
function colours(text, state, context, seen) {
  const reference = VAR.exec(text);
  if (!reference) return [{ ...readColour(text), via: [] }];
  const [, name, fallback] = reference;
  if (seen.has(name)) {
    return [{ problem: `it refers back to itself through ${name}`, via: [] }];
  }
  if (seen.size > MAX_REFERENCES) {
    return [{ problem: `its chain of token references exceeds ${MAX_REFERENCES}`, via: [] }];
  }
  const { declarations, unset } = contenders(name, state, context.index);
  const found = declarations.flatMap((declaration) =>
    colours(declaration.value, state, context, new Set([...seen, name]))
      .map((colour) => ({ ...colour, via: [declaration, ...colour.via] })),
  );
  if (unset) {
    if (fallback === undefined) found.push({ problem: `${name} is not declared`, via: [] });
    else found.push(...colours(fallback.trim(), state, context, seen));
  }
  return found;
}

/** What a paired token paints in one state: each contending declaration with each colour it can be. */
function sides(token, state, context) {
  const { declarations } = contenders(token, state, context.index);
  return declarations.flatMap((declaration) =>
    colours(declaration.value, state, context, new Set([token])).map((colour) => ({ declaration, ...colour })),
  );
}

/** The sheets' declarations indexed by token, in the order the bootstrap imports the sheets. */
function contextOf(sheets) {
  const all = sheets
    .flatMap(({ name, text }, sheetIndex) =>
      declarationsOf(text, name).map((declaration) => ({ ...declaration, sheetIndex })))
    .map((declaration, order) => ({ ...declaration, order }));
  const index = new Map();
  for (const declaration of all) {
    if (!index.has(declaration.token)) index.set(declaration.token, []);
    index.get(declaration.token).push(declaration);
  }
  return { index };
}

/**
 * In every state, the colours each of *tokens* can paint, as `#rrggbb` or the reason it cannot
 * be measured: the cascade this rule runs, which tokenContrast.test.js holds to Chromium's.
 */
export function paintedColours({ sheets, manifest, tokens }) {
  const context = contextOf(sheets);
  return statesOf(manifest).map((state) => ({
    state,
    colours: Object.fromEntries(
      tokens.map((token) => [token, sides(token, state, context).map((side) => (side.rgb ? hexOf(side.rgb) : side.problem))]),
    ),
  }));
}

/**
 * The app's declaration a side's colour is reported on, or none when every declaration it was
 * read through is the framework's. A paired token's own declaration is not enough: the house
 * style may alias the token to one of its own that theme.css then overrides, and the framework
 * may alias a paired token to one an app overrides. Of the app's declarations on the way, the
 * later sheet's is taken, since theme.css is where the app departs from its house style, and
 * within one sheet the one nearest the colour, which is the one that set it.
 */
function sourceOf(side) {
  let source;
  for (const declaration of [side.declaration, ...side.via]) {
    if (declaration.sheet !== "tokens.css" && (source === undefined || declaration.sheetIndex >= source.sheetIndex)) {
      source = declaration;
    }
  }
  return source;
}

/** What a side paints, for a message: the token, its colour, and the tokens it was read through. */
function painted(side, token) {
  const set = [side.declaration, ...side.via].at(-1);
  const through = side.via.length > 0 ? ` through ${side.via.map((declaration) => declaration.token).join(", ")}` : "";
  return `${token} ${side.rgb ? hexOf(side.rgb) : set.value}${through}`;
}

/** A measured figure, cut (never rounded) to two places, so a shortfall never reads as the floor. */
const cut = (value) => (Math.floor(value * 100) / 100).toFixed(2);

function stateName({ attribute, palette }, schemes) {
  const system = schemes.size === 2 ? "" : ` on a ${[...schemes][0]} system`;
  if (attribute === null) {
    return schemes.size === 2 ? "the palette that follows the system"
      : `the palette that follows a ${[...schemes][0]} system`;
  }
  const earlier = attribute === palette ? "" : ` (${palette}'s earlier name)`;
  return `the ${attribute} palette${earlier}${system}`;
}

/**
 * The states a pairing falls short in, as words. A palette's earlier name is left out when the
 * palette itself is named, since it shows the same colours unless a sheet names it alone.
 */
function statesText(states) {
  const byAttribute = new Map();
  for (const state of states) {
    if (!byAttribute.has(state.attribute)) byAttribute.set(state.attribute, { state, schemes: new Set() });
    byAttribute.get(state.attribute).schemes.add(state.scheme);
  }
  const names = [...byAttribute.values()]
    .filter(({ state }) => state.attribute === null || state.attribute === state.palette || !byAttribute.has(state.palette))
    .map(({ state, schemes }) => stateName(state, schemes));
  return names.length === 1 ? names[0] : `${names.slice(0, -1).join(", ")} and ${names.at(-1)}`;
}

const APP_REMEDY =
  "Choose colours that reach the floor in every palette the app shows. A colour under :root is " +
  "shown in every palette chosen by name, the high-contrast one included, and on a light system " +
  "before any is chosen; a colour meant for some palettes goes under their selector, " +
  "[data-theme='<palette>'], beside the token it is painted with when that one must move as " +
  "well, and the palette shown before any is chosen takes its own under :root:not([data-theme]) " +
  "inside @media (prefers-color-scheme: light) or (prefers-color-scheme: dark). Every " +
  "pairing and its floors are published in @terpjs/contract/tokens.manifest.json (textPairs, " +
  "nonTextPairs); terp guide theming has the recipe";
const TOOL_REMEDY =
  "house-style.css is written by the organisation's styling tool and overwritten each time the " +
  "style is applied: fix the house style in that tool and apply it again, and never edit this " +
  "file. To depart from the house style in this app, declare the token in theme.css";
const READABLE =
  "Write it as an opaque colour this check reads: #rrggbb, or rgb(), hsl(), oklch() or oklab() " +
  "with a number in each channel, inside sRGB; a CSS named colour; or var() of a token that " +
  "holds one";

const UNREAD_MANIFEST =
  "The token manifest @terpjs/contract publishes (tokens.manifest.json) cannot be read from this " +
  "app's install, so the colours its token sheets set go unmeasured against the pairings the " +
  "components paint. Install @terpjs/contract at the release of @terpjs/eslint-boundaries, as " +
  "every Terp release ships them.";

/** At most this many pairings are spelled out in one message; the rest are counted. */
const LISTED = 4;

/**
 * Measure the sheets the bootstrap imports, in that order (`tokens.css` first), against the
 * manifest's pairings, and say what is wrong as one message per declaration in an app's sheet.
 * Each finding names the sheet whose import it is reported on.
 */
export function measureSheets({ sheets, manifest }) {
  if (manifest.apca?.version !== APCA_VERSION) {
    return [{
      sheet: "tokens.css",
      message:
        `@terpjs/contract's token manifest names APCA ${manifest.apca?.version} and this check ` +
        `measures APCA ${APCA_VERSION}, so its floors cannot be held. Install @terpjs/contract and ` +
        "@terpjs/eslint-boundaries at the same version, as every Terp release ships them",
    }];
  }
  const context = contextOf(sheets);
  const pairings = [
    ...manifest.textPairs.map((pair) => ({ ...pair, minimumLc: manifest.apca.minimumLc[pair.reading] })),
    ...manifest.nonTextPairs.map((pair) => ({ ...pair, nonText: true })),
  ];
  // One note per declaration and kind (`short` or `unread`), each holding its pairings. A pairing
  // is listed once per text, which names both colours, the figures and the floor, so the states
  // it holds in are the ones where all of those are the same: the high-contrast palette's 7:1 is
  // never folded into another palette's 4.5:1. The tail follows the states: why it went unread.
  const notes = new Map();
  const note = (declaration, kind, text, state, tail = "") => {
    const id = `${kind}:${declaration.sheet}:${declaration.line}:${declaration.token}`;
    if (!notes.has(id)) notes.set(id, { declaration, kind, entries: new Map() });
    const entries = notes.get(id).entries;
    if (!entries.has(`${text}${tail}`)) entries.set(`${text}${tail}`, { text, tail, states: [] });
    entries.get(`${text}${tail}`).states.push(state);
  };

  for (const state of statesOf(manifest)) {
    for (const pair of pairings) {
      for (const fg of sides(pair.fg, state, context)) {
        for (const bg of sides(pair.bg, state, context)) {
          const sources = [sourceOf(fg), sourceOf(bg)];
          if (!sources[0] && !sources[1]) continue;
          const where = `${pair.id} (${pair.label}: ${painted(fg, pair.fg)} on ${painted(bg, pair.bg)})`;
          [fg, bg].forEach((side, index) => {
            if (side.problem && sources[index]) note(sources[index], "unread", where, state, `, where ${side.problem}`);
          });
          if (fg.problem || bg.problem) continue;
          const floor = pair.nonText ? manifest.nonTextMinimumContrast : state.floor;
          const ratio = contrastRatio(fg.rgb, bg.rgb);
          const lc = pair.nonText ? null : Math.abs(apcaContrast(fg.rgb, bg.rgb));
          const short = [];
          if (ratio < floor) short.push(`${cut(ratio)}:1, under the ${floor}:1 it must reach`);
          if (lc !== null && lc < pair.minimumLc) {
            short.push(`Lc ${cut(lc)}, under the Lc ${pair.minimumLc} its reading as ${pair.reading} text asks for`);
          }
          if (short.length === 0) continue;
          const text = `${where} at ${short.join(", and at ")}`;
          for (const source of sources) {
            if (source) note(source, "short", text, state);
          }
        }
      }
    }
  }

  return [...notes.values()].map(({ declaration, kind, entries }) => {
    const listed = [...entries.values()];
    const shown = listed.slice(0, LISTED).map(({ text, tail, states }) => `${text} in ${statesText(states)}${tail}`);
    const more = listed.length > LISTED ? `; and ${listed.length - LISTED} more` : "";
    const lead = `${declaration.sheet}:${declaration.line}: ${declaration.token}: ${declaration.value}`;
    const body = kind === "unread"
      ? `${lead} is a colour this check cannot measure, so the pairings it is painted in go unmeasured: ${shown.join("; ")}${more}. ${READABLE}`
      : `${lead} leaves pairings under the contrast they must reach: ${shown.join("; ")}${more}`;
    const remedy = declaration.sheet === "house-style.css" ? TOOL_REMEDY : APP_REMEDY;
    return { sheet: declaration.sheet, message: `${body}. ${remedy}.` };
  });
}

/** The import declarations of the token pipeline in *program*, in the order the bootstrap makes them. */
function pipelineImports(program) {
  return program.body.filter(
    (node) => node.type === "ImportDeclaration"
      && (node.source.value === TOKENS_SHEET || BOOTSTRAP_SHEETS.includes(node.source.value)),
  );
}

export const tokenContrast = {
  meta: { type: "problem", schema: [], messages: { pairing: "{{detail}}" } },
  create(context) {
    return {
      Program(program) {
        if (!isBootstrapFile(context.physicalFilename, context.cwd)) return;
        const imports = pipelineImports(program);
        if (imports.length === 0) return;
        // The framework's own sheet and manifest, from the app's install, as the bundler finds
        // them. The components paint the manifest's pairings whether or not the bootstrap imports
        // the framework's sheet, with whatever the app's sheets declare, so a bootstrap that
        // leaves it out is measured on the sheets it does import.
        const require = createRequire(context.physicalFilename);
        const resolved = (specifier) => {
          try {
            return require.resolve(specifier);
          } catch {
            return null;
          }
        };
        const tokensFile = resolved(TOKENS_SHEET);
        // An import of the framework's sheet that does not resolve is the bundler's to refuse.
        if (tokensFile === null && imports.some((node) => node.source.value === TOKENS_SHEET)) return;
        let manifest = null;
        try {
          const manifestFile = resolved(TOKENS_MANIFEST);
          if (manifestFile !== null) manifest = JSON.parse(fs.readFileSync(manifestFile, "utf8"));
        } catch {
          manifest = null;
        }
        if (manifest === null) {
          // Nothing else would say that the app's colours went unmeasured.
          context.report({ node: imports[0], messageId: "pairing", data: { detail: UNREAD_MANIFEST } });
          return;
        }
        const sheets = [];
        const importOf = new Map();
        for (const node of imports) {
          const file = node.source.value === TOKENS_SHEET
            ? tokensFile
            : path.resolve(path.dirname(context.physicalFilename), node.source.value);
          const name = node.source.value === TOKENS_SHEET ? "tokens.css" : path.basename(file);
          try {
            sheets.push({ name, text: fs.readFileSync(file, "utf8") });
          } catch {
            continue;
          }
          importOf.set(name, node);
        }
        let findings;
        try {
          findings = measureSheets({ sheets, manifest });
        } catch (error) {
          // A sheet that does not parse is terp/no-style-imports' finding, with its line.
          if (error?.name === "CssSyntaxError") return;
          throw error;
        }
        for (const { sheet, message } of findings) {
          // A skew in the APCA build is the framework sheet's finding, and a bootstrap that leaves
          // that sheet out hears it on its first import.
          context.report({ node: importOf.get(sheet) ?? imports[0], messageId: "pairing", data: { detail: message } });
        }
      },
    };
  },
};
