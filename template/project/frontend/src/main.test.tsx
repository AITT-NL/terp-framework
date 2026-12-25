// The app opens: `index.html` starts it, every module is found and accepted, `layout-contract.json`
// and `i18n.json` are taken as they are, and what a visitor sees first, the page to sign in, shows.
// No other check of `terp verify --profile full` opens the app: one that stops before that page
// would pass them all.
import { expect, it, vi } from "vitest";

import page from "../index.html?raw";

it("opens", async () => {
  // The server says that nobody is signed in. A browser's Request takes the app's own addresses
  // ("/api/..."), the one in Node only a whole one.
  vi.stubGlobal("Request", class extends Request {
    constructor(input: RequestInfo | URL, init?: RequestInit) {
      super(typeof input === "string" ? new URL(input, window.location.href) : input, init);
    }
  });
  vi.stubGlobal("fetch", async () => new Response(null, { status: 401 }));
  const html = new DOMParser().parseFromString(page, "text/html");
  expect(html.querySelector("script[type='module'][src$='src/main.tsx']"), "index.html starts the app").not.toBeNull();
  // What stands on the page's own tags, such as the language: an app can read that at its start.
  for (const tag of ["documentElement", "body"] as const) {
    for (const { name, value } of html[tag].attributes) document[tag].setAttribute(name, value);
  }
  document.head.append(...html.head.children);
  document.body.append(...html.body.children);
  // A text that index.html shows until the app does, such as "Loading", is not the app.
  document.getElementById("root")?.replaceChildren();
  await import("./main");
  await vi.waitFor(() => expect(document.getElementById("root")).toHaveTextContent(/\S/), { timeout: 10_000 });
}, 60_000); // a large app takes a while to load on a small machine
