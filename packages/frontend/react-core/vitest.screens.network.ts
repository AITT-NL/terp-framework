import { readFileSync } from "node:fs";
import { Socket } from "node:net";

import { outside } from "./src/screens/servedApi";

// The app's code runs in Node here, and a library that finds itself there connects with Node's own
// sockets and not with `fetch`. So the check sets up its worker with this file (ADR 0257): it lets a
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
