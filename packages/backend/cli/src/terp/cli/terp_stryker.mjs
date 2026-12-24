// What Terp adds to Stryker (ADR 0258), in the one configuration `frontend-diff-mutation` writes:
//
// - the test runner `terp`, around Stryker's own vitest runner. Stryker's limit is on the clock, so
//   a busy machine reaches it with a healthy test. This one limits the processor time instead: a
//   mutant that uses far more than its tests ever took never ends, and is answered as a time-out
//   that carries a reason. A time-out of Stryker's own clock carries none.
// - the checker `terp`, which asks the frontend's own TypeScript whether a mutant adds an error to
//   the file it changes. The type check runs in the same profile and refuses such a change, so no
//   test has to.
//
// It resolves everything from the frontend it runs in, so an app installs nothing for it.
import { createRequire } from "node:module";
import path from "node:path";
import { pathToFileURL } from "node:url";

const frontend = createRequire(path.join(process.cwd(), "package.json"));
const { strykerPlugins: installed } = await import(
  pathToFileURL(frontend.resolve("@stryker-mutator/vitest-runner")).href
);
const vitest = installed.find(({ kind, name }) => kind === "TestRunner" && name === "vitest");

// The processor time a mutant may use: this, and three times what Stryker expects its tests to take.
const LEAST_MS = 30_000;

function runner(injector) {
  const inner = vitest.factory(injector);
  const { timeoutMS } = injector.resolve("options");
  let endless = false;
  return {
    capabilities: () => inner.capabilities(),
    init: () => inner.init(),
    dispose: () => inner.dispose(),
    dryRun: (options) => inner.dryRun(options), // The untouched code: timed by Stryker, limited by nothing.
    async mutantRun(options) {
      // The test that never ends still runs in this process: Stryker answers an error with a new one.
      if (endless) throw new Error("a test in this process does not end");
      const limit = LEAST_MS + 3 * Math.max(0, options.timeout - timeoutMS);
      const before = process.cpuUsage();
      let watch;
      const never = new Promise((resolve) => {
        watch = setInterval(() => {
          const { user, system } = process.cpuUsage(before);
          if ((user + system) / 1000 < limit) return;
          endless = true;
          resolve({ status: "timeout", reason: `used ${Math.round(limit / 1000)}s of processor time without ending` });
        }, 500);
      });
      try {
        return await Promise.race([inner.mutantRun(options), never]);
      } finally {
        clearInterval(watch);
      }
    },
  };
}
runner.inject = vitest.factory.inject;

function checker() {
  let service, files, edited;
  const versions = new Map();
  const own = new Map();
  const errors = (file) => service.getSyntacticDiagnostics(file).length + service.getSemanticDiagnostics(file).length;
  const next = (file) => versions.set(file, (versions.get(file) ?? 0) + 1);
  return {
    async init() {
      const ts = frontend("typescript");
      if (!ts.createLanguageService) return; // Without it every mutant goes to the tests.
      const root = process.cwd();
      const config = ts.getParsedCommandLineOfConfigFile(
        path.join(root, "tsconfig.json"),
        { noEmit: true },
        { ...ts.sys, onUnRecoverableConfigFileDiagnostic() {} },
      );
      files = new Set(config?.fileNames.filter((file) => !/\.test\.tsx?$/.test(file)));
      service = ts.createLanguageService({
        ...ts.sys,
        useCaseSensitiveFileNames: () => ts.sys.useCaseSensitiveFileNames,
        getScriptFileNames: () => [...files],
        getScriptVersion: (file) => String(versions.get(file) ?? 0),
        getScriptSnapshot(file) {
          const text = edited?.file === file ? edited.text : ts.sys.readFile(file);
          return text === undefined ? undefined : ts.ScriptSnapshot.fromString(text);
        },
        getCurrentDirectory: () => root,
        getCompilationSettings: () => config.options,
        getDefaultLibFileName: ts.getDefaultLibFilePath,
      });
    },
    async check(mutants) {
      const verdicts = {};
      for (const { id, fileName: file, location, mutatorName, replacement } of mutants) {
        verdicts[id] = { status: "passed" };
        if (!files?.has(file)) continue; // Not a file this tsconfig checks: the tests answer.
        if (!own.has(file)) own.set(file, { count: errors(file), source: service.getProgram().getSourceFile(file) });
        const { count, source } = own.get(file);
        const at = ({ line, column }) => source.getPositionOfLineAndCharacter(line, column);
        const [before, after] = [source.text.slice(0, at(location.start)), source.text.slice(at(location.end))];
        // Stryker changes the syntax tree, and this pastes text. `a && b` for `a ?? b` in `a ?? b ?? c`
        // is `(a && b) ?? c` there, and `a?.b.c` for `a?.b?.c` in `a?.b?.c.d` is still one chain, which
        // brackets would break. So an expression is refused only when it is refused both ways.
        const ways = mutatorName === "BlockStatement" ? [replacement] : [replacement, `(${replacement})`];
        const refused = ways.every((way) => {
          edited = { file, text: before + way + after };
          next(file);
          return errors(file) > count;
        });
        if (refused) verdicts[id] = { status: "compileError", reason: "refused by the type check" };
        edited = undefined;
        next(file);
      }
      return verdicts;
    },
  };
}
checker.inject = [];

export const strykerPlugins = [
  { kind: "TestRunner", name: "terp", factory: runner },
  { kind: "Checker", name: "terp", factory: checker },
];
