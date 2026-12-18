/** Browser smoke test for the production bundle. Run from the repository root. */
import assert from "node:assert/strict";
import { fileURLToPath } from "node:url";
import { chromium } from "@playwright/test";
import { build, preview } from "vite";

const root = fileURLToPath(new URL(".", import.meta.url));
const options = { root, configFile: false, logLevel: "error", preview: { host: "127.0.0.1", port: 0 } };
await build(options);
const server = await preview(options);
let browser;
try {
  browser = await chromium.launch();
  const errors = [];
  for (const width of [1280, 360, 320]) {
    const page = await browser.newPage({ viewport: { width, height: 900 } });
    page.setDefaultTimeout(5000);
    page.on("pageerror", e => errors.push(e.message));
    page.on("console", m => { if (m.type() === "error") errors.push(m.text()); });
    await page.goto(server.resolvedUrls.local[0]);
    const button = name => page.getByRole("button", { name, exact: true });
    const text = page.getByRole("textbox", { name: "Message" });
    const log = page.getByRole("log", { name: "Messages" });
    await text.waitFor();
    const checkFocus = async () => assert.equal(await text.evaluate(el => el === document.activeElement), true, "Focus should be in the composer");
    assert.equal(await page.getByRole("meter", {name: "Context"}).getAttribute("value"), "320");
    assert.equal(await button("Send").isDisabled(), true);
    if (process.env.PREVIEW_DIR) {
      await page.screenshot({path: process.env.PREVIEW_DIR + "/sidebar-" + width + ".png", fullPage: true});
    }
    await button("What moves with inventory?").click();
    await text.fill("x".repeat(400));
    await button("Queue").click();
    await checkFocus();
    await button("What stays in the source app?").click();
    await text.fill("  Leave this draft\n  indented");
    await text.evaluate(el => el.setSelectionRange(2, 7));
    await button("Stop").click();
    assert.deepEqual(await text.evaluate(el => [el.selectionStart, el.selectionEnd]), [2, 7]);
    await checkFocus();
    assert.equal(await text.inputValue(), "  Leave this draft\n  indented");
    assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
    await button("Remove question 1").click();
    await checkFocus();
    await button("Resume queue").click();
    await checkFocus();
    await log.getByText(/Existing inventory records/).waitFor();
    assert.doesNotMatch(await log.innerText(), /The export includes|xxxxxxxx/);
    await text.focus();
    await page.keyboard.press("Tab");
    assert(await button("Send").evaluate(el => el === document.activeElement));
    await page.keyboard.press("Enter");
    await checkFocus();
    assert.equal(await text.inputValue(), "");
    await log.getByText(/This preview plays recorded replies/).waitFor();
    assert.match(await log.textContent(), /  Leave this draft\n  indented/);
    assert(await log.evaluate(el => el.scrollTop + el.clientHeight >= el.scrollHeight - 2));
    await text.focus();
    await page.keyboard.type("Keep this");
    await page.keyboard.press("Shift+Enter");
    await page.keyboard.type("line");
    assert.equal(await text.inputValue(), "Keep this\nline");
    await button("How do I check the installation?").click();
    await button("What stays in the source app?").click();
    const external = button("How do I check the installation?");
    await external.focus();
    await log.getByText(/terp module verify/).waitFor();
    await page.getByRole("status").waitFor({state: "detached"});
    assert.equal(await log.getByText(/Existing inventory records/).count(), 2);
    assert(await external.evaluate(el => el === document.activeElement));
    assert.equal(await text.inputValue(), "Keep this\nline");
    await page.reload();
    await text.waitFor();
    assert.equal(await log.getByRole("article").count(), 1);
    console.log("Passed", width);
    await page.close();
  }
  assert.deepEqual(errors, []);
} finally {
  await browser?.close();
  await server.close();
}
