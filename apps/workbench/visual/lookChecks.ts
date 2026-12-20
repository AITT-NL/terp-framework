import { mkdirSync, mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { createRequire } from "node:module";
import path from "node:path";
import { expect, test, type Page } from "@playwright/test";
import { AxeBuilder } from "@axe-core/playwright";
import { ESLint } from "eslint";
import manifest from "@terpjs/contract/tokens.manifest.json" with { type: "json" };

import { looks, lookSheet } from "../src/referenceLooks";

const config = createRequire(import.meta.url).resolve("@terpjs/eslint-boundaries");
const known = new Set(manifest.tokens.map(({ name }) => name));

// Keep this experiment stricter than the app lint until the public role
// vocabulary exists. Every declaration in these looks is a literal.
function invalidValues(css: string) {
  const invalid = [];
  for (const [, token, value] of css.matchAll(/(--[\w-]+):\s*([^;]+);/g)) {
    const type = token.startsWith("--color-") ? /^#[\da-f]{6}$/i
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
  return page.locator('[data-terp="button"][data-variant="primary"]').first().evaluate((element) => {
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

test("the selected tab and module link carry an underline in their label colour", async ({ page }) => {
  for (const [only, selector] of [
    ["tabs", '[data-terp="tab"][aria-selected="true"]'],
    ["module-nav", '[data-terp="module-nav-link"][data-active="true"]'],
  ] as const) {
    await page.goto("/?only=" + only);
    const item = page.locator(selector).first();
    const mark = await item.evaluate((el) => {
      const style = getComputedStyle(el, "::after");
      return [style.height, style.backgroundColor, getComputedStyle(el).color];
    });
    expect(mark[0]).toBe("2px");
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
  test.describe(id, () => {
    test("uses published tokens and passes app lint in every palette", async () => {
      const css = lookSheet(look);
      expect(invalidValues(css)).toEqual([]);
      expect(await lint(css)).toEqual([]);
    });

    test("keeps local palette choices, system preferences and the compact island independent", async ({ page }) => {
      await page.goto(`/?look=${id}&review=overview-page&theme=midday`);
      const primary = page.locator('[data-terp="button"][data-variant="primary"]').first();
      await primary.waitFor();
      await page.evaluate(() => document.fonts.ready);
      const original = await painted(page);
      expect(original.fill).toBe(rgb(look.midday.brand));
      expect(original.ink).toBe(rgb(look.midday.label));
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
      expect(local).toEqual([rgb(look.night.brand), rgb(look.night.label), "32px"]);
      expect(await painted(page)).toEqual(original);

      await page.evaluate(() => document.documentElement.removeAttribute("data-theme"));
      for (const scheme of ["dark", "light"] as const) {
        await page.emulateMedia({ colorScheme: scheme });
        const palette = scheme === "dark" ? look.night : look.midday;
        await expect(primary).toHaveCSS("background-color", rgb(palette.brand));
        await expect(primary).toHaveCSS("color", rgb(palette.label));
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
        await expect(current).toHaveCSS("background-color", rgb(look[theme].sidebar.selected));
        const marker = await current.evaluate((el) => getComputedStyle(el, "::before").backgroundColor);
        expect(marker).toBe(rgb(look[theme].sidebar.ink));
        const result = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"]).analyze();
        expect(result.violations).toEqual([]);
        const toggle = page.locator('[data-terp="appshell-brand-row"] button[aria-expanded]');
        await toggle.click();
        await expect(current).toHaveCSS("background-color", rgb(look[theme].sidebar.ink));
        await expect(current).toHaveCSS("color", rgb(look[theme].sidebar.background));
        await toggle.click();
        await page.getByRole("link", { name: "Customer master" }).click();
        await expect(page.getByRole("heading", { name: "Customer master" })).toBeVisible();
        await expect(page.locator('[data-terp="card"]').first()).toHaveCSS("background-color", rgb(look[theme].surface));
      });

      test(`${theme} keeps the form and the primary action usable on a phone`, async ({ page }) => {
        await page.setViewportSize({ width: 390, height: 844 });
        await page.goto(`/?look=${id}&theme=${theme}&review=form-page`);
        const title = page.locator('[data-terp="page-title"]');
        await expect(title).toHaveCSS("font-size", `${parseFloat(look.form["--page-title-size"]) * 16}px`);
        const action = page.getByRole("button", { name: "Create", exact: true });
        await expect(action).toBeInViewport();
        await expect(action).toHaveCSS("background-color", rgb(look[theme].brand));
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
