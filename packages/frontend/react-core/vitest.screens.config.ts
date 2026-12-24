import { existsSync, readFileSync } from "node:fs";
import { dirname, join, relative } from "node:path";
import { fileURLToPath } from "node:url";

import { loadConfigFromFile, type ConfigEnv, type UserConfig } from "vite";
import { defineConfig } from "vitest/config";

// How `terp verify --only frontend-screens` runs Vitest in an app's frontend (ADR 0257).
//
// What reads the app's code is what builds it: its own vite.config.ts, with its plugins, aliases
// and constants, but without the server and the build. From the configuration of its tests comes
// one thing, the setup files: the stand-ins for what jsdom does not have. Taking that whole file
// over would bring the app's own coverage limits, projects and reporters along.

type Config = UserConfig & { test?: { setupFiles?: string | string[] } };

/** The app's frontend: the check starts Vitest there. */
const root = process.cwd();
/** What the check wrote: where the API answers, and where the report and the cache go. */
const given = JSON.parse(readFileSync(process.env.TERP_SCREENS!, "utf8"));
const screens = join(relative(root, dirname(fileURLToPath(import.meta.url))), "src/screens");

/** The first of *names* that the app has, looked for as Vite and Vitest do. */
async function own(env: ConfigEnv, ...names: string[]): Promise<Config> {
  for (const name of names) {
    for (const extension of ["js", "mjs", "ts", "cjs", "mts", "cts"]) {
      const file = join(root, `${name}.${extension}`);
      if (existsSync(file)) return (await loadConfigFromFile(env, file, root))?.config ?? {};
    }
  }
  return {};
}

export default defineConfig(async (env) => {
  const { server: _server, preview: _preview, build: _build, ...app } = await own(env, "vite.config");
  const { test: tests } = await own(env, "vitest.config", "vite.config");
  return {
    ...app,
    root,
    cacheDir: given.cache,
    test: {
      environment: "jsdom",
      // The first keeps the real fetch, before a setup file of the app puts a stand-in there.
      setupFiles: [join(root, screens, "servedApi.ts"), ...[tests?.setupFiles ?? []].flat()],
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
      provide: { terpScreens: { ...given.screens, root: root.replaceAll("\\", "/") } },
    },
  };
});
