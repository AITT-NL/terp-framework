import { startTransition, useLayoutEffect, useReducer, useRef, useState } from "react";
import type { FormHTMLAttributes, SubmitEvent } from "react";

import { fieldsWithError, focusError, focusFirst, isFocusGiven, isFocusLost } from "./lostFocus";

/** One press on Save, until its answer is shown or the person goes on with something else. */
interface Submission {
  /** Whether the promise of the app's handler is not settled. Nothing when the app gave none. */
  isPending?: boolean;
  look: () => void;
  stop: () => void;
}

const isOpen = (control: Element | null) => control?.getAttribute("aria-expanded") === "true";

/**
 * Follow one submit of *form*, made with the button *submitter*. When the save has ended, the first
 * field with an error gets the focus. When there is none, the button that was switched off gets back
 * what it lost, and the page stays where it is. Somebody who types, opens a list or goes elsewhere in
 * the meantime keeps the focus. *onEnd* is called when the save was seen and has ended.
 */
function follow(form: HTMLFormElement, submitter: HTMLElement | null, onEnd: (one: Submission) => void): Submission {
  let from = document.activeElement;
  const wasOpen = isOpen(from);
  let wasOff = false;
  let wasSaving = false;
  let isGuessed = false;
  const oldErrors = new Set(fieldsWithError(form));
  const ended = new AbortController();
  const observer = new MutationObserver(look);

  const submission: Submission = { look, stop };

  function stop() {
    ended.abort();
    observer.disconnect();
  }

  function stopWhenElsewhere() {
    const active = document.activeElement;
    // They opened the list of the field in which they pressed Enter, and are choosing.
    if (active === from && !wasOpen && isOpen(active)) return stop();
    // What holds the form can have the focus itself: `main`, after a click beside the controls.
    if (!isFocusGiven() && !isFocusLost() && active !== from && active?.contains(form) === false) stop();
  }

  function look() {
    stopWhenElsewhere();
    if (ended.signal.aborted) return;
    const errors = fieldsWithError(form);
    for (const field of oldErrors) if (!errors.includes(field)) oldErrors.delete(field);
    // A field that was right before the submit is wrong by its answer. An old error may stand there
    // while the app saves, so that one waits until the promise is settled and the button is on.
    const isNew = errors.length > oldErrors.size;
    const isSaving = submission.isPending
      || submitter?.matches(':disabled, [aria-disabled="true"], [aria-busy="true"]') === true;
    wasSaving ||= isSaving || submission.isPending === false;
    const isOff = from?.matches(":disabled") === true;
    const isOnAgain = wasOff && !isOff;
    wasOff = isOff;
    if ((isNew || (!isSaving && !isGuessed)) && focusError(form)) {
      if (isNew) return stop();
      // Not certain: an app may show nothing at all of its save. Then the answer is still to come.
      isGuessed = true;
      from = document.activeElement;
    } else if (isOnAgain && isFocusLost()) focusFirst([from], { preventScroll: true });
    if (wasSaving && !isSaving) onEnd(submission);
  }

  // The form does not render when a field reads its error by itself, or when the button is elsewhere.
  observer.observe(form, { subtree: true, childList: true, attributeFilter: ["aria-invalid", "disabled"] });
  if (submitter !== null) observer.observe(submitter, { attributeFilter: ["disabled", "aria-disabled", "aria-busy"] });
  document.addEventListener("focusin", stopWhenElsewhere, { signal: ended.signal });
  document.addEventListener("input", stop, { signal: ended.signal });
  return submission;
}

/**
 * The `<form>` of the framework, which `Stack as="form"` renders. After a save that was refused it
 * puts the focus on the field with the error; an app does nothing for it.
 */
export function Form({ onSubmit, ...rest }: FormHTMLAttributes<HTMLFormElement>) {
  const sent = useRef<Submission>(undefined);
  const [, render] = useReducer((count: number) => count + 1, 0);
  const [ended, setEnded] = useState<Submission>();

  // After a render, because a second refusal for the same reason changes nothing on the screen.
  useLayoutEffect(() => {
    sent.current?.look();
    ended?.stop();
  });
  useLayoutEffect(() => () => sent.current?.stop(), []);

  function submit(event: SubmitEvent<HTMLFormElement>) {
    // A form in a popover of this one is another form, and React sends its submit through here.
    if (event.target !== event.currentTarget) return onSubmit?.(event);
    sent.current?.stop();
    // An error that comes after the save is no answer to it. Not at once, but in a render of less
    // haste: an app can take over the error in an effect, after its button is on again.
    const submission = follow(event.currentTarget, event.nativeEvent.submitter ?? null, (one) => {
      startTransition(() => setEnded(one));
    });
    sent.current = submission;
    const saved: unknown = onSubmit?.(event);
    // What the app changed in the same step is rendered together with this.
    if (!(saved instanceof Promise)) return render();
    submission.isPending = true;
    // `finally` keeps the error of a handler that fails: the browser still reports it.
    void saved.finally(() => {
      submission.isPending = false;
      if (sent.current === submission) render();
    });
  }

  return <form {...rest} onSubmit={submit} />;
}
