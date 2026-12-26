import { existsSync, readFileSync } from "node:fs";
import { dirname, join, relative, resolve } from "node:path";
import { fileURLToPath } from "node:url";

import { loadConfigFromFile, loadEnv, type ConfigEnv, type UserConfig } from "vite";
import { defineConfig } from "vitest/config";

// How `terp verify --only frontend-screens` runs Vitest in an app's frontend (ADR 0257).
//
// What reads the app's code is what builds it: its own vite.config.ts, with its plugins, aliases
// and constants, but without the server and the build. From the configuration of its tests comes
// what lets that code load in Vitest: the setup files with the stand-ins for what jsdom does not
// have, the globals they may use, the values they set, and how a package is loaded. Taking that whole file over would
// bring the app's own coverage limits, projects and reporters along, and the address of its page.

type Config = UserConfig & {
  test?: {
    setupFiles?: string | string[]; globals?: boolean; alias?: object; deps?: object; server?: { deps?: object };
    env?: Record<string, string>;
  };
};

/** The app's frontend: the check starts Vitest there. */
const root = process.cwd();
/** What the check wrote: where the API answers, and where the report and the cache go. */
const given = JSON.parse(readFileSync(process.env.TERP_SCREENS!, "utf8"));
const own = relative(root, dirname(fileURLToPath(import.meta.url)));
const screens = join(own, "src/screens");

/** The first of *names* that the app has, looked for as Vite and Vitest do. */
async function configured(env: ConfigEnv, ...names: string[]): Promise<Config> {
  for (const name of names) {
    for (const extension of ["js", "mjs", "ts", "cjs", "mts", "cts"]) {
      const file = join(root, `${name}.${extension}`);
      if (existsSync(file)) return (await loadConfigFromFile(env, file, root))?.config ?? {};
    }
  }
  return {};
}

/**
 * The values of the build that nothing sets for the tests: an app that is served has those of its
 * `.env.production`, or `.env.development` while somebody works on it.
 */
function valuesOfTheBuild({ mode }: ConfigEnv, { envDir, envPrefix = "VITE_" }: Config): Record<string, string> {
  if (envDir === false) return {};
  const values = (name: string) => loadEnv(name, resolve(root, envDir ?? "."), envPrefix);
  const set = values(mode);
  return Object.fromEntries(
    Object.entries({ ...values("development"), ...values("production") }).filter(([name]) => !(name in set)),
  );
}

export default defineConfig(async (env) => {
  const { server: _server, preview: _preview, build: _build, ...app } = await configured(env, "vite.config");
  const { test: { setupFiles = [], globals, alias, deps, server, env: set } = {} } = await configured(env, "vitest.config", "vite.config");
  // The check holds this open. Killed, it ends nobody, and a screen in an endless loop would go on.
  process.stdin.on("end", () => process.exit(1)).resume();
  process.stdin.unref?.();
  return {
    ...app,
    root,
    cacheDir: given.cache,
    test: {
      globals, alias, deps, server: { deps: server?.deps },
      env: { ...valuesOfTheBuild(env, app), ...set },
      environment: "jsdom",
      // The first keeps the real fetch, before a setup file of the app puts a stand-in there.
      setupFiles: [
        join(root, screens, "servedApi.ts"), join(root, own, "vitest.screens.network.ts"), ...[setupFiles].flat(),
      ],
      include: [`${screens.replaceAll("\\", "/")}/screens.tsx`],
      exclude: [],
      watch: false,
      // In this process: when its time is over and it is ended, nothing of it goes on.
      pool: "threads",
      // It would be written in the app's node_modules.
      fsModuleCache: false,
      silent: true,
      // The test hears them itself, with the screen they belong to.
      dangerouslyIgnoreUnhandledErrors: true,
      reporters: ["json"],
      outputFile: given.report,
      provide: { terpScreens: { ...given.screens, root: root.replaceAll("\\", "/"), public: resolve(root, app.publicDir || "public") } },
    },
  };
});
