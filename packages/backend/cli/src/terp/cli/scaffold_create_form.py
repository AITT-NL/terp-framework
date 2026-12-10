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
      <Field label={nameLabel}>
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

it("submits once and keeps edits made while saving", async () => {
  let finish!: () => void;
  const pending = new Promise<void>((resolve) => { finish = resolve; });
  const save = vi.fn(() => pending);
  render(<__PASCAL__CreateForm nameLabel="Name" onCreate={save} />);
  const input = screen.getByRole<HTMLInputElement>("textbox", { name: "Name" });
  const form = input.form!;
  fireEvent.change(input, { target: { value: "First" } });
  act(() => {
    fireEvent.submit(form);
    fireEvent.submit(form);
  });
  expect(save).toHaveBeenCalledExactlyOnceWith({ name: "First" });
  expect(screen.getByRole("button")).toBeDisabled();
  fireEvent.change(input, { target: { value: "Next" } });
  await act(async () => { finish(); await pending; });
  expect(input).toHaveValue("Next");
  expect(screen.getByRole("button")).toBeEnabled();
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
"""
