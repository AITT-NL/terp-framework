import { defineConfig, devices } from "@playwright/test";

// Visual baselines for the component library.
//
// Unlike the app suites, this config owns its server: it starts the workbench itself, so a
// baseline run needs no stack, no database and no login. That is what makes it usable as a
// gate on a styling change — the thing it renders is the package source, nothing more.
//
// Everything that could make a screenshot differ between two runs of the same commit is
// pinned here: a fixed viewport and scale factor, one browser, a forced colour scheme per
// navigation (the page reads `?theme=`), disabled animations, and no retries locally. The
// spinner keyframes in particular would make every run differ without `animations:
// "disabled"` — which Playwright applies for `toHaveScreenshot` by default and is set
// explicitly here so it survives someone reading only this file.

// The port the workbench serves on. Overridable because 5175 is not ours alone: a stale
// Docker Desktop port forward or a WSL relay can hold it long after the container that asked
// for it is gone, and then `reuseExistingServer` hands every lane a URL that answers nothing.
// The default is the recorded one, so CI and the README are unaffected.
const PORT = Number(process.env.WORKBENCH_PORT ?? 5175);

export default defineConfig({
  testDir: "./visual",
  fullyParallel: true,
  forbidOnly: !!process.env.CI,
  // No retries: a visual test that passes on retry is a flaky baseline, and hiding that
  // behind a retry is how a suite stops being evidence.
  retries: 0,
  reporter: process.env.CI ? [["list"], ["html", { open: "never" }]] : "list",
  // Baselines are split by platform on purpose. Font rasterisation and antialiasing differ
  // between Windows and Linux by far more than any tolerance that would still catch a real
  // change, so one shared set means whichever platform did not record it is permanently red.
  // Each platform records and compares its own: win32 from a developer machine, linux from the
  // Playwright image `.github/workflows/frontend.yml` names. The tag is NOT repeated here, and
  // the README says why in full: this comment said `v1.62.0-noble` for the length of a release
  // that recorded and compared in v1.63.0, which is the same drift the paragraph below warns
  // about, in the file warning about it. Neither set is complete on its own terms --
  // `visual/PENDING-BASELINES.json` records the specimens one platform has and the other does
  // not, and `tests/architecture/test_visual_baselines.py` refuses a NEW divergence, because
  // an unrecorded baseline does not fail on the platform that lacks it, it silently records
  // itself on first run and is then compared against nothing. CI runs the
  // screenshot lane inside that same image rather than on the bare runner, because a bare
  // runner shares Ubuntu's kernel but not its font packages, and fonts are the whole reason
  // these sets are split. The image tag has to track the version pinned in package-lock.json
  // — bumping Playwright without bumping the tag records against one browser and compares
  // against another — and `records and compares against the same browser build` in
  // specimens.spec.ts refuses the mismatch rather than leaving it to whoever does the bump.
  snapshotPathTemplate: "{testDir}/__screenshots__/{platform}/{arg}{ext}",
  use: {
    baseURL: `http://localhost:${PORT}`,
    ...devices["Desktop Chrome"],
    viewport: { width: 1280, height: 900 },
    deviceScaleFactor: 1,
    trace: "on-first-retry",
  },
  expect: {
    toHaveScreenshot: {
      animations: "disabled",
      caret: "hide",
      scale: "css",
      // Two knobs, and they are not interchangeable — pinning one and inheriting the other is
      // how this gate went blind. `threshold` decides whether a single pixel counts as
      // different at all (a normalised YIQ colour distance); `maxDiffPixels` decides how many
      // counted pixels are tolerable. Only the pixel allowance used to be set here, so
      // Playwright's default `threshold: 0.2` applied — permissive enough that a status token
      // moving from `#16a34a` to `#15803d` produced *zero* differing pixels and every baseline
      // passed a change that visibly repaints every badge in every app. Phase 2d found that by
      // changing ten specimens and being told nothing had moved.
      //
      // The earlier mutation check did not catch it because it swapped blue for red, which
      // clears a 0.2 threshold easily. A gate verified only against a large change is verified
      // only for large changes.
      //
      // 0.02 counts any colour shift a reviewer could see while still ignoring the one-bit
      // antialiasing drift the allowance is there to absorb.
      threshold: 0.02,
      maxDiffPixels: 0,
    },
  },
  webServer: {
    command: `npm run dev -- --port ${PORT} --strictPort`,
    url: `http://localhost:${PORT}`,
    reuseExistingServer: !process.env.CI,
    // Let Vite release its dev-server lock before the next suite starts.
    gracefulShutdown: { signal: "SIGINT", timeout: 5000 },
    timeout: 120_000,
  },
});
