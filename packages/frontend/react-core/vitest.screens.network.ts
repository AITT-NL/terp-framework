import { existsSync, readFileSync } from "node:fs";
import { Socket } from "node:net";
import { join } from "node:path";
import { fileURLToPath } from "node:url";
import { runInThisContext } from "node:vm";

import { inject } from "vitest";

import { inNode, outside } from "./src/screens/servedApi";

// What only Node does for the check (ADR 0257).

// The app's code runs in Node here, and a library that finds itself there connects with Node's own
// sockets and not with `fetch`. So the check sets up its worker with this file: it lets a
// connection to the served app through, and refuses every other one before a name is looked up.

const { port } = JSON.parse(readFileSync(process.env.TERP_SCREENS!, "utf8")).screens;
const connect = Socket.prototype.connect as (...args: unknown[]) => Socket;

/** Node hands on what it was given as one list, or as it was written: options, a port, or a path. */
function target(args: unknown[]): { host?: string; port?: number | string; path?: string } {
  const [first, second] = Array.isArray(args[0]) ? args[0] : args;
  if (typeof first === "object" && first !== null) return first;
  return { port: first as number, host: typeof second === "string" ? second : undefined };
}

Socket.prototype.connect = function (this: Socket, ...args: unknown[]) {
  const to = target(args);
  if (to.path === undefined && to.host === "127.0.0.1" && Number(to.port) === port) return connect.apply(this, args);
  const name = to.path ?? `${to.host ?? "localhost"}:${to.port}`;
  outside.push(name);
  // Later, as a real refusal comes: by then whoever connects listens for it.
  setImmediate(() => this.destroy(new Error(`terp verify: it calls ${name}, and this check opens no connection`)));
  return this;
} as typeof Socket.prototype.connect;

// The scripts that `index.html` asks the server for lie in the public folder, and are run as they are.
inNode.publicFile = (address) => {
  const file = join(inject("terpScreens").public, address);
  return existsSync(file) ? readFileSync(file, "utf8") : null;
};
inNode.run = (program, filename) => void runInThisContext(program, { filename });

/** Whether *exported*, a part of a package's `exports`, asks which build a browser takes. */
function asksForBrowser(exported: unknown): boolean {
  if (typeof exported !== "object" || exported === null) return false;
  return "browser" in exported || Object.values(exported).some(asksForBrowser);
}

// A package says so for itself: one file for all of it, a file in the place of another, or a condition.
inNode.hasBrowserBuild = (folder, file) => {
  const place = folder.startsWith("file:") ? fileURLToPath(folder) : folder;
  const { browser, main = "index.js", exports } = JSON.parse(readFileSync(join(place, "package.json"), "utf8"));
  if (typeof browser === "string") return true;
  const replaced = Object.keys(browser ?? {}).map((name) => name.replace(/^\.\//, ""));
  if ([file, String(main).replace(/^\.\//, "")].some((name) => replaced.includes(name))) return true;
  return asksForBrowser(exports?.["."] ?? exports);
};
