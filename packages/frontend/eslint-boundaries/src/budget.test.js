import { spawn, spawnSync } from "node:child_process";
import { once } from "node:events";
import fs from "node:fs";
import path from "node:path";
import { text } from "node:stream/consumers";
import { fileURLToPath } from "node:url";

import { afterAll, afterEach, describe, expect, it } from "vitest";

import { checkBudget, countMarkers } from "./budget.js";

// The frontend analog of the backend budget-ratchet tests: actual `terp-allow-*` marker counts
// must match the checked-in escape-hatch-budget.json exactly — a rise, a drop, and an
// unbudgeted marker are each reported, and a missing/invalid budget fails closed.

const roots = [];
// A folder of this run's own: a mutation run plays several runs of this file side by side.
fs.mkdirSync("node_modules/.cache", { recursive: true });
const scratchRoot = fs.mkdtempSync(path.resolve("node_modules/.cache/terp-budget-tests-"));
afterAll(() => fs.rmSync(scratchRoot, { recursive: true, force: true }));
let rootCounter = 0;

function appRoot(files, budget) {
  const root = path.join(scratchRoot, `case-${rootCounter++}`);
  fs.rmSync(root, { recursive: true, force: true });
  fs.mkdirSync(root, { recursive: true });
  roots.push(root);
  for (const [relative, text] of Object.entries(files)) {
    const full = path.join(root, "src", "modules", relative);
    fs.mkdirSync(path.dirname(full), { recursive: true });
    fs.writeFileSync(full, text);
  }
  if (budget !== undefined) {
    fs.writeFileSync(path.join(root, "escape-hatch-budget.json"), budget);
  }
  return root;
}

function check(root) {
  return checkBudget(root, path.join(root, "escape-hatch-budget.json"));
}

const MARKED = "// terp-allow-token-styled-elements: measured host quirk\nexport const W = 1;\n";

afterEach(() => {
  for (const root of roots.splice(0)) {
    fs.rmSync(root, { recursive: true, force: true });
  }
});

describe("countMarkers", () => {
  it("counts markers per rule across the module surface", () => {
    const root = appRoot({ "a/x.tsx": MARKED, "b/y.tsx": MARKED });
    expect(countMarkers(root)).toEqual({ "terp-allow-token-styled-elements": 2 });
  });

  it("counts custom terp rule markers for the same budget ratchet", () => {
    const marked = "// terp-allow-no-unsafe-target-blank: vendor opener handshake\nexport const W = 1;\n";
    const root = appRoot({ "a/x.tsx": marked });
    expect(countMarkers(root)).toEqual({ "terp-allow-no-unsafe-target-blank": 1 });
  });

  it("governs localization markers across app source but ignores the generated client", () => {
    const root = appRoot({});
    const main = path.join(root, "src", "main.tsx");
    const generated = path.join(root, "src", "api", "schema.ts");
    fs.mkdirSync(path.dirname(generated), { recursive: true });
    fs.writeFileSync(
      main,
      "// terp-allow-no-untranslated-ui: product name is intentionally fixed\nexport const x = 1;\n",
    );
    fs.writeFileSync(generated, MARKED);
    expect(countMarkers(root)).toEqual({ "terp-allow-no-untranslated-ui": 1 });
  });

  it("counts markers in every source extension the lint holds, not only .ts/.tsx", () => {
    // The lint covers .mts/.cts/.js/.jsx/.mjs/.cjs under src (ADR 0175); a marker in one of
    // them waives a real finding, so the ratchet has to see it or it is an unbudgeted waiver.
    const files = Object.fromEntries(
      ["mts", "cts", "js", "jsx", "mjs", "cjs"].map((extension) => [`a/x.${extension}`, MARKED]),
    );
    const root = appRoot({ ...files, "a/notes.md": MARKED });
    expect(countMarkers(root)).toEqual({ "terp-allow-token-styled-elements": 6 });
  });

  it("is empty for an app with no source directory", () => {
    const root = path.join(scratchRoot, `case-${rootCounter++}`);
    fs.rmSync(root, { recursive: true, force: true });
    fs.mkdirSync(root, { recursive: true });
    roots.push(root);
    expect(countMarkers(root)).toEqual({});
  });
});

describe("checkBudget", () => {
  it("passes when usage matches the budget exactly", () => {
    const root = appRoot({ "a/x.tsx": MARKED }, '{ "terp-allow-token-styled-elements": 1 }');
    expect(check(root)).toEqual([]);
  });

  it("fails when a marker rose above its budget", () => {
    const root = appRoot(
      { "a/x.tsx": MARKED, "b/y.tsx": MARKED },
      '{ "terp-allow-token-styled-elements": 1 }',
    );
    expect(check(root).join("\n")).toMatch(/rose to 2/);
    // Terp Studio reads the marker and its count from these exact words to put the line to the
    // project's owner (its budget_requests.py): keep their shape, or change Studio with them.
    expect(check(root).join("\n")).toMatch(/marker 'terp-allow-token-styled-elements' rose to 2 \(budget 1\)/);
    expect(check(root).join("\n")).toMatch(/a person approves the line: terp guide escape_hatch_budget/);
  });

  it("fails when a marker dropped below its budget (lock in the win)", () => {
    const root = appRoot({}, '{ "terp-allow-token-styled-elements": 1 }');
    expect(check(root).join("\n")).toMatch(/dropped to 0/);
  });

  it("fails on an unbudgeted marker", () => {
    const root = appRoot({ "a/x.tsx": MARKED }, "{}");
    expect(check(root).join("\n")).toMatch(/unbudgeted marker/);
    // The shape Terp Studio reads (see the rise above): the marker, then how often it is used.
    expect(check(root).join("\n")).toMatch(/unbudgeted marker 'terp-allow-token-styled-elements' used 1 time\(s\)/);
    expect(check(root).join("\n")).toMatch(/a person approves the line: terp guide escape_hatch_budget/);
  });

  it("fails closed on a missing budget file", () => {
    const root = appRoot({ "a/x.tsx": MARKED });
    expect(check(root).join("\n")).toMatch(/budget file not found/);
  });

  it("fails closed on invalid budget JSON", () => {
    const root = appRoot({}, "not json");
    expect(check(root).join("\n")).toMatch(/not valid JSON/);
  });

  it("fails closed on a non-object budget", () => {
    const root = appRoot({}, '["terp-allow-x"]');
    expect(check(root).join("\n")).toMatch(/must be a JSON object/);
  });

  it("refuses a marker or budget key that names no governed rule", () => {
    // A typo, a stale name, or the governance rule's own name can never be
    // budgeted into legitimacy — refused on both sides of the ledger.
    const marked = "// terp-allow-made-up-rule: stale\nexport const W = 1;\n";
    const root = appRoot(
      { "a/x.tsx": marked },
      '{ "terp-allow-made-up-rule": 1, "terp-allow-escape-hatch": 1 }',
    );
    const problems = check(root).join("\n");
    expect(problems).toMatch(/'terp-allow-made-up-rule' names no rule with a governed opt-out/);
    expect(problems).toMatch(/'terp-allow-escape-hatch' names no rule with a governed opt-out/);
  });

  it("does not count marker-shaped text inside a string literal", () => {
    const viaString = 'export const doc = "// terp-allow-token-styled-elements: in a string";\n';
    const root = appRoot({ "a/x.tsx": viaString }, "{}");
    expect(countMarkers(root)).toEqual({});
    expect(check(root)).toEqual([]);
  });

  it("surfaces an expired review-by date on the marker's own file:line", () => {
    // The spec's escape-hatch contract: a reason MAY carry review-by:<YYYY-MM-DD>;
    // a toolchain SHOULD surface expired dates — so a long-lived opt-out is
    // re-justified on schedule instead of staying silently eternal.
    const marked =
      "// terp-allow-token-styled-elements: host quirk owner:web ticket:APP-9 review-by:2026-01-31\n" +
      "export const W = 1;\n";
    const root = appRoot({ "a/x.tsx": marked }, '{ "terp-allow-token-styled-elements": 1 }');
    const budgetPath = path.join(root, "escape-hatch-budget.json");
    const problems = checkBudget(root, budgetPath, new Date("2026-02-01T12:00:00Z"));
    expect(problems).toHaveLength(1);
    expect(problems[0]).toMatch(/'terp-allow-token-styled-elements' at src\/modules\/a\/x\.tsx:1/);
    expect(problems[0]).toMatch(/review-by:2026-01-31/);
    expect(problems[0]).toMatch(/re-justify/);
    // Due today = not yet passed; a future date is simply fine.
    expect(checkBudget(root, budgetPath, new Date("2026-01-31T23:59:00Z"))).toEqual([]);
  });

  it("treats review-by as a convention, not a gate", () => {
    // Reasons without the token are never rejected (the spec's MUST NOT), and
    // a malformed date is not a well-formed token — neither fires, ever.
    const marked =
      "// terp-allow-token-styled-elements: no token here\nexport const A = 1;\n";
    const broken =
      "// terp-allow-token-styled-elements: review-by:2020-13-45 broken\n" +
      "// terp-allow-token-styled-elements: review-by:someday prose\n" +
      "export const B = 1;\n";
    const root = appRoot(
      { "a/x.tsx": marked, "b/y.tsx": broken },
      '{ "terp-allow-token-styled-elements": 3 }',
    );
    const budgetPath = path.join(root, "escape-hatch-budget.json");
    expect(checkBudget(root, budgetPath, new Date("2030-01-01T00:00:00Z"))).toEqual([]);
  });
});

describe("terp-boundaries-budget --format json (the findings envelope)", () => {
  const BUDGET_BIN = fileURLToPath(new URL("./budget.js", import.meta.url));

  function runBin(root, args = []) {
    return spawnSync(process.execPath, [BUDGET_BIN, ...args], { cwd: root, encoding: "utf8" });
  }

  it("attributes drift to frontend/escape-hatch on stdout; humans keep stderr", () => {
    const root = appRoot({ "a/x.tsx": MARKED }, "{}");
    const run = runBin(root, ["--format", "json"]);
    expect(run.status).toBe(1);
    const envelope = JSON.parse(run.stdout);
    expect(envelope.terp_findings).toBe(1);
    expect(envelope.tool).toBe("terp-boundaries-budget");
    expect(envelope.rules).toEqual(["frontend/escape-hatch"]);
    expect(envelope.findings).toHaveLength(1);
    expect(envelope.findings[0].rule).toBe("frontend/escape-hatch");
    expect(envelope.findings[0].path).toBe("escape-hatch-budget.json");
    expect(envelope.findings[0].message).toMatch(/unbudgeted marker/);
    expect(envelope.ok).toBe(false);
    expect(run.stderr).toMatch(/unbudgeted marker/);
  });

  it("publishes an empty findings list when the budget matches (exit 0)", () => {
    const root = appRoot({ "a/x.tsx": MARKED }, '{ "terp-allow-token-styled-elements": 1 }');
    const run = runBin(root, ["--format", "json"]);
    expect(run.status).toBe(0);
    const envelope = JSON.parse(run.stdout);
    expect(envelope.rules).toEqual(["frontend/escape-hatch"]);
    expect(envelope.findings).toEqual([]);
    // The version marker stays 1 on a clean run — `ok` is what says it passed.
    expect(envelope.terp_findings).toBe(1);
    expect(envelope.ok).toBe(true);
  });

  it("still reads a positional budget path alongside the flag", () => {
    const root = appRoot({ "a/x.tsx": MARKED });
    fs.writeFileSync(path.join(root, "other-budget.json"), "{}");
    const run = runBin(root, ["--format", "json", "other-budget.json"]);
    expect(run.status).toBe(1);
    expect(JSON.parse(run.stdout).findings[0].path).toBe("other-budget.json");
  });

  it("writes every problem and the whole envelope however late they are read", async () => {
    // Node drops what a pipe has not taken yet when a program calls process.exit. Atomics.wait
    // stops this process, the reader, so the program finds a full pipe.
    const names = Array.from({ length: 8000 }, (_, index) => `terp-allow-no-such-rule-${index}`);
    const root = appRoot({}, JSON.stringify(Object.fromEntries(names.map((name) => [name, 1]))));
    const bin = spawn(process.execPath, [BUDGET_BIN, "--format", "json"], { cwd: root });
    const ended = Promise.all([text(bin.stdout), text(bin.stderr), once(bin, "close")]);
    Atomics.wait(new Int32Array(new SharedArrayBuffer(4)), 0, 0, 1000);
    const [stdout, stderr, [code]] = await ended;
    expect(code).toBe(1);
    expect(stderr.trimEnd().split("\n")).toHaveLength(names.length);
    expect(JSON.parse(stdout).findings).toHaveLength(names.length);
  });

  it("refuses an unsupported format (fail closed, exit 2)", () => {
    const root = appRoot({}, "{}");
    const run = runBin(root, ["--format", "yaml"]);
    expect(run.status).toBe(2);
    expect(run.stderr).toMatch(/unsupported --format/);
  });
});
