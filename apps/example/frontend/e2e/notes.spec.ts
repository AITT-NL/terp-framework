import { expect, test } from "@playwright/test";
import { login } from "@terpjs/conformance";

import { NOTES } from "./seed";

// Notes module CRUD over the running stack: the seeded notes render, and creating a note
// round-trips through the audited backend into the list — proving the generated typed client,
// the deny-by-default write path, and the SPA wiring against the real stack.

test.beforeEach(async ({ page }) => {
  await login(page);
});

test("the seeded notes are listed", async ({ page }) => {
  for (const text of NOTES.seedText) {
    await expect(page.getByText(text)).toBeVisible();
  }
});

test("a newly created note appears in the list", async ({ page }) => {
  const title = `conformance note ${Date.now()}`;
  await page.getByPlaceholder(NOTES.createPlaceholder).fill(title);
  await page.getByRole("button", { name: "Add" }).click();
  await expect(page.getByText(title)).toBeVisible();
});

// What the reader sees must follow the save, not the read after it. Each test decides what
// happens to that read; the save itself always goes to the real backend.
const NOTES_API = "**/api/v1/notes/";

test("a saved note is shown while the list is still being read again", async ({ page }) => {
  await expect(page.getByText(NOTES.seedText[0])).toBeVisible();
  let release!: () => void;
  const held = new Promise<void>((resolve) => { release = resolve; });
  await page.route(NOTES_API, async (route) => {
    if (route.request().method() === "GET") await held;
    await route.continue();
  });
  const title = `held note ${Date.now()}`;
  const input = page.getByPlaceholder(NOTES.createPlaceholder);
  await input.fill(title);
  const read = page.waitForRequest((request) =>
    request.method() === "GET" && new URL(request.url()).pathname === "/api/v1/notes/");
  await page.getByRole("button", { name: "Add" }).click();
  await read;
  await expect(page.getByText(title)).toBeVisible();
  await expect(input).toHaveValue("");

  const answered = page.waitForResponse((response) =>
    response.request().method() === "GET" && new URL(response.url()).pathname === "/api/v1/notes/");
  release();
  await answered;
  await expect(page.getByText(title)).toHaveCount(1);
});

test("a note that is refused is never shown as saved", async ({ page }) => {
  await expect(page.getByText(NOTES.seedText[0])).toBeVisible();
  await page.route(NOTES_API, async (route) => {
    if (route.request().method() === "POST") await route.fulfill({ status: 503, json: {} });
    else await route.continue();
  });
  const title = `refused note ${Date.now()}`;
  const input = page.getByPlaceholder(NOTES.createPlaceholder);
  await input.fill(title);
  await page.getByRole("button", { name: "Add" }).click();
  await expect(page.getByRole("alert")).toBeVisible();
  await expect(page.getByText(title)).toHaveCount(0);
  await expect(input).toHaveValue(title);
});

test("a list that cannot be read after a save says so, and reading it again saves nothing", async ({ page }) => {
  await expect(page.getByText(NOTES.seedText[0])).toBeVisible();
  let broken = true;
  let saves = 0;
  await page.route(NOTES_API, async (route) => {
    if (route.request().method() === "POST") saves += 1;
    if (route.request().method() === "GET" && broken) await route.abort();
    else await route.continue();
  });
  const title = `unread note ${Date.now()}`;
  await page.getByPlaceholder(NOTES.createPlaceholder).fill(title);
  await page.getByRole("button", { name: "Add" }).click();
  await expect(page.getByRole("alert")).toContainText("Your change was saved");
  await expect(page.getByText(title)).toBeVisible();

  broken = false;
  await page.getByRole("button", { name: "Refresh the list" }).click();
  await expect(page.getByRole("alert")).toHaveCount(0);
  await expect(page.getByText(title)).toHaveCount(1);
  expect(saves).toBe(1);
});
