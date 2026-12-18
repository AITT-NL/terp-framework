import { expect, it } from "vitest";
import * as core from "@terpjs/react-core";

const files = import.meta.glob("./**/*.{ts,tsx}", {
  query: "?raw", import: "default", eager: true,
});

it("keeps the existing composer usable without the conversation capability", () => {
  expect(core.ConversationComposer).toBeTypeOf("function");
  for (const symbol of ["Conversation", "ConversationQueue", "ConversationContext", "readConversationRun"]) {
    expect(core).not.toHaveProperty(symbol);
  }
  for (const [file, text] of Object.entries(files)) {
    if (file.includes(".test.") || file.startsWith("./conversations/")) continue;
    expect(text, file).not.toMatch(/["'][^"'\n]*\/conversations(?:\/|["'])/);
  }
});
