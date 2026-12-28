import { afterEach, describe, expect, it, vi } from "vitest";

import { createAuthClient } from "./createAuthClient";
import { isUnanswered } from "./unanswered";

function jsonResponse(): Response {
  return new Response("{}", {
    status: 200,
    headers: { "content-type": "application/json" },
  });
}

afterEach(() => {
  vi.restoreAllMocks();
});

describe("createAuthClient", () => {
  it("omits the Authorization header when there is no token", async () => {
    const fetchMock = vi.fn<typeof fetch>(async () => jsonResponse());
    vi.stubGlobal("fetch", fetchMock);

    const client = createAuthClient("https://api.test", () => null);
    await client.GET("/api/v1/me/", {});

    const request = fetchMock.mock.calls[0][0] as Request;
    expect(request.headers.get("Authorization")).toBeNull();
    expect(request.credentials).toBe("include");
  });

  it("attaches the live bearer token, reflecting a post-login change", async () => {
    const fetchMock = vi.fn<typeof fetch>(async () => jsonResponse());
    vi.stubGlobal("fetch", fetchMock);

    let token: string | null = null;
    const client = createAuthClient("https://api.test", () => token);

    await client.GET("/api/v1/me/", {});
    expect((fetchMock.mock.calls[0][0] as Request).headers.get("Authorization")).toBeNull();

    token = "abc123";
    await client.GET("/api/v1/me/", {});
    expect((fetchMock.mock.calls[1][0] as Request).headers.get("Authorization")).toBe(
      "Bearer abc123",
    );
  });

  it("refreshes and retries once on a 401 to an authenticated request", async () => {
    const fetchMock = vi.fn<typeof fetch>(async () => {
      if (fetchMock.mock.calls.length === 1) {
        return new Response("{}", { status: 401 });
      }
      return jsonResponse();
    });
    vi.stubGlobal("fetch", fetchMock);
    const onUnauthorized = vi.fn();
    const refreshAccessToken = vi.fn(async () => "new-token");
    const client = createAuthClient("https://api.test", () => "old-token", {
      refreshAccessToken,
      onUnauthorized,
    });

    await client.GET("/api/v1/me/", {});

    expect(refreshAccessToken).toHaveBeenCalledOnce();
    expect(fetchMock).toHaveBeenCalledTimes(2);
    expect((fetchMock.mock.calls[0][0] as Request).headers.get("Authorization")).toBe(
      "Bearer old-token",
    );
    expect((fetchMock.mock.calls[1][0] as Request).headers.get("Authorization")).toBe(
      "Bearer new-token",
    );
    expect(onUnauthorized).not.toHaveBeenCalled();
  });

  it("coalesces concurrent 401s into one refresh call", async () => {
    const fetchMock = vi.fn<typeof fetch>(async (input) => {
      const auth = (input as Request).headers.get("Authorization");
      if (auth === "Bearer old-token") {
        return new Response("{}", { status: 401 });
      }
      return jsonResponse();
    });
    vi.stubGlobal("fetch", fetchMock);
    let resolveRefresh!: (token: string) => void;
    const refreshAccessToken = vi.fn(
      () => new Promise<string>((resolve) => {
        resolveRefresh = resolve;
      }),
    );
    const client = createAuthClient("https://api.test", () => "old-token", {
      refreshAccessToken,
      onUnauthorized: vi.fn(),
    });

    const first = client.GET("/api/v1/me/", {});
    const second = client.GET("/api/v1/me/", {});
    await vi.waitFor(() => expect(refreshAccessToken).toHaveBeenCalledOnce());
    resolveRefresh("fresh-token");
    await Promise.all([first, second]);

    expect(refreshAccessToken).toHaveBeenCalledOnce();
    const freshRetries = fetchMock.mock.calls.filter(
      ([input]) => (input as Request).headers.get("Authorization") === "Bearer fresh-token",
    );
    expect(freshRetries).toHaveLength(2);
  });

  it("clears the session when a 401 cannot be refreshed", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn<typeof fetch>(async () => new Response("{}", { status: 401 })),
    );
    const onUnauthorized = vi.fn();
    const client = createAuthClient("https://api.test", () => "tok", {
      refreshAccessToken: vi.fn(async () => null),
      onUnauthorized,
    });

    await client.GET("/api/v1/me/", {});
    expect(onUnauthorized).toHaveBeenCalledOnce();
  });

  it("clears the session when the replayed request is also rejected with 401", async () => {
    // Refresh succeeds but the subject was revoked between refresh and replay: the replay
    // 401 must still clear the session instead of leaving a signed-in shell over empty data.
    vi.stubGlobal(
      "fetch",
      vi.fn<typeof fetch>(async () => new Response("{}", { status: 401 })),
    );
    const onUnauthorized = vi.fn();
    const client = createAuthClient("https://api.test", () => "tok", {
      refreshAccessToken: vi.fn(async () => "fresh-token"),
      onUnauthorized,
    });

    await client.GET("/api/v1/me/", {});
    expect(onUnauthorized).toHaveBeenCalledOnce();
  });

  it("clears the session when the replayed request is also rejected with 401, with the new token in place", async () => {
    // As the provider does it.
    vi.stubGlobal(
      "fetch",
      vi.fn<typeof fetch>(async () => new Response("{}", { status: 401 })),
    );
    const onUnauthorized = vi.fn();
    let token = "tok";
    const client = createAuthClient("https://api.test", () => token, {
      refreshAccessToken: vi.fn(async () => (token = "fresh-token")),
      onUnauthorized,
    });

    await client.GET("/api/v1/me/", {});
    expect(onUnauthorized).toHaveBeenCalledOnce();
  });

  it("ends the session for a request refused after another one had the token renewed", async () => {
    let refuse = () => {};
    vi.stubGlobal(
      "fetch",
      vi.fn<typeof fetch>(async (input) => {
        const request = input as Request;
        if (request.url.endsWith("/users/")) {
          return new Promise((done) => {
            refuse = () => done(new Response("{}", { status: 401 }));
          });
        }
        return new Response("{}", { status: request.headers.get("Authorization") === "Bearer t1" ? 401 : 200 });
      }),
    );
    let token = "t1";
    const refreshAccessToken = vi.fn<() => Promise<string | null>>(async () => (token = "t2"));
    const onUnauthorized = vi.fn();
    const client = createAuthClient("https://api.test", () => token, { refreshAccessToken, onUnauthorized });

    const slow = client.GET("/api/v1/users/", {});
    await client.GET("/api/v1/me/", {});
    expect(onUnauthorized).not.toHaveBeenCalled();
    refreshAccessToken.mockResolvedValue(null);
    refuse();
    await slow;
    expect(onUnauthorized).toHaveBeenCalledOnce();
  });

  describe("a request of the session before", () => {
    /** Each request is refused. *during* says when somebody signs out and another one signs in. */
    async function refused(during: "request" | "renewal" | "replay", renewed: string | null = "t2") {
      let session = 0;
      let sent = 0;
      vi.stubGlobal(
        "fetch",
        vi.fn<typeof fetch>(async () => {
          sent += 1;
          if (during === "request" || (during === "replay" && sent === 2)) session += 1;
          return new Response("{}", { status: 401 });
        }),
      );
      const refreshAccessToken = vi.fn(async () => {
        if (during === "renewal") session += 1;
        return renewed;
      });
      const onUnauthorized = vi.fn();
      const client = createAuthClient("https://api.test", () => "tok", {
        refreshAccessToken,
        onUnauthorized,
        getSession: () => session,
      });
      const { response } = await client.GET("/api/v1/me/", {});
      expect(response.status).toBe(401);
      return { sent, renewals: refreshAccessToken.mock.calls.length, ended: onUnauthorized.mock.calls.length };
    }

    it("neither renews nor ends this one, and is not sent again in it", async () => {
      expect(await refused("request")).toEqual({ sent: 1, renewals: 0, ended: 0 });
      expect(await refused("renewal")).toEqual({ sent: 1, renewals: 1, ended: 0 });
      expect(await refused("renewal", null)).toEqual({ sent: 1, renewals: 1, ended: 0 });
      expect(await refused("replay")).toEqual({ sent: 2, renewals: 1, ended: 0 });
    });

    it("does not share its renewal", async () => {
      let session = 0;
      vi.stubGlobal(
        "fetch",
        vi.fn<typeof fetch>(async (input) => {
          const renewed = (input as Request).headers.get("Authorization") === "Bearer t2";
          return new Response("{}", { status: renewed ? 200 : 401 });
        }),
      );
      const held: ((token: string | null) => void)[] = [];
      const onUnauthorized = vi.fn();
      const client = createAuthClient("https://api.test", () => "tok", {
        refreshAccessToken: () => new Promise((done) => held.push(done)),
        onUnauthorized,
        getSession: () => session,
      });
      const before = client.GET("/api/v1/me/", {});
      await vi.waitFor(() => expect(held).toHaveLength(1));
      session += 1;
      const now = [client.GET("/api/v1/me/", {})];
      await vi.waitFor(() => expect(held).toHaveLength(2));
      held[0](null);
      expect((await before).response.status).toBe(401);
      now.push(client.GET("/api/v1/me/", {}));
      await new Promise((done) => setTimeout(done, 20));
      held[1]("t2");
      expect((await Promise.all(now)).map(({ response }) => response.status)).toEqual([200, 200]);
      expect(held).toHaveLength(2);
      expect(onUnauthorized).not.toHaveBeenCalled();
    });
  });

  it.each([
    ["no connection", new TypeError("Failed to fetch"), true],
    ["no answer in time", new DOMException("signal timed out", "TimeoutError"), true],
    // The page itself stopped waiting, so nothing is wrong with the server.
    ["a request that was called off", new DOMException("aborted", "AbortError"), false],
  ])("tells %s apart, and throws the browser's own error", async (_case, error, unanswered) => {
    vi.stubGlobal("fetch", vi.fn<typeof fetch>(async () => Promise.reject(error)));
    const client = createAuthClient("https://api.test", () => "token");
    await expect(client.GET("/api/v1/me/", {})).rejects.toBe(error);
    expect(isUnanswered(error)).toBe(unanswered);
  });

  it("knows it as well when the connection is lost before the request is sent again", async () => {
    const lost = new TypeError("Failed to fetch");
    const fetchMock = vi.fn<typeof fetch>(async () => {
      if (fetchMock.mock.calls.length === 1) return new Response("{}", { status: 401 });
      throw lost;
    });
    vi.stubGlobal("fetch", fetchMock);
    const client = createAuthClient("https://api.test", () => "old-token", {
      refreshAccessToken: async () => "new-token",
    });
    await expect(client.GET("/api/v1/me/", {})).rejects.toBe(lost);
    expect(isUnanswered(lost)).toBe(true);
  });

  it.each([
    ["a list", "json", {}],
    ["a list with a known length", "json", { "content-length": "99" }],
    ["a download", "blob", {}],
  ] as const)("knows it as well when %s breaks off halfway", async (_case, parseAs, headers) => {
    const error = new TypeError("network error");
    const half = new ReadableStream({
      start: (answer) => answer.enqueue(new TextEncoder().encode("[{")),
      pull: (answer) => answer.error(error),
    });
    vi.stubGlobal("fetch", vi.fn<typeof fetch>(async () => new Response(half, { headers })));
    const client = createAuthClient("https://api.test", () => "token");
    await expect(client.GET("/api/v1/me/", { parseAs })).rejects.toBe(error);
    expect(isUnanswered(error)).toBe(true);
  });

  it.each(["before the answer", "halfway the answer"])(
    "says nothing of a request that the page called off with a reason of its own, %s",
    async (when) => {
      const page = new AbortController();
      const left = new Error("left the page");
      vi.stubGlobal(
        "fetch",
        vi.fn<typeof fetch>(async (input) => {
          const { signal } = input as Request;
          page.abort(left);
          if (when === "before the answer") throw signal.reason;
          return new Response(new ReadableStream({ pull: (answer) => answer.error(signal.reason) }));
        }),
      );
      const client = createAuthClient("https://api.test", () => "token");
      await expect(client.GET("/api/v1/me/", { signal: page.signal })).rejects.toBe(left);
      expect(isUnanswered(left)).toBe(false);
    },
  );

  it("does not refresh auth endpoints themselves", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn<typeof fetch>(async () => new Response("{}", { status: 401 })),
    );
    const refreshAccessToken = vi.fn(async () => "new-token");
    const onUnauthorized = vi.fn();
    const client = createAuthClient("https://api.test", () => "tok", {
      refreshAccessToken,
      onUnauthorized,
    });

    await client.POST("/api/v1/auth/logout", {});
    expect(refreshAccessToken).not.toHaveBeenCalled();
    expect(onUnauthorized).not.toHaveBeenCalled();
  });

  it("does not clear the session on a 401 without a token (a bad-credentials login)", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn<typeof fetch>(async () => new Response("{}", { status: 401 })),
    );
    const onUnauthorized = vi.fn();
    const client = createAuthClient("https://api.test", () => null, { onUnauthorized });

    await client.POST("/api/v1/auth/login", { body: { email: "x", password: "y" } });
    expect(onUnauthorized).not.toHaveBeenCalled();
  });

  it("does not clear the session on a successful authenticated request", async () => {
    vi.stubGlobal("fetch", vi.fn<typeof fetch>(async () => jsonResponse()));
    const onUnauthorized = vi.fn();
    const client = createAuthClient("https://api.test", () => "tok", { onUnauthorized });

    await client.GET("/api/v1/me/", {});
    expect(onUnauthorized).not.toHaveBeenCalled();
  });
});
