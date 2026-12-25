/**
 * The browser around an app that `frontend-screens` opens: the way to the app's own API, and
 * stand-ins for what jsdom does not have (ADR 0257). No connection leaves the machine.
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

/** What the app's process says of an answer that proves nothing: see `served_app.py`. */
const EXCUSE = "x-terp-excuse";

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
  /** Requests without an answer yet, and all there ever were. */
  open = 0;
  asked = 0;
  private answers = "";
  private address = window.location.origin;

  constructor(
    private readonly ask: Ask,
    private readonly token: string,
    private readonly root: string,
    /** Called whenever something happened. */
    private readonly moved: () => void,
  ) {}

  /** Whether the API ever said *text*. What it never said was written in the app's source. */
  told(text: string): boolean {
    return this.answers.includes(text);
  }

  readonly fetch = async (input: RequestInfo | URL, init?: RequestInit): Promise<Response> => {
    const request = new Request(input, init);
    const { href, pathname, origin } = new URL(request.url);
    if (pathname.endsWith(SESSION)) {
      this.address = href.slice(0, href.indexOf(SESSION));
      return Response.json({ access_token: this.token, token_type: "bearer", expires_in: 900 });
    }
    const own = [`${this.address}/api/`, `${this.address}/health`].some((start) => href.startsWith(start));
    const address = own ? href.slice(this.address.length) : href;
    const stack = new Error().stack;
    const call: Call = {
      method: request.method, address: decoded(address), status: 0, said: "", line: ownLine(stack, this.root),
      excuse: null,
    };
    this.calls.push(call);
    if (!own) {
      call.excuse = origin === window.location.origin
        ? `it asks for ${pathname}, which is not served here`
        : `it calls ${new URL(href).host}, and this check opens no connection`;
      throw new TypeError(`terp verify: ${call.excuse}`);
    }
    this.open += 1;
    this.asked += 1;
    this.moved();
    try {
      return await Promise.race([this.answer(call, address, request), givenUp(request.signal)]);
    } catch (error) {
      if (error !== request.signal.reason) call.said = `${NO_ANSWER}: ${String(error)}`;
      throw error;
    } finally {
      this.open -= 1;
      this.moved();
    }
  };

  private async answer(call: Call, address: string, request: Request): Promise<Response> {
    const body = ["GET", "HEAD"].includes(request.method) ? undefined : await request.arrayBuffer();
    const answer = await this.ask(address, { method: request.method, headers: request.headers, body });
    call.excuse = answer.headers.get(EXCUSE);
    if (call.excuse !== null) call.excuse = decodeURIComponent(call.excuse);
    const kind = answer.headers.get("content-type") ?? "";
    if (kind.startsWith("text/event-stream")) {
      call.status = answer.status;
      return answer;
    }
    const content = await answer.arrayBuffer();
    if (/json|text/.test(kind)) {
      const text = new TextDecoder().decode(content);
      call.said = plain(text).slice(0, 300);
      if (answer.ok) this.answers += text;
    }
    call.status = answer.status;
    const empty = [204, 205, 304].includes(answer.status);
    return new Response(empty ? null : content, { status: answer.status, headers: answer.headers });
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

/** What observes an element that never changes its size or its place. */
class Watcher {
  observe(): void {}
  unobserve(): void {}
  disconnect(): void {}
  takeRecords(): [] {
    return [];
  }
}

const nothing = (): void => {};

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
  const element = Element.prototype as unknown as Record<string, unknown>;
  element.scrollIntoView ??= nothing;
  element.scrollTo ??= nothing;
  installDialogPolyfill();
}
