// @vitest-environment jsdom
/** The way from an app to its API, and the stand-ins around it, for `frontend-screens` (ADR 0257). */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type * as Served from "./servedApi";

const real = vi.hoisted(() => vi.fn<typeof fetch>(async () => new Response("real")));
vi.hoisted(() => {
  globalThis.fetch = real;
});

const parts = import.meta.glob("./servedApi.ts");

/** The module, asserted to exist so its absence is this test's failure. */
async function part(): Promise<typeof Served> {
  expect(Object.keys(parts), "react-core opens no screens").toContain("./servedApi.ts");
  return (await parts["./servedApi.ts"]!()) as typeof Served;
}

const kept = ["fetch", "Request", "XMLHttpRequest", "WebSocket", "EventSource", "scrollTo", "ResizeObserver", "IntersectionObserver", "matchMedia"] as const;
const here = globalThis as unknown as Record<string, unknown>;
const before = new Map<string, unknown>();

beforeEach(() => {
  for (const name of kept) before.set(name, here[name]);
});
afterEach(() => {
  for (const [name, value] of before) {
    if (value === undefined) delete here[name];
    else here[name] = value;
  }
});

type Asked = { address: string; init: RequestInit };

async function served(answer: (asked: Asked) => Response | Promise<Response>) {
  const { ServedApi, likeABrowser } = await part();
  const asked: Asked[] = [];
  const moved = vi.fn();
  const api = new ServedApi(async (address, init) => {
    asked.push({ address, init });
    return answer({ address, init });
  }, "the-token", "/project/frontend", moved);
  likeABrowser(api.fetch);
  return { api, asked, moved };
}

describe("a request of the app", () => {
  it("reaches the API with what the app sent, however the app wrote its address", async () => {
    const { api, asked, moved } = await served(() => Response.json({ name: "First order" }));
    await fetch("/api/v1/orders/?q=a%20b");
    await fetch(new URL("/health/live", window.location.href));
    const saved = await fetch(new Request("/api/v1/orders/", { method: "POST", body: '{"name":"x"}', headers: { "x-own": "1" } }));
    expect(await saved.json()).toEqual({ name: "First order" });
    expect(asked.map(({ address }) => address)).toEqual(["/api/v1/orders/?q=a%20b", "/health/live", "/api/v1/orders/"]);
    expect(asked[2]!.init.method).toBe("POST");
    expect(new Headers(asked[2]!.init.headers).get("x-own")).toBe("1");
    expect(new TextDecoder().decode(asked[2]!.init.body as ArrayBuffer)).toBe('{"name":"x"}');
    expect(api.calls.map(({ address, status, excuse }) => [address, status, excuse])).toEqual([
      ["/api/v1/orders/?q=a b", 200, null], ["/health/live", 200, null], ["/api/v1/orders/", 200, null],
    ]);
    expect([api.open, api.asked, moved.mock.calls.length]).toEqual([[], 3, 6]);
    expect([api.told("First order"), api.told("Second")]).toEqual([true, false]);
  });

  it("knows each value that an answer holds, and not a part of one", async () => {
    const { api } = await served(({ address }) => address.endsWith("text") ? new Response("late 12") : Response.json({
      items: [{ status: "delivered", number: 7, open: true, gone: null, tags: ["to do"] }], total: 70,
    }));
    await fetch("/api/v1/orders/");
    await fetch("/api/v1/text");
    expect(["delivered", "7", "70", "to do", "late", "12"].filter((value) => !api.told(value))).toEqual([]);
    expect(["deliver", "status", "0", "to", "lat", "", "true"].filter((value) => api.told(value))).toEqual([]);
  });

  it("is signed in without the API, and tells where the app has its API", async () => {
    const { api, asked } = await served(() => Response.json({}));
    const session = await fetch("https://api.example.test/desk/api/v1/auth/refresh", { method: "POST" });
    expect(await session.json()).toMatchObject({ access_token: "the-token", token_type: "bearer" });
    expect(asked).toEqual([]);
    await fetch("https://api.example.test/desk/api/v1/me/");
    expect(asked.map(({ address }) => address)).toEqual(["/api/v1/me/"]);
    await expect(fetch("/api/v1/me/")).rejects.toThrow("it asks for /api/v1/me/, which is not served here");
    await expect(fetch("https://other.example.test/a")).rejects.toThrow("it calls other.example.test, and this check opens no connection");
    expect(asked).toHaveLength(1);
    expect(api.calls.map(({ excuse }) => excuse !== null)).toEqual([false, true, true]);
  });

  it("keeps what a refusal said without what differs each time, and the excuse of the process", async () => {
    const { api } = await served(() => Response.json(
      { detail: "No 0b8f4c4e-5a27-4c0e-9d5e-0a4f0f1f2a3b", request_id: "r-1" },
      { status: 500, headers: { "x-terp-excuse": "this%20machine%20lacks%20it" } },
    ));
    await fetch("/api/v1/%E0%A4%A");
    expect(api.calls[0]).toMatchObject({ status: 500, said: '{"detail":"No <id>"}', excuse: "this machine lacks it", address: "/api/v1/%E0%A4%A" });
    // An answer that refuses holds no example row, so none of its values is one.
    expect(api.told("No 0b8f4c4e-5a27-4c0e-9d5e-0a4f0f1f2a3b")).toBe(false);
  });

  it("tells an address that no operation has from a refusal", async () => {
    const { api } = await served(({ address }) => Response.json({}, { status: 404, headers: address.endsWith("ordres") ? { "x-terp-no-operation": "1" } : {} }));
    await fetch("/api/v1/ordres");
    await fetch("/api/v1/orders/1");
    expect(api.calls.map(({ known }) => known)).toEqual([false, true]);
  });

  it("tells what the guard of a module asked for, and lets nobody sign out who has to stay", async () => {
    const refused = (guard: string) => new Response("{}", { status: 403, headers: { "x-terp-guard": guard } });
    const { api, asked } = await served(({ address }) => (
      address === "/api/v1/rows/1" ? Response.json({}, { status: 403 }) : refused(address.endsWith("orders/") ? "role%3Aeditor%20desk" : "no_policy")
    ));
    await Promise.all(["/api/v1/orders/", "/api/v1/none/", "/api/v1/rows/1"].map((address) => fetch(address, { method: "POST" })));
    expect(api.calls.map(({ guard }) => guard)).toEqual([
      { needs: "role:editor", module: "desk" }, { needs: "no_policy", module: "" }, null,
    ]);
    await fetch("/api/v1/auth/logout", { method: "POST" });
    expect(asked).toHaveLength(4);
    api.staysSignedIn = true;
    const after = await Promise.race([fetch("/api/v1/auth/logout", { method: "POST" }), new Promise((late) => setTimeout(() => late("waits"), 20))]);
    expect([after, asked.length, api.open]).toEqual(["waits", 4, []]);
  });

  it("gives an empty answer, a file and an endless stream as they are", async () => {
    const stream = new Response(new ReadableStream(), { headers: { "content-type": "text/event-stream" } });
    const { api } = await served(({ address }) => {
      if (address.endsWith("empty")) return new Response(null, { status: 204 });
      return address.endsWith("stream") ? stream : new Response("%PDF", { headers: { "content-type": "application/pdf" } });
    });
    expect((await fetch("/api/v1/empty")).status).toBe(204);
    expect(await (await fetch("/api/v1/file")).text()).toBe("%PDF");
    expect(await fetch("/api/v1/stream")).toBe(stream);
    expect(api.calls.map(({ status, said }) => [status, said])).toEqual([[204, ""], [200, ""], [200, ""]]);
    expect(api.open).toEqual([]);
  });

  it("says that nothing answered, but not when the app gave the request up", async () => {
    const { api } = await served(({ address }) => {
      if (address.endsWith("gone")) throw new TypeError("fetch failed");
      return new Promise<Response>((come) => { setTimeout(() => come(Response.json({ late: true })), 50); });
    });
    await expect(fetch("/api/v1/gone")).rejects.toThrow("fetch failed");
    const leaves = new AbortController();
    const left = fetch("/api/v1/left", { signal: leaves.signal });
    leaves.abort();
    await expect(left).rejects.toMatchObject({ name: "AbortError" });
    await expect(fetch("/api/v1/left", { signal: AbortSignal.abort() })).rejects.toMatchObject({ name: "AbortError" });
    // A busy machine is slow, and the limit a screen sets on the time is not kept.
    expect(await (await fetch("/api/v1/slow", { signal: AbortSignal.timeout(1) })).json()).toEqual({ late: true });
    expect(api.calls[0]!.said).toBe("gets no answer: TypeError: fetch failed");
    expect(api.calls.map(({ said }) => said.startsWith("gets no answer"))).toEqual([true, false, false, false]);
    expect(api.open).toEqual([]);
  });

  it("goes to this machine with the fetch that was there first", async () => {
    const { onThisMachine } = await part();
    globalThis.fetch = vi.fn();
    expect(await (await onThisMachine(4321)("/api/v1/me/", { method: "GET" })).text()).toBe("real");
    expect(real).toHaveBeenCalledWith("http://127.0.0.1:4321/api/v1/me/", { method: "GET" });
  });
});

it("a line of the app's own source is found in a stack, and no other", async () => {
  const { ownLine } = await part();
  const stack = [
    "Error: no", "    at x (/project/frontend/node_modules/lib/index.js:1:1)", "    at y (/elsewhere/a.ts:3:1)",
    "    at async Home (/project/frontend/src/modules/desk/Home.tsx?v=1:40:12)", "    at z (/project/frontend/src/main.tsx:2:1)",
  ].join("\n");
  expect(ownLine(stack, "/project/frontend")).toBe("frontend/src/modules/desk/Home.tsx:40");
  expect(ownLine("    at Home (C:\\project\\frontend\\src\\Home.tsx:7:1)", "C:/project/frontend")).toBe("frontend/src/Home.tsx:7");
  expect(ownLine(undefined, "/project/frontend")).toBeNull();
  expect(ownLine("    at /project/frontend/", "/project/frontend")).toBeNull();
});

describe("the stand-ins for a browser", () => {
  it("fill in what is missing, and leave what the app's own setup put there", async () => {
    const own = class {};
    here.IntersectionObserver = own;
    delete here.ResizeObserver;
    delete here.matchMedia;
    await served(() => Response.json({}));
    expect(here.IntersectionObserver).toBe(own);
    const watcher = new ResizeObserver(() => {});
    expect((watcher as unknown as IntersectionObserver).takeRecords()).toEqual([]);
    expect(window.matchMedia("(min-width: 1px)")).toMatchObject({ matches: false, media: "(min-width: 1px)" });
    expect(() => document.body.scrollIntoView()).not.toThrow();
    // A library that finds none asks through fetch; code that wants it is named, and reaches nobody.
    expect(typeof XMLHttpRequest).toBe("undefined");
  });

  it("tell once what a watched element measures and that it is seen, unless it is let go", async () => {
    delete here.ResizeObserver;
    delete here.IntersectionObserver;
    await served(() => Response.json({}));
    const heard: string[] = [];
    const [shown, gone, other] = [1, 2, 3].map(() => document.createElement("p")) as unknown as [Element, Element, Element];
    const sizes = new ResizeObserver((entries, observer) => {
      expect(observer).toBe(sizes);
      for (const { target, contentRect, borderBoxSize, contentBoxSize } of entries) {
        expect(target).toBe(shown);
        heard.push(`${contentRect.width} by ${contentRect.height}`, `${borderBoxSize[0]!.inlineSize} by ${contentBoxSize[0]!.blockSize}`);
      }
    });
    const seen = new IntersectionObserver((entries) => {
      for (const { target, isIntersecting, intersectionRatio, boundingClientRect } of entries) {
        heard.push(`${target === shown} ${isIntersecting} ${intersectionRatio} ${boundingClientRect.width}`);
      }
    });
    for (const watcher of [sizes, seen]) {
      watcher.observe(gone);
      watcher.unobserve(gone);
      watcher.observe(shown);
      watcher.observe(shown);
    }
    const never = vi.fn();
    const closed = new ResizeObserver(never);
    closed.observe(other);
    closed.disconnect();
    expect(heard).toEqual([]);
    await new Promise((turn) => setTimeout(turn, 5));
    expect(heard).toEqual(["1024 by 768", "1024 by 768", "true true 1 1024"]);
    expect(never).not.toHaveBeenCalled();
  });

  it("measure a drawing as its attributes say, for a chart that moves", async () => {
    await served(() => Response.json({}));
    const drawn = document.createElementNS("http://www.w3.org/2000/svg", "svg");
    expect("baseVal" in (drawn.width ?? {}), "a drawing has no measures").toBe(true);
    expect([drawn.width.baseVal.value, drawn.viewBox.baseVal.width]).toEqual([0, 0]);
    for (const [name, value] of [["width", "300"], ["height", "90px"], ["viewBox", "1 2 30 40"]] as const) drawn.setAttribute(name, value);
    expect([drawn.width.baseVal.value, drawn.height.baseVal.value]).toEqual([300, 90]);
    const { x, y, width, height } = drawn.viewBox.baseVal;
    expect([x, y, width, height]).toEqual([1, 2, 30, 40]);
    // Nothing is moved: what jsdom does not work out is as if it stood in its place.
    expect(drawn.transform.baseVal.consolidate()).toBeNull();
  });

  it("have what every browser has and jsdom does not, as a property", async () => {
    await served(() => Response.json({}));
    await document.fonts.ready;
    expect(document.fonts.check("1em Inter")).toBe(true);
    expect(await document.fonts.load("1em Inter")).toEqual([]);
    expect(window.visualViewport).toMatchObject({ width: window.innerWidth, height: window.innerHeight, scale: 1 });
    expect(navigator.sendBeacon("https://stats.example.test/beat")).toBe(true);
    const range = document.createRange();
    expect([range.getClientRects().length, range.getBoundingClientRect().width]).toEqual([0, 0]);
    const drawn = document.createElementNS("http://www.w3.org/2000/svg", "g");
    expect(drawn.getBBox()).toMatchObject({ x: 0, y: 0, width: 0, height: 0 });
    const heard: string[] = [];
    const animation = document.body.animate([], 100);
    animation.onfinish = () => heard.push("onfinish");
    animation.addEventListener("finish", () => heard.push("listener"));
    animation.pause();
    await animation.finished;
    expect(heard).toEqual(["onfinish", "listener"]);
    expect([animation.playState, document.body.getAnimations()]).toEqual(["finished", []]);
    expect(document.body.checkVisibility()).toBe(true);
  });

  it("answer what an ordinary screen asks of a browser as it opens", async () => {
    await served(() => Response.json({}));
    document.body.innerHTML = "<p>Two <b>words</b></p>";
    const shown = document.querySelector("p")!;
    expect(shown.innerText).toBe("Two words");
    shown.innerText = "One";
    expect(document.body.textContent).toBe("One");
    expect(() => [shown.scroll(0, 9), shown.scrollBy(0, 9), shown.showPopover(), shown.hidePopover()]).not.toThrow();
    expect(shown.togglePopover()).toBe(false);
    expect(document.scrollingElement?.scrollTop).toBe(0);
    await new Image().decode();
    const drawn = (name: string) => document.createElementNS("http://www.w3.org/2000/svg", name) as unknown;
    expect((drawn("path") as SVGPathElement).getTotalLength()).toBe(0);
    expect((drawn("path") as SVGPathElement).getPointAtLength(5)).toMatchObject({ x: 0, y: 0 });
    expect((drawn("text") as SVGTextElement).getComputedTextLength()).toBe(0);
  });

  it("call back when the browser has nothing to do, unless that is given up", async () => {
    await served(() => Response.json({}));
    const never = vi.fn();
    cancelIdleCallback(requestIdleCallback(never));
    const free = await new Promise<IdleDeadline>((called) => requestIdleCallback(called));
    expect([free.didTimeout, free.timeRemaining() > 0, never.mock.calls]).toEqual([false, true, []]);
  });

  it("give a file that a screen makes itself an address, which is no page of the app", async () => {
    const { createObjectURL } = URL;
    await served(() => Response.json({}));
    const address = URL.createObjectURL(new Blob(["name;price"], { type: "text/csv" }));
    expect([new URL(address).protocol, new URL(address).origin]).toEqual(["blob:", "null"]);
    expect(() => URL.revokeObjectURL(address)).not.toThrow();
    expect(() => URL.createObjectURL(undefined as unknown as Blob)).toThrow(TypeError);
    URL.createObjectURL = () => "blob:the-app's-own";
    await served(() => Response.json({}));
    expect(URL.createObjectURL(new Blob([]))).toBe("blob:the-app's-own");
    URL.createObjectURL = createObjectURL;
  });

  it.each(["ResizeObserver", "IntersectionObserver", "matchMedia", "WebSocket", "EventSource"])(
    "leave the app's own %s in place", async (name) => {
      const { likeABrowser } = await part();
      const own = class {};
      here[name] = own;
      likeABrowser(fetch);
      expect(here[name]).toBe(own);
    },
  );

  it("leave the app's own stand-in for a property in place", async () => {
    const { likeABrowser } = await part();
    const own = () => false;
    Object.defineProperty(navigator, "sendBeacon", { value: own, configurable: true });
    likeABrowser(fetch);
    expect(navigator.sendBeacon).toBe(own);
    delete (navigator as { sendBeacon?: unknown }).sendBeacon;
  });

  it("open a connection on which nothing arrives", async () => {
    await served(() => Response.json({}));
    for (const Kind of [WebSocket, EventSource]) {
      const heard: string[] = [];
      const connection = new Kind("wss://api.example.test/live");
      connection.onopen = () => heard.push("onopen");
      connection.addEventListener("open", () => heard.push("listener"));
      const closed = new Kind("wss://api.example.test/live");
      closed.onopen = () => heard.push("closed");
      closed.close();
      await new Promise((turn) => setTimeout(turn, 5));
      expect(heard).toEqual(["onopen", "listener"]);
      expect([connection.readyState, closed.readyState]).toEqual([Kind.OPEN, Kind.CLOSED]);
    }
    expect(() => new WebSocket("wss://api.example.test/live").send("x")).not.toThrow();
  });
});
