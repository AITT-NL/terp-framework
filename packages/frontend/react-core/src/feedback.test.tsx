// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { ConfirmDialog } from "./ConfirmDialog";
import type { ConfirmDialogProps } from "./ConfirmDialog";
import { EmptyState } from "./EmptyState";
import { describeError, ErrorState } from "./ErrorState";
import { UiTextProvider } from "./uiText";
import { Button } from "./ui/Button";
import { Input } from "./ui/Input";
import { RadioGroup } from "./ui/Radio";

afterEach(cleanup);

describe("EmptyState", () => {
  it("renders title, description, and the action slot", () => {
    render(
      <EmptyState
        title="No tasks yet"
        description="Create your first task to get going."
        action={<Button>New task</Button>}
      />,
    );

    expect(screen.getByText("No tasks yet")).toBeInTheDocument();
    expect(screen.getByText("Create your first task to get going.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "New task" })).toBeInTheDocument();
  });
});

describe("describeError", () => {
  it("derives a message from Errors, envelope objects, and strings", () => {
    expect(describeError(new Error("task not found"))).toBe("task not found");
    expect(describeError({ detail: "task not found", code: "not_found" })).toBe(
      "task not found",
    );
    expect(describeError({ code: "not_found" })).toBe("not_found");
    expect(describeError("boom")).toBe("boom");
    expect(describeError(42)).toBeNull();
    expect(describeError(null)).toBeNull();
  });
});

describe("ErrorState", () => {
  it("is an alert with a default title and the derived error message", () => {
    render(<ErrorState error={new Error("task not found")} />);

    const alert = screen.getByRole("alert");
    expect(alert).toHaveTextContent("Something went wrong.");
    expect(alert).toHaveTextContent("task not found");
  });

  it("prefers an explicit description and localises the title", () => {
    render(
      <UiTextProvider strings={{ errorTitle: "Er ging iets mis." }}>
        <ErrorState description="Try again later." error={new Error("ignored")} />
      </UiTextProvider>,
    );

    expect(screen.getByRole("alert")).toHaveTextContent("Er ging iets mis.");
    expect(screen.getByText("Try again later.")).toBeInTheDocument();
    expect(screen.queryByText("ignored")).not.toBeInTheDocument();
  });
});

describe("ConfirmDialog", () => {
  it("is closed (not modal) while open is false", () => {
    render(
      <ConfirmDialog open={false} onOpenChange={() => {}} onConfirm={() => {}} title="Delete?" />,
    );
    // The element stays mounted (so closing runs close(), which restores opener focus)
    // but is not shown: no `open` attribute means the UA hides it.
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });

  it("closes via close() when open flips back to false", () => {
    const { rerender } = render(
      <ConfirmDialog open onOpenChange={() => {}} onConfirm={() => {}} title="Delete?" />,
    );
    expect(screen.getByRole("dialog")).toBeInTheDocument();
    rerender(
      <ConfirmDialog open={false} onOpenChange={() => {}} onConfirm={() => {}} title="Delete?" />,
    );
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });

  it("links the consequence text to the dialog, and only when there is one", () => {
    const { rerender } = render(
      <ConfirmDialog
        open
        onOpenChange={() => {}}
        onConfirm={() => {}}
        title="Delete this link?"
        description="Its mappings and its run history are removed with it."
      />,
    );
    // A modal announces its name and its description on open. Unlinked body copy is reached
    // only by manual exploration — the wrong ergonomics for the one screen whose whole job is
    // telling someone what a destructive action will do.
    const dialog = screen.getByRole("dialog");
    const describedBy = dialog.getAttribute("aria-describedby");
    expect(describedBy).not.toBeNull();
    expect(document.getElementById(describedBy!)?.textContent).toBe(
      "Its mappings and its run history are removed with it.",
    );
    // No description means no attribute, rather than an idref pointing at nothing.
    rerender(
      <ConfirmDialog open onOpenChange={() => {}} onConfirm={() => {}} title="Delete this link?" />,
    );
    expect(screen.getByRole("dialog")).not.toHaveAttribute("aria-describedby");
  });

  it("confirms and cancels through the labelled buttons", () => {
    const onConfirm = vi.fn();
    const onOpenChange = vi.fn();
    render(
      <ConfirmDialog
        open
        onOpenChange={onOpenChange}
        onConfirm={onConfirm}
        title="Delete this task?"
        description="This cannot be undone."
        destructive
      />,
    );

    expect(screen.getByRole("dialog", { name: "Delete this task?" })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Confirm" }));
    expect(onConfirm).toHaveBeenCalledTimes(1);
    fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
    expect(onOpenChange).toHaveBeenCalledWith(false);
  });

  it("dismisses on Escape (native cancel) while idle", () => {
    const onOpenChange = vi.fn();
    render(
      <ConfirmDialog open onOpenChange={onOpenChange} onConfirm={() => {}} title="Delete?" />,
    );

    const dialog = screen.getByRole("dialog");
    const cancelEvent = new Event("cancel", { cancelable: true });
    fireEvent(dialog, cancelEvent);
    expect(cancelEvent.defaultPrevented).toBe(true);
    expect(onOpenChange).toHaveBeenCalledWith(false);
  });

  it("stays when somebody closes the file picker of a field in it without a choice", () => {
    // That is a "cancel" too. It comes up from the field to the dialog, and is no Escape.
    const onOpenChange = vi.fn();
    render(
      <ConfirmDialog open onOpenChange={onOpenChange} onConfirm={() => {}} title="Replace the logo?"
        description={<input type="file" aria-label="Logo" />} />,
    );
    fireEvent(screen.getByLabelText("Logo"), new Event("cancel", { bubbles: true }));
    expect(onOpenChange).not.toHaveBeenCalled();
  });

  it("blocks Escape and backdrop dismissal and disables buttons while pending", () => {
    const onOpenChange = vi.fn();
    render(
      <ConfirmDialog
        open
        onOpenChange={onOpenChange}
        onConfirm={() => {}}
        title="Delete?"
        isPending
      />,
    );

    expect(screen.getByRole("button", { name: "Confirm" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Cancel" })).toBeDisabled();
    const dialog = screen.getByRole("dialog");
    fireEvent(dialog, new Event("cancel", { cancelable: true }));
    fireEvent.click(dialog);
    expect(onOpenChange).not.toHaveBeenCalled();
  });

  it("dismisses on backdrop click while idle, but not on clicks inside the panel", () => {
    const onOpenChange = vi.fn();
    render(
      <ConfirmDialog
        open
        onOpenChange={onOpenChange}
        onConfirm={() => {}}
        title="Delete?"
        description="Body copy"
      />,
    );

    fireEvent.click(screen.getByText("Body copy"));
    expect(onOpenChange).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("dialog"));
    expect(onOpenChange).toHaveBeenCalledWith(false);
  });

  it("stays open on the second click of the double click that opened it", () => {
    const onOpenChange = vi.fn();
    render(
      <ConfirmDialog open onOpenChange={onOpenChange} onConfirm={() => {}} title="Delete?" />,
    );

    fireEvent.click(screen.getByRole("dialog"), { detail: 2 });
    expect(onOpenChange).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("dialog"), { detail: 1 });
    expect(onOpenChange).toHaveBeenCalledWith(false);
  });

  it("locks body scroll while open and restores it on close", () => {
    const { rerender } = render(
      <ConfirmDialog open onOpenChange={() => {}} onConfirm={() => {}} title="Delete?" />,
    );
    expect(document.body.style.overflow).toBe("hidden");
    rerender(
      <ConfirmDialog open={false} onOpenChange={() => {}} onConfirm={() => {}} title="Delete?" />,
    );
    expect(document.body.style.overflow).toBe("");
  });

  // The browser takes the focus from a button that is switched off; jsdom does not, so these
  // tests do it. That the browser does is held by the keyboard lane of the workbench.
  function refuse(then: Partial<ConfirmDialogProps> = {}, whileItWorks = () => {}) {
    const dialog = (props: Partial<ConfirmDialogProps>) => (
      <ConfirmDialog open onOpenChange={() => {}} onConfirm={() => {}} title="Delete?"
        description={<Input aria-label="Reason" />} {...props} />
    );
    const { rerender } = render(dialog({}));
    const confirm = screen.getByRole("button", { name: "Confirm" });
    confirm.focus();
    rerender(dialog({ isPending: true }));
    confirm.blur();
    whileItWorks();
    rerender(dialog(then));
  }

  it("gives the focus back to the pressed button when the request ends", () => {
    refuse();
    expect(screen.getByRole("button", { name: "Confirm" })).toHaveFocus();
  });

  it("gives it to the field with the error when there is one", () => {
    refuse({ description: <Input aria-label="Reason" aria-invalid="true" /> });
    expect(screen.getByLabelText("Reason")).toHaveFocus();
  });

  it("gives it to the choice that was made when a group of choices has the error", () => {
    const options = ["late", "broken"].map((value) => ({ value, label: value }));
    refuse({ description: <RadioGroup label="Reason" options={options} defaultValue="broken" error="Choose another" /> });
    expect(screen.getByLabelText("broken")).toHaveFocus();
  });

  it("gives it to Cancel when the pressed button stays switched off", () => {
    refuse({ confirmDisabled: true });
    expect(screen.getByRole("button", { name: "Cancel" })).toHaveFocus();
  });

  it("leaves the focus with somebody who moved it while the request ran", () => {
    refuse({}, () => screen.getByLabelText("Reason").focus());
    expect(screen.getByLabelText("Reason")).toHaveFocus();
  });

  it("does not call the focus back to an old question when its page goes away", () => {
    const page = (open?: boolean) => (
      <>
        <Button>Ask</Button>
        {open !== undefined && <ConfirmDialog open={open} onOpenChange={() => {}} onConfirm={() => {}} title="Delete?" />}
      </>
    );
    const { rerender } = render(page(false));
    const button = screen.getByRole("button", { name: "Ask" });
    button.focus();
    rerender(page(true));
    rerender(page(false));
    button.blur();
    rerender(page());
    expect(button).not.toHaveFocus();
  });
});
