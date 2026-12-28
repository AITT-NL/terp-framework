// @vitest-environment jsdom
/** What the pages of a user and of a group say when an action that was asked in a dialog is refused. */
import { RouterProvider, createMemoryHistory } from "@tanstack/react-router";
import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { useEffect } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { withAdminArea } from "../bootstrap";
import { Page } from "../Page";
import { buildAppRouter } from "../router";
import { TerpProvider, useAuth } from "../TerpProvider";
import { ToastProvider } from "../toast";

const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json" } });
const refusal = (status: number, code: string, detail = "no", details?: unknown) =>
  json({ code, detail, details, request_id: "-" }, status);
const page = (items: unknown[]) => ({ items, total: items.length, skip: 0, limit: 25 });
const row = (id: string, more: object) => ({
  id, version: 1, created_at: "2026-12-01T09:00:00Z", updated_at: "2026-12-01T09:00:00Z", ...more,
});
const account = (id: string, email: string, more: object = {}) =>
  row(id, { email, role: 20, is_active: true, ...more });

const PERMISSIONS = ["users", "groups", "access"].flatMap((area) => [
  `terp.${area}.read`, `terp.${area}.manage`,
]);
const RUNGS = [{ name: "viewer", rank: 10 }, { name: "editor", rank: 20 }, { name: "admin", rank: 30 }];
const BILLING = {
  name: "billing", prefix: "/api/v1/billing", policy: { read: "viewer", write: "editor" }, permissions: [],
  access: { assignable: true, label: "Billing", platform_reason: null }, endpoints: [],
};

function SignIn() {
  const auth = useAuth();
  useEffect(() => {
    void auth.login({ email: "desk@example.com", password: "pw" });
  }, []);
  return null;
}

/** Open *path* as an administrator, with *answers* over an app that has one user and one group. */
function openAt(path: string, answers: Record<string, (request: Request) => Response | Promise<Response>>) {
  const known: typeof answers = {
    "POST auth/login": () => json({ access_token: "t", token_type: "bearer" }),
    "GET me/": () =>
      json({
        id: "a1", email: "desk@example.com", role_rank: 30, role_name: "admin", permissions: PERMISSIONS,
        role_ranks: { viewer: 10, editor: 20, admin: 30 }, administrator_rank: 30, module_ranks: {},
      }),
    "GET access/model": () => json({ roles: RUNGS, permissions: [], modules: [BILLING] }),
    ...Object.fromEntries(["u1", "u2", "g1"].map((id) => [
      `GET access/subjects/${id}`,
      () => json({ subject_id: id, via: [], permissions: [], module_roles: [] }),
    ])),
    "GET users/u1": () => json(account("u1", "kim@example.com")),
    "GET users/u2": () => json(account("u2", "robin@example.com")),
    "GET groups/g1": () => json(row("g1", { name: "Finance", description: "", member_count: 1 })),
    "GET groups/g1/members": () =>
      json(page([row("m1", { group_id: "g1", user_id: "u1", email: "kim@example.com" })])),
    "GET access/grants": () => json(page([row("p1", { subject_id: "g1", permission: "notes.export" })])),
    ...answers,
  };
  vi.stubGlobal(
    "fetch",
    vi.fn<typeof fetch>(async (input) => {
      const request = input as Request;
      const name = `${request.method} ${new URL(request.url).pathname.replace("/api/v1/", "")}`;
      return known[name]?.(request) ?? json(page([]));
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
  return router;
}

const heading = (name: string) => screen.findByRole("heading", { level: 1, name });
const dialog = () => within(screen.getByRole("dialog"));
const confirm = (name: string) => fireEvent.click(dialog().getByRole("button", { name }));
const closed = () => waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
/** Choose *name* behind "More actions" of the page, or of the row that holds *text*. */
async function more(name: string, text?: string) {
  const place = text === undefined ? screen : within((await screen.findByText(text)).closest("tr")!);
  fireEvent.click((await place.findAllByRole("button", { name: /actions/i }))[0]!);
  fireEvent.click(await screen.findByRole("menuitem", { name }));
}

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  window.localStorage.clear();
});

describe("a refused action of the user page", () => {
  it("says at the field what the new password needs, and keeps what was typed", async () => {
    openAt("/admin/users/u1", {
      "POST users/u1/reset-password": async (request) =>
        ((await request.clone().json()) as { password: string }).password.length < 12
          ? refusal(422, "weak_password", "Weak password: must be at least 12 characters.")
          : json(account("u1", "kim@example.com")),
    });
    await heading("kim@example.com");
    fireEvent.click(screen.getByRole("button", { name: "Reset password" }));
    const field = () => dialog().getByLabelText("New password");
    fireEvent.change(field(), { target: { value: "Welcome1" } });
    confirm("Reset password");

    expect(await dialog().findByRole("alert")).toHaveTextContent("must be at least 12 characters");
    expect(field()).toHaveAccessibleDescription(/at least 12 characters/);
    expect(field()).toHaveValue("Welcome1");
    fireEvent.change(field(), { target: { value: "Welcome1-and-longer" } });
    confirm("Reset password");
    await closed();
  });

  it("says in the question why, until it is asked again", async () => {
    let answer: (response: Response) => void = () => {};
    let asked = 0;
    openAt("/admin/users/u1", {
      "POST users/u1/deactivate": () => {
        asked += 1;
        if (asked === 1) return refusal(409, "last_admin_protected", "Promote another administrator first.");
        return new Promise<Response>((resolve) => (answer = resolve));
      },
    });
    await heading("kim@example.com");
    await more("Deactivate");
    confirm("Deactivate");
    expect(await dialog().findByRole("alert")).toHaveTextContent("Promote another administrator first.");

    confirm("Cancel");
    await more("Deactivate");
    expect(dialog().queryByRole("alert")).not.toBeInTheDocument();
    confirm("Deactivate");
    await waitFor(() => expect(asked).toBe(2));
    answer(refusal(403, "permission_denied"));
    expect(await dialog().findByRole("alert")).toHaveTextContent("You do not have permission to do this.");

    confirm("Deactivate");
    await waitFor(() => expect(asked).toBe(3));
    expect(dialog().queryByRole("alert")).not.toBeInTheDocument();
    answer(json(account("u1", "kim@example.com", { is_active: false })));
    await closed();
  });

  it("closes the question when somebody else changed the user, and shows the user as it is now", async () => {
    let now = { version: 1, role: 20 };
    openAt("/admin/users/u1", {
      "GET users/u1": () => json(account("u1", "kim@example.com", now)),
      "PATCH users/u1": async (request) => {
        const change = (await request.clone().json()) as { version: number; role: number };
        if (change.version !== now.version) return refusal(409, "stale_data");
        now = { version: now.version + 1, role: change.role };
        return json(account("u1", "kim@example.com", now));
      },
    });
    await heading("kim@example.com");
    const role = async () => (await screen.findByText("Role")).parentElement;
    expect(await role()).toHaveTextContent("Editor");
    await more("Make viewer");
    now = { version: 2, role: 30 };
    confirm("Confirm");

    expect(await screen.findByText(/changed by someone else/)).toBeInTheDocument();
    await closed();
    await waitFor(async () => expect(await role()).toHaveTextContent("Admin"));
    await more("Make viewer");
    confirm("Confirm");
    await waitFor(async () => expect(await role()).toHaveTextContent("Viewer"));
  });

  it("does not say it about another user", async () => {
    let answer: (response: Response) => void = () => {};
    const router = openAt("/admin/users/u1", {
      "POST users/u1/deactivate": () => new Promise<Response>((resolve) => (answer = resolve)),
    });
    await heading("kim@example.com");
    await more("Deactivate");
    confirm("Deactivate");
    await act(() => router.navigate({ to: "/admin/users/$userId", params: { userId: "u2" } }));
    await heading("robin@example.com");
    await more("Deactivate");
    await act(async () => answer(refusal(409, "last_admin_protected", "Promote another administrator first.")));

    expect(dialog().getByRole("button", { name: "Deactivate" })).toBeEnabled();
    expect(dialog().queryByRole("alert")).not.toBeInTheDocument();
  });
});

describe("a refused action of the group page", () => {
  it.each([
    ["Delete group", undefined, "DELETE groups/g1"],
    ["Remove", "kim@example.com", "DELETE groups/g1/members/u1"],
    ["Revoke", "notes.export", "DELETE access/grants/p1"],
  ])("%s says in the question why", async (action, text, request) => {
    openAt("/admin/groups/g1", { [request]: () => refusal(403, "permission_denied") });
    await heading("Finance");
    await more(action, text);
    confirm(action);
    expect(await dialog().findByRole("alert")).toHaveTextContent("You do not have permission to do this.");
  });

  it("closes the question about a member who is gone already, and shows who is left", async () => {
    let members = [row("m1", { group_id: "g1", user_id: "u1", email: "kim@example.com" })];
    openAt("/admin/groups/g1", {
      "GET groups/g1/members": () => json(page(members)),
      "DELETE groups/g1/members/u1": () => refusal(404, "not_found"),
    });
    await heading("Finance");
    await more("Remove", "kim@example.com");
    members = [];
    confirm("Remove");

    expect(await screen.findByText("This item could not be found.")).toBeInTheDocument();
    await closed();
    await waitFor(() => expect(screen.queryByText("kim@example.com")).not.toBeInTheDocument());
  });
});

it("a refused role in one module is said in its question", async () => {
  openAt("/admin/users/u1", {
    "PUT access/subjects/u1/module-roles/billing": () => refusal(403, "exceeds_own_authority"),
  });
  await heading("kim@example.com");
  fireEvent.click(await screen.findByRole("radio", { name: /^admin/i }));
  confirm("Confirm");
  expect(await dialog().findByRole("alert")).toHaveTextContent(/what you hold yourself/);
});

it.each([["admin", "in its question"], ["editor", "without a question"]])(
  "the server's own words say why a module takes no %s, %s",
  async (role) => {
    openAt("/admin/users/u1", {
      "PUT access/subjects/u1/module-roles/billing": () =>
        refusal(400, "validation_failed", "module 'billing' has not opted into per-module role assignment"),
    });
    await heading("kim@example.com");
    fireEvent.click(await screen.findByRole("radio", { name: new RegExp(`^${role}`, "i") }));
    if (role === "admin") confirm("Confirm");
    const place = role === "admin" ? dialog() : screen;
    expect(await place.findByRole("alert")).toHaveTextContent("has not opted into per-module role assignment");
  },
);

it.each([
  ["user", "/admin/users/u1", "kim@example.com", "Deactivate", "POST users/u1/deactivate"],
  ["group", "/admin/groups/g1", "Finance", "Delete group", "DELETE groups/g1"],
  ["module role", "/admin/users/u1", "kim@example.com", "Confirm", "PUT access/subjects/u1/module-roles/billing"],
])("a refusal is still said after leaving the page (%s)", async (_, path, name, action, request) => {
  let answer: ((response: Response) => void) | undefined;
  const router = openAt(path, { [request]: () => new Promise<Response>((resolve) => (answer = resolve)) });
  await heading(name);
  if (action === "Confirm") fireEvent.click(await screen.findByRole("radio", { name: /^admin/i }));
  else await more(action);
  confirm(action);
  await waitFor(() => expect(answer).toBeDefined());
  await act(() => router.navigate({ to: "/" }));
  await heading("Notes");
  await act(async () => answer!(refusal(403, "permission_denied")));
  expect(await screen.findByText("You do not have permission to do this.")).toBeInTheDocument();
});
