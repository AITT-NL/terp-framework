import { createContext, useContext, type ReactNode } from "react";
import { Stack, useUiText } from "@terpjs/react-core";
import { Conversation, type ConversationProps } from "@terpjs/react-core/conversations";
import { ConversationContext, type ConversationContextProps } from "@terpjs/react-core/conversations/context";
import { ConversationQueue, type ConversationQueueProps } from "@terpjs/react-core/conversations/queue";
import plan from "./plan.json";

type Controls = {
  context: ConversationContextProps;
  queue: ConversationQueueProps;
};
const ControlsContext = createContext<Controls | null>(null);

function useControls() {
  const value = useContext(ControlsContext);
  if (!value) throw new Error("Mount the sidebar controls inside a Sidebar.");
  return value;
}

// Stable component types preserve focus during token and draft updates.
function ContextMeter() {
  const { context } = useControls();
  const resolve = useUiText();
  return (
    <Stack direction="row" gap={2} align="center" wrap>
      <span>{resolve(context.label)}</span>
      <ConversationContext {...context} />
      {context.windowTokens > 0 && <span>{context.usedTokens} / {context.windowTokens}</span>}
    </Stack>
  );
}

function MessageQueue() {
  const { queue } = useControls();
  return <ConversationQueue {...queue} />;
}

export type SidebarProps = Omit<ConversationProps, "plan" | "extensions"> & Controls & {
  heading: ReactNode;
  label: string;
  extensions?: ConversationProps["extensions"];
  plan?: ConversationProps["plan"];
};

/** The app owns the thread, the transport, translated labels and the panel layout. */
export function Sidebar({
  heading, label, context, queue, extensions, plan: resolved = plan, ...conversation
}: SidebarProps) {
  return (
    <aside aria-label={label}>
      <Stack gap={4}>
        {heading}
        <ControlsContext.Provider value={{ context, queue }}>
          <Conversation {...conversation} plan={resolved} extensions={{
            context_meter: ContextMeter,
            message_queue: MessageQueue,
            ...extensions,
          }} />
        </ControlsContext.Provider>
      </Stack>
    </aside>
  );
}
