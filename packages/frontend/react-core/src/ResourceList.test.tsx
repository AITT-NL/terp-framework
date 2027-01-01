// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { useEffect } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { AppearanceProvider } from "./appearance";
import { Link } from "./typography";
import { NavLinkContext } from "./navLink";
import { Authorized } from "./Authorized";
import { ResourceList } from "./ResourceList";
import type { ResourceListProps } from "./ResourceList";
import { ApiError } from "./unwrap";
import { TerpProvider, useAuth } from "./TerpProvider";
import type { Resource } from "./useResource";

function jsonResponse(body: unknown): Response {
  return new Response(JSON.stringify(body), {
    status: 200,
    headers: { "content-type": "application/json" },
  });
}

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

function LogInOnMount() {
  const auth = useAuth();
  useEffect(() => {
    void auth.login({ email: "editor@example.com", password: "pw" });
  }, []);
  return null;
}

function sessionFetch(user: object) {
  return vi.fn<typeof fetch>(async (input) => {
    const url = (input as Request).url;
    if (url.endsWith("/api/v1/auth/login")) {
      return jsonResponse({ access_token: "t", token_type: "bearer" });
    }
    return jsonResponse({ id: "1", email: "someone@example.com", role_name: "someone", ...user });
  });
}

function editorFetch() {
  return sessionFetch({ role_rank: 20 });
}

function Who() {
  return <p>{useAuth().currentUser()?.email}</p>;
}

type Row = { id: string; label: string };

function fakeResource(overrides: Partial<Resource<Row, string>> = {}): Resource<Row, string> {
  return {
    items: [],
    loading: false,
    error: null,
    cause: null,
    reload: async () => {},
    create: async () => {},
    mutate: async (operation) => {
      await operation();
    },
    ...overrides,
  };
}

function deferred() {
  let resolve!: () => void;
  let reject!: (reason: unknown) => void;
  const promise = new Promise<void>((yes, no) => {
    resolve = yes;
    reject = no;
  });
  return { promise, resolve, reject };
}

async function createForm(create: Resource<Row, string>["create"]) {
  vi.stubGlobal("fetch", editorFetch());
  render(
    <TerpProvider baseUrl="https://api.test">
      <LogInOnMount />
      <ResourceList
        resource={fakeResource({ create })}
        createPlaceholder="New thing"
        renderItem={(row) => <strong>{row.label}</strong>}
      />
    </TerpProvider>,
  );
  const input = await screen.findByPlaceholderText("New thing");
  return { input, button: screen.getByRole("button", { name: "Add" }), form: input.closest("form")! };
}

describe("ResourceList", () => {
  it("uses visible itemLabel text only when asked and never changes the full name", () => {
    const resource = fakeResource({ items: [{ id: "private", label: "Één van Twee" }] });
    const display = (listMarker: "auto" | "number" | "plain") => (
      <AppearanceProvider appearance={{ composition: "gallery", listMarker }}>
        <ResourceList resource={resource} itemLabel={row => row.label} renderItem={row => row.label} />
      </AppearanceProvider>
    );
    const { rerender } = render(display("auto"));
    expect(screen.getByText("ÉT")).toHaveAttribute("aria-hidden", "true");
    rerender(display("number"));
    expect(screen.getByText("01")).toHaveAttribute("aria-hidden", "true");
    rerender(display("plain"));
    expect(screen.getByRole("listitem").textContent).toBe("Één van Twee");
  });

  it("only delegates to a leading record link when requested, leaving secondary actions independent", () => {
    const navigate = vi.fn();
    const item = { id: "1", label: "Report" };
    const view = (recordLinks: boolean) => (
      <NavLinkContext.Provider value={({ to, children }) => (
        <a href={to} onClick={event => { event.preventDefault(); navigate(to); }}>{children}</a>
      )}>
        <ResourceList resource={fakeResource({ items: [item] })} recordLinks={recordLinks}
          renderItem={row => <><Link to="/reports/1">{row.label}</Link><Link to="/help">Help</Link></>} />
      </NavLinkContext.Provider>
    );
    const { rerender } = render(view(false));
    fireEvent.click(screen.getByRole("listitem"));
    expect(navigate).not.toHaveBeenCalled();
    rerender(view(true));
    fireEvent.click(screen.getByRole("listitem"));
    fireEvent.click(screen.getByRole("link", { name: "Help" }));
    expect(navigate.mock.calls).toEqual([["/reports/1"], ["/help"]]);
  });

  it("submits once while pending, then permits the next create after success", async () => {
    const pending = deferred();
    const create = vi.fn().mockReturnValueOnce(pending.promise).mockResolvedValue(undefined);
    const { input, button, form } = await createForm(create);
    fireEvent.change(input, { target: { value: "Beta" } });

    // Repeated submit events cover Enter as well as a click: disabling the button alone
    // is not a guard on the form's handler.
    act(() => {
      fireEvent.submit(form);
      fireEvent.submit(form);
    });
    expect(create).toHaveBeenCalledExactlyOnceWith("Beta");
    expect(button).toBeDisabled();
    expect(button).toHaveAttribute("aria-busy", "true");
    expect(input).toBeEnabled();

    await act(async () => { pending.resolve(); });
    expect(input).toHaveValue("");
    expect(button).toBeEnabled();
    fireEvent.change(input, { target: { value: "Gamma" } });
    fireEvent.click(button);
    await waitFor(() => expect(create).toHaveBeenNthCalledWith(2, "Gamma"));
    await waitFor(() => expect(input).toHaveValue(""));
  });

  it("retains the draft and allows retry after a refused pending create", async () => {
    const pending = deferred();
    const create = vi.fn().mockReturnValueOnce(pending.promise).mockResolvedValue(undefined);
    const { input, button, form } = await createForm(create);
    fireEvent.change(input, { target: { value: "Beta" } });
    button.focus();
    fireEvent.submit(form);
    // A browser takes the focus from a button that is switched off; jsdom does not.
    button.blur();

    await act(async () => { pending.reject(new Error("Refused")); });
    expect(input).toHaveValue("Beta");
    expect(button).toBeEnabled();
    expect(button).toHaveFocus();
    fireEvent.click(button);
    await waitFor(() => expect(create).toHaveBeenNthCalledWith(2, "Beta"));
    await waitFor(() => expect(input).toHaveValue(""));
  });

  it.each(["Gamma", "Beta"])(
    "preserves a draft edited during the pending save, ending at %s",
    async (nextDraft) => {
      const pending = deferred();
      const create = vi.fn().mockReturnValue(pending.promise);
      const { input, button, form } = await createForm(create);
      fireEvent.change(input, { target: { value: "Beta" } });
      fireEvent.submit(form);
      fireEvent.change(input, { target: { value: "Changed while saving" } });
      fireEvent.change(input, { target: { value: nextDraft } });

      await act(async () => { pending.resolve(); });
      expect(input).toHaveValue(nextDraft);
      expect(button).toBeEnabled();
      expect(create).toHaveBeenCalledExactlyOnceWith("Beta");
    },
  );

  it("does not submit a whitespace-only draft", async () => {
    const create = vi.fn();
    const { input, button, form } = await createForm(create);
    fireEvent.change(input, { target: { value: "   " } });
    fireEvent.submit(form);
    expect(create).not.toHaveBeenCalled();
    expect(button).toBeEnabled();
  });

  it("renders rows and a write-gated create form for a writer, and creates on submit", async () => {
    vi.stubGlobal("fetch", editorFetch());
    const create = vi.fn(async () => {});
    const resource = fakeResource({ items: [{ id: "a", label: "Alpha" }], create });

    render(
      <TerpProvider baseUrl="https://api.test">
        <LogInOnMount />
        <ResourceList
          title="Things"
          resource={resource}
          createPlaceholder="New thing"
          renderItem={(row) => <strong>{row.label}</strong>}
        />
      </TerpProvider>,
    );

    expect(screen.getByRole("heading", { name: "Things" })).toBeInTheDocument();
    expect(screen.getByText("Alpha")).toBeInTheDocument();
    // The create form appears once the editor session loads (it is write-gated by ResourceList).
    await waitFor(() => expect(screen.getByPlaceholderText("New thing")).toBeInTheDocument());

    fireEvent.change(screen.getByPlaceholderText("New thing"), { target: { value: "Beta" } });
    fireEvent.click(screen.getByRole("button", { name: "Add" }));
    await waitFor(() => expect(create).toHaveBeenCalledWith("Beta"));
  });

  it("hides the create form when the resource is read-only (no createPlaceholder)", () => {
    const resource = fakeResource({ items: [], loading: false });
    render(
      <TerpProvider baseUrl="https://api.test">
        <ResourceList title="Empty" resource={resource} renderItem={(row) => <span>{row.label}</span>} />
      </TerpProvider>,
    );
    expect(screen.getByText("Nothing here yet.")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Add" })).not.toBeInTheDocument();
  });

  it("surfaces the resource error as an alert", () => {
    const resource = fakeResource({ error: "boom" });
    render(
      <TerpProvider baseUrl="https://api.test">
        <ResourceList title="Errored" resource={resource} renderItem={(row) => <span>{row.label}</span>} />
      </TerpProvider>,
    );
    expect(screen.getByRole("alert")).toHaveTextContent("boom");
  });

  it("prefers the mapped copy for the failure's stable code over the raw message", () => {
    const resource = fakeResource({
      error: "permission denied for tenant",
      cause: new ApiError("permission denied for tenant", {
        code: "permission_denied",
        status: 403,
      }),
    });
    render(
      <TerpProvider baseUrl="https://api.test">
        <ResourceList title="Errored" resource={resource} renderItem={(row) => <span>{row.label}</span>} />
      </TerpProvider>,
    );
    expect(screen.getByRole("alert")).toHaveTextContent(
      "You do not have permission to do this.",
    );
    expect(screen.queryByText("permission denied for tenant")).not.toBeInTheDocument();
  });

  it("says that a change was saved when only the read after it failed, and reads again on request", () => {
    const reload = vi.fn(async () => {});
    const create = vi.fn(async () => {});
    const resource = fakeResource({
      items: [{ id: "1", label: "First" }], error: "Failed to fetch", afterWrite: "refresh_failed", reload, create,
    });
    render(
      <TerpProvider baseUrl="https://api.test">
        <ResourceList resource={resource} renderItem={(row) => <span>{row.label}</span>} />
      </TerpProvider>,
    );
    const alert = screen.getByRole("alert");
    expect(alert).toHaveTextContent(/^Your change was saved, but the list could not be refreshed\.$/);
    expect(screen.queryByText(/Failed to fetch/)).not.toBeInTheDocument();
    expect(screen.getByText("First")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Refresh the list" }));
    expect(reload).toHaveBeenCalledTimes(1);
    expect(create).not.toHaveBeenCalled();
  });

  it("adds the reason of a failed read when there is copy for its code", () => {
    const resource = fakeResource({
      error: "permission denied for tenant",
      cause: new ApiError("permission denied for tenant", { code: "permission_denied", status: 403 }),
      afterWrite: "refresh_failed",
    });
    render(
      <TerpProvider baseUrl="https://api.test">
        <ResourceList resource={resource} renderItem={(row) => <span>{row.label}</span>} />
      </TerpProvider>,
    );
    expect(screen.getByRole("alert")).toHaveTextContent(
      "Your change was saved, but the list could not be refreshed. You do not have permission to do this.",
    );
  });

  it("offers no refresh for an error that is not about the read after a write", () => {
    render(
      <TerpProvider baseUrl="https://api.test">
        <ResourceList resource={fakeResource({ error: "boom" })} renderItem={(row) => <span>{row.label}</span>} />
      </TerpProvider>,
    );
    expect(screen.queryByRole("button", { name: "Refresh the list" })).not.toBeInTheDocument();
    expect(screen.queryByRole("status")).not.toBeInTheDocument();
  });

  it("confirms a save whose row is not in the list yet", () => {
    const resource = fakeResource({
      items: [{ id: "1", label: "First" }], loading: true, afterWrite: "refreshing",
    });
    render(
      <TerpProvider baseUrl="https://api.test">
        <ResourceList resource={resource} renderItem={(row) => <span>{row.label}</span>} />
      </TerpProvider>,
    );
    expect(screen.getByRole("status")).toHaveTextContent(/^Saved$/);
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("keeps the typed draft when a create fails, so the user can retry", async () => {
    vi.stubGlobal("fetch", editorFetch());
    const create = vi.fn(async () => {
      throw new Error("Nope.");
    });
    const resource = fakeResource({ error: "Nope.", create });

    render(
      <TerpProvider baseUrl="https://api.test">
        <LogInOnMount />
        <ResourceList
          title="Things"
          resource={resource}
          createPlaceholder="New thing"
          renderItem={(row) => <strong>{row.label}</strong>}
        />
      </TerpProvider>,
    );

    await waitFor(() => expect(screen.getByPlaceholderText("New thing")).toBeInTheDocument());
    fireEvent.change(screen.getByPlaceholderText("New thing"), { target: { value: "Beta" } });
    fireEvent.click(screen.getByRole("button", { name: "Add" }));
    await waitFor(() => expect(create).toHaveBeenCalledWith("Beta"));

    // A failed create is not swallowed: the error shows and the draft is kept for a retry.
    expect(screen.getByText("Nope.")).toBeInTheDocument();
    expect(screen.getByPlaceholderText("New thing")).toHaveValue("Beta");
  });

  it("renders a custom create form via renderCreate (write-gated), not the default single-field form", async () => {
    vi.stubGlobal("fetch", editorFetch());
    const resource = fakeResource({ items: [] });

    render(
      <TerpProvider baseUrl="https://api.test">
        <LogInOnMount />
        <ResourceList
          title="Things"
          resource={resource}
          renderCreate={() => <span>custom-create-form</span>}
          renderItem={(row) => <span>{row.label}</span>}
        />
      </TerpProvider>,
    );

    // The custom form appears once the writer session loads (ResourceList still applies the gate).
    await waitFor(() => expect(screen.getByText("custom-create-form")).toBeInTheDocument());
    // The default single-field "Add" form is not rendered when renderCreate is supplied.
    expect(screen.queryByRole("button", { name: "Add" })).not.toBeInTheDocument();
  });

  // The same question as <Authorized>: the rank somebody has in the module, the action and the permission.
  const editor = { role_rank: 20 };
  const editorInThings = { role_rank: 10, module_ranks: { things: 20 } };
  const adminInThings = { role_rank: 10, module_ranks: { things: 30 } };
  const approver = { ...editor, permissions: ["things.approve"] };
  type Asks = Pick<ResourceListProps<Row>, "module" | "action" | "permission">;
  const cases: { who: string; user: object; asks: Asks; shown: boolean }[] = [
    { who: "somebody who edits in its module", user: editorInThings, asks: { module: "things" }, shown: true },
    { who: "somebody who edits in another module", user: editorInThings, asks: { module: "others" }, shown: false },
    { who: "an editor of the app", user: editor, asks: { module: "things" }, shown: true },
    { who: "an editor, where an admin writes", user: editor, asks: { module: "things", action: "admin" }, shown: false },
    { who: "an admin of its module, where an admin writes", user: adminInThings, asks: { module: "things", action: "admin" }, shown: true },
    { who: "an editor without its permission", user: editor, asks: { permission: "things.approve" }, shown: false },
    { who: "an editor with its permission", user: approver, asks: { permission: "things.approve" }, shown: true },
    { who: "a viewer with its permission", user: { ...approver, role_rank: 10 }, asks: { permission: "things.approve" }, shown: false },
  ];
  it.each(cases)("asks for the right it is given: $who", async ({ user, asks, shown }) => {
    vi.stubGlobal("fetch", sessionFetch(user));
    const list = { resource: fakeResource({ items: [{ id: "1", label: "Alpha" }] }), renderItem: () => null, ...asks };
    render(
      <TerpProvider baseUrl="https://api.test">
        <LogInOnMount />
        <Who />
        <ResourceList {...list} createPlaceholder="New thing" />
        <ResourceList {...list} renderCreate={() => <span>custom form</span>} />
        <ResourceList {...list} renderActions={() => <span>archive</span>} />
      </TerpProvider>,
    );
    await screen.findByText("someone@example.com");
    expect({
      form: screen.queryByPlaceholderText("New thing") !== null,
      custom: screen.queryByText("custom form") !== null,
      row: screen.queryByText("archive") !== null,
    }).toEqual({ form: shown, custom: shown, row: shown });
  });

  // A list that is given nothing, as before.
  it.each([
    { who: "an editor", user: { role_rank: 20 }, form: true, admin: false, module: true },
    { who: "a viewer who edits in the module", user: { role_rank: 10, module_ranks: { things: 20 } }, form: false, admin: false, module: true },
  ])("asks for the app-wide role only, for $who", async ({ user, form, admin, module }) => {
    vi.stubGlobal("fetch", sessionFetch(user));
    render(
      <TerpProvider baseUrl="https://api.test">
        <LogInOnMount />
        <Who />
        <ResourceList
          resource={fakeResource({ items: [{ id: "1", label: "Alpha" }] })}
          renderCreate={() => <span>create</span>}
          renderActions={() => (
            <>
              <span>archive</span>
              <Authorized action="admin"><span>remove</span></Authorized>
            </>
          )}
          renderItem={() => <Authorized action="write" module="things"><span>edit</span></Authorized>}
        />
      </TerpProvider>,
    );
    await screen.findByText("someone@example.com");
    const shown = (text: string) => screen.queryByText(text) !== null;
    expect({ form: shown("create"), row: shown("archive"), admin: shown("remove"), module: shown("edit") }).toEqual({
      form, row: form, admin, module,
    });
  });
});
