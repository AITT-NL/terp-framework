// What `vitest.screens.config.ts` takes from an app's own configuration, and what it leaves (ADR 0257).
import { mkdirSync, mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join } from "node:path";
import { PassThrough } from "node:stream";

import { afterEach, beforeEach, expect, it, vi } from "vitest";

let app: string;
let check: PassThrough;

beforeEach(() => {
  check = new PassThrough();
  vi.spyOn(process, "stdin", "get").mockReturnValue(check as unknown as typeof process.stdin);
  app = mkdtempSync(join(tmpdir(), "terp-screens-"));
  vi.spyOn(process, "cwd").mockReturnValue(app);
  vi.stubEnv("TERP_SCREENS", join(app, "given.json"));
  vi.resetModules();
});

afterEach(() => {
  vi.restoreAllMocks();
  vi.unstubAllEnvs();
  rmSync(app, { recursive: true });
});

const GIVEN = { report: "/scratch/vitest.json", cache: "/scratch/vite", screens: { port: 1, token: "t", limit: 9 } };

/** The configuration for an app with *files*. */
async function config(files: Record<string, string>) {
  for (const [name, text] of Object.entries({ "given.json": JSON.stringify(GIVEN), ...files })) {
    mkdirSync(dirname(join(app, name)), { recursive: true });
    writeFileSync(join(app, name), text);
  }
  const loaded = await import("./vitest.screens.config").catch((error: unknown) => ({ default: () => ({ error }) }));
  const made = await (loaded.default as (env: unknown) => Promise<any>)({ command: "serve", mode: "test" });
  expect(made.error, "nothing opens the screens of an app").toBeUndefined();
  return made;
}

it("reads the app's code as its build does, without the server and the build", async () => {
  const made = await config({
    "vite.config.ts": `export default ({ mode }: { mode: string }) => ({
      define: { __MODE__: JSON.stringify(mode) }, resolve: { alias: { "@orders": "/orders" } },
      server: { port: 5173 }, preview: { port: 4173 }, build: { outDir: "out" }, cacheDir: "own",
    });`,
  });
  expect(made).toMatchObject({
    define: { __MODE__: '"test"' }, resolve: { alias: { "@orders": "/orders" } }, root: app, cacheDir: "/scratch/vite",
  });
  expect(made).not.toHaveProperty("server");
  expect(made).not.toHaveProperty("preview");
  expect(made).not.toHaveProperty("build");
});

it("takes from the app's tests what lets its code load, and nothing that judges them", async () => {
  const { test } = await config({
    "vite.config.ts": 'export default { test: { setupFiles: "./not-this-one.ts" } };',
    "vitest.config.ts": `export default { define: { not: "this" }, test: {
      setupFiles: ["./one.ts", "./two.ts"], include: ["src/**/*.test.ts"], reporters: ["dot"], environment: "node",
      coverage: { enabled: true }, projects: [{ test: { name: "one" } }], pool: "forks",
      globals: true, alias: { "virtual:own": "/own.ts" }, deps: { interopDefault: false },
      server: { deps: { inline: ["grid-lib"] }, debug: { dump: true } },
      environmentOptions: { jsdom: { url: "https://desk.example.test/start" } },
    } };`,
  });
  // The first one keeps the real fetch, before a stand-in of the app is in its place.
  expect(test.setupFiles.map((file: string) => file.replace(/.*src\/screens\//, ""))).toEqual([
    "servedApi.ts", expect.stringMatching(/\/vitest\.screens\.network\.ts$/), "./one.ts", "./two.ts",
  ]);
  expect(test).toMatchObject({ globals: true, alias: { "virtual:own": "/own.ts" }, deps: { interopDefault: false } });
  expect(test.server).toEqual({ deps: { inline: ["grid-lib"] } });
  expect(test.include).toEqual([expect.stringMatching(/src\/screens\/screens\.tsx$/)]);
  // The test stands in node_modules, which Vitest leaves out by itself.
  expect(test.exclude).toEqual([]);
  expect(test).toMatchObject({
    environment: "jsdom", reporters: ["json"], outputFile: "/scratch/vitest.json",
    provide: { terpScreens: { port: 1, token: "t", limit: 9, root: app } },
  });
  expect(test).not.toHaveProperty("coverage");
  expect(test).not.toHaveProperty("projects");
  // The check opens "/" first, and an address of the app's tests may be another one.
  expect(test).not.toHaveProperty("environmentOptions");
});

it("finds the setup files in vite.config.ts where that is the only one, and does without any", async () => {
  const one = await config({ "vite.config.mjs": 'export default { test: { setupFiles: "./setup.ts" } };' });
  expect(one.test.setupFiles.slice(2)).toEqual(["./setup.ts"]);
  expect((await config({ "vite.config.mjs": "export default {};" })).test.setupFiles).toHaveLength(2);
});

it("gives a value of the build that the app's tests do not set, the one of production first", async () => {
  vi.stubEnv("VITE_FROM_CI", "ci");
  const { test } = await config({
    ".env": "VITE_EVERYWHERE=all\n", ".env.test": "VITE_OWN=test\n",
    ".env.production": "VITE_OWN=production\nVITE_DESK=production\nVITE_SET=production\nVITE_FROM_CI=production\nSECRET=production\n",
    ".env.development": "VITE_DESK=development\nVITE_ONLY=development\n",
    "vitest.config.ts": 'export default { test: { env: { VITE_SET: "the tests" } } };',
  });
  expect(test.env).toEqual({ VITE_DESK: "production", VITE_ONLY: "development", VITE_SET: "the tests" });
  const other = await config({
    "vite.config.ts": 'export default { envDir: "settings", envPrefix: ["DESK_"], publicDir: "shown" };', "settings/.env.production": "DESK_NAME=One\nVITE_DESK=no\n",
  });
  expect(other.test.env).toMatchObject({ DESK_NAME: "One" });
  expect(other.test.env).not.toHaveProperty("VITE_DESK");
  expect(other.test.provide.terpScreens.public).toBe(join(app, "shown"));
  expect(test.provide.terpScreens.public).toBe(join(app, "public"));
});

it("leaves nothing in the app, and nothing of it goes on when Vitest is ended", async () => {
  const { test } = await config({});
  expect(test).toMatchObject({ pool: "threads", fsModuleCache: false, watch: false });
});

it("ends Vitest when the check that started it is gone", async () => {
  const exit = vi.spyOn(process, "exit").mockImplementation((() => {}) as never);
  await config({});
  await new Promise((turn) => setTimeout(turn, 20));
  expect(exit).not.toHaveBeenCalled();
  check.end();
  await vi.waitFor(() => expect(exit).toHaveBeenCalled());
});
