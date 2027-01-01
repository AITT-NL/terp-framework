"""Editable custom form and regression tests emitted beside a new module's list."""

CREATE_FORM_TSX = """\
import { Button, Field, Input, Stack, useCreateDraft, useStrings } from "@terpjs/react-core";
import type { UiText } from "@terpjs/react-core";
import type { FormEvent } from "react";

type Draft = { name: string };

interface CreateFormProps {
  nameLabel: UiText;
  onCreate: (draft: Draft) => Promise<void>;
}

export function __PASCAL__CreateForm({ nameLabel, onCreate }: CreateFormProps) {
  const { draft, setDraft, submitting, submit } = useCreateDraft<Draft>({ name: "" });
  const strings = useStrings();

  async function onSubmit(event: FormEvent) {
    event.preventDefault();
    if (!draft.name.trim()) return;
    try {
      await submit(onCreate);
    } catch {
      // ResourceList displays the error from resource.mutate. The draft stays editable for retry.
    }
  }

  return (
    <Stack as="form" onSubmit={onSubmit}>
      <Field label={nameLabel}__NAME_ICON__>
        <Input
          required
          maxLength={200}
          value={draft.name}
          onChange={(event) => setDraft({ ...draft, name: event.target.value })}
        />
      </Field>
      <Button type="submit" loading={submitting}>{strings.add}</Button>
    </Stack>
  );
}
"""

CREATE_FORM_TEST_TSX = """\
import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { expect, it, vi } from "vitest";

import { __PASCAL__CreateForm } from "./__PASCAL__CreateForm";

function renderPendingForm() {
  let resolveSave!: () => void;
  const pending = new Promise<void>((resolve) => { resolveSave = resolve; });
  const save = vi.fn(() => pending);
  render(<__PASCAL__CreateForm nameLabel="Name" onCreate={save} />);
  const input = screen.getByRole<HTMLInputElement>("textbox", { name: "Name" });
  fireEvent.change(input, { target: { value: "First" } });
  const finishSave = () => act(async () => { resolveSave(); await pending; });
  return { input, save, finishSave };
}

it("sends one create request for two immediate submissions", async () => {
  const { input, save, finishSave } = renderPendingForm();
  const form = input.form!;
  act(() => {
    fireEvent.submit(form);
    fireEvent.submit(form);
  });
  expect(save).toHaveBeenCalledExactlyOnceWith({ name: "First" });
  expect(screen.getByRole("button")).toBeDisabled();
  await finishSave();
  expect(screen.getByRole("button")).toBeEnabled();
});

it("keeps a later edit when the submitted draft succeeds", async () => {
  const { input, save, finishSave } = renderPendingForm();
  fireEvent.submit(input.form!);
  expect(save).toHaveBeenCalledExactlyOnceWith({ name: "First" });
  fireEvent.change(input, { target: { value: "Next" } });
  await finishSave();
  expect(input).toHaveValue("Next");
});

it("retains a failed draft, then clears it after a successful retry", async () => {
  const save = vi.fn().mockRejectedValueOnce(new Error("Failed")).mockResolvedValueOnce(undefined);
  render(<__PASCAL__CreateForm nameLabel="Name" onCreate={save} />);
  const input = screen.getByRole<HTMLInputElement>("textbox", { name: "Name" });
  fireEvent.change(input, { target: { value: "Retry me" } });
  fireEvent.submit(input.form!);
  await waitFor(() => expect(screen.getByRole("button")).toBeEnabled());
  expect(input).toHaveValue("Retry me");
  fireEvent.submit(input.form!);
  await waitFor(() => expect(input).toHaveValue(""));
  expect(save.mock.calls).toEqual([[{ name: "Retry me" }], [{ name: "Retry me" }]]);
});

it("sends nothing for a blank name, and never reloads the page", () => {
  const save = vi.fn(async () => {});
  render(<__PASCAL__CreateForm nameLabel="Name" onCreate={save} />);
  const input = screen.getByRole<HTMLInputElement>("textbox", { name: "Name" });
  fireEvent.change(input, { target: { value: "   " } });
  // fireEvent answers false once the form has prevented the browser's own submission.
  expect(fireEvent.submit(input.form!)).toBe(false);
  expect(save).not.toHaveBeenCalled();
});
"""
