/**
 * terp/token-contrast (ADR 0239): the cascade it runs is the browser's, the measures are the
 * framework's, and each finding says where the colour is set, what it falls short of and where.
 *
 * The cascade is held to Chromium. The sheets in CASCADE below were loaded in the headless shell
 * Playwright 1.65.1 ships (Chromium build 1255), in each state a viewer can reach (data-theme set
 * to each palette and earlier name, or removed, under a light and a dark prefers-color-scheme),
 * and every token was read back as the pixel it paints. Each expected value below is that pixel;
 * where a token has two candidates (a declaration inside @supports), Chromium's is one of them.
 * The framework sheet there is a small one in the shape of @terpjs/contract's tokens.css rather
 * than the file itself, so a palette retuned there does not move this table, and a test below
 * holds the real file to that shape.
 */

import fs from "node:fs";
import { createRequire } from "node:module";
import os from "node:os";
import path from "node:path";

import { ESLint } from "eslint";
import { afterAll, describe, expect, it } from "vitest";

import terpBoundaries from "./index.js";
import { declarationsOf, measureSheets, paintedColours, statesOf } from "./tokenContrast.js";

const require = createRequire(import.meta.url);
const REAL_SHEET = fs.readFileSync(require.resolve("@terpjs/contract/tokens.css"), "utf8");
const REAL_MANIFEST = JSON.parse(fs.readFileSync(require.resolve("@terpjs/contract/tokens.manifest.json"), "utf8"));

/** The framework's sheet in miniature: the selectors tokens.css uses, and nothing else. */
const CASCADE_FRAMEWORK = `
:root { --brand: #2563eb; --label: #ffffff; --ink: #1f2328; --canvas: #f6f8fa; --neutral: #ffffff;
  --info: #0550ae; --success: #137538; --warning: #a74d08; --focus: #0969da; }
[data-theme='twilight'] { --brand: #6d3fc8; --ink: #faf8fc; --canvas: #241f33; --success: #a1ecc7; }
[data-theme='evening'],
[data-theme='dark'] { --brand: #1d4ed8; --ink: #e6ecf2; --canvas: #1c2128; --neutral: #22272e;
  --success: #79e7a1; --warning: #fccb4b; }
[data-theme='night'],
[data-theme='midnight'] { --brand: #0b4ea8; --ink: #e6ecf2; --canvas: #010409; --neutral: #0d1117;
  --info: #a5d6ff; --success: #a1dda9; --warning: #e8cb8d; }
[data-theme='contrast'] { --brand: #0842a0; --ink: #000000; --success: #0a5c2b; }
@media (prefers-color-scheme: dark) {
  :root:not([data-theme]) { --brand: #0b4ea8; --ink: #e6ecf2; --canvas: #010409; --neutral: #0d1117;
    --info: #a5d6ff; --success: #a1dda9; --warning: #e8cb8d; }
}`;
const CASCADE_HOUSE = `
:root { --neutral: #fefefe; }
[data-theme='midday'] { --brand: #1d4ed8; }
[data-theme='evening'], [data-theme='dark'] { --brand: #1e40af; --label: #f8fafc; }
@media (prefers-color-scheme: dark) { :root:not([data-theme]) { --ink: #f1f5f9; } }
:root[data-theme='contrast'] { --focus: #000080; }`;
const CASCADE_THEME = `
:root { --brand: #2a52be; --canvas: var(--neutral); --muted: var(--nope, rgb(70 80 90)); }
:root[data-theme='night'] { --brand: hsl(220 70% 35%); }
[data-theme='twilight'] { --brand: #3b2a8f; }
[data-theme="midnight"] { --warning: #b45309; }
@media (prefers-color-scheme: dark) { :root { --info: #0b5cad; } }
@supports (color: oklch(0 0 0)) { :root { --success: oklch(45% 0.12 150); } }
[data-theme='contrast'] { --focus: #b00020; }
[data-theme='twilight'] { --focus: rgb(29/*a*/78/*b*/216); }
@media (prefers-color-scheme: dark) { @media (prefers-color-scheme: light) { :root { --focus: #00ff00; } } }`;
const CASCADE_TOKENS = ["--brand", "--label", "--ink", "--canvas", "--muted", "--info", "--success", "--warning", "--focus"];

/** What Chromium painted, per state (data-theme, prefers-color-scheme), in CASCADE_TOKENS order. */
const CHROMIUM = {
  "midday light": ["#2a52be", "#ffffff", "#1f2328", "#fefefe", "#46505a", "#0550ae", ["#137538", "#09672e"], "#a74d08", "#0969da"],
  "midday dark": ["#2a52be", "#ffffff", "#1f2328", "#fefefe", "#46505a", "#0b5cad", ["#137538", "#09672e"], "#a74d08", "#0969da"],
  "light light": ["#2a52be", "#ffffff", "#1f2328", "#fefefe", "#46505a", "#0550ae", ["#137538", "#09672e"], "#a74d08", "#0969da"],
  "light dark": ["#2a52be", "#ffffff", "#1f2328", "#fefefe", "#46505a", "#0b5cad", ["#137538", "#09672e"], "#a74d08", "#0969da"],
  "twilight light": ["#3b2a8f", "#ffffff", "#faf8fc", "#fefefe", "#46505a", "#0550ae", ["#a1ecc7", "#09672e"], "#a74d08", "#1d4ed8"],
  "twilight dark": ["#3b2a8f", "#ffffff", "#faf8fc", "#fefefe", "#46505a", "#0b5cad", ["#a1ecc7", "#09672e"], "#a74d08", "#1d4ed8"],
  "evening light": ["#2a52be", "#f8fafc", "#e6ecf2", "#fefefe", "#46505a", "#0550ae", ["#79e7a1", "#09672e"], "#fccb4b", "#0969da"],
  "evening dark": ["#2a52be", "#f8fafc", "#e6ecf2", "#fefefe", "#46505a", "#0b5cad", ["#79e7a1", "#09672e"], "#fccb4b", "#0969da"],
  "dark light": ["#2a52be", "#f8fafc", "#e6ecf2", "#fefefe", "#46505a", "#0550ae", ["#79e7a1", "#09672e"], "#fccb4b", "#0969da"],
  "dark dark": ["#2a52be", "#f8fafc", "#e6ecf2", "#fefefe", "#46505a", "#0b5cad", ["#79e7a1", "#09672e"], "#fccb4b", "#0969da"],
  "night light": ["#1b4498", "#ffffff", "#e6ecf2", "#fefefe", "#46505a", "#a5d6ff", ["#a1dda9", "#09672e"], "#e8cb8d", "#0969da"],
  "night dark": ["#1b4498", "#ffffff", "#e6ecf2", "#fefefe", "#46505a", "#0b5cad", ["#a1dda9", "#09672e"], "#e8cb8d", "#0969da"],
  "midnight light": ["#2a52be", "#ffffff", "#e6ecf2", "#fefefe", "#46505a", "#a5d6ff", ["#a1dda9", "#09672e"], "#b45309", "#0969da"],
  "midnight dark": ["#2a52be", "#ffffff", "#e6ecf2", "#fefefe", "#46505a", "#0b5cad", ["#a1dda9", "#09672e"], "#b45309", "#0969da"],
  "contrast light": ["#2a52be", "#ffffff", "#000000", "#fefefe", "#46505a", "#0550ae", ["#0a5c2b", "#09672e"], "#a74d08", "#000080"],
  "contrast dark": ["#2a52be", "#ffffff", "#000000", "#fefefe", "#46505a", "#0b5cad", ["#0a5c2b", "#09672e"], "#a74d08", "#000080"],
  "(none) light": ["#2a52be", "#ffffff", "#1f2328", "#fefefe", "#46505a", "#0550ae", ["#137538", "#09672e"], "#a74d08", "#0969da"],
  "(none) dark": ["#0b4ea8", "#ffffff", "#f1f5f9", "#010409", "#46505a", "#a5d6ff", "#a1dda9", "#e8cb8d", "#0969da"],
};

describe("the cascade is the browser's", () => {
  it("paints what Chromium painted, in every state a viewer can reach", () => {
    const painted = paintedColours({
      sheets: [
        { name: "tokens.css", text: CASCADE_FRAMEWORK },
        { name: "house-style.css", text: CASCADE_HOUSE },
        { name: "theme.css", text: CASCADE_THEME },
      ],
      manifest: REAL_MANIFEST,
      tokens: CASCADE_TOKENS,
    });
    const byState = Object.fromEntries(
      painted.map(({ state, colours }) => [
        `${state.attribute ?? "(none)"} ${state.scheme}`,
        CASCADE_TOKENS.map((token) => (colours[token].length === 1 ? colours[token][0] : colours[token])),
      ]),
    );
    expect(byState).toEqual(CHROMIUM);
  });

  it("is checked against a framework sheet in the shape tokens.css really has", () => {
    // The miniature above stands for the real file only while the real file uses the same
    // selectors: a palette's selector at one class's weight, alone or beside its earlier name,
    // :root, and :root:not([data-theme]) inside the dark scheme's group, with no other group.
    const names = new Set(REAL_MANIFEST.themes.flatMap((theme) => [theme.name, ...(theme.aliases ?? [])]));
    const shape = (text) => new Set(
      declarationsOf(text, "tokens.css").flatMap((declaration) =>
        declaration.parts.map((part) => {
          expect(declaration.sometimes, `${declaration.token} sits in a conditional group`).toBe(false);
          if (part.kind === "palette") expect(names, part.name).toContain(part.name);
          return `${part.kind}:${part.specificity}:${declaration.scheme}`;
        }),
      ),
    );
    expect(shape(REAL_SHEET)).toEqual(new Set(["root:10:null", "palette:10:null", "unpinned:20:dark"]));
    expect(shape(CASCADE_FRAMEWORK)).toEqual(shape(REAL_SHEET));
  });

  it("knows each palette by its earlier names too, and the two the system chooses", () => {
    const states = statesOf(REAL_MANIFEST).map(({ attribute, palette, scheme, floor }) => `${attribute ?? "(none)"} ${scheme} ${palette} ${floor}`);
    expect(states).toEqual(expect.arrayContaining([
      "midnight dark night 4.5",
      "dark light evening 4.5",
      "contrast light contrast 7",
      "(none) light midday 4.5",
      "(none) dark night 4.5",
    ]));
    expect(states).toHaveLength(Object.keys(CHROMIUM).length);
  });
});

// The measures, on a framework of three palettes and three pairings, so each message is exact.
const MANIFEST = {
  base: "midday",
  systemDark: "night",
  themes: [
    { name: "midday", aliases: ["light"], minimumContrast: 4.5 },
    { name: "night", aliases: ["midnight"], minimumContrast: 4.5 },
    { name: "contrast", aliases: [], minimumContrast: 7 },
  ],
  nonTextMinimumContrast: 3,
  apca: { version: "0.0.98G-4g", minimumLc: { body: 90, secondary: 75, incidental: 60 } },
  textPairs: [
    { id: "button-label", fg: "--label", bg: "--brand", reading: "secondary", label: "button label" },
    { id: "body-on-canvas", fg: "--ink", bg: "--canvas", reading: "body", label: "body text on the canvas" },
  ],
  nonTextPairs: [{ id: "focus-ring", fg: "--ring", bg: "--canvas", label: "the focus ring on the canvas" }],
};
const FRAMEWORK = `
:root { --brand: #1d4ed8; --label: #ffffff; --ink: #1f2328; --canvas: #ffffff; --ring: #0969da; }
[data-theme='night'],
[data-theme='midnight'] { --brand: #0b4ea8; --ink: #e6ecf2; --canvas: #010409; --ring: #4493f8; }
[data-theme='contrast'] { --brand: #0842a0; --ink: #000000; }
@media (prefers-color-scheme: dark) {
  :root:not([data-theme]) { --brand: #0b4ea8; --ink: #e6ecf2; --canvas: #010409; --ring: #4493f8; }
}`;

function measure({ house = "", theme = "", framework = FRAMEWORK, manifest = MANIFEST }) {
  return measureSheets({
    sheets: [
      { name: "tokens.css", text: framework },
      { name: "house-style.css", text: house },
      { name: "theme.css", text: theme },
    ],
    manifest,
  });
}

/** The one finding *theme* gives, without its remedy (each remedy is held once, below). */
function finding(theme) {
  const findings = measure({ theme });
  expect(findings, JSON.stringify(findings)).toHaveLength(1);
  const [{ sheet, message }] = findings;
  expect(sheet).toBe("theme.css");
  return message.slice(0, message.indexOf(". Choose colours"));
}

const BUTTON = "button-label (button label: --label #ffffff on --brand";
const SHORT = "at 2.54:1, under the 4.5:1 it must reach, and at Lc 54.67, under the Lc 75 its reading as secondary text asks for";

describe("measureSheets", () => {
  it("leaves the framework's own palettes to the framework's tests", () => {
    expect(measure({})).toEqual([]);
    // Even a pairing the framework's sheet alone leaves short is not this rule's to report.
    expect(measure({ framework: FRAMEWORK.replace("--brand: #0b4ea8; --ink: #e6ecf2; --canvas: #010409; --ring: #4493f8; }\n[", "--brand: #93c5fd; --ink: #e6ecf2; --canvas: #010409; --ring: #4493f8; }\n[") })).toEqual([]);
  });

  it("names the line, the pairing, both colours, the figures, the floors and the palette", () => {
    const findings = measure({ theme: "[data-theme='night'] { --brand: #60a5fa; }" });
    expect(findings).toEqual([{
      sheet: "theme.css",
      message:
        `theme.css:1: --brand: #60a5fa leaves pairings under the contrast they must reach: ${BUTTON} ` +
        `#60a5fa) ${SHORT} in the night palette. Choose colours that reach the floor in every palette the ` +
        "app shows. A colour under :root is shown in every palette chosen by name, the high-contrast " +
        "one included, and on a light system before any is chosen; a colour meant for some palettes " +
        "goes under their selector, [data-theme='<palette>'], beside the token it is painted with when " +
        "that one must move as well, and the palette shown before any is chosen takes its own under " +
        ":root:not([data-theme]) inside @media (prefers-color-scheme: light) or " +
        "(prefers-color-scheme: dark). Every pairing and its floors are published in " +
        "@terpjs/contract/tokens.manifest.json (textPairs, nonTextPairs); terp guide theming has the recipe.",
    }]);
  });

  it("matches the browser's spelling of token declarations and var functions", () => {
    const ordinary = "[data-theme='night'] { --brand: var(--swatch); --swatch: #60a5fa; }";
    const escaped = String.raw`[data-theme='night'] { --br\61nd: VAR(--swatch); --swatch: #60a5fa; }`;
    expect(finding(escaped)).toBe(finding(ordinary));
  });

  it("holds text to its reading's Lc as well as to the ratio, each named only when it falls short", () => {
    expect(finding("[data-theme='midday'] { --ink: #555555; }")).toBe(
      "theme.css:1: --ink: #555555 leaves pairings under the contrast they must reach: body-on-canvas " +
      "(body text on the canvas: --ink #555555 on --canvas #ffffff) at Lc 85.93, under the Lc 90 its " +
      "reading as body text asks for in the midday palette",
    );
    expect(finding("[data-theme='night'] { --brand: #6870c0; }")).toBe(
      `theme.css:1: --brand: #6870c0 leaves pairings under the contrast they must reach: ${BUTTON} ` +
      "#6870c0) at 4.49:1, under the 4.5:1 it must reach in the night palette",
    );
  });

  it("cuts a figure rather than rounding it, so a shortfall never reads as the floor", () => {
    // 4.4993:1 rounds to 4.50 and would read as passing; #93c5fd's Lc 37.475 would read as 37.48.
    expect(finding("[data-theme='night'] { --brand: #6870c0; }")).toContain("at 4.49:1, under the 4.5:1");
    expect(finding("[data-theme='night'] { --brand: #93c5fd; }")).toContain("at 1.80:1, under the 4.5:1 it must reach, and at Lc 37.47,");
  });

  it("holds a pairing that is not text to the non-text floor, and to no Lc", () => {
    expect(finding("[data-theme='night'] { --ring: #1a1a1a; }")).toBe(
      "theme.css:1: --ring: #1a1a1a leaves pairings under the contrast they must reach: focus-ring (the " +
      "focus ring on the canvas: --ring #1a1a1a on --canvas #010409) at 1.17:1, under the 3:1 it must " +
      "reach in the night palette",
    );
  });

  it("holds the high-contrast palette to its own floor, apart from the others", () => {
    // A brand colour under :root reaches every palette chosen by name: #2563eb clears 4.5:1 in
    // midday and night, and not the contrast palette's 7:1.
    expect(finding(":root { --brand: #2563eb; }")).toBe(
      `theme.css:1: --brand: #2563eb leaves pairings under the contrast they must reach: ${BUTTON} ` +
      "#2563eb) at 5.16:1, under the 7:1 it must reach in the contrast palette",
    );
    // Short of both floors, each is named with the palettes it holds in.
    expect(finding(":root { --brand: #60a5fa; }")).toBe(
      `theme.css:1: --brand: #60a5fa leaves pairings under the contrast they must reach: ${BUTTON} ` +
      `#60a5fa) ${SHORT} in the midday palette, the night palette and the palette that follows a light ` +
      `system; ${BUTTON} #60a5fa) at 2.54:1, under the 7:1 it must reach, and at Lc 54.67, under the ` +
      "Lc 75 its reading as secondary text asks for in the contrast palette",
    );
  });

  it("names each state a viewer can reach, an earlier name only when it stands alone", () => {
    const where = (theme) => finding(theme).slice(finding(theme).indexOf(`${SHORT} in `) + SHORT.length + 4);
    expect(where("[data-theme='midnight'] { --brand: #60a5fa; }")).toBe("the midnight palette (night's earlier name)");
    expect(where("[data-theme='night'],\n[data-theme='midnight'] { --brand: #60a5fa; }")).toBe("the night palette");
    expect(where("@media (prefers-color-scheme: dark) { :root:not([data-theme]) { --brand: #60a5fa; } }"))
      .toBe("the palette that follows a dark system");
    expect(where("@media (prefers-color-scheme: dark) { [data-theme='night'] { --brand: #60a5fa; } }"))
      .toBe("the night palette on a dark system");
    // A declaration that only sometimes applies is measured, since whenever it applies it is painted.
    expect(where("@supports (color: oklch(0 0 0)) { [data-theme='night'] { --brand: #60a5fa; } }")).toBe("the night palette");
  });

  it("follows var() to the colour, its fallback included", () => {
    expect(finding("[data-theme='night'] { --brand: var(--deep, #60a5fa); }")).toBe(
      `theme.css:1: --brand: var(--deep, #60a5fa) leaves pairings under the contrast they must reach: ` +
      `${BUTTON} #60a5fa) ${SHORT} in the night palette`,
    );
  });

  it("refuses a colour it cannot measure, with the reason, rather than passing it", () => {
    const unread = (theme, lead, painted, reason) => {
      const findings = measure({ theme });
      expect(findings).toHaveLength(1);
      expect(findings[0].message).toBe(
        `theme.css:1: ${lead} is a colour this check cannot measure, so the pairings it is painted in ` +
        `go unmeasured: ${BUTTON} ${painted}) in the night palette, where ${reason}. Write it as an ` +
        "opaque colour this check reads: #rrggbb, or rgb(), hsl(), oklch() or oklab() with a number in " +
        "each channel, inside sRGB; a CSS named colour; or var() of a token that holds one. Choose " +
        "colours that reach the floor" +
        findings[0].message.slice(findings[0].message.indexOf(" in every palette the app shows.")),
      );
    };
    const mix = "color-mix(in srgb, #0b4ea8, white 40%)";
    unread(`[data-theme='night'] { --brand: ${mix}; }`, `--brand: ${mix}`, mix, "this check does not read color-mix()");
    const hue = "hsl(var(--brand-hue) 70% 40%)";
    unread(
      `[data-theme='night'] { --brand: ${hue}; }`, `--brand: ${hue}`, hue,
      "a channel of hsl() holds var(), which this check does not resolve",
    );
    unread("[data-theme='night'] { --brand: var(--deep); }", "--brand: var(--deep)", "var(--deep)", "--deep is not declared");
    // A loop is reported where it closes.
    unread(
      "[data-theme='night'] { --brand: var(--deep); --deep: var(--brand); }", "--deep: var(--brand)",
      "var(--brand) through --deep", "it refers back to itself through --brand",
    );
  });

  it("says what falls short apart from what it cannot measure, each on the declaration that set it", () => {
    const findings = measure({
      theme: "[data-theme='night'] { --brand: var(--deep); --deep: #60a5fa; }\n" +
        "@supports (color: red) { [data-theme='night'] { --deep: color-mix(in srgb, red, blue); } }",
    });
    expect(findings.map(({ message }) => message.slice(0, message.indexOf(": button-label")))).toEqual([
      "theme.css:1: --deep: #60a5fa leaves pairings under the contrast they must reach",
      "theme.css:2: --deep: color-mix(in srgb, red, blue) is a colour this check cannot measure, so the pairings it is painted in go unmeasured",
    ]);
  });

  it("reports a colour read through var() on the app's declaration that set it", () => {
    const lead = (findings) => findings.map(({ sheet, message }) => `${sheet} | ${message.slice(0, message.indexOf(" in the "))}`);
    // The house style aliases a paired token to its own colour, and theme.css overrides that colour:
    // the failing colour is the app's, so it is reported there, with the app's remedy.
    const overridden = measure({
      house: ":root { --house-blue: #1e40af; --brand: var(--house-blue); }",
      theme: "[data-theme='night'] { --house-blue: #60a5fa; }",
    });
    expect(lead(overridden)).toEqual([
      `theme.css | theme.css:1: --house-blue: #60a5fa leaves pairings under the contrast they must reach: ${BUTTON} #60a5fa through --house-blue) ${SHORT}`,
    ]);
    expect(overridden[0].message).toContain(". Choose colours that reach the floor");
    // Two hops in one sheet: the colour is set by the last token on the way, and the pairing
    // names the tokens it was read through in the order they were followed.
    expect(lead(measure({
      theme: "[data-theme='night'] { --brand: var(--accent); --accent: var(--deep); --deep: #60a5fa; }",
    }))).toEqual([
      `theme.css | theme.css:1: --deep: #60a5fa leaves pairings under the contrast they must reach: ${BUTTON} #60a5fa through --accent, --deep) ${SHORT}`,
    ]);
    // theme.css points a paired token at the house style's colour: the choice is the app's.
    expect(lead(measure({
      house: ":root { --house-pale: #93c5fd; }",
      theme: "[data-theme='night'] { --brand: var(--house-pale); }",
    }))).toEqual([
      "theme.css | theme.css:1: --brand: var(--house-pale) leaves pairings under the contrast they must reach: " +
        `${BUTTON} #93c5fd through --house-pale) at 1.80:1, under the 4.5:1 it must reach, and at Lc 37.47, under the Lc 75 its reading as secondary text asks for`,
    ]);
    // The framework aliases a paired token to another, which the app sets: both declarations of the
    // pairing are the framework's, and the colour is still the app's.
    const aliased = FRAMEWORK.replace(":root { --brand: #1d4ed8;", ":root { --brand: var(--brand-base); --brand-base: #1e40af;");
    expect(lead(measure({ framework: aliased, theme: ":root { --brand-base: #60a5fa; }" }))).toEqual([
      `theme.css | theme.css:1: --brand-base: #60a5fa leaves pairings under the contrast they must reach: ${BUTTON} #60a5fa through --brand-base) ${SHORT}`,
    ]);
  });

  it("spells out a few pairings and counts the rest", () => {
    const message = finding(":root { --canvas: #777777; }");
    expect(message.match(/; /g)).toHaveLength(4);
    expect(message.endsWith("in the night palette; and 1 more")).toBe(true);
  });

  it("sends the house style's finding to the tool that writes it", () => {
    const findings = measure({ house: "[data-theme='night'] { --brand: #93c5fd; }" });
    expect(findings).toHaveLength(1);
    expect(findings[0].sheet).toBe("house-style.css");
    expect(findings[0].message).toMatch(/^house-style\.css:1: --brand: #93c5fd leaves pairings under/);
    expect(findings[0].message.endsWith(
      "in the night palette. house-style.css is written by the organisation's styling tool and " +
      "overwritten each time the style is applied: fix the house style in that tool and apply it again, " +
      "and never edit this file. To depart from the house style in this app, declare the token in theme.css.",
    )).toBe(true);
  });

  it("refuses to measure against floors set for another APCA build", () => {
    const manifest = { ...MANIFEST, apca: { ...MANIFEST.apca, version: "0.1.9" } };
    expect(measure({ theme: "[data-theme='night'] { --brand: #60a5fa; }", manifest })).toEqual([{
      sheet: "tokens.css",
      message:
        "@terpjs/contract's token manifest names APCA 0.1.9 and this check measures APCA 0.0.98G-4g, so " +
        "its floors cannot be held. Install @terpjs/contract and @terpjs/eslint-boundaries at the same " +
        "version, as every Terp release ships them",
    }]);
  });
});

describe("the examples an agent copies", () => {
  // compliant-03 holds the examples the template's theme.css shows and compliant-04 the colour
  // examples terp guide theming shows, each tied to its source by a test beside that source. A
  // generated app opens on "system", which sets no data-theme on <html>: an example that only
  // names palettes paints nothing there, and the lint, which measures the framework's colours
  // in those states, stays quiet about it.
  const sheetsOf = (name) => ["tokens.css", "house-style.css", "theme.css"].map((sheet) => ({
    name: sheet,
    text: sheet === "tokens.css"
      ? REAL_SHEET
      : fs.readFileSync(new URL(`../corpus/frontend/token-contrast/${name}/src/${sheet}`, import.meta.url), "utf8"),
  }));
  const opening = (name, tokens) => Object.fromEntries(
    paintedColours({ sheets: sheetsOf(name), manifest: REAL_MANIFEST, tokens })
      .filter(({ state }) => state.attribute === null)
      .map(({ state, colours }) => [state.scheme, tokens.map((token) => colours[token])]),
  );

  it("paint their own colours where an app opens, before anyone picks a palette", () => {
    expect(opening("compliant-03", ["--color-brand-primary"])).toEqual({
      light: [["#1e40af"]],
      dark: [["#cedafe"]],
    });
    expect(opening("compliant-04", ["--color-brand-primary", "--color-bg-canvas"])).toEqual({
      light: [["#1e40af"], ["#e8eef8"]],
      dark: [["#cedafe"], ["#17191e"]],
    });
  });

  it("keep every pairing's floor against the real palettes", () => {
    for (const name of ["compliant-03", "compliant-04"]) {
      expect(measureSheets({ sheets: sheetsOf(name), manifest: REAL_MANIFEST }), name).toEqual([]);
    }
  });
});

describe("terp/token-contrast in the boundary lint", () => {
  // Inside this package, so @terpjs/contract resolves from the bootstrap as it does in an app.
  // A folder of this run's own: a mutation run plays several runs of this file side by side.
  fs.mkdirSync("node_modules/.cache", { recursive: true });
  const ROOT = fs.mkdtempSync(path.resolve("node_modules/.cache/terp-token-contrast-tests-"));
  const SRC = path.join(ROOT, "src");
  const BOOTSTRAP = path.join(SRC, "main.tsx");
  const PIPELINE = 'import "@terpjs/contract/tokens.css";\nimport "./house-style.css";\nimport "./theme.css";\nexport {};\n';
  fs.mkdirSync(SRC, { recursive: true });
  fs.writeFileSync(path.join(ROOT, "i18n.json"), JSON.stringify({ sourceLocale: "en", locales: { en: {} } }));
  afterAll(() => fs.rmSync(ROOT, { recursive: true, force: true }));

  const sheets = (house, theme, root = SRC) => {
    fs.writeFileSync(path.join(root, "house-style.css"), house);
    fs.writeFileSync(path.join(root, "theme.css"), theme);
  };
  const lint = async (code, filePath = BOOTSTRAP, cwd = ROOT) => {
    const eslint = new ESLint({ cwd, overrideConfigFile: true, overrideConfig: terpBoundaries });
    const [result] = await eslint.lintText(code, { filePath });
    return result.messages.map(({ ruleId, line, message }) => ({ ruleId, line, message }));
  };
  const LIGHT = "[data-theme='midday'] { --color-brand-primary: #60a5fa; }";
  const PALER = "[data-theme='evening'],\n[data-theme='dark'] { --color-brand-primary: #93c5fd; }";

  it("reports each finding on the import of the sheet that set the colour", async () => {
    sheets(`/* Written by a styling tool. */\n${PALER}\n`, `:root { --radius-control: 0; }\n${LIGHT}\n`);
    const messages = await lint(PIPELINE);
    expect(messages.map(({ ruleId, line }) => `${ruleId}:${line}`)).toEqual([
      "terp/token-contrast:2",
      "terp/token-contrast:3",
    ]);
    // The declaration sits on the third line: the comment, then the selector list's two lines.
    expect(messages[0].message).toMatch(/^house-style\.css:3: --color-brand-primary: #93c5fd leaves pairings/);
    expect(messages[0].message).toContain("in the evening palette.");
    expect(messages[1].message).toMatch(/^theme\.css:2: --color-brand-primary: #60a5fa leaves pairings/);
    expect(messages[1].message).toContain("primary-button-label (primary button label: --color-brand-primary-contrast #ffffff on --color-brand-primary #60a5fa) at 2.54:1");
  });

  it("is quiet on sheets whose colours reach every floor", async () => {
    sheets("[data-theme='midday'] { --color-brand-primary: #1d4ed8; }\n", "[data-theme='night'] { --color-brand-primary: #cedafe; }\n");
    expect(await lint(PIPELINE)).toEqual([]);
  });

  it("checks the primary button label on hover even when it passes at rest", async () => {
    const theme = (hover) => `
      :root { --color-brand-primary: #2563eb; }
      [data-theme='evening'], [data-theme='dark'], [data-theme='night'], [data-theme='midnight'] {
        --color-brand-primary-contrast: #ffffff;
        ${hover}
      }
      [data-theme='contrast'] { --color-brand-primary: #1e40af; }
    `;
    sheets("", theme(""));
    const messages = await lint(PIPELINE);
    expect(messages).toHaveLength(1);
    expect(messages[0]).toMatchObject({ ruleId: "terp/token-contrast", line: 3 });
    expect(messages[0].message).toContain("primary-button-label-hover");
    expect(messages[0].message).toContain("--color-brand-primary-contrast #ffffff on --color-brand-primary-hover #d9e1ff");
    expect(messages[0].message).toContain("under the Lc 75 its reading as secondary text asks for in the night palette");

    sheets("", theme("--color-brand-primary-hover: #1e40af;"));
    expect(await lint(PIPELINE)).toEqual([]);
  });

  it("is waived by the catalog's marker on one sheet's import, and on no other", async () => {
    sheets(`${PALER}\n`, `${LIGHT}\n`);
    const marked = PIPELINE.replace('import "./theme.css";', '// terp-allow-token-contrast: brand colour judged by eye\nimport "./theme.css";');
    expect((await lint(marked)).map(({ ruleId, line }) => `${ruleId}:${line}`)).toEqual(["terp/token-contrast:2"]);
    // A marker naming another rule waives nothing here.
    const other = PIPELINE.replace('import "./theme.css";', '// terp-allow-no-style-imports: a reason\nimport "./theme.css";');
    expect((await lint(other)).map(({ ruleId }) => ruleId)).toEqual(["terp/token-contrast", "terp/token-contrast"]);
  });

  const WITHOUT_FRAMEWORK_SHEET = 'import "./house-style.css";\nimport "./theme.css";\nexport {};\n';
  const tokenContrastLines = (messages) =>
    messages.filter(({ ruleId }) => ruleId === "terp/token-contrast").map(({ line }) => line);

  it("measures a bootstrap that leaves the framework's sheet out, on the sheets it imports", async () => {
    // The components paint the manifest's pairings with whatever the app's sheets declare, so
    // leaving the framework's sheet out does not leave the app's colours unmeasured.
    sheets("", "[data-theme='night'] { --color-brand-primary-contrast: #ffffff; --color-brand-primary: #60a5fa; }\n");
    const messages = await lint(WITHOUT_FRAMEWORK_SHEET);
    expect(tokenContrastLines(messages)).toEqual([2, 2]);
    expect(messages.find(({ ruleId }) => ruleId === "terp/token-contrast").message).toMatch(
      /^theme\.css:1: --color-brand-primary-contrast: #ffffff leaves pairings .* #ffffff on --color-brand-primary #60a5fa\) at 2\.54:1/,
    );
  });

  it("is silent only where the bundler refuses, and says so where it cannot measure", async () => {
    const outside = fs.mkdtempSync(path.join(os.tmpdir(), "terp-token-contrast-"));
    try {
      fs.mkdirSync(path.join(outside, "src"));
      sheets(`${PALER}\n`, `${LIGHT}\n`, path.join(outside, "src"));
      const bootstrap = path.join(outside, "src", "main.tsx");
      // Outside an install of @terpjs/contract its sheet's import does not resolve, which the
      // bundler refuses.
      expect(tokenContrastLines(await lint(PIPELINE, bootstrap, outside))).toEqual([]);
      // Without that import nothing else would say the colours go unmeasured.
      const unmeasured = (await lint(WITHOUT_FRAMEWORK_SHEET, bootstrap, outside))
        .filter(({ ruleId }) => ruleId === "terp/token-contrast");
      expect(unmeasured.map(({ line }) => line)).toEqual([1]);
      expect(unmeasured[0].message).toMatch(/^The token manifest @terpjs\/contract publishes \(tokens\.manifest\.json\) cannot be read/);
      // A manifest for another APCA build is the framework sheet's finding, heard on the first
      // import of a bootstrap that leaves that sheet out.
      const contract = path.join(outside, "node_modules", "@terpjs", "contract");
      fs.mkdirSync(contract, { recursive: true });
      fs.writeFileSync(path.join(contract, "package.json"), JSON.stringify({
        name: "@terpjs/contract",
        exports: { "./tokens.css": "./tokens.css", "./tokens.manifest.json": "./tokens.manifest.json" },
      }));
      fs.writeFileSync(path.join(contract, "tokens.css"), ":root { --color-brand-primary: #1e40af; }\n");
      fs.writeFileSync(path.join(contract, "tokens.manifest.json"), JSON.stringify({ ...REAL_MANIFEST, apca: { ...REAL_MANIFEST.apca, version: "0.0.98G-3" } }));
      const skewed = (await lint(WITHOUT_FRAMEWORK_SHEET, bootstrap, outside))
        .filter(({ ruleId }) => ruleId === "terp/token-contrast");
      expect(skewed.map(({ line }) => line)).toEqual([1]);
      expect(skewed[0].message).toMatch(/names APCA 0\.0\.98G-3 and this check measures APCA 0\.0\.98G-4g/);
    } finally {
      fs.rmSync(outside, { recursive: true, force: true });
    }
  });

  it("leaves a sheet that does not parse to terp/no-style-imports", async () => {
    sheets(`${PALER}\n`, ":root { --color-brand-primary: #60a5fa;\n");
    const rules = (await lint(PIPELINE)).map(({ ruleId }) => ruleId);
    expect(rules).toContain("terp/no-style-imports");
    expect(rules).not.toContain("terp/token-contrast");
  });

  it("measures the bootstrap only", async () => {
    // The same imports, beside sheets that fall short, in a file that is not the bootstrap.
    const module = path.join(SRC, "modules", "notes");
    fs.mkdirSync(module, { recursive: true });
    sheets(`${PALER}\n`, `${LIGHT}\n`, module);
    const rules = (await lint(PIPELINE, path.join(module, "View.tsx"))).map(({ ruleId }) => ruleId);
    expect(rules).not.toContain("terp/token-contrast");
  });
});
