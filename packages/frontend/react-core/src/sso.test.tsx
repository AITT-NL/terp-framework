// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { TerpClient } from "@terpjs/contract";

import { LoginView } from "./LoginView";
import { TerpProvider, useAuth, useTerpClient } from "./TerpProvider";
import { parseSsoCallback } from "./sso";

function json(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "content-type": "application/json" },
  });
}

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
  window.history.replaceState({}, "", "/");
});

function CurrentEmail() {
  const auth = useAuth();
  return <p>{auth.currentUser()?.email ?? "signed out"}</p>;
}

describe("parseSsoCallback", () => {
  it("parses a provider callback landing", () => {
    expect(
      parseSsoCallback({ pathname: "/auth/callback/dex", search: "?code=c1&state=s1" }),
    ).toEqual({ provider: "dex", code: "c1", state: "s1" });
  });

  it("returns null for a normal boot or a code-less landing", () => {
    expect(parseSsoCallback({ pathname: "/", search: "" })).toBeNull();
    expect(parseSsoCallback({ pathname: "/auth/callback/dex", search: "?error=denied" })).toBeNull();
    expect(parseSsoCallback({ pathname: "/auth/callback/", search: "?code=c&state=s" })).toBeNull();
    expect(
      parseSsoCallback({ pathname: "/auth/callback/a/b", search: "?code=c&state=s" }),
    ).toBeNull();
  });
});

describe("SSO login (ADR 0058)", () => {
  it("renders provider buttons and navigates to the IdP authorize URL", async () => {
    const fetchMock = vi.fn<typeof fetch>(async (input) => {
      const request = input as Request;
      if (request.url.endsWith("/api/v1/auth/refresh")) return json({}, 401);
      if (request.url.endsWith("/api/v1/oidc/dex/authorize")) {
        return json({ provider: "dex", authorization_url: "https://idp.test/authorize?x=1" });
      }
      return json({}, 404);
    });
    vi.stubGlobal("fetch", fetchMock);
    const assign = vi.fn();
    vi.spyOn(window, "location", "get").mockReturnValue({
      ...window.location,
      assign,
      pathname: "/",
      search: "",
    } as unknown as Location);

    render(
      <TerpProvider baseUrl="https://api.test">
        <LoginView ssoProviders={[{ name: "dex", label: "Dex" }]} />
      </TerpProvider>,
    );

    fireEvent.click(await screen.findByRole("button", { name: "Continue with Dex" }));
    await waitFor(() => expect(assign).toHaveBeenCalledWith("https://idp.test/authorize?x=1"));
  });

  it("completes the callback landing into a signed-in session and cleans the URL", async () => {
    window.history.replaceState({}, "", "/auth/callback/dex?code=c1&state=s1");
    const fetchMock = vi.fn<typeof fetch>(async (input) => {
      const request = input as Request;
      if (request.url.endsWith("/api/v1/oidc/dex/callback")) {
        expect(await request.clone().json()).toEqual({ code: "c1", state: "s1" });
        return json({ access_token: "sso-token", token_type: "bearer" });
      }
      if (request.url.endsWith("/api/v1/me/")) {
        expect(request.headers.get("authorization")).toContain("sso-token");
        return json({ id: "1", email: "sso@acme.test", role_rank: 10, role_name: "viewer" });
      }
      return json({}, 404);
    });
    vi.stubGlobal("fetch", fetchMock);

    render(
      <TerpProvider baseUrl="https://api.test">
        <CurrentEmail />
      </TerpProvider>,
    );

    await waitFor(() => expect(screen.getByText("sso@acme.test")).toBeInTheDocument());
    expect(window.location.pathname).toBe("/");
    // The single-use code/state must not be replayed by a second boot pass.
    const callbackCalls = fetchMock.mock.calls.filter((call) =>
      (call[0] as Request).url.endsWith("/api/v1/oidc/dex/callback"),
    );
    expect(callbackCalls).toHaveLength(1);
  });

  it("surfaces a failed callback on the login screen instead of signing in", async () => {
    window.history.replaceState({}, "", "/auth/callback/dex?code=bad&state=bad");
    vi.stubGlobal(
      "fetch",
      vi.fn<typeof fetch>(async (input) => {
        const request = input as Request;
        if (request.url.endsWith("/api/v1/oidc/dex/callback")) {
          return json({ detail: "Authentication failed", code: "authentication_failed" }, 401);
        }
        return json({}, 404);
      }),
    );

    render(
      <TerpProvider baseUrl="https://api.test">
        <LoginView ssoProviders={[{ name: "dex" }]} />
      </TerpProvider>,
    );

    // Announced, not merely displayed. This is the one screen whose user is not signed in
    // yet, so a failure they cannot see leaves them with no signal at all that the sign-in
    // did not happen — the form simply sits there. ResourceList's error has carried
    // role="alert" since it existed; this one carried nothing.
    const failure = await screen.findByRole("alert");
    expect(failure).toHaveTextContent("Single sign-on failed. Try again.");
    expect(window.location.pathname).toBe("/");
  });

  it.each(["the callback", "the question who it is"])("leaves whoever signed in another way in the meantime signed in when %s fails late", async (late) => {
    window.history.replaceState({}, "", "/auth/callback/dex?code=c1&state=s1");
    let fail: (() => void) | undefined;
    const tokens: (string | null)[] = [];
    vi.stubGlobal(
      "fetch",
      vi.fn<typeof fetch>(async (input) => {
        const request = input as Request;
        const token = request.headers.get("authorization");
        if (request.url.endsWith("/callback")) {
          if (late === "the callback") {
            return new Promise((done) => {
              fail = () => done(json({}, 500));
            });
          }
          return json({ access_token: "sso-token", token_type: "bearer" });
        }
        if (request.url.endsWith("/auth/login")) return json({ access_token: "own-token", token_type: "bearer" });
        if (request.url.endsWith("/auth/logout")) return new Response(null, { status: 204 });
        if (request.url.endsWith("/users/")) tokens.push(token);
        if (request.url.endsWith("/me/") && token === "Bearer sso-token") {
          return new Promise((done) => {
            fail = () => done(json({}, 500));
          });
        }
        return json({ id: "1", email: "own@acme.test", role_rank: 10, role_name: "viewer" });
      }),
    );
    let auth!: ReturnType<typeof useAuth>;
    let client!: TerpClient;
    function Peek() {
      auth = useAuth();
      client = useTerpClient();
      return <CurrentEmail />;
    }
    render(
      <TerpProvider baseUrl="https://api.test">
        <Peek />
      </TerpProvider>,
    );
    await waitFor(() => expect(fail).toBeDefined());
    if (late !== "the callback") await auth.logout();
    await auth.login({ email: "own@acme.test", password: "pw" });
    fail?.();
    await new Promise((done) => setTimeout(done, 20));
    await client.GET("/api/v1/users/", {});
    expect(tokens).toEqual(["Bearer own-token"]);
    expect(screen.getByText("own@acme.test")).toBeInTheDocument();
  });

  it("keeps no token when it fails after that was renewed", async () => {
    window.history.replaceState({}, "", "/auth/callback/dex?code=c1&state=s1");
    const tokens: (string | null)[] = [];
    vi.stubGlobal(
      "fetch",
      vi.fn<typeof fetch>(async (input) => {
        const request = input as Request;
        const token = request.headers.get("authorization");
        if (request.url.endsWith("/callback")) return json({ access_token: "sso-token", token_type: "bearer" });
        if (request.url.endsWith("/auth/refresh")) return json({ access_token: "renewed", token_type: "bearer" });
        if (request.url.endsWith("/users/")) tokens.push(token);
        if (token === "Bearer renewed") throw new TypeError("offline");
        return json({}, 401);
      }),
    );
    let client!: TerpClient;
    function Peek() {
      client = useTerpClient();
      return null;
    }
    render(
      <TerpProvider baseUrl="https://api.test">
        <Peek />
        <LoginView ssoProviders={[{ name: "dex" }]} />
      </TerpProvider>,
    );
    await screen.findByRole("alert");
    await client.GET("/api/v1/users/", {});
    expect(tokens).toEqual([null]);
  });

  const FAILED = "Single sign-on failed. Try again.";

  it.each([
    ["internal_error", 500, "Something went wrong on the server. Try again in a moment."],
    ["rate_limited", 429, "Too many requests at once. Wait a moment and try again."],
    // The platform's words for this one ("Sign in to continue.") are for a session that ended.
    ["authentication_required", 401, FAILED],
    ["oidc_provider_unavailable", 502, FAILED],
  ])("says why a provider button or a callback failed with %s", async (code, status, words) => {
    vi.stubGlobal(
      "fetch",
      vi.fn<typeof fetch>(async (input) =>
        (input as Request).url.includes("/api/v1/oidc/dex/")
          ? json({ code, detail: "The server's sentence." }, status)
          : json({}, 401),
      ),
    );
    const screenOf = () =>
      render(
        <TerpProvider baseUrl="https://api.test">
          <LoginView ssoProviders={[{ name: "dex" }]} />
        </TerpProvider>,
      );

    window.history.replaceState({}, "", "/auth/callback/dex?code=c1&state=s1");
    screenOf();
    expect((await screen.findByRole("alert")).textContent).toBe(words);
    cleanup();

    screenOf();
    fireEvent.click(await screen.findByRole("button", { name: "Continue with dex" }));
    expect((await screen.findByRole("alert")).textContent).toBe(words);
  });

  it("reads as before when the provider sends the visitor back without a code", async () => {
    window.history.replaceState({}, "", "/auth/callback/dex?error=access_denied");
    vi.stubGlobal("fetch", vi.fn<typeof fetch>(async () => json({}, 401)));
    render(
      <TerpProvider baseUrl="https://api.test">
        <LoginView ssoProviders={[{ name: "dex" }]} />
      </TerpProvider>,
    );
    expect((await screen.findByRole("alert")).textContent).toBe(FAILED);
  });
});
