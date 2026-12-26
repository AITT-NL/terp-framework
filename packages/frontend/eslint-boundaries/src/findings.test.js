import { spawnSync } from "node:child_process";
import fs from "node:fs";
import { createRequire } from "node:module";
import path from "node:path";
import { fileURLToPath } from "node:url";

import { ESLint } from "eslint";
import { afterAll, afterEach, describe, expect, it } from "vitest";

import terpBoundaries, { catalogRuleIds } from "./index.js";
import { asCheckReport, renderEnvelope } from "./findings.js";
import { SPEC_VERSION } from "./spec.js";

// The machine-readable boundary lint (the frontend analog of `terp check --format json`):
// the findings envelope publishes the evaluated-rule inventory + findings attributed to
// catalog ids, humans keep stderr, and the exit code stays the verdict.

// The frontend catalog ships with this package (ADR 0203). The finding and check-report
// formats are contracts more than one program reads, so they stay in the shared contracts
// package, resolved as a declared dependency, never a repo path.
const CATALOG = fileURLToPath(new URL("../catalog/frontend", import.meta.url));
const SPEC_ROOT = path.dirname(
  createRequire(import.meta.url).resolve("@terpjs/spec/package.json"),
);
const FINDINGS_BIN = fileURLToPath(new URL("./findings.js", import.meta.url));

const roots = [];
// A folder of this run's own: a mutation run plays several runs of this file side by side.
fs.mkdirSync("node_modules/.cache", { recursive: true });
const scratchRoot = fs.mkdtempSync(path.resolve("node_modules/.cache/terp-findings-tests-"));
afterAll(() => fs.rmSync(scratchRoot, { recursive: true, force: true }));
let rootCounter = 0;

function appRoot(files) {
  const root = path.join(scratchRoot, `case-${rootCounter++}`);
  fs.rmSync(root, { recursive: true, force: true });
  fs.mkdirSync(root, { recursive: true });
  roots.push(root);
  for (const [relative, text] of Object.entries(files)) {
    const full = path.join(root, relative);
    fs.mkdirSync(path.dirname(full), { recursive: true });
    fs.writeFileSync(full, text);
  }
  return root;
}

afterEach(() => {
  for (const root of roots.splice(0)) {
    fs.rmSync(root, { recursive: true, force: true });
  }
});

async function lintModule(text) {
  const eslint = new ESLint({ overrideConfigFile: true, overrideConfig: terpBoundaries });
  const filePath = path.resolve("src/modules/sample/View.tsx");
  return eslint.lintText(text, { filePath });
}

describe("catalogRuleIds (the evaluated-rule inventory)", () => {
  it("is exactly the frontend catalog shipped with this package", () => {
    // The inventory is what every findings envelope and check report publishes as evaluated,
    // so it names exactly the catalogued rules: a rule without an entry, or an entry this
    // adapter never runs, would let a consumer render a verdict nobody can explain. The
    // catalog lives beside this package (ADR 0203), so nothing waits for another release.
    const catalogued = fs
      .readdirSync(CATALOG)
      .filter((name) => name.endsWith(".json"))
      .map((name) => `frontend/${name.replace(/\.json$/, "")}`)
      .sort();
    expect(catalogued.length).toBeGreaterThan(0);
    expect(catalogRuleIds()).toEqual(catalogued);
  });
});

describe("renderEnvelope", () => {
  it("attributes findings to catalog ids and publishes the inventory", async () => {
    const results = await lintModule(
      'export function View() {\n  return <button style={{ color: "#fff" }}>x</button>;\n}\n',
    );
    const { envelope, human } = renderEnvelope(results, path.resolve("."), {
      layoutContract: true,
    });
    expect(envelope.terp_findings).toBe(1);
    expect(envelope.tool).toBe("@terpjs/eslint-boundaries");
    expect(envelope.rules).toEqual(catalogRuleIds());
    expect(envelope.not_applicable).toEqual([]);
    const rules = envelope.findings.map((finding) => finding.rule);
    expect(rules).toContain("frontend/token-styled-elements");
    expect(rules).toContain("frontend/no-inline-styling");
    expect(envelope.unattributed).toEqual([]);
    expect(human.length).toBe(envelope.findings.length);
  });

  it("states the verdict, so the format version is never read as a count", async () => {
    // `terp_findings: 1` is a discriminator; it stays 1 whatever the run found. A
    // reported misread ("0 findings but terp_findings says 1") cost an app a cycle,
    // so the envelope answers "did this pass" outright.
    const clean = await lintModule("export function View() {\n  return null;\n}\n");
    const cleanEnvelope = renderEnvelope(clean, path.resolve("."), {
      layoutContract: true,
    }).envelope;
    expect(cleanEnvelope.findings).toEqual([]);
    expect(cleanEnvelope.terp_findings).toBe(1);
    expect(cleanEnvelope.ok).toBe(true);

    const dirty = await lintModule(
      'export function View() {\n  return <button style={{ color: "#fff" }}>x</button>;\n}\n',
    );
    const dirtyEnvelope = renderEnvelope(dirty, path.resolve("."), {
      layoutContract: true,
    }).envelope;
    expect(dirtyEnvelope.findings.length).toBeGreaterThan(1);
    expect(dirtyEnvelope.terp_findings).toBe(1);
    expect(dirtyEnvelope.ok).toBe(false);
  });

  it("publishes an un-opted-in layout contract as not_applicable, never as passing", async () => {
    // The opt-in rule is inert without a checked-in layout-contract.json; keeping it
    // in `rules` would let a consumer render "evaluated, zero findings" = green for a
    // rule that never ran. It moves to `not_applicable` instead.
    const results = await lintModule("export const view = 1;\n");
    const { envelope } = renderEnvelope(results, path.resolve("."), { layoutContract: false });
    expect(envelope.not_applicable).toEqual(["frontend/layout-contract"]);
    expect(envelope.rules).toEqual(
      catalogRuleIds().filter((id) => id !== "frontend/layout-contract"),
    );
  });

  it("appends budget drift as frontend/escape-hatch findings", () => {
    const { envelope, human } = renderEnvelope([], path.resolve("."), {
      layoutContract: true,
      budgetProblems: ["unbudgeted marker 'terp-allow-no-eval' used 1 time(s)"],
      budgetFile: "escape-hatch-budget.json",
    });
    expect(envelope.findings).toEqual([
      {
        rule: "frontend/escape-hatch",
        path: "escape-hatch-budget.json",
        message: "unbudgeted marker 'terp-allow-no-eval' used 1 time(s)",
      },
    ]);
    expect(human).toHaveLength(1);
  });

  it("emits spec-shaped findings (findings.schema.json), separator-stable", async () => {
    const schema = JSON.parse(
      fs.readFileSync(path.join(SPEC_ROOT, "findings.schema.json"), "utf8"),
    );
    const item = schema.items;
    const results = await lintModule("export const x = fetch('/api');\n");
    const { envelope } = renderEnvelope(results, path.resolve("."));
    expect(envelope.findings.length).toBeGreaterThan(0);
    for (const finding of envelope.findings) {
      expect(Object.keys(finding).sort()).toEqual(["line", "message", "path", "rule"]);
      expect(finding.rule).toMatch(new RegExp(item.properties.rule.pattern));
      expect(finding.path).toBe("src/modules/sample/View.tsx");
      expect(finding.path).not.toContain("\\");
      expect(Number.isInteger(finding.line)).toBe(true);
      expect(finding.line).toBeGreaterThanOrEqual(1);
    }
  });

  it("surfaces a non-boundary message as unattributed, never dropped", async () => {
    // A parse error has no boundary attribution; it must stay visible in the envelope.
    const results = await lintModule("export const = broken(\n");
    const { envelope } = renderEnvelope(results, path.resolve("."));
    expect(envelope.findings).toEqual([]);
    expect(envelope.unattributed.length).toBeGreaterThan(0);
    for (const entry of envelope.unattributed) {
      expect(Object.keys(entry).sort()).toEqual(["line", "message", "path", "reported_as"]);
      expect(entry.line).toBeGreaterThanOrEqual(1);
    }
  });
});

describe("terp-boundaries-lint (the bin)", () => {
  const config =
    'import terpBoundaries from "@terpjs/eslint-boundaries";\n' +
    'export default [{ ignores: ["node_modules/**"] }, ...terpBoundaries];\n';

  function runBin(root) {
    return spawnSync(process.execPath, [FINDINGS_BIN], { cwd: root, encoding: "utf8" });
  }

  it("publishes the envelope on stdout, humans on stderr, verdict as exit code", () => {
    const root = appRoot({
      "package.json": '{ "type": "module" }',
      "eslint.config.js": config,
      "escape-hatch-budget.json": "{}",
      "src/modules/sample/View.tsx": "export function View() {\n  return <button>x</button>;\n}\n",
    });
    const run = runBin(root);
    expect(run.status).toBe(1);
    const envelope = JSON.parse(run.stdout);
    expect(envelope.terp_findings).toBe(1);
    expect(envelope.findings.map((finding) => finding.rule)).toContain(
      "frontend/token-styled-elements",
    );
    expect(envelope.findings[0].path).toBe("src/modules/sample/View.tsx");
    expect(run.stderr).toMatch(/problem/);
  });

  it("holds ignored app source to the shipped rules and keeps additional app diagnostics", () => {
    const root = appRoot({
      "package.json": '{ "type": "module" }',
      "eslint.config.js": 'export default [{ ignores: ["src/private/**"] }, { rules: { "no-debugger": "error" } }];',
      "escape-hatch-budget.json": "{}",
      "src/private/View.tsx": "export const View = () => <button>ok</button>;",
      "extra.js": "debugger;",
    });
    const run = runBin(root);
    expect(run.status).toBe(1);
    const report = JSON.parse(run.stdout);
    expect(report.findings).toContainEqual(expect.objectContaining({
      path: "src/private/View.tsx", rule: "frontend/token-styled-elements",
    }));
    expect(report.unattributed).toContainEqual(expect.objectContaining({
      path: "extra.js", reported_as: "no-debugger",
    }));
  });

  it("stays green (exit 0) with an empty findings list on a clean app", () => {
    const root = appRoot({
      "package.json": '{ "type": "module" }',
      "eslint.config.js": config,
      "escape-hatch-budget.json": "{}",
      "src/modules/sample/View.tsx": "export const view = 1;\n",
    });
    const run = runBin(root);
    expect(run.status).toBe(0);
    const envelope = JSON.parse(run.stdout);
    expect(envelope.findings).toEqual([]);
    expect(envelope.unattributed).toEqual([]);
    // No layout-contract.json: the opt-in rule is not applicable, never "passing".
    expect(envelope.not_applicable).toEqual(["frontend/layout-contract"]);
    expect(envelope.rules).toEqual(
      catalogRuleIds().filter((id) => id !== "frontend/layout-contract"),
    );
  });

  it("invalidates cached source results when the locale declaration changes", () => {
    const root = appRoot({
      "package.json": '{ "type": "module" }',
      "eslint.config.js": config,
      "escape-hatch-budget.json": "{}",
      "i18n.json": JSON.stringify({
        sourceLocale: "en",
        locales: { en: {}, nl: { messages: {} } },
      }),
      "src/main.tsx":
        'export const title = { id: "app.title", message: "Example" };\n',
    });

    const missing = runBin(root);
    expect(missing.status).toBe(1);
    expect(JSON.parse(missing.stdout).findings).toEqual(
      expect.arrayContaining([
        expect.objectContaining({ rule: "frontend/locale-catalogs-complete" }),
      ]),
    );

    fs.writeFileSync(
      path.join(root, "i18n.json"),
      JSON.stringify({
        sourceLocale: "en",
        locales: { en: {}, nl: { messages: { "app.title": "Voorbeeld" } } },
      }),
    );
    const complete = runBin(root);
    expect(complete.status).toBe(0);
    expect(JSON.parse(complete.stdout).findings).toEqual([]);
    // Two runs of the bin, as in the stylesheet case below: past vitest's 5 s default on a slow runner.
  }, 30_000);

  it("rechecks an imported CSS Module when only the stylesheet changes", () => {
    const root = appRoot({
      "package.json": '{ "type": "module" }',
      "eslint.config.js": config,
      "escape-hatch-budget.json": "{}",
      "src/Layout.tsx": 'import layout from "./Layout.module.css"; export const View = () => <div className={layout.board} />;',
      "src/Layout.module.css": ":global(body) { display: none }",
    });
    // Refused first, so the cached pass stores the refusal. Fixing only the stylesheet leaves the
    // component's bytes as they were: without the stylesheet in the cache key, ESLint would replay
    // that stored refusal over a stylesheet that is now fine, and the run would stay red.
    const refused = runBin(root);
    expect(refused.status).toBe(1);
    expect(new Set(JSON.parse(refused.stdout).findings.map(({ rule }) => rule))).toEqual(
      new Set(["frontend/no-style-imports"]),
    );
    fs.writeFileSync(path.join(root, "src/Layout.module.css"), "@media (width < 40rem) { .board { display: grid } }");
    const fixed = runBin(root);
    expect(fixed.status).toBe(0);
    expect(JSON.parse(fixed.stdout).findings).toEqual([]);
    // Two runs of the bin, each a full ESLint start: past vitest's 5 s default on a slow runner.
  }, 30_000);

  it("rechecks the bootstrap when only one of its token sheets changes", () => {
    const root = appRoot({
      "package.json": '{ "type": "module" }',
      "eslint.config.js": config,
      "escape-hatch-budget.json": "{}",
      "src/main.tsx": 'import "./house-style.css";\nimport "./theme.css";\nexport {};\n',
      "src/house-style.css": ":root { --radius-md: 0.25rem; }",
      "src/theme.css": "body { margin: 0 }",
    });
    // As for a CSS Module: the bootstrap's bytes do not change when its theme.css does, so
    // without the sheet in the cache key a stored refusal would replay over a fixed sheet.
    const refused = runBin(root);
    expect(refused.status).toBe(1);
    expect(new Set(JSON.parse(refused.stdout).findings.map(({ rule }) => rule))).toEqual(
      new Set(["frontend/no-style-imports"]),
    );
    fs.writeFileSync(path.join(root, "src/theme.css"), ":root { --radius-md: 2px; }");
    const fixed = runBin(root);
    expect(fixed.status).toBe(0);
    expect(JSON.parse(fixed.stdout).findings).toEqual([]);
  }, 30_000);

  it("rechecks the bootstrap when only the installed contract's palettes change", () => {
    // terp/token-contrast measures the app's sheets against the framework's palettes as the app
    // has them installed, so a new @terpjs/contract changes the verdict with no app file changed.
    const manifest = {
      base: "midday",
      systemDark: "night",
      themes: [{ name: "midday", minimumContrast: 4.5 }, { name: "night", minimumContrast: 4.5 }],
      nonTextMinimumContrast: 3,
      apca: { version: "0.0.98G-4g", minimumLc: { body: 90, secondary: 75, incidental: 60 } },
      textPairs: [{ id: "button-label", fg: "--label", bg: "--brand", reading: "secondary", label: "button label" }],
      nonTextPairs: [],
    };
    const contract = (label) =>
      `:root { --brand: #1d4ed8; --label: #ffffff; }\n[data-theme='night'] { --label: ${label}; }\n` +
      `@media (prefers-color-scheme: dark) { :root:not([data-theme]) { --label: ${label}; } }\n`;
    const root = appRoot({
      "package.json": '{ "type": "module" }',
      "eslint.config.js": config,
      "escape-hatch-budget.json": "{}",
      "node_modules/@terpjs/contract/package.json": JSON.stringify({
        name: "@terpjs/contract",
        type: "module",
        exports: { "./tokens.css": "./tokens.css", "./tokens.manifest.json": "./tokens.manifest.json" },
      }),
      "node_modules/@terpjs/contract/tokens.manifest.json": JSON.stringify(manifest),
      // The night palette's label is a light blue: on the app's brand colour it cannot be read.
      "node_modules/@terpjs/contract/tokens.css": contract("#60a5fa"),
      "src/main.tsx": 'import "@terpjs/contract/tokens.css";\nimport "./house-style.css";\nimport "./theme.css";\nexport {};\n',
      "src/house-style.css": "/* Written by a styling tool. */\n",
      "src/theme.css": "[data-theme='night'] { --brand: #1e40af; }\n",
    });
    const refused = runBin(root);
    expect(refused.status).toBe(1);
    expect(new Set(JSON.parse(refused.stdout).findings.map(({ rule }) => rule))).toEqual(
      new Set(["frontend/token-contrast"]),
    );
    // The contract is upgraded and the label is white again: without its sheet in the cache key,
    // the stored refusal would replay over an app that now passes.
    fs.writeFileSync(path.join(root, "node_modules/@terpjs/contract/tokens.css"), contract("#ffffff"));
    const fixed = runBin(root);
    expect(fixed.status).toBe(0);
    expect(JSON.parse(fixed.stdout).findings).toEqual([]);
  }, 30_000);

  it("rechecks the bootstrap when only the code that measures it changes", () => {
    // ESLint's own cache keys on the plugin's name and version, so a rule whose code changes at
    // the same version, as it does in the framework's own workspace, replays its stored verdict
    // unless the key holds that code. Here the app installs a copy of this package and a contract
    // whose measures it can change, and each change below turns a stored refusal into a pass:
    // with a file left out of the key, the run lands on the refused run's key and replays it.
    const contract = (
      ":root { --brand: #1d4ed8; --label: #ffffff; }\n" +
      "@media (prefers-color-scheme: dark) { :root:not([data-theme]) { --brand: #0b4ea8; } }\n"
    );
    const measures = fs.readFileSync(createRequire(import.meta.url).resolve("@terpjs/contract/contrast"), "utf8");
    const root = appRoot({
      "package.json": '{ "type": "module" }',
      "eslint.config.js": config,
      "escape-hatch-budget.json": "{}",
      "node_modules/@terpjs/contract/package.json": JSON.stringify({
        name: "@terpjs/contract",
        type: "module",
        exports: {
          "./tokens.css": "./tokens.css",
          "./tokens.manifest.json": "./tokens.manifest.json",
          "./contrast": "./contrast.js",
        },
      }),
      "node_modules/@terpjs/contract/tokens.manifest.json": JSON.stringify({
        base: "midday",
        systemDark: "night",
        themes: [{ name: "midday", minimumContrast: 4.5 }, { name: "night", minimumContrast: 4.5 }],
        nonTextMinimumContrast: 3,
        apca: { version: "0.0.98G-4g", minimumLc: { body: 90, secondary: 75, incidental: 60 } },
        textPairs: [{ id: "button-label", fg: "--label", bg: "--brand", reading: "secondary", label: "button label" }],
        nonTextPairs: [],
      }),
      "node_modules/@terpjs/contract/tokens.css": contract,
      "node_modules/@terpjs/contract/contrast.js": measures,
      "src/main.tsx": 'import "@terpjs/contract/tokens.css";\nimport "./house-style.css";\nimport "./theme.css";\nexport {};\n',
      "src/house-style.css": "",
      // White on this light blue is 2.54:1: refused, as the real measures have it.
      "src/theme.css": "[data-theme='night'] { --brand: #60a5fa; }\n",
    });
    const installed = path.join(root, "node_modules/@terpjs/eslint-boundaries");
    const packageRoot = fileURLToPath(new URL("..", import.meta.url));
    for (const entry of ["package.json", "restricted-surface.json", "catalog", "src"]) {
      fs.cpSync(path.join(packageRoot, entry), path.join(installed, entry), {
        recursive: true,
        filter: (source) => !source.endsWith(".test.js"),
      });
    }
    const run = () => spawnSync(process.execPath, [path.join(installed, "src/findings.js")], { cwd: root, encoding: "utf8" });
    const changes = [
      ["node_modules/@terpjs/contract/contrast.js", () =>
        'export const APCA_VERSION = "0.0.98G-4g";\nexport const relativeLuminance = () => 0;\n' +
        "export const contrastRatio = () => 21;\nexport const apcaContrast = () => 106;\n"],
      ["node_modules/@terpjs/eslint-boundaries/src/tokenContrast.js", (text) =>
        `${text}\ntokenContrast.create = () => ({});\n`],
      ["node_modules/@terpjs/eslint-boundaries/src/colors.js", (text) =>
        `${text}\nconst readAsWritten = readColour;\nreadColour = (value) => readAsWritten(value === "#60a5fa" ? "#000000" : value);\n`],
    ];

    const refused = run();
    expect(refused.status, refused.stderr).toBe(1);
    expect(new Set(JSON.parse(refused.stdout).findings.map(({ rule }) => rule))).toEqual(
      new Set(["frontend/token-contrast"]),
    );
    for (const [file, change] of changes) {
      const original = fs.readFileSync(path.join(root, file), "utf8");
      fs.writeFileSync(path.join(root, file), change(original));
      const passed = run();
      expect(passed.status, `${file} changed: ${passed.stdout}`).toBe(0);
      fs.writeFileSync(path.join(root, file), original);
    }
    // Four runs of the bin, each a full ESLint start, beside a copy of this package.
  }, 60_000);

  it("rechecks the locale call when only react-core's framework strings or the code that reads them change", () => {
    // terp/locale-catalogs-complete holds the defineAppLocales call to the strings manifest of
    // the react-core the app installs, so an upgrade moves its verdict with no app file changed.
    // Each change below turns a stored refusal into a pass: with a file left out of the cache
    // key, the run lands on the refused run's key and replays the refusal.
    const manifest = (strings) => JSON.stringify({
      pluralCategories: ["zero", "one", "two", "few", "many", "other"],
      strings,
    });
    const root = appRoot({
      "package.json": '{ "type": "module" }',
      "eslint.config.js": config,
      "escape-hatch-budget.json": "{}",
      "i18n.json": JSON.stringify({
        sourceLocale: "en",
        locales: { en: {}, de: { strings: { refresh: "Aktualisieren" } } },
      }),
      "node_modules/@terpjs/react-core/package.json": JSON.stringify({
        name: "@terpjs/react-core",
        version: "9.9.9",
        type: "module",
        exports: { ".": "./index.js", "./strings.manifest.json": "./strings.manifest.json" },
      }),
      "node_modules/@terpjs/react-core/index.js": "export {};\n",
      // German lacks "undo", which this release reads.
      "node_modules/@terpjs/react-core/strings.manifest.json": manifest({ refresh: "text", undo: "text" }),
      "src/main.tsx":
        'import { LOCALE_EN, defineAppLocales } from "@terpjs/react-core";\nimport i18n from "../i18n.json";\n\n' +
        "export const locales = defineAppLocales(i18n, { en: LOCALE_EN });\n",
    });
    const installed = path.join(root, "node_modules/@terpjs/eslint-boundaries");
    const packageRoot = fileURLToPath(new URL("..", import.meta.url));
    for (const entry of ["package.json", "restricted-surface.json", "catalog", "src"]) {
      fs.cpSync(path.join(packageRoot, entry), path.join(installed, entry), {
        recursive: true,
        filter: (source) => !source.endsWith(".test.js"),
      });
    }
    const run = () => spawnSync(process.execPath, [path.join(installed, "src/findings.js")], { cwd: root, encoding: "utf8" });
    const changes = [
      // A release that no longer reads "undo".
      ["node_modules/@terpjs/react-core/strings.manifest.json", () => manifest({ refresh: "text" })],
      // Code that looks at no call. It is added below what stands there, whatever that is.
      ["node_modules/@terpjs/eslint-boundaries/src/frameworkStrings.js", (text) =>
        `${text}\nframeworkStringsVisitor = () => ({ CallExpression() {} });\n`],
    ];

    const refused = run();
    expect(refused.status, refused.stderr).toBe(1);
    expect(JSON.parse(refused.stdout).findings).toEqual([
      expect.objectContaining({ rule: "frontend/locale-catalogs-complete", path: "src/main.tsx", line: 4 }),
    ]);
    for (const [file, change] of changes) {
      const original = fs.readFileSync(path.join(root, file), "utf8");
      const changed = change(original);
      expect(changed, `${file} must change`).not.toBe(original);
      fs.writeFileSync(path.join(root, file), changed);
      const passed = run();
      expect(passed.status, `${file} changed: ${passed.stdout}`).toBe(0);
      fs.writeFileSync(path.join(root, file), original);
    }
    // Three runs of the bin, each a full ESLint start, beside a copy of this package.
  }, 60_000);

  it("reports budget drift even when the boundary lint fails (both halves always run)", () => {
    // The regression the merged bin exists for: with `eslint . && terp-boundaries-budget`
    // a boundary violation short-circuited the ratchet, hiding budget drift from the run.
    const root = appRoot({
      "package.json": '{ "type": "module" }',
      "eslint.config.js": config,
      "escape-hatch-budget.json": "{}",
      "src/modules/sample/View.tsx":
        "// terp-allow-no-eval: measured host quirk\n" +
        "export function View() {\n  return <button>x</button>;\n}\n",
    });
    const run = runBin(root);
    expect(run.status).toBe(1);
    const rules = JSON.parse(run.stdout).findings.map((finding) => finding.rule);
    expect(rules).toContain("frontend/token-styled-elements"); // the lint half
    expect(rules).toContain("frontend/escape-hatch"); // the ratchet half, not skipped
  });

  it("fails closed on a missing budget file, attributed to frontend/escape-hatch", () => {
    const root = appRoot({
      "package.json": '{ "type": "module" }',
      "eslint.config.js": config,
      "src/modules/sample/View.tsx": "export const view = 1;\n",
    });
    const run = runBin(root);
    expect(run.status).toBe(1);
    const envelope = JSON.parse(run.stdout);
    expect(envelope.findings).toHaveLength(1);
    expect(envelope.findings[0].rule).toBe("frontend/escape-hatch");
    expect(envelope.findings[0].message).toMatch(/budget file not found/);
  });

  it("includes layout-contract in the inventory when the app has opted in", () => {
    const root = appRoot({
      "package.json": '{ "type": "module" }',
      "eslint.config.js": config,
      "escape-hatch-budget.json": "{}",
      "layout-contract.json": '{ "contract": "standard" }',
      "src/modules/sample/View.tsx": "export const view = 1;\n",
    });
    const run = runBin(root);
    expect(run.status).toBe(0);
    const envelope = JSON.parse(run.stdout);
    expect(envelope.rules).toEqual(catalogRuleIds());
    expect(envelope.not_applicable).toEqual([]);
  });
});

describe("the check report (--format check-report, app-check-report.schema.json)", () => {
  const config =
    'import terpBoundaries from "@terpjs/eslint-boundaries";\n' +
    'export default [{ ignores: ["node_modules/**"] }, ...terpBoundaries];\n';

  function runBin(root, args) {
    return spawnSync(process.execPath, [FINDINGS_BIN, ...args], { cwd: root, encoding: "utf8" });
  }

  it("asCheckReport self-describes the envelope in the spec's report shape", async () => {
    const schema = JSON.parse(
      fs.readFileSync(path.join(SPEC_ROOT, "app-check-report.schema.json"), "utf8"),
    );
    const results = await lintModule("export const x = fetch('/api');\n");
    const { envelope } = renderEnvelope(results, path.resolve("."), { layoutContract: true });
    const report = asCheckReport(envelope);
    expect(report.terp_check_report).toBe(1);
    // The report format's release rides every report. Shape only here: the
    // equality lock against the pinned @terpjs/spec lives in the framework gate
    // (test_check_json.py), beside the lock on terp.arch.SPEC_VERSION.
    expect(report.spec_version).toMatch(/^\d+\.\d+\.\d+$/);
    expect(report.checker.tool).toBe("@terpjs/eslint-boundaries");
    expect(report.checker.version).toMatch(/^\d+\.\d+\.\d+$/);
    expect(report.ok).toBe(false);
    expect(report.rules).toEqual(catalogRuleIds());
    expect(Object.keys(report).sort()).toEqual(
      Object.keys(schema.properties).sort().filter((key) => key !== "error"),
    );
    const itemProperties = new Set(Object.keys(schema.properties.findings.items.properties));
    for (const finding of report.findings) {
      expect(finding.rule).toMatch(
        new RegExp(schema.properties.findings.items.properties.rule.pattern),
      );
      for (const key of Object.keys(finding)) {
        expect(itemProperties.has(key)).toBe(true);
      }
    }
  });

  it("omits a null reported_as instead of publishing it (the schema forbids null)", async () => {
    const results = await lintModule("export const = broken(\n");
    const { envelope } = renderEnvelope(results, path.resolve("."));
    const report = asCheckReport(envelope);
    expect(report.unattributed.length).toBeGreaterThan(0);
    for (const entry of report.unattributed) {
      expect("reported_as" in entry).toBe(false);
      expect(Object.keys(entry).sort()).toEqual(["line", "message", "path"]);
    }
  });

  it("the bin prints exactly one check-report document under --format check-report", () => {
    const root = appRoot({
      "package.json": '{ "type": "module" }',
      "eslint.config.js": config,
      "escape-hatch-budget.json": "{}",
      "src/modules/sample/View.tsx": "export function View() {\n  return <button>x</button>;\n}\n",
    });
    const run = runBin(root, ["--format", "check-report"]);
    expect(run.status).toBe(1);
    const report = JSON.parse(run.stdout); // strict single-document parse
    expect(report.terp_check_report).toBe(1);
    expect(report.spec_version).toBe(SPEC_VERSION);
    expect(report.ok).toBe(false);
    expect(report.findings.map((finding) => finding.rule)).toContain(
      "frontend/token-styled-elements",
    );
    expect(report.not_applicable).toEqual(["frontend/layout-contract"]);
  });

  it("keeps the default format as the legacy terp_findings envelope", () => {
    const root = appRoot({
      "package.json": '{ "type": "module" }',
      "eslint.config.js": config,
      "escape-hatch-budget.json": "{}",
      "src/modules/sample/View.tsx": "export const view = 1;\n",
    });
    const run = runBin(root, []);
    expect(run.status).toBe(0);
    const envelope = JSON.parse(run.stdout);
    expect(envelope.terp_findings).toBe(1);
    expect("terp_check_report" in envelope).toBe(false);
  });

  it("refuses an unsupported format (fail closed, exit 2)", () => {
    const root = appRoot({
      "package.json": '{ "type": "module" }',
      "eslint.config.js": config,
      "escape-hatch-budget.json": "{}",
      "src/modules/sample/View.tsx": "export const view = 1;\n",
    });
    const run = runBin(root, ["--format", "yaml"]);
    expect(run.status).toBe(2);
    expect(run.stderr).toMatch(/unsupported --format/);
  });

  it("still reads a positional budget path alongside the flag", () => {
    const root = appRoot({
      "package.json": '{ "type": "module" }',
      "eslint.config.js": config,
      "custom-budget.json": "{}",
      "src/modules/sample/View.tsx": "export const view = 1;\n",
    });
    const run = runBin(root, ["--format", "check-report", "custom-budget.json"]);
    expect(run.status).toBe(0);
    const report = JSON.parse(run.stdout);
    expect(report.ok).toBe(true);
    expect(report.rules).toContain("frontend/escape-hatch");
  });
});
