// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { ConversationComposer } from "./ConversationComposer";

afterEach(cleanup);

describe("ConversationComposer", () => {
  const labels = { messageLabel: "Message", sendLabel: "Send" };
  it("preserves multiline input and leaves draft acceptance with the owner", () => {
    const onDraftChange = vi.fn(), onSend = vi.fn();
    const props = { ...labels, onDraftChange, onSend };
    const { rerender } = render(<ConversationComposer {...props} draft="" />);
    const field = screen.getByRole("textbox", { name: "Message" });
    fireEvent.change(field, { target: { value: "Hello" } });
    expect(onDraftChange).toHaveBeenCalledWith("Hello");
    const draft = "  one\n  two\n";
    rerender(<ConversationComposer {...props} draft={draft} />);
    fireEvent.click(screen.getByRole("button", { name: "Send" }));
    expect(onSend).toHaveBeenCalledExactlyOnceWith(draft);
    expect((field as HTMLTextAreaElement).value).toBe(draft);
  });

  it("guards submission while pending or blank, and stops without submitting", () => {
    const onSend = vi.fn(), onStop = vi.fn();
    const props = { ...labels, onDraftChange: vi.fn(), onSend };
    const { rerender } = render(<ConversationComposer {...props} draft={" \n "} />);
    const button = screen.getByRole<HTMLButtonElement>("button", { name: "Send" });
    expect(button.disabled).toBe(true);
    fireEvent.submit(button.form!);
    rerender(<ConversationComposer {...props} draft="Next" sendDisabled
      stop={{ label: "Stop", onStop }} errorMessage="Please try again" />);
    expect(button.disabled).toBe(true);
    fireEvent.submit(button.form!);
    fireEvent.click(screen.getByRole("button", { name: "Stop" }));
    expect(onStop).toHaveBeenCalledOnce();
    expect(onSend).not.toHaveBeenCalled();
    expect(screen.getByRole("alert").textContent).toBe("Please try again");
  });
});
