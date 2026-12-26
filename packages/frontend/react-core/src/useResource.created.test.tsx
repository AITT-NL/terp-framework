// @vitest-environment jsdom
import { act, cleanup, renderHook } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { useResource } from "./useResource";
import type { ResourcePage, ResourceSource } from "./useResource";

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

function deferred<T>() {
  let resolve!: (value: T) => void;
  let reject!: (reason: unknown) => void;
  const promise = new Promise<T>((yes, no) => {
    resolve = yes;
    reject = no;
  });
  return { promise, resolve, reject };
}

type Source = ResourceSource<string, string>;

/** A list in the order the rows were made, on one page: a new row is last. */
const last: Source["placeCreated"] = (saved, page) => [...page.items, saved];

/** A list whose first read answered `first`, and whose next reads the test answers itself. */
async function shown(first: ResourcePage<string>, source: Partial<Source>) {
  const reads = [deferred<ResourcePage<string>>(), deferred<ResourcePage<string>>()];
  const list = vi.fn<Source["list"]>().mockResolvedValueOnce(first);
  for (const read of reads) list.mockReturnValueOnce(read.promise);
  const hook = renderHook(() => useResource<string, string>({ list, ...source }));
  await act(async () => {});
  return { ...hook, list, reads };
}

/** Start a write and say how it stands, without waiting for its end: that end is what some tests judge. */
async function start(write: () => Promise<void>) {
  const outcome: { ended: boolean; error?: string } = { ended: false };
  await act(async () => {
    write().then(
      () => { outcome.ended = true; },
      (reason: Error) => { outcome.error = reason.message; },
    );
  });
  return outcome;
}

describe("a saved row, before the list is read again", () => {
  it("is shown where the source places it, while the read is held open", async () => {
    const { result, list, reads } = await shown(
      { items: ["a"], total: 1 },
      { create: async (name) => name, placeCreated: last },
    );
    const save = await start(() => result.current.create("b"));
    expect(result.current).toMatchObject({ items: ["a", "b"], total: 2, loading: true, error: null });
    expect(result.current.afterWrite).toBeUndefined();
    expect(save.ended).toBe(true);
    expect(list).toHaveBeenCalledTimes(2);

    // The server has the last word: its page replaces the placed row, so none is there twice.
    await act(async () => { reads[0]?.resolve({ items: ["a", "b", "c"], total: 3 }); });
    expect(result.current).toMatchObject({ items: ["a", "b", "c"], total: 3, loading: false });
  });

  it("gives the source the page as it is shown, with its total and its limit", async () => {
    const placeCreated = vi.fn<NonNullable<Source["placeCreated"]>>(() => ["b", "a"]);
    const { result } = await shown(
      { items: ["a"], total: 7, limit: 2 },
      { create: async (name) => name, placeCreated },
    );
    await start(() => result.current.create("b"));
    expect(placeCreated).toHaveBeenCalledExactlyOnceWith("b", { items: ["a"], total: 7, limit: 2 });
    expect(result.current).toMatchObject({ items: ["b", "a"], total: 8 });
  });

  it("leaves an unknown total unknown", async () => {
    const { result } = await shown({ items: ["a"] }, { create: async (name) => name, placeCreated: last });
    await start(() => result.current.create("b"));
    expect(result.current.items).toEqual(["a", "b"]);
    expect(result.current.total).toBeUndefined();
  });

  it("shows two rows that are saved at the same moment once each", async () => {
    const saves = { b: deferred<string>(), c: deferred<string>() };
    const { result, reads } = await shown(
      { items: ["a"], total: 1 },
      { create: (name) => saves[name as "b" | "c"].promise, placeCreated: last },
    );
    await act(async () => {
      void result.current.create("b");
      void result.current.create("c");
    });
    await act(async () => { saves.b.resolve("b"); });
    await act(async () => { saves.c.resolve("c"); });
    expect(result.current).toMatchObject({ items: ["a", "b", "c"], total: 3 });
    // The read that began before the second save is not the answer any more.
    await act(async () => { reads[0]?.resolve({ items: ["a", "b"], total: 2 }); });
    expect(result.current.items).toEqual(["a", "b", "c"]);
    await act(async () => { reads[1]?.resolve({ items: ["a", "b", "c"], total: 3 }); });
    expect(result.current).toMatchObject({ items: ["a", "b", "c"], total: 3, loading: false });
  });
});

describe("a saved row whose place is not certain", () => {
  const confirmed = { items: ["a"], total: 1, loading: true, error: null, afterWrite: "refreshing" };

  it.each<[string, Partial<Source>]>([
    ["the source does not place it", { create: async (name) => name, placeCreated: () => undefined }],
    ["the create returns no row", { create: async () => {}, placeCreated: last }],
  ])("is confirmed and left to the read when %s", async (_case, source) => {
    const { result, reads } = await shown({ items: ["a"], total: 1 }, source);
    await start(() => result.current.create("b"));
    expect(result.current).toMatchObject(confirmed);
    await act(async () => { reads[0]?.resolve({ items: ["a", "b"], total: 2 }); });
    expect(result.current).toMatchObject({ items: ["a", "b"], total: 2, loading: false });
    expect(result.current.afterWrite).toBeUndefined();
  });

  it("is not added to a page that was read during the save, which may hold it already", async () => {
    const save = deferred<string>();
    const { result, reads } = await shown(
      { items: ["a"], total: 1 },
      { create: () => save.promise, placeCreated: last },
    );
    await act(async () => {
      void result.current.create("b");
      void result.current.reload();
    });
    await act(async () => { reads[0]?.resolve({ items: ["a", "b"], total: 2 }); });
    await act(async () => { save.resolve("b"); });
    expect(result.current).toMatchObject({ items: ["a", "b"], total: 2, afterWrite: "refreshing" });
  });

  it("is not placed before the first page is there", async () => {
    const first = deferred<ResourcePage<string>>();
    const placeCreated = vi.fn(last);
    const list = vi.fn<Source["list"]>().mockReturnValueOnce(first.promise).mockReturnValue(new Promise(() => {}));
    const { result } = renderHook(() =>
      useResource<string, string>({ list, create: async (name) => name, placeCreated }));
    await start(() => result.current.create("b"));
    expect(placeCreated).not.toHaveBeenCalled();
    expect(result.current).toMatchObject({ items: [], total: undefined, afterWrite: "refreshing" });
  });

  it("is not placed where a reload clears the rows, because an old row could mislead there", async () => {
    const { result } = await shown(
      { items: ["a"], total: 1 },
      { create: async (name) => name, placeCreated: last, clearOnReload: true },
    );
    await start(() => result.current.create("b"));
    expect(result.current).toMatchObject({ items: [], total: undefined, afterWrite: "refreshing" });
  });

  it("is still a saved row when the source's own placing fails", async () => {
    const mistake = new Error("no such column");
    const said = vi.spyOn(console, "error").mockImplementation(() => {});
    const { result } = await shown({ items: ["a"], total: 1 }, {
      create: async (name) => name,
      placeCreated: () => { throw mistake; },
    });
    const save = await start(() => result.current.create("b"));
    expect(save).toEqual({ ended: true });
    expect(result.current).toMatchObject(confirmed);
    expect(said).toHaveBeenCalledExactlyOnceWith(expect.stringContaining("placeCreated"), mistake);
  });

  it("does not appear in another collection that is opened during the save", async () => {
    const save = deferred<string>();
    const placeCreated = vi.fn(last);
    const { result, rerender } = renderHook(
      ({ id }) => useResource<string, string>(
        { list: async () => [id], create: () => save.promise, placeCreated }, [id]),
      { initialProps: { id: "old" } },
    );
    await act(async () => {});
    act(() => { void result.current.create("b"); });
    rerender({ id: "next" });
    await act(async () => { save.resolve("b"); });
    expect(placeCreated).not.toHaveBeenCalled();
    expect(result.current).toMatchObject({ items: ["next"], loading: false });
    expect(result.current.afterWrite).toBeUndefined();
  });
});

describe("a save and a read that end differently", () => {
  it("a refused save shows no row and is no saved write", async () => {
    const { result, list } = await shown({ items: ["a"], total: 1 }, {
      create: async () => { throw new Error("Title is taken"); },
      placeCreated: last,
    });
    const save = await start(() => result.current.create("b"));
    expect(save).toEqual({ ended: false, error: "Title is taken" });
    expect(result.current).toMatchObject({ items: ["a"], total: 1, loading: false, error: "Title is taken" });
    expect(result.current.afterWrite).toBeUndefined();
    expect(list).toHaveBeenCalledTimes(1);
  });

  it.each<[string, Partial<Source>, string[]]>([
    ["a placed row", { placeCreated: last }, ["a", "b"]],
    ["a row that is not placed", { placeCreated: () => undefined }, ["a"]],
    ["a source that places nothing", {}, ["a"]],
  ])("a read that fails after the save of %s says so, and asking again writes nothing", async (_case, source, items) => {
    const create = vi.fn(async (name: string) => name);
    const { result, reads } = await shown({ items: ["a"], total: 1 }, { create, ...source });
    const save = await start(() => result.current.create("b"));
    await act(async () => { reads[0]?.reject(new Error("Unavailable")); });
    expect(save).toEqual({ ended: true });
    expect(result.current).toMatchObject({
      items, loading: false, error: "Unavailable", afterWrite: "refresh_failed",
    });

    act(() => { void result.current.reload(); });
    expect(result.current.error).toBeNull();
    expect(result.current.afterWrite).not.toBe("refresh_failed");
    await act(async () => { reads[1]?.resolve({ items: ["a", "b"], total: 2 }); });
    expect(result.current).toMatchObject({ items: ["a", "b"], total: 2, error: null, loading: false });
    expect(result.current.afterWrite).toBeUndefined();
    expect(create).toHaveBeenCalledTimes(1);
  });

  it("a read that fails after any other write says so too", async () => {
    const { result, reads } = await shown({ items: ["a"], total: 1 }, {});
    await start(() => result.current.mutate(async () => {}));
    expect(result.current.afterWrite).toBeUndefined();
    await act(async () => { reads[0]?.reject(new Error("Unavailable")); });
    expect(result.current).toMatchObject({ error: "Unavailable", afterWrite: "refresh_failed" });
  });

  it("a later save that is refused is not told as a saved one", async () => {
    const create = vi.fn(async (name: string) => name).mockImplementationOnce(async (name) => name)
      .mockImplementationOnce(async () => { throw new Error("Title is taken"); });
    const { result, reads } = await shown({ items: ["a"], total: 1 }, { create, placeCreated: last });
    await start(() => result.current.create("b"));
    await act(async () => { reads[0]?.reject(new Error("Unavailable")); });
    await start(() => result.current.create("b"));
    expect(result.current.error).toBe("Title is taken");
    expect(result.current.afterWrite).toBeUndefined();
  });

  it("a later read that fails is not about a save that the list has shown", async () => {
    const { result, reads } = await shown({ items: ["a"], total: 1 }, { create: async (name) => name, placeCreated: last });
    await start(() => result.current.create("b"));
    await act(async () => { reads[0]?.resolve({ items: ["a", "b"], total: 2 }); });
    await start(() => result.current.reload());
    await act(async () => { reads[1]?.reject(new Error("Unavailable")); });
    expect(result.current).toMatchObject({ items: ["a", "b"], error: "Unavailable" });
    expect(result.current.afterWrite).toBeUndefined();
  });

  it("a first read that fails is no saved write", async () => {
    const { result } = renderHook(() =>
      useResource<string, string>({ list: async () => { throw new Error("Unavailable"); } }));
    await act(async () => {});
    expect(result.current.error).toBe("Unavailable");
    expect(result.current.afterWrite).toBeUndefined();
  });
});

describe("a source that places nothing", () => {
  it("keeps its order: the create ends when the list is read again", async () => {
    const { result, reads } = await shown({ items: ["a"], total: 1 }, { create: async () => {} });
    const save = await start(() => result.current.create("b"));
    expect(save.ended).toBe(false);
    expect(result.current).toMatchObject({ items: ["a"], total: 1, loading: true });
    expect(result.current.afterWrite).toBeUndefined();
    await act(async () => { reads[0]?.resolve({ items: ["a", "b"], total: 2 }); });
    expect(save.ended).toBe(true);
    expect(result.current.items).toEqual(["a", "b"]);
  });
});
