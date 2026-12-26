/**
 * The test that `terp verify --only frontend-screens` runs in an app's own Vitest, with
 * `vitest.screens.config.ts` beside this package's own (ADR 0257). It runs twice: the first time as
 * an administrator, and then as somebody with the lowest role (ADR 0272). No app imports it.
 */
import { inject, test, vi } from "vitest";

import { pressButtons } from "./buttons";
import { ANSWER_MS, openScreens, SCREEN_MS, STUCK, type Found } from "./openScreens";
import { likeABrowser, onThisMachine, ServedApi } from "./servedApi";

vi.mock("../router", async (original) => (await import("./watch")).watchRouter(await original()));
vi.mock("react-dom/client", async (original) => (await import("./watch")).watchRoots(await original()));

declare module "vitest" {
  interface ProvidedContext {
    /** What the check hands over; `vitest.screens.config.ts` reads it from its file. */
    terpScreens: {
      port: number;
      token: string | null;
      rows: [string, string][];
      page: string;
      /** The folder that the server gives as it is. */
      public: string;
      root: string;
      limit: number;
      /** The lowest role, where the check asks for its round, and the routes that nobody may open. */
      person?: string;
      closed?: string[];
      /** The routes of the app's own that the first round did not open. */
      unopened?: string[];
    };
  }
  interface TaskMeta {
    terpScreens?: Found;
  }
}

/** The part of Node this file needs; the package has no types of Node on purpose. */
declare const process: { on(event: string, heard: (error: unknown) => void): void };
/** Vitest's own handle on the page. */
declare const jsdom: { virtualConsole: { on(event: string, heard: (error: Error) => void): void } };

const { port, token, rows, page, root, limit, person, closed = [], unopened = [] } = inject("terpScreens");

// Vitest's own limit is there for a screen that never lets go; the other one ends the round.
test("every screen opens", { timeout: limit + 90_000 }, async ({ task }) => {
  vi.useRealTimers();
  const found: Found = { done: false, red: [], notes: [], own: 0, ownOpened: 0, others: 0, threw: false };
  // On the test's record from the start, so a run that is cut off still says what it found.
  task.meta.terpScreens = found;

  const moves = { count: 0 };
  const moved = () => {
    moves.count += 1;
  };
  const strays: unknown[] = [];
  const lacking: string[] = [];
  process.on("unhandledRejection", (error) => strays.push(error));
  process.on("uncaughtException", (error) => strays.push(error));
  jsdom.virtualConsole.on("jsdomError", (error) => {
    const [, feature] = /^Not implemented: (.+)/.exec(error.message) ?? [];
    if (feature) lacking.push(feature);
  });
  new MutationObserver(moved).observe(document, { subtree: true, childList: true, attributes: true, characterData: true });
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: false });
  Object.assign(Error, { stackTraceLimit: 50 });

  const api = new ServedApi(onThisMachine(port), token ?? "none", root, moved);
  likeABrowser(api.fetch);
  const given = {
    start: (entry: string) => import(/* @vite-ignore */ entry),
    page, api, rows, root, strays, lacking, moves, found, limit, patience: STUCK, answerMs: ANSWER_MS, screenMs: SCREEN_MS,
    importsSettled: vi.dynamicImportSettled,
  };
  await (person === undefined ? openScreens(given) : pressButtons({ ...given, person, closed, unopened }));
});
