// @vitest-environment jsdom
/** Typed work is not lost without a question: a form page that says `unsaved` asks before it is left. */
import { RouterProvider, createBrowserHistory, useNavigate } from "@tanstack/react-router";
import type { RouterHistory } from "@tanstack/react-router";
import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { Suspense, lazy, useEffect, useState } from "react";
import type { ComponentType, FormEvent } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { Field } from "./Field";
import { FormPage } from "./FormPage";
import { LOCALE_EN, LOCALE_NL, LocaleProvider, useLocale } from "./locale";
import { Stack } from "./layout";
import { Page } from "./Page";
import { RequireAuth } from "./RequireAuth";
import { buildAppRouter, useRouteParam } from "./router";
import { TerpProvider, useAuth, useTenant } from "./TerpProvider";
import { Button } from "./ui/Button";
import { Input } from "./ui/Input";

/** What the server does with a save: it answers when the test lets it. */
let answer: { ok: () => void; refuse: () => void };
const save = () =>
  new Promise<void>((ok, no) => {
    answer = { ok, refuse: () => no(new Error("refused")) };
  });

/** A form as an app writes it. *moveOn* is where it goes after a good save, and when. */
function form(moveOn: "while saving" | "as saving ends" | "from an effect") {
  return function Form() {
    const navigate = useNavigate();
    const [name, setName] = useState("");
    const [saving, setSaving] = useState(false);
    const [saved, setSaved] = useState(false);
    const [refused, setRefused] = useState(false);
    const go = () => navigate({ to: "/things/1" });
    useEffect(() => {
      if (saved) void go();
    }, [saved]);
    async function onSubmit(event: FormEvent) {
      event.preventDefault();
      setSaving(true);
      try {
        await save();
        if (moveOn === "while saving") await go();
        if (moveOn === "from an effect") setSaved(true);
      } catch {
        setRefused(true);
        return;
      } finally {
        setSaving(false);
      }
      if (moveOn === "as saving ends") void go();
    }
    return (
      <FormPage title="New thing" parents={[{ label: "Home", to: "/" }]} unsaved={name !== ""} saving={saving}>
        <Stack as="form" onSubmit={onSubmit}>
          <Field label="Name" error={refused ? "Taken" : undefined}>
            <Input value={name} onChange={(event) => setName(event.target.value)} />
          </Field>
          <Button type="submit">Save</Button>
          <Button onClick={() => void navigate({ to: ".", search: { tab: "two" } as never })}>Second tab</Button>
        </Stack>
      </FormPage>
    );
  };
}

/** One view for each record, so the page stays when only the record in the address changes. */
function Edit() {
  const id = useRouteParam("thingId");
  const [typed, setTyped] = useState<Record<string, string>>({});
  return (
    <FormPage title={`Edit ${id}`} parents={[{ label: "Home", to: "/" }]} unsaved={Boolean(typed[id])}>
      <Input aria-label="Name" value={typed[id] ?? ""} onChange={(event) => setTyped({ ...typed, [id]: event.target.value })} />
    </FormPage>
  );
}

let auth: ReturnType<typeof useAuth>;
let tenant: ReturnType<typeof useTenant>;
let locale: ReturnType<typeof useLocale>;
function SignIn() {
  auth = useAuth();
  tenant = useTenant();
  locale = useLocale();
  useEffect(() => {
    void auth.login({ email: "ann@example.com", password: "pw" });
  }, []);
  return null;
}

let history: RouterHistory;
let works = "north";

async function open(Form: ComponentType = form("while saving"), Slow: ComponentType = () => null) {
  history = createBrowserHistory();
  const router = buildAppRouter(
    [{
      name: "things",
      nav: [{ label: "Home", to: "/" }, { label: "New", to: "/things/new" }, { label: "Slow", to: "/slow" },
        { label: "First", to: "/things/1/edit" }, { label: "Second", to: "/things/2/edit" }],
      routes: [
        { path: "/", view: "Home" }, { path: "/things/new", view: "Form" }, { path: "/things/1", view: "Thing" },
        { path: "/things/:thingId/edit", view: "Edit" }, { path: "/slow", view: "Slow" },
      ],
    }],
    {
      title: "My app",
      history,
      views: { Home: () => <Page title="Home">home</Page>, Thing: () => <Page title="Thing 1">saved</Page>, Form, Edit, Slow },
    },
  );
  render(
    <LocaleProvider locales={{ en: LOCALE_EN, nl: LOCALE_NL }}>
      <TerpProvider baseUrl="https://api.test">
        <SignIn />
        <RequireAuth fallback={<p>sign in</p>}><RouterProvider router={router} /></RequireAuth>
      </TerpProvider>
    </LocaleProvider>,
  );
  await heading("Home");
  menu("New");
  await heading("New thing");
}

const heading = (name: string) => screen.findByRole("heading", { level: 1, name });
const menu = (name: string) =>
  fireEvent.click(within(screen.getByRole("navigation", { name: "Primary" })).getByRole("link", { name }));
const field = () => screen.getByLabelText<HTMLInputElement>("Name");
const type = (value: string) => fireEvent.change(field(), { target: { value } });
const press = (name: string) => fireEvent.click(screen.getByRole("button", { name }));
/** Press Save, and let the server take longer than a turn of the event loop, as one does. */
async function pressSave() {
  press("Save");
  await act(() => new Promise<void>((turn) => setTimeout(turn, 0)));
}
const question = () => screen.findByRole("dialog", { name: "Leave without saving?" });
const asked = () => screen.queryByRole("dialog") !== null;
const at = () => window.location.pathname;
/** Whether the browser would ask, when the tab is closed or loaded again now. */
const holdsTheTab = () => !window.dispatchEvent(new Event("beforeunload", { cancelable: true }));

beforeEach(() => {
  works = "north";
  window.localStorage.clear();
  window.sessionStorage.clear();
  window.history.pushState(null, "", "/");
  vi.stubGlobal("fetch", vi.fn<typeof fetch>(async (input) => {
    const url = (input as Request).url;
    const json = (body: unknown) =>
      new Response(JSON.stringify(body), { headers: { "content-type": "application/json" } });
    if (url.endsWith("/auth/logout")) return new Response(null, { status: 204 });
    if (/auth\/(login|refresh)$/.test(url)) return json({ access_token: "t", token_type: "bearer" });
    return json({
      id: "1", email: "ann@example.com", role_rank: 20, role_name: "editor", permissions: [],
      tenancy: { current: { id: works, name: works, role_name: "editor" }, several: false, module_ranks: {} },
    });
  }));
});
afterEach(() => {
  cleanup();
  history.destroy();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

describe("after a save", () => {
  it.each(["while saving", "as saving ends", "from an effect"] as const)(
    "does not ask when it was good and the app moves on %s",
    async (moveOn) => {
      await open(form(moveOn));
      type("Lamp");
      await pressSave();
      answer.ok(); // Not in `act`, which runs effects before any timer. A browser does not.
      await heading("Thing 1");
      expect(asked()).toBe(false);
      expect(holdsTheTab()).toBe(false);
    },
  );

  it("does not ask while it runs, and asks again when it was refused", async () => {
    await open();
    type("Lamp");
    await pressSave();
    expect(holdsTheTab()).toBe(false);
    await act(async () => answer.refuse());
    await screen.findByText("Taken");
    await waitFor(() => expect(holdsTheTab()).toBe(true));
    menu("Home");
    await question();
    expect(field()).toHaveValue("Lamp");
  });
});

describe("leaving with typed work", () => {
  it("asks at a menu entry, and staying keeps the page and the text", async () => {
    await open();
    type("Lamp");
    menu("Home");
    const dialog = await question();
    expect(dialog).toHaveAccessibleDescription("What you entered on this page will be lost.");
    // The first button is where a browser puts the focus when the question opens.
    expect(within(dialog).getAllByRole("button").map((button) => button.textContent)).toEqual(["Stay on this page", "Leave"]);
    press("Stay on this page");
    await waitFor(() => expect(asked()).toBe(false));
    expect(at()).toBe("/things/new");
    expect(field()).toHaveValue("Lamp");

    menu("Home");
    await question();
    fireEvent.keyDown(document.body, { key: "Escape" });
    await waitFor(() => expect(asked()).toBe(false));
    expect(at()).toBe("/things/new");
    expect(field()).toHaveValue("Lamp");
  });

  it("opens the page they chose when they leave, and Back leads to the form again", async () => {
    await open();
    type("Lamp");
    menu("First");
    await question();
    press("Leave");
    await heading("Edit 1");
    expect(at()).toBe("/things/1/edit");
    act(() => window.history.back());
    await heading("New thing");
    expect(field()).toHaveValue("");
  });

  it("asks at Back too: staying puts the address back, leaving goes there", async () => {
    await open();
    type("Lamp");
    act(() => window.history.back());
    await question();
    press("Stay on this page");
    await waitFor(() => expect(at()).toBe("/things/new"));
    expect(field()).toHaveValue("Lamp");

    act(() => window.history.back());
    await question();
    press("Leave");
    await heading("Home");
    expect(at()).toBe("/");
    expect(asked()).toBe(false);
  });

  it("takes the question away when they come back by themselves with Forward", async () => {
    await open();
    type("Lamp");
    act(() => window.history.back());
    await question();
    act(() => window.history.forward());
    await waitFor(() => expect(asked()).toBe(false));
    expect(at()).toBe("/things/new");
    // And the next Back is asked about as the first one was.
    act(() => window.history.back());
    await question();
    press("Leave");
    await heading("Home");
  });

  it("asks for the next record when the page stays and only the record changes", async () => {
    await open();
    menu("First");
    await heading("Edit 1");
    type("Lamp");
    menu("Second");
    await question();
    press("Leave");
    await heading("Edit 2");
    type("Chair");
    menu("Home");
    await question();
  });

  it("has the browser ask when the tab is closed, and only then", async () => {
    await open();
    expect(holdsTheTab()).toBe(false);
    type("Lamp");
    expect(holdsTheTab()).toBe(true);
    type("");
    expect(holdsTheTab()).toBe(false);
  });

  it("asks in the language of the app", async () => {
    await open();
    type("Lamp");
    act(() => locale!.setLocale("nl"));
    fireEvent.click(screen.getAllByRole("link", { name: "Home" })[0]!);
    const dialog = await screen.findByRole("dialog", { name: "Weggaan zonder op te slaan?" });
    expect(dialog).toHaveAccessibleDescription("Wat je op deze pagina hebt ingevuld, gaat verloren.");
    expect(within(dialog).getAllByRole("button").map((button) => button.textContent)).toEqual(["Op deze pagina blijven", "Weggaan"]);
  });
});

describe("it does not ask", () => {
  it("when nothing was typed", async () => {
    await open();
    menu("Home");
    await heading("Home");
  });

  it("when only the search part of the address changes", async () => {
    await open();
    type("Lamp");
    press("Second tab");
    await waitFor(() => expect(window.location.search).toBe("?tab=two"));
    expect(asked()).toBe(false);
    expect(field()).toHaveValue("Lamp");
  });

  it("on signing out", async () => {
    await open();
    type("Lamp");
    await act(() => auth.logout());
    await screen.findByText("sign in");
    expect(asked()).toBe(false);
    expect(holdsTheTab()).toBe(false);
  });

  it("when a button of the app signs out and goes to the start page in one step", async () => {
    await open(function Form() {
      const navigate = useNavigate();
      const { logout } = useAuth();
      const [name, setName] = useState("");
      return (
        <FormPage title="New thing" parents={[]} unsaved={name !== ""}>
          <Input aria-label="Name" value={name} onChange={(event) => setName(event.target.value)} />
          <Button onClick={() => void logout().then(() => navigate({ to: "/" }))}>Sign me out</Button>
        </FormPage>
      );
    });
    type("Lamp");
    press("Sign me out");
    await screen.findByText("sign in");
    await waitFor(() => expect(at()).toBe("/"));
  });

  it("when the framework starts the app again, because they work in another tenant now", async () => {
    await open();
    type("Lamp");
    let held: boolean | undefined;
    // jsdom goes nowhere, so this says what a browser would have asked on the way.
    const assign = vi.fn(() => { held = holdsTheTab(); });
    vi.spyOn(window, "location", "get").mockReturnValue({ ...window.location, assign } as unknown as Location);
    works = "south";
    await act(() => tenant.refresh());
    expect(assign).toHaveBeenCalledExactlyOnceWith("/");
    expect(held).toBe(false);
  });

  it("a second time while the page they left for is still being loaded", async () => {
    let arrive!: (module: { default: ComponentType }) => void;
    const Slow = lazy(() => new Promise<{ default: ComponentType }>((done) => { arrive = done; }));
    await open(form("while saving"), Slow);
    type("Lamp");
    menu("Slow");
    await question();
    press("Leave");
    // The form is still there, hidden, until the code of the next page has arrived.
    await waitFor(() => expect(field()).not.toBeVisible());
    expect(at()).toBe("/slow");
    expect(holdsTheTab()).toBe(false);
    await act(async () => arrive({ default: () => <Suspense><Page title="Slow">slow</Page></Suspense> }));
    await heading("Slow");
  });
});

it("is the page it always was without `unsaved`, also where there is no router", () => {
  history = createBrowserHistory();
  render(<FormPage title="New thing" parents={[]}>body</FormPage>);
  expect(document.querySelector("dialog")).toBeNull();
  expect(holdsTheTab()).toBe(false);
});
