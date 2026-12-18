import Ajv2020 from "@redocly/ajv/dist/2020";
import schema from "@terpjs/spec/conversation-events.schema.json";
import { readConversationRun } from "@terpjs/react-core/conversations/run";

const validate = new Ajv2020({ strict: false }).compile(schema);
export const examples = [
  ["What moves with inventory?", "The export includes the inventory API, its database revision, the React page, translations and tests. The receiving app owns the copy."],
  ["What stays in the source app?", "Existing inventory records stay in the source database. The receiver chooses who can edit items and supplies its own identity configuration."],
  ["How do I check the installation?", "Run the preview from the source app.\n\nterp module verify inventory --portable ../receiver\n\nThen test the transfer in a disposable copy before adopting it."],
] as const;

/** Demo data only. Complete events pass through the same reader as a recorded run. */
export function replay(text: string) {
  const reply = examples.find(([prompt]) => prompt === text.trim())?.[1]
    ?? "This preview plays recorded replies. Choose one of the inventory questions to see its answer.";
  const threadId = "inventory";
  const runId = "example";
  const messageId = "reply";
  const result = readConversationRun([
    { type: "RUN_STARTED", threadId, runId, protocolVersion: "1.0", metadata: { terp: { schemaVersion: 1 } } },
    { type: "TEXT_MESSAGE_START", messageId, role: "assistant" },
    { type: "TEXT_MESSAGE_CONTENT", messageId, delta: reply },
    { type: "TEXT_MESSAGE_END", messageId },
    { type: "RUN_FINISHED", threadId, runId, outcome: { type: "success" } },
  ], validate);
  const item = result.items[0];
  if (item?.kind !== "text") throw new Error("Expected a text recording.");
  return item.text;
}
