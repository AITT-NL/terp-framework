// @vitest-environment jsdom
/** What a person sees when a screen of the app fails, and how they go on from there. */
import { RouterProvider, createMemoryHistory, notFound } from "@tanstack/react-router";
import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { lazy, useEffect, useState, type ComponentType } from "react";
import { afterEach, beforeEach, describe, expect, it, vi, type MockInstance } from "vitest";
import type { ModuleManifest } from "@terpjs/contract";

import { LOCALE_EN, LOCALE_NL, LocaleProvider } from "./locale";
import { LoadingState } from "./LoadingState";
import { Page } from "./Page";
import { buildAppRouter, type BuildAppRouterOptions } from "./router";
import { RequireAuth } from "./RequireAuth";
import { TerpProvider } from "./TerpProvider";

const SECRET = "Cannot read properties of undefined (reading 'iban')";
let isBroken: boolean;
let logged: MockInstance<typeof console.error>;

/** Each time that React draws the screen that can fail. */
const drawn = vi.fn();

function Orders() {
  drawn();
  if (isBroken) throw new TypeError(SECRET);
  return <Page title="Orders">all orders</Page>;
}

const views: Record<string, ComponentType> = {
  Home: () => <Page title="Home">welcome</Page>,
  Orders,
  // What is left of a part after a deploy: the address that the open page knows gives nothing any more.
  Chart: lazy(() => Promise.reject(new TypeError("Failed to fetch dynamically imported module: /assets/chart-1a2b.js"))),
  Gone: () => {
    throw notFound();
  },
  // Neither has a page component around what it shows first. The second gets one when its data is there.
  Bare: () => <p>bare text</p>,
  Slow: () => {
    const [isHere, arrive] = useState(false);
    useEffect(() => {
      const timer = setTimeout(() => arrive(true), 3_000);
      return () => clearTimeout(timer);
    }, []);
    return isHere ? <Page title="Slow">all rows</Page> : <LoadingState />;
  },
};

const paths: Record<string, string> = { Home: "/", Orders: "/orders", Chart: "/chart", Gone: "/gone", Bare: "/bare", Slow: "/slow" };
const manifest: ModuleManifest = {
  name: "desk",
  routes: [...Object.entries(paths).map(([view, path]) => ({ path, view })), { path: "/closed", view: "Home", role: "admin" }],
  nav: Object.entries(paths).map(([label, to]) => ({ label, to })),
};

type AppRouter = ReturnType<typeof buildAppRouter>;
type Opening = Partial<BuildAppRouterOptions> & { locale?: string; own?: Partial<AppRouter["options"]> };

/** `own` is what an app sets on the router that it got, with `router.update`. */
function open(path: string, { locale = "en", own, ...options }: Opening = {}) {
  const router = buildAppRouter([manifest], {
    title: "Desk", views, history: createMemoryHistory({ initialEntries: [path] }), ...options,
  });
  if (own) router.update({ ...router.options, ...own });
  render(
    <LocaleProvider locales={{ en: LOCALE_EN, nl: LOCALE_NL }} defaultLocale={locale}>
      <TerpProvider baseUrl="https://api.test">
        <RequireAuth fallback={null}><RouterProvider router={router} /></RequireAuth>
      </TerpProvider>
    </LocaleProvider>,
  );
}

const menu = () => within(screen.getByRole("navigation", { name: "Primary" }));
const choose = (name: string) => fireEvent.click(menu().getByRole("link", { name }));
const inConsole = () => logged.mock.calls.flat().map((said) => (said instanceof Error ? said.message : String(said))).join("\n");

beforeEach(() => {
  isBroken = true;
  drawn.mockReset();
  logged = vi.spyOn(console, "error").mockImplementation(() => undefined);
  vi.spyOn(console, "warn").mockImplementation(() => undefined);
  vi.stubEnv("DEV", false);
  vi.stubGlobal("fetch", vi.fn<typeof fetch>(async (input) =>
    Response.json((input as Request).url.includes("/auth/")
      ? { access_token: "t", token_type: "bearer" }
      : { id: "1", email: "editor@example.com", role_rank: 20, role_name: "editor", permissions: [] })));
});

afterEach(() => {
  cleanup();
  vi.useRealTimers();
  vi.restoreAllMocks();
  vi.unstubAllEnvs();
  vi.unstubAllGlobals();
});

describe("a screen that fails", () => {
  it("is replaced by a page that says so, and the menu stays", async () => {
    open("/orders");
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("This page could not be shown.");
    expect(alert).toHaveTextContent("Reload the page to try again. If this keeps happening, ask an administrator for help.");
    expect(screen.getAllByRole("heading", { level: 1 })).toHaveLength(1);
    expect(menu().getByRole("link", { name: "Orders" })).toHaveAttribute("aria-current", "page");
    // The words of the error are for who builds the app. They stay in the console.
    expect(document.body).not.toHaveTextContent(SECRET);
    expect(inConsole()).toContain(SECRET);
  });

  it("shows the error's own text in development", async () => {
    vi.stubEnv("DEV", true);
    open("/orders");
    expect(await screen.findByRole("alert")).toHaveTextContent("This page could not be shown.");
    expect(screen.getByRole("main")).toHaveTextContent(SECRET);
    expect(menu().getByRole("link", { name: "Home" })).toBeInTheDocument();
  });

  it("says it in Dutch", async () => {
    open("/orders", { locale: "nl" });
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("Deze pagina kon niet worden getoond.");
    expect(alert).toHaveTextContent("Vernieuw de pagina om het opnieuw te proberen. Blijft dit gebeuren, vraag dan een beheerder om hulp.");
    expect(within(alert).getByRole("button", { name: "Pagina vernieuwen" })).toBeInTheDocument();
  });

  it("offers to load the page again, also when a part of it no longer exists", async () => {
    const reload = vi.fn();
    vi.stubGlobal("location", { ...window.location, reload });
    open("/chart");
    fireEvent.click(await screen.findByRole("button", { name: "Reload the page" }));
    expect(reload).toHaveBeenCalledOnce();
    expect(menu().getByRole("link", { name: "Home" })).toBeInTheDocument();
  });

  it("lets the person go on to another screen, and tries again when it is chosen again", async () => {
    open("/orders");
    await screen.findByRole("alert");
    choose("Home");
    expect(await screen.findByText("welcome")).toBeInTheDocument();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    choose("Orders");
    await screen.findByRole("alert");
    drawn.mockClear();
    choose("Orders");
    await waitFor(() => expect(drawn).toHaveBeenCalled());
    expect(screen.getByRole("alert")).toBeInTheDocument();
    isBroken = false;
    choose("Orders");
    expect(await screen.findByText("all orders")).toBeInTheDocument();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("keeps the menu when the screen says that there is no such thing", async () => {
    open("/gone");
    expect(await screen.findByRole("alert")).toHaveTextContent("This item could not be found.");
    choose("Home");
    expect(await screen.findByText("welcome")).toBeInTheDocument();
  });

  it("is replaced by the app's own page when the router was given one, and the app hears of the error", async () => {
    const heard = vi.fn();
    const own = { defaultErrorComponent: () => <Page title="Our own page">call the desk</Page>, defaultOnCatch: heard };
    open("/orders", { own });
    expect(await screen.findByText("call the desk")).toBeInTheDocument();
    expect(heard).toHaveBeenCalledOnce();
    expect(heard.mock.calls[0]![0]).toMatchObject({ message: SECRET });
    // Nothing failed on a screen that says there is no such thing.
    choose("Gone");
    expect(await screen.findByRole("alert")).toHaveTextContent("This item could not be found.");
    expect(heard).toHaveBeenCalledOnce();
  });

  it("keeps the menu when the app's own page for who has no access fails", async () => {
    open("/closed", { unauthorized: Orders });
    expect(await screen.findByRole("alert")).toHaveTextContent("This page could not be shown.");
    expect(menu().getByRole("link", { name: "Home" })).toBeInTheDocument();
  });

  it("says so without a menu when the menu itself is what fails, once", async () => {
    function Bell(): never {
      drawn();
      throw new TypeError(SECRET);
    }
    open("/", { headerActions: <Bell /> });
    expect(await screen.findByRole("alert")).toHaveTextContent("This page could not be shown.");
    expect(within(screen.getByRole("main")).getByRole("heading", { level: 1 })).toHaveTextContent("Something went wrong.");
    expect(screen.getByRole("button", { name: "Reload the page" })).toBeInTheDocument();
    expect(document.body).not.toHaveTextContent(SECRET);
    const times = drawn.mock.calls.length;
    await act(async () => {
      await new Promise((turn) => setTimeout(turn, 0));
    });
    expect(drawn).toHaveBeenCalledTimes(times);
  });

  it("is the app's own page too when the menu itself is what fails", async () => {
    const heard = vi.fn();
    open("/", { headerActions: <Orders />, own: { defaultErrorComponent: () => <p>call the desk</p>, defaultOnCatch: heard } });
    await waitFor(() => expect(heard).toHaveBeenCalledOnce());
    expect(document.body).toHaveTextContent(/^call the desk$/);
  });
});

describe("a screen without a page component", () => {
  // The clock runs on, and a test can move it: nothing here waits for seconds to pass.
  beforeEach(() => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
  });
  const pass = (ms: number) => act(() => vi.advanceTimersByTimeAsync(ms));

  it("is refused in development, and the menu stays", async () => {
    vi.stubEnv("DEV", true);
    open("/bare");
    await screen.findByText("bare text");
    await pass(3_000);
    expect(screen.getByRole("main")).toHaveTextContent('Terp routed view "Bare" must render a react-core page archetype');
    expect(screen.queryByText("bare text")).not.toBeInTheDocument();
    expect(menu().getByRole("link", { name: "Home" })).toBeInTheDocument();
  });

  it("is shown as it is in production", async () => {
    open("/bare");
    await screen.findByText("bare text");
    await pass(10_000);
    expect(screen.getByText("bare text")).toBeInTheDocument();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("may still wait for its data in production", async () => {
    open("/slow");
    await screen.findByRole("status");
    await pass(2_500);
    expect(screen.getByRole("status")).toBeInTheDocument();
    await pass(1_000);
    expect(screen.getByText("all rows")).toBeInTheDocument();
  });
});
