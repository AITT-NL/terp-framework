// @vitest-environment jsdom
import { act, renderHook } from "@testing-library/react";
import { expect, it, vi } from "vitest";

import { ApiError } from "./unwrap";
import { useVersionedEditor } from "./useVersionedEditor";

const first = { id: "a", version: 1, title: "First" };
const second = { ...first, version: 2, title: "Second" };
const third = { ...first, version: 3, title: "Third" };

function deferred() {
  let resolve!: (row: typeof first) => void;
  let reject!: (error: unknown) => void;
  const promise = new Promise<typeof first>((done, refuse) => { resolve = done; reject = refuse; });
  return { promise, resolve, reject };
}

function mounted() {
  return renderHook(({ row, scope }) => useVersionedEditor(row, (r) => r.title, scope),
    { initialProps: { row: first, scope: "one" } });
}

it("ignores older responses and pins the edited version until explicit resolution", async () => {
  const { result, rerender } = mounted();
  rerender({ row: second, scope: "one" });
  rerender({ row: first, scope: "one" });
  expect(result.current.draft).toBe("Second");
  act(() => result.current.setDraft("mine"));
  rerender({ row: third, scope: "one" });
  expect(result.current).toMatchObject({ issue: "conflict", draft: "mine", base: second });
  const write = vi.fn(async () => ({ ...third, version: 4, title: "mine" }));
  expect(await result.current.save(write)).toBe(false);
  expect(result.current.resolve(first, "discard")).toBe(false);
  act(() => { result.current.resolve(third, "keep"); });
  await act(async () => { await result.current.save(write); });
  expect(write).toHaveBeenCalledExactlyOnceWith("mine", 3, "a");
  expect(result.current.dirty).toBe(false);
});

it("keeps edits during a single save even when the server already advanced", async () => {
  const { result, rerender } = mounted();
  const pending = deferred();
  const write = vi.fn(() => pending.promise);
  act(() => {
    result.current.setDraft("submitted");
    void result.current.save(write);
    void result.current.save(write);
    result.current.setDraft("next");
  });
  rerender({ row: third, scope: "one" });
  expect(result.current.resolve(third, "discard")).toBe(false);
  await act(async () => { pending.resolve(second); });
  expect(write).toHaveBeenCalledExactlyOnceWith("submitted", 1, "a");
  expect(result.current).toMatchObject({ draft: "next", base: second, latest: third, issue: "conflict" });
});

it.each(["id", "scope", "unmount"])("expires stale actions after %s changes", async (change) => {
  const { result, rerender, unmount } = mounted();
  const pending = deferred();
  const old = result.current;
  act(() => { old.setDraft("old"); void old.save(() => pending.promise); });
  if (change === "unmount") unmount();
  else rerender({ row: { ...first, id: change === "id" ? "b" : "a" }, scope: change === "id" ? "one" : "two" });
  await act(async () => { pending.resolve(second); });
  old.setDraft("stale");
  expect(await old.save(vi.fn())).toBe(false);
  if (change !== "unmount") expect(result.current).toMatchObject({ draft: "First", dirty: false });
});

it.each([
  [new ApiError("stale", { status: 409 }), "conflict"],
  [new ApiError("stale", { status: 409, code: "stale_data" }), "conflict"],
  [new ApiError("changed", { status: 412 }), "conflict"],
  [new ApiError("refused by a rule", { status: 409, code: "conflict" }), null],
  [new ApiError("invalid", { status: 422 }), null],
  [new ApiError("server", { status: 500 }), "interrupted"],
  [new Error("connection lost"), "interrupted"],
  [null, "interrupted"],
] as const)("retains drafts on %s and blocks uncertain retries", async (failure, issue) => {
  const { result } = mounted();
  act(() => result.current.setDraft("draft"));
  await act(async () => {
    await result.current.save(async () => {
      if (failure) throw failure;
      return { ...second, id: "wrong" };
    });
  });
  expect(result.current).toMatchObject({ issue, draft: "draft", dirty: true, saving: false });
  if (issue) expect(await result.current.save(vi.fn())).toBe(false);
  act(() => { result.current.resolve(second, "discard"); });
  expect(result.current).toMatchObject({ issue: null, draft: "Second", dirty: false });
});


it("lets the user correct a draft a business rule refused, without fetching the row again", async () => {
  const { result } = mounted();
  const refusal = new ApiError("The request conflicts with the current state.", {
    status: 409, code: "conflict", fields: { title: "Change the title in draft." },
  });
  act(() => result.current.setDraft("refused"));
  await act(async () => { await result.current.save(async () => { throw refusal; }); });
  expect(result.current).toMatchObject({ issue: null, error: refusal, draft: "refused", dirty: true });
  act(() => result.current.setDraft("accepted"));
  const write = vi.fn(async () => second);
  await act(async () => { expect(await result.current.save(write)).toBe(true); });
  expect(write).toHaveBeenCalledWith("accepted", first.version, first.id);
});

it("still calls a refusal stale when a newer version of the row is known", async () => {
  const { result, rerender } = mounted();
  const pending = deferred();
  act(() => { result.current.setDraft("mine"); void result.current.save(() => pending.promise); });
  rerender({ row: second, scope: "one" });
  await act(async () => {
    pending.reject(new ApiError("refused by a rule", { status: 409, code: "conflict" }));
  });
  expect(result.current).toMatchObject({ issue: "conflict", latest: second });
});

it("clears a reverted edit and adopts the confirmed version for edits made during save", async () => {
  const { result } = mounted();
  act(() => {
    result.current.setDraft("mine");
    result.current.setDraft(first.title);
  });
  expect(result.current.dirty).toBe(false);
  const pending = deferred();
  act(() => {
    result.current.setDraft("submitted");
    void result.current.save(() => pending.promise);
    result.current.setDraft(first.title);
  });
  // The save on its way still writes "submitted", so the original text is an edit again.
  expect(result.current).toMatchObject({ draft: first.title, dirty: true, saving: true });
  act(() => result.current.setDraft("next"));
  await act(async () => { pending.resolve(second); });
  expect(result.current).toMatchObject({ draft: "next", base: second, dirty: true, issue: null });
  const save = vi.fn(async () => third);
  await act(async () => { await result.current.save(save); });
  expect(save).toHaveBeenCalledExactlyOnceWith("next", 2, "a");
});


it("does not confirm a stale response or discard a newer edit after a slow reload", async () => {
  const { result } = mounted();
  act(() => result.current.setDraft("mine"));
  await act(async () => { await result.current.save(async () => first); });
  expect(result.current).toMatchObject({ issue: "interrupted", dirty: true, draft: "mine" });
  const slow = result.current.resolve;
  act(() => result.current.setDraft("newer"));
  expect(slow(second, "discard")).toBe(false);
  expect(result.current.draft).toBe("newer");
});
