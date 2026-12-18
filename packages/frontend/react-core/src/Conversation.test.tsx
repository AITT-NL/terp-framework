// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import Ajv2020 from "@redocly/ajv/dist/2020";
import schema from "@terpjs/spec/conversation-events.schema.json";
import fixtures from "@terpjs/spec/conversation-events.fixtures.json";

import { Conversation, type ConversationProps } from "@terpjs/react-core/conversations";
import { ConversationContext } from "@terpjs/react-core/conversations/context";
import { ConversationQueue } from "@terpjs/react-core/conversations/queue";
import { readConversationRun } from "@terpjs/react-core/conversations/run";
import plan from "../../../../presets/chat-sidebar/plan.json";

afterEach(cleanup);

const validate = new Ajv2020({strict: false}).compile(schema);
const recorded = readConversationRun(fixtures.streams[0].events, validate);
const removed = vi.fn();
const props: ConversationProps = {
  messages: recorded.items.map(item => ({
    id: item.id, authorLabel: "Assistant", content: item.kind === "text" ? item.text : null,
  })),
  transcriptLabel: "Conversation",
  composer: {messageLabel: "Message", sendLabel: "Send", draft: "Hi", onDraftChange: vi.fn(), onSend: vi.fn()},
  plan,
  extensions: {
    context_meter: () => <ConversationContext label="Context" usedTokens={20} windowTokens={100} />,
    message_queue: () => <ConversationQueue label="Queue" queued={[{id:"q1",text:"Next",removeLabel:"Remove next"}]}
      onRemove={removed} />,
  },
};

describe("resolved conversation extensions", () => {
  it("replays the recorded answer and places optional features through the plan", () => {
    const {rerender} = render(<Conversation {...props} workingLabel="Working" />);
    expect(screen.getByRole("log", {name: "Conversation"}).textContent).toContain("Hello world.");
    expect(screen.getByRole("status").textContent).toBe("Working");
    expect(screen.getByRole("meter", {name: "Context"}).getAttribute("value")).toBe("20");
    expect(plan.omitted.attachment).toContain("files");
    fireEvent.click(screen.getByRole("button", {name: "Remove next"}));
    expect(removed).toHaveBeenCalledWith("q1");
    expect(props.composer.onSend).not.toHaveBeenCalled();
    rerender(<Conversation {...props} plan={{...plan, placements:{}}} />);
    expect(screen.queryByRole("meter")).toBeNull();
    expect(screen.queryByRole("list")).toBeNull();
    fireEvent.click(screen.getByRole("button", {name: "Send"}));
    expect(props.composer.onSend).toHaveBeenCalledWith("Hi");
  });
  it("preserves plain text in messages and queued drafts while letting rich content own its layout", () => {
    const plain = "  line one\n    line two " + "x".repeat(256);
    render(<Conversation {...props} messages={[
      { id: "plain", authorLabel: "Me", content: plain },
      { id: "rich", authorLabel: "Assistant", content: <pre>code</pre> },
    ]} />);
    const [message, rich] = screen.getAllByRole("article");
    const selector = '[data-terp="conversation-text"]';
    expect(message.querySelector(selector)?.textContent).toBe(plain);
    expect(screen.getByRole("listitem").querySelector(selector)?.textContent).toBe("Next");
    expect(rich.querySelector(selector)).toBeNull();
    expect(rich.querySelector("pre")?.textContent).toBe("code");
  });
  it("rejects unresolved or contradictory registrations by name", () => {
    expect(() => render(<Conversation {...props} extensions={{}} />)).toThrow(/context_meter.*conversation.header/);
    for (const [point, extension] of [["conversation.footer","attachment"], ["conversation.invalid","other"]]) {
      expect(() => render(<Conversation {...props} plan={{ ...plan, placements:{[point]:[extension]} }} />))
        .toThrow(new RegExp(point));
    }
  });
  it("passes the preset settings and renders an unknown capacity without a percentage", () => {
    render(<Conversation {...props} plan={{...plan, placements: {"conversation.footer":["other"]},
      settings:{other:{count:5}}}} extensions={{other: ({settings}) =>
        <ConversationContext label="Used" usedTokens={Number(settings.count)} windowTokens={0} />}} />);
    expect(screen.getByLabelText("Used").textContent).toBe("5");
    expect(screen.queryByRole("meter")).toBeNull();
  });
});
