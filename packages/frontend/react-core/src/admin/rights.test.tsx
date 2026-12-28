// @vitest-environment jsdom
/** What somebody sees of the administration who holds some of its rights (ADR 0283). */
import { RouterProvider, createMemoryHistory } from "@tanstack/react-router";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { useEffect } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { withAdminArea } from "../bootstrap";
import { Page } from "../Page";
import { buildAppRouter } from "../router";
import { TerpProvider, useAuth } from "../TerpProvider";
import { ToastProvider } from "../toast";

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
  window.localStorage.clear();
});

const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json" } });

const page = (items: unknown[]) => ({ items, total: items.length, skip: 0, limit: 25 });
const account = (id: string, email: string, role: number) => ({
  id, email, role, is_active: true, version: 1,
  created_at: "2026-12-01T09:00:00Z", updated_at: "2026-12-01T09:00:00Z",
});

function SignIn() {
  const auth = useAuth();
  useEffect(() => {
    void auth.login({ email: "desk@example.com", password: "pw" });
  }, []);
  return null;
}

/** Open *path* as somebody of an app with roles of its own, who holds *permissions*. */
function openAs(
  path: string,
  permissions: string[],
  answers: Record<string, () => Response | Promise<Response>> = {},
  moduleRanks: Record<string, number> = {},
  roleRanks: Record<string, number> = { guest: 5, staff: 50 },
) {
  const asked: string[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn<typeof fetch>(async (input) => {
      const request = input as Request;
      const { pathname } = new URL(request.url);
      const name = `${request.method} ${pathname.replace("/api/v1/", "")}`;
      if (name === "POST auth/login") return json({ access_token: "t", token_type: "bearer" });
      if (name === "GET me/") {
        return json({
          id: "d1", email: "desk@example.com", role_rank: 50, role_name: "staff", permissions,
          role_ranks: roleRanks, administrator_rank: 90, module_ranks: moduleRanks,
        });
      }
      asked.push(name);
      return answers[name]?.() ?? json(page([]));
    }),
  );
  const merged = withAdminArea(
    [{ name: "notes", routes: [{ path: "/", view: "NotesList" }], nav: [] }],
    { NotesList: () => <Page title="Notes">notes</Page> },
    true,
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
  return { asked };
}

const heading = (name: string) => screen.findByRole("heading", { level: 1, name });
const denied = () => screen.findByText("You do not have access to this page.");

describe("the administration, by right", () => {
  it("shows the sections somebody may read, and asks the server for nothing else", async () => {
    const { asked } = openAs("/admin", ["terp.audit.read"], {
      "GET audit/activity": () =>
        json({ time_zone: "UTC", days: [], previous_days: [], by_action: [], by_target_type: [], total: 0 }),
    });
    await heading("Admin");

    expect(screen.getByRole("link", { name: "Admin" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Audit log/ })).toBeInTheDocument();
    for (const area of [/Users/, /Groups/, /^Access/]) {
      expect(screen.queryByRole("link", { name: area })).not.toBeInTheDocument();
    }
    await waitFor(() => expect(asked).toContain("GET audit/activity"));
    expect(asked.filter((name) => !/^(GET audit|POST auth)\//.test(name))).toEqual([]);
  });

  it("has no administration for somebody without a right, whatever their role is called", async () => {
    openAs("/admin", ["notes.export"]);
    await denied();
    expect(screen.queryByRole("link", { name: "Admin" })).not.toBeInTheDocument();
  });

  it("does not open a form behind its address either", async () => {
    openAs("/admin/users/new", ["terp.users.read"]);
    await denied();
  });

  it.each([
    [["terp.users.read"], 0],
    [["terp.users.read", "terp.users.manage"], 1],
  ])("offers to add an account to who may do that: %j", async (permissions, offered) => {
    openAs("/admin/users", permissions);
    await heading("Users");
    expect(screen.queryAllByRole("button", { name: "Provision user" })).toHaveLength(offered);
  });

  it.each([
    ["reads accounts only", ["terp.users.read"], 5, 0],
    ["manages accounts, and this one has a higher role", ["terp.users.read", "terp.users.manage"], 90, 0],
    ["manages accounts, and this one has their own role", ["terp.users.read", "terp.users.manage"], 50, 1],
  ])("offers to change an account to who may: somebody who %s", async (_who, permissions, role, offered) => {
    openAs("/admin/users/u9", permissions, {
      "GET users/u9": () => json(account("u9", "colleague@example.com", role)),
    });
    await heading("colleague@example.com");
    for (const action of ["Reset password", "More actions"]) {
      expect(screen.queryAllByRole("button", { name: action })).toHaveLength(offered);
    }
  });

  it("gives an account one of the roles up to the caller's own, without reading the access model", async () => {
    const { asked } = openAs("/admin/users/new", ["terp.users.read", "terp.users.manage"]);
    await screen.findByRole("button", { name: "Provision user" });
    const roles = await screen.findByLabelText(/Role/);
    await waitFor(() => expect(roles).toHaveTextContent("guest"));
    if (roles.tagName !== "SELECT") fireEvent.click(roles);

    expect(document.body).toHaveTextContent("staff");
    expect(document.body).not.toHaveTextContent("owner");
    expect(asked).not.toContain("GET access/model");
  });

  it.each([
    ["the ones up to their own role", {}, undefined, ["guest", "staff"]],
    ["the ones up to their role in that module", { notes: 90 }, undefined, ["guest", "staff", "owner"]],
    ["none more for a rank the app has no role at", { notes: 95 }, undefined, ["guest", "staff"]],
    ["none in place of a higher one", {}, 90, ["guest", "staff", "owner"]],
    ["none in place of a higher one the app has no role at", {}, 95, ["guest", "staff"]],
    ["the highest role may, also in place of such a one", {}, 95, ["guest", "staff"], 50],
  ])("offers the roles inside a module somebody may give: %s", async (_which, inside, held, offered, highest = 90) => {
    const roles = [["guest", 5], ["staff", 50], ["owner", 90]]
      .map(([name, rank]) => ({ name, rank }))
      .filter(({ rank }) => Number(rank) <= highest);
    openAs(
      "/admin/users/u9",
      ["terp.users.read", "terp.access.read", "terp.access.manage"],
      {
        "GET users/u9": () => json(account("u9", "colleague@example.com", 5)),
        "GET access/model": () =>
          json({
            schema_version: 1, roles, permissions: [], label_coverage: "off", omitted_routes: [],
            modules: [{
              name: "notes", prefix: "/api/v1/notes", permissions: [], rows: {}, endpoints: [],
              policy: { public: false, read: "role:guest", write: "role:staff" },
              access: { assignable: true, label: "Notes", platform_reason: null },
            }],
          }),
        "GET access/subjects/u9": () =>
          json({
            subject_id: "u9", via: [], permissions: [],
            module_roles: held === undefined ? [] : [{
              module: "notes", role_rank: held, role: held === 90 ? "owner" : null, effective: true, stale: [],
              via: { id: "u9", kind: "self", name: null },
            }],
          }),
      },
      inside,
    );
    const strip = await screen.findByRole("radiogroup", { name: "Notes" });
    const tiles = within(strip).getAllByRole("radio").map((tile) => tile.textContent ?? "");
    expect(offered.map((name) => tiles.some((tile) => tile.startsWith(name)))).toEqual(offered.map(() => true));
    expect(tiles).toHaveLength(offered.length + 1);
    if (held !== undefined && highest === 90) expect(strip).toHaveAttribute("aria-disabled", "true");
    else await waitFor(() => expect(strip).not.toHaveAttribute("aria-disabled"));
  });

  it("offers the caller's own roles while the access model does not come", async () => {
    openAs("/admin/users/new", ["terp.users.read", "terp.users.manage", "terp.access.read"], {
      "GET access/model": () => new Promise<Response>(() => undefined),
    });
    await waitFor(() => expect(screen.getByRole("button", { name: "Provision user" })).toBeEnabled());
  });

  it("offers them when it does not come at all, and says why only when there are none", async () => {
    const failing = {
      "GET access/model": () => json({ code: "internal", detail: "no model", request_id: "r2" }, 500),
    };
    openAs("/admin/users/new", ["terp.users.read", "terp.users.manage", "terp.access.read"], failing);
    await waitFor(() => expect(screen.getByRole("button", { name: "Provision user" })).toBeEnabled());
    expect(screen.queryByText(/no model/)).not.toBeInTheDocument();
    cleanup();

    openAs("/admin/users/new", ["terp.users.read", "terp.users.manage", "terp.access.read"], failing, {}, {});
    expect(await screen.findByText(/no model/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Provision user" })).toBeDisabled();
  });

  it.each([
    ["the page of the roles", "/admin/access", "GET access/model"],
    ["a new account", "/admin/users/new", "GET access/model"],
    ["the roles of a group", "/admin/groups/g1", "GET access/model"],
    ["the roles that a group has", "/admin/groups/g1", "GET access/subjects/g1"],
  ])("says in its own words why it could not read them: %s", async (_page, path, broken) => {
    openAs(path, ["terp.users.read", "terp.users.manage", "terp.groups.read", "terp.access.read"], {
      "GET groups/g1": () =>
        json({ id: "g1", name: "Desk", description: "", member_count: 0, version: 1,
          created_at: "2026-12-01T09:00:00Z", updated_at: "2026-12-01T09:00:00Z" }),
      "GET access/model": () => json({ roles: [], permissions: [], platform: [], modules: [] }),
      "GET access/subjects/g1": () => json({ subject_id: "g1", via: [], permissions: [], module_roles: [] }),
      [broken]: () => json({ code: "internal_error", detail: "backend words", request_id: "r1" }, 500),
    }, {}, {});
    expect(await screen.findByText("Something went wrong on the server. Try again in a moment.")).toBeInTheDocument();
    expect(screen.queryByText("backend words")).not.toBeInTheDocument();
  });

  it.each([
    [["terp.groups.read", "terp.access.read", "terp.access.manage"], 0],
    [["terp.groups.read", "terp.access.read", "terp.access.manage", "notes.export"], 1],
  ])("offers to take back a grant to who holds it as well: %j", async (permissions, offered) => {
    openAs("/admin/groups/g1", permissions, {
      "GET groups/g1": () =>
        json({ id: "g1", name: "Desk", description: "", member_count: 0, version: 1,
          created_at: "2026-12-01T09:00:00Z", updated_at: "2026-12-01T09:00:00Z" }),
      "GET access/grants": () =>
        json(page([{ id: "x1", subject_id: "g1", permission: "notes.export", created_at: "2026-12-01T09:00:00Z" }])),
      "GET access/model": () => json({ roles: [], permissions: [], platform: [], modules: [] }),
      "GET access/subjects/g1": () => json({ subject_id: "g1", via: [], permissions: [], module_roles: [] }),
    });
    await heading("Desk");
    const row = (await screen.findByText("notes.export")).closest("tr") as HTMLElement;
    expect(within(row).queryAllByRole("button")).toHaveLength(offered);
  });

  it("says in plain words that an account holds more than the caller does", async () => {
    openAs("/admin/users/u9", ["terp.users.read", "terp.users.manage"], {
      "GET users/u9": () => json(account("u9", "colleague@example.com", 50)),
      "POST users/u9/deactivate": () =>
        json({ code: "exceeds_own_authority", detail: "backend words", request_id: "r1" }, 403),
    });
    await heading("colleague@example.com");
    fireEvent.click(screen.getByRole("button", { name: "More actions" }));
    fireEvent.click(await screen.findByRole("menuitem", { name: "Deactivate" }));
    fireEvent.click(await screen.findByRole("button", { name: "Deactivate" }));
    expect((await screen.findAllByText(/what you hold yourself/)).length).toBeGreaterThan(0);
    expect(screen.queryByText("backend words")).not.toBeInTheDocument();
  });
});
