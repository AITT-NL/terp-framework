/**
 * Whether nobody has the focus any more, because the control that had it was switched off or is
 * gone. A dialog holds it itself when there is no control in it that can.
 */
export function isFocusLost(): boolean {
  const active = document.activeElement;
  return active === null || active === document.body || active.matches("dialog, :disabled");
}

let isGiving = false;

/** Whether the focus that arrives now is given by the framework, and the person did not go there. */
export function isFocusGiven(): boolean {
  return isGiving;
}

/** Give the focus to the first of *candidates* that can take it: one that is switched off or hidden cannot. */
export function focusFirst(candidates: Iterable<Element | null>, options?: FocusOptions): Element | undefined {
  for (const candidate of candidates) {
    isGiving = true;
    if (candidate instanceof HTMLElement) candidate.focus(options);
    isGiving = false;
    if (candidate !== null && candidate === document.activeElement) return candidate;
  }
}

/** The fields in *container* that carry an error, in the order of the page. */
export function fieldsWithError(container: Element): Element[] {
  return [...container.querySelectorAll('[aria-invalid="true"]')];
}

/**
 * Give the focus to the first field with an error in *container*, and show it with its label and
 * its error. Answers whether there was one that can take it.
 */
export function focusError(container: Element): boolean {
  // A group carries the error of its choices and cannot have the focus itself: the choice that was
  // made gets it, else the first one, as with Tab.
  const field = focusFirst(
    fieldsWithError(container).flatMap((one) => [
      one, ...one.querySelectorAll("input:checked"), ...one.querySelectorAll("input, select, textarea, button"),
    ]),
    { preventScroll: true },
  );
  if (field === undefined) return false;
  const box = field.closest('[data-terp="field"], [data-terp="control-field"], [data-terp="radio-group"]') ?? field;
  const center = (part: Element | null) => part?.scrollIntoView?.({ block: "center" });
  if (isInSight(box)) return true;
  center(box);
  if (isInSight(box)) return true;
  // Higher than the screen: what has the focus comes first, and of a control as high as that its label.
  center(field);
  if (!isInSight(field)) center(box.querySelector('[data-terp="field-label-text"]'));
  return true;
}

/** Whether nothing lies over the top and the bottom of *box*: not the edge of the screen, and no bar that stays in place. */
function isInSight(box: Element): boolean {
  const { left, right, top, bottom } = box.getBoundingClientRect();
  // Nothing is laid out in jsdom, which does not have this function either.
  return [top + 1, bottom - 1].every((y) => box.contains(document.elementFromPoint?.((left + right) / 2, y) ?? null));
}
