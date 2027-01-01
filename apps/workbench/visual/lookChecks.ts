import { mkdirSync, readFileSync, mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { createRequire } from "node:module";
import path from "node:path";
import { expect, test, type Page } from "@playwright/test";
import { AxeBuilder } from "@axe-core/playwright";
import { ESLint } from "eslint";
import manifest from "@terpjs/contract/tokens.manifest.json" with { type: "json" };

import { ICON_NAMES } from "@terpjs/contract";
import { marks, markSvg } from "@terpjs/contract/marks";
import { appearanceOptions, componentOptions, looks, lookSheet, overviewSource } from "@terpjs/contract/looks";

const config = createRequire(import.meta.url).resolve("@terpjs/eslint-boundaries");
const known = new Set(manifest.tokens.map(({ name }) => name));

// Check every exported literal against the published token names and the
// subset of values that the editor supports.
function invalidValues(css: string) {
  const invalid = [];
  for (const [, token, value] of css.matchAll(/(--[\w-]+):\s*([^;]+);/g)) {
    const type = token.startsWith("--color-") ? /^#[\da-f]{6}$/i
      : token === "--shadow-surface" ? /^none$/
      : token === "--table-heading-case" ? /^(?:none|uppercase)$/
      : token === "--table-heading-spacing" ? /^0(?:\.\d+)?em$/
      : token === "--button-label-weight" ? /^[5-9]00$/
      : token.startsWith("--motion-duration-") ? /^\d+ms$/
      : token.startsWith("--font-weight-") ? /^[4-9]00$/
      : token.startsWith("--font-family-") ? /(?:^|,\s*)(?:serif|sans-serif|monospace)$/
      : /^(?:0|\d+(?:\.\d+)?)(?:px|rem)$/;
    if (!known.has(token) || !type.test(value)) invalid.push(token);
  }
  return invalid;
}

test("refuses a misspelt token, a length as a colour, transparent paint and a colour as a length", () => {
  const bad = ":root { --radius-contorl: 1rem; --color-bg-canvas: 12px; --color-fg-muted: #00000000; --radius-control: red; }";
  expect(invalidValues(bad)).toEqual(["--radius-contorl", "--color-bg-canvas", "--color-fg-muted", "--radius-control"]);
});

// Exercise the same three imports a generated app lints. Each worker needs its own
// scratch app under the workspace so its bootstrap resolves the installed contract.
async function lint(theme: string) {
  const parent = path.resolve("node_modules/.cache");
  mkdirSync(parent, { recursive: true });
  const cwd = mkdtempSync(path.join(parent, "look-"));
  try {
    const filePath = path.join(cwd, "src/main.tsx");
    mkdirSync(path.dirname(filePath));
    writeFileSync(path.join(cwd, "src/theme.css"), theme);
    writeFileSync(path.join(cwd, "src/house-style.css"), "");
    writeFileSync(path.join(cwd, "i18n.json"), JSON.stringify({ sourceLocale: "en", locales: { en: {} } }));
    const eslint = new ESLint({ cwd, overrideConfigFile: config });
    const [result] = await eslint.lintText(
      'import "@terpjs/contract/tokens.css";\nimport "./house-style.css";\nimport "./theme.css";\nexport {};\n',
      { filePath },
    );
    return result.messages;
  } finally {
    rmSync(cwd, { force: true, recursive: true });
  }
}

test("reference sheet checks reject an illegible hover colour", async () => {
  const messages = await lint("[data-theme='night'] { --color-brand-primary-hover: #17214a; }");
  expect(messages.some((m) => m.ruleId === "terp/token-contrast" && m.message.includes("primary-button-label-hover"))).toBe(true);
});

async function painted(page: Page) {
  return page.getByRole("main").locator('[data-terp="button"][data-variant="primary"]').first().evaluate((element) => {
    const style = getComputedStyle(element);
    return { fill: style.backgroundColor, ink: style.color, height: element.getBoundingClientRect().height };
  });
}

function rgb(hex: string) {
  const channels = hex.slice(1).match(/../g)!.map((n) => parseInt(n, 16));
  return `rgb(${channels.join(", ")})`;
}

test("breadcrumb and hub links stay in the selected review", async ({ page }) => {
  await page.goto("/?review=detail-page&look=civic&theme=night");
  const trail = page.locator('[data-terp="breadcrumbs"]');
  const records = trail.getByRole("link", { name: "Records" });
  await trail.getByRole("link", { name: "Sync definitions" }).focus();
  await page.keyboard.press("Shift+Tab");
  await expect(records).toBeFocused();
  await expect(records).toHaveCSS("outline-style", "solid");
  await page.keyboard.press("Enter");
  await expect(page).toHaveURL("/?review=hub-page&look=civic&theme=night");
  await page.getByRole("main").getByRole("link", { name: /Sync definitions/ }).click();
  await expect(page).toHaveURL("/?review=overview-page&look=civic&theme=night");
  await expect(page.getByRole("heading", { name: "Sync definitions" })).toBeVisible();
});

test("a create and edit journey keeps the chosen record and look", async ({ page }) => {
  await page.goto("/?review=overview-page&look=livery&theme=night");
  await page.getByRole("button", { name: "New sync" }).click();
  const name = page.getByRole("textbox", { name: /Name/ });
  await name.fill("Customer master");
  await name.press("Enter");
  await expect(page.getByText("This name is already in use.")).toBeVisible();
  await expect(name).toBeFocused();
  await name.fill("Contracts");
  await name.press("Enter");
  await expect(page.getByRole("heading", { name: "Contracts" })).toBeVisible();
  await page.getByLabel("Palette").selectOption("midday");
  await page.getByRole("button", { name: "Edit sync" }).click();
  await expect(name).toHaveValue("Contracts");
  await name.fill("Cancelled");
  await page.getByRole("button", { name: "Cancel" }).click();
  await expect(page.getByRole("heading", { name: "Contracts" })).toBeVisible();
  await page.getByRole("link", { name: "Needs attention" }).click();
  await expect(page.getByText("Warehouse stock")).toBeVisible();
  await expect(page.getByText("Customer master")).toHaveCount(0);
});

test("the selected tab and module link carry a dot in their label colour", async ({ page }) => {
  for (const [only, selector] of [
    ["tabs", '[data-terp="tab"][aria-selected="true"]'],
    ["module-nav", '[data-terp="module-nav-link"][data-active="true"]'],
  ] as const) {
    await page.goto("/?only=" + only);
    const item = page.locator(selector).first();
    const mark = await item.evaluate((el) => {
      const style = getComputedStyle(el, "::after");
      return [style.height, style.backgroundColor, getComputedStyle(el).color, style.width];
    });
    expect(mark[0]).toBe("5px");
    expect(mark[3]).toBe(mark[0]);
    expect(mark[1]).toBe(mark[2]);
  }
});

test.describe("touch actions", () => {
  test.use({ hasTouch: true, isMobile: true, viewport: { width: 390, height: 844 } });

  test("a tap releases the button colour without a second tap", async ({ page }) => {
    await page.goto("/?only=form-page&look=civic&theme=midday");
    const header = page.locator('[data-terp="page-header"]');
    await header.waitFor();
    expect(await page.evaluate(() => matchMedia("(hover: none)").matches)).toBe(true);
    for (const name of ["Create", "Cancel"]) {
      const action = header.getByRole("button", { name });
      const original = await action.evaluate((el) => getComputedStyle(el).backgroundColor);
      await action.tap();
      await expect(action).toHaveCSS("background-color", original);
      await expect(action).toHaveCSS("transform", "none");
    }
  });
});

test("a form stays readable at its desktop cap and when long labels wrap on a phone", async ({ page }) => {
  await page.goto("/?review=form-page&look=civic&theme=midday");
  const header = page.locator('[data-terp="page-header"]');
  const title = header.getByRole("heading", { level: 1 });
  const parent = header.getByRole("link", { name: "Sync definitions" });
  await title.waitFor();
  await page.evaluate(() => document.fonts.ready);
  for (const width of [1280, 390, 320]) {
    await page.setViewportSize({ width, height: 844 });
    await expect(page.locator('[data-terp="appshell"]')).toHaveAttribute("data-variant", width <= 768 ? "mobile" : "desktop");
    if (width === 320) {
      await title.evaluate((el) => { el.textContent = "Synchronisatieconfiguratie voor klanten"; });
    }
    const link = (await parent.boundingBox())!;
    const heading = (await title.boundingBox())!;
    const create = (await page.getByRole("button", { name: "Create" }).boundingBox())!;
    const lastField = (await page.getByRole("spinbutton").boundingBox())!;
    expect(create.y).toBeGreaterThan(lastField.y + lastField.height);
    if (width <= 390) expect(create.height).toBeGreaterThanOrEqual(44);
    expect(heading.x).toBeCloseTo(link.x, 1);
    expect(heading.y).toBeGreaterThan(link.y + link.height);
    expect(create.y).toBeGreaterThan(heading.y + heading.height);
    for (const element of [parent, title, header]) {
      expect(await element.evaluate((el) => el.scrollWidth <= el.clientWidth)).toBe(true);
    }
    if (width === 320) expect(heading.height).toBeGreaterThan(72);
  }
});

test("a single wrapped action fills the available width", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/?review=overview-page&look=livery&theme=midday");
  const button = page.getByRole("button", { name: "New sync" });
  await button.waitFor();
  await page.evaluate(() => document.fonts.ready);
  const title = (await page.locator('[data-terp="page-title"]').boundingBox())!;
  const action = (await button.boundingBox())!;
  const body = (await page.locator('[data-terp="page"]').boundingBox())!;
  expect(action.y).toBeGreaterThan(title.y + title.height);
  expect(action.x).toBeCloseTo(body.x, 1);
  expect(action.width).toBeCloseTo(body.width, 1);
});

for (const [id, look] of Object.entries(looks)) {
  function button(palette: typeof look.midday) {
    switch (look.appearance.buttonFace) {
      case "outline": return { fill: palette.surface, ink: palette.accent };
      case "tonal": return { fill: palette.tint, ink: palette.accent };
      default: return { fill: palette.brand, ink: palette.label };
    }
  }
  test.describe(id, () => {
    test("uses published tokens and passes app lint in every palette", async () => {
      const css = lookSheet({ colors: look, type: look, shape: look });
      expect(invalidValues(css)).toEqual([]);
      expect(await lint(css)).toEqual([]);
    });

    test("keeps local palette choices, system preferences and the compact island independent", async ({ page }) => {
      await page.goto(`/?look=${id}&review=overview-page&theme=midday`);
      const primary = page.getByRole("main").locator('[data-terp="button"][data-variant="primary"]').first();
      await primary.waitFor();
      await page.evaluate(() => document.fonts.ready);
      expect(await primary.evaluate(el => getComputedStyle(el).getPropertyValue("--color-brand-primary").trim()))
        .toBe(look.midday.brand);
      const original = await painted(page);
      expect(original.fill).toBe(rgb(button(look.midday).fill));
      expect(original.ink).toBe(rgb(button(look.midday).ink));
      const local = await primary.evaluate((button) => {
        const island = document.createElement("section");
        island.dataset.theme = "night";
        island.dataset.density = "compact";
        const clone = button.cloneNode(true) as HTMLElement;
        island.append(clone);
        document.body.append(island);
        const style = getComputedStyle(clone);
        const result = [style.backgroundColor, style.color, style.minHeight];
        island.remove();
        return result;
      });
      expect(local).toEqual([rgb(button(look.night).fill), rgb(button(look.night).ink), "32px"]);
      expect(await painted(page)).toEqual(original);

      await page.evaluate(() => document.documentElement.removeAttribute("data-theme"));
      for (const scheme of ["dark", "light"] as const) {
        await page.emulateMedia({ colorScheme: scheme });
        const palette = scheme === "dark" ? look.night : look.midday;
        await expect(primary).toHaveCSS("background-color", rgb(button(palette).fill));
        await expect(primary).toHaveCSS("color", rgb(button(palette).ink));
      }
    });

    for (const theme of ["midday", "night"] as const) {
      test(`${theme} renders the collection and current link with accessible names and colours`, async ({ page }) => {
        await page.goto(`/?look=${id}&theme=${theme}&review=overview-page`);
        await page.getByText("Warehouse stock", { exact: true }).first().waitFor();
        await page.evaluate(() => document.fonts.ready);
        const nav = page.locator('[data-terp="appshell-nav"]');
        const current = nav.getByRole("link", { name: "Sync definitions" });
        await expect(current).toHaveAttribute("aria-current", "page");
        await expect(current).toHaveCSS("background-color", rgb(look[theme].current.background));
        const marker = await current.evaluate((el) => getComputedStyle(el, "::before").backgroundColor);
        expect(marker).toBe(rgb(look[theme].current.ink));
        await expect(current).toHaveCSS("color", rgb(look[theme].current.ink));
        const result = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"]).analyze();
        expect(result.violations).toEqual([]);
        const toggle = page.locator('[data-terp="appshell-brand-row"] button[aria-expanded]');
        if (look.shell.navPlacement === "header") {
          await expect(toggle).toHaveCount(0);
          await expect(page.getByRole("banner")).toContainText("Sync definitions");
        } else {
          await toggle.click();
          await expect(current).toHaveCSS("background-color", rgb(look[theme].sidebar.ink));
          await expect(current).toHaveCSS("color", rgb(look[theme].sidebar.background));
          await toggle.click();
        }
        await page.getByRole("link", { name: "Customer master" }).click();
        await expect(page.getByRole("heading", { name: "Customer master" })).toBeVisible();
        await expect(page.locator('[data-terp="card"]').first()).toHaveCSS("background-color", rgb(look[theme].surface));
      });

      test(`${theme} keeps the form and the primary action usable on a phone`, async ({ page }) => {
        await page.setViewportSize({ width: 390, height: 844 });
        await page.goto(`/?look=${id}&theme=${theme}&review=form-page`);
        const title = page.locator('[data-terp="page-title"]');
        await expect(title).toHaveCSS("font-size", `${parseFloat(look.form["--page-title-size"]) * 16}px`);
        const mark = page.locator('[data-terp="appshell-header"] [data-terp="appshell-mark"] path');
        await expect(mark).toHaveCSS("fill", rgb(look[theme].ink));
        await mark.hover();
        await expect(page.locator('[data-terp="appshell-brand"]')).toHaveCSS("background-color",
          rgb(look[theme].subtle ?? look[theme].surface));
        await expect(mark).toHaveCSS("fill", rgb(look[theme].ink));
        const action = page.getByRole("button", { name: "Create", exact: true });
        await expect(action).toBeInViewport();
        await expect(action).toHaveCSS("background-color", rgb(button(look[theme]).fill));
        await action.hover();
        await expect(action).toHaveCSS("background-color", rgb(look[theme].hover));
        await action.focus();
        await expect(action).toBeFocused();
        await expect(page.getByRole("textbox", { name: /Name/ })).toBeInViewport();
        expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
      });
    }
  });
}

test("the app contrast rule checks both current states, even through a reference", async () => {
  for (const [part, pair] of [["nav", "current-nav-link"], ["tab", "current-tab-and-module-link"]]) {
    const messages = await lint(`[data-theme='night'] {
      --color-${part}-current-fg: var(--color-${part}-current-bg);
    }`);
    expect(messages.some(m => m.ruleId === "terp/token-contrast" && m.message.includes(pair))).toBe(true);
  }
});

test("a shared mix survives a reload, navigation and export without losing edits", async ({ page }) => {
  await page.goto("/?review=overview-page&look=livery&theme=midday");
  const controls = page.getByRole("navigation", { name: "Reference looks" });
  await page.getByRole("searchbox").fill("Customer");
  await controls.getByRole("button", { name: "Customize" }).click();
  await controls.getByLabel("Typography").selectOption("dispatch");
  await controls.getByLabel("Desktop records").selectOption("table");
  await controls.getByLabel("Base colors").selectOption("civic");
  await controls.getByLabel("Navigation").selectOption("header");
  await controls.getByLabel("Density").selectOption("compact");
  await controls.getByLabel("Brand color").fill("#ff9900");
  await controls.getByLabel("Nav color").fill("#182b52");
  await expect(page.getByRole("banner")).toHaveCSS("background-color", rgb("#182b52"));
  await expect(page.getByRole("searchbox")).toHaveValue("Customer");
  await expect(page.getByRole("columnheader").first()).toHaveCSS("text-transform", "uppercase");
  await expect(page.getByRole("banner")).toContainText("Sync definitions");
  await page.getByRole("link", { name: "Customer master" }).click();
  await expect(page.locator('[data-terp="card"]').first()).toHaveCSS("border-top-width", "0px");
  await page.reload();
  await page.getByRole("button", { name: "Edit sync" }).click();
  const field = page.getByRole("textbox", { name: /Name/ });
  await field.fill("Unsaved");
  await controls.getByLabel("Palette").selectOption("night");
  await expect(field).toHaveValue("Unsaved");
  await expect(field).toHaveCSS("border-radius", "8px");
  await expect(page.getByRole("button", { name: "Save changes" })).toHaveCSS("font-weight", "700");
  await controls.getByRole("button", { name: "Export" }).click();
  const expected = lookSheet({ colors: looks.civic, type: looks.dispatch, shape: looks.livery, brand: "#ff9900", navColor: "#182b52" });
  const css = await controls.locator("pre").first().textContent();
  expect(css).toEqual(expected);
  expect(await lint(expected)).toEqual([]);
  const shell = JSON.parse((await controls.locator("pre").last().textContent())!);
  expect(shell).toEqual({ shell: { density: "compact", navPlacement: "header", contentWidth: "full" } });
  const pending = page.waitForEvent("download");
  await controls.getByRole("button", { name: "Download theme.css" }).click();
  const download = await pending;
  expect(download.suggestedFilename()).toBe("theme.css");
  expect(readFileSync(await download.path(), "utf8")).toBe(css);
  await controls.getByRole("button", { name: "Customize" }).click();
  await controls.getByRole("button", { name: "Reset" }).click();
  await expect(controls.getByLabel("Typography")).toHaveValue("livery");
  await expect(field).toHaveValue("Unsaved");
  await expect(page).toHaveURL("/?review=form-page&look=livery&theme=night&record=s1");
});

test("component choices override one role each, survive a reload and reset to the preset", async ({ page }) => {
  await page.goto("/?review=overview-page&look=harbor&--radius-button=unrecognised");
  const controls = page.getByRole("navigation", { name: "Reference looks" });
  const action = page.getByRole("button", { name: "New sync" });
  const search = page.getByRole("searchbox");
  await expect(action).toHaveCSS("border-radius", "9999px");
  await controls.getByRole("button", { name: "Customize" }).click();
  await controls.getByText(/Component details/).click();
  await controls.getByLabel("Button corners").selectOption("4px");
  await controls.getByLabel("Field corners").selectOption("0px");
  await controls.getByLabel("Column titles").selectOption("uppercase");
  await expect(search).toHaveCSS("border-radius", "0px");
  await expect(action).toHaveCSS("border-radius", "4px");
  await expect(page.getByRole("columnheader").first()).toHaveCSS("text-transform", "uppercase");
  await controls.getByLabel("Field corners").selectOption("");
  await expect(search).toHaveCSS("border-radius", "10px");
  await page.reload();
  await expect(action).toHaveCSS("border-radius", "4px");
  await controls.getByRole("button", { name: "Export" }).click();
  const exported = (await controls.locator("pre").first().textContent())!;
  expect(exported.match(/--radius-button:/g)).toHaveLength(1);
  expect(exported).toContain("--radius-button: 4px;");
  expect(exported).not.toContain("--radius-field:");
  expect(await lint(exported)).toEqual([]);
  await controls.getByRole("button", { name: "Customize" }).click();
  await controls.getByRole("button", { name: "Reset" }).click();
  await expect(action).toHaveCSS("border-radius", "9999px");
  for (const [name, values] of Object.entries(componentOptions)) {
    for (const value of values) expect(invalidValues(lookSheet({ components: { [name]: value } }))).toEqual([]);
  }
});

test("current navigation follows its palette without changing the brand, hover, focus or collapsed icon", async ({ page }) => {
  await page.goto("/?review=overview-page&look=civic&navPlacement=sidebar");
  const nav = page.locator('[data-terp="appshell-nav"]');
  const current = nav.getByRole("link", { name: "Sync definitions" });
  const idle = nav.getByRole("link", { name: "Records" });
  const day = looks.civic.midday;
  await expect(page.locator('[data-terp="appshell-brand"]')).toHaveCSS("color", rgb(day.sidebar.ink));
  await page.evaluate(() => document.fonts.ready);
  await idle.hover();
  await expect(idle).toHaveCSS("color", rgb(day.sidebar.ink));
  await idle.focus();
  await page.keyboard.press("Tab");
  await expect(current).toBeFocused();
  await expect(current).toHaveCSS("outline-color", rgb(day.current.ink));
  await expect(current).toHaveCSS("outline-style", "solid");
  await nav.evaluate(el => { el.dataset.theme = "night"; });
  await expect(current).toHaveCSS("background-color", rgb(looks.civic.night.current.background));
  await expect(current).toHaveCSS("color", rgb(looks.civic.night.current.ink));
  await nav.evaluate(el => { delete el.dataset.theme; });
  await expect(current).toHaveCSS("color", rgb(day.current.ink));
  await page.locator('[data-terp="appshell-brand-row"] button[aria-expanded]').click();
  await expect(current).toHaveCSS("background-color", rgb(day.sidebar.ink));
  await expect(current).toHaveCSS("color", rgb(day.sidebar.background));
});

test("custom tab colours stay local to selected tabs and module links", async ({ page }) => {
  for (const [only, selector] of [
    ["tabs", '[data-terp="tab"][aria-selected="true"]'],
    ["module-nav", '[data-terp="module-nav-link"][data-active="true"]'],
  ]) {
    await page.goto("/?only=" + only + "&look=livery");
    const selected = page.locator(selector).first();
    await expect(selected).toHaveCSS("color", rgb(looks.livery.midday.accent));
    await expect(selected).toHaveCSS("background-color", rgb(looks.livery.midday.tint));
    expect(await selected.evaluate(el => getComputedStyle(el, "::after").backgroundColor))
      .toBe(rgb(looks.livery.midday.accent));
  }
});

test("field corners stay capped, field edges visible and button weights readable", async ({ page }) => {
  await page.goto("/?theme=midday");
  await page.addStyleTag({ content: `:root {
    --radius-button: 15px; --radius-field: 21px; --radius-container: 6px;
    --field-baseline-width: 0px; --button-label-weight: 100; --card-padding: 19px;
  }` });
  const button = page.locator('[data-terp="button"]').first();
  const input = page.locator('input[data-terp="input"]').first();
  await expect(button).toHaveCSS("font-weight", "500");
  await expect(button).toHaveCSS("border-radius", "15px");
  await expect(input).toHaveCSS("border-radius", "21px");
  await expect(input).toHaveCSS("border-bottom-width", "1px");
  await expect(page.locator('[data-terp="card"]:not([data-variant="plain"])').first()).toHaveCSS("padding", "19px");
  for (const selector of ['textarea[data-terp="input"]', '[data-terp="combobox-field"][data-multiple="true"]']) {
    await expect(page.locator(selector).first()).toHaveCSS("border-radius", "6px");
  }
  await page.addStyleTag({ content: ":root { --field-baseline-width: 3px; }" });
  await expect(input).toHaveCSS("border-bottom-width", "3px");
  await expect(input).toHaveCSS("border-top-width", "1px");
});

test("the four overviews change the composition while keeping every record", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto("/?review=overview-page&look=harbor");
  const controls = page.getByRole("navigation", { name: "Reference looks" });
  const stats = page.locator('[data-terp="stat-group"]');
  const first = stats.locator('[data-terp="stat"]').first();
  const action = page.getByRole("button", { name: "New sync" });
  await expect(stats).toHaveAttribute("data-layout", "tiles");
  await expect(first).toHaveCSS("flex-direction", "column");
  await expect(first).toHaveCSS("border-top-width", "1px");
  await controls.getByRole("button", { name: "Civic" }).click();
  await expect(stats).toHaveAttribute("data-layout", "columns");
  await expect(first).toHaveCSS("border-top-width", "0px");
  const right = async (target: typeof action) => target.evaluate(el => el.getBoundingClientRect().right);
  const end = await right(page.locator('[data-terp="dataview"]'));
  expect(await right(action)).toBeCloseTo(end, 0);
  expect(await right(stats)).toBeCloseTo(end, 0);
  await controls.getByRole("button", { name: "Dispatch" }).click();
  await expect(first).toHaveCSS("flex-direction", "row");
  await expect(page.getByRole("table").getByRole("row")).toHaveCount(7);
  await controls.getByRole("button", { name: "Livery" }).click();
  const cards = page.locator('[data-terp="dataview-card"]');
  await expect(cards).toHaveCount(6);
  expect((await cards.nth(1).boundingBox())!.x).toBeGreaterThan((await cards.first().boundingBox())!.x);
  await page.getByRole("button", { name: "Table view" }).click();
  await expect(page.getByRole("table").getByRole("row")).toHaveCount(7);
  await page.getByRole("button", { name: "Card view" }).click();
  await expect(cards).toHaveCount(6);
  await controls.getByRole("button", { name: "Harbor", exact: true }).click();
  await expect(page.getByRole("table").getByRole("row")).toHaveCount(7);
  await controls.getByRole("button", { name: "Livery", exact: true }).click();
  await expect(cards).toHaveCount(6);
  await page.setViewportSize({ width: 375, height: 812 });
  expect((await cards.nth(1).boundingBox())!.y).toBeGreaterThan((await cards.first().boundingBox())!.y);
});

test("comparison preserves a custom mix, its live search and the exported overview", async ({ page }) => {
  await page.goto("/?review=overview-page&look=harbor&theme=night");
  const tools = page.getByRole("navigation", { name: "Reference looks" });
  await tools.getByRole("button", { name: "Customize" }).click();
  await expect(tools.getByLabel("Brand color")).toHaveValue(looks.harbor.night.brand);
  await expect(tools.getByLabel("Nav color")).toHaveValue(looks.harbor.night.sidebar.background);
  await tools.getByLabel("Palette").selectOption("twilight");
  await expect(page.getByRole("button", { name: "New sync" })).toHaveCSS("background-color", rgb(looks.harbor.night.brand));
  await tools.getByLabel("Palette").selectOption("contrast");
  await expect(tools.getByLabel("Brand color")).toBeDisabled();
  await tools.getByLabel("Palette").selectOption("night");
  await page.getByRole("searchbox").fill("Customer");
  await tools.getByLabel("Summary").selectOption("columns");
  await tools.getByLabel("Desktop records").selectOption("grid");
  await tools.getByLabel("Brand color").fill("#ff7700");
  const custom = page.url();
  await tools.getByRole("button", { name: "Harbor", exact: true }).click();
  expect(page.url()).toEqual(custom);
  await tools.getByRole("button", { name: "Civic", exact: true }).click();
  await tools.getByRole("button", { name: "Restore custom Harbor" }).click();
  expect(page.url()).toEqual(custom);
  await expect(page.getByRole("searchbox")).toHaveValue("Customer");
  await expect(page.locator('[data-terp="dataview-card"]')).toHaveCount(1);
  await page.reload();
  await tools.getByRole("button", { name: "Export" }).click();
  await expect(tools.getByText(/Desktop records will open as a grid/)).toBeVisible();
  const opening = tools.getByRole("checkbox", { name: /Include night as defaultTheme/ });
  await expect(opening).not.toBeChecked();
  await opening.check();
  const layout = JSON.parse((await tools.locator("pre").last().textContent())!);
  expect(layout.defaultTheme).toBe("night");
  expect(layout.shell).toEqual(looks.harbor.shell);
  await tools.getByLabel("Palette").selectOption("midday");
  expect(JSON.parse((await tools.locator("pre").last().textContent())!)).not.toHaveProperty("defaultTheme");
  const pending = page.waitForEvent("download");
  await tools.getByRole("button", { name: "Download overview.ts" }).click();
  const download = await pending;
  expect(readFileSync(await download.path(), "utf8")).toEqual(overviewSource({ ...looks.harbor.overview, summary: "columns", records: "grid" }, looks.harbor.appearance));
});

for (const width of [320, 375]) {
  test(`the ${width}px editor keeps the preview visible with every section open`, async ({ page }) => {
    await page.setViewportSize({ width, height: 812 });
    await page.goto("/?review=overview-page&look=harbor");
    await page.getByRole("button", { name: "Customize" }).click();
    await page.getByText(/Component details/).click();
    await page.getByLabel("Letter spacing").selectOption("0.06em");
    await expect(page.getByRole("button", { name: "New sync" })).toBeInViewport();
    await expect(page.getByRole("heading", { name: "Sync definitions" })).toBeInViewport();
    const panel = page.getByRole("region", { name: "Customize look" });
    expect(await panel.evaluate(el => el.scrollWidth - el.clientWidth)).toBeLessThanOrEqual(1);
    expect(await panel.evaluate(el => el.scrollTop)).toBeGreaterThan(0);
  });
}

test("the library keeps all icon drawings in bounds and applies the selection to the live app", async ({ page }) => {
  await page.goto("/?review=overview-page&look=atlas&theme=midday");
  const tools = page.getByRole("navigation", { name: "Reference looks" });
  await tools.getByRole("button", { name: "Library" }).click();
  const icons = tools.getByRole("group", { name: "Icon samples" });
  const primary = page.getByRole("button", { name: "New sync" });
  const remove = tools.getByRole("button", { name: "Delete" });
  const danger = await remove.evaluate(el => getComputedStyle(el).backgroundColor);
  for (const style of appearanceOptions.icons) {
    await tools.getByLabel("Icon style").selectOption(style);
    const drawings = icons.locator("svg");
    await expect(drawings).toHaveCount(ICON_NAMES.length);
    expect(await drawings.evaluateAll(nodes => nodes.flatMap(node => {
      const { x, y, width, height } = (node as SVGSVGElement).getBBox();
      return width > 0 && height > 0 && x >= 0 && y >= 0 && x + width <= 24.01 && y + height <= 24.01
        ? [] : [node.closest("button")?.ariaLabel];
    }))).toEqual([]);
    const attr = style === "solid" ? "fill" : "stroke-width";
    const value = { solid: "currentColor", duotone: "2", sharp: "1.6", line: "1.8" }[style];
    await expect(primary.locator("svg")).toHaveAttribute(attr, value);
    await expect(page.locator('[data-terp="appshell-nav"] svg').first()).toHaveAttribute(attr, value);
  }
  await tools.getByLabel("Find an icon").fill("wrench");
  await expect(icons.getByRole("button")).toHaveCount(1);
  await icons.getByRole("button", { name: "wrench" }).click();
  await expect(tools.locator("code")).toHaveText('<Icon name="wrench" />');
  await tools.getByLabel("Primary button").selectOption("outline");
  await tools.getByLabel("Icon position").selectOption("start");
  await expect(primary).toHaveAttribute("data-button-face", "outline");
  await expect(remove).toHaveCSS("background-color", danger);
  await expect(primary.locator("svg")).toHaveCount(1);
  expect(await primary.evaluate(el => el.firstChild === el.firstElementChild)).toBe(true);
  await tools.getByRole("button", { name: "Filters" }).click();
  await expect(tools.locator("code")).toContainText('variant="tonal"');
  const result = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"]).analyze();
  expect(result.violations).toEqual([]);
});

test("actions follow the chosen task and card columns reflow in the available space", async ({ page }) => {
  await page.setViewportSize({ width: 1500, height: 980 });
  await page.goto("/?review=overview-page&look=atlas&theme=midday");
  const action = page.getByRole("button", { name: "New sync" });
  const title = page.getByRole("heading", { name: "Sync definitions" });
  const list = page.locator('[data-terp="dataview-card-list"]');
  await expect(list).toHaveAttribute("data-layout", "list");
  await page.evaluate(() => document.fonts.ready);
  const heading = (await title.boundingBox())!;
  const gap = (await action.boundingBox())!.x - heading.x - heading.width;
  expect(gap).toBeGreaterThan(0);
  expect(gap).toBeLessThan(40);
  const tools = page.getByRole("navigation", { name: "Reference looks" });
  await tools.getByRole("button", { name: "Grove" }).click();
  expect((await action.boundingBox())!.y).toBeGreaterThan((await title.boundingBox())!.y);
  const tracks = () => list.evaluate(el => getComputedStyle(el).gridTemplateColumns.split(" ").length);
  expect(await tracks()).toBe(2);
  await tools.getByRole("button", { name: "Customize" }).click();
  await tools.getByText("Grids & actions").click();
  await tools.getByLabel("Grid columns").selectOption("four");
  await tools.getByLabel("Create action").selectOption("toolbar");
  await tools.getByLabel("Detail layout").selectOption("stack");
  expect(await tracks()).toBe(4);
  await expect(page.locator('[data-terp="dataview-toolbar"]')).toContainText("New sync");
  await page.setViewportSize({ width: 910, height: 960 });
  expect(await tracks()).toBeLessThan(4);
  await page.setViewportSize({ width: 390, height: 844 });
  await expect(list).not.toHaveAttribute("data-layout", "grid");
  await expect(action).toBeVisible();
  await page.getByRole("link", { name: "Customer master" }).click();
  await page.setViewportSize({ width: 1280, height: 844 });
  await expect(page.locator('[data-terp="stack"] > [data-terp="card"]')).toHaveCount(2);
});

for (const menu of appearanceOptions.mobileMenu) {
  test(`mobile ${menu} contains keyboard focus and returns it on dismissal`, async ({ page }) => {
    await page.setViewportSize({ width: 390, height: 844 });
    await page.goto(`/?review=overview-page&look=atlas&theme=night&mobileMenu=${menu}`);
    const open = page.getByRole("button", { name: "Open navigation" });
    await open.focus();
    await page.keyboard.press("Enter");
    const dialog = page.getByRole("dialog");
    await expect(dialog).toBeVisible();
    await expect(dialog).toHaveAttribute("aria-modal", "true");
    const bounds = (await dialog.boundingBox())!;
    if (menu === "sheet") {
      expect(bounds.y).toBeGreaterThan(0);
      expect(bounds.y + bounds.height).toBeCloseTo(844, 0);
    } else if (menu === "panel") {
      expect(bounds.x).toBeGreaterThan(0);
      expect(bounds.y + bounds.height / 2).toBeCloseTo(422, 0);
    } else {
      expect(bounds.y).toBe(0);
      expect(bounds.height).toBe(844);
    }
    for (const key of ["Shift+Tab", "Tab", "Tab", "Tab", "Tab", "Tab"]) {
      await page.keyboard.press(key);
      expect(await dialog.evaluate(el => el.contains(document.activeElement))).toBe(true);
    }
    await page.keyboard.press("Escape");
    await expect(dialog).toHaveCount(0);
    await expect(open).toBeFocused();
  });
}

test("the phone preview follows the chosen menu and preserves desktop search on return", async ({ page }) => {
  await page.goto("/?review=overview-page&look=grove&theme=midday");
  const controls = page.getByRole("navigation", { name: "Reference looks" });
  await page.getByRole("searchbox").fill("Warehouse");
  await controls.getByRole("button", { name: "Customize" }).click();
  await controls.getByLabel("Preview width").selectOption("390");
  const frame = page.frameLocator('iframe[title="Phone preview"]');
  await expect(frame.getByRole("navigation", { name: "Reference looks" })).toHaveCount(0);
  await expect(frame.locator('[data-terp="appshell"]')).toHaveAttribute("data-mobile-menu", "sheet");
  await controls.getByText("Navigation & mobile").click();
  await controls.getByLabel("Mobile menu").selectOption("panel");
  await page.getByLabel("Phone size").selectOption("320");
  await expect(frame.locator('[data-terp="appshell"]')).toHaveAttribute("data-mobile-menu", "panel");
  await frame.getByRole("button", { name: "Open navigation" }).click();
  await frame.getByRole("link", { name: "Needs attention" }).click();
  await expect(frame.getByRole("heading", { name: "Needs attention" })).toBeVisible();
  await expect(frame.getByRole("navigation", { name: "Reference looks" })).toHaveCount(0);
  await page.getByRole("button", { name: "Exit preview" }).click();
  await expect(page.getByRole("searchbox")).toHaveValue("Warehouse");
});

test("each preset changes the actual mark and navigation paths and exports its own favicon", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto("/?review=overview-page&look=harbor");
  const controls = page.getByRole("navigation", { name: "Reference looks" });
  const drawings = new Set<string>();
  for (const { name, appearance } of Object.values(looks)) {
    await controls.getByRole("button", { name, exact: true }).click();
    await expect(page.locator('[data-terp="appshell-mark"] path')).toHaveAttribute("d", marks[appearance.mark]);
    const current = page.locator('[data-terp="appshell-nav"] [aria-current="page"] path').first();
    drawings.add((await current.getAttribute("d"))!);
    await expect(page.locator('link[rel="icon"]')).toHaveAttribute("href", "data:image/svg+xml," + encodeURIComponent(markSvg(appearance.mark)));
    await controls.getByRole("button", { name: "Export" }).click();
    const [download] = await Promise.all([
      page.waitForEvent("download"),
      controls.getByRole("button", { name: "Download favicon.svg" }).click(),
    ]);
    expect(readFileSync(await download.path(), "utf8")).toEqual(markSvg(appearance.mark));
    await controls.getByRole("button", { name: "Export" }).click();
  }
  expect(drawings.size).toBe(Object.keys(looks).length);
});

for (const [look, width] of [["", 320], ["harbor", 1280], ["civic", 320], ["weave", 1440]] as const) {
  test(`record links and breadcrumbs are clear without underlining in ${look || "default"} at ${width}px`, async ({ page }) => {
    await page.setViewportSize({ width, height: 840 });
    await page.goto(`/?review=overview-page&look=${look}`);
    const record = page.getByRole("link", { name: "Warehouse stock", exact: true });
    await expect(record).toHaveCSS("text-decoration-line", "none");
    await record.hover();
    await expect(record).toHaveCSS("text-decoration-line", "none");
    await record.click();
    const trail = page.locator('[data-terp="breadcrumbs"]');
    const back = trail.getByRole("link", { name: "Sync definitions" });
    await expect(back).toBeVisible();
    await expect(back).toHaveCSS("color", await trail.evaluate(el => getComputedStyle(el).color));
    await expect(back).toHaveCSS("text-decoration-line", "none");
    await back.hover();
    await expect(back).toHaveCSS("text-decoration-line", "none");
    await page.keyboard.press("Tab");
    await back.focus();
    await expect(back).toHaveCSS("outline-style", "solid");
    await back.press("Enter");
    await expect(record).toBeVisible();
  });
}

test("the inspector follows selection, search results and the edit action", async ({ page }) => {
  await page.goto("/?review=overview-page&look=atlas");
  const preview = page.locator('[data-terp="dataview-inspector"] > [aria-live]');
  await expect(preview).toContainText("Customer master");
  await page.getByRole("button", { name: "Preview Sales orders" }).press("Enter");
  await expect(preview).toContainText("Sales orders");
  await page.getByRole("searchbox").fill("Warehouse");
  await expect(preview).toContainText("Warehouse stock");
  await preview.getByRole("button", { name: "Edit sync" }).click();
  await expect(page).toHaveURL(/record=s3/);
  await expect(page.getByLabel("Name", { exact: true })).toHaveValue("Warehouse stock");
});

test("board counts follow the loaded results and remain grouped on mobile", async ({ page }) => {
  await page.goto("/?review=overview-page&look=weave");
  const board = page.locator('[data-terp="dataview-board"]');
  await expect(board.locator("section h2")).toHaveText(["Active 4", "Failed 1", "Paused 1"]);
  await page.getByRole("searchbox").fill("Sales");
  await expect(board.locator("section h2")).toHaveText(["Failed 1"]);
  await page.getByRole("button", { name: "Table view" }).click();
  await expect(board).toHaveCount(0);
  await expect(page.getByRole("table").getByRole("row")).toHaveCount(2);
  await page.getByRole("button", { name: "Card view" }).click();
  await expect(board).toBeVisible();
  await page.setViewportSize({ width: 320, height: 740 });
  await expect(board.locator("section h2")).toHaveText(["Failed 1"]);
  await page.getByRole("searchbox").fill("");
  await expect(board.locator("section h2")).toHaveText(["Active 4", "Failed 1", "Paused 1"]);
  const lanes = board.locator("section");
  expect((await lanes.nth(1).boundingBox())!.y).toBeGreaterThan((await lanes.first().boundingBox())!.y);
  await expect(page.getByRole("link", { name: "Sales orders" })).toBeVisible();
});

test("every symbol family fits the icon box and gives common actions distinct drawings", async ({ page }) => {
  await page.goto("/?review=overview-page&look=livery");
  const controls = page.getByRole("navigation", { name: "Reference looks" });
  await controls.getByRole("button", { name: "Library" }).click();
  const drawings = controls.getByRole("group", { name: "Icon samples" }).locator("svg");
  for (const family of appearanceOptions.symbols) {
    await controls.getByLabel("Symbol set").selectOption(family);
    await expect(drawings).toHaveCount(ICON_NAMES.length);
    const invalid = await drawings.evaluateAll(nodes => nodes.flatMap(node => {
      const { x, y, width, height } = (node as SVGSVGElement).getBBox();
      return width > 0 && height > 0 && x >= 0 && y >= 0 && x + width <= 24.01 && y + height <= 24.01
        ? [] : [node.closest("button")?.ariaLabel];
    }));
    expect(invalid, family).toEqual([]);
    const paths = await drawings.evaluateAll(nodes => nodes.slice(0, 10).map(node => node.querySelector("path")?.getAttribute("d")));
    expect(new Set(paths).size, family).toBe(10);
  }
});

test("a phone draft survives appearance changes and a saved record reaches the desktop search", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto("/?review=overview-page&look=harbor&theme=midday");
  const controls = page.getByRole("navigation", { name: "Reference looks" });
  await page.getByRole("searchbox").fill("Customer");
  await controls.getByRole("button", { name: "Customize" }).click();
  await controls.getByLabel("Preview width").selectOption("320");
  const frame = page.frameLocator('iframe[title="Phone preview"]');
  await frame.getByRole("button", { name: "New sync" }).click();
  const field = frame.getByLabel("Name", { exact: true });
  await field.fill("Customer history");
  await controls.getByRole("button", { name: "Civic", exact: true }).click();
  await controls.getByLabel("Palette").selectOption("night");
  await page.getByLabel("Phone size").selectOption("390");
  await expect(frame.locator('[data-terp="appshell"]')).toHaveAttribute("data-composition", "index");
  await expect(frame.locator("html")).toHaveAttribute("data-theme", "night");
  await expect(field).toHaveValue("Customer history");
  await frame.getByRole("button", { name: "Create", exact: true }).click();
  await expect(frame.getByRole("heading", { name: "Customer history" })).toBeVisible();
  await page.getByRole("button", { name: "Exit preview" }).click();
  await expect(page.getByRole("searchbox")).toHaveValue("Customer");
  await expect(page.getByRole("link", { name: "Customer history" })).toBeVisible();
  await expect(page.getByRole("link", { name: "Warehouse stock" })).toHaveCount(0);
});

test("in a narrow list the preview is a disclosure right after the record", async ({ page }) => {
  await page.setViewportSize({ width: 320, height: 640 });
  await page.goto("/?review=overview-page&look=atlas");
  const preview = page.getByRole("button", { name: "Preview Sales orders" });
  await expect(preview).toHaveAttribute("aria-expanded", "false");
  await preview.press("Enter");
  await expect(preview).toHaveAttribute("aria-expanded", "true");
  const panel = page.locator('[data-part="inline-preview"]');
  await expect(panel).toHaveAttribute("id", (await preview.getAttribute("aria-controls"))!);
  await expect(panel).toContainText("Sales orders");
  await preview.press("Space");
  await expect(panel).toHaveCount(0);
  await preview.press("Enter");
  await page.keyboard.press("Tab");
  await expect(panel.getByRole("button", { name: "Edit sync" })).toBeFocused();
  await page.setViewportSize({ width: 1440, height: 900 });
  await expect(panel).toHaveCount(0);
  await expect(page.locator('[data-terp="dataview-inspector"] > [aria-live]')).toContainText("Sales orders");
});

for (const [id, look] of Object.entries(looks)) {
  test(`${id} leaves the first result reachable above any phone links at 320px`, async ({ page }) => {
    await page.setViewportSize({ width: 320, height: 640 });
    await page.goto(`/?review=overview-page&look=${id}`);
    const shell = page.locator('[data-terp="appshell"]');
    const record = page.getByRole("link", { name: "Customer master", exact: true });
    await record.waitFor();
    await page.evaluate(() => document.fonts.ready);
    await shell.evaluate(el => el.scrollIntoView());
    const links = shell.locator('[data-terp="appshell-nav"]');
    const { mobileNav } = look.appearance;
    if (mobileNav === "menu") {
      await expect(links).toHaveCount(0);
    } else {
      await expect(shell).toHaveAttribute("data-phone-links", mobileNav);
      await expect(links.locator('[aria-current="page"]')).toHaveCount(1);
      await expect(links.getByRole("link", { name: "Needs attention" })).toBeInViewport();
    }
    const rect = (await record.boundingBox())!;
    const bottom = mobileNav === "bottom" ? (await links.boundingBox())!.y : 640;
    expect(rect.y + rect.height).toBeLessThan(bottom);
    await expect(page.getByRole("button", { name: "View options" })).toBeVisible();
    if (mobileNav !== "menu") {
      await page.getByRole("button", { name: "Open navigation" }).click();
      await expect(links).toHaveCount(1);
      await expect(page.getByRole("dialog").getByRole("navigation")).toBeVisible();
      await page.keyboard.press("Escape");
      await links.getByRole("link", { name: "Needs attention" }).click();
      await expect(page.getByRole("heading", { name: "Needs attention" })).toBeVisible();
    }
  });
}

test("the exported binding instructions match the chosen desktop collection", async ({ page }) => {
  for (const [look, records, instruction] of [["weave", "list", "groupCardsBy"], ["atlas", "grid", "cardPreview"]]) {
    await page.goto(`/?review=overview-page&look=${look}`);
    const tools = page.getByRole("navigation", { name: "Reference looks" });
    await tools.getByRole("button", { name: "Customize" }).click();
    await tools.getByLabel("Desktop records").selectOption(records!);
    await expect(tools.getByRole("status")).toContainText("Desktop records");
    await tools.getByRole("button", { name: "Export" }).click();
    await expect(tools.getByRole("region", { name: "Export look" })).not.toContainText(instruction!);
  }
});

test("generated resource lists use the chosen composition with their original actions and empty state", async ({ page }) => {
  for (const look of ["livery", "dispatch", "civic"]) {
    await page.goto(`/?only=resource-list&look=${look}`);
    const list = page.locator('[data-terp="resource-list"]');
    const rows = list.getByRole("listitem");
    await expect(list).toHaveAttribute("data-composition", looks[look].appearance.composition);
    await expect(rows.first().getByRole("button", { name: "Remove" })).toBeVisible();
    const first = (await rows.first().boundingBox())!;
    const second = (await rows.nth(1).boundingBox())!;
    if (look === "livery") expect(second.x).toBeGreaterThan(first.x);
    else expect(second.y).toBeGreaterThan(first.y);
    await page.setViewportSize({ width: 320, height: 640 });
    await expect(rows.first().getByRole("button", { name: "Remove" })).toBeInViewport();
    await page.setViewportSize({ width: 1280, height: 900 });
    await page.goto(`/?only=resource-list-empty&look=${look}`);
    await expect(page.locator('[data-terp="resource-list-empty"]')).toBeVisible();
  }
});

test("the directory inherits starter defaults, searches and links to the right record", async ({ page }) => {
  await page.goto("/?review=hub-page&look=livery");
  await page.getByRole("link", { name: /Directory/ }).click();
  const rows = page.locator('[data-terp="resource-list-row"]');
  await expect(rows).toHaveCount(6);
  await page.getByRole("searchbox").fill("absent");
  await expect(page.getByText("No definitions found.")).toBeVisible();
  await page.getByRole("searchbox").fill("Ware");
  await page.getByRole("button", { name: "Harbor", exact: true }).click();
  await expect(page.locator('[data-terp="stat-group"]')).toHaveAttribute("data-layout", "tiles");
  await expect(rows).toHaveCount(1);
  await expect(rows.getByRole("link", { name: "Warehouse stock" })).toHaveCSS("text-decoration-line", "none");
  await rows.getByText("ERP").click();
  await expect(page).toHaveURL(/record=s3/);
});

test("the comparison opens the chosen screen from the image and keeps the selected palette", async ({ page }) => {
  await page.goto("/?review=overview-page&look=dispatch&theme=night");
  await page.getByRole("button", { name: "Compare", exact: true }).click();
  const gallery = page.getByRole("region", { name: "Compare starting looks" });
  await gallery.getByRole("combobox", { name: "Screen" }).selectOption("login-page");
  await expect(gallery.getByRole("button")).toHaveCount(Object.keys(looks).length);
  await expect(gallery.locator("iframe").first().contentFrame().locator('[data-sign-in="coast"]')).toBeVisible();
  await gallery.getByRole("checkbox", { name: "Phone" }).check();
  await gallery.getByRole("checkbox", { name: "Grayscale" }).check();
  const image = gallery.locator("iframe").first();
  await expect(image).toHaveCSS("filter", "grayscale(1)");
  await expect(image).toHaveAttribute("width", "390");
  const rect = (await image.boundingBox())!;
  await page.mouse.click(rect.x + 30, rect.y + 80);
  await expect(page).toHaveURL(/review=login-page&look=harbor&theme=night/);
  const main = page.getByRole("main");
  await expect(main.locator("input[readonly]")).toHaveCount(2);
  await expect(main.locator('form, input[type="password"]')).toHaveCount(0);
  await main.getByRole("button", { name: "Open workspace preview" }).press("Enter");
  await expect(page.locator('[data-hub-layout="feature"]')).toBeVisible();
});

test("opening the gallery does not lose a draft or expose it in the samples", async ({ page }) => {
  await page.goto("/?review=form-page&look=harbor");
  const field = page.getByLabel("Name", { exact: true });
  await field.fill("Import history");
  await page.getByRole("button", { name: "Compare", exact: true }).click();
  const tile = page.frameLocator('iframe[title="Civic sample"]');
  await expect(tile.getByLabel("Name", { exact: true })).toHaveValue("");
  await page.getByRole("button", { name: "Open Civic" }).press("Enter");
  await expect(field).toHaveValue("Import history");
  await expect(page).toHaveURL(/review=form-page&look=civic/);
});

test("a mix can change the login, home and list independently and round trip through export", async ({ page }) => {
  await page.goto("/?review=login-page&look=atlas&theme=midday");
  const tools = page.getByRole("navigation", { name: "Reference looks" });
  await tools.getByRole("button", { name: "Customize" }).click();
  await tools.getByText("Sign-in, home & lists").click();
  await tools.getByLabel("Sign-in design").selectOption("leaves");
  await tools.getByLabel("Home layout").selectOption("register");
  await tools.getByLabel("List markers").selectOption("initials");
  await expect(page.getByRole("main")).toHaveAttribute("data-sign-in", "leaves");
  await tools.getByLabel("Preview screen").selectOption("hub-page");
  await expect(page.locator('[data-hub-layout="register"]')).toBeVisible();
  await page.getByRole("link", { name: /Directory/ }).click();
  await expect(page.locator('[data-part="monogram"]').first()).toHaveText("CM");
  await tools.getByRole("button", { name: "Export" }).click();
  const code = tools.locator("pre").nth(1);
  for (const [field, value] of [["signIn", "leaves"], ["hubLayout", "register"], ["listMarker", "initials"]]) {
    await expect(code).toContainText(JSON.stringify(field) + ": " + JSON.stringify(value));
  }
});

for (const [id, look] of Object.entries(looks)) {
  test(`the ${id} sign-in keeps the actual credential controls, SSO and its identity at both sizes`, async ({ page }) => {
    await page.goto("/?only=login-view&look=" + id);
    const login = page.locator('[data-terp="login-view"]');
    await expect(login).toHaveAttribute("data-sign-in", look.appearance.signIn);
    await expect(login.locator('[data-part="login-art"] svg')).toHaveCount(1);
    await expect(login.locator('input[autocomplete="username"]')).toBeVisible();
    await expect(login.locator('input[autocomplete="current-password"]')).toBeVisible();
    await expect(login.locator('[data-terp="login-sso"] button')).toBeVisible();
    for (const width of [1440, 320]) {
      await page.setViewportSize({ width, height: 800 });
      expect(await login.evaluate(el => el.scrollWidth - el.clientWidth)).toBeLessThanOrEqual(1);
      const submit = login.locator('[data-terp="login-submit"] button');
      await submit.focus();
      await expect(submit).toBeFocused();
    }
  });
}

test("unfinished fields follow the same record across desktop and phone without entering shared URLs", async ({ page }) => {
  await page.goto("/?review=form-page&record=s1&look=orbit");
  const tools = page.getByRole("navigation", { name: "Reference looks" });
  const phone = page.frameLocator('iframe[title="Phone preview"]');
  const name = page.getByLabel("Name", { exact: true });
  const width = tools.getByLabel("Preview width");
  await name.fill("Desktop draft");
  await page.getByLabel("Source system").selectOption("Finance");
  await page.getByRole("spinbutton").fill("");
  await tools.getByRole("button", { name: "Customize" }).click();
  await width.selectOption("390");
  await expect(phone.getByLabel("Name", { exact: true })).toHaveValue("Desktop draft");
  await expect(phone.getByLabel("Source system")).toHaveValue("Finance");
  await expect(phone.getByRole("spinbutton")).toHaveValue("");
  await phone.getByLabel("Name", { exact: true }).fill("Phone draft");
  await phone.getByRole("spinbutton").fill("57");
  await page.getByRole("button", { name: "Exit preview" }).click();
  await expect(name).toHaveValue("Phone draft");
  await expect(page.getByRole("spinbutton")).toHaveValue("57");
  await width.selectOption("320");
  await expect(phone.getByLabel("Name", { exact: true })).toHaveValue("Phone draft");
  await expect(page.locator("iframe")).not.toHaveAttribute("src", /draft/);
  expect(page.url()).not.toContain("draft");
  expect(await page.evaluate(() => JSON.stringify(sessionStorage))).not.toContain("Phone draft");
  await phone.getByRole("button", { name: "Cancel" }).click();
  await expect(phone.getByRole("heading", { name: "Customer master" })).toBeVisible();
  await page.getByRole("button", { name: "Exit preview" }).click();
  await expect(name).toHaveValue("Customer master");
});

test("form and record styles stay independent of the page layout and are exported", async ({ page }) => {
  await page.goto("/?review=form-page&look=livery");
  const tools = page.getByRole("navigation", { name: "Reference looks" });
  const pageBody = page.getByRole("article").first();
  await page.getByLabel("Name", { exact: true }).fill("New source");
  await tools.getByRole("button", { name: "Customize" }).click();
  await tools.getByText("Forms & records").click();
  await tools.getByLabel("Form layout").selectOption("numbered");
  await tools.getByLabel("Record style").selectOption("ledger");
  await expect(pageBody).toHaveAttribute("data-form-layout", "numbered");
  await expect(pageBody).toHaveAttribute("data-composition", "gallery");
  await page.getByRole("button", { name: "Create", exact: true }).click();
  await expect(pageBody).toHaveAttribute("data-detail-layout", "ledger");
  await expect(page.getByRole("heading", { name: "New source" })).toBeVisible();
  await expect(pageBody.locator('[data-terp="card"]')).toHaveCount(2);
  await expect(page.getByText("Recent runs")).toHaveCount(0);
  await tools.getByRole("button", { name: "Export" }).click();
  const output = tools.locator("pre").nth(1);
  await expect(output).toContainText('"formLayout": "numbered"');
  await expect(output).toContainText('"detailLayout": "ledger"');
});

for (const [look, { appearance }] of Object.entries(looks)) {
  test(look + " keeps its field layout and record activity usable on a small phone", async ({ page }) => {
    await page.setViewportSize({ width: 320, height: 800 });
    await page.goto("/?review=form-page&look=" + look + "&record=s1");
    const main = page.getByRole("main");
    await expect(main.locator("[data-form-layout]")).toHaveAttribute("data-form-layout", appearance.formLayout);
    const name = main.getByLabel("Name", { exact: true });
    await name.fill("Sales orders");
    await name.press("Enter");
    await expect(name).toHaveAttribute("aria-invalid", "true");
    await name.fill("Customer master");
    await name.press("Tab");
    await expect(main.getByLabel("Source system")).toBeFocused();
    await main.getByRole("button", { name: "Cancel" }).press("Enter");
    await expect(main.locator("[data-detail-layout]")).toHaveAttribute("data-detail-layout", appearance.detailLayout);
    const events = main.getByRole("list", { name: "Recent runs" }).getByRole("listitem");
    await expect(events).toHaveCount(2);
    await main.getByRole("button", { name: "All 7 runs" }).press("Enter");
    await expect(events).toHaveCount(7);
    await main.getByRole("button", { name: "Show fewer" }).click();
    await expect(events).toHaveCount(2);
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
    await main.getByRole("link", { name: /Sales orders/ }).click();
    await expect(main.getByRole("heading", { level: 1 })).toHaveText("Sales orders");
    await expect(main.getByText("Connection failed")).toBeVisible();
  });
}
