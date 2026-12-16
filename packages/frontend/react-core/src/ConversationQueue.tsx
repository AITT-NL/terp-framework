import { Stack } from "./layout";
import { Button } from "./ui/Button";
import { useUiText, type UiText } from "./uiText";

export interface ConversationQueueProps {
  label: UiText;
  queued: readonly { id: string; text: string; removeLabel: UiText }[];
  onRemove: (id: string) => void;
}

/** An independently supplied extension. Queue state belongs to the caller. */
export function ConversationQueue({label, queued, onRemove}: ConversationQueueProps) {
  const resolve = useUiText();
  if (!queued.length) return null;
  return (
    <Stack as="ol" aria-label={resolve(label)} gap={1}>
      {queued.map(item => (
        <Stack as="li" key={item.id} direction="row" gap={2} wrap>
          <span data-terp="conversation-text">{item.text}</span>
          <Button type="button" size="sm" variant="secondary" onClick={() => onRemove(item.id)}>
            {resolve(item.removeLabel)}
          </Button>
        </Stack>
      ))}
    </Stack>
  );
}
