// @vitest-environment jsdom
/** What the browser tab says of each page, and where the keyboard and a screen reader are after a page is opened. */
import { RouterProvider, createMemoryHistory } from "@tanstack/react-router";
import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { useEffect, useState, type ComponentType, type ReactNode } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { ModuleManifest } from "@terpjs/contract";

import { NARROW_VIEWPORT } from "./breakpoints";
import { DetailPage } from "./DetailPage";
import { ErrorState } from "./ErrorState";
import { LOCALE_EN, LOCALE_NL, LocaleProvider } from "./locale";
import { Page } from "./Page";
import { RequireAuth } from "./RequireAuth";
import { buildAppRouter, useDeclaredParam, useTerpNavigate, type BuildAppRouterOptions } from "./router";
import { TerpProvider } from "./TerpProvider";
import { Input } from "./ui/Input";
import { ApiError } from "./unwrap";

/** The names that have arrived. A test lets one arrive when it wants to. */
let names: Record<string, string>;
let tell: () => void;
const arrive = (id: string, name: string) => act(async () => { names[id] = name; tell(); });

function useName(id: string): string | null {
  const [, again] = useState(0);
  tell = () => again((count) => count + 1);
  return names[id] ?? null;
}

/** An order that the server cannot give, until `isReadable`. The parent of the lines is known only with it. */
let isReadable: boolean;
function useUnread() {
  const [, again] = useState(0);
  return {
    name: isReadable ? "Order 9" : null,
    error: isReadable ? undefined : new ApiError("English detail", { code: "not_found", status: 404 }),
    again: <button onClick={() => again((count) => count + 1)}>Try again</button>,
  };
}
const orders = { label: "Orders", to: "/orders" };

/** A page that reads its record again after a change, and shows only that it does so in the meantime. */
function Stock() {
  const name = useName("stock");
  return <Page title="Stock" isLoading={name === null}><button onClick={() => { delete names.stock; tell(); }}>Count again</button></Page>;
}

function Go({ to, search, children }: { to: string; search?: Record<string, string>; children: string }) {
  const navigate = useTerpNavigate();
  return <button onClick={() => void navigate({ to, search })}>{children}</button>;
}

/** An app sends a person on from its first address. */
function Start() {
  const navigate = useTerpNavigate();
  useEffect(() => void navigate({ to: "/orders", replace: true }), [navigate]);
  return null;
}

function Order() {
  const id = useDeclaredParam("id");
  return (
    <DetailPage title={useName(id)} parents={[{ label: "Orders", to: "/orders" }]} sequence={{ label: "Orders", next: { label: "Order 2", to: "/orders/2" } }}>
      facts
    </DetailPage>
  );
}

/** Its frame while it waits is not the frame that it has with its data. */
function Report() {
  const name = useName("report");
  return name === null ? <Page title="Report" isLoading>{null}</Page> : <DetailPage title={name} parents={[]}>figures</DetailPage>;
}

/** The project that a task belongs to is known only with the task. */
function Task() {
  const name = useName("task");
  return <DetailPage title={name} parents={name === null ? [orders] : [orders, { label: "Parts", to: "/parts" }]}>facts</DetailPage>;
}

const views: Record<string, ComponentType> = {
  Start,
  Orders: () => (
    <Page title={{ id: "orders.title", message: "Orders" }}>
      <Go to="/orders/1">Open order 1</Go>
      <Go to="/orders" search={{ status: "open" }}>Only open orders</Go>
    </Page>
  ),
  Order,
  Report,
  Stock,
  Task,
  Gone: () => {
    const { name, error, again } = useUnread();
    return <DetailPage title={name} parents={[orders]} error={error} errorState={error && <ErrorState error={error} action={again} />}>facts</DetailPage>;
  },
  Lines: () => {
    const { name, error } = useUnread();
    return <DetailPage title={name} parents={[orders, { label: name, to: "/gone" }]} error={error}>lines</DetailPage>;
  },
  Slow: () => useName("slow") === null ? <p>one moment</p> : <Page title="Slow">rows</Page>,
  Find: () => <Page title="Find"><Input autoFocus aria-label="Order number" /></Page>,
  Parts: () => <Page title="Parts"><Page title="One part">inside</Page></Page>,
  Broken: () => { throw new Error("no such field"); },
  Bare: () => <p>bare text</p>,
  Own: () => {
    useEffect(() => { document.title = "3 new messages"; }, []);
    return <Page title="Own">messages</Page>;
  },
};
const manifest: ModuleManifest = {
  name: "desk",
  routes: [
    { path: "/", view: "Start" }, { path: "/orders", view: "Orders", search: ["status"] }, { path: "/orders/:id", view: "Order", params: { id: "integer" } },
    { path: "/report", view: "Report" }, { path: "/stock", view: "Stock" }, { path: "/task", view: "Task" }, { path: "/slow", view: "Slow" }, { path: "/find", view: "Find" }, { path: "/parts", view: "Parts" },
    { path: "/broken", view: "Broken" }, { path: "/bare", view: "Bare" }, { path: "/own", view: "Own" },
    { path: "/gone", view: "Gone" }, { path: "/lines", view: "Lines" }, { path: "/closed", view: "Orders", role: "admin" },
  ],
  // No route has the address of the last one.
  nav: ["Orders", "Report", "Task", "Slow", "Find", "Parts", "Broken", "Bare", "Own", "Gone", "Lines", "Closed", "Nowhere"].map((label) => ({ label, to: `/${label.toLowerCase()}` })),
};

type Own = { defaultNotFoundComponent?: () => ReactNode };

function open(path: string, { locale = "en", own, ...options }: Partial<BuildAppRouterOptions> & { locale?: string; own?: Own } = {}) {
  const router = buildAppRouter([manifest], {
    title: { id: "app.title", message: "Desk" }, views, history: createMemoryHistory({ initialEntries: [path] }), ...options,
  });
  if (own) router.update({ ...router.options, ...own });
  const nl = { ...LOCALE_NL, messages: { "app.title": "Balie", "orders.title": "Bestellingen" } };
  render(
    <LocaleProvider locales={{ en: LOCALE_EN, nl }} defaultLocale={locale}>
      <TerpProvider baseUrl="https://api.test">
        <RequireAuth fallback={<p>please sign in</p>}><RouterProvider router={router} /></RequireAuth>
      </TerpProvider>
    </LocaleProvider>,
  );
}

const heading = (name: string) => screen.findByRole("heading", { level: 1, name });
/** Choose something as a browser does it: what is pressed has the focus first. */
const press = (role: string, name: string | RegExp) => {
  const target = screen.getByRole(role, { name });
  target.focus();
  fireEvent.click(target);
};

beforeEach(() => {
  names = { "2": "Order 2" };
  isReadable = false;
  document.title = "Desk (starting)";
  vi.spyOn(console, "error").mockImplementation(() => undefined);
  vi.spyOn(console, "warn").mockImplementation(() => undefined);
  vi.stubEnv("DEV", false);
  vi.stubGlobal("fetch", vi.fn<typeof fetch>(async (input) =>
    Response.json((input as Request).url.includes("/auth/")
      ? { access_token: "t", token_type: "bearer" }
      : { id: "1", email: "editor@example.com", role_rank: 20, role_name: "editor", permissions: [] })));
});

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
  vi.unstubAllEnvs();
  vi.unstubAllGlobals();
});

describe("the title of the tab", () => {
  it("names the page and the app, in the language of the app", async () => {
    open("/orders", { locale: "nl" });
    await heading("Bestellingen");
    expect(document.title).toBe("Bestellingen · Balie");
  });

  it("gets the name of a record when that is there, and knows it the next time", async () => {
    open("/orders/1");
    await heading("Loading...");
    expect(document.title).toBe("Desk");
    await arrive("1", "Order one");
    expect(document.title).toBe("Order one · Desk");
    press("link", "Parts");
    // A page inside a page does not name the tab.
    await heading("One part");
    expect(document.title).toBe("Parts · Desk");
    names = {};
    press("link", "Orders");
    await heading("Orders");
    press("button", "Open order 1");
    await heading("Order one");
    expect(document.title).toBe("Order one · Desk");
  });

  it("does not keep the name of the page before on a screen that has none", async () => {
    open("/orders");
    await heading("Orders");
    expect(document.title).toBe("Orders · Desk");
    press("link", "Bare");
    await screen.findByText("bare text");
    expect(document.title).toBe("Desk");
  });

  it("is the one that a screen sets itself, until the person leaves it", async () => {
    open("/orders");
    await heading("Orders");
    press("link", "Own");
    await heading("Own");
    expect(document.title).toBe("3 new messages");
    press("link", "Orders");
    await heading("Orders");
    expect(document.title).toBe("Orders · Desk");
  });

  it("is the name of the app again after signing out", async () => {
    names["1"] = "Order one";
    open("/orders/1");
    await heading("Order one");
    expect(document.title).toBe("Order one · Desk");
    press("button", /editor@example\.com/);
    press("menuitem", "Sign out");
    await screen.findByText("please sign in");
    expect(document.title).toBe("Desk");
  });

  it("says that something went wrong, on a screen that failed and without the menu", async () => {
    open("/broken");
    await screen.findByRole("alert");
    expect(document.title).toBe("Something went wrong · Desk");
    cleanup();
    document.title = "Desk (starting)";
    open("/orders", { headerActions: <views.Broken /> });
    await screen.findByRole("alert");
    expect(screen.queryByRole("navigation", { name: "Primary" })).not.toBeInTheDocument();
    expect(document.title).toBe("Something went wrong · Desk");
  });

  it("does not stand in the way of the page for a failure when it has no translation itself", async () => {
    open("/orders", { locale: "nl", title: { id: "app.unknown", message: "Desk" } });
    expect(await screen.findByRole("button", { name: "Pagina vernieuwen" })).toBeInTheDocument();
    expect(document.title).toBe("Er is iets misgegaan · Desk");
  });
});

describe("an address that no route has", () => {
  it("shows a page in the language of the app, with the menu, a title and the focus", async () => {
    open("/orders", { locale: "nl" });
    await heading("Bestellingen");
    press("link", "Nowhere");
    await waitFor(async () => expect(await heading("Er is iets misgegaan")).toHaveFocus());
    expect(screen.getByRole("alert")).toHaveTextContent("Dit item kon niet worden gevonden.");
    expect(document.title).toBe("Er is iets misgegaan · Balie");
    press("link", "Orders");
    await waitFor(async () => expect(await heading("Bestellingen")).toHaveFocus());
  });

  it("shows the app's own page when the router was given one", async () => {
    open("/orders", { own: { defaultNotFoundComponent: () => <Page title="No such page">ask the desk</Page> } });
    await heading("Orders");
    press("link", "Nowhere");
    await waitFor(async () => expect(await heading("No such page")).toHaveFocus());
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    expect(document.title).toBe("No such page · Desk");
    press("link", "Orders");
    await waitFor(async () => expect(await heading("Orders")).toHaveFocus());
  });
});

describe("a page that somebody may not open", () => {
  it("is a page, with the menu, a title and the focus", async () => {
    open("/orders", { locale: "nl" });
    await heading("Bestellingen");
    press("link", "Closed");
    await waitFor(async () => expect(await heading("Er is iets misgegaan")).toHaveFocus());
    // Not a word about what is there.
    expect(screen.getByRole("main")).toHaveTextContent(/^Er is iets misgegaanJe hebt geen toegang tot deze pagina\.$/);
    expect(document.title).toBe("Er is iets misgegaan · Balie");
    press("link", "Orders");
    await waitFor(async () => expect(await heading("Bestellingen")).toHaveFocus());
  });

  it("is the app's own when it has one", async () => {
    open("/closed", { unauthorized: () => <p>ask the desk</p> });
    expect(await screen.findByText("ask the desk")).toBeInTheDocument();
    expect(screen.queryByRole("heading", { level: 1 })).not.toBeInTheDocument();
  });
});

describe("a record that could not be read", () => {
  const busy = () => screen.getByRole("main").querySelector('[aria-busy="true"]');

  it("has a heading that says so, and nothing that is still busy", async () => {
    open("/orders", { locale: "nl" });
    await heading("Bestellingen");
    press("link", "Gone");
    await waitFor(async () => expect(await heading("Er is iets misgegaan")).toHaveFocus());
    expect(screen.getByRole("alert")).toHaveTextContent("Dit item kon niet worden gevonden.");
    expect(screen.getByRole("main")).not.toHaveTextContent(LOCALE_NL.strings!.loading as string);
    expect(busy()).toBeNull();
    expect(document.title).toBe("Er is iets misgegaan · Balie");
  });

  it("gets its name when it is read after all, and keeps that when it is not read again", async () => {
    open("/gone");
    await heading("Something went wrong");
    isReadable = true;
    press("button", "Try again");
    await heading("Order 9");
    expect(document.title).toBe("Order 9 · Desk");
    fireEvent.click(screen.getAllByRole("link", { name: "Orders" })[0]!);
    await heading("Orders");
    isReadable = false;
    press("link", "Gone");
    await heading("Order 9");
    expect(screen.getByRole("alert")).toHaveTextContent("This item could not be found.");
    expect(document.title).toBe("Order 9 · Desk");
  });

  it("leaves a parent out of the trail whose name came with it", async () => {
    open("/lines");
    await heading("Something went wrong");
    const trail = within(screen.getByRole("navigation", { name: "Breadcrumb" }));
    expect(trail.getAllByRole("listitem").map((crumb) => crumb.textContent)).toEqual(["Orders", "Something went wrong"]);
  });
});

describe("the focus after another page is opened", () => {
  it("is on the heading of the new page, from the menu and from a button that is gone", async () => {
    open("/orders");
    await heading("Orders");
    press("link", "Parts");
    await waitFor(async () => expect(await heading("Parts")).toHaveFocus());
    press("link", "Orders");
    await waitFor(async () => expect(await heading("Orders")).toHaveFocus());
    press("button", "Open order 1");
    await waitFor(async () => expect(await heading("Loading...")).toHaveFocus());
    // The name is read out when it comes: the focus is already there, so nothing else would say it.
    expect(screen.getByRole("heading", { level: 1 })).toHaveAttribute("aria-live", "polite");
    await arrive("1", "Order one");
    expect(await heading("Order one")).toHaveFocus();
  });

  it("does not move for the first page, also when the app sends the person on to it", async () => {
    open("/");
    await heading("Orders");
    expect(document.body).toHaveFocus();
    press("button", "Only open orders");
    await act(async () => undefined);
    expect(screen.getByRole("button", { name: "Only open orders" })).toHaveFocus();
  });

  it("does not move when the data of a page comes", async () => {
    open("/report");
    await heading("Report");
    const next = screen.getByRole("link", { name: "Find" });
    next.focus();
    await arrive("report", "Report of May");
    await heading("Report of May");
    expect(next).toHaveFocus();
  });

  it("stays on what the person uses inside the page, and in a field that takes it", async () => {
    names["1"] = "Order one";
    open("/orders/1");
    await heading("Order one");
    press("link", "Next: Order 2");
    await heading("Order 2");
    expect(screen.getByRole("link", { name: "Next: Order 2" })).toHaveFocus();
    press("link", "Find");
    await heading("Find");
    expect(screen.getByRole("textbox", { name: "Order number" })).toHaveFocus();
  });

  it("stays in a field of the header, where a person may still be typing", async () => {
    function Search() {
      const navigate = useTerpNavigate();
      return <Input aria-label="Search" onChange={() => void navigate({ to: "/report" })} />;
    }
    open("/orders", { headerActions: <Search /> });
    await heading("Orders");
    const field = screen.getByRole("textbox", { name: "Search" });
    field.focus();
    fireEvent.change(field, { target: { value: "a" } });
    await heading("Report");
    expect(field).toHaveFocus();
  });

  it("moves when the page itself has it, as after a click beside the buttons", async () => {
    open("/orders");
    await heading("Orders");
    screen.getByRole("main").focus();
    fireEvent.click(screen.getByRole("button", { name: "Open order 1" }));
    await waitFor(async () => expect(await heading("Loading...")).toHaveFocus());
  });

  it("goes along when the page gets another frame with its data", async () => {
    open("/orders");
    await heading("Orders");
    press("link", "Report");
    await waitFor(async () => expect(await heading("Report")).toHaveFocus());
    await arrive("report", "Report of May");
    expect(await heading("Report of May")).toHaveFocus();
  });

  it("goes along when the trail above the page gets longer with its data", async () => {
    open("/orders");
    await heading("Orders");
    press("link", "Task");
    await waitFor(async () => expect(await heading("Loading...")).toHaveFocus());
    await arrive("task", "Task 7");
    expect(await heading("Task 7")).toHaveFocus();
  });

  it("goes to the heading when the page read its data again and what was pressed went away with it", async () => {
    open("/stock");
    await heading("Stock");
    await arrive("stock", "120");
    // Not after the first load: nobody has done anything here.
    expect(document.body).toHaveFocus();
    await act(async () => press("button", "Count again"));
    expect(document.body).toHaveFocus();
    await arrive("stock", "119");
    expect(await heading("Stock")).toHaveFocus();
  });

  it("stays where a person went while the page read its data again", async () => {
    names.stock = "120";
    open("/stock");
    await heading("Stock");
    await act(async () => press("button", "Count again"));
    const next = screen.getByRole("link", { name: "Find" });
    next.focus();
    await arrive("stock", "119");
    await screen.findByRole("button", { name: "Count again" });
    expect(next).toHaveFocus();
  });

  it("stays in a menu that a person opened while the page was still to come", async () => {
    open("/orders");
    await heading("Orders");
    press("link", "Slow");
    await screen.findByText("one moment");
    press("button", /editor@example\.com/);
    const settings = await screen.findByRole("menuitem", { name: "Settings" });
    await waitFor(() => expect(settings).toHaveFocus());
    await arrive("slow", "Slow");
    await heading("Slow");
    expect(settings).toHaveFocus();
    fireEvent.click(settings);
    await waitFor(async () => expect(await heading("Profile")).toHaveFocus());
  });

  it("stays in a dialog", async () => {
    open("/orders", { headerActions: <div role="dialog" aria-label="Help"><Go to="/parts">Show me the parts</Go></div> });
    await heading("Orders");
    press("button", "Show me the parts");
    await heading("Parts");
    expect(screen.getByRole("button", { name: "Show me the parts" })).toHaveFocus();
  });

  it("goes from the menu of a phone to the page, and to the button of the menu when no page was chosen", async () => {
    vi.stubGlobal("matchMedia", (query: string) => ({ matches: query === NARROW_VIEWPORT, addEventListener: vi.fn(), removeEventListener: vi.fn() }));
    open("/orders");
    await heading("Orders");
    press("button", "Open navigation");
    const choose = (name: string) => {
      const link = within(screen.getByRole("dialog")).getByRole("link", { name });
      link.focus();
      fireEvent.click(link);
    };
    choose("Parts");
    // At once, so that a question about work that is not saved gives the focus back to the button.
    expect(screen.getByRole("button", { name: "Open navigation" })).toHaveFocus();
    await heading("Parts");
    // Longer than the menu takes to close: nothing may take the focus back from the heading.
    await act(async () => { await new Promise((turn) => setTimeout(turn, 0)); });
    expect(await heading("Parts")).toHaveFocus();
    press("button", "Open navigation");
    fireEvent.keyDown(screen.getByRole("dialog"), { key: "Escape" });
    await waitFor(() => expect(screen.getByRole("button", { name: "Open navigation" })).toHaveFocus());
  });
});
