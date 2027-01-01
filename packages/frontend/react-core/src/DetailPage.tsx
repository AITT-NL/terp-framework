import type { LookOverview } from "@terpjs/contract/looks";
import { Children, isValidElement, type ReactNode } from "react";
import { useAppearance } from "./appearance";
import { Grid, Stack } from "./layout";
import { Card } from "./ui/Card";
import { Page } from "./Page";
import type { PageProps } from "./Page";
import type { BreadcrumbItem } from "./Breadcrumbs";
import { LayoutSlotContext } from "./layoutContract";

export interface DetailPageProps extends Omit<PageProps, "breadcrumbs"> {
  /**
   * The overview (and any intermediate layers) this record lives under, outermost first.
   * Every ancestor crumb must link back up, so `to` is required — a detail page is never
   * orphaned from its overview.
   */
  /** Arrange two or three direct Cards. Custom compositions keep their own layout. */
  columns?: LookOverview["detail"];
  parents: readonly (BreadcrumbItem & { to: string })[];
}

/**
 * The detail (level-3) page archetype: one record's screen, reached from an overview. It is a
 * `Page` whose breadcrumb trail is the ancestor layers plus the record itself (`title`), so
 * users can always navigate back up — the shell -> overview -> detail layering by construction.
 * With a layout contract active (ADR 0079), the body slot accepts only the contract's record
 * components (e.g. `DetailList` / `Stack` / `Tabs` / `Card`) — refused fail closed otherwise.
 */
export function DetailPage({ parents, columns, children, ...page }: DetailPageProps) {
  const { detailLayout } = useAppearance();
  const alongside = detailLayout === "sidebar" || detailLayout === "article";
  return (
    <LayoutSlotContext.Provider value="DetailPage">
      <Page breadcrumbs={parents} {...page}>
        {columns ? arrangeCards(children, columns, alongside) : children}
      </Page>
    </LayoutSlotContext.Provider>
  );
}

// Keep arbitrary children visible to the layout contract. The only elements
// we group are actual Cards, in their original reading and keyboard order.
function arrangeCards(children: ReactNode, columns: NonNullable<DetailPageProps["columns"]>, alongside: boolean) {
  const cards = Children.toArray(children);
  if (cards.length < 2 || cards.length > 3 || !cards.every(child => isValidElement(child) && child.type === Card)) {
    return children;
  }
  const [first, second, third] = cards;
  const pair = <Stack gap={4}>{first}{second}</Stack>;
  if (columns === "stack") return <>{pair}{third}</>;
  return third && alongside
    ? <Grid template={columns}>{pair}{third}</Grid>
    : <><Grid template={columns}>{first}{second}</Grid>{third}</>;
}
