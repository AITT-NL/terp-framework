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
