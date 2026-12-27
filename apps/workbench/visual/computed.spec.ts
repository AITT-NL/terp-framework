import { expect, test } from "@playwright/test";

import { THEMES } from "../src/themes";
import { directionSheet, REFERENCE_DIRECTIONS } from "./reference-directions";

// Declarations whose COMPUTED value is the contract — what neither a screenshot, a static tree
// nor a keystroke can see.
//
// The screenshot lane runs with `animations: "disabled"`, so every duration and easing in the
// sheet is invisible to it by construction: a transition that is 150ms, 400ms or gone
// entirely produces identical baselines. axe reads a static tree and says nothing about
// computed style. And the keyboard lane is deliberately scoped to where a keystroke sends
// focus, which this is not.
//
// The gap that argument describes is not hypothetical, and it is why this file exists rather
// than one more structural assertion in `styles.test.ts`. Wiring the published motion scale
// into the sheet replaced 29 literal `150ms ease` / `100ms ease` pairs with `var()` reads, and
// a `var()` in a shorthand fails in a particular way: if the substitution is invalid, the
// whole declaration becomes invalid at computed-value time and falls back to the INITIAL
// value — `transition: all 0s ease 0s`. Every element still paints identically at rest, every
// baseline still passes, axe still finds nothing, and every transition in the package is
// silently dead. A structural test proving the sheet *names* a token cannot tell the
// difference; only reading the value the browser resolved can.
//
// Same shape as the rule the sheet already relies on and states about itself: a rule can be
// right, wrong or absent and the baselines only see it if some rendered context depends on it.
// A duration has no such context at all while animations are disabled.
//
// Deliberately small, on the keyboard lane's terms: this holds cases where the resolved value
// is the contract and nothing else. Appearance belongs in a baseline; the static tree belongs
// to axe; focus belongs next door.

/** The resolved transition longhands for the first element matching `selector`. */
async function transitionOf(page: import("@playwright/test").Page, selector: string) {
  return page.evaluate((css) => {
    const element = document.querySelector(css);
    if (element === null) {
      return null;
    }
    const style = getComputedStyle(element);
    return {
      property: style.transitionProperty,
      duration: style.transitionDuration,
      easing: style.transitionTimingFunction,
    };
  }, selector);
}

test("an open account menu follows its trigger when the app font finishes loading", async ({ page }) => {
  let releaseFont!: () => void;
  const gate = new Promise<void>((resolve) => { releaseFont = resolve; });
  await page.route("**/*.woff2", async (route) => {
    await gate;
    await route.continue();
  });
  await page.goto("/?theme=midday&only=user-menu-open", { waitUntil: "domcontentloaded" });
  const panel = page.locator('[data-terp="popover-panel"][data-owner="user-menu"]');
  try {
    await expect(panel).toBeVisible();
  } finally {
    releaseFont();
  }
  await page.evaluate(() => document.fonts.ready);
  await expect.poll(() => panel.evaluate((element) => {
    const trigger = document.querySelector('[data-terp="user-menu"] button')!;
    return element.getBoundingClientRect().top - trigger.getBoundingClientRect().bottom;
  })).toBeCloseTo(4, 1);
});

test("the sheet's transitions resolve through the published motion scale", async ({ page }) => {
  // Stated as no-preference explicitly rather than inherited, so this test and its
  // reduced-motion counterpart below differ in exactly one input.
  await page.emulateMedia({ reducedMotion: "no-preference" });
  await page.goto("/?theme=midday&only=app-shell");
  await page.locator('[data-terp="appshell-sidebar"]').waitFor({ state: "visible" });

  // The sidebar's rail collapse: `transition: width var(--motion-duration-fast)
  // var(--motion-easing-standard)`. 0.15s is the token's published value, and it is also
  // what the literal said before the wiring — which is the point. The assertion that
  // carries the information is not the number but that it is not `0s`: an invalid
  // substitution resolves the shorthand to its initial value, and `transition-property`
  // would come back as `all` rather than `width`.
  const sidebar = await transitionOf(page, '[data-terp="appshell-sidebar"]');
  expect(sidebar).not.toBeNull();
  expect(sidebar!.property).toBe("width");
  expect(sidebar!.duration).toBe("0.15s");
  expect(sidebar!.easing).toBe("ease");

  // A nav link resolves the same pair across a two-property list, which is the form 15 of
  // the sheet's 16 transition declarations take.
  const link = await transitionOf(page, '[data-terp="appshell-nav"] a');
  expect(link).not.toBeNull();
  expect(link!.duration).toBe("0.15s, 0.15s");
  expect(link!.property).toBe("background-color, color");
});

/**
 * The laid-out width of the root box, and the viewport width it sits in.
 *
 * `getBoundingClientRect()`, and NOT `documentElement.clientWidth`, which is the obvious
 * probe and the wrong one: for the root element `clientWidth` reports the viewport, so it
 * reads 1280 whether or not a gutter is reserved. Measured on this page with the gutter
 * live — `innerWidth` 1280, `clientWidth` 1280, root rect 1270 — so a test written against
 * `clientWidth` passes identically before and after the declaration and proves nothing.
 */
async function rootWidth(page: import("@playwright/test").Page) {
  return page.evaluate(() => ({
    root: document.documentElement.getBoundingClientRect().width,
    viewport: window.innerWidth,
  }));
}

test("the scrollbar gutter is reserved on a page that fits and one that does not", async ({
  page,
}) => {
  // `scrollbar-gutter: stable` exists so the content box is the same width whether or not a
  // page overflows, which is what stops the whole layout shifting sideways and back as a
  // user navigates between a short screen and a long one.
  //
  // What this lane can and cannot say about that is worth stating exactly, because the
  // obvious test is vacuous here and looks fine. **This Chromium reserves no layout space
  // for the viewport scrollbar at all.** Measured against the sheet with the declaration
  // removed: a solo specimen page (does not overflow) and the full catalog (many screens
  // tall) both report a root box of 1280 in a 1280 viewport, and the specimen card comes out
  // at 1232 on both. So there is no jump in this browser to prevent, and an assertion that
  // the two page shapes agree passes identically before and after the declaration — it
  // measures the browser, not the sheet.
  //
  // What IS checkable is the reservation itself: with the declaration the root box is 1270
  // on both page shapes. So this asserts the gutter is present, on both shapes, and the
  // "no jump" property it buys is left to the browsers that take scrollbar space — which is
  // most desktop Chrome and Firefox on Windows and Linux, i.e. the users, just not the lane.
  //
  // Note also that `documentElement.clientWidth` cannot see this at all (see rootWidth).
  //
  // Making the harness model a space-taking scrollbar is possible — Chromium takes a flag —
  // and is deliberately not done: it would also give every INNER scroll container a
  // space-taking bar, starting with the DataView's horizontal overflow, which is a change to
  // component layout wearing a harness change's clothes.
  for (const url of ["/?theme=midday&only=button-variants", "/?theme=midday"]) {
    await page.goto(url);
    await page.locator("[data-specimen]").first().waitFor({ state: "visible" });
    const { root, viewport } = await rootWidth(page);
    expect(root, `${url} reserves no scrollbar gutter`).toBeLessThan(viewport);
  }
});

test("the three button cursors resolve, and loading beats disabled", async ({ page }) => {
  // A cursor is invisible to every other lane: Playwright does not paint a pointer into a
  // screenshot and axe does not read one, so no baseline in this suite has ever held
  // `cursor: pointer`, `not-allowed` or `progress` — three declarations, all unobservable.
  //
  // The pair that matters is the last two. A loading button IS disabled, the component sets
  // both, and the disabled rule lives in terp.state — so a `data-loading` rule in terp.base
  // loses on layer order and the cursor silently stays `not-allowed`, which tells a user "you
  // may not" where the truth is "not yet". `styles.test.ts` pins the structure that produces
  // the right answer; this reads the answer.
  await page.goto("/?theme=midday&only=button-variants");
  await page.locator('[data-terp="button"]').first().waitFor({ state: "visible" });
  expect(
    await page.evaluate(
      () => getComputedStyle(document.querySelector('[data-terp="button"]')!).cursor,
    ),
  ).toBe("pointer");

  await page.goto("/?theme=midday&only=button-disabled");
  await page.locator('[data-terp="button"]').first().waitFor({ state: "visible" });
  expect(
    await page.evaluate(
      () => getComputedStyle(document.querySelector('[data-terp="button"]')!).cursor,
    ),
  ).toBe("not-allowed");

  await page.goto("/?theme=midday&only=button-loading");
  await page.locator('[data-terp="button"]').first().waitFor({ state: "visible" });
  const loading = await page.evaluate(() => {
    const button = document.querySelector('[data-terp="button"][data-loading="true"]')!;
    return {
      cursor: getComputedStyle(button).cursor,
      disabled: (button as HTMLButtonElement).disabled,
      busy: button.getAttribute("aria-busy"),
    };
  });
  // Disabled and busy as well as progress — the assertion is that all three hold at once,
  // because `progress` on a control a second click could still fire is decoration.
  expect(loading).toEqual({ cursor: "progress", disabled: true, busy: "true" });
});

test("reduced motion reaches the three shapes the sheet names", async ({ page }) => {
  // The sheet claims this was "measured, not assumed", and nothing gated the measurement.
  // Three distinct shapes, and the middle one is the reason the block needs a selector list
  // rather than `[data-terp]` alone: the block wins on layer order, but only over elements
  // one of its selectors matches, and a nav link and a breadcrumb link are bare <a>s
  // carrying no marker of their own.
  await page.emulateMedia({ reducedMotion: "reduce" });

  await page.goto("/?theme=midday&only=app-shell");
  await page.locator('[data-terp="appshell-sidebar"]').waitFor({ state: "visible" });
  // A marked element, reached by `[data-terp]`.
  expect((await transitionOf(page, '[data-terp="appshell-sidebar"]'))!.duration).toBe("0s");
  // An unmarked descendant, reached only by its own selector.
  expect((await transitionOf(page, '[data-terp="appshell-nav"] a'))!.duration).toBe("0s");

  await page.goto("/?theme=midday&only=breadcrumbs");
  await page.locator('[data-terp="breadcrumbs"]').waitFor({ state: "visible" });
  expect((await transitionOf(page, '[data-terp="breadcrumbs"] a'))!.duration).toBe("0s");
});

test("the audit payload is a scroll container, not a box that grew", async ({ page }) => {
  // `code-block` declares `overflow-x: auto`, and whether that does anything is a fact
  // about resolved layout rather than about the sheet — so a structural test cannot tell the
  // two apart and the baseline can only see the consequence.
  //
  // It is here because the first version of the specimen gated NOTHING and looked like it did.
  // Rendered inside a real expanded `DataViewTable` row — the way `AuditLogAdmin` renders it —
  // the `<pre>` measured 1594px with `scrollWidth === clientWidth`: it never scrolled, it grew,
  // and it pushed the table from 1232 to 1626. A `<td>` under `table-layout: auto` is
  // shrink-to-fit, so nothing there ever constrains the box, and `overflow-x` on a box that is
  // never narrower than its content is inert. The picture was a clipped `<pre>` either way.
  //
  // So the specimen constrains the container, and this reads the numbers back: content wider
  // than the box, and the box scrolling rather than the page. Deleting `overflow-x: auto`
  // repaints both payload baselines by ~91,500 pixels AND fails this, which is the pair worth
  // having — one says the picture changed, the other says why.
  await page.goto("/?theme=midday&only=admin-payload");
  await page.locator('[data-terp="code-block"]').waitFor({ state: "visible" });
  const box = await page.evaluate(() => {
    const pre = document.querySelector('[data-terp="code-block"]')!;
    return {
      client: pre.clientWidth,
      scroll: pre.scrollWidth,
      overflowX: getComputedStyle(pre).overflowX,
      // A scroll container has to be reachable by keyboard (SC 2.1.1) — the same reason
      // Code block carries one. axe reports the absence as scrollable-region-focusable, and it
      // did, on this specimen's first run.
      //
      // This assertion holds the SPECIMEN to the component, not the component to the contract:
      // the specimen writes its own <pre> with its own literal tabIndex, so deleting the
      // attribute from AuditLogAdmin would leave every lane here green. The component's own
      // gate is in admin.test.tsx ("keeps the audit payload's scroll container reachable by
      // keyboard"), which renders the packaged screen and expands a real row. Worth saying,
      // because a test that asserts its own fixture back to itself reads exactly like coverage.
      tabIndex: (pre as HTMLElement).tabIndex,
    };
  });
  expect(box.overflowX).toBe("auto");
  expect(box.scroll, "the payload must be wider than its box or the rule is inert").toBeGreaterThan(
    box.client,
  );
  expect(box.tabIndex).toBe(0);
});

test("the content measure caps the body and leaves the header on the full track", async ({
  page,
}) => {
  // The measure and the subheader band are one mechanism (ADR 0097 §2), and the baseline can
  // only say "these two are different widths". The numbers are the contract, so they live
  // here: the page's own header keeps the article's full track while every other direct child
  // is capped at `--shell-content-max-width`.
  //
  // It is also the anti-vacuity guard for `app-shell-measured`, and that is not theoretical.
  // The rule only fires once the article's track is wider than the 80rem measure, and the
  // article is much narrower than the window — the sidebar, `appshell-main`'s padding, the
  // specimen's own box and the scrollbar gutter all come off it. Measured at three widths:
  // 1280 gives article 898 / body 898, 1600 gives 1218 / 1218, and only 1920 gives 1538 / 1280.
  // So both the pinned viewport AND the obvious wider one would have recorded a green baseline
  // over a declaration that never fired.
  await page.setViewportSize({ width: 1920, height: 900 });
  await page.goto("/?theme=midday&only=app-shell-measured");
  await page.locator('[data-terp="page"]').waitFor({ state: "visible" });

  const measured = await page.evaluate(() => {
    const article = document.querySelector('[data-terp="page"]')!;
    const header = article.querySelector(':scope > header')!;
    const body = [...article.children].filter((child) => child.tagName !== "HEADER");
    const width = (element: Element) => Math.round(element.getBoundingClientRect().width);
    return {
      article: width(article),
      header: width(header),
      body: body.map(width),
      token: getComputedStyle(document.documentElement)
        .getPropertyValue("--shell-content-max-width")
        .trim(),
      // The RESOLVED inline padding of the box the band escapes, in px, rather than the
            // token's text off :root. getPropertyValue returns the specified value, so the
            // first version of this only produced a number while --shell-gutter happened to
            // be authored in rem: as `24px` it returned 24 and got multiplied by the root
            // font size again, and as `var(--space-6)` — which is already how the phone remap
            // spells it — it returned NaN. Reading appshell-main also means the probe sees
            // whatever variant is actually in force, which :root never would.
      gutter: Math.round(
        Number.parseFloat(
          getComputedStyle(document.querySelector('[data-terp="appshell-main"]')!)
            .paddingInlineStart,
        ),
      ),
    };
  });

  expect(measured.token).toBe("80rem");
  // The band reaches PAST the track, by exactly the gutter it bleeds into on each side,
  // and that is the assertion rather than header === article. It used to be equality,
  // which was the whole truth while the header could at most fill the article's track; the
  // band now escapes appshell-main's padding so the two read as one piece of chrome with
  // the app header above it. Stated as a relation to the live gutter rather than as 1586,
  // so moving --shell-gutter moves the expectation with it instead of reddening this.
  expect(measured.gutter, "the gutter must resolve, or the arithmetic below is vacuous")
    .toBeGreaterThan(0);
  expect(measured.header).toBe(measured.article + 2 * measured.gutter);
  expect(
    measured.article,
    "the specimen's viewport must leave a track wider than the measure, or nothing is capped",
  ).toBeGreaterThan(1280);
  // Every body child sits at the measure, not at the track.
  expect(measured.body.length).toBeGreaterThan(0);
  expect(measured.body).toEqual(measured.body.map(() => 1280));
});

test("a hovered row keeps the colour it is carrying", async ({ page }) => {
  // The bug this exists for: a row's tone and its selection tint paint on the tr, the
  // table's hover wash paints on the td, and a cell background paints above its row's. So an
  // unguarded wash repaints a selected row over its tint and reads as unselected.
  //
  // No baseline can hold it, in either direction. The selection tint had no picture at all
  // (dataview-selection renders enableSelection and selects nothing, because selectedIds is
  // internal state with no seeding prop), and no specimen renders a hovered row, because a
  // screenshot lane does not move the pointer. Both halves need a browser that can click and
  // hover, which is this lane.
  // Reduced motion, because the sheet transitions a row's background-color and this test
  // samples it twice: without this the first read catches the selection tint mid-fade (alpha
  // 0.114) and the second catches it further along (0.74), and the assertion fails on the
  // animation rather than on the collision. The lane's other tests use the same emulation for
  // the same reason.
  await page.emulateMedia({ reducedMotion: "reduce" });
  await page.goto("/?theme=midday&only=dataview-selection");
  const table = page.locator('[data-terp="dataview-table"]');
  await table.waitFor({ state: "visible" });

  const row = page.locator('[data-terp="dataview-row"]').first();
  await row.getByRole("checkbox").check();
  await expect(row).toHaveAttribute("data-selected", "true");

  const tint = await page.evaluate(() =>
    getComputedStyle(document.documentElement).getPropertyValue("--color-interactive-selected").trim(),
  );
  const wash = await page.evaluate(() =>
    getComputedStyle(document.documentElement).getPropertyValue("--color-interactive-hover").trim(),
  );
  // The two must differ, or this test cannot fail: they spelled the same value until
  // --color-interactive-selected split away from --color-neutral-50, and that is exactly why
  // the collision shipped unnoticed.
  expect(tint, "the tint and the wash must differ, or the assertion below is vacuous").not.toBe(
    wash,
  );

  const painted = async () => {
    return page.evaluate(() => {
      const selected = document.querySelector('[data-terp="dataview-row"][data-selected="true"]')!;
      const cell = selected.querySelector("td:last-child")!;
      const of = (element: Element) => getComputedStyle(element).backgroundColor;
      return { row: of(selected), cell: of(cell) };
    });
  };

  // check() clicks, which leaves the pointer ON the row — so "at rest" has to be arranged
  // rather than assumed. Without this the first sample is already a hovered sample and the
  // test still catches the collision, but by the wrong assertion and with a message that
  // describes a state it never observed.
  await page.mouse.move(0, 0);
  const atRest = await painted();
  expect(atRest.row, "a selected row carries the selection tint").not.toBe("rgba(0, 0, 0, 0)");
  expect(atRest.cell, "the cell paints nothing at rest, so the row's tint shows through").toBe(
    "rgba(0, 0, 0, 0)",
  );

  await row.hover();
  const hovered = await painted();
  expect(hovered.row, "hovering must not change what the row itself paints").toBe(atRest.row);
  expect(
    hovered.cell,
    "a hovered cell may not paint over its row's selection tint — the wash is an affordance " +
      "and the tint is data",
  ).toBe("rgba(0, 0, 0, 0)");
});

test("the measure applies to nothing until the shell asks for it", async ({ page }) => {
  // The other half of "nothing moves for any app today": with `contentWidth` at its default the
  // shell stamps no attribute and the rule matches nothing.
  //
  // The first version of this test could not fail, and the way it could not is worth keeping.
  // It loaded `app-shell` — whose body is a bare `<p>`, with no `[data-terp="page"]` anywhere —
  // so the second half of the selector under test matched nothing regardless of the attribute;
  // it then measured `main.firstElementChild` into a variable and never asserted it, leaving
  // two assertions about a flex column's width that the measure cannot affect in either state.
  // A control that shares no mechanism with the thing it controls for is not a control.
  //
  // So the control is the SAME tree, with the attribute removed at runtime: a page that is
  // demonstrably capped, uncapped by exactly the one input under test. No second specimen, and
  // nothing left to differ except the attribute.
  await page.setViewportSize({ width: 1920, height: 900 });
  await page.goto("/?theme=midday&only=app-shell-measured");
  await page.locator('[data-terp="page"]').waitFor({ state: "visible" });

  const bodyWidth = () =>
    page.evaluate(() => {
      const article = document.querySelector('[data-terp="page"]')!;
      const body = [...article.children].filter(
        (child) => child.getAttribute("data-terp") !== "page-header",
      );
      return {
        attribute: document
          .querySelector('[data-terp="appshell"]')!
          .getAttribute("data-content-width"),
        article: Math.round(article.getBoundingClientRect().width),
        body: body.map((child) => Math.round(child.getBoundingClientRect().width)),
      };
    });

  const capped = await bodyWidth();
  expect(capped.attribute).toBe("measured");
  expect(capped.body).toEqual(capped.body.map(() => 1280));

  await page.evaluate(() => {
    document.querySelector('[data-terp="appshell"]')!.removeAttribute("data-content-width");
  });

  const uncapped = await bodyWidth();
  expect(uncapped.attribute).toBeNull();
  // The same children, now at the full track — so the attribute is doing the whole job.
  expect(uncapped.article).toBeGreaterThan(1280);
  expect(uncapped.body).toEqual(uncapped.body.map(() => uncapped.article));
});

test("the measure composes with a component's own narrower measure instead of replacing it", async ({
  page,
}) => {
  // The regression guard for the defect that made the measure a `width` rather than a
  // `max-width`, and it is here rather than in a baseline because no picture can hold it.
  //
  // The measure's selector weighs (0,4,0) — four attribute selectors, one of them inside
  // `:not()` — so as a `max-width` it outranked every component declaring a narrower one, and
  // five of them are legal children of a governed body. Measured before the fix: an
  // `admin-form` inside a measured shell computed 1280px instead of 512px, so the packaged
  // provisioning form rendered two and a half times too wide. The shell was WIDENING the
  // components that already carry their own measure — `Text`'s `measure` prop included, which
  // is the prop this mechanism was modelled on.
  //
  // As a `width` it composes, because CSS resolves `max-width` after `width`. Each of the five
  // must come back at its OWN measure, and a child with none must come back at the shell's —
  // that last case is what stops a fix that simply disables the rule from passing.
  //
  // Probes are injected rather than rendered as specimens on purpose: the contract is a
  // cascade interaction across five unrelated components, and a specimen holding all of them
  // would be a kitchen sink whose picture proves nothing about any single one.
  await page.setViewportSize({ width: 1920, height: 900 });
  await page.goto("/?theme=midday&only=app-shell-measured");
  await page.locator('[data-terp="page"]').waitFor({ state: "visible" });

  const widths = await page.evaluate(() => {
    const article = document.querySelector('[data-terp="page"]')!;
    const probe = (marker: string, attribute?: [string, string]) => {
      const element = document.createElement("div");
      element.setAttribute("data-terp", marker);
      if (attribute !== undefined) {
        element.setAttribute(attribute[0], attribute[1]);
      }
      article.append(element);
      const width = Math.round(element.getBoundingClientRect().width);
      element.remove();
      return width;
    };
    return {
      // 32rem, 40rem and 26rem respectively — each component's own declaration.
      adminForm: probe("admin-form"),
      resourceList: probe("resource-list"),
      dialog: probe("dialog"),
      // 48ch, which is a font-relative measure and therefore not a round pixel count.
      textNarrow: probe("text", ["data-measure", "narrow"]),
      // No measure of its own, so this one takes the shell's.
      stack: probe("stack"),
    };
  });

  expect(widths.adminForm, "admin-form declares max-width: 32rem").toBe(512);
  expect(widths.resourceList, "resource-list declares max-width: 40rem").toBe(640);
  expect(widths.dialog, "dialog declares max-width: 26rem").toBe(416);
  expect(widths.textNarrow, "Text measure=narrow declares max-width: 48ch").toBeLessThan(512);
  // And the shell's measure still applies where nothing else claims one, or a "fix" that
  // deleted the rule would satisfy every assertion above.
  expect(widths.stack, "a child with no measure of its own takes the shell's").toBe(1280);
});

for (const { width, text } of [{ width: 390, text: "100%" }, { width: 320, text: "200%" }]) {
  test(`a dialog keeps room beside it and is readable at ${width}px with text at ${text}`, async ({ page }) => {
    await page.setViewportSize({ width, height: 640 });
    await page.goto("/?theme=midday&only=confirm-dialog-destructive");
    const dialog = page.locator("dialog[open]");
    await dialog.waitFor();
    // A long name without a space, much to read, and two long buttons, as another language has them.
    const seen = await dialog.evaluate((element, size) => {
      document.documentElement.style.fontSize = size;
      element.querySelector('[data-terp="dialog-title"]')!.textContent = `Delete ${"quarterly-report-".repeat(6)}?`;
      element.querySelector('[data-terp="dialog-description"]')!.textContent = "It is removed for everybody. ".repeat(40);
      const [cancel, confirm] = element.querySelectorAll("button");
      cancel.textContent = "Stay on this page and go on";
      confirm.textContent = "Leave without saving it";
      const box = element.getBoundingClientRect();
      const room = parseFloat(getComputedStyle(document.documentElement).fontSize);
      return {
        room: Math.min(box.left, innerWidth - box.right) >= room,
        inside: box.top >= 0 && box.bottom <= innerHeight,
        clipped: element.scrollWidth > element.clientWidth,
        scrolls: element.scrollHeight > element.clientHeight,
      };
    }, text);
    expect(seen).toEqual({ room: true, inside: true, clipped: false, scrolls: true });
    await dialog.getByRole("button").last().focus();
    await expect(dialog.getByRole("button").last()).toBeInViewport({ ratio: 1 });
  });
}

for (const width of [1280, 390]) {
  test(`a button beside a text in a dialog keeps its word whole at ${width}px`, async ({ page }) => {
    await page.setViewportSize({ width, height: 640 });
    await page.goto("/?questions");
    await page.getByRole("button", { name: "More actions" }).nth(1).click();
    await page.getByRole("menuitem", { name: "Remove" }).click();
    const lines = await page.locator("dialog[open]").getByRole("button", { name: "Preview" }).evaluate((button) => {
      const word = document.createRange();
      word.selectNodeContents(button);
      return new Set([...word.getClientRects()].map((line) => Math.round(line.top))).size;
    });
    expect(lines).toBe(1);
  });
}

test("the header-placed nav is not a scroll container", async ({ page }) => {
  // The third of the header placement's three rules, and the only one no baseline can hold:
  // `overflow` only shows itself around something that overflows, and at rest nothing does.
  //
  // It is a fix rather than a reset. The nav's sidebar rule sets `overflow-y: auto` so a long
  // nav scrolls inside a full-height column — and a computed `overflow-y` other than `visible`
  // forces `overflow-x` to `auto` as well. In the header the box is exactly one link tall, so
  // that scroller can never scroll and its only effect is to clip a focused link's 2px outline
  // and 3px ring on both edges.
  //
  // The pair is the assertion: the same marker, the same component, two placements. Without
  // the sidebar half a rule that simply set `overflow: visible` everywhere would pass here and
  // silently take the sidebar's scrolling away.
  const overflowOf = (selector: string) =>
    page.evaluate((css) => {
      const element = document.querySelector(css);
      if (element === null) {
        return null;
      }
      const style = getComputedStyle(element);
      return { x: style.overflowX, y: style.overflowY };
    }, selector);

  await page.goto("/?theme=midday&only=app-shell-header-nav");
  await page.locator('[data-terp="appshell-nav"]').waitFor({ state: "visible" });
  expect(await page.locator('[data-terp="appshell-sidebar"]').count()).toBe(0);
  expect(await overflowOf('[data-terp="appshell-nav"]')).toEqual({
    x: "visible",
    y: "visible",
  });

  await page.goto("/?theme=midday&only=app-shell");
  await page.locator('[data-terp="appshell-sidebar"]').waitFor({ state: "visible" });
  expect(await overflowOf('[data-terp="appshell-nav"]')).toEqual({ x: "auto", y: "auto" });
});

test("the nav group's stacking margin is scoped to the sidebar, and the header row is flat", async ({
  page,
}) => {
  // The defect this exists for was found by review, not by a lane, and no lane could have found
  // it. The separation between navigation groups is `margin-block-start` on an adjacent sibling.
  // In the sidebar that is a block-axis margin between two stacked blocks, which is the whole
  // intent. In header placement the nav is a flex ROW, and there the same declaration is a
  // CROSS-axis margin on a flex item — never collapsed, always applied — so every group after
  // the first is pushed down and drags the sticky header's height with it.
  //
  // A screenshot cannot gate that. The header-groups baseline is NEW, and Playwright writes a
  // missing baseline before failing, so its first recording would simply have captured the
  // defect and called it the truth. The value has to be read.
  //
  // The pair is the assertion, on the same reasoning as the overflow test above: the same
  // marker, the same component, two placements. Assert only the header half and a rule that
  // deleted the margin outright would pass here while silently un-grouping the sidebar.
  const marginOf = (selector: string) =>
    page.evaluate((css) => {
      const element = document.querySelectorAll(css)[1];
      if (element === undefined) {
        return null;
      }
      return getComputedStyle(element).marginBlockStart;
    }, selector);

  // Header: the second group carries no stacking margin...
  await page.goto("/?theme=midday&only=app-shell-header-nav-groups");
  await page.locator('[data-terp="appshell-nav"]').waitFor({ state: "visible" });
  expect(await page.locator('[data-terp="appshell-nav-group"]').count()).toBe(3);
  expect(await marginOf('[data-terp="appshell-nav-group"]')).toBe("0px");

  // ...and the consequence, which is the thing anyone actually cares about: the first link of
  // each group sits on one line. Read as geometry rather than as a declaration, so it stays true
  // however the row is expressed.
  const linkTops = await page.evaluate(() =>
    [...document.querySelectorAll('[data-terp="appshell-nav-group"]')].map((group) => {
      const anchor = group.querySelector("a");
      return anchor === null ? null : Math.round(anchor.getBoundingClientRect().top);
    }),
  );
  expect(new Set(linkTops.filter((top) => top !== null)).size).toBe(1);

  // Sidebar: the same second group DOES carry it. 1rem at the root font size.
  await page.goto("/?theme=midday&only=app-shell-nav-groups");
  await page.locator('[data-terp="appshell-sidebar"]').waitFor({ state: "visible" });
  expect(await marginOf('[data-terp="appshell-nav-group"]')).toBe("16px");
});

test("a declared column track binds as a floor a single character could not justify", async ({
  page,
}) => {
  // `meta.width` used to be a pixel hint and did NOTHING: under `table-layout: auto` a specified
  // width is a preference the algorithm shrinks to fit, which the workbench measured directly —
  // three columns hinted at 700px each recorded a baseline that fit the box exactly. So the hint
  // was decorative for two releases and no lane could tell, because a column that ignores its
  // declared width looks exactly like a column that has one.
  //
  // It is a `min-inline-size` now, and this is the assertion that says so. The specimen renders one
  // character per cell and a two-letter header, so nothing about the content can account for these
  // numbers: 5rem / 6.5rem / 9.5rem at the root font size is 80 / 104 / 152. Deleting any of the
  // three rules leaves the baseline visibly narrower AND fails here, which is the pair worth having.
  await page.goto("/?theme=midday&only=dataview-column-steps");
  await page.locator('[data-terp="dataview-table"] th[data-width="md"]').waitFor({
    state: "visible",
  });
  const widths = await page.evaluate(() =>
    Object.fromEntries(
      [...document.querySelectorAll('[data-terp="dataview-table"] > thead > tr > th')].map(
        (th) => [th.getAttribute("data-width") ?? "none", th.getBoundingClientRect().width],
      ),
    ),
  );
  expect(widths.xs, "xs must hold 5rem").toBeGreaterThanOrEqual(80);
  expect(widths.sm, "sm must hold 6.5rem").toBeGreaterThanOrEqual(104);
  expect(widths.md, "md must hold 9.5rem").toBeGreaterThanOrEqual(152);
  // Strictly increasing, so three rules that all resolved to the same length would fail rather
  // than pass three separate floor checks.
  expect(widths.xs).toBeLessThan(widths.sm);
  expect(widths.sm).toBeLessThan(widths.md);
});

test("a user resize replaces the declared track instead of losing to it", async ({ page }) => {
  // `min-inline-size` beats an inline `width`, so a column dragged below its declared step would
  // spring back and the resizer would read as broken. The component prevents that by not emitting
  // the attribute at all once a column has been resized — the two are exclusive by construction,
  // and this reads back the consequence rather than the mechanism.
  await page.goto("/?theme=midday&only=dataview-column-steps");
  const md = page.locator('[data-terp="dataview-table"] th[data-width="md"]');
  await md.waitFor({ state: "visible" });
  const before = (await md.boundingBox())!;
  const handle = md.locator('[data-terp="dataview-column-resizer"]');
  await handle.hover();
  await page.mouse.down();
  await page.mouse.move(before.x + 70, before.y + before.height / 2, { steps: 8 });
  await page.mouse.up();
  const resized = page.locator('[data-terp="dataview-table"] th[data-column-id="md"]');
  // The attribute is gone, so the floor no longer applies...
  await expect(resized).not.toHaveAttribute("data-width", /.*/);
  // ...and it is gone from THAT COLUMN ONLY. A drag snapshots every rendered width so the
  // other columns do not jump while the layout is fixed, and committing that snapshot would
  // have told the view state the user had sized the whole table — every declared track
  // suppressed by one drag, permanently for an app that persists view state. This is the
  // assertion that says otherwise, and the first version of this test did not make it.
  await expect(page.locator('th[data-column-id="xs"]')).toHaveAttribute("data-width", "xs");
  await expect(page.locator('th[data-column-id="sm"]')).toHaveAttribute("data-width", "sm");
  // ...and the column really is narrower than the step it declared.
  const after = (await resized.boundingBox())!;
  expect(after.width, "the drag must win over the declared floor").toBeLessThan(152);
});

test("a password field is named by its label alone, not by the toggle inside it", async ({
  page,
}) => {
  // A real accname, because jsdom cannot compute this one. `Field` wraps its control in a
  // `<label>`, a label takes its name from everything inside it, and the reveal toggle is a
  // descendant with an `aria-label` of its own — so Chromium computed "Password Show password"
  // for this input. `Field` points `aria-labelledby` at the label's text span now.
  //
  // The unit test next to the component asserts the WIRING and says why it cannot assert this:
  // jsdom's implementation does not walk into a descendant's aria-label, so it reported the name
  // as already correct while the browser disagreed. A test that passes because the environment is
  // wrong in the same direction as the code is worse than no test.
  await page.goto("/?theme=midday&only=admin-user-create");
  await page.locator('[data-terp="page"] form').waitFor({ state: "visible" });
  const field = page.locator('[data-terp="input-password"] input');
  await expect(field).toHaveAccessibleName("Password");
  // The toggle keeps a name of its own; the point is that the two do not merge.
  await expect(page.getByRole("button", { name: "Show password" })).toBeVisible();
});

test("a trigger that shows a value is named by its label and then that value", async ({
  page,
}) => {
  // WCAG 2.5.3, Label in Name, in a real accname. `aria-label` replaces a button's content in
  // its name, so a date picker named "Due date" while it showed "Jan 15, 2026", and the page-size
  // trigger "Rows per page" while it showed "10": the value was never spoken, and a voice-control
  // user saying what they could see named nothing. axe reports it from 4.14 on, as
  // label-content-name-mismatch; this holds the composed name whichever axe the lane runs.
  const cases = [
    { specimen: "date-picker-states", label: "Date, invalid" },
    { specimen: "date-range-picker", label: "Reporting period" },
    { specimen: "dataview-loading", label: "Rows per page" },
  ];
  for (const { specimen, label } of cases) {
    await page.goto(`/?theme=midday&only=${specimen}`);
    // Found by the label alone, so a trigger named by the label alone fails the assertion below
    // with both names in its message rather than timing out here.
    const trigger = page.getByRole("button", { name: new RegExp(`^${label}\\b`) });
    await trigger.waitFor({ state: "visible" });
    // The text the trigger shows, without the glyph beside it, which is hidden from the tree.
    const shown = await trigger.evaluate((element) => {
      const copy = element.cloneNode(true) as HTMLElement;
      copy.querySelectorAll('[aria-hidden="true"]').forEach((node) => node.remove());
      return (copy.textContent ?? "").trim();
    });
    expect(shown, `${specimen}: the trigger shows a value`).not.toBe("");
    await expect(trigger).toHaveAccessibleName(`${label} ${shown}`);
  }
});

/**
 * The resolved height of one chrome row, beside the height the shell's own token declares.
 *
 * The token is read from the document rather than restated here, so an app that moves
 * --shell-header-height from its own theme.css moves this assertion with it instead of
 * breaking it. rem against the root font size, because that is what the contract publishes.
 */
async function chromeRow(
  page: import("@playwright/test").Page,
  only: string,
  selector: string,
) {
  await page.goto(`/?theme=midday&only=${only}`);
  await page.locator(selector).first().waitFor({ state: "visible" });
  return page.evaluate((css) => {
    const root = document.documentElement;
    const declared = getComputedStyle(root).getPropertyValue("--shell-header-height").trim();
    const rem = Number.parseFloat(getComputedStyle(root).fontSize);
    const element = document.querySelector(css);
    const height = () => (element === null ? null : element.getBoundingClientRect().height);
    // The same row again with its control at the LARGEST size the package ships, which is the
    // composition the block padding was cut to zero for: at var(--space-1) a 2.75rem control
    // plus the border beat the floor by five pixels, and every specimen renders the default
    // size, so no picture in the suite could say so. Driven rather than pictured, because a
    // second baseline of the same band would say less than this number does.
    const control = element === null ? null : element.querySelector('[data-terp="button"]');
    let withLargestControl = null;
    if (control !== null) {
      control.setAttribute("data-size", "lg");
      withLargestControl = { control: control.getBoundingClientRect().height, row: height() };
      control.removeAttribute("data-size");
    }
    return {
      height: height(),
      declared: declared.endsWith("rem")
        ? Number.parseFloat(declared) * rem
        : Number.parseFloat(declared),
      withLargestControl,
    };
  }, selector);
}

test("both chrome rows come out at the header height their shared token declares", async ({
  page,
}) => {
  // The app header and the page band read one token and promise to be one height, and for
  // two releases neither was: the token is 3rem, and a min-height is only a height while
  // nothing legal can beat it. A control is --density-control-min-height (2.25rem), so
  // 36px of control plus the row's 8px of block padding plus its 1px border came to 53px in
  // any row that had a control in it. The app header always does — the sidebar toggle — so
  // it was 53px; a page band was 53px WITH actions and 48px without. The band whose entire
  // promise is that it continues the header above it therefore changed height per page, and
  // an app reading the token to offset something against the header was 5px out.
  //
  // Unreachable from every other lane, which is why it lived so long. A screenshot cannot
  // say whether a row is the height a token declares — only that it looks like the last
  // picture of itself — and both of these rows had baselines the whole time. The structural
  // half is next door in styles.test.ts: it pins that the two rules spend the same padding.
  // This is the half that reads what the browser actually computed.
  // NARROWED by ADR 0135, and narrowed rather than dropped. The band still promises to be the
  // height this token declares -- for the pages that have nothing but a trail to show. A page
  // with badges or a lead line now spends a second row on them and the action cluster joins it
  // there, so the single-row claim is false of that page by design; the rows-are-equal claim
  // below is what replaces it. `page-header` and `page-header-root` moved out of this loop for
  // that reason: both carry meta, and asserting 48px of them now would be asserting the bug the
  // ADR describes rather than the behaviour.
  for (const [only, selector, what] of [
    ["app-shell", '[data-terp="appshell-header"]', "the app header, which always has a control"],
    ["page-header-bare", '[data-terp="page-header"]', "a band with only a title"],
  ] as const) {
    const row = await chromeRow(page, only, selector);
    expect(row.height, `${what} should render`).not.toBeNull();
    expect(row.height, `${what} must be the height the token declares`).toBe(row.declared);
    if (row.withLargestControl !== null) {
      // The headroom claim, read back: the largest control the package ships still leaves the
      // floor deciding the height.
      expect(
        row.withLargestControl.control,
        `${what}: the large control should actually be larger`,
      ).toBeGreaterThan(36);
      expect(
        row.withLargestControl.row,
        `${what} must hold the largest control without growing`,
      ).toBe(row.declared);
    }
  }

  // The crowded composition, which used to be the ONE that grew — and is the case that says
  // which way the trade goes, so it stays here saying the other thing rather than being
  // deleted. It read "a band that clipped its own title to hold a height would be the worse
  // trade", and the sheet has now made the opposite call: `Page.tsx` promises the trail,
  // badges, description and actions on ONE line, and a band that wrapped was not keeping
  // that promise — it put the description on its own full-width row and the actions on a
  // third, 76px in Chromium at 1024px, with the ellipsis it already declared unable to run.
  // Zero-basis heading and lead line hold the row; the description truncates instead.
  // `styles.test.ts` ("keeps the page band one row") pins the declarations that do it;
  // this is the composition most able to beat the floor, so it is where a regression to
  // wrapping would show first.
  // ADR 0135 made the opposite call AGAIN, and the third position is the one worth keeping:
  // the crowded band now EARNS a second row rather than holding the floor. Holding it was only
  // ever affordable because the lead line truncated, and truncating is what the band did
  // instead of showing the sentence -- a trade this composition was chosen to expose. It now
  // spends a row it was already spending on the badges and lead line, and the cluster joins
  // them there. What replaces the floor for this composition is the equal-rows claim in "a
  // band that earns a second row gives both rows the same height", which this specimen is
  // measured by; asserting the floor here would assert the behaviour that ADR describes as
  // the bug.
  const crowded = await chromeRow(page, "page-header-crowded", '[data-terp="page-header"]');
  expect(crowded.height, "a crowded band earns its second row").toBeGreaterThan(crowded.declared);
});

/** The ink box of an element's text, which is where a baseline mismatch shows. */
async function textRows(page: import("@playwright/test").Page, selectors: string[]) {
  return page.evaluate((list) => {
    return list.map((css) => {
      const element = document.querySelector(css);
      if (element === null || element.firstChild === null) {
        return null;
      }
      const range = document.createRange();
      range.selectNodeContents(element);
      const box = range.getBoundingClientRect();
      return { top: Number(box.top.toFixed(2)), bottom: Number(box.bottom.toFixed(2)) };
    });
  }, selectors);
}

/**
 * The band's lines as the browser laid them out: its visible items grouped into flex lines by
 * where they sit, each line's box, and the band's own edges. Read from the items rather than
 * from a template, because the band is a wrapping flex line and the lines exist only as layout.
 */
async function bandLines(page: import("@playwright/test").Page) {
  return page.evaluate(() => {
    const header = document.querySelector('[data-terp="page-header"]');
    if (header === null) return null;
    const root = document.documentElement;
    const rem = Number.parseFloat(getComputedStyle(root).fontSize);
    const length = (name: string) => {
      const value = getComputedStyle(header).getPropertyValue(name).trim();
      return value.endsWith("rem") ? Number.parseFloat(value) * rem : Number.parseFloat(value);
    };
    const style = getComputedStyle(header);
    const box = header.getBoundingClientRect();
    // page-heading generates no box, so its children are the band's own items.
    const items: Element[] = [];
    for (const child of Array.from(header.children)) {
      if (getComputedStyle(child).display === "contents") items.push(...Array.from(child.children));
      else items.push(child);
    }
    const rects = items
      .map((item) => ({
        name: item.getAttribute("data-terp") ?? item.tagName,
        rect: item.getBoundingClientRect(),
      }))
      .filter(({ rect }) => rect.height > 0);
    // Items on one flex line overlap vertically; sorted by top, one that starts below the
    // current line's bottom starts the next line.
    const lines: { top: number; bottom: number; items: string[]; centres: number[] }[] = [];
    for (const { name, rect } of rects.sort((a, b) => a.rect.top - b.rect.top)) {
      const last = lines[lines.length - 1];
      if (last !== undefined && rect.top < last.bottom - 1) {
        last.bottom = Math.max(last.bottom, rect.bottom);
        last.items.push(name);
        last.centres.push(rect.top + rect.height / 2);
      } else {
        lines.push({
          top: rect.top,
          bottom: rect.bottom,
          items: [name],
          centres: [rect.top + rect.height / 2],
        });
      }
    }
    return {
      header: length("--shell-header-height"),
      control: length("--density-control-min-height"),
      border: Number.parseFloat(style.borderBottomWidth) || 0,
      height: box.height,
      lines: lines.map((line) => ({
        top: line.top - box.top,
        bottom: line.bottom - box.top,
        items: line.items,
        offsets: line.centres.map((centre) => centre - (line.top + line.bottom) / 2),
      })),
    };
  });
}

test("a band's control lines keep the one-line inset, and its meta line sits under the title with the title's room below it", async ({
  page,
}) => {
  // What a band does when it needs more than one line. Its first line is the one-line band --
  // a control's height with the bar's leftover split above and below, 5.5px at comfortable
  // density -- and a line the cluster wraps to adds a control's height and ONE more inset. The
  // meta line is not a control's line: badges and the lead sentence take their own height,
  // directly under the line above them, and the band leaves as much room under their ink as it
  // leaves above the title's, so neither hugs a border.
  //
  // Three earlier forms failed on spacing, which is why this reads the spacing and not only the
  // height. Content-sized rows padded by 4px put a two-line band's content against its border.
  // Every row a full 47px bar stacked each row's centring space where two met. And every line a
  // control tall with the inset between set the lead sentence 42px under a 14px title, a
  // subtitle that read as a second, unrelated line.
  for (const [only, width, expectedLines, what] of [
    ["page-header", 1280, 2, "badges, a lead line and an action"],
    ["page-header-root", 1280, 2, "a badge and an action"],
    ["page-header-crowded", 1440, 2, "the long title and actions fit together"],
  ] as const) {
    await page.setViewportSize({ width, height: 900 });
    await page.goto(`/?theme=midday&only=${only}`);
    await page.locator('[data-terp="page-header"]').first().waitFor({ state: "visible" });
    const band = await bandLines(page);
    expect(band, `${what} should render`).not.toBeNull();
    const b = band!;
    const inset = (b.header - b.border - b.control) / 2;
    expect(inset, "the inset is the one-line band's: 5.5px at comfortable density").toBeCloseTo(
      5.5,
      1,
    );
    expect(
      b.lines.length,
      `${what}: ${expectedLines} lines (${JSON.stringify(b.lines.map((line) => line.items))})`,
    ).toBe(expectedLines);
    const meta = b.lines.length - 1;
    expect(b.lines[meta]!.items, `${what}: the meta line is the last`).toEqual(["page-meta"]);
    for (const line of b.lines.slice(0, meta)) {
      expect(line.bottom - line.top, `${what}: a trail's or a cluster's line is a control tall`).toBeCloseTo(
        b.control,
        0,
      );
      for (const offset of line.offsets) {
        expect(Math.abs(offset), `${what}: each item sits in the middle of its line`).toBeLessThan(1);
      }
    }
    expect(b.lines[0]!.top, `${what}: the inset above the first line`).toBeCloseTo(inset, 0);
    for (let index = 1; index < meta; index += 1) {
      expect(
        b.lines[index]!.top - b.lines[index - 1]!.bottom,
        `${what}: and once between control lines, not twice`,
      ).toBeCloseTo(inset, 0);
    }
    expect(
      b.lines[meta]!.top - b.lines[meta - 1]!.bottom,
      `${what}: the meta line sits directly under the line above it`,
    ).toBeCloseTo(0, 0);
    // The ink, not the boxes: the title's room above it and the meta line's below it.
    const ink = await page.evaluate(() => {
      const band = document.querySelector('[data-terp="page-header"]')!.getBoundingClientRect();
      const inkOf = (selector: string) => {
        const range = document.createRange();
        range.selectNodeContents(document.querySelector(selector)!);
        return range.getBoundingClientRect();
      };
      return {
        above: inkOf('[data-terp="page-title"]').top - band.top,
        below: band.bottom - 1 - inkOf('[data-terp="page-meta"]').bottom,
      };
    });
    expect(ink.below, `${what}: room under the meta line, so it does not hug the border`).toBeGreaterThanOrEqual(10);
    expect(Math.abs(ink.below - ink.above), `${what}: as much as the title has above it`).toBeLessThanOrEqual(3);
  }
});

test("long desktop titles wrap below their links and keep actions beside them", async ({ page }) => {
  for (const [only, width] of [
    ["page-header-crowded", 1280], ["page-header-deep-trail", 1280], ["page-header-deep-trail", 880],
  ] as const) {
    await page.setViewportSize({ width, height: 900 });
    await page.goto("/?theme=midday&only=" + only);
    const header = page.locator('[data-terp="page-header"]');
    await header.waitFor();
    await page.evaluate(() => document.fonts.ready);
    const trail = header.locator('[data-terp="breadcrumbs"]');
    const title = (await trail.locator("h1").boundingBox())!;
    const parent = (await trail.getByRole("link").last().boundingBox())!;
    const actions = (await header.getByRole("button", { name: "Publish" }).boundingBox())!;
    const meta = (await header.locator('[data-terp="page-meta"]').boundingBox())!;
    expect(await trail.locator("a, h1").evaluateAll((items) =>
      items.every((el) => el.scrollWidth <= el.clientWidth))).toBe(true);
    expect(title.y).toBeGreaterThan(parent.y + parent.height);
    expect(title.x).toBeCloseTo(meta.x, 1);
    expect(actions.y).toBeLessThan(title.y);
    expect(meta.y).toBeGreaterThanOrEqual(title.y + title.height);
    expect(meta.y - title.y - title.height).toBeLessThan(8);
  }
});

test("a narrow header keeps context above a full row of actions", async ({ page }) => {
  await page.setViewportSize({ width: 430, height: 700 });
  await page.goto("/?theme=midday&only=page-header-root-narrow");
  const header = page.locator('[data-terp="page-header"]');
  await header.waitFor();
  await page.evaluate(() => document.fonts.ready);
  const band = (await bandLines(page))!;
  expect(band.lines.map((line) => line.items)).toEqual([
    ["breadcrumbs"], ["page-meta"], ["page-actions"],
  ]);
  const [trail, meta, actions] = band.lines;
  const inset = (band.header - band.border - band.control) / 2;
  expect(trail!.top).toBeCloseTo(inset, 1);
  expect(meta!.top - trail!.bottom).toBeCloseTo(inset, 1);
  expect(actions!.top - meta!.bottom).toBeCloseTo(inset + 8, 1);
  expect(actions!.bottom - actions!.top).toBeCloseTo(band.control, 1);
  expect(band.height - band.border - actions!.bottom).toBeCloseTo(inset, 1);
  const bounds = (await header.boundingBox())!;
  const discard = (await header.getByRole("button", { name: "Discard changes" }).boundingBox())!;
  const publish = (await header.getByRole("button", { name: "Publish" }).boundingBox())!;
  expect(discard.x).toBeCloseTo(bounds.x, 1);
  expect(publish.x + publish.width).toBeCloseTo(bounds.x + bounds.width, 1);
  expect(discard.width).toBeCloseTo(publish.width, 1);
});

test("an action that fits beside the trail stays on its line, at a phone width too", async ({
  page,
}) => {
  // Reported on exactly this page: one crumb, one action, a phone. The band used to give the
  // cluster a row of its own below the first cutover whatever it held, so a single "New"
  // button sat alone under its title. It is a wrapping line now: a cluster that fits beside the
  // whole trail stays there, and the band is the header's one-line 48px.
  // Mutation: put the cluster back on its own row below the cutover, and this is two lines.
  await page.setViewportSize({ width: 430, height: 700 });
  await page.goto("/?theme=midday&only=page-header-inline-narrow");
  await page.locator('[data-terp="page-header"]').first().waitFor({ state: "visible" });
  const band = await bandLines(page);
  expect(band, "the band should render").not.toBeNull();
  expect(band!.lines.length, JSON.stringify(band!.lines.map((line) => line.items))).toBe(1);
  expect(band!.lines[0]!.items).toEqual(expect.arrayContaining(["breadcrumbs", "page-actions"]));
  expect(band!.height, "one line is the header's height").toBeCloseTo(band!.header, 1);
});

test("a lead line alone earns its own line only where it is shown", async ({ page }) => {
  // A lead line is hidden below the second cutover, so a band whose only meta is a lead line
  // contains only the trail there. The trail itself stacks its parent and title on a phone.
  //
  // Three widths, one per region: a phone and the middle region (both hide the lead line), and
  // the pinned 1280, above the second cutover, where the lead line shows and earns its line.
  for (const [width, shown] of [
    [430, false],
    [900, false],
    [1280, true],
  ] as const) {
    await page.setViewportSize({ width, height: 900 });
    await page.goto("/?theme=midday&only=page-header-lead-only");
    await page.locator('[data-terp="page-title"]').waitFor({ state: "visible" });
    const band = await bandLines(page);
    expect(band, `${width}px: the band should render`).not.toBeNull();
    const title = await page.evaluate(() => {
      const header = document.querySelector('[data-terp="page-header"]')!.getBoundingClientRect();
      const ink = document.querySelector('[data-terp="page-title"]')!.getBoundingClientRect();
      const parent = document.querySelector('[data-terp="breadcrumbs"] a')!.getBoundingClientRect();
      return {
        above: Math.min(parent.top, ink.top) - header.top, below: header.bottom - 1 - ink.bottom,
        gap: ink.top - parent.bottom, height: ink.bottom - parent.top,
      };
    });
    if (shown) {
      expect(band!.lines.length, `${width}px: the shown lead line takes its own line`).toBe(2);
      expect(band!.height, `${width}px: and the band grows for it`).toBeGreaterThan(band!.header);
    } else {
      expect(band!.lines.length, `${width}px: a hidden lead line must not keep a line`).toBe(1);
      if (width === 430) {
        expect(title.gap).toBeCloseTo(4, 1);
        expect(band!.height).toBeCloseTo(band!.header - band!.control + title.height, 1);
      } else {
        expect(band!.height).toBeCloseTo(band!.header, 1);
      }
      expect(title.above, `${width}px: the trail sits in the band's centre`).toBeCloseTo(
        title.below,
        0,
      );
    }
  }
});

test("a grid of fields puts every label on one line and every control on the next", async ({
  page,
}) => {
  // The ordinary composition -- a form's fields in a Grid -- used to align its cells' TOPS, so a
  // label that wrapped to two lines pushed its own control below its neighbours'. A grid whose
  // children are all fields now shares a label line and a body line across each row of it, and
  // the label stands at the foot of its line, directly above its control.
  // Mutation: drop the grid-of-fields subgrid, and the wrapped label's control sinks.
  await page.goto("/?theme=midday&only=field-grid");
  await page.locator('[data-terp="field"]').first().waitFor({ state: "visible" });
  const fields = await page.evaluate(() =>
    Array.from(document.querySelectorAll('[data-terp="field"]')).map((field) => {
      const label = field.querySelector('[data-terp="field-label-text"]')!.getBoundingClientRect();
      const control = field.querySelector("input, select")!.getBoundingClientRect();
      return {
        labelBottom: label.bottom,
        labelTop: label.top,
        controlTop: control.top,
        controlHeight: control.height,
      };
    }),
  );
  expect(fields).toHaveLength(6);
  for (const row of [fields.slice(0, 3), fields.slice(3, 6)]) {
    // And the same HEIGHT: a field with no hint shares a line with one that has one, and its
    // body was stretched to that line with its control inside it, half again as tall.
    const heights = row.map((field) => field.controlHeight);
    expect(Math.max(...heights) - Math.min(...heights), "no control stretched to its line").toBeLessThan(
      0.5,
    );
    const tops = row.map((field) => field.controlTop);
    expect(Math.max(...tops) - Math.min(...tops), "every control in a row on one line").toBeLessThan(
      0.5,
    );
    for (const field of row) {
      // var(--space-1) from label to control, the field's own gap, whatever the grid's is.
      expect(
        field.controlTop - field.labelBottom,
        "each label directly above its control",
      ).toBeCloseTo(4, 0);
    }
  }
  // The wrapped label really is taller, or the alignment above proves nothing.
  const heights = fields.slice(0, 3).map((field) => field.labelBottom - field.labelTop);
  expect(Math.max(...heights)).toBeGreaterThan(Math.min(...heights) * 1.5);
});

test("every crumb in the trail sits on one baseline, leaf included", async ({ page }) => {
  // Text boxes differ with type size. A zero-height inline block sits exactly
  // on the text baseline, so a change back to centring the boxes fails here.
  await page.goto("/?theme=midday&only=page-header-bare");
  await page.locator('[data-terp="page-title"]').waitFor({ state: "visible" });
  await page.evaluate(() => document.fonts.ready);
  const baselines = await page.locator('[data-terp="breadcrumbs"] :is(a, h1)').evaluateAll(
    (nodes) => nodes.map((node) => {
      const probe = document.createElement("span");
      probe.style.display = "inline-block";
      node.append(probe);
      const baseline = probe.getBoundingClientRect().top;
      probe.remove();
      return baseline;
    }),
  );
  expect(baselines).toHaveLength(2);
  expect(baselines[1]).toEqual(baselines[0]);

  // A compact house style can still request the original single-size trail.
  await page.addStyleTag({ content: ":root { --page-title-size: var(--font-size-sm); }" });
  const [ancestor, leaf] = await textRows(page, [
    '[data-terp="breadcrumbs"] li a',
    '[data-terp="page-title"]',
  ]);
  expect(ancestor, "the specimen should render an ancestor crumb").not.toBeNull();
  expect(leaf, "the specimen should render the trail's leaf").not.toBeNull();
  expect(leaf, "the h1 leaf must sit on its ancestors' baseline").toEqual(ancestor);

  // The same rule, on the trail that is not a page title: three levels, a span leaf, no
  // heading anywhere. Both spellings of the leaf go through breadcrumbs-current's own
  // inherited line box, so a fix that only reached the h1 would pass the case above.
  await page.goto("/?theme=midday&only=breadcrumbs");
  await page.locator('[data-terp="breadcrumbs-current"]').waitFor({ state: "visible" });
  const [first, middle, current] = await textRows(page, [
    '[data-terp="breadcrumbs"] li:nth-child(1) a',
    '[data-terp="breadcrumbs"] li:nth-child(2) a',
    '[data-terp="breadcrumbs-current"]',
  ]);
  expect(first, "the specimen should render three levels").not.toBeNull();
  expect(middle, "the specimen should render three levels").toEqual(first);
  expect(current, "the current crumb must sit on the trail's baseline").toEqual(first);
});

/** The left edge of every element matching `selector`, rounded to the pixel. */
async function leftEdges(page: import("@playwright/test").Page, selector: string) {
  return page.evaluate(
    (css) =>
      [...document.querySelectorAll(css)].map((el) =>
        Math.round(el.getBoundingClientRect().left),
      ),
    selector,
  );
}

/** Every detail list on the page, with its rows' measured boxes. */
async function detailLists(page: import("@playwright/test").Page) {
  return page.evaluate(() => {
    const box = (el: Element) => {
      const rect = el.getBoundingClientRect();
      return { left: Math.round(rect.left), width: Math.round(rect.width) };
    };
    return [...document.querySelectorAll('[data-terp="detail-list"]')].map((list) => ({
      box: box(list),
      rows: [...list.querySelectorAll('[data-terp="detail-list-row"]')].map((row) => ({
        full: row.getAttribute("data-full") === "true",
        display: getComputedStyle(row).display,
        term: box(row.querySelector('[data-terp="detail-list-term"]')!),
        value: box(row.querySelector('[data-terp="detail-list-value"]')!),
      })),
    }));
  });
}

test("a field row puts every control on one line, hint or no hint", async ({ page }) => {
  // The defect this closes, and the reason it needs measuring rather than picturing: a field
  // is as tall as its label, its control AND whatever it has to say, so a flex row can line
  // up one EDGE of it and never the band in the middle. `align="end"` lined up the bottoms,
  // which is the messages -- so the one field carrying a hint lifted its own control above
  // its neighbours', and a bare action button sank to the depth of the longest error on the
  // row. Measured at 44px on the three-field row this specimen is drawn from.
  //
  // Asserted as equality across the row rather than against pixel values, because the
  // numbers are whatever the type scale says this week and the CONTRACT is that they agree.
  // Both specimens are walked: one with a hint on the last field, one with a field carrying
  // a hint AND an error, which is the case that decides whether the messages share a line.
  for (const only of ["field-row", "field-row-messages"]) {
    await page.goto(`/?theme=midday&only=${only}`);
    await page.locator('[data-terp="field-row"]').waitFor({ state: "visible" });
    const row = await page.evaluate(() => {
      const top = (el: Element) => Math.round(el.getBoundingClientRect().top);
      const root = document.querySelector('[data-terp="field-row"]')!;
      return {
        labels: [...root.querySelectorAll('[data-terp="field-label-text"]')].map(top),
        controls: [...root.querySelectorAll('[data-terp="input"]')].map(top),
        button: top(root.querySelector('[data-terp="button"]')!),
        messages: [...root.querySelectorAll('[data-terp="field-messages"]')].map(top),
        hasHintAndError:
          root.querySelector('[data-terp="field-messages"] [data-terp="field-hint"]') !== null &&
          root.querySelector('[data-terp="field-messages"] [data-terp="field-error"]') !== null,
      };
    });

    expect(row.controls.length, `${only}: more than one control, or there is no row`).toBeGreaterThan(1);
    expect(
      new Set(row.labels).size,
      `${only}: every label starts on one line`,
    ).toBe(1);
    expect(
      new Set(row.controls).size,
      `${only}: every control starts on one line`,
    ).toBe(1);
    // The half a `align="start"` row would still fail: an action with no label of its own
    // must sit on the CONTROL line, not up level with the labels.
    expect(row.button, `${only}: the action sits on the control line`).toBe(row.controls[0]);
    // And the messages hang BELOW the controls rather than displacing them, which is the
    // direction that makes the row stable as a hint appears and disappears.
    expect(row.messages.length, `${only}: something has something to say`).toBeGreaterThan(0);
    for (const message of row.messages) {
      expect(message, `${only}: messages hang below the controls`).toBeGreaterThan(
        row.controls[0]!,
      );
    }
  }
});

test("a field row's messages share one line when a field has two of them", async ({ page }) => {
  // The envelope, measured. A hint and an error as two loose spans would take two of the
  // row's three tracks -- so a field with both would push its own messages line down and
  // every other field's control with it. In one box they stack inside the third line, and
  // the proof is that the box starts where a single-message box would.
  await page.goto("/?theme=midday&only=field-row-messages");
  await page.locator('[data-terp="field-messages"]').first().waitFor({ state: "visible" });
  const seen = await page.evaluate(() => {
    const box = document.querySelector('[data-terp="field-messages"]')!;
    const rect = box.getBoundingClientRect();
    const spans = [...box.children].map((el) => Math.round(el.getBoundingClientRect().top));
    return { count: box.children.length, top: Math.round(rect.top), spans };
  });
  expect(seen.count, "one envelope holds both messages").toBe(2);
  expect(
    seen.spans[1]!,
    "and they stack inside it rather than overlapping",
  ).toBeGreaterThan(seen.spans[0]!);
  expect(seen.spans[0]!, "the first message opens the envelope").toBe(seen.top);
});

test("a full row spans the list while its neighbours keep the shared column", async ({ page }) => {
  // The two halves of `full`, and the second is the one a baseline cannot state: a
  // display: contents box generates no box, so `grid-column` on it is DROPPED — the row would
  // stay in the label track and the span would silently not happen. What proves it happened is
  // that the wide value starts where its LABEL starts and runs the width of the list, while the
  // pairs above and below it still start in the value track.
  //
  // Over BOTH shapes that make a row a contents box, which is a regression test rather than
  // thoroughness: the first version of these two additions un-contents-ed the full row in a
  // rule of its own, and that rule tied with the auto list's contents rule and lost to source
  // order — so `full` did nothing at all in an auto list, at any width, and the aligned
  // specimen alone said everything was fine. The sheet says it with an exclusion now, and this
  // walks every list in both specimens.
  for (const only of ["detail-list-full", "detail-list-auto"]) {
    await page.goto(`/?theme=midday&only=${only}`);
    await page.locator('[data-terp="detail-list"]').first().waitFor({ state: "visible" });
    const lists = await detailLists(page);
    expect(lists.length, `${only} should render at least one list`).toBeGreaterThan(0);

    for (const list of lists) {
      const full = list.rows.filter((row) => row.full);
      const paired = list.rows.filter((row) => !row.full);
      expect(full, `${only}: each list carries exactly one full row`).toHaveLength(1);
      expect(paired.length, `${only}: and pairs beside it`).toBeGreaterThan(1);

      // A grid item, never a contents box — the property the span depends on, read back rather
      // than assumed from the selector.
      expect(full[0]!.display, `${only}: a full row must generate a box`).not.toBe("contents");

      // Label above value, both at the list's own left edge, and the value as wide as the list.
      // Not "wider than a normal value" — the width itself, or a span of two tracks out of four
      // would pass.
      expect(full[0]!.term.left, `${only}: the full label starts the row`).toBe(list.box.left);
      expect(full[0]!.value.left, `${only}: the full value starts the row`).toBe(list.box.left);
      expect(full[0]!.value.width, `${only}: the full value spans the list`).toBe(list.box.width);

      // The neighbours are untouched, which is the half that says `full` is a row property
      // rather than a list one: their values still sit in a value track, off the left edge.
      const trackLefts = new Set(paired.map((row) => row.value.left));
      expect(
        [...trackLefts].every((left) => left > list.box.left),
        `${only}: every ordinary pair keeps its label column`,
      ).toBe(true);
    }
  }
});

test("an aligned pair sits on one baseline, at either column count", async ({ page }) => {
  // The property a re-recorded baseline cannot STATE. A 4px shift between a label and its
  // value is visible in a picture and invisible in a review of one: nothing about the new
  // screenshot says whether the offset it holds was intended, so the sheet could go back to
  // grid's default `stretch` and the only evidence would be a moved PNG that somebody has to
  // notice is wrong.
  //
  // The defect it pins: an aligned row is a `display: contents` box, so the dt and the dd are
  // separate grid items. Stretched, both boxes start at the row's top and each text sits at
  // the top of its own line box -- and the term's line box is shorter, because the term is a
  // type step smaller. So the label rendered ABOVE the value it labels, on every row.
  //
  // Measured with a probe rather than with the boxes, and the distinction is the test: under
  // `align-items: baseline` the two BOXES no longer share a top (the browser pushes the
  // smaller one down, which is the mechanism), so comparing rects would assert the mechanism
  // and not the outcome. A zero-height inline-block with `vertical-align: baseline` sits with
  // its bottom edge exactly on the line's baseline, which is the thing a reader sees.
  for (const only of ["detail-list-aligned", "detail-list-two-column"]) {
    await page.goto(`/?theme=midday&only=${only}`);
    await page.locator('[data-terp="detail-list"]').first().waitFor({ state: "visible" });
    const rows = await page.evaluate(() => {
      const baselineOf = (el: Element) => {
        const probe = document.createElement("span");
        probe.style.cssText =
          "display:inline-block;width:0;height:0;vertical-align:baseline";
        el.insertBefore(probe, el.firstChild);
        const bottom = probe.getBoundingClientRect().bottom;
        probe.remove();
        return Math.round(bottom);
      };
      return [...document.querySelectorAll('[data-terp="detail-list-row"]')].map((row) => ({
        label: row.querySelector('[data-terp="detail-list-term"]')!.textContent,
        term: baselineOf(row.querySelector('[data-terp="detail-list-term"]')!),
        value: baselineOf(row.querySelector('[data-terp="detail-list-value"]')!),
      }));
    });

    expect(rows.length, `${only} should render pairs`).toBeGreaterThan(1);
    for (const row of rows) {
      expect(row.term, `${only}: "${row.label}" and its value share a baseline`).toBe(row.value);
    }
    // And the pair is a pair rather than one line: two rows on one baseline would satisfy
    // every assertion above and mean the list had collapsed.
    expect(
      new Set(rows.map((row) => row.term)).size,
      `${only}: rows keep their own lines`,
    ).toBeGreaterThan(1);
  }
});

test("a group puts every list's values on one line, and a plain stack does not", async ({
  page,
}) => {
  // Both directions out of one specimen, which is why it renders the same three sections twice.
  // The DEFECT: stacked plainly, each list measures its own label column, so three sections
  // whose labels differ in width put their values on three different vertical lines. Nothing is
  // wrong by any single list's rules, which is exactly why no test could see it before this one.
  // The FIX: inside a group the lists subgrid into the group's tracks, so there is one line.
  await page.goto("/?theme=midday&only=detail-list-group");
  await page.locator('[data-terp="detail-list-group"]').waitFor({ state: "visible" });

  const grouped = await leftEdges(
    page,
    '[data-terp="detail-list-group"] [data-terp="detail-list-value"]',
  );
  const stacked = await leftEdges(
    page,
    '[data-specimen="detail-list-group"] [data-terp="stack"] [data-terp="detail-list-value"]',
  );
  expect(grouped.length, "the group should hold every section's values").toBeGreaterThan(4);
  expect(stacked.length, "and the plain stack the same number").toBe(grouped.length);

  expect(new Set(grouped).size, "one measure across every list in the group").toBe(1);
  expect(
    new Set(stacked).size,
    "and the picture is only worth having while the plain stack still disagrees",
  ).toBeGreaterThan(1);
});

test("an auto list takes its pair count from its container, not from the viewport", async ({
  page,
}) => {
  // One viewport, three container widths, three answers — which is the whole claim, and the one
  // the closed counts cannot make: at the lane's pinned 1280 a `columns={2}` list is two pairs
  // in every box it lands in.
  //
  // Track counts rather than pixel positions, because the number of tracks IS the behaviour: a
  // pair is two tracks, so four means two pairs. And the overflow check is not decoration — with
  // both floors capped at 100% instead of a share, a pair's floors summed past the container and
  // the list scrolled sideways, measured at 120px.
  await page.goto("/?theme=midday&only=detail-list-auto");
  await page.locator('[data-terp="detail-list"]').first().waitFor({ state: "visible" });
  const lists = await page.evaluate(() =>
    [...document.querySelectorAll('[data-terp="detail-list"][data-columns="auto"]')].map(
      (list) => ({
        container: Math.round(list.parentElement!.getBoundingClientRect().width),
        tracks: getComputedStyle(list).gridTemplateColumns.split(" ").length,
        overflows: list.scrollWidth > list.clientWidth,
      }),
    ),
  );
  expect(lists.length, "the specimen renders one list per container width").toBe(3);
  // Descending container widths, so the pair counts must be non-increasing and must actually
  // step down somewhere — three equal counts would pass a "follows the container" claim that
  // the component was not making.
  const [wide, mid, narrow] = lists;
  expect(wide!.container).toBeGreaterThan(mid!.container);
  expect(mid!.container).toBeGreaterThan(narrow!.container);
  expect(wide!.tracks / 2, "the widest box holds more than one pair").toBeGreaterThan(1);
  expect(mid!.tracks).toBeLessThanOrEqual(wide!.tracks);
  expect(narrow!.tracks / 2, "the narrowest box holds exactly one").toBe(1);
  for (const list of lists) {
    expect(list.overflows, `a ${list.container}px container must not scroll sideways`).toBe(false);
  }
});

test("the sequence bar pins to the column's bottom and comes to rest on the same line", async ({
  page,
}) => {
  // The bar's whole claim is a POSITION, and no element screenshot can hold the moving half of
  // it. The specimen's box is the bar's scroll container (see app-shell-sequence), so both
  // halves are measured here against one shell: scrolled to the top, the column runs on below
  // the box and the bar is pinned to the box's bottom edge; scrolled to the end, it rests at
  // the bottom of main — the same line, which is what puts "next" in one place for a short page
  // and a long one alike.
  await page.goto("/?theme=light&only=app-shell-sequence");
  await page.locator('[data-terp="page-sequence"]').waitFor({ state: "visible" });
  const measure = () =>
    page.evaluate(() => {
      const edges = (selector: string) => {
        const { top, bottom, left, right } = document.querySelector(selector)!.getBoundingClientRect();
        return { top, bottom, left, right };
      };
      const box = document.querySelector('[data-testid="sequence-scroller"]')!;
      const frame = box.getBoundingClientRect();
      return {
        bar: edges('[data-terp="page-sequence"]'),
        main: edges('[data-terp="appshell-main"]'),
        page: edges('[data-terp="page"]'),
        band: edges('[data-terp="page-header"]'),
        visibleBottom: frame.top + box.clientTop + box.clientHeight,
      };
    });

  const pinned = await measure();
  expect(pinned.main.bottom, "the column runs on below the box").toBeGreaterThan(pinned.visibleBottom);
  expect(pinned.bar.bottom).toBeCloseTo(pinned.visibleBottom, 0);
  // The bleed: the bar reaches the column's edges, as the band at the top does.
  expect(pinned.bar.left).toBeCloseTo(pinned.main.left, 0);
  expect(pinned.bar.right).toBeCloseTo(pinned.main.right, 0);
  expect(pinned.bar.left).toBeCloseTo(pinned.band.left, 0);

  await page.getByTestId("sequence-scroller").evaluate((box) => {
    box.scrollTop = box.scrollHeight;
  });
  const resting = await measure();
  // At rest on main's bottom edge, not after the body: the page took the free height, which is
  // the flex-grow a short page needs or the bar would sit wherever its content ended.
  expect(resting.bar.bottom).toBeCloseTo(resting.main.bottom, 0);
  expect(resting.bar.top - resting.page.bottom, "one section gap above the bar").toBeCloseTo(24, 0);
});

test("only a page with a sequence changes main's layout and the document's scroll padding", async ({
  page,
}) => {
  // The :has() scope is the promise that the bar changes nothing for any other page: main has
  // been a block since the shell was written, and every shell specimen was recorded against it.
  const mainDisplay = () =>
    page.evaluate(
      () => getComputedStyle(document.querySelector('[data-terp="appshell-main"]')!).display,
    );
  // The document's bottom scroll padding is the same promise for focus: a focused control is
  // scrolled clear of a bar that is there, and nothing is reserved where there is none.
  const scrollPadding = () =>
    page.evaluate(() => getComputedStyle(document.documentElement).scrollPaddingBottom);
  await page.goto("/?theme=light&only=app-shell");
  await page.locator('[data-terp="appshell-main"]').waitFor({ state: "visible" });
  expect(await mainDisplay()).toBe("block");
  expect(await scrollPadding()).toBe("auto");
  await page.goto("/?theme=light&only=app-shell-sequence");
  await page.locator('[data-terp="page-sequence"]').waitFor({ state: "visible" });
  expect(await mainDisplay()).toBe("flex");
  // 2.25rem of control, 2 x 0.5rem of padding and a 1px border, at a 16px root.
  expect(await scrollPadding()).toBe("53px");
});

test("every track template keeps its proportions on a desk and gives up its tracks on a phone", async ({
  page,
}) => {
  // A template's whole claim over a fixed count is the collapse (ADR 0169 §2), and a baseline
  // shows the picture without saying which rule drew it: these are the resolved tracks.
  const tracks = () =>
    page.evaluate(() =>
      [...document.querySelectorAll('[data-terp="grid"][data-template]')].map((grid) => ({
        template: grid.getAttribute("data-template"),
        widths: getComputedStyle(grid).gridTemplateColumns.split(" ").map(parseFloat),
      })),
    );
  await page.goto("/?theme=midday&only=grid-templates");
  await page.locator('[data-terp="grid"][data-template]').first().waitFor({ state: "visible" });
  const desk = await tracks();
  expect(desk.map(({ template }) => template)).toEqual(["2:1", "1:2", "3:1", "1:1", "1:1:1", "1:1:1:1"]);
  for (const { template, widths } of desk) {
    const shares = template!.split(":").map(Number);
    expect(widths, `${template} keeps one track per share`).toHaveLength(shares.length);
    // Each track's width over the first's is its share over the first's, to the pixel; the
    // gap is outside the tracks, so the ratio holds exactly.
    for (const [index, share] of shares.entries()) {
      expect(widths[index]! / widths[0]!, `${template}, track ${index + 1}`).toBeCloseTo(
        share / shares[0]!,
        1,
      );
    }
  }
  await page.setViewportSize({ width: 420, height: 900 });
  await page.goto("/?theme=midday&only=grid-templates-narrow");
  await page.locator('[data-terp="grid"][data-template]').first().waitFor({ state: "visible" });
  const phone = await tracks();
  for (const { template, widths } of phone) {
    expect(widths, `${template} on a phone`).toHaveLength(template === "1:1:1:1" ? 2 : 1);
  }
});

test("the summary band bleeds to the column, flush under the title band", async ({ page }) => {
  // The bleed is a position, and a negative margin whose sign disagrees with the padding beside
  // it is exactly the drift a picture can hide under the band's own fill. Measured against the
  // title band, which is the line both bands promise to share.
  await page.goto("/?theme=midday&only=app-shell-summary");
  await page.locator('[data-terp="page-summary"]').waitFor({ state: "visible" });
  const edges = await page.evaluate(() => {
    const box = (selector: string) => {
      const { top, bottom, left, right } = document.querySelector(selector)!.getBoundingClientRect();
      return { top, bottom, left, right };
    };
    return {
      band: box('[data-terp="page-header"]'),
      summary: box('[data-terp="page-summary"]'),
      main: box('[data-terp="appshell-main"]'),
    };
  });
  expect(edges.summary.left).toBeCloseTo(edges.main.left, 0);
  expect(edges.summary.right).toBeCloseTo(edges.main.right, 0);
  expect(edges.summary.left).toBeCloseTo(edges.band.left, 0);
  expect(edges.summary.top, "flush against the title band's border").toBeCloseTo(edges.band.bottom, 0);
});

test("a page's sections stand a step further apart than the blocks inside one", async ({ page }) => {
  // ADR 0174. A picture shows the room but not which rule made it, and the regression worth
  // catching is the two becoming equal again: the page's gap back at the grid's, or a grid
  // widened to the page's. The dashboard has a section of two charts between the summary band
  // and the table; its phone frame stacks those charts on the same axis as the sections, which
  // is where the two gaps are easiest to confuse.
  for (const { id, viewport } of [
    { id: "dashboard-shape", viewport: { width: 1280, height: 900 } },
    { id: "dashboard-shape-narrow", viewport: { width: 420, height: 900 } },
  ]) {
    await page.setViewportSize(viewport);
    await page.goto(`/?theme=midday&only=${id}`);
    await page.locator('[data-terp="trend-chart"]').waitFor({ state: "visible" });
    const gaps = await page.evaluate(() => {
      const box = (element: Element) => element.getBoundingClientRect();
      const summary = box(document.querySelector('[data-terp="page-summary"]')!);
      const grid = document.querySelector('[data-terp="page"] > [data-terp="grid"]')!;
      const [first, second] = [...grid.children].map(box);
      const table = document.querySelector('[data-terp="page"] > [data-terp="dataview"]');
      return {
        afterSummary: box(grid).top - summary.bottom,
        beforeTable: table === null ? null : box(table).top - box(grid).bottom,
        // Side by side on the desktop, stacked on the phone: whichever axis the grid used.
        inside: first!.right <= second!.left ? second!.left - first!.right : second!.top - first!.bottom,
      };
    });
    expect(gaps.afterSummary, `${id}: the summary band to the next section`).toBeCloseTo(24, 0);
    if (gaps.beforeTable !== null) {
      expect(gaps.beforeTable, `${id}: the charts to the table`).toBeCloseTo(24, 0);
    }
    expect(gaps.inside, `${id}: the two charts of one section`).toBeCloseTo(16, 0);
  }
});

for (const { id, width, theme, section, ink } of [
  { id: "app-shell-summary", width: 1280, theme: "midday", section: "dataview", ink: "rgb(20, 50, 89)" },
  { id: "app-shell-summary-narrow", width: 390, theme: "night", section: "card", ink: "rgb(220, 236, 255)" },
]) {
  test(`page hierarchy follows the house style at ${width}px in ${theme}`, async ({ page }) => {
    await page.setViewportSize({ width, height: 900 });
    await page.goto(`/?theme=${theme}&only=${id}`);
    const frame = page.locator('[data-terp="page"]');
    const title = frame.getByRole("heading", { level: 1 });
    const summary = frame.locator('[data-terp="page-summary"]');
    const body = frame.locator(`:scope > [data-terp="${section}"]`);
    const band = frame.locator('[data-terp="page-header"]');
    const parent = band.getByRole("link", { name: "Sync definitions" });
    await expect(title).toHaveCSS("font-size", "24px");
    const editorial = REFERENCE_DIRECTIONS.find(direction => direction.id === "editorial")!;
    await page.addStyleTag({ content: `
      ${directionSheet(editorial)}
      [data-theme="${theme}"] { --color-fg-default: ${ink}; }
    ` });
    await expect(title).toHaveCSS("font-size", width === 390 ? "14px" : "24px");
    expect(await title.evaluate(node => node.scrollWidth)).toBe(await title.evaluate(node => node.clientWidth));
    await expect(title).toHaveCSS("color", ink);
    await expect(parent).toHaveCSS("font-size", "14px");
    const [headerBox, summaryBox, bodyBox] = await Promise.all([
      band.boundingBox(), summary.boundingBox(), body.boundingBox(),
    ]);
    expect(summaryBox!.y - (headerBox!.y + headerBox!.height)).toBeCloseTo(0, 0);
    expect(bodyBox!.y - (summaryBox!.y + summaryBox!.height)).toBeCloseTo(32, 0);
  });
}

test("a zero section gap keeps the summary aligned with both edges of the header", async ({ page }) => {
  await page.goto("/?theme=midday&only=app-shell-summary");
  await page.addStyleTag({ content: ":root { --page-section-gap: 0; }" });
  const band = page.locator('[data-terp="page-header"]');
  const summary = page.locator('[data-terp="page-summary"]');
  await expect(summary).toBeVisible();
  const [headerBox, summaryBox] = await Promise.all([band.boundingBox(), summary.boundingBox()]);
  expect(summaryBox!.x).toBeCloseTo(headerBox!.x, 0);
  expect(summaryBox!.width).toBeCloseTo(headerBox!.width, 0);
  expect(summaryBox!.y).toBeCloseTo(headerBox!.y + headerBox!.height, 0);
});

test("summary figures wrap within the phone gutter without clipping focus or text", async ({ page }) => {
  for (const width of [320, 390]) {
    await page.setViewportSize({ width, height: 900 });
    await page.goto("/?theme=midday&only=stat-group-headline-narrow");
    const group = page.locator('[data-terp="stat-group"]');
    await expect(group).toBeVisible();
    const geometry = await group.evaluate((element) => {
      const area = element.getBoundingClientRect();
      const bounds = Array.from(element.children, (figure) => figure.getBoundingClientRect());
      return {
        fits: bounds.every((b) => b.left >= area.left && b.right <= area.right + 1),
        rows: new Set(bounds.map((b) => b.top)).size,
        count: bounds.length,
        overflow: getComputedStyle(element).overflowX,
      };
    });
    expect(geometry.fits).toBe(true);
    expect(geometry.overflow).toBe("visible");
    expect(geometry.rows).toBeGreaterThan(1);
    expect(geometry.rows).toBeLessThan(geometry.count);
  }
});

test("a ruled grid of facts drops the rule before a row's first cell and above its first row", async ({
  page,
}) => {
  // The ruled grid draws its rules from the cells and lets the list's overflow clip the ones
  // that fall outside it (ADR 0169 §5), so "no rule at a row's start, none above the first row"
  // is a position against the list's own box. Seven facts at the desk width: five in the first
  // row, two in the second.
  await page.goto("/?theme=midday&only=detail-list-grid");
  await page.locator('[data-terp="detail-list"][data-layout="grid"]').waitFor({ state: "visible" });
  const cells = await page.evaluate(() => {
    const list = document.querySelector('[data-terp="detail-list"][data-layout="grid"]')!;
    const edge = list.getBoundingClientRect();
    return {
      overflow: getComputedStyle(list).overflowX,
      columns: getComputedStyle(list).gridTemplateColumns.split(" ").length,
      cells: [...list.querySelectorAll(':scope > [data-terp="detail-list-row"]')].map((cell) => {
        const box = cell.getBoundingClientRect();
        return { ruleBefore: box.left - 1 >= edge.left, ruleAbove: box.top - 1 >= edge.top };
      }),
      room:
        list.querySelector('[data-terp="detail-list-term"]')!.getBoundingClientRect().left - edge.left,
    };
  });
  expect(cells.overflow).toBe("hidden");
  expect(cells.columns).toBe(5);
  expect(cells.cells.map(({ ruleBefore }) => ruleBefore)).toEqual([
    false, true, true, true, true, false, true,
  ]);
  expect(cells.cells.map(({ ruleAbove }) => ruleAbove)).toEqual([
    false, false, false, false, false, true, true,
  ]);
  // A focus ring inside the first column keeps its side: 6px of room inside the clip.
  expect(cells.room).toBeGreaterThanOrEqual(6);
});

test("a chart's axis labels sit on their gridlines, and a column's label under its column", async ({
  page,
}) => {
  // The labels have no positions of their own -- three ticks in two equal steps, laid out by
  // space-between, the ends pulled half a line out -- so whether each stands on its line is a
  // measurement, not something the markup says.
  await page.goto("/?theme=midday&only=trend-chart-line");
  await page.locator('[data-terp="chart-axis"]').waitFor({ state: "visible" });
  const axis = await page.evaluate(() => {
    const plot = document.querySelector('[data-terp="chart-plot"]')!.getBoundingClientRect();
    const labels = [...document.querySelectorAll('[data-terp="chart-axis"] > span')].map((label) => {
      const box = label.getBoundingClientRect();
      return box.top + box.height / 2;
    });
    return { lines: [plot.top, plot.top + plot.height / 2, plot.bottom], labels };
  });
  axis.labels.forEach((centre, index) => {
    expect(Math.abs(centre - axis.lines[index]!), `tick ${index + 1}`).toBeLessThanOrEqual(2);
  });

  await page.goto("/?theme=midday&only=trend-chart-columns");
  await page.locator('[data-terp="trend-chart-column"]').first().waitFor({ state: "visible" });
  const columns = await page.evaluate(() => {
    const centre = (element: Element) => {
      const box = element.getBoundingClientRect();
      return box.left + box.width / 2;
    };
    const bars = [...document.querySelectorAll('[data-terp="trend-chart-column"]')].map(centre);
    const labels = [...document.querySelectorAll('[data-terp="chart-labels"] > span')].map(centre);
    return { bars, labels };
  });
  expect(columns.labels).toHaveLength(columns.bars.length);
  columns.labels.forEach((centre, index) => {
    expect(Math.abs(centre - columns.bars[index]!), `column ${index + 1}`).toBeLessThanOrEqual(2);
  });
});

test("the summary headline emphasises its value and shares the other figures' surface", async ({ page }) => {
  await page.goto("/?theme=midday&only=stat-group-headline");
  const headline = page.locator('[data-terp="stat"][data-headline]');
  await expect(headline).toBeVisible();
  const figure = await headline.evaluate((el) => {
    const value = (stat: Element) => getComputedStyle(stat.querySelector('[data-terp="stat-value"]')!);
    return {
      background: getComputedStyle(el).backgroundColor,
      shadow: getComputedStyle(el).boxShadow,
      value: value(el).color,
      neighbour: value(el.nextElementSibling!).color,
    };
  });
  expect(figure.background).toBe("rgba(0, 0, 0, 0)");
  expect(figure.shadow).toBe("none");
  expect(figure.value).not.toBe(figure.neighbour);
});

test("a line's labels stand at its first, middle and last points", async ({ page }) => {
  // The labels have no position of their own: space-between puts them at the plot's ends and
  // centre, which is where the first and last points are, and the middle one only when the count
  // is odd. Measured, because a middle label off its point is one place in a picture.
  await page.goto("/?theme=midday&only=trend-chart-so-far");
  await page.locator('[data-terp="chart-plot"]').waitFor({ state: "visible" });
  const geometry = await page.evaluate(() => {
    const plot = document.querySelector('[data-terp="chart-plot"]')!.getBoundingClientRect();
    const textBox = (element: Element) => {
      const range = document.createRange();
      range.selectNodeContents(element);
      return range.getBoundingClientRect();
    };
    const labels = [...document.querySelectorAll('[data-terp="chart-labels"] > span')].map((label) => {
      const box = textBox(label);
      return { text: label.textContent, left: box.left, right: box.right, centre: box.left + box.width / 2 };
    });
    return { plot: { left: plot.left, right: plot.right, centre: plot.left + plot.width / 2 }, labels };
  });
  // Thirty points across the plot, so the middle is the fifteenth and a half: no middle label.
  expect(geometry.labels.map(({ text }) => text)).toEqual(["Day 1", "Day 30"]);
  expect(geometry.labels[0]!.left).toBeCloseTo(geometry.plot.left, 0);
  expect(geometry.labels[1]!.right).toBeCloseTo(geometry.plot.right, 0);
});

test("a column's printed label stands centred under it, uncut, however narrow the band", async ({ page }) => {
  // Fourteen columns at a phone's width make a band narrower than "14 Jan": the label overflows
  // its slot to both sides instead of being clipped to it and pushed off centre.
  await page.setViewportSize({ width: 420, height: 900 });
  await page.goto("/?theme=midday&only=trend-chart-columns-narrow");
  await page.locator('[data-terp="trend-chart-column"]').first().waitFor({ state: "visible" });
  const labels = await page.evaluate(() => {
    const columns = [...document.querySelectorAll('[data-terp="trend-chart-column"]')].map((column) => {
      const box = column.getBoundingClientRect();
      return box.left + box.width / 2;
    });
    return [...document.querySelectorAll('[data-terp="chart-labels"] > span')]
      .map((slot, index) => ({ slot, index }))
      .filter(({ slot }) => slot.getAttribute("data-quiet") !== "true")
      .map(({ slot, index }) => {
        const range = document.createRange();
        range.selectNodeContents(slot);
        const text = range.getBoundingClientRect();
        return {
          centre: text.left + text.width / 2,
          column: columns[index]!,
          textWidth: text.width,
          slotWidth: slot.getBoundingClientRect().width,
          overflow: getComputedStyle(slot).overflowX,
        };
      });
  });
  expect(labels).toHaveLength(3);
  // The case this is about: at least one printed label is wider than its band.
  expect(labels.some(({ textWidth, slotWidth }) => textWidth > slotWidth)).toBe(true);
  for (const label of labels) {
    expect(label.overflow).toBe("visible");
    expect(Math.abs(label.centre - label.column)).toBeLessThan(1);
  }
});

test("a bar chart's long names stop at a third of the chart, and every value stays inside it", async ({
  page,
}) => {
  // A table cell's max-inline-size does nothing in an automatic table layout, so the cap is on
  // the name, in units of the chart's width. Without it the longest name took the row and pushed
  // the values out of the tile.
  await page.setViewportSize({ width: 420, height: 900 });
  await page.goto("/?theme=midday&only=bar-chart-long-names");
  await page.locator('[data-terp="bar-chart-table"]').waitFor({ state: "visible" });
  const rows = await page.evaluate(() => {
    const chart = document.querySelector('[data-terp="bar-chart"]')!;
    const style = getComputedStyle(chart);
    const content = chart.getBoundingClientRect().width - parseFloat(style.paddingLeft) - parseFloat(style.paddingRight);
    const table = document.querySelector('[data-terp="bar-chart-table"]')!.getBoundingClientRect();
    return [...document.querySelectorAll('[data-terp="bar-chart-table"] tr')].map((row) => ({
      name: row.querySelector('[data-terp="bar-chart-name"]')!.getBoundingClientRect().width,
      bar: row.querySelector('[data-terp="bar-chart-bar"]')!.getBoundingClientRect().width,
      valueRight: row.querySelector('[data-terp="bar-chart-value"]')!.getBoundingClientRect().right,
      third: content / 3,
      tableRight: table.right,
    }));
  });
  for (const row of rows) {
    expect(row.name).toBeLessThanOrEqual(row.third + 0.5);
    expect(row.bar).toBeGreaterThan(40);
    expect(row.valueRight).toBeLessThanOrEqual(row.tableRight + 0.5);
  }
});

test("a point with no neighbour is drawn as a round dot", async ({ page }) => {
  // A polyline of one point is never stroked; the dot is a zero-length stroke with a round cap,
  // which the screenshot shows and this pins: the cap and the width are what make it visible.
  await page.goto("/?theme=midday&only=trend-chart-so-far");
  await page.locator('[data-terp="trend-chart-dot"]').first().waitFor({ state: "attached" });
  const dot = await page.evaluate(() => {
    const element = document.querySelector('[data-terp="trend-chart-dot"]:not([data-series])')!;
    const style = getComputedStyle(element);
    return { cap: style.strokeLinecap, width: parseFloat(style.strokeWidth), points: element.getAttribute("points") };
  });
  expect(dot.cap).toBe("round");
  expect(dot.width).toBeGreaterThanOrEqual(5);
  const [from, to] = dot.points!.split(" ");
  expect(from).toBe(to);
});

test("simple counts read inline while figures with supporting detail stack vertically", async ({ page }) => {
  await page.goto("/?theme=midday&only=dashboard-shape");
  const figures = page.locator('[data-terp="page-summary"] [data-terp="stat"]');
  await expect(figures.first()).toBeVisible();
  const positions = await figures.evaluateAll((elements) => elements.map((figure) => {
    const label = figure.querySelector('[data-terp="stat-label"]')!.getBoundingClientRect();
    const value = figure.querySelector('[data-terp="stat-value"]')!.getBoundingClientRect();
    const simple = figure.children.length === 2;
    return { simple, aligned: simple ? value.left >= label.right && value.top < label.bottom : value.top >= label.bottom };
  }));
  expect(positions.some((p) => p.simple)).toBe(true);
  expect(positions.some((p) => !p.simple)).toBe(true);
  expect(positions.every((p) => p.aligned)).toBe(true);
});

test("figures in plain and boxed cards share their host surface", async ({ page }) => {
  await page.goto("/?theme=midday&only=stat-in-card");
  const figures = page.locator('[data-terp="card"] [data-terp="stat"]');
  await expect(figures).toHaveCount(2);
  for (const figure of await figures.all()) {
    await expect(figure).toHaveCSS("border-top-width", "0px");
    await expect(figure).toHaveCSS("box-shadow", "none");
    await expect(figure).toHaveCSS("background-color", "rgba(0, 0, 0, 0)");
  }
});

test("search, view switch and view options share a height across densities and widths", async ({ page }) => {
  for (const only of ["dataview-full", "dataview-compact"]) {
    for (const width of [1280, 390, 320]) {
      await page.setViewportSize({ width, height: 900 });
      await page.goto(`/?theme=midday&only=${only}`);
      const toolbar = page.locator('[data-terp="dataview-toolbar"]');
      await expect(toolbar.locator("input")).toBeVisible();
      const heights = await toolbar.evaluate((el) =>
        [...el.querySelectorAll('input, [data-terp="dataview-toolbar-layout"], [data-terp="menu-trigger"]')]
          .map((control) => control.getBoundingClientRect().height),
      );
      expect(heights.length).toBeGreaterThanOrEqual(3);
      expect(new Set(heights).size).toBe(1);
      if (width <= 390) expect(heights[0]).toBeGreaterThanOrEqual(44);
    }
  }
});

test("shell subheaders leave equal padding above and below their content", async ({ page }) => {
  for (const width of [1280, 390]) {
    await page.setViewportSize({ width, height: 900 });
    await page.goto("/?theme=midday&only=app-shell-summary-narrow");
    const header = page.locator('[data-terp="page-header"]');
    await expect(header).toBeVisible();
    const [above, below] = await header.evaluate((el) => {
      const style = getComputedStyle(el);
      return [style.paddingBlockStart, style.paddingBlockEnd];
    });
    expect(above).toBe(below);
  }
});

test("an identifier in a narrow table stays one chip on one line", async ({ page }) => {
  await page.goto("/?theme=midday&only=dataview-code-narrow");
  await page.locator('[data-terp="dataview-table"] [data-terp="code"]').first().waitFor({ state: "visible" });
  const lines = await page.evaluate(() =>
    [...document.querySelectorAll('[data-terp="dataview-table"] td [data-terp="code"]')].map(
      (code) => code.getClientRects().length,
    ),
  );
  expect(lines).toEqual([1, 1, 1]);
});

test("a bar in a table cell takes the table's shorter measure, the same in every row", async ({ page }) => {
  // A 10rem bar made its column some 13rem wide whatever it was declared, and the columns
  // beside it wrapped their names to pay for it.
  await page.goto("/?theme=midday&only=dataview-code-narrow");
  await page.locator('[data-terp="dataview-table"] [data-terp="meter-bar"]').first().waitFor({ state: "visible" });
  const widths = await page.evaluate(() =>
    [...document.querySelectorAll('[data-terp="dataview-table"] td [data-terp="meter-bar"]')].map(
      (bar) => bar.getBoundingClientRect().width,
    ),
  );
  expect(widths).toHaveLength(3);
  for (const width of widths) {
    expect(width).toBeCloseTo(96, 0);
  }
});

test("a list of cards without figures keeps no figure row, and a card beside a full one does", async ({ page }) => {
  // The admin hub's areas sit under the figures they used to carry. Each card reserved a row
  // for a figure and a 10rem floor, so a row of bare cards ended in blank space; where no card
  // in the list has a figure, the row and the floor go, and the cards end with their text.
  await page.goto("/?theme=midday&only=admin-hub");
  await page.locator('[data-terp="proportion-bar"]').first().waitFor({ state: "visible" });
  const bare = await page.evaluate(() =>
    [...document.querySelectorAll('[data-terp="hubcard-body"]')].map((body) => {
      const description = body.querySelector('[data-terp="hubcard-description"]')!;
      return {
        height: body.getBoundingClientRect().height,
        stat: getComputedStyle(body.querySelector('[data-terp="hubcard-stat"]')!).display,
        // From the description's last line to the card's inner edge: the padding and no more.
        below:
          body.getBoundingClientRect().bottom -
          description.getBoundingClientRect().bottom -
          Number.parseFloat(getComputedStyle(body).paddingBottom),
      };
    }),
  );
  expect(bare).toHaveLength(4);
  for (const card of bare) {
    expect(card.stat).toBe("none");
    expect(card.height).toBeLessThan(160);
  }
  // The cards in the row still share one height, the tallest description's.
  expect(Math.max(...bare.map(({ height }) => height)) - Math.min(...bare.map(({ height }) => height))).toBeLessThanOrEqual(1);
  expect(Math.min(...bare.map(({ below }) => below))).toBeLessThanOrEqual(1);

  // Beside a card that does carry a figure, a bare card keeps its placeholder row, so the two
  // stay flush.
  await page.goto("/?theme=midday&only=hub-card-bare");
  await page.locator('[data-terp="hubcard-body"]').first().waitFor({ state: "visible" });
  const mixed = await page.evaluate(() =>
    [...document.querySelectorAll('[data-terp="hubcard-stat"]')].map(
      (stat) => getComputedStyle(stat).display,
    ),
  );
  expect(mixed).not.toContain("none");
});

test("a workspace's canvas takes every pixel the shell leaves below the band (ADR 0179)", async ({
  page,
}) => {
  // The screenshot shows a tall canvas; this says which rule made it tall. The canvas runs from
  // under the band to main's content edge, so it is the leftover height and not its 24rem floor,
  // and the svg inside it is the canvas's own size rather than its viewBox's ratio.
  await page.goto("/?theme=midday&only=workspace-page");
  await page.locator('[data-terp="canvas-host"]').waitFor({ state: "visible" });
  const geometry = await page.evaluate(() => {
    const rect = (selector: string) => document.querySelector(selector)!.getBoundingClientRect();
    const main = document.querySelector('[data-terp="appshell-main"]')!;
    const host = document.querySelector('[data-terp="canvas-host"]')!;
    const padding = parseFloat(getComputedStyle(main).paddingBlockEnd);
    return {
      mainContentBottom: rect('[data-terp="appshell-main"]').bottom - padding,
      mainDisplay: getComputedStyle(main).display,
      host: rect('[data-terp="canvas-host"]'),
      // The host's inner box, read rather than derived from its border, so a change of
      // hairline does not read as the canvas failing to fill.
      hostInner: { width: host.clientWidth, height: host.clientHeight },
      layer: rect('[data-terp="canvas-host-layer"]'),
      drawing: rect('[data-terp="canvas-host-layer"] > svg'),
      floor: parseFloat(getComputedStyle(document.documentElement).fontSize) * 24,
    };
  });
  expect(geometry.mainDisplay).toBe("flex");
  // Mutation: drop flex-grow from the workspace page, and the canvas stops at its floor.
  expect(geometry.host.bottom).toBeCloseTo(geometry.mainContentBottom, 0);
  expect(geometry.host.height).toBeGreaterThan(geometry.floor);
  // Mutation: drop the layer's inset, and it is as tall as its content rather than the host.
  expect(geometry.layer.height).toBeCloseTo(geometry.hostInner.height, 0);
  expect(geometry.layer.width).toBeCloseTo(geometry.hostInner.width, 0);
  // Mutation: drop the child's explicit size, and the svg is its viewBox's height, not the host's.
  expect(geometry.drawing.height).toBeCloseTo(geometry.hostInner.height, 0);
  expect(geometry.drawing.width).toBeCloseTo(geometry.hostInner.width, 0);
});

test("a page that is not a workspace keeps main a block (ADR 0179)", async ({ page }) => {
  // A page inside a shell, and an archetype that provides a slot of its own, so the :has() has
  // something to be wrong about: broadened to any page, it would make this main a flex column.
  await page.goto("/?theme=midday&only=app-shell-summary");
  await page.locator('[data-terp="appshell-main"] > [data-terp="page"]').waitFor({
    state: "visible",
  });
  const main = await page.locator('[data-terp="appshell-main"]').evaluate((element) => ({
    display: getComputedStyle(element).display,
    pages: element.querySelectorAll(':scope > [data-terp="page"]').length,
  }));
  expect(main.pages, "the specimen must hold an ordinary page in main").toBe(1);
  expect(main.display).toBe("block");
});

test("a workspace's canvas takes the full track in a measured shell (ADR 0179)", async ({
  page,
}) => {
  // The measure caps every body child but the bands, and a canvas is not read along a line.
  // The workspace specimen with the shell's attribute stamped at runtime, the same control the
  // measured-shell checks above use: nothing differs but the one input under test. 1920 wide so
  // the track is wider than the measure and the cap has something to bite.
  await page.setViewportSize({ width: 1920, height: 900 });
  await page.goto("/?theme=midday&only=workspace-page");
  await page.locator('[data-terp="canvas-host"]').waitFor({ state: "visible" });
  const widths = await page.evaluate(() => {
    document.querySelector('[data-terp="appshell"]')!.setAttribute("data-content-width", "measured");
    const article = document.querySelector('[data-terp="page"]')!;
    // A child with no exemption, so the cap is shown to apply in this tree at all.
    const probe = document.createElement("div");
    probe.setAttribute("data-terp", "stack");
    article.append(probe);
    const widths = {
      article: Math.round(article.getBoundingClientRect().width),
      host: Math.round(
        document.querySelector('[data-terp="canvas-host"]')!.getBoundingClientRect().width,
      ),
      probe: Math.round(probe.getBoundingClientRect().width),
    };
    probe.remove();
    return widths;
  });
  expect(widths.article).toBeGreaterThan(1280);
  expect(widths.probe, "the measure applies in this tree").toBe(1280);
  // Mutation: drop canvas-host from the measure's :not(), and the canvas stops at 1280.
  expect(widths.host).toBe(widths.article);
});

test("a scrollable workspace panel reserves space inside a wide or narrow host", async ({ page }) => {
  await page.goto("/?theme=midday&only=workspace-page");
  const host = page.locator('[data-terp="canvas-host"]');
  await host.waitFor();
  // WorkspacePage.test checks the component's named, focusable section. Probe its CSS
  // with passive, overflowing content so arrow keys must scroll the panel itself.
  await host.evaluate(element => {
    const panel = document.createElement("section");
    panel.dataset.terp = "canvas-host-panel";
    panel.tabIndex = 0;
    for (let i = 0; i < 100; i++) {
      const row = document.createElement("p");
      row.textContent = String(i);
      panel.append(row);
    }
    element.append(panel);
  });
  const panel = host.locator('[data-terp="canvas-host-panel"]');
  const layer = host.locator('[data-terp="canvas-host-layer"]');
  await panel.focus();
  await panel.press("ArrowDown");
  await expect.poll(() => panel.evaluate(element => element.scrollTop)).toBeGreaterThan(0);
  for (const dir of ["ltr", "rtl"]) {
    await host.evaluate((element, direction) => { element.setAttribute("dir", direction); }, dir);
    const wide = (await panel.boundingBox())!;
    const drawing = (await layer.boundingBox())!;
    const gap = dir === "rtl" ? drawing.x - (wide.x + wide.width) : wide.x - (drawing.x + drawing.width);
    expect(Math.abs(gap)).toBeLessThan(1);
    expect(Math.abs(wide.height - drawing.height)).toBeLessThan(1);
  }
  // Narrow the host alone to verify that the breakpoint follows the available canvas.
  await host.evaluate(element => { element.style.width = "30rem"; });
  const narrow = (await panel.boundingBox())!;
  const drawing = (await layer.boundingBox())!;
  expect(Math.abs(narrow.width - drawing.width)).toBeLessThan(1);
  expect(Math.abs(narrow.y - (drawing.y + drawing.height))).toBeLessThan(1);
});

test("a chart's hidden table takes no room on the page", async ({ page }) => {
  // The chart's words for screen readers are visually hidden. The rule shrinks a box to 1px,
  // and a table's width and height are minimums, so a hidden <table> kept its full size: placed
  // absolutely below the chart it stretched the document, a page whose content fitted could
  // scroll, and the shell's sticky sidebar scrolled away with it. Removing the hidden content
  // must not change how tall the document is.
  await page.goto("/?theme=midday&only=admin-hub");
  await page.locator('[data-terp="trend-chart"]').first().waitFor({ state: "visible" });
  const heights = await page.evaluate(() => {
    const scroll = () => document.documentElement.scrollHeight;
    const hidden = [...document.querySelectorAll('[data-terp="chart-table"]')];
    const boxes = hidden.map((element) => {
      const { width, height } = element.getBoundingClientRect();
      return { width, height };
    });
    const before = scroll();
    for (const element of hidden) element.remove();
    return { count: hidden.length, boxes, before, after: scroll() };
  });
  expect(heights.count).toBeGreaterThan(0);
  for (const box of heights.boxes) {
    expect(box.width).toBeLessThanOrEqual(1);
    expect(box.height).toBeLessThanOrEqual(1);
  }
  expect(heights.before).toBe(heights.after);
});

/** The resolved type and corner of the first element matching each selector. */
async function typeAndCorners(page: import("@playwright/test").Page, selectors: string[]) {
  return page.evaluate((list) => {
    const out: Record<string, { family: string; weight: string; corner: string } | null> = {};
    for (const css of list) {
      const element = document.querySelector(css);
      if (element === null) {
        out[css] = null;
        continue;
      }
      const style = getComputedStyle(element);
      out[css] = {
        family: style.fontFamily,
        weight: style.fontWeight,
        corner: style.borderTopLeftRadius,
      };
    }
    return out;
  }, selectors);
}

test("the type and shape roles resolve to the scale until a theme sets them, and each moves only its own readers (ADR 0223)", async ({
  page,
}) => {
  // A role is a reference to a scale step, so this is the one place where "nothing renders
  // differently" and "setting it reaches its readers" can both be read off the values the
  // browser resolved rather than off the sheet's text. A role written as a value rather than a
  // reference, a reader left on the step, or a role read by something it was not given to would
  // each leave the baselines unchanged and show here.
  //
  // The overrides go on <html> as inline custom properties, which outrank the token sheet's
  // :root exactly as an app's theme.css or a house style does.
  await page.goto("/?theme=midday");
  await page.locator("[data-specimen]").first().waitFor({ state: "visible" });
  const button = '[data-terp="button"]';
  const field = '[data-terp="input"]';
  const card = '[data-terp="card"]';
  const title = '[data-terp="card-title"]';
  const heading = '[data-terp="heading"]';
  const body = '[data-terp="text"]';
  const badge = '[data-terp="badge"]';
  const alert = '[data-terp="alert"]';
  const watched = [button, field, card, title, heading, body, badge, alert];

  const set = (properties: Record<string, string>) =>
    page.evaluate((entries) => {
      const root = document.documentElement;
      for (const name of ["--radius-control", "--radius-container", "--font-family-heading", "--font-weight-heading", "--radius-md"]) {
        root.style.removeProperty(name);
      }
      for (const [name, value] of Object.entries(entries)) root.style.setProperty(name, value);
    }, properties);

  // At rest: every reader resolves the step it read before the roles existed.
  const rest = await typeAndCorners(page, watched);
  for (const css of watched) expect(rest[css], `${css} is on the catalog page`).not.toBeNull();
  expect(rest[button]!.corner).toBe("7px");
  expect(rest[field]!.corner).toBe("7px");
  expect(rest[card]!.corner).toBe("12px");
  expect(rest[badge]!.corner).toBe("12px");
  expect(rest[alert]!.corner).toBe("7px");
  expect(rest[title]!.family).toBe(rest[body]!.family);
  expect(rest[heading]!.family).toBe(rest[body]!.family);
  expect(rest[title]!.weight).toBe("600");
  expect(rest[heading]!.weight).toBe("600");

  // Each role set: its readers move, and the scale's other readers and the body text do not.
  await set({
    "--radius-control": "999px",
    "--radius-container": "0px",
    "--font-family-heading": "serif",
    "--font-weight-heading": "400",
  });
  const roles = await typeAndCorners(page, watched);
  expect(roles[button]!.corner).toBe("999px");
  expect(roles[field]!.corner).toBe("999px");
  expect(roles[card]!.corner).toBe("0px");
  expect(roles[badge]!.corner, "a badge is a label, and keeps its step").toBe("12px");
  expect(roles[alert]!.corner, "a message keeps its step").toBe("7px");
  expect(roles[title]!.family).toBe("serif");
  expect(roles[heading]!.family).toBe("serif");
  expect(roles[title]!.weight).toBe("400");
  expect(roles[body]!.family, "body text keeps the body face").toBe(rest[body]!.family);
  expect(roles[button]!.weight, "a control keeps its own weight").toBe(rest[button]!.weight);

  // And with no role set, moving a step still moves the role that refers to it, at the root,
  // which is where a house style declares it: a style written before the roles existed keeps
  // working.
  await set({ "--radius-md": "3px" });
  const scale = await typeAndCorners(page, watched);
  expect(scale[button]!.corner).toBe("3px");
  expect(scale[alert]!.corner).toBe("3px");
  expect(scale[card]!.corner).toBe("12px");

  // A role is resolved where it is declared, on the root, so a step declared again lower in the
  // document moves what reads the step there and no longer a role's readers (ADR 0223 §2, and
  // the guide says to set the role there too). <body> is below the root and holds everything.
  await set({});
  await page.evaluate(() => document.body.style.setProperty("--radius-md", "3px"));
  const below = await typeAndCorners(page, watched);
  await page.evaluate(() => document.body.style.removeProperty("--radius-md"));
  expect(below[alert]!.corner, "a step's own reader follows it below the root").toBe("3px");
  expect(below[button]!.corner, "a role keeps the value it resolved on the root").toBe("7px");
});

test("a record keeps its reference and task panel when the viewport narrows", async ({ page }) => {
  await page.setViewportSize({ width: 1280, height: 840 });
  await page.goto("/?theme=midday&only=detail-page");
  const grid = page.locator('[data-specimen="detail-page"] [data-terp="grid"]').first();
  const note = grid.getByRole("textbox", { name: "Decision note" });
  await note.fill("Checked");
  await expect(grid.locator(":scope > :first-child")).toContainText("Source");
  for (const width of [390, 320]) {
    await page.setViewportSize({ width, height: 840 });
    await expect(grid.locator(":scope > :first-child")).toContainText("Review");
    await expect(page.getByText("Reference CM-1042 · Central office")).toBeVisible();
    await expect(note).toHaveValue("Checked");
  }
  await page.setViewportSize({ width: 1280, height: 840 });
  await expect(grid.locator(":scope > :first-child")).toContainText("Source");
  await expect(note).toHaveValue("Checked");
});

for (const theme of THEMES) {
  test(`cards, tables and controls follow shared roles in ${theme}`, async ({ page }) => {
    await page.goto(`/?theme=${theme}`);
    const specimen = (id: string, marker: string) =>
      page.locator(`[data-specimen="${id}"] [data-terp="${marker}"]`).first();
    const card = specimen("card-bare", "card");
    const table = specimen("dataview-full", "dataview-scroll");
    const fields = page.locator('[data-specimen="text-inputs"] [data-terp="input"]');
    const divider = specimen("divider-orientations", "divider");
    const secondary = page.locator('[data-specimen="button-variants"] [data-variant="secondary"]');
    const icon = page.locator('[data-specimen="dataview-pagination"] [data-terp="dataview-pager"] [data-terp="iconbutton"]').first();
    const search = page.locator('[data-terp="dataview-toolbar-search"] [data-terp="input"]').first();

    const css = await card.evaluate((element) => {
      const style = getComputedStyle(element);
      return { fill: style.backgroundColor, edge: style.borderTopColor, radius: style.borderRadius };
    });
    await expect(table).toHaveCSS("background-color", css.fill);
    await expect(table).toHaveCSS("border-top-color", css.edge);
    await expect(table).toHaveCSS("border-radius", css.radius);
    const shadow = await card.evaluate((element) => getComputedStyle(element).boxShadow);
    expect(shadow).not.toBe("none");
    await expect(table).toHaveCSS("box-shadow", shadow);
    await expect(divider).toHaveCSS("background-color", css.edge);

    // Distinct overrides expose a hard-coded swatch even when the shipped colours coincide.
    await page.addStyleTag({ content: `
      :root[data-theme] {
        --color-bg-surface: rgb(240, 244, 249);
        --color-fg-default: rgb(25, 48, 70);
        --color-border-subtle: rgb(165, 175, 185);
        --color-border-strong: rgb(62, 70, 80);
        --border-width-thin: 2px;
        --shadow-surface: 0 2px 6px rgb(34, 45, 54);
      }
    ` });
    for (const surface of [card, table]) {
      await expect(surface).toHaveCSS("background-color", "rgb(240, 244, 249)");
      await expect(surface).toHaveCSS("box-shadow", "rgb(34, 45, 54) 0px 2px 6px 0px");
    }
    for (const framed of [card, table, secondary, icon, search]) {
      await expect(framed).toHaveCSS("border-top-color", "rgb(165, 175, 185)");
      await expect(framed).toHaveCSS("border-top-width", "2px");
    }
    for (const tag of ["input", "select", "textarea"]) {
      const field = fields.and(page.locator(tag)).first();
      await expect(field).toHaveCSS("border-top-width", "2px");
      await expect(field).toHaveCSS("border-top-color", "rgb(62, 70, 80)");
      await expect(field).toHaveCSS("background-color", "rgb(240, 244, 249)");
      await expect(field).toHaveCSS("color", "rgb(25, 48, 70)");
    }
    await expect(table.locator("tbody td").first()).toHaveCSS("color", "rgb(25, 48, 70)");
    const option = fields.and(page.locator("select")).first().locator("option").first();
    await expect(option).toHaveCSS("background-color", "rgb(240, 244, 249)");
    await expect(divider).toHaveCSS("background-color", "rgb(165, 175, 185)");
    const header = specimen("app-shell-header-nav", "appshell-header");
    await expect(header).toHaveCSS("border-bottom-color", "rgb(165, 175, 185)");
    await expect(header).toHaveCSS("border-bottom-width", "2px");
    const plain = page.locator('[data-specimen="card-plain"] [data-terp="card"][data-variant="plain"]');
    const embedded = page.locator('[data-specimen="card-plain"] [data-variant="embedded"] [data-terp="dataview-scroll"]');
    for (const region of [plain, embedded]) {
      await expect(region).toHaveCSS("background-color", "rgba(0, 0, 0, 0)");
      await expect(region).toHaveCSS("box-shadow", "none");
    }
  });
}

test("phone header keeps its navigation row when app actions wrap", async ({ page }) => {
  for (const width of [320, 390, 768]) {
    await page.setViewportSize({ width, height: 840 });
    await page.goto("/?theme=midday&only=app-shell-mobile");
    const header = page.locator('[data-terp="appshell-header"]');
    const home = header.getByRole("link");
    const menu = header.getByRole("button", { name: "Open navigation" });
    const label = header.locator('[data-part="section-label"]');
    const action = header.getByRole("button", { name: "Download report" });
    for (const dir of ["ltr", "rtl"]) {
      await page.evaluate((direction) => { document.documentElement.dir = direction; }, dir);
      const [brand, section, toggle, firstAction] = await Promise.all(
        [home, label, menu, action].map((element) => element.boundingBox()),
      );
      expect(brand!.width).toBeGreaterThanOrEqual(44);
      expect(toggle!.width).toBeGreaterThanOrEqual(44);
      expect(section!.width).toBeGreaterThan(60);
      expect(toggle!.y).toBeCloseTo(brand!.y, 0);
      const [leading, trailing] = dir === "ltr" ? [brand!, toggle!] : [toggle!, brand!];
      expect(section!.x).toBeGreaterThanOrEqual(leading.x + leading.width);
      expect(trailing.x).toBeGreaterThanOrEqual(section!.x + section!.width);
      expect(firstAction!.y).toBeGreaterThanOrEqual(toggle!.y + toggle!.height);
      expect(await header.evaluate((el) => el.scrollWidth <= el.clientWidth)).toBe(true);
      await menu.focus();
      await page.keyboard.press("Tab");
      await expect(action).toBeFocused();
    }
  }
});

test("phone account settings use full-size touch controls", async ({ page }) => {
  await page.setViewportSize({ width: 320, height: 840 });
  await page.goto("/?theme=midday&only=profile-view");
  const controls = page.locator('[data-terp="profile-card"] button');
  await expect(controls).toHaveCount(3);
  for (const control of await controls.all()) {
    const bounds = await control.boundingBox();
    expect(bounds!.height).toBeGreaterThanOrEqual(44);
    expect(bounds!.width).toBeGreaterThanOrEqual(44);
  }
});

test("sign-in keeps credential fields inside the card at 320px", async ({ page }) => {
  await page.setViewportSize({ width: 320, height: 840 });
  await page.goto("/?theme=midday&only=login-view");
  const card = page.locator('[data-terp="login-card"]');
  await expect(card).toBeVisible();
  const geometry = await card.evaluate((element) => {
    const view = element.closest('[data-terp="login-view"]')!.getBoundingClientRect();
    const card = element.getBoundingClientRect();
    const fields = Array.from(element.querySelectorAll("input"), (field) => field.getBoundingClientRect());
    return {
      cardFits: card.left > view.left && card.right < view.right,
      fieldsFit: fields.length === 2 && fields.every((field) => field.left > card.left && field.right < card.right),
    };
  });
  expect(geometry).toEqual({ cardFits: true, fieldsFit: true });
});
