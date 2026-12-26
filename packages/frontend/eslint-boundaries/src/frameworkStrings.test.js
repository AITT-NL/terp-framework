/**
 * `terp/locale-catalogs-complete` holds an app's framework strings to what `defineAppLocales`
 * will require when the app starts, using the strings.manifest.json of the react-core the app
 * installs (ADR 0105).
 */
import fs from "node:fs";
import { createRequire } from "node:module";
import path from "node:path";

import { ESLint } from "eslint";
import { afterAll, describe, expect, it } from "vitest";

import terpBoundaries from "./index.js";

const RULE = "terp/locale-catalogs-complete";
// Inside this package, so @terpjs/react-core resolves from an app file as it does in an app.
// A folder of this run's own: a mutation run plays several runs of this file side by side.
fs.mkdirSync("node_modules/.cache", { recursive: true });
const ROOT = fs.mkdtempSync(path.resolve("node_modules/.cache/terp-framework-strings-tests-"));
afterAll(() => fs.rmSync(ROOT, { recursive: true, force: true }));

const MANIFEST = JSON.parse(
  fs.readFileSync(createRequire(import.meta.url).resolve("@terpjs/react-core/strings.manifest.json"), "utf8"),
);
const KEYS = Object.keys(MANIFEST.strings);
const PLURAL = KEYS.find((key) => MANIFEST.strings[key] === "plural");
const TEXT = KEYS.find((key) => MANIFEST.strings[key] === "text");
/** A complete catalog of framework strings, in a language of its own. */
const GERMAN = Object.fromEntries(
  KEYS.map((key) => [key, MANIFEST.strings[key] === "text" ? `de ${key}` : { one: `de ${key}`, other: `de ${key}` }]),
);
const without = (strings, ...keys) =>
  Object.fromEntries(Object.entries(strings).filter(([key]) => !keys.includes(key)));

const declaration = (locales) => ({
  sourceLocale: "en",
  locales: { en: { label: "English" }, nl: { label: "Nederlands" }, ...locales },
});
const IMPORTS = 'import { LOCALE_EN, LOCALE_NL, defineAppLocales } from "@terpjs/react-core";\nimport i18n from "../i18n.json";\n';
const TEMPLATE = `${IMPORTS}\nexport const locales = defineAppLocales(i18n, { en: LOCALE_EN, nl: LOCALE_NL });\n`;
const call = (catalogs, before = "") =>
  `${IMPORTS}${before}\nexport const locales = defineAppLocales(i18n, { en: LOCALE_EN, nl: LOCALE_NL, ${catalogs} });\n`;

let cases = 0;
/** Lint *source* as `src/main.tsx` of an app with *i18n* and *files*, and return this rule's findings. */
async function lint(i18n, source, files = {}) {
  const root = path.join(ROOT, `case-${(cases += 1)}`);
  fs.mkdirSync(path.join(root, "src"), { recursive: true });
  fs.writeFileSync(path.join(root, "i18n.json"), JSON.stringify(i18n));
  for (const [file, text] of Object.entries(files)) {
    fs.mkdirSync(path.dirname(path.join(root, file)), { recursive: true });
    fs.writeFileSync(path.join(root, file), typeof text === "string" ? text : JSON.stringify(text));
  }
  const eslint = new ESLint({ cwd: root, overrideConfigFile: true, overrideConfig: terpBoundaries });
  const [result] = await eslint.lintText(source, { filePath: path.join(root, "src", "main.tsx") });
  return result.messages
    .filter(({ ruleId }) => ruleId === RULE)
    .map(({ line, message }) => ({ line, message }));
}

describe("terp/locale-catalogs-complete: framework strings at defineAppLocales", () => {
  it("passes the template's call, and a third language whose i18n.json strings are complete", async () => {
    expect(await lint(declaration({}), TEMPLATE)).toEqual([]);
    expect(await lint(declaration({ de: { label: "Deutsch", strings: GERMAN } }), TEMPLATE)).toEqual([]);
    // A plural's forms are held to structure only, as the runtime holds them: which
    // categories a language uses differs between ICU builds.
    const otherOnly = { ...GERMAN, [PLURAL]: { other: "de" } };
    expect(await lint(declaration({ de: { strings: otherOnly } }), TEMPLATE)).toEqual([]);
  });

  it("reports a framework string a release adds, at the call, naming it and where it goes", async () => {
    const [first] = KEYS;
    const findings = await lint(declaration({ de: { strings: without(GERMAN, first) } }), TEMPLATE);
    expect(findings).toHaveLength(1);
    expect(findings[0].line).toBe(4);
    expect(findings[0].message).toMatch(
      new RegExp(`^Locale "de" lacks 1 of the ${KEYS.length} framework strings @terpjs/react-core \\d+\\.\\d+\\.\\d+ reads: ${first}; defineAppLocales refuses the locale when the app starts\\. Add each to locales\\.de\\.strings in frontend/i18n\\.json\\.`),
    );
  });

  it("names ten missing strings and counts the rest", async () => {
    const [message] = (await lint(declaration({ de: { strings: { [TEXT]: "de" } } }), TEMPLATE))
      .map((finding) => finding.message);
    const missing = KEYS.filter((key) => key !== TEXT);
    expect(message).toContain(`lacks ${missing.length} of the ${KEYS.length}`);
    expect(message).toContain(`${missing.slice(0, 10).join(", ")}, and ${missing.length - 10} more;`);
  });

  it("reports a framework string the installed release does not read, in any locale", async () => {
    const one = await lint(declaration({ en: { strings: { saveChanges: "Save" } } }), TEMPLATE);
    expect(one.map((finding) => finding.message)).toEqual([
      expect.stringMatching(/^Locale "en" has framework string "saveChanges" in frontend\/i18n\.json, which @terpjs\/react-core \S+ does not read; .* Remove it\.$/),
    ]);
    const two = await lint(declaration({ de: { strings: { ...GERMAN, saveChanges: "x", closeAll: "y" } } }), TEMPLATE);
    expect(two.map((finding) => finding.message)).toEqual([
      expect.stringContaining('has framework strings "saveChanges", "closeAll" in frontend/i18n.json'),
    ]);
  });

  it.each([
    [TEXT, "", "must be a non-empty string"],
    [TEXT, "   ", "must be a non-empty string"],
    [TEXT, { other: "x" }, "must be a non-empty string"],
    [PLURAL, "x", 'counts something, so it takes one form per plural category, at least { "other": "…" }, not a single string'],
    [PLURAL, { one: "x" }, 'has no "other" form, which every language uses'],
    [PLURAL, { one: "", other: "x" }, 'has no "one" form'],
    [PLURAL, { dual: "x", other: "y" }, `has a "dual" form, which is not a plural category (${MANIFEST.pluralCategories.join(", ")})`],
  ])("reports %s given %j: it %s", async (key, value, problem) => {
    const findings = await lint(declaration({ de: { strings: { ...GERMAN, [key]: value } } }), TEMPLATE);
    expect(findings.map((finding) => finding.message)).toEqual([
      `Locale "de" framework string "${key}" in frontend/i18n.json ${problem}; ` +
        "defineAppLocales refuses the locale when the app starts.",
    ]);
  });

  it("takes LOCALE_NL as complete, and points a regional Dutch locale without a catalog to it", async () => {
    const belgian = declaration({ "nl-BE": { label: "Vlaams" } });
    expect(await lint(belgian, call('"nl-BE": LOCALE_NL'))).toEqual([]);
    expect(await lint(belgian, call('"nl-BE": { strings: LOCALE_NL.strings }'))).toEqual([]);
    const [finding] = await lint(belgian, TEMPLATE);
    expect(finding.message).toContain(`Locale "nl-BE" lacks ${KEYS.length} of the ${KEYS.length}`);
    expect(finding.message).toContain(
      'Add each to locales.nl-BE.strings in frontend/i18n.json, or pass LOCALE_NL for "nl-BE" to defineAppLocales.',
    );
  });

  it("reads a catalog passed as a JSON file, and every catalog passed, declared or not", async () => {
    const german = declaration({ de: { label: "Deutsch" } });
    const json = 'import LOCALE_DE from "./de.json";\n';
    const [missing] = await lint(german, call("de: LOCALE_DE", json), {
      "src/de.json": { label: "Deutsch", strings: without(GERMAN, TEXT) },
    });
    expect(missing.message).toContain(`Locale "de" lacks 1 of the ${KEYS.length}`);
    expect(missing.message).toContain(
      'Add each to the strings of the catalog passed for "de" (de.json), or to locales.de.strings in frontend/i18n.json.',
    );
    expect(await lint(german, call("de: LOCALE_DE", json), { "src/de.json": { strings: GERMAN } })).toEqual([]);
    // i18n.json may supply what the file leaves out: the runtime merges the two.
    const split = declaration({ de: { strings: { [TEXT]: "de" } } });
    expect(await lint(split, call("de: LOCALE_DE", json), { "src/de.json": { strings: without(GERMAN, TEXT) } }))
      .toEqual([]);
    // defineAppLocales checks a catalog passed for a locale the app does not declare, too.
    const [stray] = await lint(declaration({}), call("fr: LOCALE_FR", 'import LOCALE_FR from "./fr.json";\n'), {
      "src/fr.json": { strings: { saveChanges: "Enregistrer" } },
    });
    expect(stray.message).toContain('Locale "fr" has framework string "saveChanges" in the catalog passed for "fr" (fr.json)');
  });

  it("reads a catalog written in the file in the order the runtime merges it", async () => {
    const belgian = declaration({ "nl-BE": {} });
    // Its own strings, after LOCALE_NL's, replace all of Dutch's.
    const [replaced] = await lint(belgian, call(`"nl-BE": { ...LOCALE_NL, strings: { ${TEXT}: "Wis" } }`));
    expect(replaced.message).toContain(`Locale "nl-BE" lacks ${KEYS.length - 1} of the ${KEYS.length}`);
    // A string that LOCALE_NL's, spread after it, overrides is never read, so it is not judged.
    expect(await lint(belgian, call(`"nl-BE": { strings: { ${TEXT}: "", ...LOCALE_NL.strings } }`))).toEqual([]);
    // A const written in the file is read through its name.
    const german = declaration({ de: {} });
    const [written] = await lint(german, call("de: LOCALE_DE", `const LOCALE_DE = { strings: { ${PLURAL}: "x" } };\n`));
    expect(written.message).toContain(`Locale "de" framework string "${PLURAL}" in the catalog passed for "de" counts something`);
  });

  it.each([
    ["a TypeScript module's catalog", call("de: LOCALE_DE", 'import { LOCALE_DE } from "./de";\n')],
    ["a spread of catalogs", call("...more", 'import { more } from "./more";\n')],
    ["catalogs built at run time", `${IMPORTS}import { catalogs } from "./catalogs";\nexport const locales = defineAppLocales(i18n, catalogs());\n`],
    ["a const changed after it is written", `${IMPORTS}const catalogs = { en: LOCALE_EN, nl: LOCALE_NL };\nObject.assign(catalogs, { de: LOCALE_NL });\nexport const locales = defineAppLocales(i18n, catalogs);\n`],
    ["an exported const", call("de: LOCALE_DE", "export const LOCALE_DE = { strings: {} };\n")],
    ["LOCALE_EN for a language that is not English", call("de: LOCALE_EN")],
    ["a call on another declaration", TEMPLATE.replace('"../i18n.json"', '"./other.json"')],
  ])("asks nothing of %s, which it cannot read", async (_, source) => {
    expect(await lint(declaration({ de: {} }), source, { "src/other.json": declaration({ de: {} }) })).toEqual([]);
  });

  it("holds the app to the react-core it installs, not one this package knows", async () => {
    const reactCore = "node_modules/@terpjs/react-core";
    const findings = await lint(declaration({ de: { strings: { refresh: "Aktualisieren" } } }), TEMPLATE, {
      [`${reactCore}/package.json`]: {
        name: "@terpjs/react-core",
        version: "9.9.9",
        exports: { ".": "./index.js", "./strings.manifest.json": "./strings.manifest.json" },
      },
      [`${reactCore}/index.js`]: "export {};\n",
      [`${reactCore}/strings.manifest.json`]: {
        pluralCategories: MANIFEST.pluralCategories,
        strings: { refresh: "text", undo: "text" },
      },
    });
    expect(findings.map((finding) => finding.message)).toEqual([
      expect.stringMatching(/^Locale "de" lacks 1 of the 2 framework strings @terpjs\/react-core 9\.9\.9 reads: undo;/),
    ]);
  });

  it("fails closed on a react-core without the manifest, and leaves one that does not resolve to the bundler", async () => {
    const reactCore = "node_modules/@terpjs/react-core";
    const older = await lint(declaration({ de: {} }), TEMPLATE, {
      [`${reactCore}/package.json`]: { name: "@terpjs/react-core", version: "0.1.0", exports: { ".": "./index.js" } },
      [`${reactCore}/index.js`]: "export {};\n",
    });
    expect(older).toEqual([
      {
        line: 4,
        message: expect.stringMatching(/^The framework strings of this app's locales went unchecked: @terpjs\/react-core resolves here, but its strings\.manifest\.json does not\./),
      },
    ]);
    const unresolved = await lint(declaration({ de: {} }), TEMPLATE, {
      [`${reactCore}/package.json`]: { name: "@terpjs/react-core", exports: { "./package.json": "./package.json" } },
    });
    expect(unresolved).toEqual([]);
  });
});
