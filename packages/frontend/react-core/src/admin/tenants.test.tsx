// @vitest-environment jsdom
/** The administration of the tenants of an app and of the people of one of them (ADR 0284). */
import { RouterProvider, createMemoryHistory } from "@tanstack/react-router";
import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { useEffect } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { withAdminArea } from "../bootstrap";
import type { AdminAreaSections } from "../bootstrap";
import { Page } from "../Page";
import { buildAppRouter } from "../router";
import { TerpProvider, useAuth } from "../TerpProvider";
import { ToastProvider } from "../toast";

const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json" } });
const page = (items: unknown[]) => ({ items, total: items.length, skip: 0, limit: 25 });
const WHEN = "2026-12-01T09:00:00Z";
const tenant = (id: string, name: string, change: object = {}) => ({
  id, name, is_active: true, member_count: 3, is_own: false, version: 4, created_at: WHEN, updated_at: WHEN, ...change,
});
const member = (id: string, subject_id: string, name: string | null, role: number) => ({
  id, subject_id, name, role, version: 7, created_at: WHEN, updated_at: WHEN,
});
const TENANTS = ["terp.tenants.read", "terp.tenants.manage"];
const MEMBERS = ["terp.members.read", "terp.members.manage"];

function SignIn() {
  const auth = useAuth();
  useEffect(() => {
    void auth.login({ email: "desk@example.com", password: "pw" });
  }, []);
  return null;
}

interface As {
  permissions: string[];
  /** Their role in the tenant they work in, or `null` for an app without tenants. */
  inside?: number | null;
  /** Belongs to none. */
  nowhere?: boolean;
  /** Their role in the app. */
  role?: number;
  /** The role that runs the app. */
  administrator?: number;
  sections?: boolean | AdminAreaSections;
}

/** Open *path* as a viewer of the app, or as *role*, who is something more in the tenant North. */
function openAs(
  path: string,
  { permissions, inside = 30, nowhere = false, role = 10, administrator = 30, sections = true }: As,
  answers: Record<string, (request: Request) => Response | Promise<Response>> = {},
) {
  const asked: string[] = [];
  const sent: [string, unknown][] = [];
  let known = 0;
  vi.stubGlobal(
    "fetch",
    vi.fn<typeof fetch>(async (input) => {
      const request = input as Request;
      const url = new URL(request.url);
      const name = `${request.method} ${url.pathname.replace("/api/v1/", "")}`;
      if (name === "POST auth/login") return json({ access_token: "t", token_type: "bearer" });
      if (name === "POST auth/refresh") return json({}, 401);
      if (name === "GET me/") {
        known += 1;
        return json({
          id: "u1", email: "desk@example.com", role_rank: role, role_name: "viewer", permissions,
          role_ranks: { viewer: 10, editor: 20, admin: 30 }, administrator_rank: administrator, module_ranks: {},
          tenancy: inside === null ? null : {
            current: nowhere ? null : { id: "t1", name: "North", role_name: "admin" },
            several: false,
            module_ranks: { tenancy_members: nowhere ? 0 : inside },
          },
        });
      }
      asked.push(name + url.search);
      if (request.method !== "GET") {
        const text = await request.clone().text();
        sent.push([name, text === "" ? null : JSON.parse(text)]);
      }
      return answers[name]?.(request) ?? json(page([]));
    }),
  );
  const merged = withAdminArea(
    [{ name: "notes", routes: [{ path: "/", view: "NotesList" }], nav: [] }],
    { NotesList: () => <Page title="Notes">notes</Page> },
    sections,
  );
  const router = buildAppRouter(merged.manifests, {
    views: merged.views, title: "Terp", history: createMemoryHistory({ initialEntries: [path] }),
  });
  render(
    <TerpProvider baseUrl="https://api.test">
      <ToastProvider>
        <SignIn />
        <RouterProvider router={router} />
      </ToastProvider>
    </TerpProvider>,
  );
  return { asked, sent, router, me: () => known };
}

/** Catch that the page starts again; jsdom cannot. */
function catchReload() {
  const reload = vi.fn();
  vi.spyOn(window, "location", "get").mockReturnValue({ ...window.location, reload } as unknown as Location);
  return reload;
}

const heading = (name: string) => screen.findByRole("heading", { level: 1, name });
const denied = () => screen.findByText("You do not have access to this page.");
const press = (name: string | RegExp) => fireEvent.click(screen.getByRole("button", { name }));
const type = (label: RegExp, value: string) =>
  fireEvent.change(screen.getByLabelText(label), { target: { value } });
/** Choose *name* behind "More actions" of the page, or of the row it is said about. */
async function more(name: string, row?: string) {
  const within_ = row === undefined ? screen : within((await screen.findByText(row)).closest("tr")!);
  fireEvent.click(await within_.findByRole("button", { name: /actions/i }));
  fireEvent.click(await screen.findByRole("menuitem", { name }));
}
const dialog = () => within(screen.getByRole("dialog"));
const confirm = (name: string) => fireEvent.click(dialog().getByRole("button", { name }));

beforeEach(() => {
  window.localStorage.clear();
  window.sessionStorage.clear();
});
afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

describe("the areas", () => {
  const areas = async () => {
    await heading("Admin");
    return screen.queryAllByRole("link").flatMap((card) => card.textContent?.match(/Organisations|People in (North)?/)?.[0] ?? []).sort();
  };

  it.each<[string, As, string[]]>([
    ["runs the app", { permissions: [...TENANTS, ...MEMBERS] }, ["Organisations", "People in North"]],
    ["runs one tenant", { permissions: MEMBERS }, ["People in North"]],
    ["runs the app and belongs to none", { permissions: [...TENANTS, ...MEMBERS], nowhere: true }, ["Organisations"]],
    ["is in an app without tenants", { permissions: [...TENANTS, ...MEMBERS], inside: null }, []],
    [
      "is in an app that left them out",
      {
        permissions: ["terp.users.read", ...TENANTS, ...MEMBERS],
        sections: { tenants: false, members: false },
      },
      [],
    ],
  ])("are there by what somebody may do: who %s", async (_who, as, shown) => {
    openAs("/admin", as);
    expect(await areas()).toEqual(shown);
  });

  it.each([
    ["/admin/tenants", TENANTS], ["/admin/tenants/new", TENANTS], ["/admin/tenants/t1", TENANTS],
    ["/admin/members", MEMBERS], ["/admin/members/new", MEMBERS],
  ])("ask the server nothing in an app without tenants: %s", async (path, permissions) => {
    const { asked } = openAs(path, { permissions, inside: null });
    await denied();
    expect(asked.filter((name) => name.includes("tenancy"))).toEqual([]);
  });

  it.each([
    ["/admin/tenants", ["terp.members.read"]], ["/admin/tenants/new", ["terp.tenants.read"]],
    ["/admin/tenants/t1", ["terp.members.read"]],
    ["/admin/members", ["terp.tenants.read"]], ["/admin/members/new", ["terp.members.read"]],
  ])("stay closed without the right for it: %s", async (path, permissions) => {
    openAs(path, { permissions });
    await denied();
  });
});

describe("the tenants", () => {
  it("are listed with their state and how many belong to them, and open", async () => {
    const { asked, router } = openAs("/admin/tenants", { permissions: TENANTS }, {
      "GET tenancy/": () => json(page([tenant("t1", "North"), tenant("t2", "South", { is_active: false, member_count: 0 })])),
      "GET tenancy/t2": () => json(tenant("t2", "South", { is_active: false })),
    });
    await heading("Organisations");
    // The server has one order, so no header offers another.
    const headers = within(await screen.findByRole("table")).getAllByRole("columnheader");
    expect(headers.flatMap((header) => within(header).queryAllByRole("button", { name: /./ }))).toEqual([]);
    const south = (await screen.findByText("South")).closest("tr")!;
    expect(within(south).getByText("Closed")).toBeInTheDocument();
    expect(within(screen.getByText("North").closest("tr")!).getByText("3")).toBeInTheDocument();
    fireEvent.change(screen.getByRole("searchbox"), { target: { value: "sou" } });
    await waitFor(() => expect(asked.at(-1)).toContain("name=sou"));
    fireEvent.click(await screen.findByText("South"));
    await waitFor(() => expect(router.state.location.pathname).toBe("/admin/tenants/t2"));
    await heading("South");
  });

  it("are only read by somebody who may not change them", async () => {
    openAs("/admin/tenants", { permissions: ["terp.tenants.read"] });
    await heading("Organisations");
    expect(screen.queryByRole("button", { name: "New organisation" })).not.toBeInTheDocument();
    cleanup();
    openAs("/admin/tenants/t1", { permissions: ["terp.tenants.read"] }, { "GET tenancy/t1": () => json(tenant("t1", "North")) });
    await heading("North");
    expect(screen.queryByRole("button", { name: "Add administrator" })).not.toBeInTheDocument();
  });

  it.each([["", null], [" ann@example.com ", "ann@example.com"]])(
    "start with a name and perhaps an administrator: %j", async (email, administrator) => {
      const { sent, router } = openAs("/admin/tenants/new", { permissions: TENANTS, role: 30 }, {
        "POST tenancy/": () => json(tenant("t9", "West"), 201),
        "GET tenancy/t9": () => json(tenant("t9", "West")),
      });
      await heading("New organisation");
      type(/Name/, "West");
      type(/Administrator's email/, email);
      press("New organisation");
      await heading("West");
      expect(router.state.location.pathname).toBe("/admin/tenants/t9");
      expect(sent).toEqual([["POST tenancy/", { name: "West", administrator }]]);
    },
  );

  it("say at the field that an administrator has no account, and keep what was typed", async () => {
    openAs("/admin/tenants/new", { permissions: TENANTS, role: 30 }, {
      "POST tenancy/": () => json({ code: "no_such_account", detail: "no" }, 404),
    });
    await heading("New organisation");
    type(/Name/, "West");
    type(/Administrator's email/, "nobody@example.com");
    press("New organisation");
    expect(await screen.findByText("No account matches that email.")).toBeInTheDocument();
    expect(screen.getByLabelText(/Administrator's email/)).toHaveAccessibleDescription(/No account matches/);
    expect(screen.getByLabelText(/Name/)).toHaveValue("West");
  });

  it.each([
    [{ code: "conflict", detail: "no" }, 409, "There is already one with this name."],
    [{ code: "validation_error", detail: "no", details: [{ loc: ["body", "name"], msg: "It is empty" }] }, 422, "It is empty"],
  ])("say at the name what is wrong with it: %j", async (body, status, said) => {
    openAs("/admin/tenants/new", { permissions: TENANTS }, { "POST tenancy/": () => json(body, status) });
    await heading("New organisation");
    type(/Name/, "North");
    press("New organisation");
    await waitFor(() => expect(screen.getByLabelText(/Name/)).toHaveAccessibleDescription(said));
  });
});

it.each([
  ["/admin/tenants/new", "New organisation", /Administrator's email/],
  ["/admin/members/new", "Add somebody", /Email/],
])("asks before what was typed on %s is lost", async (path, title, label) => {
  const { router } = openAs(path, { permissions: [...TENANTS, ...MEMBERS], role: 30, inside: 30 });
  await heading(title);
  type(label, "ann@example.com");
  press("Cancel");
  await screen.findByRole("dialog", { name: "Leave without saving?" });
  confirm("Stay on this page");
  await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  expect(router.state.location.pathname).toBe(path);
  expect(screen.getByLabelText(label)).toHaveValue("ann@example.com");
});

it("offers to say who runs a tenant to who can give that role, and to nobody else", async () => {
  const north = { "GET tenancy/t1": () => json(tenant("t1", "North")) };
  openAs("/admin/tenants/new", { permissions: TENANTS, role: 30, administrator: 90 });
  await heading("New organisation");
  expect(screen.queryByLabelText(/Administrator's email/)).not.toBeInTheDocument();
  cleanup();
  openAs("/admin/tenants/t1", { permissions: TENANTS, role: 29 }, north);
  await heading("North");
  expect(screen.queryByRole("button", { name: "Add administrator" })).not.toBeInTheDocument();
  cleanup();
  openAs("/admin/tenants/t1", { permissions: TENANTS, role: 30 }, north);
  await heading("North");
  expect(screen.getByRole("button", { name: "Add administrator" })).toBeInTheDocument();
});

describe("one tenant", () => {
  const south = (change = {}) => ({ "GET tenancy/t2": () => json(tenant("t2", "South", change)) });

  it.each<[string, string, object, object]>([
    ["Close", "Close", {}, { version: 4, is_active: false }],
    ["Open again", "Open again", { is_active: false }, { version: 4, is_active: true }],
  ])("is asked first: %s", async (item, button, change, body) => {
    const { sent, asked } = openAs("/admin/tenants/t2", { permissions: TENANTS }, {
      ...south(change), "PATCH tenancy/t2": () => json(tenant("t2", "South")),
    });
    await heading("South");
    await more(item);
    expect(sent).toEqual([]);
    confirm(button);
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    expect(sent).toEqual([["PATCH tenancy/t2", body]]);
    expect(asked.filter((name) => name === "GET tenancy/t2")).toHaveLength(2);
  });

  it("gets another name, from the one it has", async () => {
    let taken = true;
    const { sent } = openAs("/admin/tenants/t2", { permissions: TENANTS }, {
      ...south(),
      "PATCH tenancy/t2": () =>
        taken ? json({ code: "conflict", detail: "there is one with that name" }, 409) : json(tenant("t2", "West")),
    });
    await heading("South");
    await more("Rename");
    const field = dialog().getByLabelText(/Name/);
    expect(field).toHaveValue("South");
    fireEvent.change(field, { target: { value: " " } });
    expect(dialog().getByRole("button", { name: "Rename" })).toBeDisabled();
    fireEvent.change(field, { target: { value: "West" } });
    confirm("Rename");
    await waitFor(() => expect(field).toHaveAccessibleDescription("There is already one with this name."));
    expect(field).toHaveValue("West");
    taken = false;
    confirm("Rename");
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    expect(sent.at(-1)).toEqual(["PATCH tenancy/t2", { version: 4, name: "West" }]);
  });

  it("gets an administrator by e-mail", async () => {
    let known = false;
    const { sent } = openAs("/admin/tenants/t2", { permissions: TENANTS, role: 30 }, {
      ...south(),
      "POST tenancy/t2/administrators": () =>
        known ? json(member("m9", "u9", "ann@example.com", 30), 201) : json({ code: "no_such_account", detail: "no" }, 404),
    });
    await heading("South");
    press("Add administrator");
    fireEvent.change(dialog().getByLabelText(/Administrator's email/), { target: { value: "ann@example.com " } });
    confirm("Add administrator");
    expect(await dialog().findByText("No account matches that email.")).toBeInTheDocument();
    known = true;
    confirm("Add administrator");
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    expect(sent.at(-1)).toEqual(["POST tenancy/t2/administrators", { email: "ann@example.com" }]);
  });

  it("asks where the caller belongs again, because it may be one of theirs", async () => {
    const { me } = openAs("/admin/tenants/t2", { permissions: TENANTS, role: 30 }, {
      ...south(), "POST tenancy/t2/administrators": () => json(member("m1", "u1", "desk@example.com", 30), 201),
    });
    await heading("South");
    press("Add administrator");
    fireEvent.change(dialog().getByLabelText(/Administrator's email/), { target: { value: "desk@example.com" } });
    expect(me()).toBe(1);
    confirm("Add administrator");
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    expect(me()).toBe(2);
    cleanup();

    const made = openAs("/admin/tenants/new", { permissions: TENANTS, role: 30 }, {
      "POST tenancy/": () => json(tenant("t2", "South"), 201), ...south(),
    });
    await heading("New organisation");
    type(/Name/, "South");
    press("New organisation");
    await heading("South");
    expect(made.me()).toBe(2);
  });

  it("asks again when somebody else changed it in the meantime", async () => {
    let version = 4;
    const { sent } = openAs("/admin/tenants/t2", { permissions: TENANTS }, {
      "GET tenancy/t2": () => json(tenant("t2", "South", { version })),
      "PATCH tenancy/t2": () => {
        if (version === 5) return json(tenant("t2", "South", { version: 6 }));
        version = 5;
        return json({ code: "stale_data", detail: "no" }, 409);
      },
    });
    for (const _attempt of ["on what it was", "on what it is now"]) {
      await heading("South");
      await more("Close");
      confirm("Close");
      await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    }
    expect(sent.map(([, body]) => (body as { version: number }).version)).toEqual([4, 5]);
  });

  const leaves = { "DELETE tenancy/t2/administrators/me": () => new Response(null, { status: 204 }) };

  it("can be left by who belongs to it, also when it is closed or they work in another one now", async () => {
    openAs("/admin/tenants/t2", { permissions: TENANTS }, south());
    await heading("South");
    fireEvent.click(screen.getByRole("button", { name: /actions/i }));
    await screen.findByRole("menuitem", { name: "Rename" });
    expect(screen.queryByRole("menuitem", { name: "Leave" })).not.toBeInTheDocument();
    cleanup();

    let is_own = true;
    const { sent } = openAs("/admin/tenants/t2", { permissions: TENANTS }, {
      "GET tenancy/t2": () => json(tenant("t2", "South", { is_active: false, is_own })), ...leaves,
    });
    await heading("South");
    await more("Leave");
    is_own = false;
    confirm("Leave");
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    expect(sent).toEqual([["DELETE tenancy/t2/administrators/me", null]]);
    fireEvent.click(await screen.findByRole("button", { name: /actions/i }));
    await screen.findByRole("menuitem", { name: "Rename" });
    expect(screen.queryByRole("menuitem", { name: "Leave" })).not.toBeInTheDocument();
  });

  it("says in the question why it was refused, and keeps a new name when somebody else was first", async () => {
    let version = 4;
    const { sent } = openAs("/admin/tenants/t2", { permissions: TENANTS }, {
      "GET tenancy/t2": () => json(tenant("t2", "South", { version })),
      "PATCH tenancy/t2": async (request) => {
        const change = await request.clone().json();
        if (change.is_active === false) return json({ detail: "not today" }, 409);
        if (change.version === version) return json(tenant("t2", "West"));
        return json({ code: "stale_data", detail: "no" }, 409);
      },
    });
    await heading("South");
    await more("Close");
    confirm("Close");
    expect(await dialog().findByRole("alert")).toHaveTextContent("not today");
    confirm("Cancel");
    await more("Rename");
    fireEvent.change(dialog().getByLabelText(/Name/), { target: { value: "West" } });
    version = 5;
    confirm("Rename");
    await waitFor(() => expect(dialog().getByLabelText(/Name/)).toHaveAccessibleDescription(/./));
    await waitFor(() => expect(dialog().getByRole("heading")).toHaveTextContent("Rename: South"));
    expect(dialog().getByLabelText(/Name/)).toHaveValue("West");
    confirm("Rename");
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    expect(sent.slice(1).map(([, body]) => (body as { version: number }).version)).toEqual([4, 5]);
  });

  it("starts the page again when it is the one they work in", async () => {
    openAs("/admin/tenants/t1", { permissions: TENANTS }, {
      "GET tenancy/t1": () => json(tenant("t1", "North", { is_own: true })),
      "DELETE tenancy/t1/administrators/me": () => new Response(null, { status: 204 }),
    });
    await heading("North");
    await more("Leave");
    const reload = catchReload();
    confirm("Leave");
    await waitFor(() => expect(reload).toHaveBeenCalledOnce());
  });
});

describe("the people of the tenant somebody works in", () => {
  const people = {
    "GET tenancy_members/": () =>
      json(page([
        member("m1", "u1", "desk@example.com", 20), member("m2", "u2", "ann@example.com", 10),
        member("m3", "u3", "boss@example.com", 30), member("m4", "u4", null, 20),
      ])),
  };
  const actionsOf = async (name: string) =>
    within((await screen.findByRole("cell", { name })).closest("tr")!).queryByRole("button", { name: /actions/i });

  it("are listed with their role there; one whose account is gone is still there to remove", async () => {
    openAs("/admin/members", { permissions: MEMBERS }, people);
    await heading("People in North");
    expect(within((await screen.findByText("boss@example.com")).closest("tr")!).getByText("Administrator")).toBeInTheDocument();
    const headers = within(screen.getByRole("table")).getAllByRole("columnheader");
    expect(headers.flatMap((header) => within(header).queryAllByRole("button"))).toEqual([]);
    expect(await actionsOf("u4")).toBeInTheDocument();
  });

  it("offers no change to oneself or to somebody higher, and no role above one's own", async () => {
    openAs("/admin/members", { permissions: MEMBERS, inside: 20 }, people);
    await heading("People in North");
    expect(await actionsOf("desk@example.com")).not.toBeInTheDocument();
    expect(await actionsOf("boss@example.com")).not.toBeInTheDocument();
    fireEvent.click((await actionsOf("ann@example.com"))!);
    await screen.findByRole("menuitem", { name: "Remove" });
    expect(screen.getAllByRole("menuitem").map((item) => item.textContent)).toEqual(["Make editor", "Remove"]);
  });

  it("only shows them to somebody who may not change them", async () => {
    openAs("/admin/members", { permissions: ["terp.members.read"] }, people);
    await heading("People in North");
    expect(await actionsOf("ann@example.com")).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Add somebody" })).not.toBeInTheDocument();
  });

  it("gives another role and takes somebody out, after a question", async () => {
    const { sent, asked } = openAs("/admin/members", { permissions: MEMBERS }, {
      ...people,
      "PATCH tenancy_members/m2": () => json(member("m2", "u2", "ann@example.com", 30)),
      "DELETE tenancy_members/m2": () => new Response(null, { status: 204 }),
    });
    await heading("People in North");
    await more("Make administrator", "ann@example.com");
    expect(dialog().getByText("ann@example.com gets the role Administrator here.")).toBeInTheDocument();
    expect(sent).toEqual([]);
    confirm("Confirm");
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    await more("Remove", "ann@example.com");
    confirm("Remove");
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    expect(sent).toEqual([
      ["PATCH tenancy_members/m2", { version: 7, role: 30 }], ["DELETE tenancy_members/m2", null],
    ]);
    await waitFor(() => expect(asked.filter((name) => name.startsWith("GET tenancy_members/"))).toHaveLength(3));
  });

  it("asks again when somebody else gave them another role in the meantime", async () => {
    const { asked } = openAs("/admin/members", { permissions: MEMBERS }, {
      ...people, "PATCH tenancy_members/m2": () => json({ code: "stale_data", detail: "no" }, 409),
    });
    await heading("People in North");
    await more("Make administrator", "ann@example.com");
    confirm("Confirm");
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    await waitFor(() => expect(asked.filter((name) => name.startsWith("GET tenancy_members/"))).toHaveLength(2));
  });

  it("keeps the question open when it is refused, and says why", async () => {
    openAs("/admin/members", { permissions: MEMBERS }, {
      ...people, "DELETE tenancy_members/m2": () => json({ detail: "the last one stays" }, 409),
    });
    await heading("People in North");
    await more("Remove", "ann@example.com");
    confirm("Remove");
    expect(await dialog().findByRole("alert")).toHaveTextContent("the last one stays");
  });

  it("offers the roles up to one's own to somebody new", async () => {
    openAs("/admin/members/new", { permissions: MEMBERS, inside: 20 });
    await heading("Add somebody");
    const role = screen.getByLabelText(/Role/);
    await waitFor(() => expect(role).toHaveTextContent("Viewer"));
    fireEvent.click(role);
    expect((await screen.findAllByRole("option")).map((one) => one.textContent)).toEqual(["Viewer", "Editor"]);
  });

  it("adds an account that exists, with the lowest role unless another is chosen", async () => {
    const refusals = [json({ code: "no_such_account", detail: "no" }, 404), json({ code: "conflict", detail: "no" }, 409)];
    const { sent, router } = openAs("/admin/members/new", { permissions: MEMBERS, inside: 20 }, {
      ...people,
      "POST tenancy_members/": () => refusals.shift() ?? json(member("m5", "u5", "new@example.com", 10), 201),
    });
    await heading("Add somebody");
    type(/Email/, "new@example.com");
    press("Add somebody");
    expect(await screen.findByText("No account matches that email.")).toBeInTheDocument();
    press("Add somebody");
    expect(await screen.findByText(/This account can already work here/)).toBeInTheDocument();
    press("Add somebody");
    await heading("People in North");
    expect(router.state.location.pathname).toBe("/admin/members");
    expect(sent.at(-1)).toEqual(["POST tenancy_members/", { email: "new@example.com", role: 10 }]);
  });
});

describe("a question that is refused", () => {
  const gone = () => json({ code: "not_found", detail: "no" }, 404);
  const closed = () => waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());

  it("closes when somebody else took the member out already, and shows who is left", async () => {
    let people = [member("m2", "u2", "ann@example.com", 10), member("m3", "u3", "bo@example.com", 10)];
    openAs("/admin/members", { permissions: MEMBERS }, {
      "GET tenancy_members/": () => json(page(people)), "DELETE tenancy_members/m2": gone,
    });
    await heading("People in North");
    await more("Remove", "ann@example.com");
    people = people.slice(1);
    confirm("Remove");
    expect(await screen.findByText("This item could not be found.")).toBeInTheDocument();
    await closed();
    await waitFor(() => expect(screen.queryByText("ann@example.com")).not.toBeInTheDocument());
    expect(screen.getByText("bo@example.com")).toBeInTheDocument();
  });

  it.each(["Rename", "Close"])("closes when the tenant is not there any more: %s", async (action) => {
    let isThere = true;
    openAs("/admin/tenants/t2", { permissions: TENANTS }, {
      "GET tenancy/t2": () => (isThere ? json(tenant("t2", "South")) : gone()), "PATCH tenancy/t2": gone,
    });
    await heading("South");
    await more(action);
    isThere = false;
    confirm(action);
    await closed();
    // The page behind it says it too, under the name that the tenant had.
    await waitFor(() => expect(screen.getAllByText("This item could not be found.")).toHaveLength(2));
    await heading("South");
    expect(screen.queryByRole("button", { name: /actions/i })).not.toBeInTheDocument();
    // The button that opened the question is gone with it, so the keyboard goes on from the heading.
    await waitFor(() => expect(screen.getByRole("heading", { level: 1 })).toHaveFocus());
  });

  it.each([
    ["tenant", "/admin/tenants/t2", "South", "Close", undefined, "PATCH tenancy/t2"],
    ["member", "/admin/members", "People in North", "Remove", "ann@example.com", "DELETE tenancy_members/m2"],
  ])("is still said after leaving the page of the %s", async (_, path, name, action, row, request) => {
    let answer: ((response: Response) => void) | undefined;
    const { router } = openAs(path, { permissions: [...TENANTS, ...MEMBERS] }, {
      "GET tenancy/t2": () => json(tenant("t2", "South")),
      "GET tenancy_members/": () => json(page([member("m2", "u2", "ann@example.com", 10)])),
      [request]: () => new Promise<Response>((resolve) => (answer = resolve)),
    });
    await heading(name);
    await more(action, row);
    confirm(action);
    await waitFor(() => expect(answer).toBeDefined());
    await act(() => router.navigate({ to: "/" }));
    await heading("Notes");
    await act(async () => answer!(json({ code: "permission_denied", detail: "no" }, 403)));
    expect(await screen.findByText("You do not have permission to do this.")).toBeInTheDocument();
  });
});
