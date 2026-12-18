// @vitest-environment jsdom
import { act, cleanup, renderHook } from "@testing-library/react";
import { StrictMode } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { useRecord } from "./useRecord";
import { useResource } from "./useResource";

afterEach(cleanup);

function deferred<T>() {
  let resolve!: (value: T) => void;
  let reject!: (reason: unknown) => void;
  const promise = new Promise<T>((yes, no) => {
    resolve = yes;
    reject = no;
  });
  return { promise, resolve, reject };
}

type Page = { items: string[]; total: number };

describe("resource request ordering", () => {
  it.each([true, false, undefined])(
    "applies clearOnReload=%s to both rows and total until a new page succeeds",
    async (clearOnReload) => {
      const current = deferred<Page>();
      const list = vi.fn()
        .mockResolvedValueOnce({ items: ["previous"], total: 14 })
        .mockReturnValueOnce(current.promise)
        .mockResolvedValueOnce({ items: ["new"], total: 1 });
      const { result } = renderHook(() => useResource<string>(
        clearOnReload === undefined ? { list } : { list, clearOnReload },
      ));
      await act(async () => {});
      expect(result.current.items).toEqual(["previous"]);
      let reload!: Promise<void>;
      act(() => { reload = result.current.reload(); });
      const expected = clearOnReload
        ? { items: [], total: undefined }
        : { items: ["previous"], total: 14 };
      expect(result.current).toMatchObject({ ...expected, loading: true });

      await act(async () => {
        current.reject(new Error("Unavailable"));
        await reload;
      });
      expect(result.current).toMatchObject({ ...expected, loading: false, error: "Unavailable" });
      await act(async () => { await result.current.reload(); });
      expect(result.current).toMatchObject({ items: ["new"], total: 1, error: null });
    },
  );

  it("a late success cannot restore a cleared record after a failed refresh", async () => {
    const older = deferred<boolean>();
    const newer = deferred<boolean>();
    const get = vi.fn().mockResolvedValueOnce(true)
      .mockReturnValueOnce(older.promise).mockReturnValueOnce(newer.promise);
    const { result } = renderHook(() => useRecord<boolean>({ get, clearOnReload: true }));
    await act(async () => {});
    expect(result.current.item).toBe(true);

    act(() => { void result.current.reload(); });
    expect(result.current.item).toBeNull();
    await act(async () => { void result.current.mutate(async () => {}); });
    expect(get).toHaveBeenCalledTimes(3);
    await act(async () => { newer.reject(new Error("Check unavailable")); });
    await act(async () => { older.resolve(true); });
    expect(result.current).toMatchObject({ item: null, error: "Check unavailable", loading: false });
  });

  it.each(["success", "failure"])(
    "an older %s cannot finish the current request's loading state",
    async (outcome) => {
      const older = deferred<Page>();
      const newer = deferred<Page>();
      const list = vi.fn().mockReturnValueOnce(older.promise).mockReturnValueOnce(newer.promise);
      const { result } = renderHook(() => useResource<string>({ list }));

      let reload!: Promise<void>;
      act(() => { reload = result.current.reload(); });

      await act(async () => {
        if (outcome === "success") older.resolve({ items: ["old"], total: 9 });
        else older.reject(new Error("Old failure"));
      });
      expect(result.current.loading).toBe(true);
      expect(result.current.items).toEqual([]);
      expect(result.current.total).toBeUndefined();
      expect(result.current.error).toBeNull();
      expect(result.current.cause).toBeNull();

      await act(async () => {
        newer.resolve({ items: ["current"], total: 1 });
        await reload;
      });
      expect(result.current.loading).toBe(false);
      expect(result.current.items).toEqual(["current"]);
      expect(result.current.total).toBe(1);
    },
  );

  it.each(["success", "failure"])(
    "an older %s cannot overwrite a newer successful page",
    async (outcome) => {
      const older = deferred<Page>();
      const newer = deferred<Page>();
      const list = vi.fn().mockReturnValueOnce(older.promise).mockReturnValueOnce(newer.promise);
      const { result } = renderHook(() => useResource<string>({ list }));

      let reload!: Promise<void>;
      act(() => { reload = result.current.reload(); });
      await act(async () => {
        newer.resolve({ items: ["current"], total: 1 });
        await reload;
      });
      await act(async () => {
        if (outcome === "success") older.resolve({ items: ["old"], total: 9 });
        else older.reject(new Error("Old failure"));
      });

      expect(result.current.items).toEqual(["current"]);
      expect(result.current.total).toBe(1);
      expect(result.current.loading).toBe(false);
      expect(result.current.error).toBeNull();
      expect(result.current.cause).toBeNull();
    },
  );

  it("keeps the latest failure when an older request later succeeds", async () => {
    const older = deferred<Page>();
    const newer = deferred<Page>();
    const failure = new Error("Current failure");
    const list = vi.fn().mockReturnValueOnce(older.promise).mockReturnValueOnce(newer.promise);
    const { result } = renderHook(() => useResource<string>({ list }));

    let reload!: Promise<void>;
    act(() => { reload = result.current.reload(); });
    await act(async () => {
      newer.reject(failure);
      await reload;
    });
    await act(async () => { older.resolve({ items: ["old"], total: 9 }); });

    expect(result.current.items).toEqual([]);
    expect(result.current.total).toBeUndefined();
    expect(result.current.error).toBe("Current failure");
    expect(result.current.cause).toBe(failure);
    expect(result.current.loading).toBe(false);
  });

  it("useRecord keeps the new route's record when the previous route responds late", async () => {
    const older = deferred<{ id: string }>();
    const newer = deferred<{ id: string }>();
    const { result, rerender } = renderHook(
      ({ id }: { id: string }) => useRecord({
        get: () => id === "old" ? older.promise : newer.promise,
      }, [id]),
      { initialProps: { id: "old" } },
    );

    rerender({ id: "current" });
    await act(async () => { newer.resolve({ id: "current" }); });
    await act(async () => { older.resolve({ id: "old" }); });

    expect(result.current.item).toEqual({ id: "current" });
    expect(result.current.loading).toBe(false);
    expect(result.current.error).toBeNull();
  });

  it("drops the previous record while a new route loads and if that read fails", async () => {
    const next = deferred<string>();
    const { result, rerender } = renderHook(
      ({ id }) => useRecord({ get: () => id === "old" ? Promise.resolve("old") : next.promise }, [id]),
      { initialProps: { id: "old" } },
    );
    await act(async () => {});
    expect(result.current.item).toBe("old");

    rerender({ id: "next" });
    expect(result.current.item).toBeNull();
    expect(result.current.loading).toBe(true);
    await act(async () => { next.reject(new Error("Unavailable")); });
    expect(result.current.item).toBeNull();
    expect(result.current.error).toBe("Unavailable");
  });

  it.each(["success", "failure"])("keeps a previous route's write %s local to its caller", async (outcome) => {
    const save = deferred<void>();
    const nextList = vi.fn(async () => ["next"]);
    const { result, rerender } = renderHook(
      ({ id }) => useResource({ list: id === "old" ? async () => ["old"] : nextList }, [id]),
      { initialProps: { id: "old" } },
    );
    let write!: Promise<void>;
    act(() => { write = result.current.mutate(() => save.promise); });
    rerender({ id: "next" });
    await act(async () => {
      if (outcome === "failure") {
        save.reject(new Error("Old save failed"));
        await expect(write).rejects.toThrow("Old save failed");
      } else {
        save.resolve();
        await write;
      }
    });
    expect(result.current.items).toEqual(["next"]);
    expect(result.current.error).toBeNull();
    expect(nextList).toHaveBeenCalledTimes(1);
  });

  it("rejects a retained create callback after navigation before calling either writer", async () => {
    const oldCreate = vi.fn(async (_value: string) => {});
    const nextCreate = vi.fn(async (_value: string) => {});
    const { result, rerender } = renderHook(
      ({ id }) => useResource<string, string>({
        list: async () => [id],
        create: id === "old" ? oldCreate : nextCreate,
      }, [id]),
      { initialProps: { id: "old" } },
    );
    const createOld = result.current.create;
    rerender({ id: "next" });
    await act(async () => {
      await expect(createOld("value")).rejects.toThrow("no longer active");
    });
    expect(oldCreate).not.toHaveBeenCalled();
    expect(nextCreate).not.toHaveBeenCalled();
    expect(result.current.error).toBeNull();
  });

  it("ignores a request from StrictMode's cleaned-up effect", async () => {
    const older = deferred<Page>();
    const newer = deferred<Page>();
    const list = vi.fn().mockReturnValueOnce(older.promise).mockReturnValueOnce(newer.promise);
    const { result } = renderHook(() => useResource<string>({ list }), { wrapper: StrictMode });
    expect(list).toHaveBeenCalledTimes(2);

    await act(async () => { newer.resolve({ items: ["current"], total: 1 }); });
    await act(async () => { older.resolve({ items: ["old"], total: 9 }); });

    expect(result.current.items).toEqual(["current"]);
    expect(result.current.total).toBe(1);
    expect(result.current.loading).toBe(false);
  });
});
