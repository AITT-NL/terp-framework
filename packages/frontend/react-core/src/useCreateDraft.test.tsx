// @vitest-environment jsdom
import { act, renderHook } from "@testing-library/react";
import { expect, it, vi } from "vitest";

import { useCreateDraft } from "./useCreateDraft";

it("submits the latest multi-field edit and keeps the next draft made during that save", async () => {
  const empty = { name: "", note: "" };
  const first = { name: "One", note: "Original" };
  const next = { ...first, note: "New text" };
  let finish!: () => void;
  const pending = new Promise<void>((resolve) => { finish = resolve; });
  const save = vi.fn(() => pending);
  const { result } = renderHook(() => useCreateDraft(empty));
  let submitted: Promise<void>;
  act(() => {
    result.current.setDraft(first);
    submitted = result.current.submit(save);
    void result.current.submit(save);
    result.current.setDraft(next);
  });
  expect(save).toHaveBeenCalledExactlyOnceWith(first);
  expect(result.current.submitting).toBe(true);
  await act(async () => { finish(); await submitted; });
  expect(result.current.draft).toEqual(next);
  expect(result.current.submitting).toBe(false);
});
