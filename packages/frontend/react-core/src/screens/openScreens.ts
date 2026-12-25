/**
 * Every screen of an app, opened once: what `terp verify --only frontend-screens` runs inside the
 * app's own Vitest (ADR 0257).
 *
 * The app starts once, as its `index.html` starts it, and its own router is then taken to every
 * route. Waiting is counted in turns of the event loop and not on the clock, so a busy machine
 * makes this slower. Only a limit of a minute for each screen is on the clock. Red is only what is
 * wrong whoever opens the screen.
 */
import { NO_ANSWER, outside, ownLine, plain, silent, type Call, type ServedApi } from "./servedApi";
import { watched, type Thrown } from "./watch";

/** One thing that is wrong, said once for all the screens it is on. */
export interface Finding {
  what: string;
  on: string[];
  lines: string[];
}

/** What was found so far. It is filled as the screens open, so a run that is cut off still tells. */
export interface Found {
  /** Every screen that could be opened was. */
  done: boolean;
  red: Finding[];
  notes: string[];
  /** The routes of the app's own modules, and how many of them opened. */
  own: number;
  ownOpened: number;
  /** The other routes that opened: the administration and the profile. */
  others: number;
  /** A screen threw something that a stand-in for a browser's feature could answer. */
  threw: boolean;
}

export interface Given {
  /** Load an entry file of the app: its path from the folder of `index.html`. */
  start: (entry: string) => Promise<unknown>;
  /** The text of the app's `index.html`. */
  page: string;
  api: ServedApi;
  /** Each example row: the path that saved it, and its id. */
  rows: readonly (readonly [string, string])[];
  /** Where the app's frontend is, to name its own lines. */
  root: string;
  importsSettled: () => Promise<unknown>;
  /** Errors nobody handled, wherever they were heard. */
  strays: unknown[];
  /** What jsdom said it cannot do. */
  lacking: string[];
  /** How often anything happened: a request, or a change of the page. */
  moves: { count: number };
  found: Found;
  /** Milliseconds for all the screens together. */
  limit: number;
  /** After how many turns without anything a screen is stuck: {@link STUCK}. */
  patience: number;
}

interface Route {
  path: string;
  name: string;
  own: boolean;
  /** The parts of the path that take a value. */
  gaps: number;
  /** It declares values in its address, so an address without them may be incomplete. */
  searches: boolean;
  pattern: RegExp;
  requires: string;
  state: "not tried" | "opened" | "failed";
}

/** Turns in which nothing moved and nothing is missing: the screen is at rest. */
const QUIET = 10;
/** Turns in which nothing is missing and only the page still moves, as an animation does. */
const CALM = 300;
/** Turns in which nothing moved and something is missing. Each has two timers, so this is at least
 *  three seconds on any machine: more than the two that the router gives a screen without a page. */
export const STUCK = 1_500;
/** The clock's limit for a screen, whatever it still waits for. */
const SCREEN_MS = 60_000;
const MOST_REQUESTS = 100;
const MOST_STUCK = 5;
/** How many addresses that the source wrote out are opened for one route. */
const MOST_WRITTEN = 10;

const STAND_IN = "put a stand-in in frontend/vitest.setup.ts";
const LOADS = "it shows that it is loading, and nothing is on its way";
const PROFILE = "/profile";
const PACKAGED = "terp-admin";

const marked = (name: string): string => `[data-terp="${name}"]`;
const LOADING = [marked("loading-state"), marked("dataview-skeleton"), '[aria-busy="true"]'].join();
const main = (): Element => document.querySelector("main") ?? document.body;
const words = (element: Element | null): string => (element?.textContent ?? "").replace(/\s+/g, " ").trim();
const isGap = (part: string): boolean => /^[:$]/.test(part);

/** Where *address* leads from the page that is open, or `null` where no browser can read it. */
function at(address: string): URL | null {
  try {
    return new URL(address, window.location.href);
  } catch {
    return null;
  }
}

/** Whether the router can read *pathname*: it opens no route for `/tags/50%`. */
function isReadable(pathname: string): boolean {
  try {
    return decodeURIComponent(pathname) !== "";
  } catch {
    return false;
  }
}

function pattern(path: string): RegExp {
  const parts = path.split("/").filter(Boolean).map((part) => {
    if (part === "$") return "/.+";
    return isGap(part) ? "/[^/]+" : `/${part.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}`;
  });
  return new RegExp(`^${parts.join("")}/?$`, "i");
}

function said(error: unknown): string {
  const { name, message } = (error ?? {}) as Partial<Error>;
  return plain(message === undefined ? String(JSON.stringify(error)) : `${name ?? "Error"}: ${message}`).slice(0, 600);
}

/** What is asked of a feature that jsdom lacks as a property. The error then names only that. */
const ASKED_OF = new Map([
  ...["getCurrentPosition", "watchPosition"].map((asked) => [asked, "navigator.geolocation"] as const),
  ...["enumerateDevices", "getUserMedia"].map((asked) => [asked, "navigator.mediaDevices"] as const),
  ...["readText", "writeText"].map((asked) => [asked, "navigator.clipboard"] as const),
]);

/** The feature of a browser that *error* says is missing: a name the type check knows and jsdom does not. */
function missingName(error: unknown): string | undefined {
  const { name, message = "" } = (error ?? {}) as Partial<Error>;
  if (name === "ReferenceError") return /^(\S+) is not defined$/.exec(message)?.[1];
  if (name !== "TypeError") return undefined;
  const [, asked = ""] = /^Cannot read properties of undefined \(reading '(\w+)'\)$/.exec(message) ?? [];
  return /^((?:document|navigator|window)\.\w+) is not a (?:constructor|function)$/.exec(message)?.[1] ?? ASKED_OF.get(asked);
}

/** The package that a file named in *error* belongs to, where Node cannot load what a build can. */
function unloadable(error: unknown): string | undefined {
  const message = String((error as Partial<Error> | null)?.message);
  // A style sheet, a file without its extension or a folder, asked for by the package itself.
  const [, by] = /^(?:Cannot find module|Directory import) .* imported from (\S+)/.exec(message)
    ?? /^Unknown file extension \S+ for (\S+)/.exec(message) ?? [];
  return /.*\/node_modules\/((?:@[^/]+\/)?[^/]+)\//.exec((by ?? "").replaceAll("\\", "/"))?.[1];
}

const holed = (call: Call): boolean => /\{\w+\}/.test(call.address);
/** Refused as wrong, or failed. Any other refusal can be right for these examples. */
const isWrong = (call: Call): boolean =>
  call.excuse === null && ([400, 422, 500].includes(call.status) || holed(call));
const isRefused = (call: Call): boolean => call.status >= 400 || call.said.startsWith(NO_ANSWER);
/** A refusal that says something of this person or these rows, such as "you are no employee". */
const canBeRight = (call: Call): boolean => call.known && call.status > 400 && call.status < 500 && !isWrong(call);
const isApiError = (error: unknown): boolean => (error as Error | null)?.name === "ApiError";

/** What a screen shows of a failure, and the error behind it where there is one. */
interface Consequence {
  what: string;
  thrown?: Thrown;
  /** The screen says itself that something failed. */
  shown?: boolean;
}

class Round {
  private routes: Route[] = [];
  /** One address on a screen for each route that takes a value, and where it stands. */
  private readonly linked = new Map<Route, [string, string]>();
  /** Addresses that the source wrote out: `/orders/lat` would pass for `/orders/:id`. */
  private readonly written = new Map<string, { route: Route; from: string }>();
  private readonly followed = new Set<string>();
  /** The addresses of menu entries that no route opens. Each is said there and not as a link. */
  private readonly lost = new Set<string>();
  private readonly red = new Map<string, Finding>();
  private readonly until: number;
  private stuck = 0;

  constructor(private readonly given: Given) {
    this.until = performance.now() + given.limit;
  }

  // ------------------------------------------------------------------ the round

  async run(): Promise<void> {
    const { given } = this;
    const { found } = given;
    const entries = showPage(given.page);
    if (entries.length === 0) {
      this.note("no screen was opened: index.html has no module script with a `src`, which says what starts the app");
      found.done = true;
      return;
    }
    try {
      for (const entry of entries) await given.start(entry);
    } catch (error) {
      watched.thrown.push({ error, stack: "" });
    }
    let why = await this.rest();
    if (!watched.router) return this.endWithoutRouter();
    if (given.api.calls.some((call) => call.address.startsWith("/api/v1/me") && call.status === 401)) {
      this.note("no screen was opened: the app does not know the administrator of this check");
      found.done = true;
      return;
    }
    this.routes = routesOf();
    found.own = this.routes.filter((route) => route.own).length;
    this.checkMenus();
    const first = this.routeAt("/");
    if (first === undefined) this.say('no route opens "/", where the app starts', "the start", []);
    else await this.look("/", first.name, why, first);

    for (const route of this.routes) if (route.gaps === 0 && route.state === "not tried") await this.go(route.path, route.name, route);
    await this.followLinks();
    for (const route of this.routes) if (route.gaps === 1 && route.state === "not tried") await this.openWithRow(route);
    await this.followLinks();
    if (!this.isOver()) {
      for (const { name, own, gaps, state } of this.routes) {
        if (own && state === "not tried") this.note(`${name}: not opened, ${gaps > 1 ? "no link on a screen leads to it" : "no example row fits it"}`);
      }
    }
    found.done = true;
    if (this.isOver()) this.note(this.stuck >= MOST_STUCK
      ? `the other screens were not opened: ${MOST_STUCK} did not come to rest`
      : "the other screens were not opened: the time was over");
  }

  /** An app that made no router: it does not start, or it does without the framework's router. */
  private endWithoutRouter(): void {
    const { found } = this.given;
    if (this.judge("the start of the app", null)) {
      this.note("no screen was opened: the app does not use the router of @terpjs/react-core, so its screens are not known here");
    }
    found.done = true;
  }

  private isOver(): boolean {
    return this.stuck >= MOST_STUCK || performance.now() > this.until;
  }

  private checkMenus(): void {
    for (const { name, nav } of watched.manifests) {
      for (const entry of nav ?? []) {
        const to = at(entry.to);
        if (to !== null && to.origin !== window.location.origin) continue;
        if (to !== null && entry.to.startsWith("/") && this.routeAt(to.pathname)) continue;
        if (to !== null) this.lost.add(to.pathname);
        const label = typeof entry.label === "string" ? entry.label : JSON.stringify(entry.label);
        this.say(`a menu entry leads to "${entry.to}", which no route opens`, `module ${name}, ${label}`, []);
      }
    }
  }

  /** Open what the screens link to. A screen can hold the only link to the next one, so three times. */
  private async followLinks(): Promise<void> {
    for (let round = 0; round < 3; round += 1) {
      for (const [route, [address, from]] of [...this.linked]) {
        if (route.state === "not tried") await this.go(address, `${route.name}, from ${from}`, route);
      }
      for (const [address, { route, from }] of [...this.written]) {
        if (this.followed.has(address)) continue;
        this.followed.add(address);
        await this.go(address, `${address}, from ${from}`, route);
      }
    }
  }

  /** Open a route that no link led to with the ids of the example rows, the likely ones first. */
  private async openWithRow(route: Route): Promise<void> {
    const names = route.path.toLowerCase().split(/[^a-z0-9]+/).map((word) => word.replace(/id$/, "")).filter((word) => word.length > 2);
    const fits = (path: string): number => names.filter((word) => path.toLowerCase().includes(word)).length;
    const rows = [...this.given.rows].sort(([one], [other]) => fits(other) - fits(one));
    for (const [, id] of rows) {
      const address = route.path.split("/").map((part) => (isGap(part) ? id : part)).join("/");
      if (await this.go(address, `${route.name}, with the id of an example row`, route, id)) return;
      // It failed without asking for this id, so it does the same with the next one.
      if (!this.given.api.calls.some((call) => call.address.includes(id))) break;
    }
  }

  // ------------------------------------------------------------------ one screen

  /** Open *address*, and say whether it was the screen it should be. A *guess* may not be. */
  private async go(address: string, name: string, route: Route, guess?: string): Promise<boolean> {
    if (this.isOver()) return false;
    if (this.routeAt(this.pathname()) === route) {
      // The router would keep the screen that is open and only change its values.
      this.push(route.path === PROFILE ? "/" : PROFILE);
      await this.rest();
    }
    this.clear();
    this.push(address);
    const why = await this.rest(guess);
    if (guess !== undefined && this.isAnotherRow(guess, why)) return false;
    await this.look(address, name, why, route);
    return true;
  }

  private push(address: string): void {
    // A form that asks before it is left is not asked.
    watched.router!.history.push(address, undefined, { ignoreBlocker: true });
  }

  /**
   * Nobody led here: an id was tried. A refusal of that id says that it is none of these, and so
   * does a screen that fails without asking for it, as `/wizard/:step` does.
   */
  private isAnotherRow(guess: string, why: string | null): boolean {
    const { calls } = this.given.api;
    if (calls.some((call) => holed(call) || call.status >= 500)) return false;
    const about = calls.filter((call) => call.address.includes(guess));
    if (about.length > 0) return about.some((call) => call.status >= 400);
    return why !== null || watched.thrown.length > 0 || this.shownError() !== null;
  }

  /** Judge the screen that is open, and then the first row and each tab on it. */
  private async look(address: string, name: string, why: string | null, route: Route): Promise<void> {
    const opened = this.judge(name, why, route.searches && !address.includes("?"));
    if (route.state !== "opened") route.state = opened ? "opened" : "failed";
    if (!opened) return;
    const own = this.routes.filter((one) => one.state === "opened").map((one) => one.own);
    this.given.found.ownOpened = own.filter(Boolean).length;
    this.given.found.others = own.length - this.given.found.ownOpened;
    await this.openRow(address, name);
    await this.openTabs(address, name);
  }

  private async openRow(address: string, name: string): Promise<void> {
    const row = main().querySelector<HTMLElement>(marked("dataview-row-open"));
    if (row === null || this.isOver()) return;
    this.clear();
    row.click();
    const from = `the first row on ${name}`;
    this.judge(from, await this.rest());
    const route = this.routeAt(this.pathname());
    if (route && !this.linked.has(route)) this.linked.set(route, [this.pathname(), from]);
    await this.back(address);
  }

  private async openTabs(address: string, name: string): Promise<void> {
    const tabs = (): NodeListOf<HTMLElement> => main().querySelectorAll<HTMLElement>('[role="tab"]');
    const count = tabs().length;
    for (let number = 0; number < count && !this.isOver(); number += 1) {
      const tab = tabs()[number];
      if (!tab || tab.getAttribute("aria-selected") === "true" || tab.matches("[disabled], [aria-disabled=true]")) continue;
      const label = words(tab);
      this.clear();
      tab.click();
      const why = await this.rest();
      if (!this.judge(`${name}, tab "${label}"`, why)) return;
      await this.back(address);
    }
  }

  private async back(address: string): Promise<void> {
    if (this.pathname() === at(address)?.pathname) return;
    this.push(address);
    await this.rest();
  }

  private clear(): void {
    this.given.api.calls = [];
    this.given.strays.length = 0;
    this.given.lacking.length = 0;
    silent.length = 0;
    outside.length = 0;
    watched.thrown = [];
    watched.denied = false;
  }

  /** Wait until nothing moves any more, and say what is still missing then. */
  private async rest(guess?: string): Promise<string | null> {
    const { api, moves } = this.given;
    const start = performance.now();
    const asked = api.asked;
    let [seen, quiet, calm] = [-1, 0, 0];
    for (;;) {
      await this.given.importsSettled();
      await new Promise((turn) => setTimeout(turn, 0));
      const missing = this.missing(guess);
      quiet = moves.count === seen && api.open === 0 ? quiet + 1 : 0;
      calm = missing === null ? calm + 1 : 0;
      seen = moves.count;
      if (missing === null && (quiet >= QUIET || calm >= CALM)) return null;
      if (api.asked - asked > MOST_REQUESTS) {
        this.stuck += 1;
        return `it does not stop asking: ${MOST_REQUESTS} requests and more`;
      }
      if (quiet > this.given.patience || performance.now() - start > SCREEN_MS) {
        this.stuck += guess === undefined && !(missing === LOADS && silent.length > 0) ? 1 : 0;
        return missing;
      }
    }
  }

  /** What this screen still waits for. Nothing, once it failed: nothing more will come. */
  private missing(guess?: string): string | null {
    const { api } = this.given;
    const { router } = watched;
    if (api.open > 0) return "it still waits for an answer";
    if (watched.thrown.length > 0 || watched.denied) return null;
    if (router === undefined) return "the app has built no router";
    if (router.state.status === "pending") return "the router is still on its way";
    if (guess !== undefined && api.calls.some((call) => call.address.includes(guess) && call.status >= 400)) return null;
    if (this.routes.length > 0 && this.routeAt(this.pathname()) === undefined) return null;
    if (this.shownError() !== null) return null;
    if (main().querySelector(LOADING)) return LOADS;
    return document.querySelector(marked("page")) ? null : "it shows no page";
  }

  // ------------------------------------------------------------------ the judgement

  /** Say what is wrong on the screen that is open. Whether it opened. */
  private judge(name: string, why: string | null, incomplete = false): boolean {
    const { api, root, found } = this.given;
    const wrong = api.calls.filter(isWrong);
    for (const call of wrong) this.say(asWords(call), name, [call.line]);
    const after = this.consequences(why, wrong.length > 0);
    const line = ({ thrown }: Consequence): string | null =>
      thrown === undefined ? null : ownLine((thrown.error as Error | null)?.stack, root) ?? ownLine(thrown.stack, root);
    const excuse = after.length > 0 ? this.excuse(after, why, incomplete && wrong.length === 0) : null;
    if (excuse !== null) {
      // With what went wrong: the excuse is for the whole screen, and it may explain only a part.
      const faults = after.map((one) => one.what + (line(one) === null ? "" : ` at ${line(one)}`));
      this.note(`${name}: ${[...new Set(faults)].join("; ")}; not judged, ${excuse}`);
    } else {
      for (const one of after) {
        found.threw ||= one.thrown !== undefined;
        this.say(one.what, name, [line(one)]);
      }
    }
    if (this.routeAt(this.pathname())) this.readLinks(name);
    return wrong.length === 0 && after.length === 0;
  }

  /** What the screen itself shows of a failure, unless a wrong request already explains it. */
  private consequences(why: string | null, explained: boolean): Consequence[] {
    const thrown = watched.thrown.filter(({ error }) => !(explained && isApiError(error)));
    if (thrown.length > 0) return thrown.map((one) => ({ what: `it throws ${said(one.error)}`, thrown: one }));
    if (explained) return [];
    const route = this.routeAt(this.pathname());
    if (watched.denied) return [{ what: `nobody may open it${route?.requires ?? ""}` }];
    if (this.routes.length > 0 && route === undefined) return [{ what: `it leads to ${this.pathname()}, which no route opens` }];
    const refused = this.refusals().map(asWords);
    const answers = refused.length > 0 ? ` (${[...new Set(refused)].join("; ")})` : "";
    const error = this.shownError();
    if (error !== null) return [{ what: `it shows an error: ${plain(error)}${answers}`, shown: true }];
    if (why !== null) return [{ what: `${why}${answers}` }];
    return this.given.strays
      .filter((stray) => (stray as Error | null)?.name !== "AbortError")
      .map((stray) => ({ what: `it leaves a failure unhandled: ${said(stray)}`, thrown: { error: stray, stack: "" } }));
  }

  private refusals(): Call[] {
    return this.given.api.calls.filter(isRefused);
  }

  /** Why a screen that failed says nothing about the app, where that is so. */
  private excuse(after: Consequence[], why: string | null, incomplete: boolean): string | null {
    const { api, lacking } = this.given;
    for (const call of api.calls) {
      if (call.excuse !== null) return call.excuse;
      // As `backend-reads` has it: a declared error of a system that is not there on this machine.
      if (call.status > 500 && call.status <= 504) return `${asWords(call)}, which can be right on this machine`;
    }
    if (outside.length > 0) return `it calls ${outside[0]}, and this check opens no connection`;
    const refusals = this.refusals();
    if (refusals.length > 0 && refusals.every(canBeRight) && after.every(({ shown, thrown }) => shown || isApiError(thrown?.error))) {
      const answers = [...new Set(refusals.map(asWords))].join("; ");
      const told = after.some(({ what }) => what.includes(answers));
      return `${told ? "that" : `${answers}, which`} can be right for the administrator of this check`;
    }
    if (why === LOADS && silent.length > 0) {
      return `it waits for a message from ${silent[0]}, and nothing arrives there in this check: ${STAND_IN}`;
    }
    const names = after.map(({ thrown }) => missingName(thrown?.error));
    const feature = names.find((name) => name !== undefined) ?? (after[0]?.thrown ? lacking[0] : undefined);
    if (feature !== undefined) return `it needs ${feature}, which the test environment (jsdom) does not have: ${STAND_IN}`;
    const name = after.map(({ thrown }) => unloadable(thrown?.error)).find((one) => one !== undefined);
    if (name !== undefined) {
      return `Node cannot load the package ${name} as the build does: add it to test.server.deps.inline in frontend/vitest.config.ts`;
    }
    return incomplete && !watched.denied ? "it was opened without the values its route declares in the address" : null;
  }

  private shownError(): string | null {
    const shown = main().querySelector(marked("error-state"));
    return shown && words(shown);
  }

  private readLinks(name: string): void {
    for (const link of document.querySelectorAll<HTMLAnchorElement>("a[href]")) {
      const written = link.getAttribute("href")!;
      const to = at(written);
      // A place on this same page; or no address: the text of an example row stands where one goes.
      if (to === null || /^(#|$)/.test(written) || (!written.startsWith("/") && this.given.api.told(written))) continue;
      const { origin, pathname, search } = to;
      const file = /\.\w+$/.test(pathname) || /^\/(api|health)\//.test(`${pathname}/`);
      if (origin !== window.location.origin || file || link.hasAttribute("download")) continue;
      const route = this.routeAt(pathname);
      const from = `"${words(link)}" on ${name}`;
      if (route === undefined) {
        if (pathname !== "/" && !this.lost.has(pathname)) this.say(`a link leads to ${plain(pathname)}, which no route opens`, from, []);
        continue;
      }
      if (route.gaps === 0) continue;
      const own = pathname.split("/").filter(Boolean);
      const values = route.path.split("/").filter(Boolean).flatMap((part, place) => (isGap(part) ? [decodeURIComponent(own[place] ?? "")] : []));
      const address = pathname + search;
      if (values.some((value) => this.given.api.told(value))) {
        if (!this.linked.has(route)) this.linked.set(route, [address, from]);
      } else if (!this.written.has(address) && [...this.written.values()].filter((one) => one.route === route).length < MOST_WRITTEN) {
        this.written.set(address, { route, from });
      }
    }
    for (const strip of document.querySelectorAll(marked("module-nav"))) {
      const seen = new Map<string, string>();
      for (const tab of strip.querySelectorAll("ul a[href]")) {
        const address = tab.getAttribute("href")!;
        const other = seen.get(address);
        // A tab without an address has the one of the page it is on.
        if (other !== undefined) this.say(`the tabs "${other}" and "${words(tab)}" have one address, ${address}`, name, []);
        seen.set(address, words(tab));
      }
    }
  }

  private pathname(): string {
    return watched.router?.state.location.pathname ?? "/";
  }

  private routeAt(pathname: string): Route | undefined {
    if (!isReadable(pathname)) return undefined;
    return this.routes.filter((route) => route.pattern.test(pathname)).sort((one, other) => one.gaps - other.gaps)[0];
  }

  private note(text: string): void {
    if (!this.given.found.notes.includes(text)) this.given.found.notes.push(text);
  }

  private say(what: string, on: string, lines: (string | null)[]): void {
    let finding = this.red.get(what);
    if (finding === undefined) {
      finding = { what, on: [], lines: [] };
      this.red.set(what, finding);
      this.given.found.red.push(finding);
    }
    if (!finding.on.includes(on)) finding.on.push(on);
    for (const line of lines) if (line !== null && !finding.lines.includes(line)) finding.lines.push(line);
  }
}

/** Put the tags of the app's `index.html` on this page, and give the entry files it names. */
function showPage(text: string): string[] {
  const page = new DOMParser().parseFromString(text, "text/html");
  const here = window.location.origin;
  // From the folder of index.html, as Vite reads them, and not from the file of this check.
  const entries = [...page.querySelectorAll('script[type="module"][src]')]
    .map((script) => new URL(script.getAttribute("src")!, here)).filter(({ origin }) => origin === here);
  for (const script of page.querySelectorAll("script")) script.remove();
  for (const tag of ["documentElement", "body"] as const) {
    for (const { name, value } of page[tag].attributes) document[tag].setAttribute(name, value);
  }
  document.head.append(...page.head.childNodes);
  document.body.replaceChildren(...page.body.childNodes);
  return entries.map(({ pathname }) => pathname);
}

function asWords(call: Call): string {
  const request = `${call.method} ${plain(call.address)}`;
  if (holed(call)) {
    return `${request} still holds a name in braces: give the client that value as params: { path: { ... } } (it answers ${call.status})`;
  }
  return `${request} ${call.status === 0 ? call.said : `answers ${call.status} ${call.said}`}`.trim();
}

function routesOf(): Route[] {
  const routes = watched.manifests.flatMap((module) => module.routes.map((route) => ({ ...route, own: module.name !== PACKAGED })));
  if (!routes.some((route) => route.path === PROFILE)) routes.push({ path: PROFILE, view: "profile", own: false });
  return routes.map(({ path, view, role, permission, search, own }) => {
    const asked = [role && `role "${role}"`, permission && `permission "${permission}"`].filter(Boolean).join(" and ");
    return {
      path, own, name: `${path} (${view})`, pattern: pattern(path), state: "not tried",
      gaps: path.split("/").filter(isGap).length,
      searches: (search ?? []).length > 0,
      requires: asked && `: it asks for ${asked}, which the administrator of this check does not have`,
    };
  });
}

/** Open every screen of the app that `given.start` starts, and fill `given.found`. */
export function openScreens(given: Given): Promise<void> {
  return new Round(given).run();
}
