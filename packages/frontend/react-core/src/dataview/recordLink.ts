import type { MouseEvent as ReactMouseEvent } from "react";

// A leading record Link, optionally followed by more title content in a Stack. A link buried
// in a description or in an action menu must never become the destination of the whole row.
const leading =
  ':is([data-record-title], [data-record-title] > [data-terp="stack"]:first-child) > [data-terp="link"]:first-child';
const local = 'a[href^="/"]:not([href^="//"], [target], [download])';
export const recordAnchor = `:is(${leading}:is(${local}), ${leading} > ${local})`;
export const recordLinkWrapper = `${leading}:has(> ${local})`;

const surface = '[data-terp="dataview-row"], [data-terp="dataview-card"], [data-terp="resource-list-row"]';
const independent =
  'a, button, input, select, textarea, label, summary, [tabindex], [contenteditable]:not([contenteditable="false"]), [role="button"], [role="link"], [role="menu"], [data-terp="dataview-card-expanded"]';

/** Delegate blank space to the title's own anchor, preserving its router, focus and handlers. */
export function openRecordLink(event: ReactMouseEvent<HTMLElement>) {
  const { currentTarget, target } = event;
  if (event.defaultPrevented || event.button !== 0 || !(target instanceof Element)) return;
  if (target.closest(surface) !== currentTarget || currentTarget.contains(target.closest(independent))) return;

  // Finishing a drag to copy a cell's contents also sends a click.
  const selection = currentTarget.ownerDocument.getSelection();
  if (selection && !selection.isCollapsed && currentTarget.contains(selection.anchorNode)) return;

  const anchor = currentTarget.querySelector<HTMLAnchorElement>(recordAnchor);
  if (!anchor || anchor.closest(surface) !== currentTarget) return;
  if (anchor.origin !== currentTarget.ownerDocument.location.origin) return;
  event.stopPropagation();
  anchor.dispatchEvent(new MouseEvent("click", event.nativeEvent));
}
