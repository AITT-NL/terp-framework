/**
 * The adapter is held to the declared refused surface (`restricted-surface.json`, beside this
 * package's sources).
 *
 * The refused raw frontend surface is **data**, not adapter code: the normative part of the
 * prohibition rules is the list of raw browser primitives an app module must not author; which
 * sanctioned component answers each primitive is the catalog entries' non-normative `reference`
 * field. This test locks the two together:
 *
 * - structurally: `BOUNDARY_SPEC` realises exactly the declared surface (no drift in either
 *   direction — an element/attribute/global added to one side must be added to the other);
 * - behaviourally: authoring each declared primitive in an app module produces a finding
 *   attributed to the expected catalog id (through the published {@link catalogRuleId} mapping,
 *   exactly as the corpus contract states).
 */

import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

import { ESLint } from "eslint";
import { describe, expect, it } from "vitest";

import terpBoundaries, { BOUNDARY_SPEC, catalogRuleId } from "./index.js";

const SURFACE = JSON.parse(
  fs.readFileSync(
    path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..", "restricted-surface.json"),
    "utf8",
  ),
);

async function lintModuleSource(source) {
  const eslint = new ESLint({ overrideConfigFile: true, overrideConfig: terpBoundaries });
  const filePath = path.resolve("src/modules/widgets/Widget.tsx");
  const [result] = await eslint.lintText(source, { filePath });
  return result.messages.map((message) => catalogRuleId(message));
}

/**
 * Elements this checker refuses before the pinned Standard lists them.
 *
 * The Standard states the floor, not the ceiling ("widening a detector past the contract
 * is always allowed"), so refusing more is conformant. It is still a deliberate list: every
 * element the map refuses beyond the pinned spec must be named here, so a typo in the map
 * cannot pass as an extra refusal; and an entry the pinned spec already names fails too, so
 * adopting the spec release that lists an element is the step that removes it here.
 */
const AHEAD_OF_SPEC = [];

describe("structural parity: BOUNDARY_SPEC realises the declared surface", () => {
  it("every element the Standard restricts is restricted here", () => {
    const mapped = Object.keys(BOUNDARY_SPEC.restrictedElements);
    expect(SURFACE.restrictedElements.filter((element) => !mapped.includes(element))).toEqual([]);
  });

  it("anything restricted beyond the Standard is named, and only until it is adopted", () => {
    // Exact, deliberately: an AHEAD_OF_SPEC entry the pinned spec already lists is not in
    // `beyond`, so a stale entry fails here instead of lingering as a silent exemption.
    const beyond = Object.keys(BOUNDARY_SPEC.restrictedElements)
      .filter((element) => !SURFACE.restrictedElements.includes(element))
      .sort();
    expect(beyond).toEqual([...AHEAD_OF_SPEC].sort());
  });

  it("a raw <meter> is refused and names Meter", async () => {
    expect(await lintModuleSource("export const W = () => <meter value={0.5} />;\n")).toContain(
      "frontend/token-styled-elements",
    );
  });

  it("every guidance sentence belongs to an element that is actually restricted", () => {
    // ADR 0099 §4 makes the WORDING a control: a restricted element whose named replacement is
    // right for some cases and wrong advice for others gets a sentence naming the recipe. A
    // sentence keyed to an element nobody restricts is never emitted, so it reads as shipped
    // guidance while being unreachable — and nothing else here would notice, because the two
    // objects are only ever read one key at a time at lint time.
    const guided = Object.keys(BOUNDARY_SPEC.restrictedElementGuidance).sort();
    const restricted = Object.keys(BOUNDARY_SPEC.restrictedElements);
    expect(guided.filter((element) => !restricted.includes(element))).toEqual([]);
    // And the sentences are non-empty: an empty string is falsy, so it would silently fall back
    // to the bare refusal at the call site.
    for (const element of guided) {
      expect(BOUNDARY_SPEC.restrictedElementGuidance[element].length).toBeGreaterThan(0);
    }
  });

  it("restricted attributes match", () => {
    expect([...BOUNDARY_SPEC.restrictedAttributes].sort()).toEqual(
      [...SURFACE.restrictedAttributes].sort(),
    );
  });

  it("restricted globals match", () => {
    expect([...BOUNDARY_SPEC.restrictedGlobals].sort()).toEqual(
      [...SURFACE.restrictedGlobals].sort(),
    );
  });

  it("every declared stylesheet extension is refused by the import patterns", () => {
    for (const extension of SURFACE.styleImportExtensions) {
      expect(BOUNDARY_SPEC.styleImportPatterns).toContain(`**/*${extension}`);
    }
    // ...and no pattern refuses an undeclared extension.
    const declared = new Set(SURFACE.styleImportExtensions);
    for (const pattern of BOUNDARY_SPEC.styleImportPatterns) {
      const extension = pattern.replace(/\?\*$/, "").match(/\.[a-z]+$/)?.[0];
      expect(declared.has(extension), `undeclared extension in pattern ${pattern}`).toBe(true);
    }
  });

  it("every declared deep-import segment is refused by the import patterns", () => {
    for (const segment of SURFACE.deepImportPathSegments) {
      expect(BOUNDARY_SPEC.internalImportPatterns).toContain(`@terpjs/*/${segment}/*`);
    }
    expect(BOUNDARY_SPEC.internalImportPatterns).toHaveLength(
      SURFACE.deepImportPathSegments.length,
    );
  });
});

describe("behavioural parity: each declared primitive is refused with the right catalog id", () => {
  for (const element of SURFACE.restrictedElements) {
    it(`raw <${element}> -> frontend/token-styled-elements`, async () => {
      expect(await lintModuleSource(`export const W = () => <${element} />;\n`)).toContain(
        "frontend/token-styled-elements",
      );
    });
  }

  for (const attribute of SURFACE.restrictedAttributes) {
    it(`${attribute} attribute -> frontend/no-inline-styling`, async () => {
      const value = attribute === "style" ? "{{}}" : '"x"';
      expect(await lintModuleSource(`export const W = () => <div ${attribute}=${value} />;\n`)).toContain(
        "frontend/no-inline-styling",
      );
    });
  }

  for (const globalName of SURFACE.restrictedGlobals) {
    it(`${globalName} -> frontend/generated-client-only`, async () => {
      expect(await lintModuleSource(`export const value = ${globalName};\n`)).toContain(
        "frontend/generated-client-only",
      );
    });
  }

  for (const memberCall of SURFACE.restrictedMemberCalls) {
    it(`${memberCall}() -> frontend/generated-client-only`, async () => {
      expect(await lintModuleSource(`export const send = () => ${memberCall}("/x", "");\n`)).toContain(
        "frontend/generated-client-only",
      );
    });
  }

  for (const extension of SURFACE.styleImportExtensions) {
    it(`import of *${extension} -> frontend/no-style-imports`, async () => {
      expect(await lintModuleSource(`import "./widget${extension}";\n`)).toContain(
        "frontend/no-style-imports",
      );
    });
  }

  for (const segment of SURFACE.deepImportPathSegments) {
    it(`deep import via /${segment}/ -> frontend/no-deep-imports`, async () => {
      expect(
        await lintModuleSource(`import { x } from "@terpjs/react-core/${segment}/internal";\n`),
      ).toContain("frontend/no-deep-imports");
    });
  }
});

// ---------------------------------------------------------------------------
// opt-out parity: the catalog's declared marker spelling is the one that works.
// A violating line per rule; the catalog entry's own `opt_out` (a justified marker
// naming the CATALOG rule) must suppress exactly that rule — and the escape-hatch
// governance rule declares no opt_out at all (waiving governance is refused).
// ---------------------------------------------------------------------------
const CATALOG_DIR = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..", "catalog", "frontend");
const CATALOG_ENTRIES = fs
  .readdirSync(CATALOG_DIR)
  .filter((name) => name.endsWith(".json"))
  .map((name) => JSON.parse(fs.readFileSync(path.join(CATALOG_DIR, name), "utf8")));

/** A minimal violating line per frontend catalog rule (the marker goes on the line above). */
const VIOLATION_SNIPPETS = {
  "frontend/locale-catalogs-complete":
    'export const title = { id: "widgets.title", message: "Widgets" };',
  "frontend/token-styled-elements": "export const W = ({label}) => <button>{label}</button>;",
  "frontend/no-inline-styling": 'export const W = () => <div className="x" />;',
  "frontend/router-links": 'export const W = ({label}) => <a href="/notes">{label}</a>;',
  "frontend/generated-client-only": 'export const ping = () => fetch("/healthz");',
  "frontend/no-deep-imports": 'import { x } from "@terpjs/react-core/src/internal";',
  "frontend/no-style-imports": 'import "./widget.css";',
  "frontend/no-cross-module-imports": 'import { x } from "../other/thing";',
  "frontend/no-dom-html-injection": "export const W = (el, html) => { el.innerHTML = html; };",
  "frontend/no-eval": "export const run = (code) => eval(code);",
  "frontend/no-framework-markers": 'export const W = () => <div data-terp="card" />;',
  "frontend/no-mutation-pragmas":
    "// Stryker disable next-line all: two spellings of one thing\nexport const top = (v, c) => Math.min(v, c);",
  "frontend/no-raw-clipboard": "export const copy = (text) => navigator.clipboard.writeText(text);",
  "frontend/no-raw-random-uuid": "export const newId = () => crypto.randomUUID();",
  "frontend/no-unsafe-href":
    'export const W = ({label}) => <a href="javascript:alert(1)">{label}</a>;',
  "frontend/no-unsafe-target-blank":
    'export const W = ({label}) => <a href="https://example.com" target="_blank">{label}</a>;',
  "frontend/no-untranslated-ui":
    'export const W = () => <Text>Untranslated copy</Text>;',
  "frontend/timestamp-inputs-carry-their-offset":
    'export const W = () => <Input type="datetime-local" />;',
};

describe(
  "opt-out parity: every catalog opt_out spelling suppresses its own rule",
  () => {
    for (const entry of CATALOG_ENTRIES) {
      const optOut = entry.opt_out;
      if (entry.id === "frontend/escape-hatch") {
        it("frontend/escape-hatch declares no opt_out (governance is unwaivable)", () => {
          expect(optOut).toBeUndefined();
        });
        continue;
      }
      it(`${entry.id} declares its catalog-derived marker`, () => {
        const name = entry.id.slice("frontend/".length);
        expect(optOut).toBe(`// terp-allow-${name}: <reason>`);
      });
      const snippet = VIOLATION_SNIPPETS[entry.id];
      if (entry.id === "frontend/layout-contract") {
        // It needs the opt-in contract config; its marker behaviour is covered by
        // layouts.test.js with the same spelling.
        continue;
      }
      if (entry.id === "frontend/token-contrast") {
        // It reads the bootstrap's sheets from disk, which a one-line module snippet has none
        // of; its marker behaviour is covered by tokenContrast.test.js with the same spelling.
        continue;
      }
      // Any other rule without a snippet used to be skipped here in silence, which is
      // how two rules shipped with their opt-out parity never checked.
      it(`${entry.id} has a violating snippet here`, () => {
        expect(snippet, `add a VIOLATION_SNIPPETS entry for ${entry.id}`).toBeDefined();
      });
      if (snippet === undefined) continue;
      it(`${entry.id}'s declared marker suppresses its violation`, async () => {
        const marker = optOut.replace("<reason>", "recorded parity exception");
        // These snippets violate exactly one rule, so the suppressed result is
        // COMPLETELY clean — the marker waived its rule and nothing else remains.
        expect(await lintModuleSource(`${marker}\n${snippet}\n`)).toEqual([]);
        // ...and the same line without the marker does violate (the fixture is live).
        expect(await lintModuleSource(`${snippet}\n`)).toContain(entry.id);
      });
    }
  },
);
