import { expect, test } from "@playwright/test";

// Keyboard behaviour the other two lanes cannot see — and, for one of these, that jsdom cannot
// see either.
//
// The screenshot lane captures the resting state and axe reads a static tree, so neither says
// anything about where focus goes when a key is pressed. Stage 4 found two focus defects in
// surfaces it was migrating, and one of them is the reason this file exists: the calendar's
// roving cursor moved `tabIndex` but not DOM focus, and the repaired version was still wrong
// across a month boundary. A unit test cannot gate that repair, because the failure depends on
// the browser moving focus to `<body>` when the focused node is removed — jsdom keeps focus on
// the detached node, so the same test passes against the bug and against the fix. Measured
// both ways before this file was written.
//
// Deliberately small. This is not an e2e suite and must not grow into one: it holds the cases
// where a keystroke's effect on FOCUS is the contract, nothing else. Anything about appearance
// belongs in a baseline, anything about the static tree belongs to axe.

/** Where focus is, and whether the roving cursor is holding it. */
async function focusState(page: import("@playwright/test").Page) {
  return page.evaluate(() => {
    const grid = document.querySelector('[role="grid"]');
    const cursor = grid?.querySelector('[tabindex="0"]') ?? null;
    const active = document.activeElement;
    return {
      month: grid?.getAttribute("aria-label") ?? null,
      cursor: cursor?.textContent ?? null,
      cursorHoldsFocus: cursor !== null && cursor === active,
    };
  });
}

test("the calendar's cursor keeps DOM focus across a month boundary", async ({ page }) => {
  await page.goto("/?theme=midday&only=date-picker-open");
  await page.locator('[role="grid"]').waitFor({ state: "visible" });
  // The opening focus is deferred a tick, because the panel is portalled and positioned in a
  // layout effect.
  await expect
    .poll(async () => (await focusState(page)).cursorHoldsFocus)
    .toBe(true);
  expect((await focusState(page)).cursor).toBe("15");

  // Down three weeks: 15 -> 22 -> 29 January, then into February. That last step re-keys the
  // week rows, so the row holding the focused cell is unmounted — which is what used to drop
  // focus to <body> and leave the calendar keyboard-dead, since the grid's handler is the only
  // key listener in the subtree.
  for (const expected of ["22", "29", "5"]) {
    await page.keyboard.press("ArrowDown");
    await expect.poll(async () => (await focusState(page)).cursor).toBe(expected);
    expect(
      (await focusState(page)).cursorHoldsFocus,
      `focus should follow the cursor onto ${expected}`,
    ).toBe(true);
  }
  expect((await focusState(page)).month).toContain("February");

  // And the keyboard still reaches the grid afterwards, which is the half a cursor-position
  // assertion alone would miss: tabIndex moved correctly even while focus was on <body>.
  await page.keyboard.press("ArrowRight");
  await expect.poll(async () => (await focusState(page)).cursor).toBe("6");
  expect((await focusState(page)).cursorHoldsFocus).toBe(true);
});

test("the calendar's cursor keeps DOM focus across a year step", async ({ page }) => {
  await page.goto("/?theme=midday&only=date-picker-open");
  await page.locator('[role="grid"]').waitFor({ state: "visible" });
  await expect.poll(async () => (await focusState(page)).cursorHoldsFocus).toBe(true);

  // A year step re-keys EVERY week row, not just the one a month boundary crosses, so every cell
  // the grid held is unmounted at once, the focused one with them. The case above in its widest
  // form, reached through the year keys this time.
  await page.keyboard.press("Shift+PageDown");
  await expect.poll(async () => (await focusState(page)).month).toContain("January 2027");
  expect((await focusState(page)).cursor).toBe("15");
  expect((await focusState(page)).cursorHoldsFocus).toBe(true);

  await page.keyboard.press("Shift+PageUp");
  await page.keyboard.press("Shift+PageUp");
  await expect.poll(async () => (await focusState(page)).month).toContain("January 2025");
  expect((await focusState(page)).cursorHoldsFocus).toBe(true);

  await page.keyboard.press("ArrowRight");
  await expect.poll(async () => (await focusState(page)).cursor).toBe("16");
  expect((await focusState(page)).cursorHoldsFocus).toBe(true);
});

test("the month buttons keep the focus the pointer gave them", async ({ page }) => {
  await page.goto("/?theme=midday&only=date-picker-open");
  await page.locator('[role="grid"]').waitFor({ state: "visible" });
  await expect.poll(async () => (await focusState(page)).cursorHoldsFocus).toBe(true);

  // The other direction, and the reason the cursor follows an intent recorded at the keystroke
  // rather than a guess made afterwards: paging the month from the header must NOT yank focus
  // off the button the pointer just pressed, even though it moves the cursor too.
  const next = page.getByRole("button", { name: "Next month" });
  await next.click();
  await expect(page.locator('[role="grid"]')).toHaveAttribute("aria-label", /February/);
  expect(await page.evaluate(() => document.activeElement?.getAttribute("aria-label"))).toBe(
    "Next month",
  );
});

test("Tab out of an open menu continues the tab order after the trigger", async ({ page }) => {
  // On `page-actions`, because the assertion needs something to land ON: PageActions renders the
  // overflow trigger, then the secondary button, then the primary one. That order is what makes
  // the APG contract measurable — "Tab closes the popup and moves focus to the next element in
  // the tab sequence after the button".
  await page.goto("/?theme=midday&only=page-actions");
  const trigger = page.getByRole("button", { name: "More actions" });
  await trigger.click();
  await expect(page.locator('[role="menu"]')).toHaveCount(1);

  await page.keyboard.press("Tab");

  // Closing without restoring focus first left it on a tabIndex=-1 item inside a panel portalled
  // to the END of document.body, which is then unmounted — so the browser's sequential-navigation
  // starting point was a removed node at the wrong end of the document, and Tab landed past all
  // page content instead of on the button after the trigger. Restoring focus to the trigger and
  // then letting the default action run is what produces the contract, in both directions.
  await expect(page.locator('[role="menu"]')).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Save draft" })).toBeFocused();
});

/**
 * Which pane each focusable element belongs to, in tab order.
 *
 * Reads the pane from the element's ancestor `data-role`, so the answer is about structure
 * rather than about position — a check on coordinates would pass a layout that visually
 * reversed the panes as long as it also reversed the DOM.
 */
async function paneTabOrder(page: import("@playwright/test").Page, steps: number) {
  const seen: (string | null)[] = [];
  for (let step = 0; step < steps; step += 1) {
    await page.keyboard.press("Tab");
    seen.push(
      await page.evaluate(() => {
        const active = document.activeElement;
        const pane = active?.closest('[data-terp="splitpane"]') ?? null;
        return pane === null ? null : pane.getAttribute("data-role");
      }),
    );
  }
  return seen;
}

for (const { name, width, height } of [
  { name: "two columns", width: 1280, height: 900 },
  { name: "stacked", width: 700, height: 900 },
]) {
  test(`the split's tab order is list then detail — ${name}`, async ({ page }) => {
    // The keyboard property `SplitPage` owns, asserted as TWO claims, because the obvious one
    // alone cannot fail for the reason it names.
    //
    // A first version asserted only that Tab visits the list before the detail. That is a fact
    // about DOM order, and CSS cannot change it — so `direction: rtl`, `row-reverse` or a
    // `grid-column` putting the detail track first would each leave this green while the screen
    // read backwards. Which is precisely the WCAG 1.3.2 / 2.4.3 failure the test was written
    // for: a reading order that disagrees with the focus order.
    //
    // So the second claim is geometric — the list pane must PAINT before the detail pane, left
    // of it in two columns and above it when stacked — and together they say the two orders
    // agree. Neither a DOM swap nor a CSS reorder survives the pair.
    //
    // At both widths, because the two-column rule lives in a media block: one width alone
    // cannot tell "correct" from "correct here".
    const id = width < 768 ? "split-page-narrow" : "split-page";
    await page.setViewportSize({ width, height });
    await page.goto(`/?theme=midday&only=${id}`);
    await page.locator('[data-terp="splitpage-panes"]').waitFor({ state: "visible" });

    // One full document cycle, then filter to the steps that landed in a pane. Both halves of
    // that were arrived at by getting them wrong.
    //
    // A round eight steps wrapped past the end and began a second pass, returning
    // `list -> list -> list -> detail -> list -> list -> list` — an assertion right about the
    // property and wrong about the window it holds over. And bounding the walk to the PANES'
    // own focusable count under-reaches instead: this specimen has a breadcrumb link and a page
    // action ahead of them, so the first steps never enter a pane at all.
    //
    // Counting every focusable on the page and filtering is exact, because one cycle visits
    // each exactly once — so the filtered sequence IS the pane order, with no arithmetic about
    // what precedes the panes.
    const SELECTOR = "a[href], button:not(:disabled), input:not(:disabled), select, textarea";
    const total = await page.locator(SELECTOR).count();
    const inPanes = await page.locator(`[data-terp="splitpane"] :is(${SELECTOR})`).count();
    expect(inPanes, "the panes must contain something focusable to order").toBeGreaterThan(1);
    const order = (await paneTabOrder(page, total)).filter((role) => role !== null);
    expect(order.length, "one cycle should visit every pane focusable once").toBe(inPanes);
    // Every list stop precedes every detail stop: compare against the sorted-by-first-seen
    // sequence rather than a hard-coded list, so adding a focusable element to a pane does not
    // rewrite the assertion.
    const firstDetail = order.indexOf("detail");
    const lastList = order.lastIndexOf("list");
    expect(firstDetail, "the detail pane must be reachable by Tab").toBeGreaterThan(-1);
    expect(lastList, "the list pane must be reachable by Tab").toBeGreaterThan(-1);
    expect(lastList, `tab order was ${order.join(" -> ")}`).toBeLessThan(firstDetail);

    // And the panes paint in that same order, which is the half CSS can break.
    const boxes = await page.evaluate(() => {
      const box = (role: string) => {
        const rect = document
          .querySelector(`[data-terp="splitpane"][data-role="${role}"]`)!
          .getBoundingClientRect();
        return { left: Math.round(rect.left), top: Math.round(rect.top) };
      };
      return { list: box("list"), detail: box("detail") };
    });
    const stacked = boxes.list.left === boxes.detail.left;
    if (stacked) {
      expect(boxes.list.top, "stacked, the list must paint above the detail").toBeLessThan(
        boxes.detail.top,
      );
    } else {
      expect(boxes.list.left, "in two columns, the list must paint left of the detail").toBeLessThan(
        boxes.detail.left,
      );
    }
  });
}

test("a quiet action is visible by the time a keyboard reaches it", async ({ page }) => {
  // This lane's own criterion, met exactly: a keystroke's effect is the contract, and the
  // effect here is whether the control the Tab landed on can be SEEN. It is not an
  // appearance case that belongs in a baseline -- a screenshot is taken with no pointer and
  // no focus, so it can only ever picture the resting state, which is the half that is
  // supposed to be invisible.
  //
  // The defect it closes is the standard way this pattern is got wrong. Opacity does not
  // remove an element from the tab order, and that is correct -- the action must stay
  // reachable -- but it means a row that reveals on :hover alone sends a keyboard user to a
  // control they cannot see, with the focus ring painted at opacity 0. Nothing else in the
  // suite would notice: the CSS-text assertion in QuietActions.test.tsx proves the RULE is
  // written, and only a browser resolves whether it applies.
  await page.goto("/?theme=midday&only=quiet-actions");
  const action = page.getByRole("button", { name: /^Copy / }).first();
  await action.waitFor({ state: "attached" });

  // At rest it is transparent. Read before focusing, so the assertion after it witnesses a
  // CHANGE rather than a value that was always 1 -- without this the test would pass just as
  // happily against a row that never hid anything.
  const opacityOf = () =>
    action.evaluate((el) => getComputedStyle(el.closest('[data-terp="quiet-actions-slot"]')!).opacity);
  expect(
    await opacityOf(),
    "the resting state is quiet, or this test is witnessing nothing",
  ).toBe("0");

  await action.focus();
  await expect(action).toBeFocused();
  // Polled rather than read once, and the first draft of this line is the reason: the reveal
  // is a 150ms transition, so a single read lands mid-fade and reports something like 0.11 --
  // a failure that says "the reveal does not work" about a reveal that is visibly working.
  // The contract is where the fade ENDS, so the assertion has to be the one that retries.
  await expect
    .poll(opacityOf, { message: "and focus reveals it" })
    .toBe("1");

  // And it was operable all along, which is the part opacity must never change: the button
  // is in the accessibility tree, named, and reachable, at both moments.
  await expect(action).toBeEnabled();
});

// A question and the focus, on `?questions`: a list and a page that ask before they do something.
// jsdom takes no focus away from a button that is switched off, gives none back when a dialog
// closes, and never closes a dialog against the will of the page.
const question = (page: import("@playwright/test").Page) => page.locator("dialog[open]");
const answer = (page: import("@playwright/test").Page, refusal?: string) =>
  page.evaluate((said) => window.answer?.(said), refusal);

for (const { name, width } of [{ name: "a table", width: 1280 }, { name: "cards", width: 390 }]) {
  test(`a question gives the focus back to what opened it: ${name}`, async ({ page }) => {
    await page.setViewportSize({ width, height: 844 });
    await page.goto("/?questions");
    const cancel = question(page).getByRole("button", { name: "Cancel" });
    const [ofPage, ofRow] = [0, 2].map((index) => page.getByRole("button", { name: "More actions" }).nth(index));

    // The entry of the menu is gone with its menu. Its button led there.
    await ofRow.focus();
    await page.keyboard.press("Enter");
    await page.keyboard.press("Enter");
    await cancel.click();
    await expect(ofRow).toBeFocused();
    await page.keyboard.press("Enter");
    await page.keyboard.press("Enter");
    await expect(question(page)).toBeVisible();
    await page.keyboard.press("Escape");
    await expect(ofRow).toBeFocused();

    await ofPage.click();
    await page.getByRole("menuitem", { name: "Rename the list" }).click();
    await cancel.click();
    await expect(ofPage).toBeFocused();

    // A button, and a dialog that is not kept in the page while it is closed.
    const button = page.getByRole("button", { name: "Close the day" });
    await button.click();
    await cancel.click();
    await expect(question(page)).toHaveCount(0);
    await expect(button).toBeFocused();
  });
}

test("a refused question has the focus on the button again, or on the field with the error", async ({ page }) => {
  await page.goto("/?questions");
  await page.getByRole("button", { name: "More actions" }).nth(1).click();
  await page.getByRole("menuitem", { name: "Remove" }).click();
  const remove = question(page).getByRole("button", { name: "Remove" });
  await remove.focus();
  await page.keyboard.press("Enter");
  // The browser takes the focus from a button that is switched off. That is what is repaired.
  await expect(remove).toBeDisabled();
  await expect(remove).not.toBeFocused();
  await answer(page, "It is paid already.");
  await expect(question(page).getByRole("alert")).toHaveText("It is paid already.");
  await expect(remove).toBeFocused();
  await question(page).getByRole("button", { name: "Cancel" }).click();

  await page.getByRole("button", { name: "More actions" }).first().click();
  await page.getByRole("menuitem", { name: "Rename the list" }).click();
  await question(page).getByRole("button", { name: "Rename" }).click();
  await expect(question(page).getByRole("button", { name: "Rename" })).not.toBeFocused();
  await answer(page, "This name is taken.");
  await expect(question(page).getByLabel("New name")).toBeFocused();
});

test("a question stays while it works, however often Escape is pressed", async ({ page }) => {
  await page.goto("/?questions");
  const menu = page.getByRole("button", { name: "More actions" }).nth(1);
  await menu.click();
  await page.getByRole("menuitem", { name: "Remove" }).click();
  await question(page).getByRole("button", { name: "Remove" }).click();
  // Chromium lets a page refuse a few and then closes the dialog itself, mostly at the third.
  const closed = await page.evaluateHandle(() => {
    const seen = { times: 0 };
    document.querySelector("dialog[open]")?.addEventListener("close", () => { seen.times += 1; });
    return seen;
  });
  await expect(async () => {
    await page.keyboard.press("Escape");
    expect(await closed.evaluate((seen) => seen.times)).toBeGreaterThan(0);
  }).toPass();
  await expect(question(page)).toBeVisible();

  await answer(page, "It is paid already.");
  await expect(question(page).getByRole("alert")).toBeVisible();
  await expect(question(page).getByRole("button", { name: "Remove" })).toBeFocused();
  // And now it can be left, with the page behind it as it was.
  await page.keyboard.press("Escape");
  await expect(question(page)).toHaveCount(0);
  await expect(menu).toBeFocused();
  await expect(page.locator("body")).toHaveCSS("overflow", "visible");
});

test("the skip link is the first tab stop, and Enter moves focus into main", async ({ page }) => {
  // Two claims, because the first one alone is the version that looks right and does nothing.
  //
  // Reaching the link is easy: it is first in the DOM. What decides whether it WORKS is where
  // focus ends up after activating it — and following a fragment link sets the browser's
  // sequential-navigation starting point without moving document.activeElement unless the
  // target is focusable. A skip link over a plain <main id> therefore scrolls the viewport,
  // leaves focus in the chrome, and sends the next Tab straight back into the navigation it
  // exists to skip. It looks correct in a screenshot and in a manual click.
  //
  // Probed with a REAL Tab rather than .focus(), because the resting rule hides the link and
  // only :focus-visible reveals it — and a programmatic focus does not match :focus-visible.
  await page.goto("/?theme=midday&only=app-shell");
  await page.locator('[data-terp="appshell"]').waitFor({ state: "visible" });

  await page.keyboard.press("Tab");
  const first = await page.evaluate(() => {
    const active = document.activeElement as HTMLElement | null;
    return {
      marker: active?.getAttribute("data-terp") ?? null,
      text: active?.textContent ?? null,
      visible: active === null ? false : active.getBoundingClientRect().width > 1,
    };
  });
  expect(first.marker, "the skip link must be the first thing Tab reaches").toBe(
    "appshell-skip-link",
  );
  expect(first.text).toBe("Skip to content");
  // And it has to become visible, or a sighted keyboard user cannot see where they are.
  expect(first.visible, "the focused skip link must leave its 1px hidden box").toBe(true);

  await page.keyboard.press("Enter");
  const landed = await page.evaluate(() => {
    const active = document.activeElement;
    const link = document.querySelector('[data-terp="appshell-skip-link"]') as HTMLAnchorElement | null;
    return {
      marker: active?.getAttribute("data-terp") ?? null,
      id: active?.id ?? "",
      href: (link?.getAttribute("href") ?? "").replace(/^#/, ""),
    };
  });
  expect(landed.marker, "Enter must move focus to main, not merely scroll to it").toBe(
    "appshell-main",
  );
  // The id is per shell instance (useId), not a constant, so the contract is that the LINK
  // points at the element that took focus — asserting a literal would pin the id scheme and
  // did: this line read `toBe("terp-main")` until the constant was replaced, and it failed on
  // `_r_0_` while the behaviour was correct.
  expect(landed.id).toBe(landed.href);
  expect(landed.id, "the skip target must carry an id at all").not.toBe("");
});

test("the open drawer keeps focus, including away from the new skip link", async ({ page }) => {
  // The drawer is role="dialog" aria-modal, so escaping it is a real defect and not a nicety.
  // Adding a skip link OUTSIDE the inert content column was the plausible way to break that:
  // the link sits before the drawer in DOM order and is not covered by the inert attribute the
  // shell puts on appshell-column, so shift-Tab past the drawer's first element is exactly the
  // route that would reach it — and following it would move focus into inert content.
  //
  // It does not, because the drawer's two focus sentinels bounce focus back to the far edge.
  // Asserted in BOTH directions, since only one of them is the interesting one and a test that
  // walked forward alone would say nothing about the route that worries.
  await page.setViewportSize({ width: 420, height: 900 });
  await page.goto("/?theme=midday&only=app-shell-drawer-open");
  await page.locator('[data-terp="appshell-sidebar"]').waitFor({ state: "visible" });

  const where = () =>
    page.evaluate(() => {
      const active = document.activeElement;
      return active === null || active.closest('[data-terp="appshell-sidebar"]') === null
        ? (active?.getAttribute("data-terp") ?? active?.tagName.toLowerCase() ?? "none")
        : null;
    });

  // A full cycle forward — more steps than the drawer has focusables, so it wraps at least once.
  for (let step = 0; step < 12; step += 1) {
    await page.keyboard.press("Tab");
    expect(await where(), `Tab step ${step + 1} left the drawer`).toBeNull();
  }
  // And backwards, which is the direction the skip link is actually in.
  for (let step = 0; step < 6; step += 1) {
    await page.keyboard.press("Shift+Tab");
    expect(await where(), `Shift+Tab step ${step + 1} left the drawer`).toBeNull();
  }
});

test("a canvas reached by Tab shows the shared ring, drawn on its host (ADR 0179)", async ({
  page,
}) => {
  // This lane's criterion again: whether the place a Tab landed on can be SEEN. The canvas fills
  // its host edge to edge and the host clips, so a ring drawn around the canvas is cut away
  // entirely; the host draws the ring on itself instead. A real Tab rather than .focus(),
  // because the rule keys on :focus-visible.
  //
  // Read against the ring a marked control shows on the way there, so the claim is that it is
  // the SAME indicator, not merely an outline of some kind. Under reduced motion, because a
  // button's ring fades in through its transition and a read on arrival catches the first frame.
  await page.emulateMedia({ reducedMotion: "reduce" });
  await page.goto("/?theme=midday&only=workspace-page");
  await page.locator('[data-terp="canvas-host"]').waitFor({ state: "visible" });

  const ringOf = (selector: string) =>
    page.locator(selector).evaluate((element) => {
      const style = getComputedStyle(element);
      return {
        outline: `${style.outlineStyle} ${style.outlineWidth} ${style.outlineColor}`,
        offset: style.outlineOffset,
        shadow: style.boxShadow,
      };
    });
  const host = '[data-terp="canvas-host"]';
  // At rest there is no ring, or the assertion after the Tab witnesses nothing.
  expect((await ringOf(host)).outline).toContain("none");

  let controlRing: Awaited<ReturnType<typeof ringOf>> | null = null;
  for (let step = 0; step < 30; step += 1) {
    await page.keyboard.press("Tab");
    const where = await page.evaluate(() => ({
      marker: document.activeElement?.getAttribute("data-terp") ?? null,
      onCanvas: document.activeElement?.closest('[data-terp="canvas-host-layer"]') !== null,
    }));
    if (where.marker === "button") {
      controlRing = await ringOf(":focus-visible");
    }
    if (where.onCanvas) {
      break;
    }
  }
  expect(
    await page.evaluate(() => document.activeElement?.tagName.toLowerCase()),
    "Tab must reach the canvas",
  ).toBe("svg");
  expect(controlRing, "a marked control is passed on the way, to read the shared ring from").not
    .toBeNull();
  // Mutation: drop the host's :has() rule, and the host has no outline while the canvas is focused.
  expect(await ringOf(host)).toEqual(controlRing);
});

test("form fields keep their keyboard outline in system high contrast", async ({ page }) => {
  await page.emulateMedia({ forcedColors: "active" });
  await page.goto("/?only=text-inputs");
  const fields = page.locator('[data-specimen="text-inputs"] [data-terp="input"]');
  await fields.nth(1).focus();
  for (const [index, key] of ["Shift+Tab", "Tab", "Tab"].entries()) {
    await page.keyboard.press(key);
    const field = fields.nth(index);
    await expect(field).toBeFocused();
    await expect(field).toHaveCSS("outline-style", "solid");
    await expect(field).toHaveCSS("outline-width", "2px");
  }
});

// The page that a person opens takes the focus with its heading, and names itself in the tab. On
// `?app`, a small app with the router: no specimen has pages to go to. jsdom holds the rules
// (react-core's router.arrival.test.tsx); what only a browser knows is what is left of the focus when
// the pressed link leaves the page with the menu of a phone, an `inert` column, and the scroll.
const inMenu = (page: import("@playwright/test").Page, name: string) =>
  page.locator('[data-terp="appshell-nav"]').getByRole("link", { name });

test("the focus goes from the menu to the heading of the page, and Tab goes on from there", async ({ page }) => {
  await page.goto("/?app");
  await expect(page).toHaveTitle("Home · Order desk");
  await expect(page.locator("body")).toBeFocused();
  await inMenu(page, "Orders").focus();
  await page.keyboard.press("Enter");
  await expect(page.getByRole("heading", { level: 1, name: "Orders" })).toBeFocused();
  await expect(page).toHaveTitle("Orders · Order desk");
  await page.keyboard.press("Tab");
  const filter = page.getByRole("button", { name: "Only open orders" });
  await expect(filter).toBeFocused();
  // Only the search part of the address changes: the same page.
  await page.keyboard.press("Enter");
  await expect(page).toHaveURL("/orders?status=open");
  await expect(filter).toBeFocused();
});

test("going back keeps the place on the page, with the focus on the heading", async ({ page }) => {
  await page.goto("/?app");
  await inMenu(page, "Orders").click();
  const last = page.locator("main").getByRole("link").last();
  await last.focus();
  const place = await page.evaluate(() => window.scrollY);
  expect(place).toBeGreaterThan(200);
  await page.keyboard.press("Enter");
  await expect(page.getByRole("heading", { level: 1, name: "Order 1003" })).toBeFocused();
  await expect(page).toHaveTitle("Order 1003 · Order desk");
  await page.goBack();
  await expect(page.getByRole("heading", { level: 1, name: "Orders" })).toBeFocused();
  await expect.poll(() => page.evaluate(() => window.scrollY)).toBe(place);
});

test("the next record, a tab with an address and a field that takes the focus keep it", async ({ page }) => {
  await page.goto("/?app");
  await inMenu(page, "Orders").click();
  await page.locator("main").getByRole("link", { name: "Order 1001" }).first().click();
  await expect(page).toHaveTitle("Order 1001 · Order desk");
  const titles = await page.evaluateHandle(() => {
    const seen: string[] = [];
    new MutationObserver(() => seen.push(document.title)).observe(document.head, { childList: true, subtree: true });
    return seen;
  });
  await page.getByRole("link", { name: "Next: Order 1002" }).focus();
  await page.keyboard.press("Enter");
  await expect(page).toHaveTitle("Order 1002 · Order desk");
  // Until the name of the next record is there, the tab does not keep the name of the one before.
  expect(await titles.jsonValue()).toEqual(["Order desk", "Order 1002 · Order desk"]);
  await expect(page.getByRole("link", { name: "Next: Order 1003" })).toBeFocused();

  await inMenu(page, "Preferences").click();
  await page.getByRole("tab", { name: "Mail" }).focus();
  await page.keyboard.press("ArrowRight");
  await expect(page).toHaveURL("/preferences/print");
  await expect(page.getByRole("tab", { name: "Print" })).toBeFocused();

  await inMenu(page, "Find").focus();
  await page.keyboard.press("Enter");
  await expect(page).toHaveTitle("Find an order · Order desk");
  await expect(page.getByRole("textbox", { name: "Order number" })).toBeFocused();
});

test("the menu of a phone gives the focus to the page that was chosen, else to its button", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/?app");
  const button = page.getByRole("button", { name: "Open navigation" });
  await button.focus();
  await page.keyboard.press("Enter");
  await expect(page.getByRole("dialog").getByRole("button", { name: "Close navigation" })).toBeFocused();
  await page.keyboard.press("Escape");
  await expect(button).toBeFocused();

  await page.keyboard.press("Enter");
  await inMenu(page, "Orders").focus();
  await page.keyboard.press("Enter");
  await expect(page.getByRole("heading", { level: 1, name: "Orders" })).toBeFocused();
  // Two frames later it is still there: the menu, which is closed by now, does not take it back.
  await page.evaluate(() => new Promise((done) => requestAnimationFrame(() => requestAnimationFrame(done))));
  await expect(page.getByRole("heading", { level: 1, name: "Orders" })).toBeFocused();
});

// A refused save and the focus, on the long form of `?app`. jsdom holds the rules (react-core's
// Form.test.tsx). Only a browser takes the focus from a button that is switched off, and scrolls.
const isShown = (page: import("@playwright/test").Page, name: string) =>
  page.evaluate((said) => {
    // Its label and its error, and nothing on top of them: not the header, not an opened list.
    const box = [...document.querySelectorAll('[data-terp="field"], [data-terp="radio-group"]')]
      .find((one) => one.textContent?.includes(said));
    return [...(box?.querySelectorAll('[data-terp="field-label-text"], legend, [role="alert"]') ?? [])].map((text) => {
      const { left, top, height } = text.getBoundingClientRect();
      return text.contains(document.elementFromPoint(left + 4, top + height / 2));
    });
  }, name);

/** Scroll until the input of a field is just in sight, and its label (or its error) is not. */
const hideEdge = (page: import("@playwright/test").Page, name: string, edge: "label" | "error") =>
  page.getByLabel(name).evaluate((input, hidden) => {
    const { top, bottom } = input.getBoundingClientRect();
    const header = document.querySelector('[data-terp="appshell-header"]')?.getBoundingClientRect().bottom ?? 0;
    window.scrollBy(0, hidden === "label" ? top - header - 2 : bottom - window.innerHeight + 2);
  }, edge);

for (const { name, width, height } of [{ name: "a wide screen", width: 1280, height: 600 }, { name: "a phone", width: 390, height: 664 }]) {
  test(`a refused save has the focus on the field with the error, and shows it: ${name}`, async ({ page }) => {
    await page.setViewportSize({ width, height });
    await page.goto("/?app");
    if (width === 390) await page.getByRole("button", { name: "Open navigation" }).click();
    await inMenu(page, "New order").click();
    const save = page.getByRole("button", { name: "Save" });
    await save.focus();
    await page.keyboard.press("Enter");
    await expect(save).toBeDisabled();
    await expect(save).not.toBeFocused();
    await answer(page, "Remark");
    await expect(page.getByLabel("Remark")).toBeFocused();
    expect(await isShown(page, "Remark is not right.")).toEqual([true, true]);

    // From the bottom of the form to its top.
    await page.keyboard.press("Enter");
    await expect(save).toBeDisabled();
    await answer(page, "Customer");
    await expect(page.getByLabel("Customer")).toBeFocused();
    expect(await isShown(page, "Customer is not right.")).toEqual([true, true]);

    // An input in sight is not enough: its label is under the header, or its error below the screen.
    await page.keyboard.press("Enter");
    await expect(save).toBeDisabled();
    await hideEdge(page, "Reference", "label");
    await answer(page, "Reference");
    await expect(page.getByLabel("Reference")).toBeFocused();
    expect(await isShown(page, "Reference is not right.")).toEqual([true, true]);

    await page.keyboard.press("Enter");
    await expect(save).toBeDisabled();
    await hideEdge(page, "Shop", "error");
    await answer(page, "Shop");
    await expect(page.getByLabel("Shop")).toBeFocused();
    expect(await isShown(page, "Shop is not right.")).toEqual([true, true]);
    await page.keyboard.press("Enter");
    await expect(save).toBeDisabled();
    await answer(page, "Delivery");
    await expect(page.getByLabel("Pick up")).toBeFocused();
    expect(await isShown(page, "Delivery is not right.")).toEqual([true, true]);

    // A field that is higher than the screen: what it asks, and what has the focus.
    for (const { name, control } of [{ name: "Place", control: "Shelf 1" }, { name: "Notes", control: "Notes" }]) {
      await save.click();
      await expect(save).toBeDisabled();
      await answer(page, name);
      const field = page.getByLabel(control, { exact: true });
      await expect(field).toBeFocused();
      expect((await isShown(page, `${name} is not right.`))[0]).toBe(true);
      await expect(field).toBeInViewport();
    }
    await page.getByLabel("Shelf 30").check();
    await save.click();
    await expect(save).toBeDisabled();
    await answer(page, "Place");
    await expect(page.getByLabel("Shelf 30")).toBeFocused();
    await expect(page.getByLabel("Shelf 30")).toBeInViewport();
  });
}

for (const refusal of [undefined, "It is Sunday."]) {
  test(`somebody who scrolls while it saves stays there: ${refusal ?? "saved"}`, async ({ page }) => {
    await page.goto("/?app");
    await inMenu(page, "New order").click();
    const save = page.getByRole("button", { name: "Save" });
    await save.click();
    await expect(save).toBeDisabled();
    const place = () => page.evaluate(() => window.scrollY);
    await page.evaluate(() => window.scrollTo(0, document.body.scrollHeight));
    const before = await place();
    expect(before).toBeGreaterThan(500);
    await answer(page, refusal);
    await expect(save).toBeEnabled();
    await expect(save).toBeFocused();
    // The alert above the form makes the page longer, and the browser may keep the text in its place.
    expect(await place()).toBeGreaterThanOrEqual(before);
  });
}

test("a refused save gives the focus back to the button, and never takes it from somebody", async ({ page }) => {
  await page.goto("/?app");
  await inMenu(page, "New order").click();
  const save = page.getByRole("button", { name: "Save" });
  await save.click();
  await expect(save).toBeDisabled();
  await answer(page, "It is Sunday.");
  await expect(page.getByRole("alert")).toHaveText("It is Sunday.");
  await expect(save).toBeFocused();

  await save.click();
  await page.getByLabel("City").fill("Delft");
  await answer(page, "Customer");
  await expect(page.getByRole("alert")).toHaveText("Customer is not right.");
  await expect(page.getByLabel("City")).toBeFocused();
});

test("staying on a form gives the focus back, also after an entry of a phone's menu", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 664 });
  await page.goto("/?app");
  const menu = page.getByRole("button", { name: "Open navigation" });
  await menu.click();
  await inMenu(page, "New order").click();
  await page.getByLabel("City").fill("Delft");
  await menu.click();
  await inMenu(page, "Orders").click();
  await question(page).getByRole("button", { name: "Stay on this page" }).click();
  await expect(menu).toBeFocused();
});

test("a page that read its record again has the focus on its heading", async ({ page }) => {
  await page.goto("/?app");
  await inMenu(page, "Orders").click();
  await page.locator("main").getByRole("link", { name: "Order 1001" }).first().click();
  const confirm = page.getByRole("button", { name: "Confirm the order" });
  await confirm.focus();
  await page.keyboard.press("Enter");
  await expect(confirm).toHaveCount(0);
  await expect(confirm).toBeVisible();
  await expect(page.getByRole("heading", { level: 1, name: "Order 1001" })).toBeFocused();
});
