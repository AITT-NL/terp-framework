/**
 * Every screen of an app, opened once: what `terp verify --only frontend-screens` runs inside the
 * app's own Vitest (ADR 0257).
 *
 * The app starts once, as its `index.html` starts it, and its own router is then taken to every
 * route. Waiting is counted in turns of the event loop and not on the clock, so a busy machine
 * makes this slower. Two limits for a screen are on the clock. Red is only what is wrong whoever opens
 * the screen, and what this check itself had no hand in.
 */
import { isRouteParam, type RouteParamKind, type RouteParamKinds } from "@terpjs/contract";

import { causeHere, isNotFound, lacks, STAND_IN, thrown as inWords, said } from "./causes";
import { showPage } from "./page";
import { NO_ANSWER, outside, ownLine, plain, silent, type Call, type ServedApi } from "./servedApi";
import { shownRoutes, watched, type Thrown } from "./watch";

/** One thing that is wrong, said once for all the screens it is on. */
export interface Finding {
  what: string;
  on: string[];
  lines: string[];
  /** What repairs it, where the check knows the lines. */
  repair?: string[];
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
  /** The routes that nobody may open. What leads there is no news for the round of `buttons.ts`. */
  closed?: string[];
  /** The routes of the app's own modules that did not open. Neither is that. */
  unopened?: string[];
  /** How many buttons that round pressed. */
  pressed?: number;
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
  /** Milliseconds for a request that stays open beside the content of a screen: {@link ANSWER_MS}. */
  answerMs: number;
  /** Milliseconds for one screen, whatever it still waits for: {@link SCREEN_MS}. */
  screenMs: number;
}

export interface Route {
  path: string;
  name: string;
  own: boolean;
  /** The module that has the route, and what the route asks of a person. */
  module: string;
  role?: string;
  permission?: string;
  /** The parts of the path that take a value. */
  gaps: number;
  /** The kind of each value, where the route declares them (ADR 0277). */
  kinds?: RouteParamKinds;
  view: string;
  /** The view that it has for an address with another kind of value. */
  invalidParamsView?: string;
  /** It declares values in its address, so an address without them may be incomplete. */
  searches: boolean;
  pattern: RegExp;
  requires: string;
  /** Opened without a link to it. A screen for tenants is not, in an app without them. */
  byItself: boolean;
  state: "not tried" | "opened" | "failed" | "led on";
}

/** An id that was tried where no link led to a route. */
interface Tried {
  id: string;
  /** The route names the table this id is of. Any other id is only a guess, and proves nothing. */
  meant: boolean;
}

/** Turns in which nothing moved and nothing is missing: the screen is at rest. */
export const QUIET = 10;
/** Turns in which nothing is missing and only the page still moves, as an animation does. */
export const CALM = 300;
/** Turns in which nothing moved and something is missing. Each has two timers, so this is at least
 *  three seconds on any machine: more than the two that the router gives a screen without a page. */
export const STUCK = 1_500;
/** The clock's limit for a request that stays open while the screen shows what it has. */
export const ANSWER_MS = 10_000;
/** The clock's limit for a screen, whatever it still waits for. */
export const SCREEN_MS = 60_000;
const MOST_REQUESTS = 100;
export const MOST_STUCK = 5;
/** How many addresses that the source wrote out are opened for one route. */
const MOST_WRITTEN = 10;

const LOADS = "it shows that it is loading, and nothing is on its way";
const WAITS = "it still waits for an answer";
/** A screen that got the same good answer so often keeps asking on purpose. */
const AGAIN = 3;
const HEARD = " (heard on this screen, and it can come from one before it)";
const GUESS = ". That may be the id of something else: a link on a screen leads this check to the right one";
const START = "the start of the app";
export const PROFILE = "/profile";
/** The page to work in another tenant, which the framework has beside the profile. */
const SWITCH_TENANT = "/switch-tenant";
const PACKAGED = "terp-admin";
/**
 * What the packaged areas for tenants ask for. An app without tenants has nobody who may open them, and
 * nothing of the framework leads there. So they are opened only when something of the app does.
 */
const FOR_TENANTS = /^terp\.(tenants|members)\./;

export const marked = (name: string): string => `[data-terp="${name}"]`;
const SKELETON = marked("dataview-skeleton");
const LOADING = [marked("loading-state"), SKELETON, '[aria-busy="true"]'].join();
/** What stands on a screen beside its content: its title, its tabs and the signs that it is loading. */
const AROUND = [marked("page-header"), marked("loading-state"), SKELETON, "nav", '[role="tablist"]'].join();
const PICTURED = "img, svg, canvas, video, iframe, input, select, textarea";
const main = (): Element => document.querySelector("main") ?? document.body;
export const words = (element: Element | null): string => (element?.textContent ?? "").replace(/\s+/g, " ").trim();
const isGap = (part: string): boolean => /^[:$]/.test(part);

/**
 * Of two routes that take one address, which the router opens: at the first part where they differ, a
 * plain part goes before a value, and a value before the rest of an address.
 */
function asTheRouter(one: Route, other: Route): number {
  const [mine, others] = [one, other].map(({ path }) =>
    path.split("/").filter(Boolean).map((part) => (part === "$" ? 2 : Number(isGap(part)))));
  const place = mine!.findIndex((part, number) => part !== others![number]);
  return place === -1 ? 0 : mine![place]! - (others![place] ?? 0);
}

/** Whether the screen shows more than its title and that it is loading. */
function showsContent(): boolean {
  const copy = main().cloneNode(true) as Element;
  for (const part of copy.querySelectorAll(AROUND)) part.remove();
  return words(copy) !== "" || copy.querySelector(PICTURED) !== null;
}

/** Where *address* leads from the page that is open, or `null` where no browser can read it. */
export function at(address: string): URL | null {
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

/** *name* in small letters, whole and from each next word on: `editOrder` gives `editorder` and `order`. */
function tails(name: string): string[] {
  const words = name.split(/(?<=[a-z0-9])(?=[A-Z])|[^A-Za-z0-9]+/).filter(Boolean).map((word) => word.toLowerCase());
  return words.map((_, number) => words.slice(number).join(""));
}

/**
 * The one table, by the path that saves its rows, whose ids *route* takes: the name of its gap says so,
 * as `orderId` and `editOrder` do, or for a bare `id` the part before it. A word that all the paths
 * share, as the name of a module, points to none of them.
 */
export function tableOf(route: string, paths: readonly string[]): string | undefined {
  const parts = route.split("/").filter(Boolean);
  const place = parts.findIndex(isGap);
  const name = parts[place]!.slice(1).replace(/(^|_)id$|I[dD]$/, "") || (parts[place - 1] ?? "");
  const stems = tails(name).map((tail) => tail.replace(/y$/, "")).filter((stem) => stem.length > 2);
  const named = (path: string): string[] => path.split("/").filter((part) => part !== "" && !part.includes("{"));
  // How much of the name of the table that is. At most the end of a plural is left over.
  const fit = (path: string): number => Math.max(0, ...named(path)
    .filter((part, number, all) => number === all.length - 1 || !paths.every((other) => named(other).includes(part)))
    .flatMap((part) => tails(part).flatMap((tail) => stems
      .filter((stem) => tail.startsWith(stem) && tail.length - stem.length <= 3)
      .map((stem) => stem.length / part.length))));
  const best = Math.max(0, ...paths.map(fit));
  const fitting = paths.filter((path) => fit(path) === best);
  return best > 0 && fitting.length === 1 ? fitting[0] : undefined;
}

/** The values that *pathname* gives to *route*, each with the name it has there. */
function valuesOf(route: Route, pathname: string): [name: string, value: string][] {
  const given = pathname.split("/").filter(Boolean);
  return route.path.split("/").filter(Boolean)
    .flatMap((part, place) => (isGap(part) ? [[part.slice(1), decodeURIComponent(given[place] ?? "")] as [string, string]] : []));
}

/** The first value in *pathname* that *route* does not take: the router opens its screen for no such address. */
function misfitOf(route: Route, pathname: string): Misfit | undefined {
  for (const [name, value] of valuesOf(route, pathname)) {
    const kind = route.kinds?.[name];
    if (kind !== undefined && !isRouteParam(kind, value)) return { name, kind, value };
  }
  return undefined;
}

const doesNotTake = (route: Route, { name, kind }: Misfit): string =>
  `gives ${route.path} a value for ${name} that is no ${kind}, so its screen does not open`;

const holed = (call: Call): boolean => /\{\w+\}/.test(call.address);
/** Refused as wrong, or failed. Any other refusal can be right for these examples. */
const isWrong = (call: Call): boolean =>
  call.excuse === null && ([400, 422, 500].includes(call.status) || !call.known || holed(call));
const isRefused = (call: Call): boolean => call.status >= 400 || call.said.startsWith(NO_ANSWER);
/** A refusal that says something of this person or these rows, such as "you are no employee". */
const canBeRight = (call: Call): boolean => call.status > 400 && call.status < 500 && !isWrong(call);
const isApiError = (error: unknown): boolean => (error as Error | null)?.name === "ApiError";

/** *call* without the values it asks with: the same for each page of a list, and each time it is asked. */
export const asked = (call: Call): string => `${call.method} ${plain(call.address).replace(/=[^&]*/g, "=")}`;

/** A value in an address that is not of the kind that the route declares, so its screen does not open. */
interface Misfit {
  name: string;
  kind: RouteParamKind;
  value: string;
}

/** What a screen asked for: of the API, and of other hosts by Node's own connections. */
interface Seen {
  calls: Call[];
  outside: string[];
}

/** What a screen shows of a failure, and the error behind it where there is one. */
interface Consequence {
  what: string;
  thrown?: Thrown;
  /** The screen says itself that something failed. */
  shown?: boolean;
  /** The value in the address that the route does not take. */
  misfit?: Misfit;
}

export class Round {
  protected routes: Route[] = [];
  /** One address on a screen for each route that takes a value, and where it stands. */
  private readonly linked = new Map<Route, [string, string]>();
  /** Addresses that the source wrote out: `/orders/lat` would pass for `/orders/:id`. */
  private readonly written = new Map<string, { route: Route; from: string }>();
  private readonly followed = new Set<string>();
  /** The addresses of menu entries that no route opens. Each is said there and not as a link. */
  private readonly lost = new Set<string>();
  private readonly red = new Map<string, Finding>();
  /** The requests that stay open while screens show what they have. None is waited for twice. */
  protected readonly lasting = new Set<string>();
  /** Where the app led on to, and the screens that were asked for there. */
  private readonly ledOn = new Map<string, string[]>();
  /** What the first example row showed on a route that none of them fits. */
  private readonly misfits = new Map<Route, string>();
  /** Routes of which it is told that a link leads to their view for another kind of value. */
  private readonly recovering = new Set<Route>();
  private leftOut: string[] = [];
  /** The screen that is open, and the one that is left while the router is still on its way. */
  private open = START;
  private left = START;
  /** What the screen before this one asked for: a failure can be heard that late. */
  private before: Seen = { calls: [], outside: [] };
  /** What this screen still waits for beside its content. */
  private beside: string | null = null;
  /** What the last guess showed, and whether something of it can still be heard. */
  private shown = "";
  private guessed = false;
  private readonly until: number;
  protected stuck = 0;

  constructor(protected readonly given: Given) {
    this.until = performance.now() + given.limit;
  }

  // ------------------------------------------------------------------ the round

  async run(): Promise<void> {
    const { given } = this;
    const { found } = given;
    const { entries, thrown, leftOut } = showPage(given.page);
    this.leftOut = leftOut;
    if (entries.length === 0) {
      this.note("no screen was opened: index.html has no module script with a `src`, which says what starts the app");
      found.done = true;
      return;
    }
    for (const name of leftOut) this.note(`index.html has a script that this check does not run: ${name}`);
    // The page goes on after a script that fails, and so does the app.
    this.tellThrown(START, thrown.map((error) => ({ error, stack: "" })));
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
    this.routes = routesOf(given.api.hasTenants);
    found.own = this.routes.filter((route) => route.own).length;
    this.checkMenus();
    const first = this.routeAt("/");
    if (first === undefined) this.say('no route opens "/", where the app starts', "the start", []);
    else await this.look("/", first.name, why, first);

    for (const route of this.routes) if (route.byItself && route.gaps === 0 && route.state === "not tried") await this.go(route.path, route.name, route);
    await this.followLinks();
    for (const route of this.routes) if (route.byItself && route.gaps === 1 && route.state === "not tried") await this.openWithRow(route);
    await this.followLinks();
    this.clear();
    if (!this.isOver()) {
      for (const route of this.routes) {
        const { name, own, gaps, state } = route;
        if (own && state === "not tried") {
          this.note(`${name}: not opened, ${gaps > 1 ? "no link on a screen leads to it" : `no example row fits it${this.misfits.get(route) ?? ""}`}`);
        }
      }
    }
    for (const [to, names] of this.ledOn) {
      this.note(`the app leads on to ${to} from ${names.join("; ")}: those screens themselves were not opened`);
    }
    found.unopened = this.routes.filter(({ own, state }) => own && state !== "opened").map(({ path }) => path);
    found.done = true;
    if (this.isOver()) this.note(this.stuck >= MOST_STUCK
      ? `the other screens were not opened: ${MOST_STUCK} did not come to rest`
      : "the other screens were not opened: the time was over");
  }

  /** An app that made no router: it does not start, or it does without the framework's router. */
  private endWithoutRouter(): void {
    const { found } = this.given;
    if (this.judge(START, null)) {
      this.note("no screen was opened: the app does not use the router of @terpjs/react-core, so its screens are not known here");
    }
    found.done = true;
  }

  protected isOver(): boolean {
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
    const { rows, api } = this.given;
    const withId = (id: string): string => route.path.split("/").map((part) => (isGap(part) ? id : part)).join("/");
    const misfits = rows.map(([, id]) => misfitOf(route, withId(id)));
    if (misfits[0] !== undefined && misfits.every(Boolean)) {
      const { name, kind } = misfits[0];
      this.misfits.set(route, `: it declares ${name} as ${kind}, and no id of an example row is one. A link on a screen leads this check to it`);
      return;
    }
    const fitting = rows.filter((_, number) => misfits[number] === undefined);
    const table = tableOf(route.path, rows.map(([path]) => path));
    const names = route.path.toLowerCase().split(/[^a-z0-9]+/).map((word) => word.replace(/id$/, "")).filter((word) => word.length > 2);
    const fits = (path: string): number =>
      path === table ? Infinity : names.filter((word) => path.toLowerCase().includes(word)).length;
    for (const [path, id] of fitting.sort(([one], [other]) => (fits(one) === fits(other) ? 0 : fits(other) - fits(one)))) {
      if (await this.go(withId(id), `${route.name}, with the id of an example row`, route, { id, meant: path === table })) return;
      if (this.shown !== "" && !this.misfits.has(route)) {
        this.misfits.set(route, `: with the id of a row of ${path} ${this.shown.replace(/\.$/, "")}${GUESS}`);
      }
      // It stays loading without asking for this id, so it does the same with the next one.
      if (this.shown === LOADS && !api.calls.some((call) => call.address.includes(id))) break;
    }
  }

  // ------------------------------------------------------------------ one screen

  /** Open *address*, and say whether it was the screen it should be. With an id that was *tried* it may not be. */
  private async go(address: string, name: string, route: Route, tried?: Tried): Promise<boolean> {
    if (this.isOver()) return false;
    if (this.routeAt(this.pathname()) === route) {
      // The router would keep the screen that is open and only change its values.
      this.push(route.path === PROFILE ? "/" : PROFILE);
      await this.rest();
    }
    this.clear();
    this.push(address);
    const why = await this.rest(tried?.id);
    this.open = name;
    if (tried !== undefined && this.isAnotherRow(tried, why, route)) {
      this.given.strays.length = 0;
      watched.thrown = [];
      this.guessed = true;
      return false;
    }
    await this.look(address, name, why, route);
    this.guessed = false;
    return true;
  }

  protected push(address: string): void {
    this.left = this.open;
    watched.from = shownRoutes() ?? null;
    // A form that asks before it is left is not asked.
    watched.router!.history.push(address, undefined, { ignoreBlocker: true });
  }

  /**
   * Nobody led here: an id was tried. A refusal of that id says that it is none of these. An id that is
   * only a guess proves nothing at all, so a screen that fails with it is not judged either.
   */
  private isAnotherRow({ id, meant }: Tried, why: string | null, route: Route): boolean {
    this.shown = "";
    const { calls } = this.given.api;
    const refuses = (call: Call): boolean =>
      call.address.includes(id) && call.known && !holed(call) && call.status >= 400 && call.status < 500;
    if (calls.some((call) => isWrong(call) && !refuses(call))) return false;
    if (calls.some(refuses)) return true;
    if (meant || watched.denied) return false;
    const after = this.consequences(why, false);
    if (after.length > 0 && this.excuse(after, why, false) !== null) return false;
    const there = this.routeAt(this.pathname());
    if (after.length > 0) this.shown = after[0]!.what;
    else if (there !== route) this.shown = `it leads to ${plain(this.pathname())}`;
    return this.shown !== "";
  }

  /** Judge the screen that is open, and then the first row and each tab on it. Whether it opened. */
  protected async look(address: string, name: string, why: string | null, route: Route): Promise<boolean> {
    this.open = name;
    const opened = this.judge(name, why, route.searches && !address.includes("?"));
    const there = this.routeAt(this.pathname());
    const ledOn = there !== undefined && there.path !== route.path;
    // The view for an address with another kind of value is not the screen of the route.
    const isRecovery = misfitOf(route, there?.path === route.path ? this.pathname() : at(address)!.pathname) !== undefined;
    if (route.state !== "opened" && !isRecovery) route.state = !opened ? "failed" : ledOn ? "led on" : "opened";
    if (ledOn) {
      // The screen of the other route opens by itself. This may be the only way to its record.
      if (there.gaps > 0) this.link(there, name);
      if (route.own) this.ledOn.set(plain(this.pathname()), [...(this.ledOn.get(plain(this.pathname())) ?? []), name]);
      return false;
    }
    if (!opened) return false;
    const own = this.routes.filter((one) => one.state === "opened").map((one) => one.own);
    this.given.found.ownOpened = own.filter(Boolean).length;
    this.given.found.others = own.length - this.given.found.ownOpened;
    await this.openRow(address, name);
    await this.openTabs(address, name);
    return true;
  }

  private async openRow(address: string, name: string): Promise<void> {
    const row = main().querySelector<HTMLElement>(marked("dataview-row-open"));
    if (row === null || this.isOver()) return;
    this.clear();
    row.click();
    const from = `the first row on ${name}`;
    const why = await this.rest();
    this.open = from;
    this.judge(from, why);
    const route = this.routeAt(this.pathname());
    if (route) this.link(route, from);
    await this.back(address);
  }

  /** Keep the address that is open now as the one that opens *route*, unless there is one. */
  private link(route: Route, from: string): void {
    if (!this.linked.has(route) && misfitOf(route, this.pathname()) === undefined) this.linked.set(route, [this.pathname(), from]);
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
      this.open = `${name}, tab "${label}"`;
      if (!this.judge(this.open, why)) return;
      await this.back(address);
    }
  }

  private async back(address: string): Promise<void> {
    if (this.pathname() === at(address)?.pathname) return;
    this.push(address);
    await this.rest();
  }

  /** Begin with a new screen. What was heard since the last one was judged is told first. */
  protected clear(): void {
    const { api, lacking } = this.given;
    this.tellThrown(this.open, watched.thrown.splice(0));
    this.tellHeard(this.open);
    this.before = this.seen();
    api.calls = [];
    lacking.length = 0;
    silent.length = 0;
    outside.length = 0;
    watched.denied = false;
    this.beside = null;
  }

  /** Wait until nothing moves any more, and say what is still missing then. */
  protected async rest(guess?: string): Promise<string | null> {
    const { api, moves, patience, answerMs, screenMs } = this.given;
    const start = performance.now();
    const before = api.asked;
    let [seen, quiet, calm] = [-1, 0, 0];
    for (let turns = 0; ; turns += 1) {
      await this.given.importsSettled();
      await new Promise((turn) => setTimeout(turn, 0));
      this.tellThrown(this.left, watched.thrown.filter(({ isLeft }) => isLeft));
      watched.thrown = watched.thrown.filter(({ isLeft }) => !isLeft);
      const open = api.open.filter((call) => !this.lasting.has(asked(call)));
      const missing = this.missing(open.length > 0, guess);
      quiet = moves.count === seen && open.length === 0 ? quiet + 1 : 0;
      calm = missing === null ? calm + 1 : 0;
      seen = moves.count;
      if (missing === null && (quiet >= QUIET || calm >= CALM)) return null;
      if (api.asked - before > MOST_REQUESTS) {
        this.stuck += 1;
        return `it does not stop asking: ${MOST_REQUESTS} requests and more`;
      }
      const passed = performance.now() - start;
      const isLong = missing === LOADS ? turns > patience : missing === WAITS && passed > answerMs;
      if (isLong && this.goesOnBeside(open, passed > screenMs)) return null;
      if (quiet > patience || passed > screenMs) {
        this.stuck += guess === undefined && !(missing === LOADS && silent.length > 0) ? 1 : 0;
        return missing;
      }
    }
  }

  /** Whether the screen has opened though it still waits, and for what: this check may be the reason. */
  private goesOnBeside(open: Call[], isLast: boolean): boolean {
    if (!document.querySelector(marked("page")) || main().querySelector(SKELETON)) return false;
    const content = showsContent();
    if (open.length > 0) {
      if (!content || (main().querySelector(LOADING) && !isLast)) return false;
      for (const call of open) this.lasting.add(asked(call));
      const requests = [...new Set(open.map((call) => `${call.method} ${plain(call.address)}`))].join(", ");
      this.beside = `it shows its content and still waits for an answer: ${requests}`;
      return true;
    }
    const good = this.given.api.calls.filter((call) => call.status > 0 && call.status < 400);
    const again = good.find((call) => good.filter((other) => asked(other) === asked(call)).length >= AGAIN);
    if (content) this.beside = "it still shows that it is loading, beside its content";
    else if (again) {
      this.beside = `it shows that it is loading and keeps asking ${again.method} ${plain(again.address)}: it waits for another answer, and no worker runs in this check`;
    }
    return this.beside !== null;
  }

  /** What this screen still waits for. Nothing, once it failed: nothing more will come. */
  private missing(isAsking: boolean, guess?: string): string | null {
    const { api } = this.given;
    const { router } = watched;
    if (isAsking) return WAITS;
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
    const wrong = this.given.api.calls.filter(isWrong);
    for (const call of wrong) this.say(asWords(call), name, [call.line]);
    const after = this.consequences(why, wrong.length > 0);
    this.tell(name, after, after.length > 0 ? this.excuse(after, why, incomplete && wrong.length === 0) : null);
    watched.thrown = [];
    this.tellHeard(name);
    if (this.beside !== null) this.note(`${name}: ${this.beside}`);
    if (this.routeAt(this.pathname())) this.readLinks(name);
    return wrong.length === 0 && after.length === 0;
  }

  /** Say *faults* on the screen *name*, or name them with the *excuse* they have. */
  private tell(name: string, faults: Consequence[], excuse: string | null): void {
    const { root, found } = this.given;
    const line = ({ thrown }: Consequence): string | null =>
      thrown === undefined ? null : ownLine((thrown.error as Error | null)?.stack, root) ?? ownLine(thrown.stack, root);
    if (excuse !== null) {
      // With what went wrong: the excuse is for the whole screen, and it may explain only a part.
      const told = faults.map((one) => one.what + (line(one) === null ? "" : ` at ${line(one)}`));
      return this.note(`${name}: ${[...new Set(told)].join("; ")}; not judged, ${excuse}`);
    }
    for (const one of faults) {
      found.threw ||= one.thrown !== undefined;
      this.say(one.what, name, [line(one)]);
    }
  }

  /** Tell what nobody handled and is not told yet, on its own: no screen shows it, and it can come late. */
  private tellHeard(name: string): void {
    const { strays } = this.given;
    const isExplained = [...this.before.calls, ...this.given.api.calls].some(isWrong);
    const unhandled = strays.splice(0)
      .filter((stray) => (stray as Error | null)?.name !== "AbortError" && !(isExplained && isApiError(stray)))
      .map((stray) => ({ what: `a failure is left unhandled: ${said(stray)}${HEARD}`, thrown: { error: stray, stack: "" } }));
    this.tellEach(name, unhandled);
  }

  /** Tell what the screen *name* threw when it was not judged any more. */
  private tellThrown(name: string, thrown: Thrown[]): void {
    this.tellEach(name, thrown.map((one) => ({ what: inWords(one.error), thrown: one })));
  }

  private tellEach(name: string, faults: Consequence[]): void {
    const [now, before] = [this.seen(), this.before];
    const both = { calls: [...before.calls, ...now.calls], outside: [...before.outside, ...now.outside] };
    for (const one of faults) {
      const guess = this.guessed ? "it may come from the screen before, which was opened with the id of something else" : null;
      this.tell(name, [one], this.excuse([one], null, false, both) ?? guess);
    }
  }

  /** What the screen itself shows of a failure, unless a wrong request already explains it. */
  private consequences(why: string | null, explained: boolean): Consequence[] {
    const thrown = watched.thrown.filter(({ error }) => !(explained && isApiError(error)));
    if (thrown.length > 0) return thrown.map((one) => ({ what: inWords(one.error), thrown: one, shown: isNotFound(one.error) }));
    if (explained) return [];
    const route = this.routeAt(this.pathname());
    if (watched.denied && route !== undefined) (this.given.found.closed ??= []).push(route.path);
    if (watched.denied) return [{ what: `nobody may open it${route?.requires ?? ""}` }];
    if (this.routes.length > 0 && route === undefined) return [{ what: `it leads to ${this.pathname()}, which no route opens` }];
    const misfit = route && route.invalidParamsView === undefined ? misfitOf(route, this.pathname()) : undefined;
    if (misfit !== undefined) return [{ what: `it ${doesNotTake(route!, misfit)}`, misfit }];
    const refused = this.given.api.calls.filter(isRefused).map(asWords);
    const answers = refused.length > 0 ? ` (${[...new Set(refused)].join("; ")})` : "";
    const error = this.shownError();
    if (error !== null) return [{ what: `it shows an error: ${plain(error)}${answers}`, shown: true }];
    return why === null ? [] : [{ what: `${why}${answers}` }];
  }

  /** What the screen that is open now has asked for. */
  private seen(): Seen {
    return { calls: this.given.api.calls, outside: [...outside] };
  }

  /** Why a screen that failed says nothing about the app, where that is so. */
  private excuse(after: Consequence[], why: string | null, incomplete: boolean, seen = this.seen()): string | null {
    const { lacking } = this.given;
    const { calls } = seen;
    const misfit = after.find((one) => one.misfit)?.misfit;
    if (misfit !== undefined) return this.excuseOf(misfit);
    for (const call of calls) {
      if (call.excuse !== null) return call.excuse;
      // As `backend-reads` has it: a declared error of a system that is not there on this machine.
      if (call.status > 500 && call.status <= 504) return `${asWords(call)}, which can be right on this machine`;
    }
    const [host] = seen.outside;
    if (host !== undefined) return `it calls ${host}, and this check opens no connection`;
    const refusals = calls.filter(isRefused);
    if (refusals.length > 0 && refusals.every(canBeRight) && after.every(({ shown, thrown }) => shown || isApiError(thrown?.error))) {
      const answers = [...new Set(refusals.map(asWords))].join("; ");
      const told = after.some(({ what }) => what.includes(answers));
      return `${told ? "that" : `${answers}, which`} can be right for the administrator of this check`;
    }
    if (why === LOADS && silent.length > 0) {
      return `it waits for a message from ${silent[0]}, and nothing arrives there in this check: ${STAND_IN}`;
    }
    const cause = after.map(({ thrown }) => causeHere(thrown?.error)).find((one) => one !== null);
    if (cause !== undefined) return cause;
    if (lacking.length > 0 && (after[0]?.thrown || why === LOADS)) return lacks(lacking[0]!);
    if (this.leftOut.length > 0 && after.some(({ thrown }) => (thrown?.error as Error | null)?.name === "TypeError")) {
      return `it may need the script of index.html that this check does not run: ${this.leftOut.join(", ")}`;
    }
    return incomplete && !watched.denied ? "it was opened without the values its route declares in the address" : null;
  }

  /** An example row has a plain text where its field does not say what it takes. Its id and its numbers are what they are. */
  private excuseOf({ kind, value }: Misfit): string | null {
    const { api } = this.given;
    if (isRouteParam("uuid", value) || isRouteParam("integer", value)) return null;
    if (api.told(value)) return "that value is the text of an example row";
    // A screen can join two fields to one slug, and that is no slug when one of the two is none.
    const holds = kind === "slug" && api.toldWithin(value, (text) => /[\p{L}\p{N}]/u.test(text) && !isRouteParam(kind, text));
    return holds ? "that value holds the text of an example row" : null;
  }

  protected shownError(): string | null {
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
      const address = pathname + search;
      if (route.gaps === 0) {
        if (!route.byItself && !this.linked.has(route)) this.linked.set(route, [address, from]);
        continue;
      }
      const misfit = misfitOf(route, pathname);
      const excuse = misfit === undefined ? null : this.excuseOf(misfit);
      if (misfit !== undefined && (excuse !== null || route.invalidParamsView === undefined)) {
        const fault = { what: `a link ${doesNotTake(route, misfit)}` };
        this.tell(`"${words(link)}" (${plain(address)}) on ${name}`, [fault], excuse);
        continue;
      }
      if (misfit !== undefined && !this.recovering.has(route)) {
        this.recovering.add(route);
        const { path, view, invalidParamsView } = route;
        this.note(`a link on ${name} gives ${path} a value for ${misfit.name} that is no ${misfit.kind}: it opens ${invalidParamsView}, the view for such an address, and not ${view}`);
      }
      if (misfit === undefined && valuesOf(route, pathname).some(([, value]) => this.given.api.told(value))) {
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

  protected pathname(): string {
    return watched.router?.state.location.pathname ?? "/";
  }

  protected routeAt(pathname: string): Route | undefined {
    if (!isReadable(pathname)) return undefined;
    return this.routes.filter((route) => route.pattern.test(pathname)).sort(asTheRouter)[0];
  }

  protected note(text: string): void {
    if (!this.given.found.notes.includes(text)) this.given.found.notes.push(text);
  }

  protected say(what: string, on: string, lines: (string | null)[]): void {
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

function asWords(call: Call): string {
  const request = `${call.method} ${plain(call.address)}`;
  if (holed(call)) {
    return `${request} still holds a name in braces: give the client that value as params: { path: { ... } } (it answers ${call.status})`;
  }
  const answer = `${request} ${call.status === 0 ? call.said : `answers ${call.status} ${call.said}`}`.trim();
  if (call.known) return answer;
  return `${answer}: no operation of the API ${call.status === 405 ? `at this address takes ${call.method}` : "has this address"}`;
}

function routesOf(hasTenants: boolean): Route[] {
  const routes = watched.manifests
    .flatMap((module) => module.routes.map((route) => ({ ...route, module: module.name, own: module.name !== PACKAGED })));
  const builtIn = [{ path: PROFILE, view: "profile" }, { path: SWITCH_TENANT, view: "switch-tenant" }];
  for (const one of builtIn) if (!routes.some(({ path }) => path === one.path)) routes.push({ ...one, module: PACKAGED, own: false });
  return routes.map(({ path, view, module, role, permission, search, own, params, invalidParamsView }) => {
    const asked = [role && `role "${role}"`, permission && `permission "${permission}"`].filter(Boolean).join(" and ");
    const isForTenants = !own && (path === SWITCH_TENANT || FOR_TENANTS.test(permission ?? ""));
    return {
      path, own, module, role, permission, name: `${path} (${view})`, pattern: pattern(path), state: "not tried",
      gaps: path.split("/").filter(isGap).length,
      kinds: params,
      view, invalidParamsView,
      searches: (search ?? []).length > 0,
      byItself: hasTenants || !isForTenants,
      requires: asked && `: it asks for ${asked}, which the administrator of this check does not have`,
    };
  });
}

/** Open every screen of the app that `given.start` starts, and fill `given.found`. */
export function openScreens(given: Given): Promise<void> {
  return new Round(given).run();
}
