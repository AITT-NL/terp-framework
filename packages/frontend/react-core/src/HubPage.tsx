import type { ReactNode } from "react";
import { useEffect, useRef, useState } from "react";

import { useAppearance } from "./appearance";
import { Page } from "./Page";
import type { PageProps } from "./Page";
import { useLayoutContract, verifySlotChildren } from "./layoutContract";
import { useNavLink } from "./navLink";
import { injectTerpStyles } from "./styles";
import { useUiText } from "./uiText";
import type { UiText } from "./uiText";

injectTerpStyles();

export type HubPageProps = Omit<
  PageProps,
  "isLoading" | "loadingState" | "error" | "errorState"
> & {
  /** Parent trail for nested hubs; aliases the base Page's `breadcrumbs` prop. */
  parents?: PageProps["breadcrumbs"];
};

/**
 * The landing / hub page archetype: a `Page` whose body is a responsive grid of
 * {@link HubCard} links into the sub-areas of a domain. Use it as a module index that
 * adds discovery value (each card can carry a live `stat`, making the hub a lightweight
 * dashboard) — never as a mandatory speed-bump in front of a single frequently-used list.
 *
 * It renders no inline styles: the grid and every part of a card take their geometry from
 * the injected react-core sheet, matched on the `data-terp` markers stamped below
 * (ADR 0094).
 */
export function HubPage({ children, parents, breadcrumbs, ...page }: HubPageProps) {
  // The runtime half of the slot-typed layout contract control (ADR 0079) for the hub
  // grid: with a contract active, every rendered child of the grid must be a HubCard
  // (its data-terp marker) — verified one macrotask after mount, refused fail closed.
  const contract = useLayoutContract();
  const { hubLayout = "cards" } = useAppearance();
  const gridRef = useRef<HTMLUListElement>(null);
  const [slotViolation, setSlotViolation] = useState<string | null>(null);
  useEffect(() => {
    if (contract === null) {
      return;
    }
    const timer = setTimeout(() => {
      const grid = gridRef.current;
      if (grid === null) {
        return;
      }
      setSlotViolation(verifySlotChildren(contract, "HubPage", [...grid.children]));
    }, 0);
    return () => clearTimeout(timer);
  });
  if (slotViolation !== null) {
    throw new Error(slotViolation);
  }
  return (
    <Page {...page} breadcrumbs={parents ?? breadcrumbs}>
      <ul ref={gridRef} data-terp="hubpage-grid" data-hub-layout={hubLayout === "cards" ? undefined : hubLayout}>
        {children}
      </ul>
    </Page>
  );
}

/** Wraps a card's content in the active stack's link (keeps the hub router-agnostic). */
export type RenderHubCardLink = (props: { to: string; children: ReactNode }) => ReactNode;

export interface HubCardProps {
  /** Destination path of the sub-area the card opens. */
  to: string;
  /** Card title (the sub-area's name). */
  title: UiText;
  /** Short explanation of the area. */
  description?: UiText;
  /** Optional leading icon (any rendered node — react-core takes no icon dependency). */
  icon?: ReactNode;
  /**
   * Optional live summary, which turns the hub into a lightweight dashboard rather than a
   * duplicate of the sidebar.
   *
   * A figure is a `Stat` — `stat={<Stat label={open} value={142} />}` — so a number reads on a
   * hub card as it does on every other page, in the app's locale and with its delta and its
   * sparkline (ADR 0169 §5). The card is its frame, so it has none of its own here. A short
   * line of text that is not a figure ("Needs review") is passed as it is.
   */
  stat?: ReactNode;
  /** Link renderer (default: a plain `<a href>`); pass the stack's `Link`, like `AppShell`. */
  renderLink?: RenderHubCardLink;
}

const anchorRenderLink: RenderHubCardLink = ({ to, children }) => (
  <a href={to} data-terp="hubcard-link">
    {children}
  </a>
);

/**
 * A single navigable card inside a {@link HubPage}: icon + title, a short explanation of
 * the area, and an optional live `stat`. The whole card is one link, rendered through
 * `renderLink` so the hub stays router-agnostic — defaulting to the surrounding router's
 * `Link`, and to a plain anchor only outside a Terp router.
 *
 * The description and stat rows always render, carrying a non-breaking space when the prop
 * is absent, so a card's three grid rows keep their heights and a bare card stays flush
 * with a full one in the same row. `data-empty` is what hides the placeholder — an
 * attribute rather than a second style object, because "is this row a placeholder" is a
 * fact about the element that a rule can read.
 */
export function HubCard({
  to,
  title,
  description,
  icon,
  stat,
  renderLink,
}: HubCardProps) {
  const navLink = useNavLink();
  const renderCardLink =
    renderLink ??
    (navLink === null
      ? anchorRenderLink
      : ({ to: href, children }: { to: string; children: ReactNode }) => (
          <span data-terp="hubcard-link">{navLink({ to: href, children })}</span>
        ));
  const resolve = useUiText();
  return (
    <li data-terp="hubcard">
      {renderCardLink({
        to,
        children: (
          <span data-terp="hubcard-body">
            <span data-terp="hubcard-heading">
              {icon !== undefined && <span data-terp="hubcard-icon">{icon}</span>}
              <strong data-terp="hubcard-title">{resolve(title)}</strong>
            </span>
            <span
              data-terp="hubcard-description"
              data-empty={description === undefined ? "true" : undefined}
            >
              {description === undefined ? " " : resolve(description)}
            </span>
            <span data-terp="hubcard-stat" data-empty={stat === undefined ? "true" : undefined}>
              {stat ?? " "}
            </span>
          </span>
        ),
      })}
    </li>
  );
}
