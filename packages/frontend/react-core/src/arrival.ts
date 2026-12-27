import { createContext, useContext, useEffect, useLayoutEffect, useRef } from "react";
import type { RefObject } from "react";

import { HeadlineContext } from "./layoutContract";
import { isFocusLost } from "./lostFocus";
import { useTrailMemory } from "./trailMemory";

/**
 * What the router's shell knows about the page a person is on, so that a page can say in the tab
 * where they are and take the focus when they come to it.
 */
export interface Arrival {
  /** The name of the app, in its language: what the tab says when no page is shown. */
  readonly app: string;
  readonly place: {
    /** The path of the screen that is shown, or `null` before the first one. */
    path: string | null;
    /** The heading still has to take the focus. */
    isNew: boolean;
    /** A page was shown since the shell is there. */
    hasShown: boolean;
  };
}

/** Published around the routed screens. A page elsewhere, as in the header, changes no title and takes no focus. */
export const ArrivalContext = createContext<Arrival | null>(null);

/** For the frame of each routed screen: another path is a new page, another search or hash is not. */
export function useScreenAt(path: string): void {
  const place = useContext(ArrivalContext)?.place;
  // A layout effect, so it comes before the effect of the page inside, which reads it.
  useLayoutEffect(() => {
    if (place === undefined) return;
    if (place.path !== null && place.path !== path) place.isNew = true;
    place.path = path;
  }, [place, path]);
}

/** Say *page* and the app in the tab, for as long as the caller is on the screen. */
export function useTabTitle(page: string, app: string | undefined): void {
  // Together with what is on the screen, so no moment after signing out still shows the name of a record.
  // Not on every render: an app that sets a title of its own after the page keeps it.
  useLayoutEffect(() => {
    if (app === undefined) return;
    document.title = page === app ? app : [page, app].filter(Boolean).join(" · ");
    return () => {
      document.title = app;
    };
  }, [page, app]);
}

/**
 * Whether the focus may go to the heading of the page in *main*. Not when somebody uses something:
 * a part of the page itself, a field (they may be typing in the header), an open menu or a dialog.
 */
function isFocusFree(main: Element | null, hasShown: boolean): boolean {
  const active = document.activeElement;
  // Before the first page this is somebody who only opened the app, and was sent on by it.
  if (active === null || active === document.body) return hasShown;
  // `main` can have the focus itself: a click beside the controls gives it that.
  if (active !== main && main?.contains(active)) return false;
  return active.closest('input, select, textarea, [contenteditable], dialog, [role="dialog"], [role="alertdialog"], [role="menu"]') === null;
}

function focusHeading(heading: HTMLElement): void {
  heading.tabIndex = -1;
  // A record whose name is still to come: a screen reader says it when it is there.
  if (heading.getAttribute("aria-busy") === "true") heading.setAttribute("aria-live", "polite");
  // Going back keeps the place on the page.
  heading.focus({ preventScroll: true });
}

/**
 * For the page in *article*, named *title* (`""` while its name is not known): put its name in the
 * tab, and take the focus with its heading when a person comes to it, and when what they used on it is
 * gone after *isLoading* or an error. A page inside a page does none of this. *unknown* is what a page
 * with an error is called when its name will not come.
 */
export function usePageArrival(
  article: RefObject<HTMLElement | null>,
  title: string,
  isLoading: boolean,
  unknown = "",
): void {
  const memory = useTrailMemory();
  const isNested = useContext(HeadlineContext) !== null;
  const context = useContext(ArrivalContext);
  const arrival = isNested ? null : context;
  const place = arrival?.place;
  const path = memory?.pathname;
  const known = title === "" && path !== undefined ? (memory?.recall(path) ?? "") : title;
  useTabTitle(known === "" ? unknown : known, arrival?.app);
  const focused = useRef<HTMLElement | null>(null);
  const heading = () => article.current?.querySelector<HTMLElement>('[data-terp="page-title"]') ?? null;

  useEffect(() => {
    if (place === undefined) return;
    const { isNew, hasShown } = place;
    place.isNew = false;
    place.hasShown = true;
    const target = heading();
    if (!isNew || target === null || !isFocusFree(target.closest("main"), hasShown)) return;
    focused.current = target;
    focusHeading(target);
  }, [place, path]);

  // A trail that gets longer with the data has its heading at another place in the list. That is
  // another element, and the focus was lost with the old one. After every render, as any can do it.
  useLayoutEffect(() => {
    if (focused.current === null || focused.current.isConnected) return;
    focused.current = heading();
    if (focused.current !== null && document.activeElement === document.body) focusHeading(focused.current);
  });

  // Reading the record again after a change takes the body away, with the button that was pressed in
  // it, and so does an error. Only for somebody who used the page: a first load moves nothing.
  const isUsed = useRef(false);
  useEffect(() => {
    const page = article.current;
    const use = () => { isUsed.current = true; };
    page?.addEventListener("focusin", use);
    return () => page?.removeEventListener("focusin", use);
  }, [article]);
  useLayoutEffect(() => {
    const target = heading();
    if (place === undefined || isLoading || !isUsed.current || target === null || !isFocusLost()) return;
    focused.current = target;
    focusHeading(target);
  }, [place, isLoading, unknown]);

  // A screen can swap its frame for another when its data is there. The heading that goes takes
  // the focus with it, so the next one gets it.
  useLayoutEffect(() => {
    if (place === undefined) return;
    return () => {
      if (document.activeElement === heading()) place.isNew = true;
    };
  }, [place]);
}
