import { createContext, useContext } from "react";

/**
 * The runtime half of the "every routed view is a page archetype" control. The router's route
 * wrapper provides a marker callback; {@link Page} (which `OverviewPage` / `DetailPage` /
 * `HubPage` all compose) invokes it during render. In development the wrapper checks the mark after
 * mount and refuses a routed view that skipped the archetypes — so every screen keeps the frame
 * (breadcrumbs, one `h1`, the loading/error slots). A production build shows such a view as it is.
 */
export const PageMarkerContext = createContext<(() => void) | null>(null);

/** The marker callback for the current routed view, or null outside a routed view. */
export function usePageMarker(): (() => void) | null {
  return useContext(PageMarkerContext);
}
