// The app opens: every module is found and accepted, the shell takes `layout-contract.json` and
// `i18n.json` as they are, and a first screen shows. The other checks read the parts one by one,
// so an app that stops with an error before its first screen would pass them all.
import { waitFor } from "@testing-library/react";
import { expect, it, vi } from "vitest";

it("opens", async () => {
  // No server answers here, so nobody is signed in.
  vi.stubGlobal("fetch", async () => new Response(null, { status: 401 }));
  const root = document.createElement("div");
  root.id = "root";
  document.body.append(root);
  await import("./main");
  await waitFor(() => expect(root).not.toBeEmptyDOMElement(), { timeout: 10_000 });
}, 60_000); // a large app takes a while to load on a small machine
