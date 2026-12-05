import type { FormEvent } from "react";

import { Field } from "./Field";
import { Stack } from "./layout";
import { Button } from "./ui/Button";
import { Textarea } from "./ui/Textarea";
import { useUiText, type UiText } from "./uiText";

export interface ConversationComposerProps {
  draft: string;
  onDraftChange: (draft: string) => void;
  /** Called with the original text, including indentation and line breaks. */
  onSend: (draft: string) => void;
  messageLabel: UiText;
  sendLabel: UiText;
  /** The owner can disable sending while accepting the next draft. */
  sendDisabled?: boolean;
  /** Supply only while a run can be stopped. */
  stop?: { label: UiText; onStop: () => void; disabled?: boolean };
  errorMessage?: UiText;
}

/**
 * Controlled message entry for an assistant conversation. The caller clears the draft
 * after accepting a message and supplies the transport, pending state and retry feedback.
 */
export function ConversationComposer({
  draft, onDraftChange, onSend, messageLabel, sendLabel, sendDisabled, stop, errorMessage,
}: ConversationComposerProps) {
  const resolve = useUiText();
  const canSend = !sendDisabled && draft.trim().length > 0;
  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (canSend) onSend(draft);
  }

  return (
    <form onSubmit={submit}>
      <Stack gap={2}>
        <Field label={messageLabel} error={errorMessage === undefined ? undefined : resolve(errorMessage)}>
          <Textarea rows={3} value={draft} onChange={event => onDraftChange(event.target.value)} />
        </Field>
        <Stack direction="row" gap={2} wrap>
          <Button type="submit" disabled={!canSend}>{resolve(sendLabel)}</Button>
          {stop && <Button type="button" variant="secondary" disabled={stop.disabled} onClick={stop.onStop}>
            {resolve(stop.label)}
          </Button>}
        </Stack>
      </Stack>
    </form>
  );
}
