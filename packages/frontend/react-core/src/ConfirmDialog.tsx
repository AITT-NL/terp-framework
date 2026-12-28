import { useEffect, useId, useLayoutEffect, useRef } from "react";
import type { ReactNode } from "react";

import { Button } from "./ui/Button";
import { focusFirst, isFocusLost } from "./lostFocus";
import { injectTerpStyles } from "./styles";
import { resolveUiTextNode, useStrings, useUiText } from "./uiText";
import type { UiText, UiTextNode } from "./uiText";

injectTerpStyles();

export interface ConfirmDialogProps {
  /** Whether the dialog is shown (controlled). */
  open: boolean;
  /** Called with `false` when the user dismisses (cancel, backdrop click, Escape). */
  onOpenChange: (open: boolean) => void;
  /** Called when the user confirms. The caller closes the dialog once the action succeeds. */
  onConfirm: () => void;
  /** Short question — what is about to happen. */
  title: UiText;
  /** Optional consequence explanation, and the place to say why the action was refused. */
  description?: UiTextNode;
  /** Confirm-button label; defaults to the `confirm` string. */
  confirmLabel?: UiText;
  /** Cancel-button label; defaults to the `cancel` string. */
  cancelLabel?: UiText;
  /** Style the confirm button as destructive (delete / remove / deactivate). */
  destructive?: boolean;
  /** Keep the dialog inert while the confirmed action is in flight: disables both
   * buttons and blocks Escape / backdrop dismissal until the action settles. */
  isPending?: boolean;
  /** Disable confirmation until required dialog input is valid. */
  confirmDisabled?: boolean;
}

/**
 * The shared confirmation dialog — replaces `window.confirm()` with an accessible,
 * token-styled modal. Use it before any destructive or irreversible action (delete,
 * remove, deactivate), with `destructive` marking the confirm button.
 *
 * Built on the native `<dialog>` element via `showModal()`, so the platform provides
 * the modal contract for free: initial focus, focus trapping, focus restore to the
 * opener (from an entry of a menu: close that menu with `close()` first, which gives the focus
 * to its button), Escape handling, and top-layer rendering (never clipped by ancestor
 * overflow/transform, always above toasts). Dismissal is possible via the cancel
 * button, backdrop click, or Escape — except while `isPending`, which keeps the
 * dialog inert until the confirmed action settles. When it settles and the dialog is still open,
 * the focus is on the field with the error, else on the button that was pressed. The element
 * stays mounted while closed (hidden by the UA `dialog:not([open])` rule) so closing goes
 * through `close()` — the step that restores focus to the opener.
 *
 * Say why an action was refused inside the open dialog, as an `Alert` in `description` or as
 * the `error` of its `Field`: a toast is behind the dialog, out of reach of a screen reader.
 */
export function ConfirmDialog({
  open,
  onOpenChange,
  onConfirm,
  title,
  description,
  confirmLabel,
  cancelLabel,
  destructive,
  isPending = false,
  confirmDisabled,
}: ConfirmDialogProps) {
  const strings = useStrings();
  const resolve = useUiText();
  const titleId = useId();
  const descriptionId = useId();
  const dialogRef = useRef<HTMLDialogElement>(null);
  const openerRef = useRef<Element | null>(null);
  const pressedRef = useRef<Element | null>(null);

  useEffect(() => {
    const dialog = dialogRef.current;
    if (dialog === null) {
      return;
    }
    if (open && !dialog.open) {
      openerRef.current = document.activeElement;
      dialog.showModal();
    } else if (!open && dialog.open) {
      dialog.close();
      openerRef.current = null;
    }
  }, [open]);

  // A dialog that is taken off the page while it is open gives nothing back by itself.
  useEffect(() => () => {
    if (isFocusLost()) focusFirst([openerRef.current]);
  }, []);

  // The browser takes the focus from a button that is switched off, so whoever pressed it gets it
  // back when the request ends and the question is still there: at the field to correct, if any.
  useLayoutEffect(() => {
    const dialog = dialogRef.current;
    if (isPending) {
      pressedRef.current = document.activeElement;
    } else if (open && dialog?.contains(pressedRef.current) && isFocusLost()) {
      focusFirst([
        ...dialog.querySelectorAll('[aria-invalid="true"]'),
        pressedRef.current,
        ...dialog.querySelectorAll('[data-terp="dialog-actions"] button'),
      ]);
    }
  }, [isPending]);

  useEffect(() => {
    if (!open) {
      return;
    }
    // The top layer blocks interaction with the page but not scrolling behind it.
    const previous = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    return () => {
      document.body.style.overflow = previous;
    };
  }, [open]);

  return (
    <dialog
      ref={dialogRef}
      data-terp="dialog"
      aria-labelledby={titleId}
      // The consequence is the information a user needs before confirming a destructive action,
      // and a modal announces its name and its description on open — unlinked body copy is
      // reached only by manual exploration. Conditional, so a description-less dialog carries
      // no dangling idref.
      aria-describedby={description !== undefined ? descriptionId : undefined}
      onCancel={(event) => {
        // Not of this dialog: a field in it whose file picker was closed without a choice.
        if (event.target !== event.currentTarget) {
          return;
        }
        // Escape: stay controlled — never let the platform close the element itself.
        event.preventDefault();
        if (!isPending) {
          onOpenChange(false);
        }
      }}
      onClose={() => {
        // The browser lets a page refuse Escape only a few times and then closes the dialog. For
        // its owner it is still open, with the page behind it locked and an answer to come.
        const dialog = dialogRef.current;
        if (open && dialog !== null && !dialog.open) {
          dialog.showModal();
          // Opening moves the focus to a link or a field in the text. The person did not, so the
          // pressed button still gets it back when the request ends.
          if (isPending) (document.activeElement as HTMLElement | null)?.blur();
        }
      }}
      onClick={(event) => {
        // A click on the backdrop targets the <dialog> element itself. The second click of a
        // double click lands there too when the first one opened the dialog, and is no answer.
        if (event.target === dialogRef.current && event.detail < 2 && !isPending) {
          onOpenChange(false);
        }
      }}
    >
      <div data-terp="dialog-body">
        <h2 id={titleId} data-terp="dialog-title">
          {resolve(title)}
        </h2>
        {description !== undefined && (
          <div id={descriptionId} data-terp="dialog-description">
            {resolveUiTextNode(description, resolve)}
          </div>
        )}
        <div data-terp="dialog-actions">
          <Button variant="secondary" disabled={isPending} onClick={() => onOpenChange(false)}>
            {resolve(cancelLabel ?? strings.cancel)}
          </Button>
          <Button
            variant={destructive ? "danger" : "primary"}
            disabled={isPending || confirmDisabled}
            onClick={onConfirm}
          >
            {resolve(confirmLabel ?? strings.confirm)}
          </Button>
        </div>
      </div>
    </dialog>
  );
}
