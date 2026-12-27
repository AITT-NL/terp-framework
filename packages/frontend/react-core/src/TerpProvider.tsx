import {
  createContext,
  useEffect,
  useCallback,
  useContext,
  useMemo,
  useRef,
  useState,
} from "react";
import type { ReactNode } from "react";
import type {
  Action,
  AuthSession,
  Credentials,
  CurrentUser,
  paths as ContractPaths,
  TerpClient,
  TerpClientFor,
} from "@terpjs/contract";
import { createTerpClient } from "@terpjs/contract";

import {
  canPerform,
  rankIn,
  rankThresholds,
  type RankThresholds,
} from "./capabilities";
import { createAuthClient, TENANT_HEADER } from "./createAuthClient";
import {
  completeSsoCallback,
  DEFAULT_SSO_CALLBACK_PATH,
  fetchSsoAuthorizationUrl,
  isSsoCallbackLocation,
  parseSsoCallback,
  type SsoCallbackParams,
} from "./sso";
import { forgetTenant, rememberedTenant, rememberTenant, stayInTenant } from "./tenant";
import { unwrap } from "./unwrap";

/**
 * The SSO login session (ADR 0058): `begin` opens a provider flow (navigates the
 * browser to the IdP), and `error` carries a failed callback completion so the
 * login screen can surface it. Only meaningful in apps that mount the OIDC
 * capability; a password-only app simply never calls `begin`.
 */
export interface SsoSession {
  /** Start an SSO login: fetch the IdP authorize URL and navigate to it. */
  begin(provider: string): Promise<void>;
  /** The failure of the last SSO attempt (callback completion), or null. */
  error: unknown;
}

/** The tenant somebody works in, of the ones they belong to (ADR 0284). */
export interface TenantSession {
  /**
   * Where the caller works now, and what they are there. `null` while they have to choose, when
   * they belong to none, and in an app without tenants.
   */
  current: NonNullable<NonNullable<CurrentUser["tenancy"]>["current"]> | null;
  /** Whether the app has tenants at all. */
  enabled: boolean;
  /** Whether the caller belongs to more than one, so there is something to choose. */
  several: boolean;
  /**
   * Work in the tenant *id* from now on, in this tab. When this page already showed another one it
   * is loaded again from the start, so nothing of the one before stays on the screen.
   *
   * Answers `false` when they do not work there now, because they do not belong to it any more. A page
   * that is loaded again finds that out then, and asks where they want to work.
   */
  choose(id: string): Promise<boolean>;
  /** Look up again where the caller belongs, after something that changed it. */
  refresh(): Promise<void>;
}

interface TerpContextValue {
  baseUrl: string;
  client: TerpClient;
  auth: AuthSession;
  sso: SsoSession;
  tenant: TenantSession;
  /** Whether what is on the screen is about to go by itself, so that nothing should hold it. */
  screenEnds: () => boolean;
}

const TerpContext = createContext<TerpContextValue | null>(null);

export interface TerpProviderProps {
  /** Backend API origin, e.g. "https://api.example.com". */
  baseUrl: string;
  /** Role-rank thresholds for {@link AuthSession.can}; defaults to the app's own, from `/me`. */
  thresholds?: RankThresholds;
  /**
   * SPA path prefix the IdP redirects back to after an SSO login (ADR 0058); the
   * provider completes a `{ssoCallbackPath}/{provider}?code&state` landing on boot.
   * Must match the `redirect_uri` configured on the backend's OIDC providers.
   */
  ssoCallbackPath?: string;
  children: ReactNode;
}

/**
 * How long the boot session check waits for an answer before giving up.
 *
 * Loud on purpose, and the reason this number exists at all: a fetch to a dead proxy
 * target does not fail, it *hangs*. The boot refresh therefore never settled, `loading`
 * stayed true for the lifetime of the page, and `RequireAuth` rendered its `pending`
 * slot — nothing, by default. The symptom was an empty `#root` with three console
 * messages, zero errors and zero warnings: the single least diagnosable failure in the
 * stack, for the most ordinary cause there is.
 *
 * Boot only, deliberately not a client-wide default. A file upload through the files
 * capability legitimately runs longer than any timeout that would help here, so a
 * blanket one would abort correct work to fix a diagnosis problem.
 */
export const BOOT_REQUEST_TIMEOUT_MS = 10_000;

/** An abort signal for one boot request, or undefined where the runtime has none. */
function bootTimeout(): AbortSignal | undefined {
  // Guarded rather than assumed: this also runs under a test renderer and in SSR, and a
  // missing AbortSignal.timeout must degrade to the old behaviour rather than throw
  // during boot -- which would be a worse failure than the one being fixed.
  return typeof AbortSignal !== "undefined" && typeof AbortSignal.timeout === "function"
    ? AbortSignal.timeout(BOOT_REQUEST_TIMEOUT_MS)
    : undefined;
}

/** Who is signed in, and what they are in the tenant *named*, whatever other requests name now. */
async function loadCurrentUser(client: TerpClient, named: string | null): Promise<CurrentUser> {
  const headers = { [TENANT_HEADER]: named ?? "" };
  const user = unwrap(await client.GET("/api/v1/me/", { signal: bootTimeout(), headers }));
  if (!user) {
    throw new Error("failed to load the current user");
  }
  return user;
}

/**
 * Provides a typed `@terpjs/contract` client and an {@link AuthSession} to the tree. The
 * session implements the contract over the generated client: login exchanges credentials
 * for a token and loads `/me`, logout revokes it (ADR 0031), and `can` gates the UI on
 * the server-validated role rank. The bearer token lives in memory for the provider's
 * lifetime.
 */
export function TerpProvider({
  baseUrl,
  thresholds,
  ssoCallbackPath = DEFAULT_SSO_CALLBACK_PATH,
  children,
}: TerpProviderProps) {
  const tokenRef = useRef<string | null>(null);
  const tenantRef = useRef<string | null | undefined>(undefined);
  if (tenantRef.current === undefined) tenantRef.current = rememberedTenant();
  // The tenant this page has shown: its screens may still hold what they read there.
  const shownTenantRef = useRef<string | null>(null);
  // The one that was chosen, until the server has answered about it.
  const wantedTenantRef = useRef<string | null>(null);
  // The app is off the screen until it is known where they work, so no screen holds anything.
  const coveredRef = useRef(false);
  // The page is being loaded again. What was kept for the next one is not for this one to change.
  const leavingRef = useRef(false);
  // Counts the questions about who is signed in and where. Only the answer to the last one counts,
  // and whoever asked before it in the same session gets that answer too.
  const questionRef = useRef(0);
  const lastAnswerRef = useRef<Promise<CurrentUser> | null>(null);
  // Counts the sessions that ended, so what was asked for in one is not used in the next.
  const endedRef = useRef(0);
  const [user, setUser] = useState<CurrentUser | null>(null);
  const [loading, setLoading] = useState(true);
  const [ssoError, setSsoError] = useState<unknown>(null);
  const [unreachable, setUnreachable] = useState(false);
  // Set by the refresh attempt, read by the boot effect. A rejected fetch means no
  // answer came back at all; a resolved one carrying `error` means the backend
  // answered "no session", which is a completely different thing to tell the reader.
  const noAnswerRef = useRef(false);

  // Captured once per provider lifetime (before the URL is cleaned), so a StrictMode
  // double boot effect cannot replay the single-use OIDC state against the backend.
  const ssoPendingRef = useRef<
    { params: SsoCallbackParams | null; atCallback: boolean } | undefined
  >(undefined);
  if (ssoPendingRef.current === undefined) {
    ssoPendingRef.current =
      typeof window === "undefined"
        ? { params: null, atCallback: false }
        : {
            params: parseSsoCallback(window.location, ssoCallbackPath),
            atCallback: isSsoCallbackLocation(window.location, ssoCallbackPath),
          };
  }

  // True from mount to unmount. A boot check can still be out when the tree unmounts, and
  // its answer must then restore nothing: a state update on an unmounted provider does
  // nothing useful, and React still reads `window.event` to schedule it, which throws once
  // the environment that defined `window` is torn down. A ref rather than the boot effect's
  // `cancelled` flag, because `refresh` is also the app's own (`auth.refresh()`), and
  // because a StrictMode remount must not drop an SSO completion its first effect started.
  const mountedRef = useRef(false);
  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
    };
  }, []);

  // Single-flight: concurrent callers (a StrictMode double boot effect, the 401 middleware
  // racing the boot refresh) share one /refresh round-trip instead of racing the rotation.
  // One session does not wait for the renewal of the one before it.
  const refreshInFlightRef = useRef<Promise<string | null> | null>(null);

  const clearSession = useCallback(() => {
    tokenRef.current = null;
    // No screen is left that shows a tenant, and no answer about this session matters any more.
    shownTenantRef.current = null;
    wantedTenantRef.current = null;
    questionRef.current += 1;
    endedRef.current += 1;
    refreshInFlightRef.current = null;
    if (mountedRef.current) setUser(null);
  }, []);

  const refreshClient = useMemo(
    () => createTerpClient({ baseUrl, credentials: "include" }),
    [baseUrl],
  );

  const refreshAccessToken = useCallback((): Promise<string | null> => {
    const existing = refreshInFlightRef.current;
    if (existing) return existing;
    const ended = endedRef.current;
    const attempt = refreshClient
      .POST("/api/v1/auth/refresh", { signal: bootTimeout() })
      .then(({ data, error }) => {
        // An answer arrived, whatever it said: the backend is reachable.
        noAnswerRef.current = false;
        if (error || !data || endedRef.current !== ended) {
          return null;
        }
        tokenRef.current = data.access_token;
        return data.access_token;
      })
      .catch(() => {
        // No answer: a refused connection, a dead proxy target, or the timeout above.
        noAnswerRef.current = true;
        return null;
      })
      .finally(() => {
        if (refreshInFlightRef.current === attempt) refreshInFlightRef.current = null;
      });
    refreshInFlightRef.current = attempt;
    return attempt;
  }, [refreshClient]);

  // Set below: the client needs it, and it needs the client.
  const tenantRefusedRef = useRef<(named: string | null) => void>(() => undefined);

  // One client per provider; its middleware reads the live token from the ref, sends refresh
  // cookies, and on a 401 tries one refresh+replay before clearing the session (ADR 0054/0031).
  const client = useMemo(
    () =>
      createAuthClient(baseUrl, () => tokenRef.current, {
        refreshAccessToken,
        onUnauthorized: clearSession,
        getSession: () => endedRef.current,
        getTenant: () => tenantRef.current ?? null,
        onTenantRefused: (named) => tenantRefusedRef.current(named),
      }),
    [baseUrl, clearSession, refreshAccessToken],
  );

  /** Load the page again from its start, so nothing of a tenant stays on the screen. */
  const startAgain = useCallback((): void => {
    leavingRef.current = true;
    window.location.assign("/");
  }, []);

  const uncover = useCallback((): void => {
    if (!coveredRef.current) return;
    coveredRef.current = false;
    if (mountedRef.current) setLoading(false);
  }, []);

  /**
   * Ask who is signed in and where they work, and show the app to them. It is about the tenant they
   * just chose, or the one this tab has. When that one is not theirs (any more) the server is asked
   * without a name, and says the one there is, if there is one.
   *
   * Until the answer is there every other request goes on naming the tenant that is on the screen.
   * When another question was asked in the meantime, only the answer to that one is used, for both.
   * After they signed out no answer changes anything, and each gets its own.
   */
  const lookUp = useCallback((): Promise<CurrentUser> => {
    const question = (questionRef.current += 1);
    const ended = endedRef.current;
    const wanted = wantedTenantRef.current;
    const named = wanted ?? tenantRef.current ?? null;
    const ask = async (): Promise<CurrentUser> => {
      const me = await loadCurrentUser(client, named);
      const refused = named !== null && me.tenancy && !me.tenancy.current;
      return refused ? loadCurrentUser(client, null) : me;
    };
    const use = (me: CurrentUser): CurrentUser => {
      if (!mountedRef.current) return me;
      const now = me.tenancy?.current?.id ?? null;
      if (!leavingRef.current) {
        if (named !== now) forgetTenant(me.tenancy ? named : null);
        // Named from now on, so being added to a second one stops nothing in this tab.
        if (now !== null) (now === wanted ? rememberTenant : stayInTenant)(now);
      }
      if (shownTenantRef.current !== null && shownTenantRef.current !== now && !coveredRef.current) {
        startAgain();
        return me;
      }
      shownTenantRef.current = now;
      tenantRef.current = now;
      wantedTenantRef.current = null;
      setUser(me);
      uncover();
      return me;
    };
    const overtaken = () =>
      questionRef.current !== question && endedRef.current === ended ? lastAnswerRef.current : null;
    const answer = ask().then(
      (me) => overtaken() ?? (questionRef.current === question ? use(me) : me),
      (error: unknown) => {
        const last = overtaken();
        if (last === null) throw error;
        return last;
      },
    );
    lastAnswerRef.current = answer;
    return answer;
  }, [client, startAgain, uncover]);

  const refreshTenant = useCallback(async (): Promise<void> => {
    if (tokenRef.current !== null) await lookUp();
  }, [lookUp]);

  const askedAgainRef = useRef(false);
  tenantRefusedRef.current = (named) => {
    // One question for all that were refused at once, and none for a tenant that was left already.
    if (askedAgainRef.current || named !== tenantRef.current) return;
    askedAgainRef.current = true;
    void refreshTenant()
      .catch(() => undefined) // The screen that was refused says so itself.
      .finally(() => {
        askedAgainRef.current = false;
      });
  };

  const chooseTenant = useCallback(
    async (id: string): Promise<boolean> => {
      const shown = shownTenantRef.current;
      // Unless they are on their way to another one.
      if (id === shown && wantedTenantRef.current === null && !leavingRef.current) return true;
      if (shown !== null && rememberTenant(id)) {
        startAgain();
        return true;
      }
      // A browser that keeps nothing would come back where it was. So there the app is taken off the
      // screen, and put back when it is known where they work.
      if (shown !== null) {
        coveredRef.current = true;
        setLoading(true);
      }
      wantedTenantRef.current = id;
      try {
        const me = await lookUp();
        return me.tenancy?.current?.id === id;
      } finally {
        if (wantedTenantRef.current === id) wantedTenantRef.current = null;
        if (shown !== null) uncover();
      }
    },
    [lookUp, startAgain, uncover],
  );

  const login = useCallback(
    async (credentials: Credentials): Promise<CurrentUser> => {
      const token = unwrap(await client.POST("/api/v1/auth/login", { body: credentials }));
      if (!token) {
        throw new Error("login failed");
      }
      tokenRef.current = token.access_token;
      const me = await lookUp();
      setUnreachable(false);
      return me;
    },
    [client, lookUp],
  );

  const logout = useCallback(async (): Promise<void> => {
    try {
      await client.POST("/api/v1/auth/logout", {});
    } finally {
      clearSession();
    }
  }, [client, clearSession]);

  const refresh = useCallback(async (): Promise<CurrentUser | null> => {
    const startingToken = tokenRef.current;
    const ended = endedRef.current;
    const token = await refreshAccessToken();
    // Unmounted while the request was out: there is no session left to restore, so ask
    // for no user and set nothing.
    if (!mountedRef.current) return null;
    if (!token) {
      if (endedRef.current === ended && tokenRef.current === startingToken) clearSession();
      return null;
    }
    const asked = lookUp();
    const question = questionRef.current;
    const me = await asked.catch(() => null);
    if (!mountedRef.current) return null;
    if (!me) {
      if (tokenRef.current === token && questionRef.current === question) clearSession();
      return null;
    }
    return me;
  }, [clearSession, lookUp, refreshAccessToken]);

  // Finish an in-flight SSO redirect: clean the URL first (the code/state are single-use
  // and must not survive a reload), then exchange them for a normal Terp session.
  const completePendingSso = useCallback(
    async (pending: SsoCallbackParams): Promise<void> => {
      const ended = endedRef.current;
      let installed = false;
      try {
        const token = await completeSsoCallback(client, pending.provider, pending);
        if (!mountedRef.current) return;
        tokenRef.current = token;
        installed = true;
        await lookUp();
      } catch (error) {
        // Not the token of somebody who signed in another way in the meantime.
        if (installed && endedRef.current === ended) tokenRef.current = null;
        if (mountedRef.current) setSsoError(error);
      }
    },
    [client, lookUp],
  );

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    const boot = async (): Promise<void> => {
      const landing = ssoPendingRef.current;
      ssoPendingRef.current = { params: null, atCallback: false };
      if (landing?.atCallback && typeof window !== "undefined") {
        window.history.replaceState(window.history.state, "", "/");
      }
      if (landing?.params) {
        await completePendingSso(landing.params);
        return;
      }
      if (landing?.atCallback) {
        // The IdP redirected back without a usable code (e.g. the user denied
        // consent): a failed SSO attempt, not a normal boot.
        setSsoError(new Error("SSO sign-in was not completed"));
        return;
      }
      await refresh();
      // Unmounted, or replaced by a newer boot, while the check was out: what it found is
      // no longer this boot's to report.
      if (cancelled) return;
      if (noAnswerRef.current) {
        // The console half of the same message. The screen tells whoever is looking at
        // the app; this tells whoever has devtools open, which for this failure is the
        // person most likely to be looking for it.
        console.warn(
          `[terp] the API at ${baseUrl} did not answer the boot session check within ` +
            `${BOOT_REQUEST_TIMEOUT_MS}ms. Is the backend running, and is the dev ` +
            "server's proxy target pointing at it? Nothing else will render until it " +
            "answers.",
        );
        setUnreachable(true);
      }
    };
    void boot().finally(() => {
      if (!cancelled) setLoading(false);
    });
    return () => {
      cancelled = true;
    };
  }, [baseUrl, completePendingSso, refresh]);

  const auth = useMemo<AuthSession>(
    () => ({
      login,
      logout,
      refresh,
      currentUser: () => user,
      loading: () => loading,
      unreachable: () => unreachable,
      // `module` names the module the action happens in, so a role inside it, or in the tenant the
      // caller works in, can raise the answer. Omitted, the gate is the global rank exactly as before — which is the honest
      // default for a screen that is not a module's own, and keeps every existing caller
      // correct rather than silently widened.
      can: (action: Action, module?: string) =>
        user
          ? canPerform(rankIn(user, module), action, thresholds ?? rankThresholds(user))
          : false,
    }),
    [login, logout, refresh, user, loading, unreachable, thresholds],
  );

  const beginSso = useCallback(
    async (provider: string): Promise<void> => {
      setSsoError(null);
      const url = await fetchSsoAuthorizationUrl(client, provider);
      window.location.assign(url);
    },
    [client],
  );

  const sso = useMemo<SsoSession>(
    () => ({ begin: beginSso, error: ssoError }),
    [beginSso, ssoError],
  );

  const tenancy = user?.tenancy;
  const tenant = useMemo<TenantSession>(
    () => ({
      current: tenancy?.current ?? null,
      enabled: Boolean(tenancy),
      several: tenancy?.several ?? false,
      choose: chooseTenant,
      refresh: refreshTenant,
    }),
    [tenancy, chooseTenant, refreshTenant],
  );

  const value = useMemo<TerpContextValue>(
    () => ({
      baseUrl,
      client,
      auth,
      sso,
      tenant,
      // The session is gone at once, and the user only when this renders again.
      screenEnds: () => leavingRef.current || (user !== null && tokenRef.current === null),
    }),
    [baseUrl, client, auth, sso, tenant, user],
  );

  return <TerpContext.Provider value={value}>{children}</TerpContext.Provider>;
}

function useTerp(): TerpContextValue {
  const ctx = useContext(TerpContext);
  if (!ctx) {
    throw new Error("useTerpClient / useAuth must be used within a <TerpProvider>");
  }
  return ctx;
}

const never = (): boolean => false;

/**
 * Whether what is on the screen is about to go by itself: the session has just ended, or the
 * framework is loading the page again because the person works in another tenant now.
 * Internal: a page with unsaved work must not hold them where they were.
 */
export function useScreenEnds(): () => boolean {
  return useContext(TerpContext)?.screenEnds ?? never;
}

/**
 * The typed API client, authenticated with the current session token.
 *
 * Pass your app's generated `paths` to type calls to your OWN endpoints. It is the one
 * shared client (the base-profile login / me / logout calls in {@link TerpProvider} use the
 * same instance), re-typed to your contract:
 *
 * ```ts
 * import type { paths } from "./api/schema"; // openapi-typescript output of your backend
 * const client = useTerpClient<paths>();
 * const { data } = await client.GET("/api/v1/invoices/", {});
 * ```
 *
 * The default types the base-profile endpoints bundled in `@terpjs/contract`.
 */
export function useTerpClient<AppPaths extends {} = ContractPaths>(): TerpClientFor<AppPaths> {
  return useTerp().client as unknown as TerpClientFor<AppPaths>;
}

/** @internal The configured backend origin for sanctioned transport hooks. */
export function useTerpBaseUrl(): string {
  return useTerp().baseUrl;
}

/** The current {@link AuthSession}: login / logout / refresh / currentUser / can. */
export function useAuth(): AuthSession {
  return useTerp().auth;
}

/** The current {@link SsoSession}: begin an SSO login, or read the last SSO failure. */
export function useSso(): SsoSession {
  return useTerp().sso;
}

/** The current {@link TenantSession}: where the caller works, and how to work somewhere else. */
export function useTenant(): TenantSession {
  return useTerp().tenant;
}
