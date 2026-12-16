import Ajv2020 from "@redocly/ajv/dist/2020";
import schema from "@terpjs/spec/conversation-events.schema.json";
import fixtures from "@terpjs/spec/conversation-events.fixtures.json";
import { describe, expect, it } from "vitest";
import { acceptsConversationEvent, readConversationRun } from "@terpjs/react-core/conversations/run";

const matchesSchema = new Ajv2020({strict: false}).compile(schema);

describe("the recorded Assistant contract", () => {
  for (const sample of fixtures.events) {
    it(sample.id, () => {
      expect(acceptsConversationEvent(sample.event, matchesSchema)).toBe(sample.expect === "valid");
    });
  }
  for (const sample of fixtures.streams) {
    it(sample.id, () => {
      const read = () => readConversationRun(sample.events, matchesSchema);
      if (sample.expect === "valid") expect(read()).toStrictEqual(sample.reads);
      else expect(read).toThrowError(expect.objectContaining({at: sample.at, rule: sample.rule}));
    });
  }
  it("refuses a disconnect at every prefix of each valid recording", () => {
    for (const sample of fixtures.streams.filter(stream => stream.expect === "valid")) {
      for (let at = 0; at < sample.events.length; at++) {
        const rule = at === 0 ? "starts-with-run-started" : "ends-with-one-terminal";
        expect(() => readConversationRun(sample.events.slice(0, at), matchesSchema))
          .toThrowError(expect.objectContaining({at, rule}));
      }
    }
  });
  it("refuses values that cannot round-trip through JSON in an open payload", () => {
    for (const data of [Number.POSITIVE_INFINITY, NaN, undefined, 1n]) {
      const event = {type: "CUSTOM", name: "local.data", value: {data}};
      expect(acceptsConversationEvent(event, matchesSchema)).toBe(false);
    }
  });
  it("limits the depth and size of an individual event before display", () => {
    const event = {type: "CUSTOM", name: "local.data", value: {} as unknown};
    for (let i=0; i<schema.$defs.maxEventDepth.const; i++) event.value = [event.value];
    expect(acceptsConversationEvent(event, matchesSchema)).toBe(false);
    event.value = "é".repeat(schema.$defs.maxEventBytes.const/2);
    expect(acceptsConversationEvent(event, matchesSchema)).toBe(false);
    event.value = "\ud801";
    expect(acceptsConversationEvent(event, matchesSchema)).toBe(false);
  });
});

describe("failed conversation replay", () => {
  const prefix = fixtures.streams[0].events.slice(0, 4);
  for (const [label, events, rule] of [
    ["truncated", prefix, "ends-with-one-terminal"],
    ["invalid", [...prefix, { type: "TEXT_MESSAGE_CONTENT", delta: "rejected" }], "events-are-valid"],
    ["wrong message", [...prefix, { type: "TEXT_MESSAGE_CONTENT", messageId: "unknown", delta: "rejected" }], "text-message-lifecycle"],
  ] as const) {
    it("keeps the accepted text of a " + label + " run", () => {
      expect(() => readConversationRun(events, matchesSchema)).toThrowError(expect.objectContaining({
        at: prefix.length, rule,
        partial: expect.objectContaining({
          outcome: "error", error: expect.objectContaining({ code: rule }),
          items: [{ kind: "text", id: "msg-1", text: "Hello world." }],
        }),
      }));
    });
  }
});
