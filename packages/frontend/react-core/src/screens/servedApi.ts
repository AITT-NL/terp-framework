/**
 * The browser around an app that `frontend-screens` opens: the way to the app's own API, and
 * stand-ins for what jsdom does not have (ADR 0257). What the app asks of another host is refused
 * here where it goes through `fetch`, and in `vitest.screens.network.ts` where it goes through Node.
 */
import { installDialogPolyfill } from "../testing";

/**
 * Taken when this module loads. The check's configuration loads it before the setup files of the
 * app's tests, which may put a stand-in in the place of `fetch`.
 */
const realFetch = globalThis.fetch;
const RealRequest = globalThis.Request;
const realSockets = { WebSocket: globalThis.WebSocket, EventSource: globalThis.EventSource };

/** The first thing every app asks, wherever it has its API. */
const SESSION = "/api/v1/auth/refresh";

/** Who is signed in: the answer says whether the app has tenants. */
const ME = "/api/v1/me/";

/** What the app's process says of an answer that proves nothing: see `served_app.py`. */
const EXCUSE = "x-terp-excuse";

/** What it says of an address that no operation of the API has, or none with that method. */
const NO_OPERATION = "x-terp-no-operation";

/** What it says of a refusal by the module's guard: what the guard asked for, and the module. */
const GUARD = "x-terp-guard";

/** What an app sends to sign its person out. */
const SIGN_OUT = "/api/v1/auth/logout";

/** What is said of a request that nothing answered. */
export const NO_ANSWER = "gets no answer";

const UUID = /[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}/gi;

/** One request of the app, and what came of it. */
export interface Call {
  method: string;
  /** As the app wrote it, after the address of its API. */
  address: string;
  /** 0 while there is no answer. */
  status: number;
  said: string;
  /** The app's own line that asked. */
  line: string | null;
  /** Why the answer says nothing about the app, where it does not. */
  excuse: string | null;
  /** The API has an operation at this address, with this method. */
  known: boolean;
  /** What the guard of a module asked for, where it refused the request. */
  guard: { needs: string; module: string } | null;
}

export type Ask = (address: string, init: RequestInit) => Promise<Response>;

/** The app's API as the check's own process serves it on this machine. */
export function onThisMachine(port: number): Ask {
  return (address, init) => realFetch(`http://127.0.0.1:${port}${address}`, init);
}

/** *text* as a finding shows it: the same for each row, and for each time it is asked. */
export function plain(text: string): string {
  return text.replace(/,?\s*"request_id":\s*"[^"]*"/, "").replace(UUID, "<id>");
}

/** The words of *text*, without what stands between them. */
export const wordsOf = (text: string): string[] => text.split(/[^\p{L}\p{N}]+/u).filter(Boolean);

function decoded(address: string): string {
  try {
    return decodeURI(address);
  } catch {
    return address;
  }
}

/** The first line of the app's own source in a stack, as `frontend/src/...:12`. */
export function ownLine(stack: string | undefined, root: string): string | null {
  for (const line of (stack ?? "").replaceAll("\\", "/").split("\n")) {
    const at = line.indexOf(`${root}/`);
    if (at < 0 || line.includes("node_modules")) continue;
    const place = /^([^?():]+)[^:]*:(\d+)/.exec(line.slice(at + root.length + 1));
    if (place) return `frontend/${place[1]}:${place[2]}`;
  }
  return null;
}

export class ServedApi {
  /** The requests of the screen that is open now. */
  calls: Call[] = [];
  /** Requests without an answer yet, whichever screen asked, and how many there ever were. */
  open: Call[] = [];
  asked = 0;
  /** Whether a request to sign out waits for ever. The app then shows this person its next screen too. */
  staysSignedIn = false;
  /** Whether the app has tenants, by its own answer to who is signed in (ADR 0284). */
  hasTenants = false;
  private readonly values = new Set<string>();
  private address = window.location.origin;

  constructor(
    private readonly ask: Ask,
    private readonly token: string,
    private readonly root: string,
    /** Called whenever something happened. */
    private readonly moved: () => void,
  ) {}

  /**
   * Whether *text* is a value of an answer. What the API never said was written in the app's source,
   * also when a longer word of an answer holds it, as "late" holds "lat".
   */
  told(text: string): boolean {
    return this.values.has(text);
  }

  /** Whether *text* holds a value of an answer that *counts*. */
  toldWithin(text: string, counts: (value: string) => boolean): boolean {
    return [...this.values].some((value) => value !== "" && text.includes(value) && counts(value));
  }

  /** Whether *word* is one of the words of such a value, as "Big" is of "Big order". */
  toldWord(word: string): boolean {
    return [...this.values].some((value) => wordsOf(value).includes(word));
  }

  private keep(answer: unknown): void {
    if (typeof answer === "string" || typeof answer === "number") this.values.add(String(answer));
    else if (typeof answer === "object") for (const part of Object.values(answer ?? {})) this.keep(part);
  }

  readonly fetch = async (input: RequestInfo | URL, init?: RequestInit): Promise<Response> => {
    const request = new Request(input, init);
    const { href, pathname, origin } = new URL(request.url);
    if (pathname.endsWith(SESSION)) {
      this.address = href.slice(0, href.indexOf(SESSION));
      return Response.json({ access_token: this.token, token_type: "bearer", expires_in: 900 });
    }
    if (this.staysSignedIn && pathname.endsWith(SIGN_OUT)) return new Promise(() => {});
    const own = [`${this.address}/api/`, `${this.address}/health`].some((start) => href.startsWith(start));
    const address = own ? href.slice(this.address.length) : href;
    const stack = new Error().stack;
    const call: Call = {
      method: request.method, address: decoded(address), status: 0, said: "", line: ownLine(stack, this.root),
      excuse: null, known: true, guard: null,
    };
    this.calls.push(call);
    if (!own) {
      call.excuse = origin === window.location.origin
        ? `it asks for ${pathname}, which is not served here`
        : `it calls ${new URL(href).host}, and this check opens no connection`;
      throw new TypeError(`terp verify: ${call.excuse}`);
    }
    this.open.push(call);
    this.asked += 1;
    this.moved();
    try {
      return await Promise.race([this.answer(call, address, request), givenUp(request.signal)]);
    } catch (error) {
      if (error !== request.signal.reason) call.said = `${NO_ANSWER}: ${String(error)}`;
      throw error;
    } finally {
      this.open = this.open.filter((other) => other !== call);
      this.moved();
    }
  };

  private async answer(call: Call, address: string, request: Request): Promise<Response> {
    const body = ["GET", "HEAD"].includes(request.method) ? undefined : await request.arrayBuffer();
    const answer = await this.ask(address, { method: request.method, headers: request.headers, body });
    call.excuse = answer.headers.get(EXCUSE);
    if (call.excuse !== null) call.excuse = decodeURIComponent(call.excuse);
    call.known = !answer.headers.has(NO_OPERATION);
    const [needs, module] = decodeURIComponent(answer.headers.get(GUARD) ?? "").split(" ");
    if (needs) call.guard = { needs, module: module ?? "" };
    const kind = answer.headers.get("content-type") ?? "";
    if (kind.startsWith("text/event-stream")) {
      call.status = answer.status;
      return answer;
    }
    const content = await answer.arrayBuffer();
    if (/json|text/.test(kind)) {
      const text = new TextDecoder().decode(content);
      call.said = plain(text).slice(0, 300);
      const holds = answer.ok ? parsed(text) : null;
      if (answer.ok) this.keep(holds);
      if (answer.ok && call.address === ME) this.hasTenants = Boolean((holds as { tenancy?: unknown } | null)?.tenancy);
    }
    call.status = answer.status;
    const empty = [204, 205, 304].includes(answer.status);
    return new Response(empty ? null : content, { status: answer.status, headers: answer.headers });
  }
}

/** What *text* holds: the values of JSON, or else its words. */
function parsed(text: string): unknown {
  try {
    return JSON.parse(text);
  } catch {
    return text.split(/\s+/);
  }
}

/**
 * Fails when the app itself gives up a request, as a screen does that closes. A limit on the time
 * is not kept: on a busy machine it would end a request that is only slow.
 */
function givenUp(signal: AbortSignal): Promise<never> {
  return new Promise((_, reject) => {
    const stop = () => {
      if ((signal.reason as Error | undefined)?.name !== "TimeoutError") reject(signal.reason);
    };
    if (signal.aborted) stop();
    signal.addEventListener("abort", stop);
  });
}

/** Where the screen that is open now has connected to, on which nothing ever arrives. */
export const silent: string[] = [];

/** What the screen that is open now reached for with Node's own connections, each refused. */
export const outside: string[] = [];

/** An event source or a web socket on which nothing ever arrives. */
class Silent extends EventTarget {
  static readonly CONNECTING = 0;
  static readonly OPEN = 1;
  static readonly CLOSING = 2;
  static readonly CLOSED = 3;
  readyState = Silent.CONNECTING;
  onopen: ((event: Event) => void) | null = null;
  constructor(readonly url: string) {
    super();
    silent.push(String(url));
    queueMicrotask(() => {
      if (this.readyState !== Silent.CONNECTING) return;
      this.readyState = Silent.OPEN;
      const event = new Event("open");
      this.onopen?.(event);
      this.dispatchEvent(event);
    });
  }
  send(): void {}
  close(): void {
    this.readyState = Silent.CLOSED;
  }
}

/**
 * What only Node does for the check. The package has no types of Node, so `vitest.screens.network.ts`
 * puts it here.
 */
export const inNode = {
  /** The text of a file in the app's public folder, by its address, where there is one. */
  publicFile: (_address: string): string | null => null,
  /** Run a script as a browser does: what it declares is there for every other one. */
  run: (_program: string, _name: string): void => {},
  /** Whether the package in *folder* has another build for browsers than the one with *file*. */
  hasBrowserBuild: (_folder: string, _file: string): boolean => false,
};

/**
 * What observes the size or the place of an element. As in a browser it tells once, and not at once,
 * how that is: the size of the page, and in view. After that nothing changes here.
 */
class Watcher {
  private readonly watched = new Set<Element>();
  constructor(private readonly heard: (entries: unknown[], watcher: Watcher) => void) {}
  observe(target: Element): void {
    if (this.watched.has(target)) return;
    this.watched.add(target);
    const { innerWidth: width, innerHeight: height } = window;
    const place = { x: 0, y: 0, top: 0, left: 0, width, height, right: width, bottom: height };
    const size = [{ inlineSize: width, blockSize: height }];
    setTimeout(() => {
      if (!this.watched.has(target)) return;
      this.heard([{
        target, contentRect: place, borderBoxSize: size, contentBoxSize: size, devicePixelContentBoxSize: size,
        boundingClientRect: place, intersectionRect: place, rootBounds: place, isIntersecting: true, intersectionRatio: 1,
        time: performance.now(),
      }], this);
    }, 0);
  }
  unobserve(target: Element): void {
    this.watched.delete(target);
  }
  disconnect(): void {
    this.watched.clear();
  }
  takeRecords(): [] {
    return [];
  }
}

const nothing = (): void => {};

/** A box without a size, as jsdom gives for every element. */
const box = (): DOMRect => document.createElement("i").getBoundingClientRect();

/** A measure of a drawing, as the attribute *name* says. */
function length(name: string) {
  return function (this: Element) {
    const value = Number.parseFloat(this.getAttribute(name) ?? "") || 0;
    return { baseVal: { value, valueInSpecifiedUnits: value }, animVal: { value, valueInSpecifiedUnits: value } };
  };
}

/** jsdom works out no place for what is moved, so it stands where it would without. */
const transform = () => ({ baseVal: { numberOfItems: 0, consolidate: () => null }, animVal: { numberOfItems: 0 } });

/** An animation that has ended as soon as it began. */
function animate(): Animation {
  const animation = Object.assign(new EventTarget(), {
    playState: "finished", onfinish: null as (() => void) | null, finished: Promise.resolve() as Promise<unknown>,
    play: nothing, pause: nothing, cancel: nothing, finish: nothing, reverse: nothing, commitStyles: nothing,
    persist: nothing, updatePlaybackRate: nothing,
  });
  animation.finished = Promise.resolve().then(() => {
    animation.onfinish?.();
    animation.dispatchEvent(new Event("finish"));
    return animation;
  });
  return animation as unknown as Animation;
}

/** Give *owner* what it does not have. */
function fill(owner: object, features: Record<string, unknown>): void {
  for (const [name, value] of Object.entries(features)) {
    if (!(name in owner)) Object.defineProperty(owner, name, { value, configurable: true, writable: true });
  }
}

/**
 * Make this environment enough of a browser. What a setup file of the app put in place stays, but
 * for `fetch`: that is *fetch*. What the environment itself connects with is replaced.
 */
export function likeABrowser(fetch: typeof globalThis.fetch): void {
  const here = globalThis as unknown as Record<string, unknown>;
  // Node's Request refuses an address without its origin, which a browser completes.
  class Request extends RealRequest {
    constructor(input: RequestInfo | URL, init?: RequestInit) {
      super(input instanceof RealRequest ? input : new URL(input as string, window.location.href), init);
    }
    static [Symbol.hasInstance](one: unknown): boolean {
      return one instanceof RealRequest;
    }
  }
  Object.assign(here, { fetch, Request, scrollTo: nothing });
  for (const [name, real] of Object.entries(realSockets)) if (here[name] === real) here[name] = Silent;
  // jsdom's own opens a connection. Without it a library asks through fetch, or the screen is named.
  delete here.XMLHttpRequest;
  here.ResizeObserver ??= Watcher;
  here.IntersectionObserver ??= Watcher;
  here.matchMedia ??= (media: string) =>
    Object.assign(new EventTarget(), {
      media, matches: false, onchange: null, addListener: nothing, removeListener: nothing,
    });
  fill(Element.prototype, {
    scrollIntoView: nothing, scrollTo: nothing, scroll: nothing, scrollBy: nothing, animate, getAnimations: () => [],
    checkVisibility: () => true,
  });
  fill(HTMLElement.prototype, { showPopover: nothing, hidePopover: nothing, togglePopover: () => false });
  if (!("innerText" in HTMLElement.prototype)) {
    Object.defineProperty(HTMLElement.prototype, "innerText", Object.getOwnPropertyDescriptor(Node.prototype, "textContent")!);
  }
  fill(HTMLImageElement.prototype, { decode: async () => undefined });
  fill(SVGElement.prototype, {
    getBBox: box, getTotalLength: () => 0, getPointAtLength: box, getComputedTextLength: () => 0,
  });
  for (const [name, get] of Object.entries({ width: length("width"), height: length("height"), transform })) {
    if (!(name in SVGElement.prototype)) Object.defineProperty(SVGElement.prototype, name, { get, configurable: true });
  }
  fill(Range.prototype, { getClientRects: () => [], getBoundingClientRect: box });
  fill(navigator, { sendBeacon: () => true });
  fill(window, {
    requestIdleCallback: (call: IdleRequestCallback) => setTimeout(call, 0, { didTimeout: false, timeRemaining: () => 50 }),
    cancelIdleCallback: (asked: number) => clearTimeout(asked),
    visualViewport: Object.assign(new EventTarget(), {
      width: window.innerWidth, height: window.innerHeight, scale: 1, offsetLeft: 0, offsetTop: 0, pageLeft: 0, pageTop: 0,
    }),
  });
  const fonts = Object.assign(new EventTarget(), {
    status: "loaded", size: 0, check: () => true, load: async () => [], add: nothing, delete: nothing, clear: nothing,
    forEach: nothing,
  });
  fill(document, { fonts: Object.assign(fonts, { ready: Promise.resolve(fonts) }), scrollingElement: document.documentElement });
  // Node reads no file that jsdom made. A link to it leads to no page of the app.
  const { createObjectURL } = URL;
  URL.createObjectURL = (file) => {
    try {
      return createObjectURL(file);
    } catch (error) {
      if (!(file instanceof Blob)) throw error;
      return "blob:nodedata:terp-verify";
    }
  };
  installDialogPolyfill();
}
