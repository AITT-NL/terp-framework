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
  /**
   * What the reader has to know about the last write, when the rows do not show it by themselves.
   *
   * - `"refresh_failed"`: the write was saved, and the read after it failed. `error` is about that
   *   read. Say that the change was saved, and offer `reload`: it reads again and writes nothing.
   * - `"refreshing"`: a created row was saved, `placeCreated` did not say where it belongs, and the
   *   read that will show it is in flight. Only a source with `placeCreated` gets this.
   *
   * Absent when there is nothing to say. Optional so hand-built `Resource` objects keep compiling.
   */
  afterWrite?: "refreshing" | "refresh_failed";
  /** Re-run the list query. */
  reload: () => Promise<void>;
  /**
   * Create a row via `source.create`, then reload. Rejects if the resource is read-only.
   * It ends when the list is read again, or, for a source with `placeCreated`, as soon as the
   * row is saved.
   */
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
  /** How many rows a page holds at most, when the server said. */
  limit?: number;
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
  /**
   * Optional create (e.g. a typed client POST); omit for a read-only resource. Return the saved
   * row when the source has `placeCreated`.
   */
  create?: (input: TCreate) => Promise<T | void>;
  /**
   * Show a created row as soon as the server saved it, without waiting for the list to be read
   * again. Gets the row that `create` returned and the page on screen; returns the rows to show
   * until that read answers, or `undefined` when the row may not belong on this page: another
   * filter, another order, a next page. The reader is then told that the row was saved, and the
   * read shows where it is.
   *
   * ```ts
   * // The oldest row comes first, so a new one is last, on the last page, when that has room.
   * placeCreated: (saved, { items, total, limit = 0 }) =>
   *   items.length === total && total < limit ? [...items, saved] : undefined,
   * ```
   *
   * The server's answer always replaces what is returned here. It is not asked when that could
   * show a row twice or in the wrong list: another read answered during the save, the list was
   * not read yet, its dependencies changed, or the source sets `clearOnReload`.
   */
  placeCreated?: (saved: T, page: ResourcePage<T>) => T[] | undefined;
}

/** What belongs to one collection: the rows of one set of dependencies, and its reads and writes. */
function openCollection<T, TCreate>(source: ResourceSource<T, TCreate>) {
  return {
    source,
    active: true,
    latestRead: 0,
    /** How many reads put a page on screen. */
    answeredReads: 0,
    /** The page on screen, for a write that ends between two renders. */
    shown: undefined as ResourcePage<T> | undefined,
    emptyItems: [] as T[],
  };
}

/** The rows to show for a saved row, or `undefined` when its place on the page is not certain. */
function placed<T>(place: (saved: T, page: ResourcePage<T>) => T[] | undefined, saved: T, page: ResourcePage<T>) {
  try {
    return place(saved, page);
  } catch (caught) {
    // The row is saved. Told as a failed create, the form would keep its draft and save it twice.
    console.error("useResource: placeCreated failed, so the saved row is shown by the next read", caught);
    return undefined;
  }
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
 * A source with `placeCreated` shows a created row as soon as it is saved.
 */
export function useResource<T, TCreate = void>(
  source: ResourceSource<T, TCreate>,
  deps: readonly unknown[] = [],
): Resource<T, TCreate> {
  // Inline source functions change every render. Only the declared dependencies identify
  // a different collection, whose reads and writes have their own lifetime.
  // eslint-disable-next-line react-hooks/exhaustive-deps
  const scope = useMemo(() => openCollection(source), deps);
  useLayoutEffect(() => { scope.source = source; }, [scope, source]);
  useLayoutEffect(() => {
    scope.active = true;
    return () => {
      scope.active = false;
      scope.latestRead += 1;
    };
  }, [scope]);

  const [page, setPage] = useState<{ scope: typeof scope; data: ResourcePage<T> | undefined }>();
  const [failure, setFailure] = useState<{ scope: typeof scope; message: string; cause: unknown; ofRead: boolean }>();
  const [finished, setFinished] = useState<typeof scope>();
  // The last write that was saved and that no read has shown yet; `unplaced` when the reader
  // sees no sign of it in the rows.
  const [unread, setUnread] = useState<{ scope: typeof scope; unplaced: boolean }>();

  const show = useCallback((data: ResourcePage<T> | undefined) => {
    scope.shown = data;
    setPage({ scope, data });
  }, [scope]);

  const fail = useCallback((cause: unknown, ofRead: boolean) => {
    setFailure({ scope, cause, message: cause instanceof Error ? cause.message : String(cause), ofRead });
  }, [scope]);

  const reload = useCallback(async () => {
    if (!scope.active) return;
    const request = ++scope.latestRead;
    if (scope.source.clearOnReload) show(undefined);
    setFinished(undefined);
    setFailure(undefined);
    try {
      const answer = await scope.source.list();
      if (request === scope.latestRead) {
        scope.answeredReads += 1;
        show(Array.isArray(answer) ? { items: answer } : answer);
        setUnread(undefined);
      }
    } catch (caught) {
      if (request === scope.latestRead) fail(caught, true);
    } finally {
      if (request === scope.latestRead) setFinished(scope);
    }
  }, [scope, show, fail]);

  useEffect(() => { void reload(); }, [reload]);

  const write = useCallback(
    async <TSaved>(operation: () => Promise<TSaved>): Promise<TSaved> => {
      if (!scope.active) throw new Error("This resource is no longer active.");
      setFailure(undefined);
      try {
        return await operation();
      } catch (caught) {
        if (scope.active) fail(caught, false);
        throw caught;
      }
    },
    [scope, fail],
  );

  const mutate = useCallback(
    async (operation: () => Promise<void>) => {
      await write(operation);
      setUnread({ scope, unplaced: false });
      await reload();
    },
    [scope, reload, write],
  );

  const create = useCallback(
    async (input: TCreate) => {
      const createFn = scope.source.create;
      if (!createFn) {
        throw new Error("This resource is read-only (no create was provided).");
      }
      const readsBefore = scope.answeredReads;
      const saved = await write(() => createFn(input));
      const { placeCreated, clearOnReload } = scope.source;
      if (!placeCreated) {
        setUnread({ scope, unplaced: false });
        await reload();
        return;
      }
      // Only the page that was there when the save began is sure not to hold the row yet.
      const before = scope.active && !clearOnReload && scope.answeredReads === readsBefore ? scope.shown : undefined;
      const items = before && saved !== undefined ? placed(placeCreated, saved as T, before) : undefined;
      if (before && items) {
        show({ ...before, items, ...(before.total !== undefined && { total: before.total + 1 }) });
      }
      setUnread({ scope, unplaced: !items });
      void reload();
    },
    [scope, show, reload, write],
  );

  const data = page?.scope === scope ? page.data : undefined;
  const currentFailure = failure?.scope === scope ? failure : undefined;
  const loading = finished !== scope;
  const waiting = unread?.scope === scope ? unread : undefined;
  let afterWrite: Resource<T, TCreate>["afterWrite"];
  if (waiting && currentFailure?.ofRead) afterWrite = "refresh_failed";
  else if (waiting?.unplaced && loading) afterWrite = "refreshing";
  return {
    items: data?.items ?? scope.emptyItems,
    total: data?.total,
    loading,
    error: currentFailure?.message ?? null,
    cause: currentFailure ? currentFailure.cause : null,
    afterWrite,
    reload,
    create,
    mutate,
  };
}
