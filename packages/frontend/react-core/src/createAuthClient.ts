import { createTerpClient, type TerpClient } from "@terpjs/contract";

import { markUnanswered } from "./unanswered";

/** Returns the current bearer token, or null when signed out. */
export type TokenGetter = () => string | null;

/** Optional hooks for the authenticated client. */
export interface AuthClientOptions {
  /**
   * Try to exchange the httpOnly refresh cookie for a fresh access token (ADR 0054). Called once
   * when an authenticated, non-auth endpoint returns 401; a returned token is installed by the
   * provider, then the original request is replayed with the new bearer.
   */
  refreshAccessToken?: () => Promise<string | null>;
  /**
   * Called when a request that carried a token is rejected with 401 and refresh also failed — i.e.
   * the session was revoked server-side or the refresh cookie is absent/expired. The provider
   * clears the session here so the app falls back to the login screen instead of leaving a
   * signed-in shell over empty data.
   */
  onUnauthorized?: () => void;
  /**
   * Which session this is; another number once somebody signed out. A request of the session before
   * is not sent again in this one, and does not renew or end it.
   */
  getSession?: () => number;
  /** The tenant this tab works in, named in the `Terp-Tenant` header of each request (ADR 0284). */
  getTenant?: () => string | null;
  /**
   * Called when a request is refused over the tenant: the caller does not belong to *named* any
   * more, or has to choose one. The provider then asks who the caller is again.
   */
  onTenantRefused?: (named: string | null) => void;
}

/** The header in which a request names the tenant it is about. */
export const TENANT_HEADER = "Terp-Tenant";

/** The codes of a refusal that another tenant, or a choice, would solve. */
const TENANT_REFUSALS = ["not_a_member", "tenant_required"];

/**
 * Create a {@link TerpClient} that attaches `Authorization: Bearer <token>` to every
 * request, reading the live token from `getToken`. A token set after login (or cleared
 * on logout) is honoured without re-creating the client, and unauthenticated requests
 * simply omit the header. Cookies are sent too, so the httpOnly refresh token can ride
 * `/auth/refresh` without exposing it to JS. A 401 to an authenticated non-auth request
 * first tries one refresh+replay; if that fails, `onUnauthorized` clears the stale session.
 */
export function createAuthClient(
  baseUrl: string,
  getToken: TokenGetter,
  options: AuthClientOptions = {},
): TerpClient {
  const client = createTerpClient({ baseUrl, credentials: "include" });
  const session = () => options.getSession?.() ?? 0;
  const retryRequests = new Map<string, { request: Request; session: number }>();
  let refreshInFlight: { session: number; token: Promise<string | null> } | null = null;
  // The first one here gets the answer last: the one that the caller is going to read.
  client.use({
    onResponse({ request, response }) {
      markWhileRead(request, response);
    },
  });
  client.use({
    onRequest({ request, id, schemaPath }) {
      const token = getToken();
      if (token) {
        request.headers.set("Authorization", `Bearer ${token}`);
      }
      // Before the copy below: what is sent again after a refresh is still about the same tenant,
      // also when somebody chose another one in the meantime.
      // A request can name one itself, or with an empty name none.
      const tenant = request.headers.get(TENANT_HEADER) ?? options.getTenant?.();
      if (token && tenant && !isAuthEndpoint(schemaPath)) {
        request.headers.set(TENANT_HEADER, tenant);
      } else {
        request.headers.delete(TENANT_HEADER);
      }
      if (token && !isAuthEndpoint(schemaPath)) {
        retryRequests.set(id, { request: request.clone(), session: session() });
      }
      return request;
    },
    async onResponse({ request, id, response, schemaPath }) {
      const named = request.headers.get(TENANT_HEADER);
      const retry = retryRequests.get(id);
      retryRequests.delete(id);
      if (
        response.status !== 401 ||
        getToken() === null ||
        isAuthEndpoint(schemaPath) ||
        retry === undefined ||
        retry.session !== session()
      ) {
        await tellIfTheTenantIsRefused(response, named, options);
        return response;
      }
      // Shared by all who are refused at once in the same session.
      if (refreshInFlight?.session !== retry.session) {
        const token = options.refreshAccessToken?.() ?? Promise.resolve(null);
        const mine = { session: retry.session, token };
        refreshInFlight = mine;
        void token.finally(() => {
          if (refreshInFlight === mine) refreshInFlight = null;
        }).catch(() => undefined);
      }
      const refreshed = await refreshInFlight.token;
      // They signed out while it was being renewed.
      if (retry.session !== session()) return response;
      if (refreshed) {
        retry.request.headers.set("Authorization", `Bearer ${refreshed}`);
        const replayed = await fetch(retry.request).catch((error: unknown) => {
          throw markLost(request, error);
        });
        if (replayed.status === 401 && retry.session === session()) {
          // The subject was revoked between refresh and replay: the session is dead even
          // though the refresh succeeded — clear it so the app falls back to login.
          options.onUnauthorized?.();
        }
        await tellIfTheTenantIsRefused(replayed, named, options);
        return replayed;
      }
      options.onUnauthorized?.();
      return response;
    },
    onError({ request, id, error }) {
      // A network failure produces no onResponse; drop the retained clone here so the
      // retry map cannot grow unboundedly under flaky connectivity.
      retryRequests.delete(id);
      markLost(request, error);
    },
  });
  return client;
}

/** Mark what kept the answer away, unless the page called its own request off: that says nothing of the server. */
function markLost(request: Request, error: unknown): unknown {
  const calledOff = request.signal.aborted && (error as Error | null)?.name !== "TimeoutError";
  return calledOff ? error : markUnanswered(error);
}

/** An answer can also break off while it is read, long after `fetch` was done: a download, say. */
function markWhileRead(request: Request, response: Response): void {
  for (const read of ["text", "json", "blob", "arrayBuffer"] as const) {
    const whole = response[read].bind(response) as () => Promise<never>;
    response[read] = () =>
      whole().catch((error: unknown) => {
        throw markLost(request, error);
      });
  }
}

async function tellIfTheTenantIsRefused(
  response: Response,
  named: string | null,
  options: AuthClientOptions,
): Promise<void> {
  if (response.status !== 403 || !options.onTenantRefused) return;
  // A copy: whoever asked still reads the answer itself.
  const body: unknown = await response.clone().json().catch(() => null);
  const code = (body as { code?: unknown } | null)?.code;
  if (typeof code === "string" && TENANT_REFUSALS.includes(code)) options.onTenantRefused(named);
}

function isAuthEndpoint(schemaPath: string): boolean {
  return (
    schemaPath === "/api/v1/auth/login" ||
    schemaPath === "/api/v1/auth/logout" ||
    schemaPath === "/api/v1/auth/refresh"
  );
}
