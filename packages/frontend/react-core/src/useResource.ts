import { useCallback, useEffect, useLayoutEffect, useMemo, useState } from "react";

/** An async collection: the loaded rows plus loading/error state, a reload, and a create-then-reload. */
export interface Resource<T, TCreate> {
  /** The loaded rows (empty until the first load resolves). */
  items: T[];
  /**
   * How many rows match the query in total, when the source said -- `undefined` when it
   * did not, which is not the same as zero and must not be rendered as one.
   *
   * The backend has always sent it: the `Page` envelope is `{items, total, skip, limit}`.
   * The documented recipe for `list` unwrapped `.items` and dropped the rest, so every
   * "showing N of M" and every "at least N" warning was left to re-derive an answer the
   * server had computed -- usually as `items.length >= limit`, which is a heuristic
   * standing in for a number.
   *
   * Optional because the cursor envelope computes it only when the caller asks
   * (`include_total=true`), so "unknown" is a real and common answer rather than a gap.
   * A screen that cannot tell the difference should say "N shown", not "N of 0".
   */
  total?: number;
  /** True while the latest list request is in flight. */
  loading: boolean;
  /** The last error message, or `null` when the most recent load succeeded. */
  error: string | null;
  /**
   * The last caught failure itself, or `null` — typically the `ApiError` thrown by
   * `unwrap`, whose stable `code` lets `useErrorMessage` map it to client-owned copy.
   * Optional so hand-built `Resource` objects (which predate this field) keep compiling;
   * consumers treat an absent cause the same as `null` (no code-mapped copy).
   */
  cause?: unknown;
  /** Re-run the list query. */
  reload: () => Promise<void>;
  /** Create a row via `source.create`, then reload. Rejects if the resource is read-only. */
  create: (input: TCreate) => Promise<void>;
  /** Run any module-specific mutation (delete, custom action), surface failures, then reload. */
  mutate: (operation: () => Promise<void>) => Promise<void>;
}

/**
 * A server page as the backend's own envelope shapes it: rows plus how many there are.
 *
 * Deliberately structural rather than an import from the generated client — react-core
 * has no contract dependency, and this has to describe an app's client as readily as the
 * framework's own.
 */
export interface ResourcePage<T> {
  items: T[];
  /** Absent when the server was not asked to count; never 0 standing in for unknown. */
  total?: number;
}

/** How a module fetches (and optionally creates) its rows — typically typed contract-client calls. */
export interface ResourceSource<T, TCreate> {
  /**
   * Clear rows and total when a reload starts, including after a successful
   * mutation. A failed read then leaves them empty until a read succeeds.
   * Defaults to keeping the previous page for the same dependencies.
   */
  clearOnReload?: boolean;
  /**
   * Fetch the current rows -- either the rows alone, or the page the server sent.
   *
   * Return `unwrap(await client.GET(...))` to retain the page's optional total and
   * surface HTTP failures. A source that only has rows can return the array directly.
   *
   * A union rather than a second method: one call site, one decision, and every existing
   * source keeps compiling. `Array.isArray` tells the two apart at runtime, which is
   * exact -- a page is an object and rows are an array, with nothing in between.
   */
  list: () => Promise<T[] | ResourcePage<T>>;
  /** Optional create (e.g. a typed client POST); omit for a read-only resource. */
  create?: (input: TCreate) => Promise<void>;
}

/**
 * The list + create state machine every module's data hook needs, factored out of the view: it loads
 * once on mount, tracks `loading`/`error`, and exposes `reload` plus a `create` that refreshes the
 * list. Modules wrap it in a typed `useX()` hook (e.g. `useNotes`) that supplies `list`/`create` over
 * the contract client, so views stay declarative and every module fetches the same way.
 *
 * `source` may be rebuilt each render (its callbacks are updated after commit), so a module can pass
 * inline closures without triggering a reload loop. Pass `deps` (e.g. a route param the query
 * closes over) to reload automatically when they change — a detail view keyed by `$id` refreshes
 * on in-place navigation instead of showing the previous record.
 * Each dependency change starts with empty rows and a loading state. Refreshing the same
 * collection keeps its rows visible unless the source sets `clearOnReload`.
 * Only the latest read publishes its result.
 */
export function useResource<T, TCreate = void>(
  source: ResourceSource<T, TCreate>,
  deps: readonly unknown[] = [],
): Resource<T, TCreate> {
  // Inline source functions change every render. Only the declared dependencies identify
  // a different collection, whose reads and writes have their own lifetime.
  // eslint-disable-next-line react-hooks/exhaustive-deps
  const scope = useMemo(() => ({ source, active: true, latestRead: 0, emptyItems: [] as T[] }), deps);
  useLayoutEffect(() => { scope.source = source; }, [scope, source]);
  useLayoutEffect(() => {
    scope.active = true;
    return () => {
      scope.active = false;
      scope.latestRead += 1;
    };
  }, [scope]);

  const [page, setPage] = useState<{ scope: typeof scope; data: ResourcePage<T> }>();
  const [failure, setFailure] = useState<{ scope: typeof scope; message: string; cause: unknown }>();
  const [finished, setFinished] = useState<typeof scope>();

  const fail = useCallback((cause: unknown) => {
    setFailure({ scope, cause, message: cause instanceof Error ? cause.message : String(cause) });
  }, [scope]);

  const reload = useCallback(async () => {
    if (!scope.active) return;
    const request = ++scope.latestRead;
    if (scope.source.clearOnReload) setPage(undefined);
    setFinished(undefined);
    setFailure(undefined);
    try {
      const answer = await scope.source.list();
      if (request === scope.latestRead) {
        setPage({ scope, data: Array.isArray(answer) ? { items: answer } : answer });
      }
    } catch (caught) {
      if (request === scope.latestRead) fail(caught);
    } finally {
      if (request === scope.latestRead) setFinished(scope);
    }
  }, [scope, fail]);

  useEffect(() => { void reload(); }, [reload]);

  const mutate = useCallback(
    async (operation: () => Promise<void>) => {
      if (!scope.active) throw new Error("This resource is no longer active.");
      setFailure(undefined);
      try {
        await operation();
      } catch (caught) {
        if (scope.active) fail(caught);
        throw caught;
      }
      await reload();
    },
    [scope, reload, fail],
  );

  const create = useCallback(
    async (input: TCreate) => {
      const createFn = scope.source.create;
      if (!createFn) {
        throw new Error("This resource is read-only (no create was provided).");
      }
      await mutate(() => createFn(input));
    },
    [scope, mutate],
  );

  const data = page?.scope === scope ? page.data : undefined;
  const currentFailure = failure?.scope === scope ? failure : undefined;
  return {
    items: data?.items ?? scope.emptyItems,
    total: data?.total,
    loading: finished !== scope,
    error: currentFailure?.message ?? null,
    cause: currentFailure ? currentFailure.cause : null,
    reload,
    create,
    mutate,
  };
}
