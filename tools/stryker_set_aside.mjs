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
  const inner = terp.factory(injector);
  const listed = path.join(path.dirname(injector.resolve("options").jsonReporter.fileName), "set-aside.json");
  let aside;
  return {
    ...inner,
    async dryRun(options) {
      const result = await inner.dryRun(options);
      if (result.status !== "complete") return result;
      const failed = result.tests.filter(({ status }) => status === FAILED);
      fs.writeFileSync(listed, JSON.stringify(Object.fromEntries(failed.map((test) => [test.id, test.failureMessage]))));
      return { ...result, tests: result.tests.filter((test) => !failed.includes(test)) };
    },
    async mutantRun(options) {
      const result = await inner.mutantRun(options);
      if (result.status !== "killed") return result;
      // Another process ran the unchanged code. For a change that is made when a file is loaded
      // Stryker runs every test, also the ones it was not told of.
      aside ??= JSON.parse(fs.readFileSync(listed, "utf8"));
      const killedBy = result.killedBy.filter((test) => !(test in aside));
      return killedBy.length ? { ...result, killedBy } : { status: "survived", nrOfTests: result.nrOfTests };
    },
  };
}
runner.inject = terp.factory.inject;

export const strykerPlugins = [{ kind: "TestRunner", name: "terp-set-aside", factory: runner }];
