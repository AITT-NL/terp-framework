/**
 * Whether nobody has the focus any more, because the control that had it was switched off or is
 * gone. A dialog holds it itself when there is no control in it that can.
 */
export function isFocusLost(): boolean {
  const active = document.activeElement;
  return active === null || active === document.body || active.matches("dialog, :disabled");
}

/** Give the focus to the first of *candidates* that can take it: one that is switched off or hidden cannot. */
export function focusFirst(candidates: Iterable<Element | null>): void {
  for (const candidate of candidates) {
    if (candidate instanceof HTMLElement) candidate.focus();
    if (candidate !== null && candidate === document.activeElement) return;
  }
}
