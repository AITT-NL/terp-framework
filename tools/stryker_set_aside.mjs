// What the weekly mutation run adds to Terp's own Stryker plugin (ADR 0274): the test runner
// `terp-set-aside`, around the runner `terp` an app has.
//
// Stryker rewrites the files it asks about, runs the suite on them once with nothing changed, and
// stops when a test fails there. A few tests do, and are right: they read the source of a file as
// text. Such a test says nothing about a mutant. This runner leaves it out of what Stryker is told
// and writes it, with its message, into `set-aside.json` beside the report. The outcome of the run
// names it (`tools/frontend_mutation.py`).
import fs from "node:fs";
import path from "node:path";
import { strykerPlugins as ofAnApp } from "../packages/backend/cli/src/terp/cli/terp_stryker.mjs";

const terp = ofAnApp.find(({ kind }) => kind === "TestRunner");
const FAILED = 1; // Stryker's number for it.

function runner(injector) {
  const settings = injector.resolve("options");
  const notes = path.join(path.dirname(settings.jsonReporter.fileName), "set-aside.json");
  let inner, told;
  const start = async (more) => {
    await inner?.dispose();
    inner = terp.factory(injector.provideValue("options", { ...settings, ...more }));
    await inner.init();
  };
  return {
    capabilities: () => inner.capabilities(),
    init: () => start({}),
    dispose: () => inner.dispose(),
    async dryRun(options) {
      await start({ disableBail: true }); // Every test that fails, and not only the first.
      const result = await inner.dryRun(options);
      await start({});
      if (result.status !== "complete") return result;
      const failed = result.tests.filter(({ status }) => status === FAILED);
      // vitest finds the tests of a mutant by the end of their name. One whose name also fits a
      // test that fails would bring that one along.
      const unfit = result.tests.filter(({ name }) => failed.some((test) => test.name.endsWith(name)));
      const tests = result.tests.filter((test) => !unfit.includes(test));
      const aside = unfit.map((test) => [test.id, test.failureMessage ?? "a test that fails has the same name"]);
      fs.writeFileSync(notes, JSON.stringify({ aside: Object.fromEntries(aside), judges: tests.map(({ id }) => id) }));
      return { ...result, tests };
    },
    async mutantRun(options) {
      // Another process ran the unchanged code. For a change that is made while a file is loaded
      // Stryker names no test, and means every one.
      told ??= JSON.parse(fs.readFileSync(notes, "utf8"));
      const every = !options.testFilter && Object.keys(told.aside).length > 0;
      return inner.mutantRun(every ? { ...options, testFilter: told.judges } : options);
    },
  };
}
runner.inject = terp.factory.inject;

export const strykerPlugins = [{ kind: "TestRunner", name: "terp-set-aside", factory: runner }];
