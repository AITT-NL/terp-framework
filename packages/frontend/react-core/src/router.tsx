import {
  createRootRoute,
  createRoute,
  createRouter,
  isNotFound,
  CatchBoundary,
  Link,
  Outlet,
  useNavigate,
  useParams,
  useMatch,
  useRouter,
  useRouterState,
  useSearch,
  type AnyRoute,
  type ErrorComponentProps,
  type NotFoundRouteProps,
  type RouterHistory,
} from "@tanstack/react-router";
import type { ComponentType, ReactNode } from "react";
import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from "react";
import { indexRouteParams, isRouteParam } from "@terpjs/contract";
import type {
  CurrentUser,
  ModuleManifest,
  ModuleRoute,
  NavGroup,
  RouteParamKinds,
  UiText,
} from "@terpjs/contract";

import { ArrivalContext, useScreenAt, useTabTitle, type Arrival } from "./arrival";
import { brandMark } from "./BrandMark";
import { AppShell } from "./AppShell";
import { rankIn } from "./capabilities";
import { SwitchTenant } from "./ChooseTenant";
import { ErrorState, describeError } from "./ErrorState";
import { Page } from "./Page";
import { ProfileView } from "./ProfileView";
import type {
  TerpNavigateTarget,
  TerpRouteParamName,
  TerpRouteParams,
  TerpRoutePath,
  TerpRouteSearch,
} from "./routeTypes";
import { LAYOUT_CONTRACTS, LayoutContractContext } from "./layoutContract";
import {
  BRAND_FIELDS,
  resolveLayoutDeclaration,
  type LayoutDeclaration,
} from "./layoutDeclaration";
import { isDeclarationVisible, routesBelow, visibleNav, type NavVisibilityContext } from "./nav";
import { NavLinkContext, VisibleNavContext } from "./navLink";
import type { NavLinkRenderer } from "./navLink";
import { PageMarkerContext } from "./pageMarker";
import { TrailLabelsContext, TrailMemoryContext, trailMemory } from "./trailMemory";
import {
  RouteSearchContext,
  canonicalRoutePath,
  declaredSearchKeys,
  indexSearchKeys,
  useRouteSearchIndex,
} from "./routeSearch";
import { useAuth } from "./TerpProvider";
import { Code } from "./typography";
import { Button } from "./ui/Button";
import { UserMenu } from "./UserMenu";
import { resolveUiText, useStrings, useUiText } from "./uiText";

/** Default role-name -> minimum rank map (the bundled viewer/editor/admin ladder). */
export const DEFAULT_ROLE_RANKS: Record<string, number> = {
  viewer: 10,
  editor: 20,
  admin: 30,
};

/** The built-in profile / settings route (an app manifest claiming the path wins). */
export const PROFILE_PATH = "/profile";

/** The built-in page to work in another tenant (ADR 0284); an app manifest claiming the path wins. */
export const SWITCH_TENANT_PATH = "/switch-tenant";

/**
 * How long a routed view may go unframed in development before the page-archetype guard refuses it.
 *
 * The window used to be one macrotask, and one macrotask does not mean what the guard said it
 * meant. The case the grace exists for — an inner component resolving lazily — is a dynamic
 * `import()`, so the frame lands a *chunk fetch* later and never on the next tick; a view
 * framing on a plain `useEffect` → `setState` → commit can lose the race too, because that
 * commit goes through React's scheduler while the deadline is a timer, and on a loaded machine
 * the timer wins. Both shapes were refused.
 *
 * Refusing late only delays a message that a developer reads, so the budget is deliberately
 * generous. It is still a deadline: absence only becomes a fact once something declares the
 * waiting over, so a chunk slower than this is refused.
 *
 * That is why nothing is refused in a production build: there a slow answer is as likely as a
 * missing frame, and the refusal took a working screen away from the person who used it. The
 * build-time half is `terp verify --profile full`, which opens the app's screens (ADR 0257) and is red
 * on one that shows no page, whether this guard speaks or not. No lint rule reads the source for it.
 */
const ARCHETYPE_GRACE_MS = 2_000;

/**
 * Every page archetype by name, the plain `Page` first and the rest read from the standard
 * contract's slot table, for the refusal's message: written out by hand, it named the four
 * archetypes it was first written with for releases after four more shipped.
 */
const ARCHETYPE_NAMES = (() => {
  const names = ["Page", ...Object.keys(LAYOUT_CONTRACTS.standard?.slots ?? {})];
  return `${names.slice(0, -1).join(", ")} or ${names.at(-1)}`;
})();

/**
 * Translate a manifest path into TanStack Router's dialect.
 *
 * `ModuleManifest` is stack-agnostic (the same manifest is meant to drive a SvelteKit
 * adapter, where a param is `[id]`), so it spells a parameter the neutral way: `:id`.
 * TanStack wants `$id`. Passing the manifest path through untranslated produced the
 * worst possible failure — a route that simply never matches, caught by nothing: not
 * the boundary lint, not typecheck, not the build, just a 404 at runtime for anyone who
 * followed the documented example. Both spellings are accepted (`$id` is what shipped
 * before this translation existed and what existing apps wrote); `:id` is canonical.
 */
export function routerPath(path: string): string {
  return path.replace(/(^|\/):([A-Za-z_][A-Za-z0-9_]*)/g, "$1$$$2");
}

/** Read the router's params bag, whatever route matched (a hook: it reads router state). */
function useCurrentParams(): Record<string, string | undefined> {
  return useParams({ strict: false }) as Record<string, string | undefined>;
}

const ParamContext = createContext<ReturnType<typeof indexRouteParams>>(new Map());

function invalidParam(kinds: RouteParamKinds | undefined, values: Record<string, unknown> | undefined) {
  return kinds && Object.keys(kinds).find((key) => !isRouteParam(kinds[key]!, values?.[key]));
}

/** The shared refusal both param reads raise, phrased as a directive. */
function missingParam(name: string, params: Record<string, string | undefined>): Error {
  const seen = Object.keys(params);
  return new Error(
    `Route param "${name}" is not present on the current route (params seen: ` +
      `${seen.length > 0 ? seen.join(", ") : "none"}). A param is declared in the ` +
      `module manifest's route path (e.g. "/records/:${name}") and must be read ` +
      "under that route — check the name against the manifest, and run `terp routes` " +
      "if the manifest changed.",
  );
}

/**
 * Read one route param by name, fail closed — the untyped core.
 *
 * Internal on purpose. The app-facing {@link useRouteParam} checks the name against the
 * app's generated route table, and this package's own packaged screens (the admin area)
 * must NOT be checked against it: their routes come from this package's manifest, not
 * from the app's, so constraining them to the app's declared params would fail an app
 * that simply declares no params of its own. A packaged screen's route correctness is
 * this package's own test surface.
 */
export function useDeclaredParam(name: string): string {
  const params = useCurrentParams();
  const value = params[name];
  if (value === undefined) {
    throw missingParam(name, params);
  }
  return value;
}

/**
 * Read one route param, fail closed when it is absent.
 *
 * The name is checked against the app's generated route table when there is one
 * ({@link TerpRouteParamName} — every param name any manifest route declares), and is
 * a plain `string` before `terp routes` has generated. Either way a name the *current*
 * route did not declare throws a directive error instead of silently yielding
 * `undefined`, which is what the raw `useParams({ strict: false }) as {…}` cast did.
 *
 * Reach for {@link useRouteParams} when you want the exact, per-route check: keyed by
 * the route path, it refuses a param that route does not declare, not merely one no
 * route declares.
 */
export function useRouteParam(name: TerpRouteParamName): string {
  return useDeclaredParam(name);
}

/**
 * Read a declared route's params as a typed object — the exact read (ADR 0092).
 *
 * ```tsx
 * const { recordId } = useRouteParams("/records/:recordId");
 * ```
 *
 * Once `terp routes` has generated the app's route table, the path must be one the
 * manifests declare and the returned object carries exactly that route's params, so a
 * typo in either the path or a param name is a typecheck error rather than a runtime
 * surprise. Before generating, the path is a plain `string` and the result is a
 * string-keyed record.
 *
 * The path is the manifest's stack-agnostic spelling (`:recordId`). Every declared
 * param must be present at runtime; a missing one fails closed, which is how a stale
 * generated table (manifest changed, `terp routes` not re-run) surfaces as an error
 * naming the param instead of `undefined` flowing into a request.
 */
export function useRouteParams<P extends TerpRoutePath>(path: P): TerpRouteParams<P> {
  const params = useCurrentParams();
  const kinds = useContext(ParamContext).get(canonicalRoutePath(path));
  const invalid = invalidParam(kinds, params);
  if (invalid) throw new Error(`Invalid ${invalid} on ${path}. Read raw recovery values with useRouteParam.`);
  const declared = declaredParamNames(path);
  const resolved: Record<string, string> = {};
  for (const name of declared) {
    const value = params[name];
    if (value === undefined) {
      throw missingParam(name, params);
    }
    resolved[name] = value;
  }
  return resolved as TerpRouteParams<P>;
}

/** The param names a manifest path declares, in declaration order (`:name` segments). */
function declaredParamNames(path: string): string[] {
  return [...path.matchAll(/(?:^|\/)[:$]([A-Za-z_][A-Za-z0-9_]*)/g)].map((match) => match[1]!);
}

/**
 * Navigate to a declared route, with that route's params (ADR 0092).
 *
 * ```tsx
 * const navigate = useTerpNavigate();
 * void navigate({ to: "/records/:recordId", params: { recordId: row.id } });
 * ```
 *
 * The reason to prefer this over the router's own `navigate`: once the route table is
 * generated, an undeclared path is a typecheck error, a parameterised route *requires*
 * its params, and the param names are the manifest's. A typo'd path was previously a
 * dead link that shipped green — nothing checked it, because the route tree is built at
 * runtime. Paths are written in the manifest spelling and translated to the router's
 * dialect here ({@link routerPath}), so callers never hold two spellings.
 */
export function useTerpNavigate(): (target: TerpNavigateTarget) => Promise<void> {
  const navigate = useNavigate();
  const declarations = useContext(ParamContext);
  return useCallback((target: TerpNavigateTarget) => {
    const kinds = declarations.get(canonicalRoutePath(target.to));
    const invalid = invalidParam(kinds, target.params);
    if (invalid) throw new Error(`Invalid ${invalid} on ${target.to}. Expected ${kinds![invalid]}.`);
    return navigate({
      to: routerPath(target.to),
      replace: target.replace,
      // The reducer form, not a bare object: on a router whose route tree is built at
      // runtime TanStack types `params` as a reducer (or `true`), and merging over the
      // previous params is also the honest semantic for an in-place param change.
      params: (previous: Record<string, unknown>) => ({ ...previous, ...(target.params ?? {}) }),
      // Search is REPLACED, not merged (ADR 0096). Merging reads as convenient and is the
      // wrong default for the case this exists to serve: clearing a filter means sending
      // the key as undefined, and a merge would keep the old value instead — so "clear"
      // would silently not clear. A screen that wants to keep other keys passes them,
      // which is also the only form that stays checkable against the declared key set.
      search: dropUndefined(target.search),
    });
  }, [declarations, navigate]);
}

/**
 * Drop `undefined` values so a cleared filter leaves the URL instead of appearing as
 * `?status=undefined`, and an all-cleared search yields a bare path.
 */
function dropUndefined(
  search: Record<string, string | undefined> | undefined,
): Record<string, string> {
  const kept: Record<string, string> = {};
  for (const [key, value] of Object.entries(search ?? {})) {
    if (value !== undefined) {
      kept[key] = value;
    }
  }
  return kept;
}

/**
 * Read the current route's declared query-string keys (ADR 0096).
 *
 * ```tsx
 * const { status, page } = useRouteSearch("/records");
 * ```
 *
 * Every key is `string | undefined`, because a query parameter is text and is absent
 * until someone sets it — so a screen destructures with defaults rather than branching on
 * a bag of `unknown`. Reading a key the route did not declare is a typecheck error once
 * `terp routes` has generated; before that the shape is loose, exactly like the params
 * helpers. Undeclared keys present in the URL are **not** returned: the declaration is the
 * surface, so a stray key someone hand-typed cannot leak into a screen's logic.
 */
export function useRouteSearch<P extends TerpRoutePath>(path: P): TerpRouteSearch<P> {
  const search = useSearch({ strict: false }) as Record<string, unknown>;
  const declared = declaredSearchKeys(useRouteSearchIndex(), path);
  const resolved: Record<string, string | undefined> = {};
  for (const name of declared) {
    const value = search[name];
    resolved[name] = typeof value === "string" ? value : undefined;
  }
  return resolved as TerpRouteSearch<P>;
}

export interface BuildAppRouterOptions {
  /** Maps a manifest route's `view` id to the component that renders it. */
  views: Record<string, ComponentType>;
  /** App title shown in the shell's sidebar brand. */
  title: UiText;
  /** Brand mark in the sidebar (any rendered node); default: the placeholder TerpMark. */
  logo?: ReactNode;
  /**
   * The dark-theme brand mark ({@link AppShell.logoDark}); the stylesheet picks per appearance.
   *
   * Forwarded because it was not, which made it the third slot to exist on the shell and be
   * unreachable from the entry points every app uses — after `headerActions`, which this ADR's
   * own Context complains about. This one was worse than unreachable: the project template
   * instructs every new app to pass `logoDark` to `renderTerpApp`, so the documented example
   * did not typecheck.
   */
  logoDark?: ReactNode;
  /** App-specific actions in the header. */
  headerActions?: ReactNode;
  /** Keep a compact action beside the phone menu. Defaults to a separate wrapping row. */
  mobileHeaderActions?: "inline" | "row";
  /** Footer line under the content; default: a muted line with the app title. */
  footer?: ReactNode;
  /**
   * Cap routed content at the published measure, with each page's header on the full track
   * ({@link AppShell.contentWidth}); default `"full"`, which changes nothing.
   */
  contentWidth?: "full" | "measured";
  /**
   * App-wide density ({@link AppShell.density}). **No default** — omitting it stamps nothing, so
   * an app's own `data-density` on `<html>` still reaches the tree.
   */
  density?: "comfortable" | "compact";
  /**
   * Where the primary navigation lives on desktop ({@link AppShell.navPlacement}): the
   * full-height `"sidebar"` (default, and what every shell renders today) or `"header"`, a
   * horizontal row in the header with no sidebar at all. Below the mobile breakpoint both are
   * the drawer.
   */
  navPlacement?: "sidebar" | "header";
  /**
   * The app's navigation groups ({@link AppShell.navGroups}), which manifest items reference by
   * `NavItem.group`. Omit for the flat, unlabelled sidebar every app renders today.
   *
   * Prefer {@link BuildAppRouterOptions.layout}: `shell.navGroups` in the app's own
   * `frontend/layout-contract.json` says the same thing in the one document a tool can read and
   * rewrite. Declaring the groups in both places is refused rather than silently resolved.
   *
   * A duplicate id is refused here rather than tolerated: it is an authoring error with no
   * legitimate transient form, and composition time is where it can be reported once instead of
   * on every render. An item naming an *undeclared* group is the opposite case and is not an
   * error at all — modules ship independently of the app, so `groupNav` lets it fall open.
   */
  navGroups?: readonly NavGroup[];
  /**
   * Role-name -> minimum rank; an unknown role is denied (fail closed). Defaults to the app's own
   * roles, from `/me`, so an app that names its own needs no map here (ADR 0283).
   */
  roleRanks?: Record<string, number>;
  /** Rendered when the current user may not access a route (default: a simple message). */
  unauthorized?: ComponentType;
  /**
   * Opt into a slot-typed layout contract (ADR 0079), e.g. `"standard"`: every routed
   * archetype's body slot then accepts only the components the contract allows there,
   * verified at runtime (fail closed) with the same directive message the
   * `terp/layout-contract` lint rule phrases.
   *
   * Prefer {@link BuildAppRouterOptions.layout}. This option used to carry the instruction
   * "keep it in sync with the app's checked-in `layout-contract.json`", which is a defect
   * written as advice and, since this function began reading that file, worse than stale:
   * doing what the sentence said is now refused as one fact declared twice, even when the two
   * agree. Omit both for today's archetype-only behavior.
   */
  layoutContract?: string;
  /**
   * The app's checked-in layout declaration (`frontend/layout-contract.json`, imported).
   *
   * The file the `terp/layout-contract` lint rule already reads, now read by the runtime half
   * too, so `contract` is declared once instead of once per half. It also carries the palette
   * the app opens on and the shell's own shape — `density`, `navPlacement`, `contentWidth` and
   * the `navGroups` a module's `NavItem.group` names by id — all of which shipped as options
   * here and were therefore out of reach of anything that edits files rather than code.
   *
   * The authoritative list is `TOP_LEVEL_KEYS` and `SHELL_KEYS` in
   * {@link ./layoutDeclaration}, and the published `layout.manifest.json` beside them. This
   * sentence is a restatement and has already drifted once.
   *
   * Declaring a key here AND passing the matching option is refused — see
   * {@link resolveLayoutDeclaration}.
   */
  layout?: LayoutDeclaration;
  /** Router history (e.g. `createMemoryHistory`); omit for the browser history. */
  history?: RouterHistory;
}

/** Whether a user with `roleRank` (null = signed out) may access a route requiring `role`. */
function allows(
  roleRanks: Record<string, number>,
  roleRank: number | null,
  role: string | undefined,
): boolean {
  if (roleRank === null) {
    return false;
  }
  if (role === undefined) {
    return true; // any authenticated user
  }
  const required = roleRanks[role];
  return required !== undefined && roleRank >= required;
}

function DefaultUnauthorized() {
  return <p>{useStrings().unauthorized}</p>;
}

/** The heading of a page that failed. It is the `errorTitle` of a message, without the full stop of a sentence. */
function useFailedTitle(): string {
  return useStrings().errorTitle.replace(/[.。]$/, "");
}

/**
 * The page for an address of nothing: one that no route has, a value of another kind (ADR 0277), or a
 * screen that throws `notFound()`.
 */
function InvalidAddress() {
  const strings = useStrings();
  return (
    <Page title={useFailedTitle()}>
      <ErrorState title={strings.errorCodeNotFound} />
    </Page>
  );
}

/** What the root route shows for an address that no route has: the page the app gave the router, else {@link InvalidAddress}. */
function NoSuchRoute(props: NotFoundRouteProps) {
  // No route, so no frame of a routed screen says that this is another page.
  useScreenAt(useRouterState({ select: (state) => state.location.pathname }));
  const Missing = useRouter().options.defaultNotFoundComponent;
  return Missing ? <Missing {...props} /> : <InvalidAddress />;
}

/**
 * What a person is told of a failure, and the one thing to do about it. React has already written the
 * error itself to the console, and only development shows it here.
 */
function Failure({ error }: { error: unknown }) {
  const strings = useStrings();
  return (
    <>
      <ErrorState
        title={strings.pageFailedTitle}
        description={strings.pageFailedDescription}
        action={<Button onClick={() => window.location.reload()}>{strings.reloadPage}</Button>}
      />
      {import.meta.env.DEV && <Code block>{describeError(error) ?? String(error)}</Code>}
    </>
  );
}

/**
 * What stands in the place of a screen that threw, or a part of which could not be loaded. Only the
 * screen is replaced, so the menu stays and leads on.
 */
function ScreenFailed({ error }: { error: unknown }) {
  return <Page title={useFailedTitle()}><Failure error={error} /></Page>;
}

/**
 * What the boundary around a screen shows: the router's page for a failure, which is
 * {@link ScreenFailed} unless the app set its own. A screen that throws `notFound()` did not fail.
 */
function InsteadOfScreen(props: ErrorComponentProps) {
  const Failed = useRouter().options.defaultErrorComponent ?? ScreenFailed;
  return isNotFound(props.error) ? <InvalidAddress /> : <Failed {...props} />;
}

/** The name of the app, also when its translation is missing: that may be why the shell failed. */
function useNameOfFailedApp(app: UiText): string {
  const resolve = useUiText();
  try {
    return resolve(app);
  } catch {
    return resolveUiText(app);
  }
}

/** What is left when the shell itself fails, framed as the other pages without a shell are. */
function ShellFailed({ error, app }: { error: unknown; app: UiText }) {
  const title = useFailedTitle();
  useTabTitle(title, useNameOfFailedApp(app));
  return (
    <main data-terp="login-view">
      <div data-terp="login-card">
        <h1 data-terp="login-title">{title}</h1>
        <Failure error={error} />
      </div>
    </main>
  );
}

/** What the root route shows: the router's page for a failure when the app set its own, else {@link ShellFailed}. */
function InsteadOfShell({ app, ...props }: ErrorComponentProps & { app: UiText }) {
  const Failed = useRouter().options.defaultErrorComponent;
  return Failed && Failed !== ScreenFailed ? <Failed {...props} /> : <ShellFailed {...props} app={app} />;
}

/**
 * Build a TanStack Router from module manifests. The root route renders the {@link AppShell}
 * (logo + title brand, a role-filtered icon/label sidebar of TanStack `Link`s, the
 * {@link UserMenu} pinned at the sidebar's bottom, the sticky header with the sidebar
 * toggle, app actions and the footer) around an `<Outlet/>`; each manifest
 * route mounts its `view`, gated by the route's `role` (an unknown role is denied). The
 * built-in {@link ProfileView} mounts at {@link PROFILE_PATH} unless a manifest claims that
 * path. Wrap the returned router in `<TerpProvider><RouterProvider router={router}/></TerpProvider>`.
 */
export function buildAppRouter(
  manifests: readonly ModuleManifest[],
  options: BuildAppRouterOptions,
) {
  const visibilityOf = (user: CurrentUser | null): NavVisibilityContext => ({
    canSeeRole: (role, module) =>
      allows(
        options.roleRanks ?? user?.role_ranks ?? DEFAULT_ROLE_RANKS,
        user === null ? null : rankIn(user, module),
        role,
      ),
    permissions: user?.permissions ?? [],
  });
  const Unauthorized = options.unauthorized ?? DefaultUnauthorized;
  // The declaration and the options collapse into one set before anything reads them, so
  // every consumer below sees a single answer per key and cannot pick a different precedence.
  const layout = resolveLayoutDeclaration(options.layout, {
    contract: options.layoutContract,
    density: options.density,
    navPlacement: options.navPlacement,
    contentWidth: options.contentWidth,
    navGroups: options.navGroups,
  });
  const layoutContract = layout.contract ?? null;
  if (layoutContract !== null && LAYOUT_CONTRACTS[layoutContract] === undefined) {
    throw new Error(
      `Unknown layout contract "${layoutContract}"; known contracts: ` +
        Object.keys(LAYOUT_CONTRACTS).join(", ") +
        ".",
    );
  }
  // An authoring error with no legitimate transient form, so it is refused here rather than
  // absorbed. `groupNav` itself stays total — first declaration wins — because it runs on every
  // render and a render must not be able to throw; this runs once, when the app is composed.
  // Deliberately NOT symmetrical with an item naming an undeclared group, which is not an error
  // at all: a module ships on its own schedule, so that is the normal state of an app mid-adoption
  // and it falls open.
  // Over the RESOLVED list, so one refusal covers a group declared in the file and a group
  // passed as an option alike — which is also why `resolveLayoutDeclaration` does not restate it.
  // The brand's two slots, each declarable as a checked-in PATH or passed as a rendered
  // element. Refused together for the reason every other doubly-declared key is, and refused
  // HERE rather than in the resolver because a path and an element are not comparable values:
  // the resolver's message names both, and there is nothing to name on the code side but the
  // fact that something was passed.
  const brandConflicts = BRAND_FIELDS.filter(
    (slot) => layout.brand?.[slot] !== undefined && options[slot] !== undefined,
  );
  if (brandConflicts.length > 0) {
    throw new Error(
      `frontend/layout-contract.json declares shell.brand.${brandConflicts.join(" and shell.brand.")}` +
        ` and the bootstrap options pass ${brandConflicts.join(" and ")}. Declare each mark in ` +
        "one place: the file is what a tool can read and rewrite, so prefer it and drop the option.",
    );
  }

  const duplicateGroups = (layout.navGroups ?? [])
    .map((group) => group.id)
    .filter((id, index, ids) => ids.indexOf(id) !== index);
  if (duplicateGroups.length > 0) {
    throw new Error(
      "Terp navGroups declare duplicate id(s): " +
        [...new Set(duplicateGroups)].join(", ") +
        ". Each group id is referenced by NavItem.group and must be declared once.",
    );
  }
  const missingViews = manifests.flatMap((manifest) =>
    manifest.routes.flatMap((route) =>
      [route.view, route.invalidParamsView]
        .filter((name) => name !== undefined && options.views[name] === undefined)
        .map((name) => `${manifest.name}:${route.path} -> ${name}`),
    ),
  );
  if (missingViews.length > 0) {
    throw new Error(
      "Terp route(s) reference missing view(s): " + missingViews.join(", "),
    );
  }

  // The runtime half of the search declaration (ADR 0096): the generated table is types
  // only, so `useRouteSearch` reads the keys from the manifests this router was built from,
  // published per router through a context (never a module-level table, which every router
  // in the process would share).
  const searchKeys = new Map(indexSearchKeys(manifests));
  const declarations = indexRouteParams(manifests.flatMap((manifest) => manifest.routes));
  for (const path of [PROFILE_PATH, SWITCH_TENANT_PATH]) {
    if (!searchKeys.has(path)) searchKeys.set(path, []);
  }

  function Shell() {
    const strings = useStrings();
    const router = useRouter();
    const user = useAuth().currentUser();
    const nav = visibleNav(manifests, visibilityOf(user));
    // The shell decides which nav item is current and needs the path to do it. Selected, so the
    // subscription re-renders only when the pathname itself changes — the same mechanism
    // ModuleNav already uses.
    const pathname = useRouterState({ select: (state) => state.location.pathname });
    // Memoised, and this is a fix for a regression the line above introduces rather than
    // tidying. `Shell` used to re-render only when `useAuth()` changed; it now re-renders on
    // every navigation. `Outlet` is memoised with no props, so a re-render alone bails out at
    // that boundary and the routed subtree is untouched — but a CONTEXT VALUE punches straight
    // through a memo bailout, and this value is used as a component (Breadcrumbs and HubCard
    // render it through useNavLink), so an unstable identity is worse than a re-render: it
    // remounts every in-app link in the tree on each navigation.
    const renderNavLink = useCallback<NavLinkRenderer>(
      // `activeOptions={{ exact: true }}` for the same reason the shell's `renderLink`
      // below carries it, and it matters MORE here: this renderer is what `Breadcrumbs`
      // and `HubCard` use, so its job is rendering ANCESTORS. Under the router's default
      // prefix matching every ancestor link matched the URL and was marked active, which
      // on any detail route emitted a second `aria-current="page"` — one on the crumb for
      // `/definitions` and one on the current crumb — plus a stray `.active` class and
      // `data-status="active"` that made an ancestor look like the current page. The fix
      // was applied to the nav and missed on the component whose whole purpose is the
      // trail; exact matching means a crumb is only ever current when it IS the URL, and
      // the current crumb is a span rather than a link.
      ({ to, children, attributes }) => (
        <Link to={to} activeOptions={{ exact: true }} {...attributes}>
          {children}
        </Link>
      ),
      [],
    );
    // What the trail has said about each place, for as long as the app runs (ADR 0173): one map
    // for the shell's lifetime, so a page mounted by the next navigation still finds it. Each
    // routed view binds it to its own path (RouteComponent), never to this location.
    const trailLabels = useRef(new Map<string, string>()).current;
    // Signing out takes the shell away, so the next person starts at a first page again.
    const place = useRef<Arrival["place"]>({ path: null, isNew: false, hasShown: false }).current;
    const app = useUiText()(options.title);
    const arrival = useMemo(() => ({ app, place }), [app, place]);
    return (
      // Publish the router's Link so every layout component that renders an in-app link
      // (Breadcrumbs, HubCard) navigates client-side by default. Forgetting `renderLink`
      // used to degrade the app silently: a raw anchor, a full page reload, no error.
      <NavLinkContext.Provider value={renderNavLink}>
      <TrailLabelsContext.Provider value={trailLabels}>
      <ParamContext.Provider value={declarations}>
      <AppShell
        title={options.title}
        logo={brandMark(layout.brand?.logo) ?? options.logo}
        logoDark={brandMark(layout.brand?.logoDark) ?? options.logoDark}
        headerActions={options.headerActions}
        mobileHeaderActions={options.mobileHeaderActions}
        footer={options.footer}
        contentWidth={layout.contentWidth}
        density={layout.density}
        navPlacement={layout.navPlacement}
        activePath={pathname}
        mobileTitle={pathname === PROFILE_PATH ? strings.settings : undefined}
        nav={nav}
        navGroups={layout.navGroups}
        renderBrandLink={({ to, children }) => (
          <Link to={to} data-terp="appshell-brand">
            {children}
          </Link>
        )}
        // No style objects and no activeProps: the shell's stylesheet owns the link geometry
        // and keys the active route on aria-current="page".
        //
        // The shell supplies that attribute now, and `exact: true` is what makes the router
        // agree instead of arguing. Two facts combine. `aria-current` is not among the props
        // useLinkProps destructures, so a value passed here survives into the rendered anchor;
        // and the router's own active props are spread LAST, but only when it considers the link
        // active. With exact matching, "the router considers it active" implies the link's path
        // equals the URL — which is the longest possible match, so it is always the same item
        // the shell picked. The router can therefore only ever agree, never add a second
        // current item.
        //
        // Prefix matching is what broke that: it marked every ancestor active, so `/settings`
        // and `/settings/users` were both current at `/settings/users`. The old
        // `exact: item.to === "/"` was a workaround for the same thing at the root, and it is
        // gone because the shell's predicate matches on segments and `/` claims nothing else.
        renderLink={(item, children, { active }) => (
          <Link
            to={item.to}
            activeOptions={{ exact: true }}
            aria-current={active ? "page" : undefined}
          >
            {children}
          </Link>
        )}
        navFooter={({ collapsed, closeNavigation }) => (
          <UserMenu
            collapsed={collapsed}
            onSettings={() => {
              closeNavigation();
              void router.navigate({ to: PROFILE_PATH });
            }}
            onSwitchTenant={() => {
              closeNavigation();
              void router.navigate({ to: SWITCH_TENANT_PATH });
            }}
          />
        )}
      >
        <VisibleNavContext.Provider value={nav}>
          <ArrivalContext.Provider value={arrival}>
            <Outlet />
          </ArrivalContext.Provider>
        </VisibleNavContext.Provider>
      </AppShell>
      </ParamContext.Provider>
      </TrailLabelsContext.Provider>
      </NavLinkContext.Provider>
    );
  }

  const rootRoute = createRootRoute({
    component: Shell,
    errorComponent: (props) => <InsteadOfShell {...props} app={options.title} />,
    notFoundComponent: NoSuchRoute,
  });

  function guardedRoute(
    path: string,
    View: ComponentType,
    declaration: Pick<ModuleRoute, "role" | "permission" | "invalidParamsView"> & { hub?: boolean },
    viewName: string,
    below: readonly ModuleRoute[] = [],
    module?: string,
  ): AnyRoute {
    const kinds = declarations.get(canonicalRoutePath(path));
    const recoveryName = declaration.invalidParamsView;
    function RouteComponent() {
      const router = useRouter();
      const user = useAuth().currentUser();
      // The trail's memory, bound to the path THIS view's match is at (ADR 0173): the leaf is
      // remembered as this page's name, never as the name of a location the router has moved on to.
      const trailLabels = useContext(TrailLabelsContext);
      const match = useMatch({ strict: false });
      const { pathname: ownPath, params } = match;
      useScreenAt(ownPath);
      const memory = useMemo(
        () => (trailLabels === null ? null : trailMemory(trailLabels, ownPath)),
        [trailLabels, ownPath],
      );
      // The same resolution the sidebar uses, and using it here is what stops `permission` from
      // becoming a cosmetic gate: hiding a link while leaving its route reachable by URL is not
      // a weaker version of authorization, it is the appearance of it. `role` has never had that
      // asymmetry — it is declared on both NavItem and ModuleRoute — so `permission` does not
      // get to introduce one.
      const allowed = isDeclarationVisible(declaration, visibilityOf(user), below, module);
      if (!allowed) return <Unauthorized />;
      const invalid = invalidParam(kinds, params);
      if (invalid && !recoveryName) return <InvalidAddress />;
      const name = invalid ? recoveryName! : viewName;
      return (
        // Each navigation makes a new match, so choosing the same menu entry tries the screen again.
        <CatchBoundary
          getResetKey={() => match}
          errorComponent={InsteadOfScreen}
          onCatch={(error, info) => {
            if (!isNotFound(error)) router.options.defaultOnCatch?.(error, info);
          }}
        >
          <RouteSearchContext.Provider value={searchKeys}>
            <TrailMemoryContext.Provider value={memory}>
              <LayoutContractContext.Provider value={layoutContract}>
                <ScreenFrame key={name} name={name} Screen={invalid ? options.views[name]! : View} />
              </LayoutContractContext.Provider>
            </TrailMemoryContext.Provider>
          </RouteSearchContext.Provider>
        </CatchBoundary>
      );
    }

    // Key by view so that a recovery page cannot satisfy the destination's page guard.
    function ScreenFrame({ name, Screen }: { name: string; Screen: ComponentType }) {
      // The runtime half of the "every routed view is a page archetype" control: Page
      // (composed by OverviewPage / DetailPage / HubPage) marks the render; in development a
      // routed view that mounted without any archetype in its tree is refused. A production build
      // shows it as it is. The access check above does not depend on this. The check waits `ARCHETYPE_GRACE_MS`
      // so a view whose archetype lands on a follow-up commit — a lazy inner component
      // resolving, a frame behind one render of state — is not refused spuriously; see that
      // constant for why the budget is as generous as it is.
      const marked = useRef(false);
      const [unframed, setUnframed] = useState(false);
      useEffect(() => {
        if (!import.meta.env.DEV || marked.current) {
          return;
        }
        const timer = setTimeout(() => {
          if (!marked.current) {
            setUnframed(true);
          }
        }, ARCHETYPE_GRACE_MS);
        return () => clearTimeout(timer);
      }, []);
      if (unframed && !marked.current) {
        throw new Error(
          `Terp routed view "${name}" must render a react-core page archetype ` +
            `(${ARCHETYPE_NAMES}) so every screen keeps the breadcrumb/title/error frame.`,
        );
      }
      return (
        <PageMarkerContext.Provider value={() => { marked.current = true; }}>
          <Screen />
        </PageMarkerContext.Provider>
      );
    }
    return createRoute({
      getParentRoute: () => rootRoute,
      path: routerPath(path),
      component: RouteComponent,
    });
  }

  const childRoutes: AnyRoute[] = manifests.flatMap((manifest) =>
    manifest.routes.map((route) =>
      guardedRoute(
        route.path,
        options.views[route.view]!,
        route,
        route.view,
        routesBelow(manifest, route.path),
        manifest.name,
      ),
    ),
  );
  const claimed = (path: string) =>
    manifests.some((manifest) => manifest.routes.some((route) => route.path === path));
  if (!claimed(PROFILE_PATH)) {
    childRoutes.push(guardedRoute(PROFILE_PATH, ProfileView, {}, "profile"));
  }
  if (!claimed(SWITCH_TENANT_PATH)) {
    childRoutes.push(guardedRoute(SWITCH_TENANT_PATH, SwitchTenant, {}, "switch-tenant"));
  }

  const routeTree = rootRoute.addChildren(childRoutes);
  return createRouter({ routeTree, history: options.history, defaultErrorComponent: ScreenFailed });
}
