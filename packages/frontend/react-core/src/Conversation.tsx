import type { ComponentType, ReactNode } from "react";

import { ConversationComposer, type ConversationComposerProps } from "./ConversationComposer";
import { Stack } from "./layout";
import { useUiText, type UiText } from "./uiText";

/** The part of a resolved unit plan that supplies the surface's extension points. */
export interface ConversationPlan {
  placements: Readonly<Record<string, readonly string[]>>;
  settings: Readonly<Record<string, Readonly<Record<string, unknown>>>>;
  omitted: Readonly<Record<string, string>>;
}

export type ConversationPoint = "conversation.header" | "conversation.composer" | "conversation.footer";
export interface ConversationExtensionProps {
  point: ConversationPoint;
  settings: Readonly<Record<string, unknown>>;
}

export interface ConversationProps {
  /** Stable ids let the surface preserve focus while updating a message in place. */
  messages: readonly { id: string; authorLabel: UiText; content: ReactNode }[];
  transcriptLabel: UiText;
  workingLabel?: UiText;
  composer: ConversationComposerProps;
  plan: ConversationPlan;
  extensions: Readonly<Record<string, ComponentType<ConversationExtensionProps>>>;
}

const points: readonly ConversationPoint[] = [
  "conversation.header", "conversation.composer", "conversation.footer",
];

/** A controlled, provider-independent transcript and composer. */
export function Conversation({
  messages, transcriptLabel, workingLabel, composer, plan, extensions,
}: ConversationProps) {
  const resolve = useUiText();
  for (const point of Object.keys(plan.placements)) {
    if (point.startsWith("conversation.") && !points.some(known => point === known)) {
      throw new Error(`Unknown Conversation extension point '${point}'.`);
    }
  }
  function at(point: ConversationPoint) {
    return (plan.placements[point] ?? []).map(name => {
      if (Object.hasOwn(plan.omitted, name)) {
        throw new Error(`Cannot mount omitted extension '${name}' at '${point}': ${plan.omitted[name]}`);
      }
      const Extension = Object.hasOwn(extensions, name) ? extensions[name] : undefined;
      if (!Extension) throw new Error(`Register extension '${name}' for '${point}'.`);
      const settings = Object.hasOwn(plan.settings, name) ? plan.settings[name] : {};
      return <Extension key={name} point={point} settings={settings} />;
    });
  }
  return (
    <Stack gap={3}>
      {at("conversation.header")}
      <Stack role="log" aria-label={resolve(transcriptLabel)} aria-live="polite" gap={3}>
        {messages.map(message => (
          <Stack key={message.id} as="article" gap={1}>
            <strong>{resolve(message.authorLabel)}</strong>
            {typeof message.content === "string"
              ? <span data-terp="conversation-text">{message.content}</span>
              : message.content}
          </Stack>
        ))}
      </Stack>
      {workingLabel !== undefined && <div role="status">{resolve(workingLabel)}</div>}
      {at("conversation.composer")}
      <ConversationComposer {...composer} />
      {at("conversation.footer")}
    </Stack>
  );
}
