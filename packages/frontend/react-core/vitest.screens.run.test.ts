// `frontend-screens` for real: a small app in a folder of its own, with this package in its node_modules
// as npm puts it there, opened by a Vitest of its own on an API of the test (ADR 0257). Here is held
// what only the entry, `screens.tsx`, and the configuration beside this file do.
import { spawn } from "node:child_process";
import { cpSync, existsSync, mkdirSync, mkdtempSync, readdirSync, readFileSync, rmSync, symlinkSync, writeFileSync } from "node:fs";
import { createServer, type Server } from "node:http";
import type { AddressInfo } from "node:net";
import { tmpdir } from "node:os";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

import { afterEach, beforeEach, expect, it, vi } from "vitest";

import type { Found } from "./src/screens/openScreens";

const here = dirname(fileURLToPath(import.meta.url));
const installed = join(here, "../../../node_modules");

let app: string;
let api: Server;
let other: Server;
/** What reached the other server, which stands for another host. */
let reached: string[];

const listen = (server: Server) => new Promise<number>((ready) => {
  server.listen(0, "127.0.0.1", () => ready((server.address() as AddressInfo).port));
});

beforeEach(() => {
  app = mkdtempSync(join(tmpdir(), "terp-screens-app-"));
  reached = [];
  other = createServer((request, answer) => {
    reached.push(request.url!);
    answer.end();
  });
  api = createServer((request, answer) => {
    const me = request.url!.startsWith("/api/v1/me");
    answer.writeHead(me ? 200 : 404, { "content-type": "application/json" });
    answer.end(JSON.stringify(me ? { id: "1", email: "admin@example.com", role_rank: 30, role_name: "admin", permissions: [] } : {}));
  });
});

afterEach(() => {
  api.close();
  other.close();
  rmSync(app, { recursive: true });
});

function write(files: Record<string, string>): void {
  for (const [name, text] of Object.entries(files)) {
    mkdirSync(dirname(join(app, name)), { recursive: true });
    writeFileSync(join(app, name), text);
  }
}

/** Start Vitest in the app as the check does, its standard input held open. */
async function start(files: Record<string, string>, given: object = {}) {
  for (const name of readdirSync(installed).filter((one) => one !== "@terpjs" && !one.startsWith("."))) {
    mkdirSync(join(app, "node_modules"), { recursive: true });
    symlinkSync(join(installed, name), join(app, "node_modules", name), "dir");
  }
  for (const name of ["react-core", "contract"]) {
    cpSync(join(here, "..", name), join(app, "node_modules/@terpjs", name), {
      recursive: true, filter: (path) => !path.startsWith(join(here, "..", name, "node_modules")),
    });
  }
  const screens = {
    port: await listen(api), token: "t", rows: [], limit: 60_000, page: files["index.html"], ...given,
  };
  write({
    "package.json": '{"type":"module"}',
    "vite.config.ts": 'import react from "@vitejs/plugin-react";\nexport default { plugins: [react()] };',
    "given.json": JSON.stringify({ report: join(app, "report.json"), cache: join(app, "cache"), screens }),
    ...files,
  });
  const vitest = spawn(process.execPath, [
    join(installed, "vitest/vitest.mjs"), "run", "--config", "node_modules/@terpjs/react-core/vitest.screens.config.ts",
  ], { cwd: app, env: { ...process.env, TERP_SCREENS: join(app, "given.json"), NO_COLOR: "1" }, stdio: ["pipe", "pipe", "pipe"] });
  let said = "";
  for (const stream of [vitest.stdout, vitest.stderr]) stream.on("data", (text) => { said += String(text); });
  const ended = new Promise<number | null>((end) => vitest.on("exit", end));
  return { vitest, ended, said: () => said };
}

/** Run the check's test over the app of *files*, and read what it found from Vitest's report. */
async function open(files: Record<string, string>, given: object = {}): Promise<Found> {
  const { ended, said } = await start(files, given);
  await ended;
  expect(existsSync(join(app, "report.json")), said()).toBe(true);
  const [file] = JSON.parse(readFileSync(join(app, "report.json"), "utf8")).testResults;
  expect(file.assertionResults[0]?.meta?.terpScreens, file.message || said()).toBeDefined();
  return file.assertionResults[0].meta.terpScreens;
}

/** A package of ES modules that imports a style sheet, as a build takes it and Node does not. */
const GRID = {
  "node_modules/grid-lib/package.json": '{"name":"grid-lib","version":"1.0.0","type":"module","exports":"./index.js"}',
  "node_modules/grid-lib/grid.css": ".grid{}",
  "node_modules/grid-lib/index.js": `import "./grid.css";
import http from "node:http";
export const ask = (address) => new Promise((come, fail) => { http.get(address, come).on("error", fail); });
`,
};
/** Packages with a build for browsers, of which Node takes the other one: by a file, and by a condition. */
const WRITER = {
  "node_modules/writer/package.json": '{"name":"writer","version":"1.0.0","type":"module","main":"./index.js","browser":{"./index.js":"./web.js"}}',
  "node_modules/writer/index.js": 'export const write = () => { throw new Error("This is for the web."); };\n',
  "node_modules/writer/web.js": 'export const write = () => "written";\n',
  "node_modules/reader/package.json": '{"name":"reader","version":"1.0.0","type":"module","exports":{".":{"import":{"browser":"./web.js","default":"./index.js"}}}}',
  "node_modules/reader/index.js": 'export const read = () => { throw new Error("This is for the web too."); };\n',
  "node_modules/reader/web.js": 'export const read = () => "read";\n',
};
const PAGE = '<!doctype html><html lang="nl"><head><meta name="look" content="calm"></head><body><div id="root"></div><script type="module" src="./src/main.tsx"></script></body></html>';

const main = (screens: Record<string, string>, more = ""): string => `import { Page, renderTerpApp } from "@terpjs/react-core";
import { useEffect, useState } from "react";
${more}
const views = {
${Object.values(screens).map((body, number) => `  V${number}: () => { ${body} return <Page title="V${number}">Text</Page>; },`).join("\n")}
};
const routes = ${JSON.stringify(Object.keys(screens).map((path, number) => ({ path, view: `V${number}` })))};
renderTerpApp({ title: "Desk", adminArea: false, modules: { "./modules/desk/module.tsx": { manifest: { name: "desk", routes, nav: [] }, views } } });
`;

it("hears what a screen leaves unhandled, what jsdom cannot do, and a connection of Node's own", async () => {
  const address = `http://127.0.0.1:${await listen(other)}/beat`;
  const found = await open({
    ...GRID,
    "index.html": PAGE,
    // The set-up of many apps: the globals of Vitest, and a package that only Vite can load.
    "vitest.config.ts": 'export default { test: { globals: true, setupFiles: ["./setup.ts"], server: { deps: { inline: ["grid-lib"] } } } };',
    "setup.ts": 'expect.extend({});\nafterEach(() => {});',
    "src/main.tsx": main({
      "/": 'if (document.querySelector("meta[name=look]") === null) throw new Error("The page has no look.");',
      "/stray": 'useEffect(() => void Promise.reject(new Error("Nobody heard this.")), []);',
      "/late": 'useEffect(() => void setTimeout(() => { throw new Error("Thrown later."); }, 0), []);',
      "/draws": 'useEffect(() => document.createElement("canvas").getContext("2d").fillRect(0, 0, 1, 1), []);',
      "/beat": `const [no, fail] = useState(null); useEffect(() => void ask(${JSON.stringify(address)}).catch(fail), []); if (no) throw no;`,
    }, 'import { ask } from "grid-lib";'),
  });
  expect(found.red.map(({ what, on, lines }) => [what, on, lines])).toEqual([
    ["a failure is left unhandled: Error: Nobody heard this. (heard on this screen, and it can come from one before it)", ["/stray (V1)"], [expect.stringMatching(/^frontend\/src\/main\.tsx:\d+$/)]],
    ["a failure is left unhandled: Error: Thrown later. (heard on this screen, and it can come from one before it)", ["/late (V2)"], [expect.stringMatching(/^frontend\/src\/main\.tsx:\d+$/)]],
  ]);
  expect(found.notes).toEqual([
    expect.stringMatching(/^\/draws \(V3\): it throws TypeError: .* at frontend\/src\/main\.tsx:\d+; not judged, it needs HTMLCanvasElement's getContext\(\) method/),
    expect.stringMatching(new RegExp(`^/beat \\(V4\\): it throws .*; not judged, it calls ${new URL(address).host}, and this check opens no connection$`)),
  ]);
  expect(found).toMatchObject({ done: true, own: 5, ownOpened: 3 });
  expect(reached).toEqual([]);
}, 180_000);

it("names a package that Node cannot load, and what it found is told when the round breaks", async () => {
  const lone = await open({ ...GRID, "index.html": PAGE, "src/main.tsx": main({ "/": "void ask;" }, 'import { ask } from "grid-lib";') });
  expect(lone).toMatchObject({ done: true, red: [] });
  expect(lone.notes).toEqual([expect.stringContaining("Node cannot load the package grid-lib as the build does")]);
  api = createServer(api.listeners("request")[0] as never);
  rmSync(app, { recursive: true });
  mkdirSync(app);
  // Without rows to try, the round breaks at the first route that needs one.
  const cut = await open({ "index.html": PAGE, "src/main.tsx": main({ "/": "", "/orders/:orderId": "" }) }, { rows: null });
  expect(cut).toMatchObject({ done: false, own: 2, ownOpened: 1 });
}, 180_000);

it("runs the scripts of the page, has the settings of the build, and knows a package that is made for a browser", async () => {
  const found = await open({
    ...WRITER,
    "index.html": PAGE.replace("</head>", '<script src="/config.js"></script><script>const wide = desk.name.length;</script><script src="/gone.js"></script></head>'),
    "public/config.js": 'var desk = { name: "One" };',
    ".env.production": "VITE_DESK=Two\n",
    "vitest.config.ts": 'export default { test: { setupFiles: ["./setup.ts"] } };',
    // The clock of the app's own tests stands still. The check's does not.
    "setup.ts": 'import { vi } from "vitest";\nvi.useFakeTimers();\n',
    "src/main.tsx": main({
      "/": 'if (wide !== 3 || import.meta.env.VITE_DESK.length !== 3) throw new Error("It has no settings.");',
      "/write": "write();",
      "/read": "read();",
    }, 'import { read } from "reader";\nimport { write } from "writer";\ndeclare const wide: number;'),
  }, { limit: 40_000 });
  expect(found).toMatchObject({ done: true, red: [], own: 3, ownOpened: 1 });
  expect(found.notes).toEqual([
    "index.html has a script that this check does not run: /gone.js",
    expect.stringMatching(/^\/write \(V1\): it throws Error: This is for the web\..*; not judged, the package writer has another build for browsers/),
    expect.stringMatching(/^\/read \(V2\): it throws Error: This is for the web too\..*; not judged, the package reader has another build for browsers/),
  ]);
}, 180_000);

it("presses the buttons as the person the check hands over, and names the line of the app that asked", async () => {
  const refuses = createServer((request, answer) => {
    const me = request.url!.startsWith("/api/v1/me");
    answer.writeHead(me ? 200 : 403, { "content-type": "application/json", ...(me ? {} : { "x-terp-guard": "role%3Aeditor%20desk" }) });
    answer.end(JSON.stringify(me ? { id: "2", email: "viewer@example.com", role_rank: 10, role_name: "viewer", permissions: [] } : {}));
  });
  api = refuses;
  const found = await open({
    "index.html": PAGE,
    "src/main.tsx": main({
      "/": 'return <Page title="Orders"><Button onClick={() => void fetch("/api/v1/orders/", { method: "POST" })}>Save</Button><Button onClick={() => { throw new Error("It breaks."); }}>Break</Button><Button onClick={() => void Promise.reject(new Error("Nobody heard this."))}>Fail</Button><Link to="/old">Old</Link></Page>;',
      "/old": "",
    }, 'import { Button, Link } from "@terpjs/react-core";').replace('"path":"/old",', '"path":"/old","role":"chief",'),
  }, { person: "viewer", closed: ["/old"] });
  expect(found).toMatchObject({ done: true, notes: [], pressed: 3 });
  expect(found.red).toEqual([{
    what: 'the button "Save" sends POST /api/v1/orders/, which needs the role editor', on: ["/ (V0)"],
    lines: [expect.stringMatching(/^frontend\/src\/main\.tsx:\d+$/)],
    repair: [
      'put <Authorized action="write" module="desk"> around it',
    ],
  }]);
}, 180_000);

it("ends with the check that started it, also when a screen never gives the machine back", async () => {
  const { vitest, ended, said } = await start({
    "index.html": PAGE, "src/main.tsx": 'import { writeFileSync } from "node:fs";\nwriteFileSync("loops", "");\nfor (;;) {}\n',
  });
  try {
    await vi.waitFor(() => expect(existsSync(join(app, "loops")), said()).toBe(true), { timeout: 90_000, interval: 100 });
    vitest.stdin.end();
    const gone = await Promise.race([ended.then(() => true), new Promise((late) => setTimeout(() => late(false), 30_000))]);
    expect(gone, "Vitest goes on without the check").toBe(true);
  } finally {
    vitest.kill("SIGKILL");
    await ended;
  }
}, 180_000);
