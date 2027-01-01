// @vitest-environment jsdom
import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";

import { AppearanceProvider } from "./appearance";
import { FormPage } from "./FormPage";
import { Card } from "./ui/Card";
import { DetailPage } from "./DetailPage";
import { NavLinkContext } from "./navLink";
import { OverviewPage } from "./OverviewPage";
import { Page } from "./Page";
import { Stat, StatGroup } from "./Stat";
import { UiTextProvider } from "./uiText";
import { ApiError } from "./unwrap";
import { Badge } from "./ui/Badge";
import { Button } from "./ui/Button";

afterEach(cleanup);

describe("Page", () => {
  it("can take a lone title out of the layout while retaining its h1", () => {
    const view = render(<OverviewPage title="Tasks" titleVisibility="visually-hidden">Body</OverviewPage>);
    const band = () => screen.getByRole("heading", { name: "Tasks", level: 1 }).closest("header");
    expect(band()).toHaveAttribute("data-title-hidden");
    view.rerender(<OverviewPage title="Tasks">Body</OverviewPage>);
    expect(band()).not.toHaveAttribute("data-title-hidden");
  });

  it("keeps navigation and actions visible even when the title alone would be hidden", () => {
    const view = render(
      <Page title="Tasks" titleVisibility="visually-hidden" actions={<Button>Add</Button>}>Body</Page>,
    );
    expect(screen.getByRole("button").closest("header")).not.toHaveAttribute("data-title-hidden");
    view.rerender(
      <Page title="Tasks" titleVisibility="visually-hidden" breadcrumbs={[{ label: "Home", to: "/" }]}>
        Body
      </Page>,
    );
    expect(screen.getByRole("link").closest("header")).not.toHaveAttribute("data-title-hidden");
  });

  it("renders the h1 title, the actions slot, and the body", () => {
    render(
      <Page title="Tasks" actions={<Button>New</Button>}>
        <p>body</p>
      </Page>,
    );

    const title = screen.getByRole("heading", { level: 1, name: "Tasks" });
    expect(title).toBeInTheDocument();
    // The marker, not the declaration. jsdom computes no cascade, so toHaveStyle could only
    // ever see an inline style — asserting the title's font size was asserting that Page
    // styles itself from a style object, which is the thing ADR 0094 removes. What a unit
    // test can hold is the fact the sheet keys on; the type is gated by styles.test.ts for
    // existence and by the page-header baseline for what it renders as.
    expect(title).toHaveAttribute("data-terp", "page-title");
    expect(title.getAttribute("style")).toBeNull();
    expect(screen.getByRole("button", { name: "New" })).toBeInTheDocument();
    const action = screen.getByRole("button", { name: "New" });
    expect(title.compareDocumentPosition(action) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(screen.getByText("body")).toBeInTheDocument();
  });

  it("renders a parentless page as a trail of one, in the same boxes as a deeper page", () => {
    // The overview and the detail have to put the title in the SAME place, or the name moves
    // the moment you open a record. So a parentless page is a trail of one rather than a bare
    // heading: same nav, same list, same leaf, no ancestors in front of it yet.
    const root = render(<Page title="Tasks">x</Page>);
    const rootLeaf = screen.getByRole("heading", { level: 1, name: "Tasks" });
    expect(rootLeaf).toHaveAttribute("data-terp", "page-title");
    // Still exactly once: the leaf IS the heading, so there is nothing to repeat.
    expect(screen.getAllByText("Tasks")).toHaveLength(1);
    // The ancestry of the heading is the shape that must not differ between the two.
    const chain = (node: HTMLElement) => {
      const tags: string[] = [];
      for (let at = node.parentElement; at !== null; at = at.parentElement) {
        tags.push(at.tagName);
        if (at.dataset.terp === "page-heading") break;
      }
      return tags;
    };
    const rootChain = chain(rootLeaf);
    expect(rootChain).toEqual(["LI", "OL", "NAV", "DIV"]);
    root.unmount();

    const deep = render(
      <Page title="Fix the door" breadcrumbs={[{ label: "Tasks", to: "/tasks" }]}>
        x
      </Page>,
    );
    expect(chain(screen.getByRole("heading", { level: 1, name: "Fix the door" }))).toEqual(
      rootChain,
    );
    deep.unmount();
  });

  it("appends its own crumb to the supplied trail", () => {
    render(
      <Page title="Fix the door" breadcrumbs={[{ label: "Tasks", to: "/tasks" }]}>
        x
      </Page>,
    );

    expect(screen.getByRole("navigation", { name: "Breadcrumb" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Tasks" })).toHaveAttribute("href", "/tasks");
    // The leaf of the trail IS the h1 now, so the page's name appears ONCE. It used to
    // appear twice: Page built its trail as [...breadcrumbs, { label: title }] and then
    // rendered <h1>{title}</h1>, so every DetailPage printed its own name as the leaf crumb
    // and again a couple of dozen pixels below it. That duplication was the whole reason the
    // header collapsed into one band, and this is the assertion that holds it.
    const heading = screen.getByRole("heading", { level: 1, name: "Fix the door" });
    expect(heading).toHaveAttribute("aria-current", "page");
    expect(heading).toHaveAttribute("data-terp", "page-title");
    expect(screen.getAllByText("Fix the door")).toHaveLength(1);
  });

  it("renders badges and a lead line on the band, and neither when absent", () => {
    const { container, unmount } = render(
      <Page title="Fix the door" badges={<span>Open</span>} description="Reported yesterday">
        x
      </Page>,
    );

    expect(screen.getByText("Open")).toBeInTheDocument();
    expect(screen.getByText("Reported yesterday")).toBeInTheDocument();
    expect(container.querySelector('[data-terp="page-badges"]')).not.toBeNull();
    expect(container.querySelector('[data-terp="page-description"]')).not.toBeNull();
    unmount();

    // Absent is not an empty row: a band that reserved space for slots no page filled would
    // put a gap next to every title in every app that passes neither.
    const bare = render(<Page title="Fix the door">x</Page>);
    expect(bare.container.querySelector('[data-terp="page-badges"]')).toBeNull();
    expect(bare.container.querySelector('[data-terp="page-description"]')).toBeNull();
  });

  it("earns its second row only when there is meta to put on it", () => {
    // The conditional half of ADR 0135. A page with badges or a lead line already spends a
    // row on them, so the action cluster joining them costs no height; a page with neither
    // keeps the single row and the measurement the chrome is held to. Both directions are
    // asserted, because the attribute deciding the grid template is the whole mechanism.
    const { container, rerender } = render(
      <Page title="Tasks" actions={<Button>New</Button>}>
        <p>body</p>
      </Page>,
    );
    const bare = container.querySelector('[data-terp="page-header"]');
    expect(bare?.hasAttribute("data-has-meta"), "nothing to show, so no second row").toBe(false);
    expect(container.querySelector('[data-terp="page-meta"]'), "no empty group").toBeNull();

    rerender(
      <Page title="Tasks" description="A sentence." actions={<Button>New</Button>}>
        <p>body</p>
      </Page>,
    );
    const withMeta = container.querySelector('[data-terp="page-header"]');
    // "description" rather than a bare flag: a lead line earns the row only where it is shown,
    // above the second cutover, and the sheet can only honour that if it can tell this band
    // from one carrying a badge.
    expect(withMeta?.getAttribute("data-has-meta"), "a lead line earns the row").toBe(
      "description",
    );
    expect(container.querySelector('[data-terp="page-meta"]')).not.toBeNull();

    // A badge is visible at every width, so it names the kind even beside a lead line.
    rerender(
      <Page
        title="Tasks"
        badges={<Badge>Draft</Badge>}
        description="A sentence."
        actions={<Button>New</Button>}
      >
        <p>body</p>
      </Page>,
    );
    expect(
      container.querySelector('[data-terp="page-header"]')?.getAttribute("data-has-meta"),
      "a badge earns the row at every width",
    ).toBe("badges");
  });

  it("groups the action cluster even when the page passes loose nodes", () => {
    // A page that passed a fragment used to put each button in the band as its own item,
    // which the grid would scatter across cells it has no areas for. The wrapper is Page's,
    // not PageActions', so it holds whether or not the page reached for that component.
    const { container } = render(
      <Page
        title="Tasks"
        actions={
          <>
            <Button>Discard</Button>
            <Button>Publish</Button>
          </>
        }
      >
        <p>body</p>
      </Page>,
    );
    const header = container.querySelector('[data-terp="page-header"]');
    const cluster = container.querySelector('[data-terp="page-actions"]');
    expect(cluster, "the cluster is always a group").not.toBeNull();
    expect(cluster?.parentElement).toBe(header);
    expect(cluster?.querySelectorAll("button")).toHaveLength(2);
    // And the buttons are NOT direct children of the band, which is the failure this prevents.
    expect(header?.querySelectorAll(':scope > button')).toHaveLength(0);
  });

  it("renders no cluster box at all when the page passes no actions", () => {
    const { container } = render(
      <Page title="Tasks">
        <p>body</p>
      </Page>,
    );
    expect(container.querySelector('[data-terp="page-actions"]')).toBeNull();
  });

  it("takes several badges as one row, not one row each", () => {
    const { container } = render(
      <Page title="Fix the door" badges={[<span key="a">Open</span>, <span key="b">Urgent</span>]}>
        x
      </Page>,
    );

    expect(container.querySelectorAll('[data-terp="page-badges"]')).toHaveLength(1);
    expect(screen.getByText("Open")).toBeInTheDocument();
    expect(screen.getByText("Urgent")).toBeInTheDocument();
  });

  it("replaces the body with the loading state while keeping the header", () => {
    render(
      <Page title="Tasks" isLoading>
        <p>body</p>
      </Page>,
    );

    expect(screen.getByRole("heading", { level: 1, name: "Tasks" })).toBeInTheDocument();
    expect(screen.getByText("Loading...")).toBeInTheDocument();
    expect(screen.queryByText("body")).not.toBeInTheDocument();
  });

  it("surfaces an error instead of the body, winning over isLoading", () => {
    render(
      <Page title="Tasks" isLoading error="Not found">
        <p>body</p>
      </Page>,
    );

    const alert = screen.getByRole("alert");
    expect(alert).toHaveTextContent("Something went wrong.");
    expect(alert).toHaveTextContent("Not found");
    expect(screen.queryByText("Loading...")).not.toBeInTheDocument();
    expect(screen.queryByText("body")).not.toBeInTheDocument();
  });

  it("maps a caught ApiError's stable code to the registered copy", () => {
    render(
      <Page
        title="Tasks"
        error={new ApiError("row was updated concurrently", { code: "stale_data", status: 409 })}
      >
        <p>body</p>
      </Page>,
    );

    expect(screen.getByRole("alert")).toHaveTextContent(
      "This item was changed by someone else. Refresh and try again.",
    );
    expect(screen.queryByText("row was updated concurrently")).not.toBeInTheDocument();
  });

  it("renders the custom loading and error slots when supplied", () => {
    const { rerender } = render(
      <Page title="Tasks" isLoading loadingState={<p>spinner</p>}>
        body
      </Page>,
    );
    expect(screen.getByText("spinner")).toBeInTheDocument();

    rerender(
      <Page title="Tasks" error="boom" errorState={<p>custom error</p>}>
        body
      </Page>,
    );
    expect(screen.getByText("custom error")).toBeInTheDocument();
    expect(screen.queryByText("boom")).not.toBeInTheDocument();
  });
});

describe("Page sequence", () => {
  const MIDDLE = {
    label: "Orders",
    previous: { label: "Order 1016", to: "/orders/1016" },
    next: { label: "Order 1018", to: "/orders/1018" },
    position: { current: 17, total: 48 },
  };

  it("renders no bar when the page is not part of a sequence", () => {
    const { container } = render(<Page title="Tasks">body</Page>);
    expect(container.querySelector('[data-terp="page-sequence"]')).toBeNull();
    expect(screen.getAllByRole("navigation")).toHaveLength(1);
  });

  it("names the series and says which way each link goes", () => {
    render(
      <Page title="Order 1017" sequence={MIDDLE}>
        body
      </Page>,
    );
    // Its own landmark, named for the series, beside the page's breadcrumb landmark — two
    // navigations a screen reader can tell apart by name.
    expect(screen.getByRole("navigation", { name: "Orders" })).toHaveAttribute(
      "data-terp",
      "page-sequence",
    );
    // The visible label is the neighbour's name; the accessible name says the direction and
    // still contains that name, so a voice user can say what they see.
    const previous = screen.getByRole("link", { name: "Previous: Order 1016" });
    expect(previous).toHaveAttribute("href", "/orders/1016");
    expect(previous).toHaveAttribute("rel", "prev");
    expect(previous).toHaveTextContent("Order 1016");
    const next = screen.getByRole("link", { name: "Next: Order 1018" });
    expect(next).toHaveAttribute("href", "/orders/1018");
    expect(next).toHaveAttribute("rel", "next");
    expect(screen.getByText("17 of 48")).toHaveAttribute("data-terp", "page-sequence-position");
  });

  it("renders the bar after the article, never inside it", () => {
    // Inside, the layout contract's slot check would read it as a body child (see the
    // governed-page case in layoutContract.test.tsx).
    const { container } = render(
      <Page title="Order 1017" sequence={MIDDLE}>
        body
      </Page>,
    );
    const bar = container.querySelector('[data-terp="page-sequence"]')!;
    expect(bar.closest('[data-terp="page"]')).toBeNull();
    expect(bar.previousElementSibling).toHaveAttribute("data-terp", "page");
  });

  it("keeps an absent neighbour's cell, so the others never move", () => {
    const { container } = render(
      <Page title="Order 1001" sequence={{ label: "Orders", next: MIDDLE.next }}>
        body
      </Page>,
    );
    const bar = container.querySelector('[data-terp="page-sequence"]')!;
    expect([...bar.children].map((cell) => cell.getAttribute("data-terp"))).toEqual([
      "page-sequence-previous",
      "page-sequence-position",
      "page-sequence-next",
    ]);
    expect(bar.querySelector('[data-terp="page-sequence-previous"]')).toBeEmptyDOMElement();
    // No position given is no position shown — an unknown total is never guessed at.
    expect(bar.querySelector('[data-terp="page-sequence-position"]')).toBeEmptyDOMElement();
    expect(screen.getAllByRole("link")).toHaveLength(1);
  });

  it("steps through the ambient router, with the direction on the anchor", () => {
    const renderer = ({
      to,
      children,
      attributes,
    }: {
      to: string;
      children: React.ReactNode;
      attributes?: Record<string, unknown>;
    }) => (
      <a href={`#routed${to}`} data-testid="routed" {...attributes}>
        {children}
      </a>
    );
    render(
      <NavLinkContext.Provider value={renderer}>
        <Page title="Order 1017" sequence={{ label: "Orders", next: MIDDLE.next }}>
          body
        </Page>
      </NavLinkContext.Provider>,
    );
    const anchor = screen.getByRole("link", { name: "Next: Order 1018" });
    expect(anchor).toHaveAttribute("href", "#routed/orders/1018");
    expect(anchor).toHaveAttribute("rel", "next");
    // The marker is on the cell the bar owns, not on the router's anchor: a renderer that
    // forwards no attributes must not leave the bar unstyled.
    expect(anchor.parentElement).toHaveAttribute("data-terp", "page-sequence-next");
  });

  it("stays while the body loads or fails, like the band", () => {
    const { container, rerender } = render(
      <Page title="Order 1017" sequence={MIDDLE} isLoading>
        body
      </Page>,
    );
    expect(container.querySelector('[data-terp="page-sequence"]')).not.toBeNull();
    rerender(
      <Page title="Order 1017" sequence={MIDDLE} error="gone">
        body
      </Page>,
    );
    expect(screen.getByRole("link", { name: "Next: Order 1018" })).toBeInTheDocument();
  });

  it("words the position and the directions through the strings seam", () => {
    render(
      <UiTextProvider
        strings={{
          pageSequencePrevious: "Vorige: {label}",
          pageSequenceNext: "Volgende: {label}",
          pageSequencePosition: "{current} van {total}",
        }}
      >
        <Page title="Order 1017" sequence={MIDDLE}>
          body
        </Page>
      </UiTextProvider>,
    );
    expect(screen.getByRole("link", { name: "Vorige: Order 1016" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Volgende: Order 1018" })).toBeInTheDocument();
    expect(screen.getByText("17 van 48")).toBeInTheDocument();
  });
});

describe("OverviewPage", () => {
  it("puts its title where a detail page puts its own: the trail's leaf", () => {
    render(<OverviewPage title="Tasks">list</OverviewPage>);

    const leaf = screen.getByRole("heading", { level: 1, name: "Tasks" });
    expect(leaf).toHaveAttribute("data-terp", "page-title");
    expect(leaf).toHaveAttribute("aria-current", "page");
    // A trail of one has no ancestors to link to, which is the whole difference between an
    // overview and the detail beneath it.
    expect(screen.queryByRole("link")).not.toBeInTheDocument();
    expect(screen.getAllByText("Tasks")).toHaveLength(1);
    expect(screen.getByText("list")).toBeInTheDocument();
  });
});

describe("DetailPage", () => {
  it("always breadcrumbs back to its parents, ending on the record's crumb", () => {
    render(
      <DetailPage
        title="Fix the door"
        parents={[{ label: "Tasks", to: "/tasks" }]}
        renderLink={(item) => <a href={item.to}>{item.label}</a>}
      >
        detail
      </DetailPage>,
    );

    expect(screen.getByRole("navigation", { name: "Breadcrumb" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Tasks" })).toHaveAttribute("href", "/tasks");
    const leaf = screen.getByRole("heading", { level: 1, name: "Fix the door" });
    expect(screen.getAllByText("Fix the door")).toHaveLength(1);
    expect(leaf).toHaveAttribute(
      "aria-current",
      "page",
    );
    expect(screen.getByText("detail")).toBeInTheDocument();
  });
});

describe("Page's summary band", () => {
  it("renders the page's figures in a second header, directly after the title band", () => {
    // A <header> because the body slot check drops headers by tag: the band is the frame's,
    // and judging it as body would fail every governed page that has one.
    const { container } = render(
      <Page
        title="Orders"
        summary={
          <StatGroup>
            <Stat label="Open" value={12} />
          </StatGroup>
        }
      >
        <p>body</p>
      </Page>,
    );
    const article = container.querySelector('[data-terp="page"]')!;
    const [band, summary, body] = [...article.children];
    expect(band).toHaveAttribute("data-terp", "page-header");
    expect(summary!.tagName).toBe("HEADER");
    expect(summary).toHaveAttribute("data-terp", "page-summary");
    expect(summary!.querySelector('[data-terp="stat-group"]')).not.toBeNull();
    expect(body!.textContent).toBe("body");
  });

  it("renders no band for a summary that renders nothing", () => {
    // `summary={figures && <StatGroup/>}` hands the frame false before the figures arrive.
    // Mutation: test `summary !== undefined` alone, and an empty padded band appears.
    for (const summary of [undefined, null, false, ""] as const) {
      const { container, unmount } = render(
        <Page title="Orders" summary={summary}>
          <p>body</p>
        </Page>,
      );
      expect(container.querySelector('[data-terp="page-summary"]')).toBeNull();
      unmount();
    }
  });

  it("follows the body: no band while the page loads or shows its error", () => {
    // The figures are data. The title band stays for orientation; the summary does not
    // claim a place for figures that are not there.
    const figures = <Stat label="Open" value={12} />;
    for (const state of [{ isLoading: true }, { error: new Error("gone") }]) {
      const { container, unmount } = render(
        <Page title="Orders" summary={figures} {...state}>
          <p>body</p>
        </Page>,
      );
      expect(container.querySelector('[data-terp="page-header"]')).not.toBeNull();
      expect(container.querySelector('[data-terp="page-summary"]')).toBeNull();
      unmount();
    }
  });
});

describe("page-specific appearance", () => {
  it("only identifies the selected page archetype", () => {
    const parent = [{ label: "Items", to: "/items" }];
    render(
      <AppearanceProvider appearance={{ formLayout: "numbered", detailLayout: "sidebar" }}>
        <FormPage title="Create" parents={parent}>Form</FormPage>
        <DetailPage title="Details" parents={parent}>Record</DetailPage>
        <Page title="Other">Plain</Page>
      </AppearanceProvider>,
    );
    const [form, record, other] = screen.getAllByRole("article");
    expect(form).toHaveAttribute("data-form-layout", "numbered");
    expect(form).not.toHaveAttribute("data-detail-layout");
    expect(record).toHaveAttribute("data-detail-layout", "sidebar");
    expect(record).not.toHaveAttribute("data-form-layout");
    expect(other).not.toHaveAttribute("data-form-layout");
    expect(other).not.toHaveAttribute("data-detail-layout");
  });

  it("places activity beside the first two panels and preserves names without visible icon text", () => {
    const panels = (history: boolean) => (
      <AppearanceProvider appearance={{ detailLayout: "sidebar" }}>
        <DetailPage title="Item" parents={[]} columns="1:2">
          <Card title="First" titleIcon="tag" />
          <Card title="Second" />
          {history && <Card title="History" />}
        </DetailPage>
      </AppearanceProvider>
    );
    const view = render(panels(true));
    const first = screen.getByRole("heading", { name: "First" });
    expect(first.querySelector('[data-terp="icon"]')).toHaveAttribute("aria-hidden", "true");
    expect(first.closest('[data-terp="stack"]')).not.toBeNull();
    expect(screen.getByText("History").closest('[data-terp="stack"]')).toBeNull();
    expect(view.container.querySelector('[data-terp="grid"]')!.children).toHaveLength(2);
    view.rerender(panels(false));
    expect(view.container.querySelector('[data-terp="stack"]')).toBeNull();
    expect(view.container.querySelector('[data-terp="grid"]')!.children).toHaveLength(2);
  });

  it("leaves a mixed body exposed to the slot check even with a column choice", () => {
    render(<DetailPage title="Item" parents={[]} columns="1:1"><Card title="Facts" /><aside>Other</aside></DetailPage>);
    expect(screen.getByText("Other").parentElement).toBe(screen.getByRole("article"));
    expect(screen.getByRole("article")).not.toHaveAttribute("data-detail-layout");
  });
});
