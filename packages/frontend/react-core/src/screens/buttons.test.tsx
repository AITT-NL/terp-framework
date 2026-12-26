// @vitest-environment jsdom
/**
 * The second round of the check `frontend-screens` on small apps (ADR 0272): a person with the lowest
 * role looks at each page and presses its buttons. The API of the test answers as the guard does.
 */
import { useNavigate } from "@tanstack/react-router";
import type { ModuleRoute, NavItem } from "@terpjs/contract";
import { useEffect, useMemo, useRef, useState, type ComponentType, type ReactNode } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import {
  Authorized, Button, ConfirmDialog, DataView, ErrorState, Field, FormPage, InMemoryDataViewRepository, Input, Link, ModuleNav,
  OverviewPage, Page, PageActions, renderTerpApp, Select, Stack, Tabs, unwrap, useAuth, useRouteParam, useTerpClient,
  type RenderTerpAppOptions,
} from "../index";
import type * as Buttons from "./buttons";
import type { GivenPerson } from "./buttons";
import type { Finding, Found } from "./openScreens";
import type * as ServedApi from "./servedApi";
import type * as Watch from "./watch";

const parts = import.meta.glob("./{buttons,servedApi,watch}.{ts,tsx}");

vi.mock("../router", async (original) => {
  const watch = await vi.importActual<typeof Watch>("./watch");
  return watch.watchRouter(await original());
});
vi.mock("react-dom/client", async (original) => {
  const watch = await vi.importActual<typeof Watch>("./watch");
  return watch.watchRoots(await original());
});

/** One part of the check, asserted to exist so its absence is this test's failure. */
async function part<T>(file: string): Promise<T> {
  expect(Object.keys(parts), "nobody presses the buttons of an app").toContain(`./${file}`);
  return (await parts[`./${file}`]!()) as T;
}

const ROW = "0b8f4c4e-5a27-4c0e-9d5e-0a4f0f1f2a3b";
const OTHER = "7d1f0a52-96c1-4c56-8a0b-4a2f1f6f9c11";
const VIEWER = { id: OTHER, email: "viewer@example.com", role_rank: 10, role_name: "viewer", permissions: [] };
const PAGE = '<!doctype html><body><div id="root"></div><script type="module" src="/src/main.tsx"></script></body>';

type Answer = object | ((sent: { body: string }) => Response | Promise<Response>);
type Screens = Record<string, ComponentType | [ComponentType, Partial<ModuleRoute>]>;

interface App extends Partial<RenderTerpAppOptions> {
  nav?: NavItem[];
  /** What the API answers, by method and path. Everything else is a 404. */
  api?: Record<string, Answer>;
  given?: Partial<GivenPerson>;
  start?: () => Promise<void>;
}

const kept = [
  "fetch", "Request", "XMLHttpRequest", "WebSocket", "EventSource", "scrollTo", "matchMedia", "confirm", "prompt", "alert", "print", "open",
] as const;
const before = new Map<string, unknown>();
/** What the API was asked, in the order it was asked. */
let sent: string[];

beforeEach(() => {
  sent = [];
  for (const name of kept) before.set(name, (globalThis as Record<string, unknown>)[name]);
  window.history.replaceState(null, "", "/");
});

afterEach(async () => {
  const { watched } = await part<typeof Watch>("watch.tsx");
  for (const root of watched.roots) root.unmount();
  Object.assign(watched, { router: undefined, manifests: [], denied: false, thrown: [], roots: [], from: null });
  for (const [name, value] of before) Object.assign(globalThis, { [name]: value });
  document.body.innerHTML = "";
});

/** Start an app of *screens* as a viewer, and press its buttons. */
async function press(screens: Screens, { nav, api = {}, given, start, ...options }: App = {}): Promise<Found> {
  const { pressButtons } = await part<typeof Buttons>("buttons.ts");
  const { likeABrowser, ServedApi: Served } = await part<typeof ServedApi>("servedApi.ts");
  const found: Found = { done: false, red: [], notes: [], own: 0, ownOpened: 0, others: 0, threw: false };
  const moves = { count: 0 };
  const moved = () => {
    moves.count += 1;
  };
  const answers: Record<string, Answer> = { "GET /api/v1/me/": VIEWER, ...api };
  const served = new Served(async (address, init) => {
    const name = `${init.method} ${address.split("?")[0]}`;
    sent.push(name);
    const answer = answers[name];
    if (answer === undefined) return Response.json({ code: "not_found", detail: "Not found" }, { status: 404 });
    if (typeof answer !== "function") return Response.json(answer);
    return answer({ body: init.body === undefined ? "" : new TextDecoder().decode(init.body as ArrayBuffer) });
  }, "a-token", given?.root ?? "/nowhere", moved);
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
  await pressButtons({
    page: PAGE, api: served, rows: [], root: "/nowhere", strays: [], lacking: [], moves, found, limit: 120_000, patience: 300,
    answerMs: 400, screenMs: 20_000, person: "viewer", closed: [], unopened: [],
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

/** What the guard of the module `desk` answers to somebody without *needs*. */
const guarded = (needs = "role:editor") => () =>
  Response.json({ code: "permission_denied" }, { status: 403, headers: { "x-terp-guard": encodeURIComponent(`${needs} desk`) } });
const refused = (status: number) => () => Response.json({ code: "refused", detail: "Not this one." }, { status });
const SAVES = "POST /api/v1/orders/";
const AROUND = 'put <Authorized action="write" module="desk"> around it';

const Home = () => <Page title="Home">Welcome</Page>;
const Nothing = ({ title = "Order", children }: { title?: string; children?: ReactNode }) => <Page title={title}>{children ?? "Text"}</Page>;

/** Sends one write, and keeps what goes wrong with it to itself. */
function useSend(method: "POST" | "DELETE" | "PATCH" = "POST", path = "/api/v1/orders/") {
  const client = useTerpClient();
  return async (body: object = {}) => {
    const send = client[method] as unknown as (path: string, init: object) => Promise<never>;
    try {
      unwrap(await send(path, { body }));
    } catch {
      // The screen says it in its own way.
    }
  };
}

function Sends({ label = "Save", ...more }: { label?: string; method?: "POST" | "DELETE" | "PATCH"; path?: string }) {
  const send = useSend(more.method, more.path);
  return <Button onClick={() => void send()}>{label}</Button>;
}

/** A form as an app has one: a name, a day and a kind, each required. */
function OrderForm({ onSaved = () => {}, children }: { onSaved?: () => void; children?: ReactNode }) {
  const send = useSend();
  const [values, change] = useState({ name: "", day: "", kind: "", count: "" });
  const set = (name: string) => (event: { target: { value: string } }) => change((old) => ({ ...old, [name]: event.target.value }));
  return (
    <FormPage title="New order" parents={[{ label: "Orders", to: "/" }]}>
      <Stack as="form" onSubmit={(event: { preventDefault: () => void }) => { event.preventDefault(); void send(values).then(onSaved); }}>
        <Field label="Name"><Input value={values.name} onChange={set("name")} required minLength={12} maxLength={20} /></Field>
        <Field label="Day"><Input type="date" value={values.day} onChange={set("day")} required min="2100-01-01" /></Field>
        <Field label="Count"><Input type="number" value={values.count} onChange={set("count")} required min={5} /></Field>
        <Field label="Kind">
          <Select value={values.kind} onChange={set("kind")} required>
            <option value="">Choose</option>
            <option value="big">Big</option>
          </Select>
        </Field>
        <Button type="submit" disabled={values.name === ""}>Save</Button>
      </Stack>
      {children}
    </FormPage>
  );
}

interface OrderRow {
  id: string;
  name: string;
}

function ListOf({ actions, onRowClick }: { actions?: ReactNode; onRowClick?: (id: string) => void }) {
  const repository = useMemo(() => new InMemoryDataViewRepository<OrderRow>([{ id: ROW, name: "First" }, { id: OTHER, name: "Second" }], {
    getRowId: (row) => row.id, getValue: (row) => row.name,
  }), []);
  const list = {
    viewId: "orders", repository, columns: [{ id: "name", header: "Name", accessor: (row: OrderRow) => row.name }],
  };
  return (
    <OverviewPage title="Orders" actions={actions}>
      {onRowClick ? <DataView {...list} getRowLabel={(row) => row.name} onRowClick={(row) => onRowClick(row.id)} /> : <DataView {...list} />}
    </OverviewPage>
  );
}

describe("a button that is always refused is red", () => {
  it("a form that is filled in and sent, with its address, its right, and what repairs it", async () => {
    const bodies: object[] = [];
    const List = () => <ListOf actions={<Link to={"/orders/new" as never}>New order</Link>} />;
    const api = { [SAVES]: ({ body }: { body: string }) => {
      bodies.push(JSON.parse(body));
      return guarded()();
    } };
    const found = await press({ "/": List, "/orders/new": () => <OrderForm /> }, { api, nav: [{ label: "New", to: "/orders/new" }] });
    expect(only(found)).toEqual({
      what: 'the button "Save" sends POST /api/v1/orders/, which needs the role editor',
      on: ["/orders/new (View1)"],
      lines: [],
      repair: [
        AROUND,
        'or, if /orders/new is only for that, put role: "editor" on its route in module.tsx and on "New" in the menu, '
          + 'and <Authorized action="write" module="desk"> around what leads there: "New order" on / (View0)',
      ],
    });
    expect(bodies[0]).toEqual({ name: "Example 1111", day: "2100-01-01", kind: "big", count: "5" });
    expect(found).toMatchObject({ done: true, notes: [], pressed: expect.any(Number) });
  });

  it("names the line of the app that asked, and a permission", async () => {
    const found = await press({ "/": () => <Nothing><Sends label="Approve" path={`/api/v1/orders/${ROW}/approve?by=1`} /></Nothing> }, {
      api: { [`POST /api/v1/orders/${ROW}/approve`]: guarded("permission:orders.approve") }, given: { root: "/src" },
    });
    const finding = only(found);
    expect(finding.what).toBe('the button "Approve" sends POST /api/v1/orders/<id>/approve, which needs the permission orders.approve');
    expect(finding.repair).toEqual(['put <Authorized action="write" module="desk" permission="orders.approve"> around it']);
  });

  it("asks for the administrator where the guard does, and says less of a guard that names no role", async () => {
    const Three = () => <Nothing>{["Close", "Open", "Plan"].map((name) => <Sends key={name} label={name} path={`/api/v1/${name.toLowerCase()}`} />)}</Nothing>;
    const found = await press({ "/": Three }, { api: {
      "POST /api/v1/close": guarded("role:admin"), "POST /api/v1/open": guarded("no_policy"), "POST /api/v1/plan": guarded("role:planner"),
    } });
    expect(found.red.map(({ what, repair }) => [what, repair![0]])).toEqual([
      ['the button "Close" sends POST /api/v1/close, which needs the role admin', 'put <Authorized action="admin" module="desk"> around it'],
      ['the button "Open" sends POST /api/v1/open, which the role viewer may not do', AROUND],
      ['the button "Plan" sends POST /api/v1/plan, which needs the role planner', `${AROUND}, or action="admin": the one that planner is enough for`],
    ]);
  });

  it("once for the screens it is on, and once for the rows of a list", async () => {
    const Rows = () => (
      <Nothing>
        <table><tbody>{["First", "Second"].map((name) => (
          <tr key={name}><td>{name}</td><td>Draft</td><td><Sends label={`Remove ${name}`} method="DELETE" path={`/api/v1/orders/${name === "First" ? ROW : OTHER}`} /></td></tr>
        ))}</tbody></table>
        <Sends />
      </Nothing>
    );
    const api = { [SAVES]: guarded(), [`DELETE /api/v1/orders/${ROW}`]: guarded(), [`DELETE /api/v1/orders/${OTHER}`]: guarded() };
    const found = await press({ "/": Rows, "/again": () => <Nothing><Sends /></Nothing> }, { api });
    expect(found.red.map(({ what, on }) => [what, on])).toEqual([
      ['the button "Remove First" sends DELETE /api/v1/orders/<id>, which needs the role editor', ["/ (View0)"]],
      ['the button "Save" sends POST /api/v1/orders/, which needs the role editor', ["/ (View0)", "/again (View1)"]],
    ]);
  });

  it("each button, link and choice of a row on one address, and each of them once for all the rows", async () => {
    const orders = [{ id: ROW, name: "Big order", state: "Draft" }, { id: OTHER, name: "Small one", state: "Closed" }];
    const Row = ({ id, name, state }: typeof orders[number]) => {
      const go = useNavigate();
      const change = useSend("PATCH", `/api/v1/orders/${id}`);
      const edit = `/orders/${id}/edit` as never;
      return (
        <li>
          <Button onClick={() => void go({ to: edit })}>{name}</Button>
          <Link to={edit}>Edit</Link><Link to={edit}>Copy</Link>
          {/* The one row has a button that the other one does not have, in the same place. */}
          {state === "Draft" ? <Button onClick={() => void change()}>Approve</Button> : <Button onClick={() => void change()}>Reopen</Button>}
          <Button onClick={() => void change()}>{`Remind of ${name}, on ${state === "Draft" ? "12-05" : "13-06"}`}</Button>
          <Button onClick={() => void change()}>Draft</Button><Button onClick={() => void change()}>Closed</Button>
          <Button onClick={() => void change()}>Step 1</Button><Button onClick={() => void change()}>Step 2</Button>
          <PageActions overflow={[{ label: "Keep", onSelect: () => void change() }, { label: "Forget", onSelect: () => void change() }]} />
        </li>
      );
    };
    const List = () => {
      const [rows, show] = useState<typeof orders>([]);
      useEffect(() => void fetch("/api/v1/orders/").then(async (answer) => show(await answer.json())), []);
      return <Nothing><ul>{rows.map((row) => <Row key={row.id} {...row} />)}</ul></Nothing>;
    };
    const found = await press({ "/": List, "/orders/:orderId/edit": [Home, { role: "editor" }] }, { api: {
      "GET /api/v1/orders/": orders, [`PATCH /api/v1/orders/${ROW}`]: guarded(), [`PATCH /api/v1/orders/${OTHER}`]: guarded(),
    } });
    const names = said(found).map((what) => what.replace(/^the (button|link) /, "").replace(/ (sends|leads).*$/, "").replace(/^"[^"]*" and then /, ""));
    expect(names.sort()).toEqual([
      '"Approve"', '"Big order"', '"Closed"', '"Copy"', '"Draft"', '"Edit"', '"Forget"', '"Keep"', '"Remind of Big order, on 12-05"', '"Reopen"',
      '"Step 1"', '"Step 2"',
    ]);
  }, 30_000);

  /** A button whose write goes out, or goes out again, only once its page is left. */
  function SendsLater({ label, atOnce }: { label: string; atOnce: boolean }) {
    const send = useSend();
    const isPressed = useRef(false);
    useEffect(() => () => {
      if (isPressed.current) void send();
    }, []);
    return <Button onClick={() => { isPressed.current = true; if (atOnce) void send(); }}>{label}</Button>;
  }

  it("a write that the app sends once more by itself", async () => {
    const found = await press({ "/": () => <Nothing><SendsLater label="Save" atOnce /></Nothing> }, { api: { [SAVES]: guarded() } });
    expect(only(found).what).toBe('the button "Save" sends POST /api/v1/orders/, which needs the role editor');
    expect(found.notes).toEqual([]);
  });

  it("a write that another button sends as well, a while after its press", async () => {
    const Late = () => <Nothing><SendsLater label="Later" atOnce={false} /></Nothing>;
    const found = await press({ "/": Late, "/next": () => <Nothing><Sends /></Nothing> }, { api: { [SAVES]: guarded() } });
    expect(only(found)).toMatchObject({ what: 'the button "Save" sends POST /api/v1/orders/, which needs the role editor', on: ["/next (View1)"] });
    expect(sent.filter((one) => one === SAVES)).toHaveLength(3);
  });

  it("with its line and its repair once, however many buttons and pages have it", async () => {
    const Save = () => <Button onClick={() => void fetch("/api/v1/orders/", { method: "POST" })}>Save</Button>;
    const Twice = () => <Nothing><Stack as="form"><Input aria-label="Name" /><Save /><Save /></Stack></Nothing>;
    const found = await press({ "/": Twice, "/again": () => <Nothing><Save /></Nothing> }, {
      api: { [SAVES]: guarded() }, given: { root: import.meta.url.replace(/^file:\/\/|\/[^/]*$/g, "") },
    });
    const finding = only(found);
    expect(finding.lines).toHaveLength(1);
    expect(finding.repair).toEqual([AROUND, 'or, if / is only for that, put role: "editor" on its route in module.tsx']);
  });

  it("a form names what leads to it: a button too, and neither itself nor an entry of the menu that asks already", async () => {
    const Start = () => {
      const go = useNavigate();
      return <Nothing><Button onClick={() => void go({ to: "/orders/new" as never })}>Register</Button></Nothing>;
    };
    const Form = () => <OrderForm><Link to={"/orders/new" as never}>Begin again</Link></OrderForm>;
    const found = await press({ "/": Start, "/orders/new": Form }, {
      api: { [SAVES]: guarded() },
      nav: [{ label: "New", to: "/orders/new", role: "editor" }, { label: "Add", to: "/orders/new", permission: "orders.add" as never }],
    });
    expect(only(found).repair![1]).toBe('or, if /orders/new is only for that, put role: "editor" on its route in module.tsx, '
      + 'and <Authorized action="write" module="desk"> around what leads there: "Register" on / (View0)');
  });

  it("behind a box that must be ticked and an urgent question, and what is written already stays", async () => {
    const bodies: string[] = [];
    const Asks = () => {
      const [open, setOpen] = useState(false);
      const [agreed, agree] = useState(false);
      const [code, write] = useState("");
      const send = useSend();
      return (
        <Nothing>
          <Stack as="form" onSubmit={(event: { preventDefault: () => void }) => { event.preventDefault(); setOpen(true); }}>
            <input type="checkbox" aria-label="Agreed" required checked={agreed} onChange={(event) => agree(event.target.checked)} />
            <input aria-label="Code" readOnly value={code} onInput={(event) => write(event.currentTarget.value)} />
            <Button type="submit">Send</Button>
          </Stack>
          {open && <div role="alertdialog"><Button onClick={() => void send({ agreed, code })}>Yes</Button></div>}
        </Nothing>
      );
    };
    const found = await press({ "/": Asks }, { api: { [SAVES]: ({ body }: { body: string }) => {
      bodies.push(body);
      return guarded()();
    } } });
    expect(only(found).what).toBe('the button "Send" and then "Yes" sends POST /api/v1/orders/, which needs the role editor');
    expect(JSON.parse(bodies[0]!)).toEqual({ agreed: true, code: "" });
  });

  it("behind a question, a choice of a menu, and a question of the browser itself", async () => {
    const Asks = () => {
      const [open, setOpen] = useState(false);
      const [reason, setReason] = useState("");
      const send = useSend("DELETE", "/api/v1/orders/1");
      const archive = useSend("POST", "/api/v1/orders/1/archive");
      const rename = useSend("PATCH", "/api/v1/orders/1");
      return (
        <Nothing>
          <Button onClick={() => setOpen(true)}>Remove</Button>
          <Button onClick={() => { if (window.confirm("Sure?") && window.prompt("What?")) void rename(); }}>Rename</Button>
          <PageActions overflow={[{ label: "Print", onSelect: () => window.print() }, { label: "Archive", onSelect: () => void archive() }]} />
          <ConfirmDialog
            open={open} onOpenChange={setOpen} title="Remove it?" onConfirm={() => void send()} confirmDisabled={reason === ""}
            description={<Input value={reason} onChange={(event) => setReason(event.target.value)} />}
          />
        </Nothing>
      );
    };
    const found = await press({ "/": Asks }, { api: {
      "DELETE /api/v1/orders/1": guarded(), "POST /api/v1/orders/1/archive": guarded(), "PATCH /api/v1/orders/1": guarded(),
    } });
    expect(said(found)).toEqual(expect.arrayContaining([
      'the button "Remove" and then "Confirm" sends DELETE /api/v1/orders/1, which needs the role editor',
      'the button "Rename" sends PATCH /api/v1/orders/1, which needs the role editor',
      expect.stringMatching(/^the button ".*" and then "Archive" sends POST \/api\/v1\/orders\/1\/archive, which needs the role editor$/),
    ]));
    expect(found.red).toHaveLength(3);
    // A choice is no element that something can stand around.
    const choice = found.red.find(({ what }) => what.includes("Archive"));
    expect(choice!.repair).toEqual(['leave it out of the menu without useCan("write", "desk")']);
  });

  it("a page that is filled in without being a form, and a choice that needs a permission", async () => {
    const Fields = () => {
      const [name, write] = useState("");
      const send = useSend("PATCH", "/api/v1/orders/1");
      const close = useSend("POST", "/api/v1/orders/1/close");
      return (
        <Page title="Order" actions={<Button disabled={name === ""} onClick={() => void send({ name })}>Save</Button>}>
          <Input aria-label="Name" value={name} onChange={(event) => write(event.target.value)} />
          <PageActions overflow={[{ label: "Close", onSelect: () => void close() }]} />
        </Page>
      );
    };
    const found = await press({ "/": Fields }, { api: {
      "PATCH /api/v1/orders/1": guarded(), "POST /api/v1/orders/1/close": guarded("permission:orders.close"),
    } });
    expect(found.red.map(({ what, repair }) => [what.replace(/"[^"]*" and then /, ""), repair])).toEqual([
      ['the button "Save" sends PATCH /api/v1/orders/1, which needs the role editor', [
        AROUND, 'or, if / is only for that, put role: "editor" on its route in module.tsx',
      ]],
      ['the button "Close" sends POST /api/v1/orders/1/close, which needs the permission orders.close', [
        'leave it out of the menu without useCan("write", "desk") && useHasPermission("orders.close")',
      ]],
    ]);
  });

  it("a dialog whose last button is not the one that says yes", async () => {
    const Asks = () => {
      const [open, setOpen] = useState(false);
      return (
        <Nothing>
          <Button onClick={() => setOpen(true)}>Remove</Button>
          {open && <div role="dialog"><Sends label="Yes" /><Button onClick={() => setOpen(false)}>No</Button></div>}
        </Nothing>
      );
    };
    const found = await press({ "/": Asks }, { api: { [SAVES]: guarded() } });
    expect(only(found).what).toBe('the button "Remove" and then "Yes" sends POST /api/v1/orders/, which needs the role editor');
  });

  it("a button, a row and a link that lead to a page this person may not open", async () => {
    const Start = () => {
      const go = useNavigate();
      const to = (address: string) => void go({ to: address as never });
      return (
        <>
          <ListOf actions={<Button onClick={() => to("/orders/new")}>Register</Button>} onRowClick={(id) => to(`/orders/${id}/edit`)} />
          <Link to={"/orders/new" as never}>Elsewhere on the screen</Link>
        </>
      );
    };
    const More = () => <Nothing><Link to={"/admin/users" as never}>People</Link><Link to={"/orders/new" as never}>New order</Link><Link to={"/closed" as never}>Closed</Link></Nothing>;
    const found = await press({
      "/": Start, "/more": More, "/orders/new": [Home, { role: "editor" }], "/orders/:orderId/edit": [Home, { role: "admin" }],
      "/closed": [Home, { permission: "orders.close" as never }],
    }, { adminArea: true });
    expect(found.red.map(({ what, on, repair }) => [what, on, repair])).toEqual([
      ['the button "Register" leads to /orders/new, which needs the role editor', ["/ (View0)"], [AROUND]],
      ['the button "Open details: First" leads to /orders/:orderId/edit, which needs the role admin', ["/ (View0)"], ['put <Authorized action="admin" module="desk"> around it']],
      ['the link "People" leads to /admin/users, which needs the permission terp.users.read', ["/more (View1)"], ['put <Authorized action="read" permission="terp.users.read"> around it']],
      ['the link "New order" leads to /orders/new, which needs the role editor', ["/more (View1)"], [AROUND]],
      ['the link "Closed" leads to /closed, which needs the permission orders.close', ["/more (View1)"], ['put <Authorized action="write" module="desk" permission="orders.close"> around it']],
    ]);
  });
});

describe("what is not red", () => {
  it("what asks for the right first, what is disabled, and a sentence in the place of the button", async () => {
    const Form = () => (
      <Nothing>
        <Authorized action="write" fallback={<p>Only an editor can save.</p>}><Sends /></Authorized>
        <Button disabled>Save it</Button>
        <fieldset disabled><Sends label="In a closed part" /></fieldset>
        <button aria-disabled="true" onClick={() => sent.push("pressed")}>Remove</button>
        <Authorized action="write"><Link to={"/orders/new" as never}>New</Link></Authorized>
      </Nothing>
    );
    const found = await press({ "/": Form, "/orders/new": [Home, { role: "editor" }] }, { api: { [SAVES]: guarded() } });
    expect(found).toMatchObject({ done: true, red: [], notes: [], pressed: 0 });
    expect(sent).not.toContain("pressed");
    expect(sent).not.toContain(SAVES);
  });

  it("a link that is disabled, that downloads or that leads to another host, and a choice that is disabled", async () => {
    const Links = () => {
      const [open, setOpen] = useState(false);
      return (
        <Nothing>
          <Link to={"/closed" as never} aria-disabled="true">Not for you</Link>
          <a href="/closed" download>Get it</a>
          <a href="https://example.com/closed">Elsewhere</a>
          <button onClick={() => setOpen(true)}>More</button>
          {open && <div role="menu"><button role="menuitem" aria-disabled="true" onClick={() => sent.push("chosen")}>Close</button></div>}
        </Nothing>
      );
    };
    const found = await press({ "/": Links, "/closed": [Home, { role: "editor" }] });
    expect(found).toMatchObject({ red: [], notes: [], pressed: 1 });
    expect(sent).not.toContain("chosen");
  });

  it("what a style on the page hides", async () => {
    const Hidden = () => (
      <Nothing>
        <div style={{ display: "none" }}><Sends /><Link to={"/closed" as never}>Closed</Link></div>
        <div style={{ visibility: "hidden" }}><Sends /><Link to={"/closed" as never}>Closed</Link></div>
      </Nothing>
    );
    const found = await press({ "/": Hidden, "/closed": [Home, { role: "editor" }] }, { api: { [SAVES]: guarded() } });
    expect(found).toMatchObject({ red: [], notes: [], pressed: 0 });
  });

  it.each([403, 404, 409, 422, 500])("a write that answers %i for a reason of its own", async (status) => {
    const found = await press({ "/": () => <Nothing><Sends /></Nothing>, "/new": () => <OrderForm /> }, { api: { [SAVES]: refused(status) } });
    expect(found).toMatchObject({ red: [], notes: [], pressed: 2 });
    expect(sent.filter((one) => one === SAVES)).toHaveLength(2);
  });

  it("a read that a press asks for, which this person may not have", async () => {
    const Reads = () => <Nothing><Button onClick={() => void fetch("/api/v1/costs/")}>Costs</Button></Nothing>;
    const found = await press({ "/": Reads }, { api: { "GET /api/v1/costs/": guarded() } });
    expect(found).toMatchObject({ red: [], notes: [], pressed: 1 });
  });

  it("a page that only its address leads to, the menu, a tab, the trail, and what is not shown", async () => {
    const pressed: string[] = [];
    const Tabbed = () => (
      <Page title="Tabbed" breadcrumbs={[{ label: "Closed", to: "/closed" }, { label: "Tabbed" }]}>
        <ModuleNav items={[{ label: "One", to: "/" }, { label: "Two", to: "/closed" }]} />
        <Tabs tabs={[{ value: "a", label: "A", content: "First" }, { value: "b", label: "B", content: <Sends label="In a tab" /> }]} />
        <div hidden><Button onClick={() => pressed.push("hidden")}>Hidden</Button></div>
        <dialog><Button onClick={() => pressed.push("closed")}>Yes</Button></dialog>
      </Page>
    );
    const found = await press({ "/": Tabbed, "/closed": [Home, { role: "editor" }] }, { nav: [{ label: "Closed", to: "/closed" }] });
    expect(found).toMatchObject({ red: [], notes: [] });
    expect(pressed).toEqual([]);
  });

  it("what a screen sends by itself, at once, after a while, again and again, or over a field that is filled in", async () => {
    const Seen = ({ after }: { after: number }) => {
      const send = useSend("POST", `/api/v1/seen/${after}`);
      useEffect(() => {
        const timer = setTimeout(() => void send(), after);
        return () => clearTimeout(timer);
      }, []);
      return null;
    };
    const Beats = () => {
      const send = useSend("POST", "/api/v1/beat");
      useEffect(() => {
        const timer = setInterval(() => void send(), 40);
        return () => clearInterval(timer);
      }, []);
      return <Nothing><Button>Look</Button><Button>Look again</Button></Nothing>;
    };
    const Drafts = () => {
      const save = useSend("POST", "/api/v1/drafts");
      const [text, write] = useState("");
      useEffect(() => {
        if (text !== "") setTimeout(() => void save(), 15);
      }, [text]);
      return <Nothing><Stack as="form"><Input value={text} onChange={(event) => write(event.target.value)} /><Button>Look</Button><Button>Close</Button></Stack></Nothing>;
    };
    const Slow = () => <Nothing><Seen after={0} /><Seen after={30} /><Seen after={90} />{["a", "b", "c", "d", "e"].map((name) => <Button key={name}>{name}</Button>)}</Nothing>;
    const api = Object.fromEntries(["seen/0", "seen/30", "seen/90", "beat", "drafts"].map((name) => [`POST /api/v1/${name}`, guarded()]));
    const found = await press({ "/": Slow, "/beats": Beats, "/drafts": Drafts }, { api });
    expect(found).toMatchObject({ red: [], notes: [] });
    expect(sent).toEqual(expect.arrayContaining(["POST /api/v1/seen/90", "POST /api/v1/beat", "POST /api/v1/drafts"]));
  }, 30_000);

  it("what the next screen sends by itself, where only a button leads to it", async () => {
    const Start = () => {
      const go = useNavigate();
      return <Nothing><Button onClick={() => void go({ to: `/orders/${ROW}` as never })}>Open</Button></Nothing>;
    };
    const Order = () => {
      const send = useSend("POST", `/api/v1/orders/${useRouteParam("orderId" as never) as string}/seen`);
      useEffect(() => void send(), []);
      return <Nothing />;
    };
    const found = await press({ "/": Start, "/orders/:orderId": Order }, {
      api: { [`POST /api/v1/orders/${ROW}/seen`]: guarded() }, given: { unopened: ["/orders/:orderId"] },
    });
    expect(found).toMatchObject({ red: [], notes: [] });
    expect(sent).toContain(`POST /api/v1/orders/${ROW}/seen`);
  });

  it("what a button did once and not again is named", async () => {
    const done: string[] = [];
    const once = (what: string, act: () => void) => () => {
      if (!done.includes(what)) act();
      done.push(what);
    };
    const Once = () => {
      const send = useSend();
      const go = useNavigate();
      return (
        <Nothing>
          <Button onClick={once("save", () => void send())}>Save</Button>
          <Button onClick={once("open", () => void go({ to: "/closed" as never }))}>Open</Button>
        </Nothing>
      );
    };
    const found = await press({ "/": Once, "/closed": [Home, { role: "editor" }] }, { api: { [SAVES]: guarded() } });
    expect(found.red).toEqual([]);
    expect(found.notes).toEqual([
      '/ (View0): "Save" sent POST /api/v1/orders/, which the role viewer may not do, and it did not when it was pressed again: not judged',
      '/ (View0): "Open" led to /closed, which the role viewer may not open, and it did not when it was pressed again: not judged',
    ]);
  });

  it("what a button asks of a browser, or gets wrong", async () => {
    const Asks = () => (
      <Nothing>
        <Button onClick={() => window.print()}>Print</Button>
        <Button onClick={() => void navigator.clipboard.writeText("x")}>Copy</Button>
        <Button onClick={() => window.open("https://example.com")!.focus()}>Open</Button>
        <Button onClick={() => { window.location.href = "https://example.com"; }}>Leave</Button>
        <Button onClick={() => Object.assign(document.createElement("a"), { href: "blob:x", download: "a.csv" }).click()}>Download</Button>
        <Button onClick={() => { throw new Error("It breaks."); }}>Break</Button>
        <Button onClick={() => window.history.back()}>Back</Button>
        <Button onClick={() => window.history.pushState(null, "", "/no-such-page")}>Nowhere</Button>
      </Nothing>
    );
    const heard = vi.fn((event: Event) => event.preventDefault());
    window.addEventListener("error", heard);
    const found = await press({ "/": Asks });
    window.removeEventListener("error", heard);
    expect(found).toMatchObject({ done: true, red: [], notes: [], pressed: 8 });
  });

  it("a page that nobody may open: the first round has said so", async () => {
    const Start = () => <Nothing><Link to={"/old" as never}>Old</Link></Nothing>;
    const found = await press({ "/": Start, "/old": [Home, { role: "chief" }] }, { given: { closed: ["/old"] } });
    expect(found).toMatchObject({ red: [], notes: [] });
  });

  it("a list that is only looked at in another way, and the screens of the framework", async () => {
    const found = await press({ "/": () => <ListOf /> }, { adminArea: true });
    expect(found).toMatchObject({ red: [], notes: [] });
    // The settings of the columns, and nothing that sorts, turns a page or changes the layout.
    expect(found.pressed).toBe(1);
  });
});

describe("a press leaves the next screen as it was", () => {
  it("one that signs out", async () => {
    const Leaves = () => {
      const auth = useAuth();
      return <Nothing><Button onClick={() => void auth.logout()}>Sign out</Button><Sends /></Nothing>;
    };
    const found = await press({ "/": Leaves, "/next": () => <Nothing><Sends label="Next" /></Nothing> }, { api: { [SAVES]: guarded() } });
    expect(said(found)).toEqual([
      'the button "Save" sends POST /api/v1/orders/, which needs the role editor',
      'the button "Next" sends POST /api/v1/orders/, which needs the role editor',
    ]);
    expect(sent.filter((one) => one.includes("logout"))).toEqual([]);
  });

  it("one after which the app does not know who it is ends the round, and is named", async () => {
    const found = await press(
      { "/": () => <Nothing><Sends label="Unlock" path="/api/v1/unlock" /></Nothing>, "/next": () => <Nothing><Sends /></Nothing> },
      { api: { "POST /api/v1/unlock": refused(401), [SAVES]: guarded() } },
    );
    expect(found).toMatchObject({ done: true, red: [], pressed: 1 });
    expect(found.notes).toEqual(['no other button was pressed: after "Unlock" on / (View0) the app does not know its person any more']);
  });

  it("one that removes what the page shows is named, and the next page is tried", async () => {
    let isThere = true;
    const Order = () => {
      const [, again] = useState(0);
      if (!isThere) return <Page title="Order"><ErrorState title="It is gone" /></Page>;
      return <Nothing><Button onClick={() => { isThere = false; again(1); }}>Remove</Button><Sends label="Late" /></Nothing>;
    };
    const found = await press({ "/": Order, "/next": () => <Nothing><Sends /></Nothing> }, { api: { [SAVES]: guarded() } });
    expect(said(found)).toEqual(['the button "Save" sends POST /api/v1/orders/, which needs the role editor']);
    expect(found.notes).toEqual(['/ (View0): its other buttons were not pressed: it did not open again after "Remove"']);
  });

  it("one after which this person may not open the page any more is named", async () => {
    let permissions = ["desk.work"];
    const GivesUp = () => {
      const { refresh } = useAuth();
      return <Nothing><Button onClick={() => { permissions = []; void refresh(); }}>Give it up</Button><Sends /></Nothing>;
    };
    const found = await press({ "/": [GivesUp, { permission: "desk.work" as never }] }, {
      api: { "GET /api/v1/me/": () => Response.json({ ...VIEWER, permissions }), [SAVES]: guarded() },
    });
    expect(found).toMatchObject({ red: [], notes: ['/ (View0): its other buttons were not pressed: it did not open again after "Give it up"'] });
  });

  it("one that puts its own button away for good does not hide the next one", async () => {
    let isNew = true;
    const Tip = () => {
      const [, again] = useState(0);
      return <Nothing>{isNew && <Button onClick={() => { isNew = false; again(1); }}>Hide this tip</Button>}<Sends /></Nothing>;
    };
    const found = await press({ "/": Tip }, { api: { [SAVES]: guarded() } });
    expect(said(found)).toEqual(['the button "Save" sends POST /api/v1/orders/, which needs the role editor']);
  });

  it("one that opens a panel in the page, and one that never comes to rest", async () => {
    const Panel = () => {
      const [open, setOpen] = useState(false);
      const [turn, next] = useState(0);
      useEffect(() => {
        if (turn === 0) return undefined;
        const timer = setTimeout(() => next(turn + 1), 0);
        return () => clearTimeout(timer);
      }, [turn]);
      return <Nothing><Button onClick={() => setOpen(!open)}>More</Button>{open && <Sends label="Inside" />}<Button onClick={() => next(1)}>Move</Button><Sends />{turn}</Nothing>;
    };
    const never = () => new Promise<Response>(() => {});
    const Waits = () => <Nothing><Sends label="Wait" path="/api/v1/wait" /><Sends label="After" /></Nothing>;
    const found = await press({ "/": Panel, "/waits": Waits }, { api: { [SAVES]: guarded(), "POST /api/v1/wait": never } });
    expect(said(found)).toEqual([
      'the button "Save" sends POST /api/v1/orders/, which needs the role editor',
      'the button "After" sends POST /api/v1/orders/, which needs the role editor',
    ]);
  }, 30_000);
});

describe("where the round ends early, it says so", () => {
  it("after forty buttons of one page", async () => {
    const Many = () => <Nothing>{Array.from({ length: 45 }, (_, number) => <Button key={number}>{number}</Button>)}</Nothing>;
    const found = await press({ "/": Many });
    expect(found).toMatchObject({ red: [], pressed: 40, notes: ["/ (View0): 40 of its buttons were pressed, and it has more"] });
  });

  const Stuck = () => <Page title="Stuck"><div aria-busy="true" /></Page>;
  const Saves = () => <Nothing><Sends /></Nothing>;
  const Refused = () => <Nothing><ErrorState title="You may not see this" /></Nothing>;

  it("when the time is over before every screen was opened", async () => {
    const late = await press({ "/": Saves, "/a": Saves }, { given: { limit: 0 } });
    expect(late).toMatchObject({ done: true, red: [], pressed: 0, notes: ["not every button on 2 screen(s) was pressed: the time was over"] });
  });

  it("when the time is over in the middle of the last page, before the links are followed", async () => {
    const now = performance.now.bind(performance);
    let late = 0;
    const clock = vi.spyOn(performance, "now").mockImplementation(() => now() + late);
    const Slow = () => <Nothing><Button onClick={() => { late = 200_000; }}>Wait</Button><Sends /><Link to={"/closed" as never}>Closed</Link><Link to={"/more" as never}>More</Link></Nothing>;
    const found = await press({ "/more": Home, "/": Slow, "/closed": [Home, { role: "editor" }] }).finally(() => clock.mockRestore());
    expect(found).toMatchObject({ done: true, red: [], pressed: 1 });
    expect(found.notes).toEqual([
      "not every button on 2 screen(s) was pressed: the time was over",
      "1 link(s) to a page that asks for a role or a permission were not followed: the time was over",
    ]);
  });

  it("when screens do not come to rest, with the screens that were not tried after them", async () => {
    const screens = Object.fromEntries(["a", "b", "c", "d", "e"].map((name) => [`/${name}`, Stuck]));
    const found = await press({ "/": Saves, ...screens, "/f": Saves, "/g": Saves }, { given: { patience: 30 } });
    expect(found).toMatchObject({ done: true, red: [], pressed: 0 });
    expect(found.notes).toEqual([
      "5 screen(s) did not open for the role viewer, so no button on them was pressed: /a (View1); /b (View2); /c (View3); and 2 more",
      "not every button on 3 screen(s) was pressed: 5 screens did not come to rest",
    ]);
  }, 30_000);

  it("with the reason that holds, where one screen did not come to rest and the time was over", async () => {
    const found = await press({ "/": Stuck, "/a": Saves }, { given: { patience: 30, limit: 0 } });
    expect(found.notes).toEqual([
      "1 screen(s) did not open for the role viewer, so no button on them was pressed: / (View0)",
      "not every button on 1 screen(s) was pressed: the time was over",
    ]);
  });

  it("for a screen that does not open for this person, and not where that is no news", async () => {
    const Sees = () => {
      const go = useNavigate();
      useEffect(() => void go({ to: "/" as never }), []);
      return <Nothing />;
    };
    const found = await press({
      "/": Home, "/costs": Refused, "/orders/:orderId": Home, "/closed": [Home, { role: "editor" }], "/leads": Sees, "/broken": Refused,
    }, { given: { unopened: ["/broken"] } });
    expect(found).toMatchObject({
      red: [], notes: ["2 screen(s) did not open for the role viewer, so no button on them was pressed: /costs (View1); /orders/:orderId (View2)"],
    });
  });

  it("not for a route that no example row fits, and the view for its old addresses is pressed too", async () => {
    const Links = () => <Page title="Links"><Link to={"/orders/3" as never}>Old</Link></Page>;
    const Order = () => <Page title="Order">{useRouteParam("id" as never) as string}</Page>;
    const Older = () => <Nothing><Sends /></Nothing>;
    const found = await press({ "/": Links, "/orders/:id": [Order, { params: { id: "uuid" }, invalidParamsView: "View2" }], "/older": Older }, {
      api: { [SAVES]: guarded() }, given: { rows: [["/api/v1/numbers/", "3"]], unopened: ["/orders/:id"] },
    });
    expect(only(found).on).toEqual(["/older (View2)", "/orders/:id (View1)"]);
    expect(found).toMatchObject({ notes: [], own: 3, ownOpened: 2 });
  });

  it("for an app of which no page opens for this person", async () => {
    const found = await press({ "/": [Home, { role: "editor" }], "/a": [Saves, { role: "editor" }] }, { api: { [SAVES]: guarded() } });
    expect(found).toMatchObject({
      done: true, red: [], pressed: 0,
      notes: ["2 screen(s) did not open for the role viewer, so no button on them was pressed: / (View0); /a (View1)"],
    });
  });

  it("for a page that opened once and not again", async () => {
    let opened = 0;
    const Once = () => {
      useEffect(() => { opened += 1; }, []);
      return opened > 0 ? <Refused /> : <Nothing><Sends /></Nothing>;
    };
    const found = await press({ "/": Home, "/once": Once }, { api: { [SAVES]: guarded() } });
    expect(found).toMatchObject({ red: [], notes: ["/once (View1): its buttons were not pressed: it did not open again"] });
  });

  it("for an app that does not open for this person", async () => {
    const start = async () => createRoot(document.getElementById("root")!).render(<p>Hello</p>);
    expect(await press({}, { start })).toMatchObject({ done: true, red: [], pressed: 0, notes: ["no button was pressed: the app did not open for the role viewer"] });
    expect(await press({ "/": Home }, { api: { "GET /api/v1/me/": refused(401) } })).toMatchObject({ red: [], pressed: 0 });
  }, 30_000);
});
