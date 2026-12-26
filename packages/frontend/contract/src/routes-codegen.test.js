import { spawn, spawnSync } from "node:child_process";
import { once } from "node:events";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { text } from "node:stream/consumers";
import { fileURLToPath } from "node:url";

import { afterEach, describe, expect, it } from "vitest";

import {
  canonicalPath,
  extractRoutes,
  generateRouteTable,
  moduleFiles,
  paramNamesOf,
  renderRouteTable,
  run,
} from "./routes-codegen.js";

// The route-types generator (ADR 0092): it turns manifest route literals into the
// declaration file that makes a wrong path or param name a typecheck error. Its two
// contracts are determinism (a committed artifact that drift-checks) and failing closed
// (never emit a partial table, because a missing route reads as a *wrong* route).

const temporaries = [];

afterEach(() => {
  for (const directory of temporaries.splice(0)) {
    fs.rmSync(directory, { recursive: true, force: true });
  }
});

/** An app tree with one module per entry: `{ notes: "<module.tsx source>" }`. */
function appWithModules(modules) {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), "terp-routes-"));
  temporaries.push(root);
  for (const [name, source] of Object.entries(modules)) {
    const directory = path.join(root, "src", "modules", name);
    fs.mkdirSync(directory, { recursive: true });
    fs.writeFileSync(path.join(directory, "module.tsx"), source, "utf8");
  }
  return root;
}

function manifest(routes) {
  return [
    'import { defineModuleManifest } from "@terpjs/contract";',
    "export const manifest = defineModuleManifest({",
    '  name: "x",',
    `  routes: [${routes}],`,
    "});",
  ].join("\n");
}

describe("param extraction from a path", () => {
  it("reads both dialects and canonicalises to the manifest spelling", () => {
    expect(paramNamesOf("/records/:recordId")).toEqual(["recordId"]);
    expect(paramNamesOf("/records/$recordId")).toEqual(["recordId"]);
    expect(paramNamesOf("/spaces/:spaceId/items/:itemId")).toEqual(["spaceId", "itemId"]);
    expect(paramNamesOf("/records")).toEqual([]);
    // The packaged admin manifest uses the TanStack spelling; the table is keyed the
    // stack-agnostic way, so both spellings land on one key.
    expect(canonicalPath("/admin/users/$userId")).toBe("/admin/users/:userId");
    expect(canonicalPath("/records/:recordId")).toBe("/records/:recordId");
  });
});

describe("extraction from a module manifest", () => {
  it("reads every route path a manifest declares", () => {
    const { routes, problems } = extractRoutes(
      manifest('{ path: "/records", view: "List" }, { path: "/records/:recordId", view: "Detail" }'),
      "module.tsx",
    );
    expect(problems).toEqual([]);
    expect(routes.map((route) => route.path)).toEqual(["/records", "/records/:recordId"]);
  });

  it("reads a manifest declared as a property value, not only `export const manifest`", () => {
    // The packaged admin area's shape: defineModuleManifest(...) inside an object literal.
    const { routes, problems } = extractRoutes(
      [
        'import { defineModuleManifest } from "@terpjs/contract";',
        "export const adminModule = {",
        '  manifest: defineModuleManifest({ name: "a", routes: [{ path: "/admin", view: "Hub" }] }),',
        "};",
      ].join("\n"),
      "module.tsx",
    );
    expect(problems).toEqual([]);
    expect(routes.map((route) => route.path)).toEqual(["/admin"]);
  });

  it("refuses a path that is not a plain string literal, naming file and line", () => {
    const { routes, problems } = extractRoutes(
      manifest("{ path: `/records/${base}`, view: \"List\" }"),
      "src/modules/records/module.tsx",
    );
    expect(routes.map((route) => route.path)).toEqual([]);
    expect(problems).toHaveLength(1);
    expect(problems[0]).toContain("src/modules/records/module.tsx:4");
    expect(problems[0]).toContain("not a plain string literal");
  });

  it("refuses a spread route and a non-literal routes array", () => {
    const spread = extractRoutes(manifest("...shared"), "module.tsx");
    expect(spread.problems[0]).toContain("not an object literal");

    const dynamic = extractRoutes(
      [
        'import { defineModuleManifest } from "@terpjs/contract";',
        "export const manifest = defineModuleManifest({ name: \"x\", routes: buildRoutes() });",
      ].join("\n"),
      "module.tsx",
    );
    expect(dynamic.problems[0]).toContain("not an array literal");
  });

  it("refuses a module slot with no manifest call at all", () => {
    const { problems } = extractRoutes("export const views = {};", "module.tsx");
    expect(problems[0]).toContain("no defineModuleManifest");
  });

  it("refuses a route with no path", () => {
    const { problems } = extractRoutes(manifest('{ view: "List" }'), "module.tsx");
    expect(problems[0]).toContain("declares no `path`");
  });
});

describe("rendering the declaration file", () => {
  it("is deterministic: deduped, sorted, LF-only, one trailing newline", () => {
    const first = renderRouteTable([{ path: "/b", search: [] }, { path: "/a", search: [] }, { path: "/b", search: [] }]);
    const second = renderRouteTable([{ path: "/b", search: [] }, { path: "/b", search: [] }, { path: "/a", search: [] }]);
    expect(first).toBe(second);
    expect(first).not.toContain("\r");
    expect(first.endsWith("}\n")).toBe(true);
    expect(first.indexOf('"/a"')).toBeLessThan(first.indexOf('"/b"'));
  });

  it("types a parameterised route's params and leaves a paramless route empty", () => {
    const rendered = renderRouteTable([{ path: "/records/:recordId", search: [] }, { path: "/records", search: [] }, { path: "/s/:a/i/:b", search: [] }]);
    expect(rendered).toContain('"/records": Record<never, never>;');
    expect(rendered).toContain('"/records/:recordId": { recordId: string };');
    expect(rendered).toContain('"/s/:a/i/:b": { a: string; b: string };');
  });

  it("augments the react-core table so the app's own types pick it up", () => {
    const rendered = renderRouteTable([{ path: "/", search: [] }]);
    expect(rendered).toContain('declare module "@terpjs/react-core"');
    expect(rendered).toContain("interface TerpRouteTable");
    // A module augmentation only applies from a file that IS a module.
    expect(rendered).toContain('import "@terpjs/react-core";');
  });
});

describe("declared query-string keys", () => {
  it("reads a route's search keys, and defaults to none", () => {
    const { routes, problems } = extractRoutes(
      manifest(
        '{ path: "/records", view: "List", search: ["status", "page"] }, ' +
          '{ path: "/records/:recordId", view: "Detail" }',
      ),
      "module.tsx",
    );
    expect(problems).toEqual([]);
    expect(routes).toEqual([
      { path: "/records", search: ["status", "page"] },
      { path: "/records/:recordId", search: [] },
    ]);
  });

  it("refuses keys that cannot be read statically, naming file and line", () => {
    // Held to the same standard as `path`: a key list assembled at runtime would emit a
    // table missing a key, which turns a real navigation into a type error.
    const spread = extractRoutes(
      manifest('{ path: "/r", view: "L", search: [...FILTERS] }'),
      "module.tsx",
    );
    expect(spread.problems.join("\n")).toMatch(/search` key is not a plain string literal/);

    const dynamic = extractRoutes(
      manifest('{ path: "/r", view: "L", search: FILTERS }'),
      "module.tsx",
    );
    expect(dynamic.problems.join("\n")).toMatch(/search` is not an array literal/);
    expect(dynamic.problems[0]).toMatch(/^module\.tsx:4:/);
  });

  it("refuses a key that is not a plain identifier, because it cannot be a typed property", () => {
    const { problems } = extractRoutes(
      manifest('{ path: "/r", view: "L", search: ["not-an-identifier"] }'),
      "module.tsx",
    );
    expect(problems.join("\n")).toMatch(/is not a plain identifier/);
  });

  it("emits a second table keyed only for routes that declare keys", () => {
    const rendered = renderRouteTable([
      { path: "/records", search: ["status"] },
      { path: "/records/:recordId", search: [] },
    ]);
    expect(rendered).toContain('    "/records": Record<never, never>;');
    expect(rendered).toContain("  interface TerpRouteSearchTable {");
    expect(rendered).toContain('    "/records": { status?: string };');
    // The route that declares no keys is absent from the SEARCH table (it is of course
    // present in the params table above), so passing `search` to it stays a typecheck
    // error rather than accepting anything.
    const searchTable = rendered.slice(rendered.indexOf("interface TerpRouteSearchTable"));
    expect(searchTable).not.toContain("/records/:recordId");
  });

  it("omits the search table entirely when no route declares a key", () => {
    // An app that declares none gets exactly the file it had before route search existed
    // — and no empty interface for its own linter to complain about.
    const rendered = renderRouteTable([{ path: "/records", search: [] }]);
    expect(rendered).not.toContain("TerpRouteSearchTable");
  });

  it("unions the keys when two manifests mount one path", () => {
    const rendered = renderRouteTable([
      { path: "/shared", search: ["b"] },
      { path: "/shared", search: ["a", "b"] },
    ]);
    expect(rendered).toContain('    "/shared": { a?: string; b?: string };');
  });

  it("keys the search table by the canonical spelling, like the params table", () => {
    const rendered = renderRouteTable([{ path: "/admin/users/$userId", search: ["q"] }]);
    expect(rendered).toContain('    "/admin/users/:userId": { q?: string };');
  });
});

describe("generating across an app's module slots", () => {
  it("merges every slot and dedupes a path two modules claim", () => {
    const root = appWithModules({
      home: manifest('{ path: "/", view: "Home" }'),
      notes: manifest('{ path: "/", view: "NotesList" }, { path: "/notes/:noteId", view: "Note" }'),
    });
    const rendered = generateRouteTable(path.join(root, "src", "modules"));
    expect(rendered.match(/"\/":/g)).toHaveLength(1);
    expect(rendered).toContain('"/notes/:noteId": { noteId: string };');
  });

  it("refuses the whole run when any one slot resists static reading", () => {
    const root = appWithModules({
      good: manifest('{ path: "/good", view: "G" }'),
      bad: manifest("{ path: ROUTES.bad, view: \"B\" }"),
    });
    expect(() => generateRouteTable(path.join(root, "src", "modules"))).toThrow(
      /refused to emit a partial route table/,
    );
  });

  it("refuses an app with no module slots rather than emitting an empty table", () => {
    const root = appWithModules({});
    expect(() => generateRouteTable(path.join(root, "src", "modules"))).toThrow(/No module slots/);
  });

  it("finds module.ts as well as module.tsx, in a stable order", () => {
    const root = appWithModules({ b: manifest('{ path: "/b", view: "B" }') });
    const plain = path.join(root, "src", "modules", "a");
    fs.mkdirSync(plain, { recursive: true });
    fs.writeFileSync(path.join(plain, "module.ts"), manifest('{ path: "/a", view: "A" }'), "utf8");
    expect(moduleFiles(path.join(root, "src", "modules")).map((file) => path.basename(path.dirname(file)))).toEqual(["a", "b"]);
  });
});

describe("the CLI's write and --check modes", () => {
  it("writes the table, then reports it unchanged on a second run", () => {
    const root = appWithModules({ home: manifest('{ path: "/", view: "Home" }') });
    const messages = [];
    const log = (message) => messages.push(message);

    expect(run([], { cwd: root, log })).toBe(0);
    const written = fs.readFileSync(path.join(root, "src", "routes.gen.d.ts"), "utf8");
    expect(written).toContain('"/": Record<never, never>;');
    expect(messages[0]).toContain("wrote");

    expect(run([], { cwd: root, log })).toBe(0);
    expect(messages[1]).toContain("unchanged");
  });

  it("--check passes on a current file and refuses a stale or missing one, with the fix", () => {
    const root = appWithModules({ home: manifest('{ path: "/", view: "Home" }') });
    const messages = [];
    const log = (message) => messages.push(message);

    // Missing: the app never generated.
    expect(run(["--check"], { cwd: root, log })).toBe(1);
    expect(messages.at(-1)).toContain("missing");
    expect(messages.at(-1)).toContain("run routes");

    run([], { cwd: root, log: () => {} });
    expect(run(["--check"], { cwd: root, log })).toBe(0);
    expect(messages.at(-1)).toContain("is current");

    // Stale: a manifest gained a route after the last generate.
    fs.writeFileSync(
      path.join(root, "src", "modules", "home", "module.tsx"),
      manifest('{ path: "/", view: "Home" }, { path: "/late/:lateId", view: "Late" }'),
      "utf8",
    );
    expect(run(["--check"], { cwd: root, log })).toBe(1);
    expect(messages.at(-1)).toContain("stale");
  });

  it("the shipped bin actually runs the generator (a bin that no-ops would fake every check)", () => {
    // Regression guard for a real bug: the module used to self-execute behind an
    // `import.meta.url === process.argv[1]` guard, which does NOT hold when npm invokes
    // the bin through its shim — so `terp-routes --check` did nothing and exited 0. A
    // drift check that passes because it never ran is worse than no check, and only
    // spawning the actual executable can catch it.
    const bin = path.resolve(fileURLToPath(new URL(".", import.meta.url)), "..", "bin", "terp-routes.js");
    const root = appWithModules({ home: manifest('{ path: "/", view: "Home" }') });

    const written = spawnSync(process.execPath, [bin], { cwd: root, encoding: "utf8" });
    expect(written.status).toBe(0);
    expect(written.stdout).toContain("wrote");
    expect(fs.existsSync(path.join(root, "src", "routes.gen.d.ts"))).toBe(true);

    const current = spawnSync(process.execPath, [bin, "--check"], { cwd: root, encoding: "utf8" });
    expect(current.status).toBe(0);
    expect(current.stdout).toContain("is current");

    // And it reports a real drift with a non-zero exit, not a silent pass.
    fs.writeFileSync(
      path.join(root, "src", "modules", "home", "module.tsx"),
      manifest('{ path: "/", view: "Home" }, { path: "/added/:addedId", view: "Added" }'),
      "utf8",
    );
    const stale = spawnSync(process.execPath, [bin, "--check"], { cwd: root, encoding: "utf8" });
    expect(stale.status).toBe(1);
    expect(stale.stdout).toContain("stale");

    // A manifest it cannot read statically exits 2 and names the file.
    fs.writeFileSync(
      path.join(root, "src", "modules", "home", "module.tsx"),
      manifest("{ path: ROUTES.home, view: \"Home\" }"),
      "utf8",
    );
    const refused = spawnSync(process.execPath, [bin], { cwd: root, encoding: "utf8" });
    expect(refused.status).toBe(2);
    expect(refused.stderr).toContain("refused to emit a partial route table");
  });

  it("the shipped bin names every route it cannot read however late its output is read", async () => {
    // Node drops what a pipe has not taken yet when a program calls process.exit. Atomics.wait
    // stops this process, the reader, so the program finds a full pipe.
    const bin = path.resolve(fileURLToPath(new URL(".", import.meta.url)), "..", "bin", "terp-routes.js");
    const count = 5000;
    const root = appWithModules({ home: manifest('{ path: ROUTES.home, view: "Home" }, '.repeat(count)) });
    const refused = spawn(process.execPath, [bin], { cwd: root });
    const ended = Promise.all([text(refused.stderr), once(refused, "close")]);
    Atomics.wait(new Int32Array(new SharedArrayBuffer(4)), 0, 0, 1000);
    const [stderr, [code]] = await ended;
    expect(code).toBe(2);
    expect(stderr.match(/src\/modules\/home\/module\.tsx/g)).toHaveLength(count);
  });

  it("honours --out and --modules-dir, and refuses an unknown argument", () => {
    const root = appWithModules({ home: manifest('{ path: "/", view: "Home" }') });
    expect(run(["--out", "types/routes.d.ts", "--modules-dir", "src/modules"], { cwd: root, log: () => {} })).toBe(0);
    expect(fs.existsSync(path.join(root, "types", "routes.d.ts"))).toBe(true);
    expect(() => run(["--nope"], { cwd: root, log: () => {} })).toThrow(/unknown argument/);
  });
});

describe("path parameter contracts", () => {
  it("generates checked types for each kind and fails on stale kinds", () => {
    const cwd = appWithModules({ logs: manifest(
      '{ path: "/logs/$accountId/:year/:key/:title", params: { accountId: "uuid", year: "integer", key: "slug", title: "string" } }',
    ) });
    const options = { cwd, log: () => {} };
    expect(run(["--require-params"], options)).toBe(0);
    const out = path.join(cwd, "src/routes.gen.d.ts");
    const table = fs.readFileSync(out, "utf8");
    for (const kind of ["uuid", "integer", "slug", "string"]) {
      expect(table).toContain(`import("@terpjs/contract").RouteParam<"${kind}">`);
    }
    expect(run(["--require-params", "--check"], options)).toBe(0);
    fs.writeFileSync(out, table.replace('"uuid"', '"slug"'));
    expect(run(["--check"], options)).toBe(1);
  });

  it("inspects legacy names without editing files or treating names as types", () => {
    const cwd = appWithModules({ books: manifest('{path:"/books/:bookId/:partIndex"}') });
    const messages = [];
    const options = { cwd, log: (message) => messages.push(message) };
    expect(run(["--require-params", "--inspect"], options)).toBe(0);
    expect(messages.join("\n")).toMatch(/suggested.*bookId.*uuid.*partIndex/);
    expect(messages.join("\n")).toContain("Review partIndex");
    expect(fs.existsSync(path.join(cwd, "src/routes.gen.d.ts"))).toBe(false);
    expect(() => run(["--require-params"], options)).toThrow(/needs params/);
    expect(() => run(["--check", "--inspect"], options)).toThrow(/separately/);
    expect(run([], options)).toBe(0);
  });

  it("asks a declaration of new routes, and leaves those that the committed table has without one", () => {
    const old = manifest('{path:"/kits/:kitId"}, {path:"/parts/$partId/:year"}');
    const cwd = appWithModules({ kits: old });
    const messages = [];
    const options = { cwd, log: (message) => messages.push(message) };
    // An app that has its routes from before, and then takes the new script.
    expect(run([], options)).toBe(0);
    expect(run(["--require-params", "--check"], options)).toBe(0);
    expect(messages.at(-1)).toContain("without declared params: /kits/:kitId, /parts/:partId/:year");
    expect(run(["--require-params"], options)).toBe(0);

    const file = path.join(cwd, "src/modules/kits/module.tsx");
    const write = (routes) => fs.writeFileSync(file, manifest(routes));
    write('{path:"/kits/:kitId"}, {path:"/bins/:binId"}');
    const refusal = () => run(["--require-params"], options);
    expect(refusal).toThrow(/module\.tsx  \/bins\/:binId needs params for binId/);
    expect(refusal).toThrow(/npm --prefix frontend run routes -- --inspect/);
    expect(refusal).not.toThrow(/kits\/:kitId|partial route table/);
    // A formatter that went over the table changes no route in it.
    const table = path.join(cwd, "src/routes.gen.d.ts");
    const made = fs.readFileSync(table, "utf8");
    fs.writeFileSync(table, made
      .replace('    "/kits/:kitId": { kitId: string };', "\t'/kits/:kitId': {\r\n\t\tkitId: string\r\n\t}"));
    write('{path:"/kits/:kitId"}, {path:"/parts/$partId/:year"}');
    expect(run(["--require-params"], options)).toBe(0);
    expect(fs.readFileSync(table, "utf8")).toBe(made);
    // Another name for the parameter is a new route, and a declared one cannot go back.
    write('{path:"/kits/:id"}');
    expect(refusal).toThrow(/needs params for id/);
    write('{path:"/kits/:kitId",params:{kitId:"uuid"}}');
    expect(run(["--require-params"], options)).toBe(0);
    expect(messages.at(-1)).not.toContain("without declared params");
    write('{path:"/kits/:kitId"}');
    expect(refusal).toThrow(/needs params for kitId/);
  });

  it.each([
    'params: {}', 'params: { other: "uuid" }', 'params: { id: "index" }',
    'params: { id: "uuid", id: "string" }', 'params: { id: kind }', 'params: { ...keys }',
    'params: keys', 'params', 'params: { id: "uuid" }, ...more', '["params"]: { id: "uuid" }',
  ])("rejects ambiguous declarations with a location (%s)", (declaration) => {
    const input = manifest(`{ path: "/r/:id", ${declaration} }`);
    const result = extractRoutes(input, "bad.tsx");
    expect(result.problems.join("")).toMatch(/bad.tsx:\d+/);
    expect(result.routes).toEqual([]);
  });

  it("refuses a view for other values on a route that declares no kinds, for it would never open", () => {
    const { routes, problems } = extractRoutes(manifest('{ path: "/r/:id", view: "R", invalidParamsView: "Older" }'), "bad.tsx");
    expect(problems).toEqual([expect.stringMatching(/^bad\.tsx:\d+: .*\/r\/:id.*invalidParamsView.*params/)]);
    expect(routes).toEqual([]);
    expect(extractRoutes(manifest('{ path: "/r/:id", view: "R", params: { id: "uuid" }, invalidParamsView: "Older" }'), "good.tsx").problems).toEqual([]);
  });

  it("refuses conflicting declarations across both path spellings", () => {
    expect(() => renderRouteTable([
      { path: "/r/:id", params: { id: "integer" } }, { path: "/r/$id" },
    ])).toThrow(/Conflicting/);
  });

  it("catches ambiguous destinations even when the keys have different names", () => {
    const byId = { path: "/kits/:id", params: { id: "uuid" } };
    const byKey = { path: "/Kits/$key/", params: { key: "slug" } };
    expect(() => renderRouteTable([byId, byKey])).toThrow(/Conflicting.*kits.*Kits/);
    expect(() => renderRouteTable([{ path: byKey.path }, byId])).toThrow(/Conflicting/);
    expect(() => renderRouteTable([byId, { path: byKey.path }])).toThrow(/Conflicting/);
    expect(() => renderRouteTable([{ path: byId.path }, { path: byKey.path }])).not.toThrow();
    expect(() => renderRouteTable([byId, { path: "/kits/new" }])).not.toThrow();
  });

  it("checks candidate modules with the receiving app's policy", () => {
    const cwd = appWithModules({ home: manifest('{path:"/"}') });
    const file = path.join(cwd, "incoming.tsx");
    const check = () => run(["--require-params", "--check-add", file], { cwd });
    fs.writeFileSync(file, manifest('{path:"/orders/:id"}'));
    expect(check).toThrow(/needs params/);
    fs.writeFileSync(file, manifest('{path:"/orders/:id",params:{id:"integer"}}'));
    expect(check()).toBe(0);
  });

  it("asks it of the module that comes in, and not of the routes the app has", () => {
    const cwd = appWithModules({ kits: manifest('{path:"/kits/:kitId"}') });
    const file = path.join(cwd, "incoming.tsx");
    fs.writeFileSync(file, manifest('{path:"/orders/:id",params:{id:"integer"}}'));
    expect(run(["--require-params", "--check-add", file], { cwd })).toBe(0);
    fs.writeFileSync(file, manifest('{path:"/orders/:id"}'));
    expect(() => run(["--require-params", "--check-add", file], { cwd })).toThrow(/orders\/:id needs params for id/);
  });
});

describe("checking a module before adding its source", () => {
  function check(installed, incoming) {
    const cwd = appWithModules({ home: manifest(installed) });
    const target = path.join(cwd, "incoming.tsx");
    fs.writeFileSync(target, 'throw new Error("never import the candidate");\n' + manifest(incoming));
    const status = run(["--check-add", target], { cwd });
    expect(fs.existsSync(path.join(cwd, "src/routes.gen.d.ts"))).toBe(false);
    return status;
  }

  it("checks paths without running incoming code or writing a route table", () => {
    expect(check('{path:"/"}', '{path:"/notes"}')).toBe(0);
  });

  it.each([
    ["/", "/"],
    ["/projects/:id", "/projects/$projectId"],
    ["/notes/", "/notes"],
  ])("rejects a second owner of %s and names the existing manifest", (current, added) => {
    expect(() => check(`{path:"${current}"}`, `{path:"${added}"}`)).toThrow(/already.*home/);
  });

  it("refuses an unreadable route on either side", () => {
    expect(() => check('{path:"/"}', "{path:computed}")).toThrow(/plain string/);
    expect(() => check("{path:computed}", '{path:"/"}')).toThrow(/plain string/);
    expect(() => check('{path:"/"}', '{path:"/notes"},{path:"/notes"}')).toThrow(/already/);
  });
});
