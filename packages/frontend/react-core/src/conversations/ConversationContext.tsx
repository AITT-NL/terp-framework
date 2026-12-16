import { useUiText, type UiText } from "@terpjs/react-core";

export interface ConversationContextProps {
  label: UiText;
  usedTokens: number;
  windowTokens: number;
}

/** A zero-sized window denotes unknown capacity. Never manufacture a percentage. */
export function ConversationContext({label, usedTokens, windowTokens}: ConversationContextProps) {
  const resolve = useUiText();
  const text = resolve(label);
  if (!windowTokens) return <span aria-label={text}>{usedTokens}</span>;
  return <meter min={0} max={windowTokens} value={usedTokens} aria-label={text} />;
}
