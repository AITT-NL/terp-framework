// @vitest-environment jsdom
/**
 * The check `frontend-screens` on small apps (ADR 0257): what is red, what is named and not red,
 * and what works and must stay green. Each app starts as a real one does, with an API of the test.
 */
import { RouterProvider } from "@tanstack/react-router";
import type { ModuleRoute, NavItem } from "@terpjs/contract";
import { lazy, Suspense, useCallback, useEffect, useMemo, useState, type ComponentType } from "react";
import { createRoot } from "react-dom/client";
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
  rows?: [string, string][];
  /** Loads the entry file that the page names. */
  start?: (entry: string) => Promise<unknown>;
  given?: Partial<Given>;
}

const kept = ["fetch", "Request", "XMLHttpRequest", "WebSocket", "EventSource", "scrollTo", "matchMedia"] as const;
const before = new Map<string, unknown>();

beforeEach(() => {
  for (const name of kept) before.set(name, (globalThis as Record<string, unknown>)[name]);
  window.history.replaceState(null, "", "/");
});

afterEach(async () => {
  if ("./watch.tsx" in parts) {
    const { watched } = await part<typeof Watch>("watch.tsx");
    for (const root of watched.roots) root.unmount();
    Object.assign(watched, { router: undefined, manifests: [], denied: false, thrown: [], roots: [] });
  }
  for (const [name, value] of before) Object.assign(globalThis, { [name]: value });
  document.head.innerHTML = "";
  document.body.innerHTML = "";
  for (const { name } of [...document.documentElement.attributes]) document.documentElement.removeAttribute(name);
});

/** Start an app of *screens* and open every one of them. */
async function open(screens: Screens, { nav, api = {}, rows = [], start, given, ...options }: App = {}): Promise<Found> {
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
    views: Object.fromEntries(all.map(({ route, view }) => [route.view, view])),
  };
  await openScreens({
    page: PAGE, api: served, rows, root: "/nowhere", strays: [], lacking: [], moves, found, limit: 120_000, patience: 300,
    importsSettled: vi.dynamicImportSettled,
    start: start ?? (async () => {
      renderTerpApp({ title: "Desk", adminArea: false, modules: { "./modules/desk/module.tsx": desk }, ...options });
    }),
    ...given,
  });
  observer.disconnect();
  return found;
}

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
    expect(found).toEqual({ done: true, red: [], notes: [], own: 4, ownOpened: 4, others: 1, threw: false });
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
    const found = await open({ "/": Slow, "/lazy": Lazy, "/named": Named, "/moving": Moving, "/polls": Polls }, { api: { "/api/v1/slow": slow } });
    expect(said(found)).toEqual([]);
    expect(found.ownOpened).toBe(5);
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
      { rows: [["/api/v1/orders/", OTHER]], api: ORDERS },
    );
    expect(said(found)).toEqual([]);
    expect(found.notes).toEqual([
      "/invited (View4): it shows an error: The link is not complete; not judged, it was opened without the values its route declares in the address",
      "/orders/:orderId (View1): not opened, no example row fits it",
      "/wizard/:step (View2): not opened, no example row fits it",
      "/a/:one/b/:two (View3): not opened, no link on a screen leads to it",
    ]);
    expect(found.ownOpened).toBe(1);
  }, 60_000);
});

describe("the start of the app", () => {
  it("is what index.html says: each entry file, and the tags of the page", async () => {
    const page = `<!doctype html><html lang="nl" data-look="calm"><head><meta name="app-version" content="1.2">
      <script>window.never = true</script></head><body class="desk"><div id="root"></div>
      <script type="module" src="./src/first.ts"></script><script type="module" src="src/main.tsx?v=1"></script>
      <script type="module" src="https://cdn.example.test/a.js"></script><script src="/old.js"></script></body></html>`;
    const seen: unknown[] = [];
    await open({}, { given: { page }, start: async (entry) => {
      const { documentElement: { lang, dataset }, body } = document;
      seen.push([entry, lang, dataset.look, body.className, document.querySelector<HTMLMetaElement>("meta[name=app-version]")?.content, document.scripts.length]);
    } });
    expect(seen).toEqual(["/src/first.ts", "/src/main.tsx"].map((entry) => [entry, "nl", "calm", "desk", "1.2", 0]));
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
    expect(said(found)).toEqual(["it throws TypeError: x is undefined", expect.stringMatching(/^it leaves a failure unhandled: Error: Nobody heard this\.$/)]);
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
    const found = await open({ "/": () => <Asks path="/api/v1/orders/{order_id}" /> });
    expect(only(found).what).toMatch(/^GET \/api\/v1\/orders\/\{order_id\} still holds a name in braces: .*it answers 404/);
  });

  it("an error state over an address that no operation of the API has, and one without any refusal", async () => {
    const Broken = () => <Page title="Broken"><ErrorState title="It broke" /></Page>;
    const found = await open({ "/": () => <Asks path="/api/v1/nothing" />, "/broken": Broken });
    expect(said(found)).toEqual([expect.stringMatching(/^it shows an error: .+ \(GET \/api\/v1\/nothing answers 404 /), "it shows an error: It broke"]);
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
    const Lost = () => <Orders onRowClick={() => window.history.pushState(null, "", "/lost")} />;
    const found = await open({ "/": Home, "/list": List, "/tabbed": Tabbed, "/orders": Lost });
    expect(found.red.map(({ what, on }) => [what, ...on])).toEqual([
      ["it shows that it is loading, and nothing is on its way", "/list (View1)"],
      ["it throws Error: The tab breaks.", '/tabbed (View2), tab "B"'],
      ["it leads to /lost, which no route opens", "the first row on /orders (View3)"],
    ]);
  });

  it("a guessed id over which the API fails, or that never reaches it, once", async () => {
    const Braces = () => {
      useRouteParam("stepId" as never);
      return <Asks path="/api/v1/steps/{step_id}" />;
    };
    const found = await open(
      { "/": Home, "/orders/:orderId": Order, "/steps/:stepId": Braces },
      { rows: [["/api/v1/orders/", ROW]], api: { [`/api/v1/orders/${ROW}`]: refused(500, "It fails.") } },
    );
    expect(found.red.map(({ what, on }) => [what.slice(0, 40), ...on])).toEqual([
      ["GET /api/v1/orders/<id> answers 500 {\"co", "/orders/:orderId (View1), with the id of an example row"],
      ["GET /api/v1/steps/{step_id} still holds ", "/steps/:stepId (View2), with the id of an example row"],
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

  it("a role or a permission that nobody has", async () => {
    const found = await open({ "/": Home, "/closed": [Home, { role: "manager" }], "/shut": [Home, { permission: "desk.shut" }], "/open": [Home, { permission: "desk.close" }] });
    expect(said(found)).toEqual([
      'nobody may open it: it asks for role "manager", which the administrator of this check does not have',
      'nobody may open it: it asks for permission "desk.shut", which the administrator of this check does not have',
    ]);
  });

  it("a menu entry, a link and a redirect to an address no route opens", async () => {
    const Links = () => (
      <Page title="Links">
        <Link to={"/ordres" as never}>Orders</Link>
        <a href="/manual.pdf">Manual</a>
        <a href="https://example.com/ordres">Elsewhere</a>
        <a href="/api/v1/export" download>Export</a>
      </Page>
    );
    const Redirects = () => {
      useEffect(() => window.history.pushState(null, "", "/gone"), []);
      return <Page title="Redirects">Text</Page>;
    };
    const found = await open({ "/": Links, "/redirects": Redirects }, { nav: [{ label: "Lost", to: "/lost" }, { label: "Empty", to: "" }, { label: "Home", to: "/" }] });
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
    ["window.requestIdleCallback", () => void window.requestIdleCallback(() => {})],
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

  it("an app without this router, an app that knows no administrator, and the end of the time", async () => {
    const bare = await open({}, { start: async () => { document.body.textContent = "Hello"; } });
    expect(bare).toMatchObject({ red: [], notes: [expect.stringContaining("does not use the router of @terpjs/react-core")] });
    const stranger = await open({ "/": Home }, { api: { "/api/v1/me/": refused(401, "Who are you?") } });
    expect(stranger).toMatchObject({ red: [], notes: ["no screen was opened: the app does not know the administrator of this check"] });
    const late = await open({ "/": Home, "/other": Home }, { given: { limit: 0 } });
    expect(late).toMatchObject({ done: true, red: [], notes: ["the other screens were not opened: the time was over"] });
  }, 60_000);
});
