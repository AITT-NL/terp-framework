import type { ReactNode } from "react";
import { Fragment, useContext, useEffect, useMemo, useRef, useState } from "react";

import { Breadcrumbs } from "./Breadcrumbs";
import type { BreadcrumbItem, RenderBreadcrumbLink } from "./Breadcrumbs";
import { ErrorState } from "./ErrorState";
import {
  HeadlineContext,
  LayoutSlotContext,
  headlineViolationMessage,
  useLayoutContract,
  verifyPageSummary,
  verifySlotChildren,
} from "./layoutContract";
import type { HeadlineRegistry } from "./layoutContract";
import { LoadingState } from "./LoadingState";
import { usePageMarker } from "./pageMarker";
import { PageSequenceBar } from "./PageSequence";
import type { PageSequence } from "./PageSequence";
import { resolveUiTextNode, useUiText } from "./uiText";
import type { UiText, UiTextNode } from "./uiText";

export interface PageProps {
  /**
   * The page heading (rendered as the single `h1`). `null` while it is not known yet — a
   * detail page's record still loading: the heading then keeps the name it had at this path,
   * or a placeholder on a first visit (ADR 0173). Pass `record?.name ?? null`, never the
   * parent's name as a stand-in, which is a wrong heading for as long as it shows.
   */
  title: UiText | null;
  /**
   * Keep a lone page heading available to assistive technology without taking
   * space above the body. Parents, actions, metadata or a summary always keep
   * the visible band so a link or control can never be hidden by this option.
   */
  titleVisibility?: "visible" | "visually-hidden";
  /** Ancestor breadcrumb trail, outermost first; the current page's crumb is appended automatically. */
  breadcrumbs?: readonly BreadcrumbItem[];
  /** Link renderer for ancestor crumbs; defaults to the surrounding router's `Link` (see {@link Breadcrumbs}). */
  renderLink?: RenderBreadcrumbLink;
  /** Optional page-level actions, rendered at the band's right edge (e.g. a primary `Button`). */
  actions?: ReactNode;
  /**
   * Status pill(s) for the page's subject, shown next to the title — an entity's state, a
   * visibility marker. Pass a `Badge` (or several) so the tone is the caller's choice; a
   * bare string is not accepted, because "which tone" is a decision this frame cannot make.
   *
   * Keep it to a handful of short labels. This is a badge row on a bounded band, not a place
   * for prose — that is what `description` is, and neither is a place for a paragraph.
   */
  badges?: ReactNode | readonly ReactNode[];
  /**
   * One short line about the page, shown after the badges and truncated to a single line.
   *
   * It is chrome, not content: the band has a height, so a lead line that would wrap is
   * clipped rather than allowed to set it. An explanation that does not fit is describing the
   * body and belongs in the body.
   *
   * `UiTextNode`, like `EmptyState`'s own description, rather than a bare `ReactNode`: this is
   * user-facing prose, so it goes through the localization seam. Typed as `ReactNode` it took
   * a plain string that never reached the resolver, which is the failure that does not
   * announce itself — every other string on the band translates and the lead line stays in the
   * source language.
   */
  description?: UiTextNode;
  /**
   * The page's own figures, in a band under the title band (ADR 0169 §4): a `StatGroup` of
   * what the page is about, a headline `Stat`, a status `Badge`, a line of `Text`.
   *
   * Full-bleed inside a shell, on the summary fill (`--color-bg-summary`, the brand's soft tint
   * unless the theme says otherwise), so the figures are the first thing on the page after its
   * name. One per page because it is a slot. Under a layout contract it admits exactly those
   * four components, on every page including the plain `Page`, and the page carries at most
   * one headline figure anywhere in it.
   *
   * It is data, so it follows the body: it is not rendered while the page loads or shows its
   * error, where the band and the trail stay.
   */
  summary?: ReactNode;
  /**
   * Cap the whole frame — header included — at a readable measure (default `"full"`).
   *
   * `"narrow"` is the single-column-of-controls shape: a create/edit form, a settings screen.
   * The header is capped WITH the body here, unlike the shell's own content measure, and that
   * asymmetry is the point rather than an inconsistency. A wide page with a narrow column wants
   * its title and actions spanning the full track, because the band is what tells you the page
   * is wider than its text. A form does not: a Save button floating a screen-width away from
   * the field it saves is worse than one sitting over it.
   *
   * `data-measure` is the same attribute name `Text` uses for the same concept, keyed per
   * marker, so there is one vocabulary for "measure" rather than two.
   *
   * `FormPage` and `SettingsPage` default it on; every other archetype leaves it `"full"`,
   * which stamps nothing.
   */
  measure?: "full" | "narrow";
  /** Show the loading state instead of the body (the header stays for orientation). */
  isLoading?: boolean;
  /** Loading slot; defaults to the standard {@link LoadingState} spinner block. */
  loadingState?: ReactNode;
  /**
   * The failure to surface instead of the body (e.g. the record 404'd or access was revoked).
   * Accepts the caught error itself (`ApiError`, `Error`, raw envelope) or a plain message;
   * pass `useResource`'s `cause ?? error` so the stable `code` reaches the code→copy map.
   * Takes precedence over `isLoading`, so a failed query never gets stuck on a spinner.
   */
  error?: unknown;
  /** Error slot; defaults to {@link ErrorState} rendering `error` through the error-code map. */
  errorState?: ReactNode;
  /**
   * The ordered series this page is one item of — its previous and next neighbours and its
   * place among them — rendered as a bar that stays at the bottom of the viewport.
   *
   * For a page that is worked through one after another: the records a search returned, the
   * columns of a table, the steps of a procedure. Inside a shell the bar sits at the bottom of
   * the content column on a short page and pins to the bottom of the viewport on a long one,
   * so "next" is at the same place on every page of the series.
   */
  sequence?: PageSequence;
  /** The page body. */
  children: ReactNode;
}

/**
 * The base content-page frame: every routed view is constructed the same way — one band
 * carrying the page's identity and its actions, then the body.
 *
 * **The band is one row, the row is the title, and the title is the trail's leaf.** Every
 * page renders a trail: its ancestors link up through the layers and its leaf is the view's
 * single `h1` (see `Breadcrumbs`' `currentAs`). An overview with no parents is a trail of
 * one, which is deliberately the same node in the same boxes as a detail's leaf — so
 * opening a record slides the name right behind its new parents instead of moving it between
 * two different layouts.
 *
 * The page's name therefore appears exactly ONCE, which is the defect this shape fixed: the
 * frame used to append `title` to the trail *and* render it as an `h1`, so every `DetailPage`
 * printed its own name twice, a couple of dozen pixels apart.
 *
 * `actions` sit at the right end of the title's line when the whole trail fits beside them, and
 * drop to a line of their own when it does not, wrapping their own buttons there; `badges` and
 * `description` take a line under both. Every line is a control tall with one inset above,
 * between and below them, so a one-line band is the app header's own height. Inside a shell
 * the band bleeds to the content column's edge with a bottom border, so the two read as one
 * piece of chrome; standalone — the workbench, the unit tests — it is the same band without the
 * bleed. A `measure="narrow"`
 * frame (`FormPage`, `SettingsPage`) keeps the row and drops the chrome, because a form is
 * capped with its header (ADR 0098 §3).
 *
 * `OverviewPage` and `DetailPage` specialise it for the standard overview -> detail
 * layering; a bespoke screen composes `Page` directly.
 *
 * The frame also owns the async body states: `error` (which wins, so a failed
 * query never hides behind a spinner) then `isLoading` replace the body while the
 * header stays put, so the user keeps their place in the layers.
 *
 * A page that is one item of a series takes `sequence`, and the frame renders its neighbours
 * as a bar after the article that stays at the bottom of the viewport (see `PageSequenceBar`,
 * ADR 0168) — the band says where the page is, the bar what comes before and after it.
 *
 * It renders no inline styles: the frame's geometry and the title's type come from the
 * injected react-core sheet, matched on the `data-terp` markers stamped below (ADR 0094).
 */
export function Page({
  title,
  titleVisibility,
  breadcrumbs,
  renderLink,
  actions,
  badges,
  description,
  summary,
  measure = "full",
  isLoading,
  loadingState,
  error,
  errorState,
  sequence,
  children,
}: PageProps) {
  const resolve = useUiText();
  // Mark the routed view as archetype-framed (the runtime half of the page-archetype control).
  usePageMarker()?.();
  // The runtime half of the slot-typed layout contract control (ADR 0079): when the app
  // opted into a contract and the enclosing archetype declared a governed body slot
  // (OverviewPage / DetailPage), the rendered body's DOM children must each carry an
  // allowed component's data-terp marker — verified one macrotask after mount (like the
  // page-archetype check) and refused fail closed with the lint rule's directive message.
  // The frame's own two rules (ADR 0169 §4) are checked on every page under a contract, the
  // plain Page included: the summary band holds figures, checked here with the body; and one
  // figure at most is the headline, counted as figures register below.
  const contract = useLayoutContract();
  const slotOwner = useContext(LayoutSlotContext);
  const articleRef = useRef<HTMLElement>(null);
  const [slotViolation, setSlotViolation] = useState<string | null>(null);
  const showsBody = (error === null || error === undefined) && !isLoading;
  useEffect(() => {
    if (contract === null || !showsBody) {
      return;
    }
    const timer = setTimeout(() => {
      const article = articleRef.current;
      if (article === null) {
        return;
      }
      const body = [...article.children].filter((child) => child.tagName !== "HEADER");
      setSlotViolation(
        (slotOwner === null ? null : verifySlotChildren(contract, slotOwner, body)) ??
          verifyPageSummary(contract, article),
      );
    }, 0);
    return () => clearTimeout(timer);
  });
  if (slotViolation !== null) {
    throw new Error(slotViolation);
  }
  // Every figure marked headline under this page registers here when it mounts, so one that
  // renders after its own data arrives is counted then; a nested page keeps a registry of its
  // own. One registry for the page's life, so a figure's effect is not re-run by the page's.
  const [headlines, setHeadlines] = useState(0);
  const headlineRegistry = useMemo<HeadlineRegistry>(() => {
    const registered = new Set<symbol>();
    return {
      register() {
        const id = Symbol("headline");
        registered.add(id);
        setHeadlines(registered.size);
        return () => {
          registered.delete(id);
          setHeadlines(registered.size);
        };
      },
    };
  }, []);
  if (contract !== null && headlines > 1) {
    throw new Error(headlineViolationMessage(contract, `${headlines} figures marked headline`));
  }
  // ALWAYS a trail, even of one, and that is the point rather than a simplification.
  // An overview's title has to be the same node in the same boxes as a detail's, or the name
  // moves the moment you open a record: one path rendered a bare h1 and the other rendered
  // the h1 inside nav > ol > li, so the text sat at two slightly different places and the
  // transition showed it. A trail of one is the overview's title; append an ancestor and the
  // same leaf slides right behind its parents, which is the only motion there should be.
  const trail: BreadcrumbItem[] = [...(breadcrumbs ?? []), { label: title }];
  // Normalised rather than branched at the site, so one badge and several take the same path
  // and the row exists or does not exist for one reason.
  //
  // Filtered on RENDERABILITY, not on undefined, and the difference is the whole bug it fixes:
  // the idiomatic call is `badges={isPublished && <Badge/>}`, which hands this `false` when the
  // condition fails. Testing `!== undefined` let `[false]` through, so the row existed, was
  // empty, and put a gap beside the title — the exact "absent is not an empty row"
  // invariant the band promises. `false`, `null`, `undefined` and `""` all mean absent here.
  const badgeList: readonly ReactNode[] = ([] as ReactNode[])
    .concat(badges ?? [])
    .filter((badge) => badge !== false && badge !== null && badge !== undefined && badge !== "");
  // Same test for the lead line, for the same reason: `description={error && error.message}`.
  const hasActions = actions !== undefined && actions !== null && actions !== false;
  const hasDescription =
    description !== undefined &&
    description !== null &&
    description !== false &&
    description !== "";
  // The band's meta line exists when there is meta to put on it. A page with none, and a cluster
  // that fits beside its trail, keeps the single line, and with it the measurement the chrome is
  // held to: the band matches the app header above it.
  const hasMeta = badgeList.length > 0 || hasDescription;
  // WHICH meta, because the two are visible at different widths and the line must follow what
  // is visible: badges show everywhere, a lead line only above the second cutover. A band whose
  // only meta is a lead line therefore has an empty meta line below that width unless the
  // sheet can tell it apart, and it could not while this said "true" for both.
  // Hoisted, the density/collapsed idiom: the default stamps nothing, so the expression has a
  // branch rather than a boolean React would render as the string "false".
  const metaAttribute =
    badgeList.length > 0 ? "badges" : hasDescription ? "description" : undefined;
  const body =
    error !== null && error !== undefined ? (
      (errorState ?? <ErrorState error={error} />)
    ) : isLoading ? (
      (loadingState ?? <LoadingState />)
    ) : (
      children
    );
  // Hoisted, the density/collapsed idiom: the default stamps nothing, so the expression has a
  // branch, and a conditional written at the attribute is the form the marker scanner reads
  // every string literal out of.
  const measureAttribute = measure === "narrow" ? "narrow" : undefined;
  // A workspace fills the height the shell leaves it (ADR 0179). Read from the slot owner the
  // archetype already provides, so there is no prop for any other page to set.
  const fillAttribute = slotOwner === "WorkspacePage" ? "workspace" : undefined;
  // The same renderability test as the band's meta: `summary={figures && <StatGroup/>}` hands
  // this `false` before the figures arrive, and an empty band would still take its padding.
  const hasSummary =
    showsBody && summary !== undefined && summary !== null && summary !== false && summary !== "";
  const hideTitle =
    titleVisibility === "visually-hidden" && trail.length === 1 && !hasActions && !hasMeta && !hasSummary;
  return (
    <HeadlineContext.Provider value={headlineRegistry}>
      <article
        ref={articleRef}
        data-terp="page"
        data-measure={measureAttribute}
        data-fill={fillAttribute}
      >
        {/* A <header> ELEMENT, and it has to stay one. The slot check above drops the header
            from the body set by tagName, so re-rendering this as a marked <div> would put it
            back in and fail every governed OverviewPage / DetailPage closed. The marker is
            additive; the tag is load-bearing. For the same reason the body below takes no
            wrapper of its own — not even a display: contents one, since article.children is a
            DOM traversal and would see it. */}
        <header
          data-terp="page-header"
          data-title-hidden={hideTitle || undefined}
          data-has-meta={metaAttribute}
          data-record-context={(slotOwner === "DetailPage" && hasDescription) || undefined}
        >
          <div data-terp="page-heading">
            {/* The trail carries the h1 as its leaf. No wrapper of its own any more: the crumb
                row it used to sit in existed to hold a 2rem floor above the title row, and
                there is no title row to be above. */}
            <Breadcrumbs items={trail} renderLink={renderLink} currentAs="h1" />
            {/* Badges and the lead line travel together as one item: a group with a full-line
                basis, so they take a line of their own under the trail and the cluster rather
                than competing with either. Rendered only when there is something in it, because
                the empty box would still take a line. */}
            {hasMeta && (
              <div data-terp="page-meta">
                {badgeList.length > 0 && (
                  <div data-terp="page-badges">
                    {badgeList.map((badge, index) => (
                      <Fragment key={index}>{badge}</Fragment>
                    ))}
                  </div>
                )}
                {hasDescription && (
                  <p data-terp="page-description">{resolveUiTextNode(description, resolve)}</p>
                )}
              </div>
            )}
          </div>
          {/* Always a group, never the caller's nodes loose in the band. A page that passed a
              fragment of buttons used to put each one in the band as its own item, each wrapping
              on its own. One wrapper means the cluster is one item -- beside the trail or on its
              own line, wrapping its buttons inside itself -- whether or not the page reached
              for PageActions (which also collapses to icons and a menu as room runs out). */}
          {hasActions && <div data-terp="page-actions">{actions}</div>}
        </header>
        {/* The summary band: a second <header>, so the body slot check above drops it by tag
            as it drops the band, and the frame check reads its children against the summary's
            own table instead. Introductory content for the page is what a header is; inside an
            article it is no landmark, so it adds nothing to a screen reader's landmark list. */}
        {hasSummary && (
          <header data-terp="page-summary">
            <LayoutSlotContext.Provider value={null}>{summary}</LayoutSlotContext.Provider>
          </header>
        )}
        {/* Reset the slot for the body's own subtree, so nested content is never judged
            by an ancestor archetype's slot. */}
        <LayoutSlotContext.Provider value={null}>{body}</LayoutSlotContext.Provider>
      </article>
      {/* After the article rather than inside it, so the slot check above never reads it as
          body (see PageSequenceBar). Rendered while the body loads or fails too: the series is
          the page's place, like the band, and stepping past a record that failed to load is
          exactly when a reader wants it. */}
      {sequence !== undefined && <PageSequenceBar sequence={sequence} />}
    </HeadlineContext.Provider>
  );
}
