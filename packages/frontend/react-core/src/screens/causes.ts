/**
 * What an error says of its cause, where that is this environment and not the app: Node with jsdom,
 * in which `frontend-screens` opens an app, is no browser (ADR 0257).
 */
import { inNode, plain } from "./servedApi";

export const STAND_IN = "put a stand-in in frontend/vitest.setup.ts";
const FOR_PACKAGE = "in frontend/vitest.setup.ts with vi.mock";

/** What a component throws to say that there is no such thing, as `notFound()` of the router. */
export const isNotFound = (error: unknown): boolean => (error as { isNotFound?: boolean } | null)?.isNotFound === true;

/** What *error* is, in the words of a finding. */
export function thrown(error: unknown): string {
  if (isNotFound(error)) return "it says that it does not exist: it throws notFound()";
  if (error instanceof Response && "options" in error) {
    return "it throws redirect(), which the router takes from `beforeLoad` or `loader` and not from a component";
  }
  return `it throws ${said(error)}`;
}

export function said(error: unknown): string {
  const { name, message } = (error ?? {}) as Partial<Error>;
  return plain(message === undefined ? String(JSON.stringify(error)) : `${name ?? "Error"}: ${message}`).slice(0, 600);
}

/** What is asked of a feature that jsdom lacks as a property. The error then names only that. */
const ASKED_OF = new Map([
  ...["getCurrentPosition", "watchPosition"].map((asked) => [asked, "navigator.geolocation"] as const),
  ...["enumerateDevices", "getUserMedia"].map((asked) => [asked, "navigator.mediaDevices"] as const),
  ...["readText", "writeText"].map((asked) => [asked, "navigator.clipboard"] as const),
  ["baseVal", "the measures of a drawing (baseVal)"],
]);

/** The feature of a browser that *error* says is missing: a name the type check knows and jsdom does not. */
function missingName({ name, message = "" }: Partial<Error>): string | undefined {
  if (name === "ReferenceError") return /^(\S+) is not defined$/.exec(message)?.[1];
  if (name !== "TypeError") return undefined;
  const [, asked = ""] = /^Cannot read properties of undefined \(reading '(\w+)'\)$/.exec(message) ?? [];
  return /^((?:document|navigator|window)\.\w+) is not a (?:constructor|function)$/.exec(message)?.[1] ?? ASKED_OF.get(asked);
}

/** The package that a file named in *message* belongs to, where Node cannot load what a build can. */
function unloadable(message: string): string | undefined {
  // A style sheet, a file without its extension or a folder, asked for by the package itself.
  const [, by] = /^(?:Cannot find module|Directory import) .* imported from (\S+)/.exec(message)
    ?? /^Unknown file extension \S+ for (\S+)/.exec(message) ?? [];
  return /.*\/node_modules\/((?:@[^/]+\/)?[^/]+)\//.exec((by ?? "").replaceAll("\\", "/"))?.[1];
}

/** The package in which an error was thrown, where a browser gets another build of it than Node does. */
function otherBuild(stack: string): string | undefined {
  const first = stack.replaceAll("\\", "/").split("\n").find((line) => /^\s*at /.test(line)) ?? "";
  const [, folder, name, file] = /(?:\(|at (?:async )?)([^()]*\/node_modules\/((?:@[^/]+\/)?[^/]+))\/([^()?]+?)(?:\?[^()]*)?:\d+:\d+\)?$/.exec(first) ?? [];
  return folder !== undefined && inNode.hasBrowserBuild(folder, file!) ? name : undefined;
}

/** Why *error* says nothing about the app, where it tells that itself. */
export function causeHere(error: unknown): string | null {
  const { message = "", stack = "" } = (error ?? {}) as Partial<Error>;
  const [, refused] = /terp verify: (it (?:calls|asks for) .*?(?:no connection|not served here))/.exec(String(message)) ?? [];
  if (refused !== undefined) return refused;
  const feature = missingName((error ?? {}) as Partial<Error>);
  if (feature !== undefined) return lacks(feature);
  const name = unloadable(String(message));
  if (name !== undefined) {
    return `Node cannot load the package ${name} as the build does: add it to test.server.deps.inline in frontend/vitest.config.ts`;
  }
  if (String(message).includes("Only URLs with a scheme in: file and data are supported")) {
    return `a browser imports a module from an address and Node does not: put a stand-in for the package ${FOR_PACKAGE}`;
  }
  const other = otherBuild(String(stack));
  if (other === undefined) return null;
  return `the package ${other} has another build for browsers than the one that Node loads here: put a stand-in for it ${FOR_PACKAGE}`;
}

export const lacks = (feature: string): string =>
  `it needs ${feature}, which the test environment (jsdom) does not have: ${STAND_IN}`;
