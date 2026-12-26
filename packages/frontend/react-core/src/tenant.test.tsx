// @vitest-environment jsdom
/** Where somebody works, in an app with tenants: named on each request, chosen, kept (ADR 0284). */
import { RouterProvider, createMemoryHistory } from "@tanstack/react-router";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { StrictMode, useEffect, useState } from "react";
import type { ReactNode } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { ModuleManifest, TerpClient } from "@terpjs/contract";

import { rankIn } from "./capabilities";
import { LOCALE_NL, LocaleProvider } from "./locale";
import { Page } from "./Page";
import { RequireAuth } from "./RequireAuth";
import { buildAppRouter } from "./router";
import { createAuthClient } from "./createAuthClient";
import { forgetTenant, rememberedTenant, rememberTenant, stayInTenant } from "./tenant";
import { TerpProvider, useAuth, useTenant, useTerpClient } from "./TerpProvider";
import { UserMenu } from "./UserMenu";

const NORTH = { id: "t-north", name: "North" };
const SOUTH = { id: "t-south", name: "South" };

const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json" } });
const page = (items: unknown[], total = items.length) => ({ items, total, skip: 0, limit: 20 });

/** A server where the caller has *roles* in some tenants, by the rules of the real one. */
class Server {
  asked: { name: string; tenant: string | null; token: string | null }[] = [];
  /** What a path answers in place of the usual. */
  answers: Record<string, (request: Request) => Response | Promise<Response>> = {};
  signedInAtStart = false;

  constructor(
    public belongs: (typeof NORTH)[],
    public role: { role_rank: number; role_name: string } = { role_rank: 10, role_name: "viewer" },
  ) {}

  where(request: Request) {
    const named = request.headers.get("Terp-Tenant");
    if (named !== null) return this.belongs.find((one) => one.id === named) ?? null;
    return this.belongs.length === 1 ? this.belongs[0] : null;
  }

  me(request: Request) {
    const at = this.where(request);
    return {
      id: "u1", email: "ann@example.com", ...this.role, permissions: [],
      role_ranks: { viewer: 10, editor: 20, admin: 30 },
      tenancy: {
        current: at && { ...at, role_name: "editor" },
        several: this.belongs.length > 1,
        module_ranks: { notes: at ? 20 : 0 },
      },
    };
  }

  fetch = async (input: RequestInfo | URL): Promise<Response> => {
    const request = input as Request;
    const name = `${request.method} ${new URL(request.url).pathname.replace("/api/v1/", "")}`;
    const tenant = request.headers.get("Terp-Tenant");
    this.asked.push({ name, tenant, token: request.headers.get("Authorization") });
    if (this.answers[name]) return this.answers[name](request);
    if (name === "POST auth/login") return json({ access_token: "t1", token_type: "bearer" });
    if (name === "POST auth/logout") return new Response(null, { status: 204 });
    if (name === "POST auth/refresh") {
      return this.signedInAtStart ? json({ access_token: "t1", token_type: "bearer" }) : json({}, 401);
    }
    if (name === "GET me/") return json(this.me(request));
    if (name === "GET tenancy/mine") return json(page(this.belongs));
    return json(page([]));
  };

  of(name: string) {
    return this.asked.filter((one) => one.name === name);
  }
}

function stub(server: Server): Server {
  vi.stubGlobal("fetch", vi.fn<typeof fetch>(server.fetch));
  return server;
}

/** Hold every answer about who is signed in; each is given by calling it, in the order that is wanted. */
function hold(server: Server) {
  const held: ((status?: number) => void)[] = [];
  server.answers["GET me/"] = (request) =>
    new Promise((done) => {
      held.push((status = 200) => done(json(status === 200 ? server.me(request) : {}, status)));
    });
  return held;
}
const settle = () => new Promise((done) => setTimeout(done, 20));

/** Catch where the page would go; jsdom goes nowhere. */
function catchNavigation() {
  const assign = vi.fn();
  vi.spyOn(window, "location", "get").mockReturnValue({
    ...window.location, assign, pathname: "/", search: "",
  } as unknown as Location);
  return assign;
}

let tenant: ReturnType<typeof useTenant>;
let auth: ReturnType<typeof useAuth>;
let client: TerpClient;
function SignIn() {
  tenant = useTenant();
  auth = useAuth();
  client = useTerpClient();
  useEffect(() => {
    void auth.login({ email: "ann@example.com", password: "pw" });
  }, []);
  return null;
}

function Peek() {
  return <p>works in {useTenant().current?.name ?? "nothing"}</p>;
}

/** A screen that keeps what it read when it opened, as most do. */
function Rows() {
  const { current } = useTenant();
  const [rows] = useState(current?.name);
  return <p>rows of {rows} under {current?.name}</p>;
}

function show(children: ReactNode = <Peek />) {
  return render(
    <TerpProvider baseUrl="https://api.test">
      <SignIn />
      {children}
    </TerpProvider>,
  );
}

beforeEach(() => {
  window.localStorage.clear();
  window.sessionStorage.clear();
});
afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

describe("what a tab remembers", () => {
  it("keeps its own choice, and a new tab starts with the last one", () => {
    rememberTenant("a");
    // Another tab, which shares the one store and not the other, chooses something else.
    window.localStorage.setItem("terp.tenant", "b");
    expect(rememberedTenant()).toBe("a");
    window.sessionStorage.clear();
    expect(rememberedTenant()).toBe("b");
    forgetTenant(null);
    expect(rememberedTenant()).toBeNull();
  });

  it("asks when its own is gone, whatever another tab chose last", () => {
    rememberTenant("a");
    window.localStorage.setItem("terp.tenant", "b");
    forgetTenant("a");
    expect(rememberedTenant()).toBeNull();
    window.sessionStorage.clear();
    expect(rememberedTenant()).toBe("b");
    // Also a tab that could not keep its own before.
    forgetTenant("a");
    expect(rememberedTenant()).toBeNull();
    expect(window.localStorage.getItem("terp.tenant")).toBe("b");
    // And one that chose something else by now keeps that.
    rememberTenant("c");
    forgetTenant("a");
    expect(rememberedTenant()).toBe("c");
  });

  it("stays where it is when it made no choice, and leaves the last choice alone", () => {
    stayInTenant("a");
    expect([window.sessionStorage.getItem("terp.tenant"), window.localStorage.getItem("terp.tenant")]).toEqual(["a", "a"]);
    window.localStorage.setItem("terp.tenant", "b");
    stayInTenant("a");
    expect([window.sessionStorage.getItem("terp.tenant"), window.localStorage.getItem("terp.tenant")]).toEqual(["a", "b"]);
  });

  it("does without in a browser that refuses to keep anything", () => {
    for (const method of ["getItem", "setItem", "removeItem"] as const) {
      vi.spyOn(Storage.prototype, method).mockImplementation(() => {
        throw new DOMException("refused");
      });
    }
    expect(rememberedTenant()).toBeNull();
    expect(rememberTenant("a")).toBe(false);
    stayInTenant("a");
    forgetTenant(null);
    vi.restoreAllMocks();
    vi.spyOn(window, "sessionStorage", "get").mockImplementation(() => {
      throw new DOMException("refused");
    });
    window.localStorage.setItem("terp.tenant", "b");
    expect(rememberedTenant()).toBe("b");
  });
});

describe("the tenant on each request", () => {
  it("is the only one somebody has, named from then on", async () => {
    const server = stub(new Server([NORTH]));
    show();
    await screen.findByText("works in North");
    expect(tenant).toMatchObject({ enabled: true, several: false, current: { id: "t-north" } });
    expect(server.of("GET me/")).toEqual([{ name: "GET me/", tenant: null, token: "Bearer t1" }]);

    // They are added to a second one: this tab goes on where it was.
    server.belongs.push(SOUTH);
    await client.GET("/api/v1/users/", {});
    expect(server.of("GET users/")[0].tenant).toBe("t-north");
    expect(rememberedTenant()).toBe("t-north");
  });

  it("is not named to sign in, to refresh or to sign out", async () => {
    rememberTenant("t-north");
    const server = stub(new Server([NORTH, SOUTH]));
    show();
    await screen.findByText("works in North");
    await auth.logout();
    for (const name of ["POST auth/refresh", "POST auth/login", "POST auth/logout"]) {
      expect(server.of(name).map((one) => one.tenant), name).toEqual([null]);
    }
    expect(server.of("GET me/")[0].tenant).toBe("t-north");
  });

  it("is the same one when a request is sent again after a refresh, and a refusal then counts", async () => {
    const server = stub(new Server([NORTH, SOUTH]));
    let now = "t-north";
    const refused = vi.fn();
    const one = createAuthClient("https://api.test", () => "t1", {
      getTenant: () => now,
      refreshAccessToken: async () => {
        now = "t-south"; // Chosen while the token is renewed.
        return "t2";
      },
      onTenantRefused: refused,
    });
    server.answers["GET users/"] = (request) =>
      request.headers.get("Authorization") === "Bearer t2"
        ? json({ code: "not_a_member", detail: "no" }, 403)
        : json({}, 401);
    await one.GET("/api/v1/users/", {});
    expect(server.of("GET users/").map((sent) => sent.tenant)).toEqual(["t-north", "t-north"]);
    expect(refused).toHaveBeenCalledExactlyOnceWith("t-north");
  });

  it.each([
    ["does not know them", {}],
    ["has none", { tenancy: null }],
  ])("is nothing in an app whose server %s, also when one was kept", async (_what, tenancy) => {
    rememberTenant("t-north");
    const server = stub(new Server([]));
    server.answers["GET me/"] = () =>
      json({ id: "u1", email: "ann@example.com", role_rank: 10, role_name: "viewer", permissions: [], ...tenancy });
    show(
      <RequireAuth fallback="sign in">
        <Peek />
      </RequireAuth>,
    );
    await screen.findByText("works in nothing");
    expect(tenant).toMatchObject({ enabled: false, several: false, current: null });
    await client.GET("/api/v1/users/", {});
    expect(server.of("GET users/")[0].tenant).toBeNull();
    expect(rememberedTenant()).toBeNull();
    expect(server.of("GET tenancy/mine")).toEqual([]);
  });
});

describe("a tenant that is not theirs any more", () => {
  it("is forgotten when they come back, and the one they have left is used", async () => {
    rememberTenant("t-gone");
    const server = stub(new Server([SOUTH]));
    show();
    await screen.findByText("works in South");
    expect(server.of("GET me/").map((one) => one.tenant)).toEqual(["t-gone", null]);
    expect(rememberedTenant()).toBe("t-south");
  });

  it("asks once who they are, and starts again where they still belong", async () => {
    const server = stub(new Server([NORTH, SOUTH]));
    rememberTenant("t-north");
    show();
    await screen.findByText("works in North");
    const assign = catchNavigation();
    server.belongs = [SOUTH];
    server.answers["GET users/"] = () => json({ code: "not_a_member", detail: "no" }, 403);
    server.asked = [];
    const answers = await Promise.all([client.GET("/api/v1/users/", {}), client.GET("/api/v1/users/", {})]);
    // Whoever asked still reads the refusal itself.
    expect(answers.map((one) => (one.error as { code?: string }).code)).toEqual(["not_a_member", "not_a_member"]);
    await waitFor(() => expect(assign).toHaveBeenCalledExactlyOnceWith("/"));
    expect(server.of("GET me/").map((one) => one.tenant)).toEqual(["t-north", null]);
  });

  it.each([
    ["to choose when there are several left", [SOUTH, { id: "t-east", name: "East" }]],
    ["without one when there is none left", []],
  ])("starts again %s", async (_how, left) => {
    const server = stub(new Server([NORTH, SOUTH]));
    rememberTenant("t-north");
    show();
    await screen.findByText("works in North");
    const assign = catchNavigation();
    server.belongs = left;
    server.answers["GET users/"] = () => json({ code: "not_a_member", detail: "no" }, 403);
    await client.GET("/api/v1/users/", {});
    await waitFor(() => expect(assign).toHaveBeenCalledExactlyOnceWith("/"));
    expect(rememberedTenant()).toBeNull();
  });

  it("is named by every other request until the page starts again", async () => {
    const server = stub(new Server([NORTH, SOUTH]));
    rememberTenant("t-north");
    show();
    await screen.findByText("works in North");
    const assign = catchNavigation();
    server.belongs = [SOUTH];
    let answer = () => {};
    server.answers["GET me/"] = (request) => {
      if (request.headers.has("Terp-Tenant")) return json(server.me(request));
      return new Promise((done) => {
        answer = () => done(json(server.me(request)));
      });
    };
    const asked = tenant.refresh();
    await waitFor(() => expect(server.of("GET me/")).toHaveLength(3));
    await client.GET("/api/v1/users/", {});
    answer();
    await asked;
    await client.GET("/api/v1/users/", {});
    // Else a screen of the one would show rows of the other.
    expect(server.of("GET users/").map((one) => one.tenant)).toEqual(["t-north", "t-north"]);
    expect(assign).toHaveBeenCalledExactlyOnceWith("/");
  });

  it("is noticed also when the token had to be renewed for the question", async () => {
    const server = stub(new Server([NORTH, SOUTH]));
    rememberTenant("t-north");
    show();
    await screen.findByText("works in North");
    const assign = catchNavigation();
    server.belongs = [SOUTH];
    server.signedInAtStart = true;
    server.answers["GET me/"] = () => {
      delete server.answers["GET me/"];
      return json({}, 401);
    };
    await tenant.refresh();
    expect(assign).toHaveBeenCalledExactlyOnceWith("/");
  });

  it("is not asked about when it was left before the refusal came", async () => {
    const server = stub(new Server([NORTH, SOUTH]));
    vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => {
      throw new DOMException("full"); // So the choice is made without a reload.
    });
    show();
    await waitFor(() => expect(tenant.several).toBe(true));
    await tenant.choose("t-north");
    await screen.findByText("works in North");
    let refuse = () => {};
    server.answers["GET users/"] = () =>
      new Promise((done) => {
        refuse = () => done(json({ code: "not_a_member", detail: "no" }, 403));
      });
    const late = client.GET("/api/v1/users/", {});
    await waitFor(() => expect(server.of("GET users/")).toHaveLength(1));
    await tenant.choose("t-south");
    await screen.findByText("works in South");
    const before = server.of("GET me/").length;
    refuse();
    await late;
    expect(server.of("GET me/")).toHaveLength(before);
  });

  it("asks where they want to work when the server says that it has to be said", async () => {
    const server = stub(new Server([]));
    show(
      <RequireAuth fallback="sign in">
        <Peek />
      </RequireAuth>,
    );
    await screen.findByText("works in nothing");
    server.belongs = [SOUTH, { id: "t-east", name: "East" }];
    server.answers["GET users/"] = () => json({ code: "tenant_required", detail: "no" }, 403);
    await client.GET("/api/v1/users/", {});
    await screen.findByRole("button", { name: "East" });
  });

  it("changes nothing for somebody who signed out before the answer", async () => {
    const server = stub(new Server([NORTH, SOUTH]));
    rememberTenant("t-north");
    show();
    await screen.findByText("works in North");
    const assign = catchNavigation();
    server.belongs = [SOUTH];
    server.answers["GET users/"] = () => json({ code: "not_a_member", detail: "no" }, 403);
    await Promise.all([client.GET("/api/v1/users/", {}), auth.logout()]);
    await new Promise((done) => setTimeout(done, 20));
    expect(auth.currentUser()).toBeNull();
    expect(assign).not.toHaveBeenCalled();
  });

  it("starts again there too when they ask who they are for another reason", async () => {
    const server = stub(new Server([NORTH, SOUTH]));
    server.signedInAtStart = true;
    rememberTenant("t-north");
    show();
    await screen.findByText("works in North");
    const assign = catchNavigation();
    server.belongs = [SOUTH];
    await tenant.refresh();
    expect(assign).toHaveBeenCalledExactlyOnceWith("/");
    // Not a moment with the rows of the one under the name of the other.
    expect(screen.getByText("works in North")).toBeInTheDocument();
  });

  it("leaves nothing kept in an app without tenants", async () => {
    window.sessionStorage.setItem("terp.tenant", "t-north");
    window.localStorage.setItem("terp.tenant", "t-south");
    const server = stub(new Server([]));
    server.answers["GET me/"] = () =>
      json({ id: "u1", email: "ann@example.com", role_rank: 10, role_name: "viewer", permissions: [] });
    show();
    await waitFor(() => expect(auth.currentUser()).not.toBeNull());
    expect([window.sessionStorage.length, window.localStorage.length]).toEqual([0, 0]);
  });

  it("asks where to go on, also when another tab works somewhere", async () => {
    window.sessionStorage.setItem("terp.tenant", "t-north");
    window.localStorage.setItem("terp.tenant", "t-south");
    const server = stub(new Server([NORTH, SOUTH, { id: "t-east", name: "East" }]));
    show();
    await screen.findByText("works in North");
    const assign = catchNavigation();
    server.belongs = server.belongs.filter((one) => one !== NORTH);
    await tenant.refresh();
    expect(assign).toHaveBeenCalledExactlyOnceWith("/");
    cleanup();
    show();
    await waitFor(() => expect(auth.currentUser()).not.toBeNull());
    expect(tenant.current).toBeNull();
  });

  it("leaves another refusal alone", async () => {
    const server = stub(new Server([NORTH, SOUTH]));
    rememberTenant("t-north");
    show();
    await screen.findByText("works in North");
    for (const answer of [() => json({ code: "forbidden", detail: "no" }, 403), () => new Response("no", { status: 403 })]) {
      server.answers["GET users/"] = answer;
      server.asked = [];
      await client.GET("/api/v1/users/", {}).catch(() => undefined);
      expect(server.asked.map((one) => one.name)).toEqual(["GET users/"]);
    }
  });
});

describe("choosing one", () => {
  const inApp = (
    <RequireAuth fallback="sign in">
      <Peek />
    </RequireAuth>
  );

  it("comes first for somebody with several, and the app opens there without a reload", async () => {
    const server = stub(new Server([NORTH, SOUTH]));
    const assign = catchNavigation();
    show(inApp);
    await screen.findByRole("heading", { level: 1, name: "Where do you want to work?" });
    expect(screen.queryByText(/works in/)).not.toBeInTheDocument();
    expect(screen.queryByRole("searchbox")).not.toBeInTheDocument();
    fireEvent.click(await screen.findByRole("button", { name: "South" }));
    await screen.findByText("works in South");
    expect(server.of("GET me/").map((one) => one.tenant)).toEqual([null, "t-south"]);
    expect(assign).not.toHaveBeenCalled();
    expect(rememberedTenant()).toBe("t-south");
  });

  it("is not asked again in a tab that has the choice", async () => {
    rememberTenant("t-south");
    stub(new Server([NORTH, SOUTH]));
    show(inApp);
    await screen.findByText("works in South");
  });

  it("says so when they were taken out of it in the meantime", async () => {
    const server = stub(new Server([NORTH, SOUTH, { id: "t-east", name: "East" }]));
    show(inApp);
    const south = await screen.findByRole("button", { name: "South" });
    server.belongs = server.belongs.filter((one) => one !== SOUTH);
    fireEvent.click(south);
    expect(await screen.findByRole("alert")).toHaveTextContent(/no longer have access/);
    expect(rememberedTenant()).toBeNull();
    await waitFor(() => expect(screen.queryByRole("button", { name: "South" })).not.toBeInTheDocument());
    fireEvent.click(screen.getByRole("button", { name: "North" }));
    await screen.findByText("works in North");
  });

  it("goes on without when they were taken out of all of them", async () => {
    const server = stub(new Server([NORTH, SOUTH]));
    server.signedInAtStart = true;
    server.answers["GET tenancy/mine"] = () => {
      server.belongs = [];
      return json(page([]));
    };
    show(inApp);
    await screen.findByText("works in nothing");
  });

  it("can be tried again when the answer did not come", async () => {
    const server = stub(new Server([NORTH, SOUTH]));
    show(inApp);
    const south = await screen.findByRole("button", { name: "South" });
    server.answers["GET me/"] = () => json({ detail: "not now" }, 500);
    fireEvent.click(south);
    expect(await screen.findByRole("alert")).toHaveTextContent(/./);
    expect(rememberedTenant()).toBeNull();
    delete server.answers["GET me/"];
    fireEvent.click(screen.getByRole("button", { name: "South" }));
    await screen.findByText("works in South");
  });

  it("stands when an older question about who they are is answered later", async () => {
    const server = stub(new Server([NORTH, SOUTH]));
    show(inApp);
    const south = await screen.findByRole("button", { name: "South" });
    server.signedInAtStart = true;
    let answer = () => {};
    server.answers["GET me/"] = () =>
      new Promise((done) => {
        const at = { current: null, several: true, module_ranks: {} };
        answer = () => done(json({ id: "u1", email: "ann@example.com", role_rank: 10, role_name: "viewer", permissions: [], tenancy: at }));
      });
    const older = auth.refresh();
    await waitFor(() => expect(server.of("GET me/")).toHaveLength(2));
    delete server.answers["GET me/"];
    fireEvent.click(south);
    answer();
    await older;
    await screen.findByText("works in South");
    await auth.refresh();
    expect(screen.getByText("works in South")).toBeInTheDocument();
  });

  it("is asked once in development, where React does everything twice", async () => {
    const server = stub(new Server([NORTH, SOUTH]));
    server.signedInAtStart = true;
    render(
      <StrictMode>
        <TerpProvider baseUrl="https://api.test">{inApp}</TerpProvider>
      </StrictMode>,
    );
    fireEvent.click(await screen.findByRole("button", { name: "South" }));
    await screen.findByText("works in South");
    await new Promise((done) => setTimeout(done, 20));
    expect(screen.getByText("works in South")).toBeInTheDocument();
  });

  it("needs no reload for whoever signs in after somebody else", async () => {
    rememberTenant("t-north");
    const server = stub(new Server([NORTH]));
    show(inApp);
    await screen.findByText("works in North");
    await auth.logout();
    await screen.findByText("sign in");
    const assign = catchNavigation();
    server.belongs = [SOUTH, { id: "t-east", name: "East" }];
    void auth.login({ email: "bob@example.com", password: "pw" });
    fireEvent.click(await screen.findByRole("button", { name: "South" }));
    await screen.findByText("works in South");
    expect(assign).not.toHaveBeenCalled();
  });

  it("is the last one from then on, also for a new tab that would start in another", async () => {
    window.sessionStorage.setItem("terp.tenant", "t-gone");
    window.localStorage.setItem("terp.tenant", "t-south");
    stub(new Server([NORTH, SOUTH]));
    show(inApp);
    fireEvent.click(await screen.findByRole("button", { name: "North" }));
    await screen.findByText("works in North");
    expect(window.localStorage.getItem("terp.tenant")).toBe("t-north");
  });

  it("does not bring somebody back who signed out before the answer", async () => {
    const server = stub(new Server([NORTH]));
    show(inApp);
    await screen.findByText("works in North");
    let answer = () => {};
    server.answers["GET me/"] = (request) =>
      new Promise((done) => {
        answer = () => done(json(server.me(request)));
      });
    const asked = tenant.refresh();
    await waitFor(() => expect(server.of("GET me/")).toHaveLength(2));
    await auth.logout();
    answer();
    await asked;
    await screen.findByText("sign in");
    expect(auth.currentUser()).toBeNull();
  });

  it("does not bring somebody back whose token was being renewed when they signed out", async () => {
    const server = stub(new Server([NORTH]));
    show(inApp);
    await screen.findByText("works in North");
    let renew = () => {};
    server.answers["POST auth/refresh"] = () =>
      new Promise((done) => {
        renew = () => done(json({ access_token: "t2", token_type: "bearer" }));
      });
    const renewed = auth.refresh();
    await waitFor(() => expect(server.of("POST auth/refresh")).toHaveLength(2));
    await auth.logout();
    server.asked = [];
    renew();
    expect(await renewed).toBeNull();
    await settle();
    expect(server.asked).toEqual([]);
    expect(screen.getByText("sign in")).toBeInTheDocument();
  });

  it("does not use the renewal of the session before for the next one", async () => {
    const server = stub(new Server([NORTH]));
    show(inApp);
    await screen.findByText("works in North");
    const held: ((token: string) => void)[] = [];
    server.answers["POST auth/refresh"] = () =>
      new Promise((done) => {
        held.push((token) => done(json({ access_token: token, token_type: "bearer" })));
      });
    server.asked = [];
    const before = auth.refresh();
    await waitFor(() => expect(held).toHaveLength(1));
    await auth.logout();
    await screen.findByText("sign in");
    await auth.login({ email: "bob@example.com", password: "pw" });
    const renewed = auth.refresh();
    await waitFor(() => expect(held).toHaveLength(2));
    held[0]("of-before");
    expect(await before).toBeNull();
    expect(auth.currentUser()).not.toBeNull();
    // Still one renewal for all who ask in this session.
    const same = auth.refresh();
    held[1]("of-now");
    expect(await Promise.all([renewed, same])).not.toContain(null);
    expect(held).toHaveLength(2);
    await client.GET("/api/v1/users/", {});
    expect(server.of("GET users/")[0].token).toBe("Bearer of-now");
    expect(screen.getByText("works in North")).toBeInTheDocument();
  });

  it("lets a request of the session before renew nothing in the next one", async () => {
    const server = stub(new Server([NORTH]));
    show(inApp);
    await screen.findByText("works in North");
    let refuse = () => {};
    server.answers["GET users/"] = () =>
      new Promise((done) => {
        refuse = () => done(json({}, 401));
      });
    const slow = client.GET("/api/v1/users/", {});
    await waitFor(() => expect(server.of("GET users/")).toHaveLength(1));
    await auth.logout();
    await screen.findByText("sign in");
    await auth.login({ email: "bob@example.com", password: "pw" });
    server.asked = [];
    refuse();
    await slow;
    await settle();
    expect(server.asked).toEqual([]);
    expect(screen.getByText("works in North")).toBeInTheDocument();
  });

  it.each([200, 500])("tells whoever signed in nothing about who signed in after them, after a %i", async (status) => {
    const server = stub(new Server([NORTH]));
    show(inApp);
    await screen.findByText("works in North");
    const held = hold(server);
    const first = auth.login({ email: "ann@example.com", password: "pw" }).then((me) => me.email, () => "failed");
    await waitFor(() => expect(held).toHaveLength(1));
    await auth.logout();
    server.answers["GET me/"] = (request) => json({ ...server.me(request), email: "bob@example.com" });
    await auth.login({ email: "bob@example.com", password: "pw" });
    held[0](status);
    expect(await first).toBe(status === 200 ? "ann@example.com" : "failed");
    await waitFor(() => expect(auth.currentUser()?.email).toBe("bob@example.com"));
  });

  it("does not hold up or undo the next sign-in, nor what was chosen there", async () => {
    const server = stub(new Server([NORTH, SOUTH]));
    show(inApp);
    const south = await screen.findByRole("button", { name: "South" });
    const held = hold(server);
    fireEvent.click(south);
    await waitFor(() => expect(held).toHaveLength(1));
    await auth.logout();
    await screen.findByText("sign in");
    delete server.answers["GET me/"];
    await auth.login({ email: "bob@example.com", password: "pw" });
    fireEvent.click(await screen.findByRole("button", { name: "North" }));
    await screen.findByText("works in North");
    held[0]();
    await settle();
    expect(screen.getByText("works in North")).toBeInTheDocument();
    expect([rememberedTenant(), window.localStorage.getItem("terp.tenant")]).toEqual(["t-north", "t-north"]);
  });

  it("does not hold up or undo the next sign-in", async () => {
    const server = stub(new Server([NORTH, SOUTH]));
    show(inApp);
    const south = await screen.findByRole("button", { name: "South" });
    let answer = () => {};
    server.answers["GET me/"] = (request) =>
      new Promise((done) => {
        answer = () => done(json(server.me(request)));
      });
    fireEvent.click(south);
    await waitFor(() => expect(server.of("GET me/")).toHaveLength(2));
    await auth.logout();
    delete server.answers["GET me/"];
    await auth.login({ email: "bob@example.com", password: "pw" });
    expect(server.of("GET me/").at(-1)?.tenant).toBeNull();
    answer();
    await new Promise((done) => setTimeout(done, 20));
    expect(screen.getByRole("heading", { name: "Where do you want to work?" })).toBeInTheDocument();
  });

  it("leaves them where they were when the answer does not come", async () => {
    const server = stub(new Server([NORTH, SOUTH]));
    vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => {
      throw new DOMException("full");
    });
    show(inApp);
    fireEvent.click(await screen.findByRole("button", { name: "North" }));
    await screen.findByText("works in North");
    const held = hold(server);
    const chosen = tenant.choose("t-south").catch((error: unknown) => error);
    await waitFor(() => expect(screen.queryByText(/works in/)).not.toBeInTheDocument());
    held[0](500);
    expect(await chosen).toBeInstanceOf(Error);
    await screen.findByText("works in North");
    delete server.answers["GET me/"];
    await client.GET("/api/v1/users/", {});
    expect(server.of("GET users/")[0].tenant).toBe("t-north");
    const assign = catchNavigation();
    // Nor does the next question about who they are take them there after all.
    await tenant.refresh();
    expect(server.of("GET me/").at(-1)?.tenant).toBe("t-north");
    expect(assign).not.toHaveBeenCalled();
    server.belongs = [SOUTH];
    await tenant.refresh();
    expect(assign).toHaveBeenCalledExactlyOnceWith("/");
  });

  it("takes the app off the screen in a browser that would forget it on a reload", async () => {
    const server = stub(new Server([NORTH, SOUTH]));
    vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => {
      throw new DOMException("full");
    });
    show(inApp);
    fireEvent.click(await screen.findByRole("button", { name: "North" }));
    await screen.findByText("works in North");
    const assign = catchNavigation();
    let answer = () => {};
    server.answers["GET me/"] = (request) =>
      new Promise((done) => {
        answer = () => {
          delete server.answers["GET me/"];
          done(server.fetch(request));
        };
      });
    const chosen = tenant.choose("t-south");
    await waitFor(() => expect(screen.queryByText(/works in/)).not.toBeInTheDocument());
    await waitFor(() => expect(server.of("GET me/").at(-1)?.tenant).toBe("t-south"));
    answer();
    expect(await chosen).toBe(true);
    await screen.findByText("works in South");
    expect(assign).not.toHaveBeenCalled();
  });

  it.each([200, 500])("keeps the app off the screen until the last answer, after a %i before it", async (first) => {
    const server = stub(new Server([NORTH, SOUTH]));
    vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => {
      throw new DOMException("full");
    });
    show(<RequireAuth fallback="sign in"><Rows /></RequireAuth>);
    fireEvent.click(await screen.findByRole("button", { name: "North" }));
    await screen.findByText("rows of North under North");
    const held = hold(server);
    const chosen = tenant.choose("t-south");
    const asked = tenant.refresh();
    await waitFor(() => expect(held).toHaveLength(2));
    held[0](first);
    await settle();
    expect(screen.queryByText(/rows of/)).not.toBeInTheDocument();
    held[1]();
    expect(await chosen).toBe(true);
    await asked;
    await screen.findByText("rows of South under South");
  });

  it("puts the app back at the first answer that counts, whatever is still out", async () => {
    const server = stub(new Server([NORTH, SOUTH]));
    vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => {
      throw new DOMException("full");
    });
    show(<RequireAuth fallback="sign in"><Rows /></RequireAuth>);
    fireEvent.click(await screen.findByRole("button", { name: "North" }));
    await screen.findByText("rows of North under North");
    const held = hold(server);
    const chosen = tenant.choose("t-south");
    const asked = tenant.refresh();
    await waitFor(() => expect(held).toHaveLength(2));
    held[1]();
    await asked;
    await screen.findByText("rows of South under South");
    held[0]();
    expect(await chosen).toBe(true);
    expect(screen.getByText("rows of South under South")).toBeInTheDocument();
  });

  it("goes where they chose last when they choose twice", async () => {
    const server = stub(new Server([NORTH, SOUTH]));
    vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => {
      throw new DOMException("full");
    });
    show(<RequireAuth fallback="sign in"><Rows /></RequireAuth>);
    fireEvent.click(await screen.findByRole("button", { name: "North" }));
    await screen.findByText("rows of North under North");
    const held = hold(server);
    const chosen = [tenant.choose("t-south"), tenant.choose("t-north")];
    await waitFor(() => expect(held).toHaveLength(2));
    held[1]();
    held[0]();
    expect(await Promise.all(chosen)).toEqual([false, true]);
    await screen.findByText("rows of North under North");
  });

  it("finds one by name where there are more than fit, and can sign out", async () => {
    const server = stub(new Server([NORTH, SOUTH]));
    const names: (string | null)[] = [];
    server.answers["GET tenancy/mine"] = (request) => {
      const name = new URL(request.url).searchParams.get("name");
      names.push(name);
      return json(name === null ? page([NORTH], 40) : page([SOUTH]));
    };
    show(inApp);
    fireEvent.change(await screen.findByRole("searchbox"), { target: { value: " sou " } });
    await screen.findByRole("button", { name: "South" });
    expect(names).toEqual([null, "sou"]);
    expect(screen.getByRole("searchbox")).toHaveValue(" sou ");
    fireEvent.click(screen.getByRole("button", { name: "Sign out" }));
    await screen.findByText("sign in");
  });

  it("says why the list is not there", async () => {
    const server = stub(new Server([NORTH, SOUTH]));
    server.answers["GET tenancy/mine"] = () => json({ detail: "the list is gone" }, 500);
    show(inApp);
    expect(await screen.findByRole("alert")).toHaveTextContent(/./);
  });

  it("starts the page again when it already showed another one", async () => {
    rememberTenant("t-north");
    const server = stub(new Server([NORTH, SOUTH]));
    show();
    await screen.findByText("works in North");
    const assign = catchNavigation();
    server.asked = [];
    expect(await tenant.choose("t-north")).toBe(true);
    expect(assign).not.toHaveBeenCalled();
    expect(await tenant.choose("t-south")).toBe(true);
    expect(assign).toHaveBeenCalledExactlyOnceWith("/");
    // Nothing is asked for the new one by the page of the old one.
    expect(server.asked).toEqual([]);
    expect(rememberedTenant()).toBe("t-south");
  });

  it("stands when a token that was being renewed comes before the page is gone", async () => {
    rememberTenant("t-north");
    const server = stub(new Server([NORTH, SOUTH]));
    show();
    await screen.findByText("works in North");
    const assign = catchNavigation();
    server.signedInAtStart = true;
    const renewed = auth.refresh();
    await tenant.choose("t-south");
    await renewed;
    expect(server.of("GET me/").at(-1)?.tenant).toBe("t-north");
    expect(rememberedTenant()).toBe("t-south");
    // They can still think better of it.
    await tenant.choose("t-north");
    expect(assign).toHaveBeenCalledTimes(2);
    expect(rememberedTenant()).toBe("t-north");
  });
});

describe("the user menu", () => {
  const open = async () => fireEvent.click(await screen.findByRole("button", { name: /ann@example.com/ }));

  it("says where somebody works and what they are there, and offers another", async () => {
    rememberTenant("t-north");
    stub(new Server([NORTH, SOUTH]));
    const onSwitchTenant = vi.fn();
    show(<UserMenu onSwitchTenant={onSwitchTenant} />);
    await open();
    expect(screen.getAllByText("North · editor").length).toBeGreaterThan(0);
    fireEvent.click(screen.getByRole("menuitem", { name: "Work somewhere else" }));
    expect(onSwitchTenant).toHaveBeenCalledOnce();
  });

  it("offers nothing to somebody with one, and names the higher of two roles", async () => {
    stub(new Server([NORTH], { role_rank: 30, role_name: "admin" }));
    show(<UserMenu onSwitchTenant={vi.fn()} />);
    await open();
    expect(screen.getAllByText("North · admin").length).toBeGreaterThan(0);
    expect(screen.queryByRole("menuitem", { name: "Work somewhere else" })).not.toBeInTheDocument();
  });

  it("says it in Dutch", async () => {
    rememberTenant("t-north");
    stub(new Server([NORTH, SOUTH]));
    show(
      <LocaleProvider locales={{ nl: LOCALE_NL }} defaultLocale="nl">
        <UserMenu onSwitchTenant={vi.fn()} />
      </LocaleProvider>,
    );
    await open();
    expect(screen.getByRole("menuitem", { name: "Ergens anders werken" })).toBeInTheDocument();
  });
});

describe("the pages of a module, by the role in the tenant", () => {
  const module = (name: string): ModuleManifest => ({
    name,
    routes: [{ path: `/${name}`, view: name, role: "editor" }],
    nav: [{ to: `/${name}`, label: name, role: "editor" }],
  });
  const openAt = (path: string, manifests = [module("notes"), module("rates")]) => {
    const router = buildAppRouter(
      [{ name: "home", routes: [{ path: "/", view: "home" }], nav: [] }, ...manifests],
      {
        views: Object.fromEntries(
          ["home", "notes", "rates"].map((name) => [name, () => <Page title={`the ${name}`}>.</Page>]),
        ),
        title: "Terp",
        history: createMemoryHistory({ initialEntries: [path] }),
      },
    );
    show(<RouterProvider router={router} />);
    return router;
  };

  it("counts in the modules that are per tenant and in no other", async () => {
    stub(new Server([NORTH]));
    openAt("/notes");
    await screen.findByRole("heading", { name: "the notes" });
    expect(screen.getByRole("link", { name: "notes" })).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "rates" })).not.toBeInTheDocument();
    cleanup();
    openAt("/rates");
    await screen.findByText("You do not have access to this page.");
  });

  it("answers `can` the same way", async () => {
    stub(new Server([NORTH]));
    show();
    await screen.findByText("works in North");
    expect([auth.can("write", "notes"), auth.can("write", "rates"), auth.can("write")]).toEqual([true, false, false]);
    const user = auth.currentUser()!;
    expect(rankIn({ ...user, module_ranks: { notes: 30, rates: 20 } }, "notes")).toBe(30);
    expect(rankIn({ ...user, role_rank: 40 }, "notes")).toBe(40);
    // Before there is a tenant no role counts in a module that is per tenant, also not a high one.
    const nowhere = { ...user, role_rank: 40, module_ranks: { notes: 30 }, tenancy: { several: true, module_ranks: { notes: 0 } } };
    expect([rankIn(nowhere, "notes"), rankIn(nowhere, "rates"), rankIn(nowhere)]).toEqual([-1, 40, 40]);
  });

  it("opens the page to work somewhere else from the menu, and lists where", async () => {
    rememberTenant("t-north");
    stub(new Server([NORTH, SOUTH]));
    const router = openAt("/");
    fireEvent.click(await screen.findByRole("button", { name: /ann@example.com/ }));
    fireEvent.click(screen.getByRole("menuitem", { name: "Work somewhere else" }));
    await waitFor(() => expect(router.state.location.pathname).toBe("/switch-tenant"));
    const here = await screen.findByRole("button", { name: "North" });
    expect(here).toBeDisabled();
    expect(here).toHaveAttribute("aria-current", "true");
    const assign = catchNavigation();
    fireEvent.click(screen.getByRole("button", { name: "South" }));
    await waitFor(() => expect(assign).toHaveBeenCalledWith("/"));
  });

  it("asks the server nothing on that page in an app without tenants", async () => {
    const server = stub(new Server([]));
    server.answers["GET me/"] = () =>
      json({ id: "u1", email: "ann@example.com", role_rank: 10, role_name: "viewer", permissions: [] });
    openAt("/switch-tenant");
    await screen.findByText("You do not have access to this page.");
    expect(server.of("GET tenancy/mine")).toEqual([]);
  });

  it("leaves the address to an app that has a page of its own there", async () => {
    stub(new Server([NORTH, SOUTH]));
    rememberTenant("t-north");
    openAt("/switch-tenant", [
      { name: "notes", routes: [{ path: "/switch-tenant", view: "notes" }], nav: [] },
    ]);
    await screen.findByRole("heading", { name: "the notes" });
  });
});
