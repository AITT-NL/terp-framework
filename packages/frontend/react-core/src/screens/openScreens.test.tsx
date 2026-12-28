// @vitest-environment jsdom
/**
 * The check `frontend-screens` on small apps (ADR 0257): what is red, what is named and not red,
 * and what works and must stay green. Each app starts as a real one does, with an API of the test.
 */
import { Navigate, notFound, redirect, RouterProvider, useBlocker, useRouterState } from "@tanstack/react-router";
import type { ModuleRoute, NavItem } from "@terpjs/contract";
import { lazy, Suspense, useCallback, useEffect, useMemo, useState, type ComponentType, type ReactNode } from "react";
import ReactDOM, { createRoot } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import {
  buildAppRouter, DataView, DetailPage, ErrorState, InMemoryDataViewRepository, Link, LoadingState, ModuleNav,
  OverviewPage, Page, renderTerpApp, RequireAuth, Tabs, TerpProvider, unwrap, useRecord, useRouteParam,
  useTerpClient, type RenderTerpAppOptions,
} from "../index";
import type { Finding, Found, Given } from "./openScreens";
import type * as OpenScreens from "./openScreens";
import type * as ServedApi from "./servedApi";
import type * as Watch from "./watch";

const parts = vi.hoisted(() => import.meta.glob("./{openScreens,servedApi,watch}.{ts,tsx}"));

vi.mock("../router", async (original) => {
  const watch = (await parts["./watch.tsx"]?.()) as typeof Watch | undefined;
  const real = await original<typeof import("../router")>();
  return watch ? watch.watchRouter(real) : real;
});
vi.mock("react-dom/client", async (original) => {
  const watch = (await parts["./watch.tsx"]?.()) as typeof Watch | undefined;
  const real = await original<typeof import("react-dom/client")>();
  return watch ? watch.watchRoots(real) : real;
});

/** One part of the check, asserted to exist so its absence is this test's failure. */
async function part<T>(file: string): Promise<T> {
  expect(Object.keys(parts), "react-core opens no screens").toContain(`./${file}`);
  return (await parts[`./${file}`]!()) as T;
}

const ROW = "0b8f4c4e-5a27-4c0e-9d5e-0a4f0f1f2a3b";
const OTHER = "7d1f0a52-96c1-4c56-8a0b-4a2f1f6f9c11";
const ADMIN = { id: OTHER, email: "admin@example.com", role_rank: 30, role_name: "admin", permissions: ["desk.close"] };
const PAGE = '<!doctype html><body><div id="root"></div><script type="module" src="/src/main.tsx"></script></body>';

type Answer = object | ((request: { address: string }) => Response | Promise<Response>);
type Screens = Record<string, ComponentType | [ComponentType, Partial<ModuleRoute>]>;

interface App extends Partial<RenderTerpAppOptions> {
  nav?: NavItem[];
  /** What the API answers, by path. Everything else is a 404. */
  api?: Record<string, Answer>;
  /** Views that no route has as its own. */
  views?: Record<string, ComponentType>;
  rows?: [string, string][];
  /** Loads the entry file that the page names. */
  start?: (entry: string) => Promise<unknown>;
  given?: Partial<Given>;
}

const kept = ["fetch", "Request", "XMLHttpRequest", "WebSocket", "EventSource", "scrollTo", "matchMedia"] as const;
const before = new Map<string, unknown>();

beforeEach(async () => {
  if ("./servedApi.ts" in parts) {
    const { inNode } = await part<typeof ServedApi>("servedApi.ts");
    if (inNode) inNode.run = (program) => void (0, eval)(program);
  }
  for (const name of kept) before.set(name, (globalThis as Record<string, unknown>)[name]);
  window.history.replaceState(null, "", "/");
});

afterEach(async () => {
  if ("./watch.tsx" in parts) {
    const { watched } = await part<typeof Watch>("watch.tsx");
    for (const root of watched.roots) root.unmount();
    Object.assign(watched, { router: undefined, manifests: [], denied: false, thrown: [], roots: [], from: null });
  }
  for (const [name, value] of before) Object.assign(globalThis, { [name]: value });
  document.head.innerHTML = "";
  document.body.innerHTML = "";
  for (const { name } of [...document.documentElement.attributes]) document.documentElement.removeAttribute(name);
});

/** Start an app of *screens* and open every one of them. */
async function open(screens: Screens, { nav, api = {}, views = {}, rows = [], start, given, ...options }: App = {}): Promise<Found> {
  const { openScreens } = await part<typeof OpenScreens>("openScreens.ts");
  const { likeABrowser, ServedApi: Served } = await part<typeof ServedApi>("servedApi.ts");
  const found: Found = { done: false, red: [], notes: [], own: 0, ownOpened: 0, others: 0, threw: false };
  const moves = { count: 0 };
  const moved = () => {
    moves.count += 1;
  };
  const answers: Record<string, Answer> = { "/api/v1/me/": ADMIN, ...api };
  const served = new Served(async (address) => {
    const answer = answers[address.split("?")[0]!];
    if (answer === undefined) return Response.json({ code: "not_found", detail: "Not found" }, { status: 404, headers: { "x-terp-no-operation": "1" } });
    return typeof answer === "function" ? answer({ address }) : Response.json(answer);
  }, "a-token", "/nowhere", moved);
  likeABrowser(served.fetch);
  const observer = new MutationObserver(moved);
  observer.observe(document, { subtree: true, childList: true, attributes: true, characterData: true });
  const all = Object.entries(screens).map(([path, screen], number) => {
    const [view, more] = Array.isArray(screen) ? screen : [screen, {}];
    return { route: { path, view: `View${number}`, ...more }, view };
  });
  const desk = {
    manifest: { name: "desk", routes: all.map(({ route }) => route), nav: nav ?? [] },
    views: { ...views, ...Object.fromEntries(all.map(({ route, view }) => [route.view, view])) },
  };
  await openScreens({
    page: PAGE, api: served, rows, root: "/nowhere", strays: [], lacking: [], moves, found, limit: 120_000, patience: 300,
    answerMs: 400, screenMs: 20_000,
    importsSettled: vi.dynamicImportSettled,
    start: start ?? (async () => {
      renderTerpApp({ title: "Desk", adminArea: false, modules: { "./modules/desk/module.tsx": desk }, ...options });
    }),
    ...given,
  });
  observer.disconnect();
  return found;
}

const unhandled = (error: string): string => `a failure is left unhandled: ${error} (heard on this screen, and it can come from one before it)`;
const said = (found: Found): string[] => found.red.map(({ what }) => what);
function only(found: Found): Finding {
  expect(said(found)).toHaveLength(1);
  return found.red[0]!;
}

const Home = () => <Page title="Home">Welcome</Page>;
const refused = (status: number, detail: string) => () => Response.json({ code: "refused", detail }, { status });

/** A screen that shows one answer, or the error in its place. */
function Asks({ path, title = "Asks" }: { path: string; title?: string }) {
  const client = useTerpClient();
  const get = useCallback(async () => unwrap(await client.GET(path as "/api/v1/me/", {})) as { name?: string } | null, [client, path]);
  const record = useRecord({ get });
  return <DetailPage parents={[]} title={title} isLoading={record.loading} error={record.cause}>{record.item?.name}</DetailPage>;
}

function Order() {
  return <Asks path={`/api/v1/orders/${useRouteParam("orderId" as never) as string}`} title="Order" />;
}

interface OrderRow {
  id: string;
  name: string;
}

function Orders({ onRowClick }: { onRowClick: () => void }) {
  const repository = useMemo(() => new InMemoryDataViewRepository<OrderRow>([{ id: ROW, name: "First" }], {
    getRowId: (row) => row.id, getValue: (row) => row.name,
  }), []);
  return (
    <OverviewPage title="Orders">
      <DataView<OrderRow>
        viewId="orders" repository={repository} columns={[{ id: "name", header: "Name", accessor: (row) => row.name }]}
        getRowLabel={(row) => row.name} onRowClick={onRowClick}
      />
    </OverviewPage>
  );
}

const ORDERS = { "/api/v1/orders/": { items: [{ id: ROW, name: "First" }] }, [`/api/v1/orders/${ROW}`]: { id: ROW, name: "First" } };

const ASK_FOR_A_LINK = ". That may be the id of something else: a link on a screen leads this check to the right one";

describe("an app that works is green", () => {
  it("opens every route, a tab and the row of a list", async () => {
    const opened: string[] = [];
    const ListOfOrders = () => {
      const [row, choose] = useState(false);
      useEffect(() => {
        if (row) opened.push("row");
      }, [row]);
      return <Orders onRowClick={() => choose(true)} />;
    };
    const Second = () => {
      useEffect(() => {
        opened.push("tab");
      }, []);
      return <p>Second</p>;
    };
    const Tabbed = () => (
      <Page title="Tabbed">
        <Tabs tabs={[{ value: "a", label: "A", content: "First" }, { value: "b", label: "B", content: <Second /> }]} />
      </Page>
    );
    const found = await open(
      { "/": Home, "/orders": ListOfOrders, "/orders/:orderId": Order, "/tabbed": Tabbed },
      { api: ORDERS, rows: [["/api/v1/people/", OTHER], ["/api/v1/orders/", ROW]], nav: [{ label: "Orders", to: "/orders" }, { label: "The same", to: "/orders" }] },
    );
    expect(found).toEqual({ done: true, red: [], notes: [], unopened: [], own: 4, ownOpened: 4, others: 1, threw: false });
    expect(opened).toContain("row");
    expect(opened).toContain("tab");
  });

  it("waits for a slow answer, a lazy screen, a title that comes late and a page that moves", async () => {
    const Slow = () => <Asks path="/api/v1/slow" />;
    const Late = lazy(() => new Promise<{ default: ComponentType }>((come) => {
      setTimeout(() => come({ default: Home }), 300);
    }));
    const Lazy = () => <Suspense fallback={null}><Late /></Suspense>;
    const Named = () => {
      const [title, name] = useState<string | null>(null);
      useEffect(() => {
        const timer = setTimeout(() => name("A name"), 300);
        return () => clearTimeout(timer);
      }, []);
      return <DetailPage parents={[{ label: "Home", to: "/" }]} title={title as string}>Text</DetailPage>;
    };
    const Moving = () => {
      const [turn, next] = useState(0);
      useEffect(() => {
        const timer = setTimeout(() => next(turn + 1), 0);
        return () => clearTimeout(timer);
      }, [turn]);
      return <Page title="Moving">{turn}</Page>;
    };
    const Polls = () => {
      const client = useTerpClient();
      useEffect(() => {
        const timer = setInterval(() => void client.GET("/api/v1/me/", {}), 1_000);
        return () => clearInterval(timer);
      }, [client]);
      return <Page title="Polls">Text</Page>;
    };
    const slow = () => new Promise<Response>((come) => {
      setTimeout(() => come(Response.json({ name: "Slow" })), 300);
    });
    const start = performance.now();
    const found = await open(
      { "/": Slow, "/lazy": Lazy, "/named": Named, "/moving": Moving, "/polls": Polls },
      { api: { "/api/v1/slow": slow }, given: { screenMs: 40_000 } },
    );
    expect(said(found)).toEqual([]);
    expect(found.ownOpened).toBe(5);
    // The page that moves for ever is not watched until its time is over.
    expect(performance.now() - start).toBeLessThan(35_000);
  }, 60_000);

  it("finds the API where the app has it, and opens an app that builds its own start", async () => {
    const asked: string[] = [];
    const api = { "/api/v1/orders": ({ address }: { address: string }) => {
      asked.push(address);
      return Response.json({ name: "Here" });
    } };
    expect(said(await open({ "/": () => <Asks path="/api/v1/orders" /> }, { api, baseUrl: "https://api.example.test/desk" }))).toEqual([]);
    expect(asked).toContain("/api/v1/orders");
  });

  it("opens an app that is started by hand", async () => {
    const start = async () => {
      const router = buildAppRouter(
        [{ name: "desk", routes: [{ path: "/", view: "Home" }, { path: "/broken", view: "Broken" }], nav: [] }],
        { title: "Desk", views: { Home, Broken: () => { throw new Error("It breaks."); } } },
      );
      createRoot(document.getElementById("root")!).render(
        <TerpProvider baseUrl=""><RequireAuth fallback={null}><RouterProvider router={router} /></RequireAuth></TerpProvider>,
      );
    };
    expect(only(await open({}, { start }))).toMatchObject({ what: "it throws Error: It breaks.", on: ["/broken (Broken)"] });
  });

  it("does not take a link that is made of example text for a mistake", async () => {
    const Links = () => (
      <Page title="Links">
        <Asks path="/api/v1/names" />
        <a href="Example 1">Website</a>
        <a href="https://Example 1">Domain</a>
        <a href="https://">Nothing</a>
      </Page>
    );
    const found = await open({ "/": Links, "/last": Home }, { api: { "/api/v1/names": { items: [{ name: "Example 1" }] } } });
    expect(found).toMatchObject({ red: [], ownOpened: 2 });
  });

  it("opens a route that only a row leads to, and takes the most exact route for an address", async () => {
    const [opened, New] = [[] as string[], () => <Page title="New">Text</Page>];
    const List = () => <Orders onRowClick={() => window.history.pushState(null, "", `/orders/${ROW}`)} />;
    const Opened = () => {
      const id = useRouteParam("orderId" as never) as string;
      useEffect(() => void opened.push(id), [id]);
      return <Order />;
    };
    const Start = () => <Page title="Start"><Link to={"/orders/new" as never}>New</Link></Page>;
    const found = await open({ "/": Start, "/orders": List, "/orders/:orderId": Opened, "/orders/new": New }, { api: ORDERS });
    expect(found).toMatchObject({ red: [], notes: [], own: 4, ownOpened: 4 });
    expect(new Set(opened)).toEqual(new Set([ROW]));
  });

  it("leaves a form that asks before it is left, and goes back to the tabs of a list after its row", async () => {
    const pressed: string[] = [];
    const Form = () => {
      useBlocker({ shouldBlockFn: () => true, enableBeforeUnload: false });
      return <Page title="Form">Text</Page>;
    };
    const Second = () => {
      useEffect(() => void pressed.push("tab"), []);
      return <p>Second</p>;
    };
    const List = () => (
      <Page title="List">
        <Orders onRowClick={() => window.history.pushState(null, "", `/orders/${ROW}`)} />
        <Tabs tabs={[
          { value: "a", label: "A", content: "First" }, { value: "b", label: "B", content: <Second /> },
          { value: "c", label: "C", content: <Never />, disabled: true },
        ]} />
        <button role="tab" aria-disabled="true" onClick={() => pressed.push("closed")}>D</button>
      </Page>
    );
    const Never = () => { throw new Error("Nobody can press this."); };
    const found = await open({ "/": Home, "/form": Form, "/list": List, "/orders/:orderId": Order }, { api: ORDERS });
    expect(found).toMatchObject({ red: [], notes: [], own: 4, ownOpened: 4 });
    expect(pressed).toContain("tab");
    expect(pressed).not.toContain("closed");
  });

  it("opens a route that takes the rest of an address, and ten written addresses of one route at most", async () => {
    const opened = new Set<string>();
    const Tag = () => {
      const tag = useRouteParam("tag" as never) as string;
      useEffect(() => void opened.add(tag), [tag]);
      return <Page title="Tag">Text</Page>;
    };
    const Links = () => (
      <Page title="Links">
        <Link to={"/files/a/b" as never}>File</Link>
        {Array.from({ length: 12 }, (_, number) => <Link key={number} to={`/tags/t${number}` as never}>{number}</Link>)}
      </Page>
    );
    const found = await open({ "/": Links, "/files/$": Home, "/tags/:tag": Tag });
    expect(found).toMatchObject({ red: [], notes: [], own: 3, ownOpened: 3 });
    expect(opened.size).toBe(10);
  });

  it("counts no route as opened by an address that has a route of its own", async () => {
    const Start = () => <Page title="Start"><Link to={"/orders/new" as never}>New</Link></Page>;
    const found = await open({ "/": Start, "/orders/:orderId": Order, "/orders/new": Home });
    expect(found).toMatchObject({ red: [], notes: ["/orders/:orderId (View1): not opened, no example row fits it"], ownOpened: 2 });
  });

  it("does not take a guessed id, or a route's missing search value, for a mistake", async () => {
    const Step = () => {
      const step = useRouteParam("step" as never) as string;
      if (!["one", "two"].includes(step)) throw new Error(`There is no step ${step}.`);
      return <Page title="Step">{step}</Page>;
    };
    const Invited = () => <Page title="Invited"><ErrorState title="The link is not complete" /></Page>;
    const found = await open(
      { "/": Home, "/orders/:orderId": Order, "/wizard/:step": Step, "/a/:one/b/:two": Home, "/invited": [Invited, { search: ["code"] }] },
      { rows: [["/api/v1/orders/", OTHER]], api: { ...ORDERS, [`/api/v1/orders/${OTHER}`]: refused(404, "No such order.") } },
    );
    expect(said(found)).toEqual([]);
    expect(found.notes).toEqual([
      "/invited (View4): it shows an error: The link is not complete; not judged, it was opened without the values its route declares in the address",
      "/orders/:orderId (View1): not opened, no example row fits it",
      `/wizard/:step (View2): not opened, no example row fits it: with the id of a row of /api/v1/orders/ it throws Error: There is no step <id>${ASK_FOR_A_LINK}`,
      "/a/:one/b/:two (View3): not opened, no link on a screen leads to it",
    ]);
    expect(found.ownOpened).toBe(1);
  }, 60_000);
});

describe("the start of the app", () => {
  it("is what index.html says: each entry file, and the tags of the page", async () => {
    const page = `<!doctype html><html lang="nl" data-look="calm"><head><meta name="app-version" content="1.2">
      <script>window.asSet = document.documentElement.lang;</script></head><body class="desk"><div id="root"></div>
      <script type="module" src="./src/first.ts"></script><script type="module" src="src/main.tsx?v=1"></script>
      <script type="application/json" id="settings">{"desk": "One"}</script></body></html>`;
    const seen: unknown[] = [];
    await open({}, { given: { page }, start: async (entry) => {
      const { documentElement: { lang, dataset }, body } = document;
      const settings = document.getElementById("settings")?.textContent;
      const version = document.querySelector<HTMLMetaElement>("meta[name=app-version]")?.content;
      seen.push([entry, lang, dataset.look, body.className, version, settings, (window as { asSet?: string }).asSet]);
    } });
    delete (window as { asSet?: string }).asSet;
    expect(seen).toEqual(["/src/first.ts", "/src/main.tsx"].map((entry) => [entry, "nl", "calm", "desk", "1.2", '{"desk": "One"}', "nl"]));
  });

  it("is not known where index.html names no entry file", async () => {
    const found = await open({}, { given: { page: '<script type="module">import "/src/main.tsx";</script>' } });
    expect(found).toMatchObject({ done: true, red: [], own: 0 });
    expect(found.notes).toEqual(["no screen was opened: index.html has no module script with a `src`, which says what starts the app"]);
  });
});

describe("what is wrong whoever opens the screen is red", () => {
  it("an app that does not start", async () => {
    const found = await open({}, { start: async () => { throw new Error("The layout is unknown."); } });
    expect(only(found)).toMatchObject({ what: "it throws Error: The layout is unknown.", on: ["the start of the app"] });
    expect(found.done).toBe(true);
  }, 60_000);

  it("a start address that no route opens, once", async () => {
    const found = await open({ "/home": Home });
    expect(only(found).what).toBe('no route opens "/", where the app starts');
    expect(found.ownOpened).toBe(1);
  });

  it("a screen that throws, with React's word for where, and what it left unhandled", async () => {
    const strays: unknown[] = [];
    const Stray = () => {
      useEffect(() => {
        strays.push(new DOMException("Gone.", "AbortError"), new Error("Nobody heard this."));
      }, []);
      return <Page title="Stray">Text</Page>;
    };
    const found = await open({ "/": Home, "/breaks": () => { throw new TypeError("x is undefined"); }, "/stray": Stray }, { given: { strays } });
    expect(said(found)).toEqual(["it throws TypeError: x is undefined", unhandled("Error: Nobody heard this.")]);
    expect(found.threw).toBe(true);
  });

  it.each([400, 422, 500])("a request that answers %i, once for all the screens it is on", async (status) => {
    const Refused = () => <Asks path={`/api/v1/orders?limit=1000&row=${ROW}`} />;
    const found = await open({ "/": Refused, "/again": Refused }, { api: { "/api/v1/orders": refused(status, "Not so many.") } });
    const finding = only(found);
    expect(finding.what).toBe(`GET /api/v1/orders?limit=1000&row=<id> answers ${status} {"code":"refused","detail":"Not so many."}`);
    expect(finding.on).toEqual(["/ (View0)", "/again (View1)"]);
    expect(found.ownOpened).toBe(0);
  });

  it("an address that still holds a name in braces, whatever it answers", async () => {
    // An operation whose id is a text finds nothing under that name, as for any other id.
    const api = { "/api/v1/orders/%7Border_id%7D": refused(404, "No such order.") };
    const found = await open({ "/": () => <Asks path="/api/v1/orders/{order_id}" /> }, { api });
    expect(only(found).what).toMatch(/^GET \/api\/v1\/orders\/\{order_id\} still holds a name in braces: .*it answers 404/);
  });

  it("an address or a method that the API does not have, also where the screen hides it, and an error state", async () => {
    const Broken = () => <Page title="Broken"><ErrorState title="It broke" /></Page>;
    const Hides = () => {
      const client = useTerpClient();
      useEffect(() => void client.DELETE("/api/v1/orders/" as never), [client]);
      return <Page title="Hides">Nothing yet</Page>;
    };
    const noMethod = () => Response.json({}, { status: 405, headers: { "x-terp-no-operation": "1" } });
    const found = await open({ "/": () => <Asks path="/api/v1/nothing" />, "/hides": Hides, "/broken": Broken }, { api: { "/api/v1/orders/": noMethod } });
    expect(said(found)).toEqual([
      expect.stringMatching(/^GET \/api\/v1\/nothing answers 404 .*: no operation of the API has this address$/),
      expect.stringMatching(/^DELETE \/api\/v1\/orders\/ answers 405 .*: no operation of the API at this address takes DELETE$/),
      "it shows an error: It broke",
    ]);
  });

  it("a screen that stays loading over a refusal", async () => {
    const Loads = () => {
      const client = useTerpClient();
      useEffect(() => void client.GET("/api/v1/mine" as "/api/v1/me/", {}), [client]);
      return <Page title="Loads"><LoadingState /></Page>;
    };
    const found = await open({ "/": Loads }, { api: { "/api/v1/mine": refused(404, "Not yours.") } });
    expect(only(found).what).toMatch(/^it shows that it is loading, and nothing is on its way \(GET \/api\/v1\/mine answers 404 /);
  });

  it("a list that never comes, a tab that throws, and a row that leads nowhere", async () => {
    const never = Object.assign(new InMemoryDataViewRepository<OrderRow>([], { getRowId: (row) => row.id, getValue: (row) => row.name }), {
      query: () => new Promise<never>(() => {}),
    });
    const List = () => (
      <OverviewPage title="List">
        <DataView<OrderRow> viewId="list" repository={never} columns={[{ id: "name", header: "Name", accessor: (row) => row.name }]} />
      </OverviewPage>
    );
    const Breaks = () => { throw new Error("The tab breaks."); };
    const Tabbed = () => (
      <Page title="Tabbed">
        <Tabs tabs={[{ value: "a", label: "A", content: "First" }, { value: "b", label: "B", content: <Breaks /> }, { value: "c", label: "C", content: "Third" }]} />
      </Page>
    );
    const Shows = () => (
      <Page title="Shows">
        <Tabs tabs={[{ value: "a", label: "A", content: "First" }, { value: "b", label: "B", content: <ErrorState title="No tab" /> }]} />
      </Page>
    );
    const Lost = () => <Orders onRowClick={() => window.history.pushState(null, "", "/lost")} />;
    const found = await open({ "/": Home, "/list": List, "/tabbed": Tabbed, "/orders": Lost, "/shows": Shows });
    expect(found.red.map(({ what, on }) => [what, ...on])).toEqual([
      ["it shows that it is loading, and nothing is on its way", "/list (View1)"],
      ["it throws Error: The tab breaks.", '/tabbed (View2), tab "B"'],
      ["it leads to /lost, which no route opens", "the first row on /orders (View3)"],
      ["it shows an error: No tab", '/shows (View4), tab "B"'],
    ]);
  });

  it("a screen that throws, by its own error and not by the page that stands in its place", async () => {
    const Breaks = () => { throw new TypeError("The order has no lines."); };
    const found = await open({ "/": Home, "/breaks": Breaks });
    expect(only(found)).toMatchObject({ what: "it throws TypeError: The order has no lines.", on: ["/breaks (View1)"] });
    expect(found.threw).toBe(true);
  });

  it("a screen that failed, without what its row and its tabs lead to", async () => {
    const Breaks = () => { throw new Error("The tab breaks."); };
    const Failed = () => (
      <Page title="Failed">
        <Asks path="/api/v1/wrong" />
        <Orders onRowClick={() => window.history.pushState(null, "", "/lost")} />
        <Tabs tabs={[{ value: "a", label: "A", content: "First" }, { value: "b", label: "B", content: <Breaks /> }]} />
      </Page>
    );
    const found = await open({ "/": Home, "/failed": Failed }, { api: { "/api/v1/wrong": refused(422, "Not so many.") } });
    expect(only(found)).toMatchObject({ what: expect.stringMatching(/^GET \/api\/v1\/wrong answers 422 /), on: ["/failed (View1)"] });
  });

  it("a guessed id over which the API fails, or that never reaches it, once", async () => {
    const Braces = () => {
      useRouteParam("stepId" as never);
      return <Asks path="/api/v1/steps/{step_id}" />;
    };
    // The id is there, and the name of the other value is too.
    const Line = () => <Asks path={`/api/v1/orders/${useRouteParam("orderId" as never) as string}/lines/{line_id}`} />;
    const found = await open(
      { "/": Home, "/orders/:orderId": Order, "/steps/:stepId": Braces, "/lines/:orderId": Line },
      { rows: [["/api/v1/orders/", ROW]], api: {
        [`/api/v1/orders/${ROW}`]: refused(500, "It fails."), [`/api/v1/orders/${ROW}/lines/%7Bline_id%7D`]: refused(404, "No such line."),
      } },
    );
    expect(found.red.map(({ what, on }) => [what.slice(0, 40), ...on])).toEqual([
      ["GET /api/v1/orders/<id> answers 500 {\"co", "/orders/:orderId (View1), with the id of an example row"],
      ["GET /api/v1/steps/{step_id} still holds ", "/steps/:stepId (View2), with the id of an example row"],
      ["GET /api/v1/orders/<id>/lines/{line_id} ", "/lines/:orderId (View3), with the id of an example row"],
    ]);
  });

  it("a screen that never finishes loading, one that shows no page, and one that does not stop asking", async () => {
    const Loads = () => <Page title="Loads"><LoadingState /></Page>;
    const Bare = () => <p>No page</p>;
    const Endless = () => {
      const client = useTerpClient();
      const [turn, next] = useState(0);
      useEffect(() => {
        void client.GET("/api/v1/me/", {}).then(() => next(turn + 1));
      }, [client, turn]);
      return <Page title="Endless">{turn}</Page>;
    };
    const { STUCK } = await part<typeof OpenScreens>("openScreens.ts");
    const found = await open({ "/": Loads, "/bare": Bare, "/endless": Endless }, { given: { patience: STUCK } });
    expect(said(found)).toEqual([
      "it shows that it is loading, and nothing is on its way",
      expect.stringMatching(/^it throws Error: Terp routed view "View1" must render a react-core page archetype/),
      "it does not stop asking: 100 requests and more",
    ]);
  }, 60_000);

  it("a screen that shows no page, also where the router does not refuse it", async () => {
    const { STUCK } = await part<typeof OpenScreens>("openScreens.ts");
    vi.stubEnv("DEV", false);
    const found = await open({ "/": Home, "/bare": () => <p>No page</p> }, { given: { patience: STUCK } });
    vi.unstubAllEnvs();
    expect(only(found)).toMatchObject({ what: "it shows no page", on: ["/bare (View1)"] });
  }, 60_000);

  it("what breaks outside every boundary, in an app that starts React by its default export", async () => {
    const start = async () => {
      const router = buildAppRouter([{ name: "desk", routes: [{ path: "/", view: "Home" }], nav: [] }], { title: "Desk", views: { Home } });
      const Beside = () => { throw new Error("Outside."); };
      ReactDOM.createRoot(document.getElementById("root")!).render(
        <TerpProvider baseUrl=""><RequireAuth fallback={null}><RouterProvider router={router} /><Beside /></RequireAuth></TerpProvider>,
      );
    };
    expect(said(await open({}, { start }))).toContain("it throws Error: Outside.");
  });

  it("an error beside a connection that is still silent, and an answer 507", async () => {
    const Live = () => {
      useEffect(() => {
        const socket = new WebSocket("wss://api.example.test/live");
        return () => socket.close();
      }, []);
      return <Page title="Live"><ErrorState title="It broke" /></Page>;
    };
    const found = await open({ "/": Live, "/full": () => <Asks path="/api/v1/full" /> }, { api: { "/api/v1/full": refused(507, "Full.") } });
    expect(said(found)).toEqual(["it shows an error: It broke", expect.stringMatching(/^it shows an error: .* answers 507 /)]);
    expect(found.notes).toEqual([]);
  });

  it("a role or a permission that nobody has", async () => {
    const found = await open({ "/": Home, "/closed": [Home, { role: "manager" }], "/shut": [Home, { permission: "desk.shut" }], "/open": [Home, { permission: "desk.close" }] });
    expect(said(found)).toEqual([
      'nobody may open it: it asks for role "manager", which the administrator of this check does not have',
      'nobody may open it: it asks for permission "desk.shut", which the administrator of this check does not have',
    ]);
    expect(found.closed, "the round of the buttons cannot leave them out").toEqual(["/closed", "/shut"]);
    expect(found.unopened, "the round of the buttons would say it again").toEqual(["/closed", "/shut"]);
  });

  describe("the areas for tenants", () => {
    const page = { items: [], total: 0, skip: 0, limit: 20 };
    const USERS = ["terp.users.read", "terp.users.manage"];
    const app = (permissions: string[], tenancy?: object): App => ({
      adminArea: { groups: false, audit: false, access: false },
      api: {
        "/api/v1/me/": { ...ADMIN, permissions, tenancy },
        "/api/v1/users/": page, "/api/v1/tenancy/": page, "/api/v1/tenancy/mine": page,
      },
    });

    it("are not there in an app without tenants", async () => {
      const found = await open({ "/": Home }, app(USERS));
      expect(said(found)).toEqual([]);
      // The hub, the two of the users and the profile.
      expect(found.others).toBe(4);
    });

    it("are known in an app without tenants when something of it leads there", async () => {
      const Links = () => <Page title="Links"><Link to={"/admin/tenants" as never}>Tenants</Link></Page>;
      const nav: NavItem[] = [
        { label: "Shown to all", to: "/admin/members/new" },
        { label: "Shown to nobody here", to: "/admin/members", permission: "terp.members.read" },
      ];
      const found = await open({ "/": Links }, { ...app(USERS), nav });
      expect(found.red.map(({ on }) => on.map((where) => where.split(" ")[0]))).toEqual([["/admin/members/new"], ["/admin/tenants"]]);
      expect(said(found)).toEqual(["terp.members.manage", "terp.tenants.read"].map(
        (name) => `nobody may open it: it asks for permission "${name}", which the administrator of this check does not have`,
      ));
    });

    it("are opened in an app with tenants, and one that nobody may open is told", async () => {
      const current = { id: ROW, name: "North", role_name: "admin" };
      const held = [...USERS, "terp.tenants.read", "terp.tenants.manage"];
      const found = await open({ "/": Home }, app(held, { current, several: false, module_ranks: {} }));
      expect(said(found)).toEqual(["terp.members.read", "terp.members.manage"].map(
        (name) => `nobody may open it: it asks for permission "${name}", which the administrator of this check does not have`,
      ));
      // The two of the tenants as well, and the page to work in another one.
      expect(found.others).toBe(7);
    });
  });

  it("a menu entry, a link and a redirect to an address no route opens", async () => {
    const Links = () => (
      <Page title="Links">
        <Link to={"/ordres" as never}>Orders</Link>
        <a href="/manual.pdf">Manual</a>
        <a href="https://example.com/elsewhere">Elsewhere</a>
        <a href="/api/v1/export">Export</a>
        <a href="/exports/orders" download>All orders</a>
      </Page>
    );
    const Redirects = () => {
      useEffect(() => window.history.pushState(null, "", "/gone"), []);
      return <Page title="Redirects">Text</Page>;
    };
    const found = await open({ "/": Links, "/redirects": Redirects }, { nav: [{ label: "Lost", to: "/lost" }, { label: "Empty", to: "" }, { label: "Home", to: "/" }, { label: "Help", to: "https://example.com/help" }] });
    expect(said(found).sort()).toEqual([
      'a link leads to /ordres, which no route opens',
      'a menu entry leads to "", which no route opens',
      'a menu entry leads to "/lost", which no route opens',
      "it leads to /gone, which no route opens",
    ]);
  });

  it("a link that the router cannot read, and the other screens are opened", async () => {
    const Links = () => <Page title="Links"><Link to={"/tags/50%" as never}>Half</Link></Page>;
    const found = await open({ "/": Links, "/tags/:tag": Home, "/last": Home });
    expect(only(found)).toMatchObject({ what: "a link leads to /tags/50%, which no route opens", on: ['"Half" on / (View0)'] });
    expect(found.ownOpened).toBe(2);
  });

  it("an address written in the source that only looks like a row's", async () => {
    const Strip = () => (
      <Page title="Orders">
        <Link to={`/orders/${ROW}` as never}>First</Link>
        <ModuleNav items={[{ label: "All", to: "/" }, { label: "Late", to: "/orders/lat" }]} />
        <Asks path="/api/v1/orders/" />
      </Page>
    );
    // An answer holds a word that begins with the wrong address, as the right one often does.
    const api = { ...ORDERS, "/api/v1/orders/": { items: [{ id: ROW, name: "First", status: "late" }] }, "/api/v1/orders/lat": refused(422, "No id.") };
    const found = await open({ "/": Strip, "/orders/:orderId": Order }, { api });
    expect(only(found).on[0]).toMatch(/^\/orders\/lat, from "Late" on \/ \(View0\)$/);
    expect(found.ownOpened).toBe(2);
  });

  it("two tabs of one strip with the same address, as an empty one has", async () => {
    const Strip = () => <Page title="Orders"><ModuleNav items={[{ label: "All", to: "/" }, { label: "Late", to: "" }]} /></Page>;
    expect(only(await open({ "/": Strip })).what).toBe('the tabs "All" and "Late" have one address, /');
  });

  it("stops after five screens that never come to rest", async () => {
    const Loads = () => <Page title="Loads"><LoadingState /></Page>;
    const found = await open({ "/": Loads, "/a": Loads, "/b": Loads, "/c": Loads, "/d": Loads, "/e": Loads });
    expect(only(found).on).toHaveLength(5);
    expect(found.notes).toEqual(["the other screens were not opened: 5 did not come to rest"]);
  }, 120_000);
});

/** A screen that finds its person in a list, and says so when there is none. */
function planning(broken: (id: string) => ReactNode): ComponentType {
  return function Planning() {
    const id = useRouteParam("id" as never) as string;
    const client = useTerpClient();
    const get = useCallback(async () => unwrap(await client.GET("/api/v1/people/" as "/api/v1/me/", {})) as unknown as { items: OrderRow[] }, [client]);
    const people = useRecord({ get });
    if (people.item === null) return <Page title="Planning"><LoadingState /></Page>;
    const person = people.item.items.find((one) => one.id === id);
    return person ? <Page title="Planning">{person.name}</Page> : broken(id);
  };
}

describe("an id that was only guessed proves nothing", () => {
  const api = { "/api/v1/people/": { items: [{ id: OTHER, name: "Kim" }] } };
  const rows: [string, string][] = [["/api/v1/orders/", ROW], ["/api/v1/people/", OTHER]];

  it("the next kind of row is tried, and what the screen shows with the wrong ones is said", async () => {
    const Throws = planning(() => { throw new Error("There is no such person."); });
    const Shows = planning(() => <Page title="Planning"><ErrorState title="No such person" /></Page>);
    const Leaves = planning(() => <Navigate to={"/" as never} />);
    const screens: Screens = { "/": Home, "/planning/:id": Throws, "/hours/:id": Shows, "/leave/:id": Leaves };
    expect(await open(screens, { api, rows })).toMatchObject({ red: [], notes: [], own: 4, ownOpened: 4 });
    window.history.replaceState(null, "", "/");
    const found = await open(screens, { api, rows: rows.slice(0, 1) });
    expect(found).toMatchObject({ red: [], own: 4, ownOpened: 1 });
    const tried = "not opened, no example row fits it: with the id of a row of /api/v1/orders/";
    expect(found.notes).toEqual([
      `/planning/:id (View1): ${tried} it throws Error: There is no such person${ASK_FOR_A_LINK}`,
      `/hours/:id (View2): ${tried} it shows an error: No such person${ASK_FOR_A_LINK}`,
      `/leave/:id (View3): ${tried} it leads to /${ASK_FOR_A_LINK}`,
    ]);
  });

  const Broken = () => {
    useRouteParam("orderId" as never);
    throw new Error("It breaks.");
  };
  const Fixed = () => { throw new Error("It breaks."); };
  it.each<[string, ComponentType, [string, string][], boolean]>([
    // The name of the gap points to one table, or the part before a bare id does.
    ["/work/:orderId", Broken, rows, true],
    ["/orders/:id", Fixed, rows, true],
    ["/company/:id", Fixed, [["/api/v1/companies/", ROW], ["/api/v1/company_contacts/", OTHER]], true],
    ["/desk/:editOrder/edit", Fixed, rows, true],
    ["/work/:visit_id", Fixed, [["/api/v1/rooms/", ROW], ["/api/v1/room_visits/", OTHER]], true],
    // No table, a value that is no id, two tables as well, and the name of the module that all share.
    ["/planning/:id", Fixed, rows, false],
    ["/orders/:orderNumber", Fixed, rows, false],
    ["/work/:room", Fixed, [["/api/v1/room_visits/", ROW], ["/api/v1/roommates/", OTHER]], false],
    ["/work/:room", Fixed, [["/api/v1/roommates/", ROW], ["/api/v1/people/", OTHER]], false],
    ["/orders/:id", Fixed, [["/api/v1/a/orders/", ROW], ["/api/v1/b/orders/", OTHER]], false],
    ["/desk/:id", Fixed, [["/api/v1/desk/orders/", ROW], ["/api/v1/desk/people/", OTHER]], false],
    ["/desk/:id", Fixed, [["/api/v1/desk/orders/", ROW]], false],
  ])("a screen that breaks is red only with an id that is meant: %s", async (path, View, given, red) => {
    const found = await open({ "/": Home, [path]: View }, { rows: given });
    expect(said(found)).toEqual(red ? ["it throws Error: It breaks."] : []);
    expect(found.notes).toHaveLength(red ? 0 : 1);
  });

  it("a screen that stays loading with it does not hold up the others", async () => {
    const Loads = () => {
      useRouteParam("step" as never);
      return <Page title="Loads"><LoadingState /></Page>;
    };
    const steps = Object.fromEntries(["a", "b", "c", "d", "e", "f"].map((name) => [`/${name}/:step`, Loads]));
    const found = await open({ "/": Home, ...steps }, { rows });
    expect(found.red).toEqual([]);
    expect(found.notes.map((note) => note.slice(0, 9))).toEqual(["a", "b", "c", "d", "e", "f"].map((name) => `/${name}/:step `.slice(0, 9)));
  }, 60_000);

  it("what the API refuses as wrong without that id is red all the same", async () => {
    const Asked = () => {
      useRouteParam("id" as never);
      return <Asks path="/api/v1/orders?limit=1000" />;
    };
    const found = await open({ "/": Home, "/planning/:id": Asked }, { rows, api: { "/api/v1/orders": refused(422, "Not so many.") } });
    expect(only(found).what).toMatch(/^GET \/api\/v1\/orders\?limit=1000 answers 422 /);
  });

  it("the table that the route names is tried first", async () => {
    const opened: string[] = [];
    const Opened = () => {
      const id = useRouteParam("editOrder" as never) as string;
      useEffect(() => void opened.push(id), [id]);
      return <Page title="Order">Text</Page>;
    };
    await open({ "/": Home, "/desk/:editOrder": Opened }, { rows: [rows[1]!, rows[0]!] });
    expect(new Set(opened)).toEqual(new Set([ROW]));
  });

  it("what the check itself is the reason of is named with that reason, and no other row is tried", async () => {
    const opened = new Set<string>();
    const Works = () => {
      const id = useRouteParam("id" as never) as string;
      useEffect(() => {
        opened.add(id);
        new Worker("/work.js");
      }, [id]);
      return <Page title="Works">Text</Page>;
    };
    const found = await open({ "/": Home, "/planning/:id": Works }, { rows });
    expect(found).toMatchObject({ red: [], notes: [expect.stringMatching(/^\/planning\/:id \(View1\).*: it throws ReferenceError: .*; not judged, it needs Worker, which /)] });
    expect(opened.size).toBe(1);
  });
});

describe("a route that declares the kind of its value (ADR 0277)", () => {
  const kind = (id: "integer" | "slug" | "uuid"): Partial<ModuleRoute> => ({ params: { id } });
  /** A screen that keeps which values it was opened with. */
  function keeps() {
    const opened = new Set<string>();
    const View = () => {
      const id = useRouteParam("id" as never) as string;
      useEffect(() => void opened.add(id), [id]);
      return <Page title="Order">{id}</Page>;
    };
    return { opened, View };
  }

  it("is opened with the id of a row that has that kind, also when the table it names has none", async () => {
    const rows: [string, string][] = [["/api/v1/orders/", ROW], ["/api/v1/numbers/", "7"], ["/api/v1/words/", "big-one"]];
    const [number, any] = [keeps(), keeps()];
    const found = await open({ "/": Home, "/orders/:id": [number.View, kind("integer")], "/planning/:id": [any.View, kind("uuid")] }, { rows });
    expect(found).toMatchObject({ red: [], notes: [], own: 3, ownOpened: 3 });
    expect([...number.opened, ...any.opened]).toEqual(["7", ROW]);
  });

  it("is named as not opened where no example row has such an id, and is not red", async () => {
    const { View, opened } = keeps();
    const found = await open({ "/": Home, "/orders/:id": [View, kind("integer")], "/planning/:id": [View, kind("integer")] }, { rows: [["/api/v1/orders/", ROW]] });
    const why = "not opened, no example row fits it: it declares id as integer, and no id of an example row is one. A link on a screen leads this check to it";
    expect(found).toMatchObject({
      red: [], own: 3, ownOpened: 1, unopened: ["/orders/:id", "/planning/:id"],
      notes: [`/orders/:id (View1): ${why}`, `/planning/:id (View2): ${why}`],
    });
    expect(opened.size).toBe(0);
  });

  it("does not open for a link that gives it another kind of value, which is red once", async () => {
    const { View, opened } = keeps();
    const Links = () => <Page title="Links">{[0, 1, 2].map((place) => <Link key={place} to={`/orders/${place}` as never}>{`Row ${place}`}</Link>)}</Page>;
    const found = await open({ "/": Links, "/orders/:id": [View, kind("uuid")] }, { rows: [["/api/v1/orders/", ROW]] });
    expect(only(found)).toMatchObject({
      what: "a link gives /orders/:id a value for id that is no uuid, so its screen does not open",
      on: ['"Row 0" (/orders/0) on / (View0)', '"Row 1" (/orders/1) on / (View0)', '"Row 2" (/orders/2) on / (View0)'],
    });
    expect([...opened]).toEqual([ROW]);
    expect(found.ownOpened).toBe(2);
  });

  it("does not open for a row that leads to another kind of value, which is red in the same words", async () => {
    const List = () => <Orders onRowClick={() => window.history.pushState(null, "", "/orders/1")} />;
    const found = await open({ "/": Home, "/list": List, "/orders/:id": [keeps().View, kind("uuid")] }, { rows: [["/api/v1/orders/", ROW]] });
    expect(only(found)).toMatchObject({
      what: "it gives /orders/:id a value for id that is no uuid, so its screen does not open", on: ["the first row on /list (View1)"],
    });
    expect(found.ownOpened).toBe(3);
  });

  it("is not judged where the link has the text of an example row", async () => {
    const api = { "/api/v1/articles/": { items: [{ id: ROW, name: "Example 1" }] } };
    const Links = () => <Page title="Links"><Link to={"/articles/Example%201" as never}>Read</Link><Asks path="/api/v1/articles/" /></Page>;
    const found = await open({ "/": Links, "/articles/:id": [keeps().View, kind("slug")] }, { api });
    expect(found.red).toEqual([]);
    expect(found.notes).toEqual([
      '"Read" (/articles/Example%201) on / (View0): a link gives /articles/:id a value for id that is no slug, so its screen does not open; not judged, that value is the text of an example row',
      "/articles/:id (View1): not opened, no example row fits it",
    ]);
  });

  it("is not judged where the screen joins the text of an example row to another value for a slug", async () => {
    const api = { "/api/v1/articles/": { items: [{ id: ROW, year: 2026, name: "Example 1", unit: " ", none: "-" }] } };
    const Links = () => (
      <Page title="Links">
        <Link to={"/articles/2026-Example%201" as never}>Read</Link>
        <Link to={"/articles/2026-no%20slug" as never}>Written</Link>
        <Link to={"/orders/2026-Example%201" as never}>Never an id</Link>
        <Asks path="/api/v1/articles/" />
      </Page>
    );
    const { View } = keeps();
    const found = await open({ "/": Links, "/articles/:id": [View, kind("slug")], "/orders/:id": [View, kind("uuid")] }, { api });
    expect(found.red.map(({ on }) => on)).toEqual([
      ['"Written" (/articles/2026-no%20slug) on / (View0)'], ['"Never an id" (/orders/2026-Example%201) on / (View0)'],
    ]);
    expect(found.notes).toContain(
      '"Read" (/articles/2026-Example%201) on / (View0): a link gives /articles/:id a value for id that is no slug, so its screen does not open; not judged, that value holds the text of an example row',
    );
  });

  it.each([
    ["/projects/templates/settings", "/projects/:id/settings", "/projects/templates/:tab"],
    ["/areas/north/map", "/:id/north/map", "/areas/:name/:view"],
    ["/files/a/b", "/files/$", "/files/:folder/:id"],
  ])("is asked of the route that the router opens for %s", async (address, one, other) => {
    const Links = () => <Page title="Links"><Link to={address as never}>Go</Link></Page>;
    const screens: Record<string, ReturnType<typeof keeps>["View"]> = {};
    const opened: string[] = [];
    for (const path of [one, other]) {
      screens[path] = () => {
        const { pathname } = useRouterState({ select: (state) => state.location });
        useEffect(() => void opened.push(`${path} for ${pathname}`), [pathname]);
        return <Page title="Here">{path}</Page>;
      };
    }
    // Only the route that does not open declares a kind, and the address has another one for it.
    const declares = one.includes(":id") ? { [one]: [screens[one]!, kind("uuid")] as Screens[string] } : { [one]: screens[one]! };
    const found = await open({ "/": Links, ...declares, [other]: screens[other]! });
    expect(found.red).toEqual([]);
    expect(opened).toContain(`${other} for ${address}`);
    expect(opened).not.toContain(`${one} for ${address}`);
    expect(found.unopened).not.toContain(other);
  });

  it("is red where the value stands in the source, or is a number or an id of the row", async () => {
    const api = { "/api/v1/articles/": { items: [{ id: ROW, number: 7, name: "Example 1" }] } };
    const Links = () => (
      <Page title="Links">
        <Link to={"/articles/The%20first" as never}>Written</Link>
        <Link to={"/orders/7" as never}>Its number</Link>
        <Link to={`/numbers/${ROW}` as never}>Its id</Link>
        <Asks path="/api/v1/articles/" />
      </Page>
    );
    const { View } = keeps();
    const found = await open({
      "/": Links, "/articles/:id": [View, kind("slug")], "/orders/:id": [View, kind("uuid")], "/numbers/:id": [View, kind("integer")],
    }, { api });
    expect(found.red.map(({ on }) => on)).toEqual([
      ['"Written" (/articles/The%20first) on / (View0)'], ['"Its number" (/orders/7) on / (View0)'], ['"Its id" (/numbers/<id>) on / (View0)'],
    ]);
  });

  describe("and has a view for an address with another kind of value", () => {
    const recovers = (view: ComponentType, id: "integer" | "uuid" = "uuid", screens: Screens = {}): Screens => ({
      "/": () => <Page title="Links"><Link to={"/orders/3" as never}>Old</Link></Page>,
      "/orders/:id": [view, { ...kind(id), invalidParamsView: "Older" }], ...screens,
    });

    const LEADS = "a link on / (View0) gives /orders/:id a value for id that is no uuid: it opens Older, the view for such an address, and not View1";

    it("is told once of a list whose links all lead to that view", async () => {
      const Older = () => <Page title="Older link">Choose it again</Page>;
      const List = () => <Page title="Links">{[0, 1, 2].map((place) => <Link key={place} to={`/orders/${place}` as never}>{`Row ${place}`}</Link>)}</Page>;
      const found = await open({ ...recovers(keeps().View), "/": List }, { views: { Older }, rows: [["/api/v1/orders/", ROW]] });
      expect(found).toMatchObject({ red: [], notes: [LEADS], own: 2, ownOpened: 2 });
    });

    it("is told once, also of a link that stands on every screen", async () => {
      const Older = () => <Page title="Older link"><Link to={"/orders/3" as never}>Old</Link></Page>;
      const found = await open(recovers(keeps().View, "uuid", { "/list": recovers(Home)["/"]! }), { views: { Older }, rows: [["/api/v1/orders/", ROW]] });
      expect(found).toMatchObject({ red: [], notes: [LEADS], own: 3, ownOpened: 3 });
    });

    it("does not open that view with the text of an example row, for that text is made up", async () => {
      const api = { "/api/v1/articles/": { items: [{ id: ROW, name: "Example 1" }] }, "/api/v1/old/Example 1": refused(422, "Not a number") };
      const Links = () => <Page title="Links"><Link to={"/articles/Example%201" as never}>Read</Link><Asks path="/api/v1/articles/" /></Page>;
      const Older = vi.fn(() => <Asks path="/api/v1/old/Example 1" title="Older" />);
      const found = await open({ "/": Links, "/articles/:id": [keeps().View, { ...kind("slug"), invalidParamsView: "Older" }] }, { api, views: { Older }, rows: [["/api/v1/articles/", ROW]] });
      expect(found).toMatchObject({ red: [], own: 2, ownOpened: 2 });
      expect(found.notes).toEqual([
        '"Read" (/articles/Example%201) on / (View0): a link gives /articles/:id a value for id that is no slug, so its screen does not open; not judged, that value is the text of an example row',
      ]);
      expect(Older).not.toHaveBeenCalled();
    });

    it("counts as opened only when its own view was", async () => {
      const { View, opened } = keeps();
      const Older = vi.fn(() => <Page title="Older link">Choose it again</Page>);
      const without = await open(recovers(View), { views: { Older } });
      expect(Older).toHaveBeenCalled();
      expect(without).toMatchObject({ red: [], own: 2, ownOpened: 1, unopened: ["/orders/:id"], notes: [LEADS, "/orders/:id (View1): not opened, no example row fits it"] });
      window.history.replaceState(null, "", "/");
      expect(await open(recovers(View), { views: { Older }, rows: [["/api/v1/orders/", ROW]] })).toMatchObject({ red: [], notes: [LEADS], own: 2, ownOpened: 2 });
      expect([...opened]).toEqual([ROW]);
    });

    it("is red when that view breaks", async () => {
      const Breaks = () => { throw new Error("It breaks."); };
      const found = await open(recovers(keeps().View), { views: { Older: Breaks } });
      expect(only(found)).toMatchObject({ what: "it throws Error: It breaks.", on: ['/orders/3, from "Old" on / (View0)'] });
      expect(found).toMatchObject({ ownOpened: 1, unopened: ["/orders/:id"] });
    });

    it("counts when that view leads to the right address", async () => {
      const { View, opened } = keeps();
      const Finds = () => <Page title="Older link"><Navigate to={`/orders/${OTHER}` as never} replace /></Page>;
      expect(await open(recovers(View), { views: { Older: Finds } })).toMatchObject({ red: [], notes: [LEADS], own: 2, ownOpened: 2 });
      expect([...opened]).toEqual([OTHER]);
    });

    it("does not count when that view leads on to another screen, and is still opened with a row", async () => {
      const { View, opened } = keeps();
      const Leaves = () => <Navigate to={`/people/${OTHER}` as never} replace />;
      const found = await open(recovers(View, "uuid", { "/people/:personId": Home }), { views: { Older: Leaves }, rows: [["/api/v1/orders/", ROW]] });
      expect(found).toMatchObject({ red: [], own: 3, ownOpened: 3, unopened: [] });
      expect([...opened]).toEqual([ROW]);
    });
  });
});

describe("a screen that still waits, beside its content", () => {
  const never = () => new Promise<Response>(() => {});
  const Listens = ({ children }: { children?: ReactNode }) => {
    const client = useTerpClient();
    useEffect(() => void client.GET("/api/v1/news?since=0" as "/api/v1/me/", {}).catch(() => {}), [client]);
    return <Page title="News">{children}</Page>;
  };

  it("a request that stays open is named, is not waited for again, and the screen has opened", async () => {
    const start = performance.now();
    const Next = () => {
      const client = useTerpClient();
      useEffect(() => void client.GET("/api/v1/news?since=7" as "/api/v1/me/", {}).catch(() => {}), [client]);
      return <Page title="Next">Text</Page>;
    };
    const found = await open({ "/": () => <Listens>Text</Listens>, "/next": Next, "/last": Next }, { api: { "/api/v1/news": never }, given: { answerMs: 1_500 } });
    expect(found).toMatchObject({ red: [], own: 3, ownOpened: 3 });
    expect(found.notes).toEqual(["/ (View0): it shows its content and still waits for an answer: GET /api/v1/news?since=0"]);
    expect(performance.now() - start).toBeLessThan(9_000);
  }, 60_000);

  it("with nothing but a loading sign, or nothing at all, it is red", async () => {
    const Alone = () => <Listens><LoadingState /></Listens>;
    const found = await open({ "/": Alone, "/empty": () => <Listens /> }, { api: { "/api/v1/news": never }, given: { screenMs: 1_500 } });
    expect(only(found)).toMatchObject({ what: "it still waits for an answer", on: ["/ (View0)", "/empty (View1)"] });
    expect(found.ownOpened).toBe(0);
  }, 60_000);

  it("a loading sign is named beside content, and red alone or as the rows of a list", async () => {
    const Job = () => <Page title="Job"><LoadingState /><p>The file is being made</p></Page>;
    const Busy = () => <Page title="Busy"><p aria-busy="true">Waits for its turn</p></Page>;
    const Drawn = () => <Page title="Drawn"><LoadingState /><img src="/drawn.png" alt="" /></Page>;
    const Strip = () => <Page title="Strip"><ModuleNav items={[{ label: "All", to: "/" }]} /><p aria-busy="true" /></Page>;
    const list = Object.assign(new InMemoryDataViewRepository<OrderRow>([], { getRowId: (row) => row.id, getValue: (row) => row.name }), {
      query: () => new Promise<never>(() => {}),
    });
    const List = () => (
      <OverviewPage title="List">
        <DataView<OrderRow> viewId="list" repository={list} columns={[{ id: "name", header: "Name", accessor: (row) => row.name }]} />
      </OverviewPage>
    );
    const found = await open({ "/": Job, "/busy": Busy, "/drawn": Drawn, "/strip": Strip, "/list": List });
    expect(only(found)).toMatchObject({ what: "it shows that it is loading, and nothing is on its way", on: ["/strip (View3)", "/list (View4)"] });
    expect(found.notes).toEqual(["/ (View0)", "/busy (View1)", "/drawn (View2)"].map((name) => `${name}: it still shows that it is loading, beside its content`));
    expect(found.ownOpened).toBe(3);
  }, 60_000);

  it("a screen that keeps asking whether a job is done is named: no worker runs here", async () => {
    const Exports = () => {
      const client = useTerpClient();
      useEffect(() => {
        const timer = setInterval(() => void client.GET("/api/v1/job" as "/api/v1/me/", {}), 100);
        return () => clearInterval(timer);
      }, [client]);
      return <Page title="Export"><LoadingState /></Page>;
    };
    const found = await open({ "/": Exports }, { api: { "/api/v1/job": { status: "queued" } } });
    expect(found).toMatchObject({ red: [], ownOpened: 1, notes: [
      "/ (View0): it shows that it is loading and keeps asking GET /api/v1/job: it waits for another answer, and no worker runs in this check",
    ] });
  }, 60_000);

  it("a screen that has not come to rest after its time is red", async () => {
    const Moves = () => {
      const [turn, next] = useState(0);
      useEffect(() => {
        const timer = setTimeout(() => next(turn + 1), 0);
        return () => clearTimeout(timer);
      }, [turn]);
      return <Page title="Moves"><p aria-busy="true" data-turn={turn} /></Page>;
    };
    const start = performance.now();
    expect(only(await open({ "/": Moves }, { given: { screenMs: 1_000 } })).what).toBe("it shows that it is loading, and nothing is on its way");
    expect(performance.now() - start).toBeLessThan(10_000);
  }, 60_000);
});

describe("a failure that nobody handled", () => {
  it.each([15, 60, 150])("is said once and lost never, and the screen it is heard on is judged by itself: after %i ms", async (after) => {
    const strays: unknown[] = [];
    const Leaves = () => {
      useEffect(() => void setTimeout(() => strays.push(new Error("The reminder failed.")), after), []);
      return <Page title="Leaves">Text</Page>;
    };
    const Tabbed = () => (
      <Page title="Tabbed">
        <Tabs tabs={[{ value: "a", label: "A", content: "First" }, { value: "b", label: "B", content: <Late /> }]} />
      </Page>
    );
    // It opens slowly, so the failure is heard before the round is over.
    const Late = () => {
      const [late, come] = useState(false);
      useEffect(() => void setTimeout(() => come(true), 200), []);
      if (late) throw new Error("The tab breaks.");
      return <LoadingState />;
    };
    const found = await open({ "/": Home, "/leaves": Leaves, "/tabbed": Tabbed }, { given: { strays } });
    expect(said(found).sort()).toEqual([unhandled("Error: The reminder failed."), "it throws Error: The tab breaks."]);
    expect(found.red.find(({ what }) => what.includes("tab breaks"))!.on).toEqual(['/tabbed (View2), tab "B"']);
    expect(found.ownOpened).toBe(3);
  }, 60_000);

  it("is named when it comes late, for a reason that lies in what the screen before asked for", async () => {
    const strays: unknown[] = [];
    let isLeft = false;
    const Mine = () => {
      const client = useTerpClient();
      useEffect(() => {
        void client.GET("/api/v1/mine" as "/api/v1/me/", {});
        return () => { isLeft = true; };
      }, [client]);
      return <Page title="Mine">Text</Page>;
    };
    const Next = () => {
      useEffect(() => {
        if (isLeft && strays.length === 0) strays.push(Object.assign(new Error("No."), { name: "ApiError", status: 404 }));
      }, []);
      return <Page title="Next">Text</Page>;
    };
    const found = await open({ "/": Home, "/mine": Mine, "/next": Next }, { api: { "/api/v1/mine": refused(404, "No employee.") }, given: { strays } });
    expect(found).toMatchObject({ red: [], ownOpened: 3 });
    expect(found.notes).toEqual([expect.stringMatching(/^\/next \(View2\): a failure is left unhandled: ApiError: No\..*; not judged, GET \/api\/v1\/mine answers 404 .*, which can be right/)]);
  });

  it("is said also when it comes on the way back from a row, where nothing is judged", async () => {
    const strays: unknown[] = [];
    let isAway = false;
    const List = ({ fails }: { fails: () => void }) => {
      const [isBack] = useState(() => isAway);
      if (isBack) fails();
      return <Orders onRowClick={() => {
        isAway = true;
        window.history.pushState(null, "", `/orders/${ROW}`);
      }} />;
    };
    const Leaves = () => <List fails={() => void (strays.length === 0 && strays.push(new Error("Heard on the way.")))} />;
    const Throws = () => <List fails={() => { throw new Error("Thrown on the way."); }} />;
    const Resets = () => {
      isAway = false;
      return <Page title="Resets">Text</Page>;
    };
    const found = await open(
      { "/": Home, "/leaves": Leaves, "/resets": Resets, "/throws": Throws, "/orders/:orderId": Order }, { api: ORDERS, given: { strays } },
    );
    expect(said(found)).toEqual([unhandled("Error: Heard on the way."), "it throws Error: Thrown on the way."]);
    expect(found.ownOpened).toBe(5);
  });

  it("belongs to the screen that is left, while the router is on its way to the next one", async () => {
    // It reads the address of the app, and does not know the one that is about to open.
    const Reads = () => {
      const path = useRouterState({ select: (state) => state.location.pathname });
      if (path !== "/reads") throw new Error(`Reads knows no ${path}.`);
      return <Page title="Reads">Text</Page>;
    };
    const start = async () => {
      const router = buildAppRouter(
        [{ name: "desk", routes: [{ path: "/", view: "Home" }, { path: "/reads", view: "Reads" }, { path: "/slow", view: "Home" }], nav: [] }],
        { title: "Desk", views: { Home, Reads } },
      );
      const wait = () => new Promise<void>((come) => { setTimeout(come, 200); });
      (router.routesByPath as Record<string, { update: (options: object) => void }>)["/slow"]!.update({ loader: wait });
      createRoot(document.getElementById("root")!).render(
        <TerpProvider baseUrl=""><RequireAuth fallback={null}><RouterProvider router={router} /></RequireAuth></TerpProvider>,
      );
    };
    expect(only(await open({}, { start }))).toMatchObject({ what: "it throws Error: Reads knows no /slow.", on: ["/reads (Reads)"] });
  });

  it("is named where the check had a hand in it", async () => {
    const strays: unknown[] = [];
    const Shows = ({ failure, asks }: { failure: () => unknown; asks?: string }) => {
      const client = useTerpClient();
      useEffect(() => {
        if (asks) void client.GET(asks as "/api/v1/me/", {});
        setTimeout(() => strays.push(failure()), 0);
      }, [failure, asks, client]);
      return <Page title="Shows">Text</Page>;
    };
    const apiError = (status: number) => () => Object.assign(new Error("No."), { name: "ApiError", status });
    const host = () => new Error('The worker failed: "terp verify: it calls rates.example.test:443, and this check opens no connection"');
    const Guessed = () => {
      useEffect(() => void setTimeout(() => strays.push(new Error("No such step.")), 30), []);
      throw new Error("There is no such step.");
    };
    const found = await open({
      "/": Home, "/host": () => <Shows failure={host} />, "/none": () => <Shows failure={apiError(404)} asks="/api/v1/mine" />,
      "/wrong": () => <Shows failure={apiError(422)} asks="/api/v1/orders" />, "/step/:step": Guessed,
    }, {
      given: { strays }, rows: [["/api/v1/orders/", ROW]],
      api: { "/api/v1/mine": refused(404, "No employee."), "/api/v1/orders": refused(422, "Not so many.") },
    });
    expect(only(found).what).toMatch(/^GET \/api\/v1\/orders answers 422 /);
    expect(found.notes).toContainEqual(expect.stringMatching(/^\/host \(View1\): a failure is left unhandled: .*; not judged, it calls rates\.example\.test:443, and this check opens no connection$/));
    expect(found.notes).toContainEqual(expect.stringMatching(/^\/none \(View2\): a failure is left unhandled: ApiError: No\..*; not judged, GET \/api\/v1\/mine answers 404 .*, which can be right/));
    expect(found.ownOpened).toBe(3);
  });
});

describe("a route is opened when the router stays there", () => {
  const Welcome = () => <Page title="Welcome">First choose your desk.</Page>;
  const Guarded = () => <Navigate to={"/welcome" as never} />;

  it("one that leads elsewhere is named with the others that do, and is not counted", async () => {
    const found = await open({ "/": Guarded, "/orders": Guarded, "/welcome": Welcome, "/last": Home });
    expect(found).toMatchObject({ red: [], own: 4, ownOpened: 2 });
    expect(found.notes).toEqual(["the app leads on to /welcome from / (View0); /orders (View1): those screens themselves were not opened"]);
  });

  it("where it leads to a record, that is a way to the record", async () => {
    const Newest = () => <Navigate to={`/orders/${ROW}` as never} />;
    const found = await open({ "/": Home, "/newest": Newest, "/orders/:orderId": Order }, { api: ORDERS });
    expect(found).toMatchObject({ red: [], own: 3, ownOpened: 2 });
    expect(found.notes).toEqual([`the app leads on to /orders/<id> from /newest (View1): those screens themselves were not opened`]);
  });

  it("what a component throws for the router is said in words", async () => {
    const Gone = () => { throw notFound(); };
    const Sends = () => { throw redirect({ to: "/" as never }); };
    const Mine = ({ path }: { path: string }) => {
      const client = useTerpClient();
      const [none, tell] = useState(false);
      useEffect(() => void client.GET(path as "/api/v1/me/", {}).then(({ error }) => tell(error !== undefined)), [client, path]);
      if (none) throw notFound();
      return <Page title="Mine">Text</Page>;
    };
    const found = await open({
      "/": Home, "/gone": Gone, "/sends": Sends, "/mine": () => <Mine path="/api/v1/mine" />, "/typo": () => <Mine path="/api/v1/mien" />,
    }, { api: { "/api/v1/mine": refused(404, "No employee.") } });
    expect(said(found)).toEqual([
      "it says that it does not exist: it throws notFound()",
      "it throws redirect(), which the router takes from `beforeLoad` or `loader` and not from a component",
      // An address that the API does not have is wrong, so what follows from it is not right for anybody.
      expect.stringMatching(/^GET \/api\/v1\/mien answers 404 .*: no operation of the API has this address$/),
    ]);
    expect(found.red[0]!.on).toEqual(["/gone (View1)", "/typo (View4)"]);
    expect(found.notes).toEqual([expect.stringMatching(/^\/mine \(View3\): it says that it does not exist: .*; not judged, GET .* can be right for the administrator of this check$/)]);
  });
});

describe("the scripts of index.html", () => {
  /** What only Node does for the check, asserted to exist so its absence is this test's failure. */
  async function inNode() {
    const { inNode: node } = (await part<typeof ServedApi>("servedApi.ts")) as Partial<typeof ServedApi>;
    expect(node, "nothing runs the scripts of a page").toBeDefined();
    return node!;
  }
  const page = (scripts: string) => PAGE.replace('<script type="module"', `${scripts}<script type="module"`);
  let name: string | undefined;
  const Set = () => {
    name = (window as { desk?: { name: string } }).desk!.name;
    return <Page title="Set">{name}</Page>;
  };

  afterEach(() => {
    delete (window as { desk?: unknown }).desk;
  });

  it("run before the entry: what is written there, and what the server has beside it", async () => {
    const node = await inNode();
    const read = vi.spyOn(node, "publicFile").mockImplementation((path) => (path === "/config.js" ? "window.desk.name += ' desk'" : null));
    const found = await open({ "/": Set }, { given: { page: page('<script>window.desk = { name: "One" };</script><script src="%BASE_URL%config.js"></script>') } });
    expect(found).toMatchObject({ red: [], notes: [], ownOpened: 1 });
    expect(name).toBe("One desk");
    read.mockRestore();
  });

  it("one that throws is wrong as the start is, and the others go on", async () => {
    await inNode();
    const found = await open({ "/": Set }, { given: { page: page('<script>null.gone</script><script>window.desk = { name: "One" };</script>') } });
    expect(only(found)).toMatchObject({ what: expect.stringMatching(/^it throws TypeError: Cannot read properties of null/), on: ["the start of the app"] });
    expect(found.ownOpened).toBe(1);
  });

  it.each([
    ['<script src="/gone.js"></script>', "/gone.js"],
    ['<script src="https://maps.example.test/api.js"></script>', "https://maps.example.test/api.js"],
    ['<script type="module" src="https://maps.example.test/src/maps.js"></script>', "https://maps.example.test/src/maps.js"],
    ['<script type="module">window.desk = {};</script>', "a module written in the page"],
  ])("one that is not run is named, and so is what misses it: %s", async (script, source) => {
    await inNode();
    const Other = () => { throw new Error("Its own."); };
    const found = await open({ "/": Set, "/other": Other }, { given: { page: page(script) } });
    expect(only(found).what).toBe("it throws Error: Its own.");
    expect(found.notes).toEqual([
      `index.html has a script that this check does not run: ${source}`,
      expect.stringMatching(/^\/ \(View0\): it throws TypeError: .*; not judged, it may need the script of index\.html that this check does not run: /),
    ]);
  });
});


describe("what says nothing about the app is named", () => {
  it("another host, a file of the web server, and an answer the app's process excuses", async () => {
    const Elsewhere = ({ address }: { address: string }) => {
      const [failure, fail] = useState<Error | null>(null);
      useEffect(() => {
        fetch(address).catch(fail);
      }, [address]);
      if (failure) throw failure;
      return <Page title="Elsewhere">Text</Page>;
    };
    const excused = () => Response.json({ detail: "No" }, { status: 500, headers: { "x-terp-excuse": encodeURIComponent("it calls mail.example.test:25, and this check opens no connection") } });
    const found = await open(
      {
        "/": Home, "/rates": () => <Elsewhere address="https://rates.example.test/today" />, "/words": () => <Elsewhere address="/words.json" />,
        "/mail": () => <Asks path="/api/v1/mail" />, "/away": () => <Asks path="/api/v1/away" />,
      },
      { api: { "/api/v1/mail": excused, "/api/v1/away": refused(503, "Away.") } },
    );
    expect(said(found)).toEqual([]);
    expect(found.notes).toEqual([
      expect.stringMatching(/^\/rates \(View1\): it throws TypeError: .*; not judged, it calls rates\.example\.test, and this check opens no connection$/),
      expect.stringMatching(/^\/words \(View2\): it throws TypeError: .*; not judged, it asks for \/words\.json, which is not served here$/),
      expect.stringMatching(/^\/mail \(View3\): it shows an error: .*; not judged, it calls mail\.example\.test:25, and this check opens no connection$/),
      expect.stringMatching(/^\/away \(View4\): it shows an error: .*; not judged, GET \/api\/v1\/away answers 503 .*, which can be right on this machine$/),
    ]);
  });

  it("another host that the app's code reached for with Node's own connections", async () => {
    const { outside } = await part<typeof ServedApi>("servedApi.ts");
    expect(outside, "nothing keeps what Node's own connections reached for").toBeDefined();
    const Beats = () => {
      outside.push("beats.example.test:443");
      throw new Error("No beat.");
    };
    const found = await open({ "/": Home, "/beats": Beats, "/later": () => { throw new Error("Its own."); } });
    expect(found.notes).toEqual(["/beats (View1): it throws Error: No beat.; not judged, it calls beats.example.test:443, and this check opens no connection"]);
    expect(only(found).what).toBe("it throws Error: Its own.");
  });

  it.each([403, 404, 409])("a screen that shows a refusal which can be right for this person: %i", async (status) => {
    const Throws = () => {
      const client = useTerpClient();
      const [failure, fail] = useState<unknown>(null);
      useEffect(() => void client.GET("/api/v1/mine" as "/api/v1/me/", {}).then((answer) => unwrap(answer)).catch(fail), [client]);
      if (failure) throw failure;
      return <Page title="Throws">Text</Page>;
    };
    const found = await open({ "/": Home, "/mine": () => <Asks path="/api/v1/mine" />, "/throws": Throws }, { api: { "/api/v1/mine": refused(status, "No employee.") } });
    expect(said(found)).toEqual([]);
    const answer = `GET /api/v1/mine answers ${status} {"code":"refused","detail":"No employee."}`;
    const reason = "can be right for the administrator of this check";
    // The answer is in each note once: the error a screen throws does not name its request.
    expect(found.notes.map((note) => note.replace(/^.*?(?=\(GET|; not judged)/, ""))).toEqual([
      `(${answer}); not judged, that ${reason}`, `; not judged, ${answer}, which ${reason}`,
    ]);
    expect(found.notes[0]).toMatch(/^\/mine \(View1\): it shows an error: /);
    expect(found.notes[1]).toMatch(/^\/throws \(View2\): it throws ApiError: /);
  });

  const modules = "/desk/frontend/node_modules";
  it.each([
    [`Unknown file extension ".css" for ${modules}/grid-lib/grid.css`, "grid-lib"],
    [`Cannot find module '${modules}/@grid/lib/part' imported from ${modules}/@grid/lib/index.js`, "@grid/lib"],
    [`Directory import '${modules}/grid-lib/part' is not supported resolving ES modules imported from ${modules}/grid-lib/index.js`, "grid-lib"],
    // Files that the app itself asks for, and that no build finds either.
    [`Cannot find module '${modules}/grid-lib/gone' imported from /desk/frontend/src/main.tsx`, null],
    ["Cannot find module '/src/gone' imported from /desk/frontend/src/main.tsx", null],
  ])("a package that Node cannot load as the build does: %s", async (message, name) => {
    const found = await open({}, { start: async () => { throw new Error(message); } });
    if (name === null) return expect(only(found).what).toBe(`it throws Error: ${message}`);
    expect(found).toMatchObject({ red: [], notes: [
      `the start of the app: it throws Error: ${message}; not judged, Node cannot load the package ${name} as the build does: add it to test.server.deps.inline in frontend/vitest.config.ts`,
    ] });
  });

  it("a screen that waits for the first message of a connection it opened, and no other that stays loading", async () => {
    const Live = () => {
      const [text, tell] = useState("");
      useEffect(() => {
        const socket = new WebSocket("wss://api.example.test/live");
        socket.onmessage = ({ data }) => tell(data as string);
        return () => socket.close();
      }, []);
      return <Page title="Live">{text || <LoadingState />}</Page>;
    };
    const Loads = () => <Page title="Loads"><LoadingState /></Page>;
    const found = await open({ "/": Home, "/a": Live, "/b": Live, "/c": Live, "/d": Live, "/e": Live, "/loads": Loads });
    expect(only(found)).toMatchObject({ what: "it shows that it is loading, and nothing is on its way", on: ["/loads (View6)"] });
    expect(found.notes).toHaveLength(5);
    expect(found.notes[0]).toBe(
      "/a (View1): it shows that it is loading, and nothing is on its way; not judged, it waits for a message from wss://api.example.test/live, and nothing arrives there in this check: put a stand-in in frontend/vitest.setup.ts",
    );
  }, 60_000);

  it("a feature of a browser that jsdom does not have, by its name or by jsdom's own word", async () => {
    const lacking: string[] = [];
    const Works = () => {
      useEffect(() => {
        new Worker("/work.js");
      }, []);
      return <Page title="Works">Text</Page>;
    };
    const Draws = () => {
      lacking.push("HTMLCanvasElement's getContext() method");
      throw new TypeError("Cannot read properties of null (reading 'fillRect')");
    };
    const found = await open({ "/": Home, "/works": Works, "/draws": Draws }, { given: { lacking } });
    expect(said(found)).toEqual([]);
    expect(found.notes).toEqual([
      expect.stringMatching(/^\/works \(View1\): it throws ReferenceError: .*; not judged, it needs Worker, which .*frontend\/vitest\.setup\.ts$/),
      expect.stringMatching(/^\/draws \(View2\): it throws TypeError: .*; not judged, it needs HTMLCanvasElement's getContext\(\) method, which /),
    ]);
  });

  it.each([
    ["navigator.geolocation", () => navigator.geolocation.getCurrentPosition(() => {})],
    ["navigator.geolocation", () => navigator.geolocation.watchPosition(() => {})],
    ["navigator.mediaDevices", () => void navigator.mediaDevices.enumerateDevices()],
    ["navigator.mediaDevices", () => void navigator.mediaDevices.getUserMedia({ video: true })],
    ["navigator.clipboard", () => void navigator.clipboard.readText()],
    ["navigator.clipboard", () => void navigator.clipboard.writeText("A")],
    ["navigator.vibrate", () => void navigator.vibrate(1)],
    ["window.AudioContext", () => void new window.AudioContext()],
    ["document.startViewTransition", () => void document.startViewTransition(() => {})],
  ])("a feature that jsdom does not have as a property, by what the app asks of it: %s", async (feature, use) => {
    const Uses = () => {
      useEffect(use, []);
      return <Page title="Uses">Text</Page>;
    };
    const found = await open({ "/": Home, "/uses": Uses });
    expect(found).toMatchObject({ red: [], notes: [
      expect.stringMatching(/^\/uses \(View1\): it throws TypeError: .*; not judged, /),
    ] });
    expect(found.notes[0]).toContain(`not judged, it needs ${feature}, which the test environment (jsdom) does not have: put a stand-in in `);
  });

  it.each([
    ["Cannot read properties of undefined (reading 'toString')", TypeError],
    ["Cannot read properties of null (reading 'getCurrentPosition')", TypeError],
    ["Cannot read properties of undefined (reading 'getCurrentPosition')", Error],
    ["row.share is not a function", TypeError],
    ["navigator.share is not a function", Error],
  ])("no fault of the app that only looks like one: %s", async (message, Kind) => {
    const found = await open({ "/": Home, "/breaks": () => { throw new Kind(message); } });
    expect(only(found).what).toBe(`it throws ${Kind.name}: ${message}`);
  });

  it("the measures of a drawing that the check does not give, and a page that the browser leaves", async () => {
    const lacking: string[] = [];
    const Draws = () => {
      useEffect(() => {
        const circle = document.createElementNS("http://www.w3.org/2000/svg", "circle") as SVGCircleElement;
        void circle.r.baseVal;
      }, []);
      return <Page title="Draws">Text</Page>;
    };
    const Goes = () => {
      useEffect(() => void lacking.push("navigation to another Document"), []);
      return <Page title="Goes"><LoadingState /></Page>;
    };
    const found = await open({ "/": Home, "/draws": Draws, "/goes": Goes }, { given: { lacking } });
    expect(found).toMatchObject({ red: [], notes: [
      expect.stringMatching(/^\/draws \(View1\): .*; not judged, it needs the measures of a drawing \(baseVal\), which /),
      expect.stringMatching(/^\/goes \(View2\): it shows that it is loading.*; not judged, it needs navigation to another Document, which /),
    ] });
  });

  it("a module that only a browser imports, and a package that has another build for one", async () => {
    const { inNode } = (await part<typeof ServedApi>("servedApi.ts")) as Partial<typeof ServedApi>;
    expect(inNode, "nothing reads what a package says of itself").toBeDefined();
    const asked = vi.spyOn(inNode!, "hasBrowserBuild").mockImplementation((folder) => folder.endsWith("/node_modules/@pdf/writer"));
    const thrown = (message: string, ...stack: string[]) => () => {
      throw Object.assign(new Error(message), { stack: [`Error: ${message}`, ...stack].join("\n") });
    };
    const own = "    at V (/desk/frontend/src/V.tsx:3:1)";
    const found = await open({
      "/": Home,
      "/view": thrown("Setting up fake worker failed: \"Only URLs with a scheme in: file and data are supported by the default ESM loader. Received protocol 'http:'\"", own),
      "/write": thrown("This is for the web.", "    at write (file:///desk/frontend/node_modules/@pdf/writer/lib/index.js:7:1)", own),
      "/other": thrown("Not this way.", "    at f (/desk/frontend/node_modules/plain/index.js:7:1)", own),
      "/own": thrown("Its own.", own, "    at write (/desk/frontend/node_modules/@pdf/writer/lib/index.js:7:1)"),
    });
    expect(said(found)).toEqual(["it throws Error: Not this way.", "it throws Error: Its own."]);
    expect(found.notes).toEqual([
      expect.stringMatching(/^\/view \(View1\): .*; not judged, a browser imports a module from an address and Node does not: put a stand-in for the package in frontend\/vitest\.setup\.ts with vi\.mock$/),
      expect.stringMatching(/^\/write \(View2\): .*; not judged, the package @pdf\/writer has another build for browsers than the one that Node loads here: put a stand-in for it in frontend\/vitest\.setup\.ts with vi\.mock$/),
    ]);
    asked.mockRestore();
  });

  it("an app without this router, an app that knows no administrator, and the end of the time", async () => {
    const bare = await open({}, { start: async () => { document.body.textContent = "Hello"; } });
    expect(bare).toMatchObject({ red: [], notes: [expect.stringContaining("does not use the router of @terpjs/react-core")] });
    const stranger = await open({ "/": Home }, { api: { "/api/v1/me/": refused(401, "Who are you?") } });
    expect(stranger).toMatchObject({ red: [], notes: ["no screen was opened: the app does not know the administrator of this check"] });
    const late = await open({ "/": Home, "/other": Home }, { given: { limit: 0 } });
    expect(late).toMatchObject({ done: true, red: [], notes: ["the other screens were not opened: the time was over"] });
  }, 60_000);
});
