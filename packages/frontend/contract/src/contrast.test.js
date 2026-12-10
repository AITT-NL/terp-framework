/**
 * The measures every Terp palette is held to (`./contrast.js`). Each constant is pinned by a
 * published case that moves when it does, because a subtly wrong exponent would move every ratio
 * and Lc the palettes' gate and terp/token-contrast measure in the same direction, and both would
 * still look green.
 */

import { describe, expect, it } from "vitest";

import { apcaContrast, contrastRatio, relativeLuminance } from "./contrast.js";

/** `[red, green, blue]` of a `#rrggbb` value. */
const rgb = (hex) => [1, 3, 5].map((offset) => Number.parseInt(hex.slice(offset, offset + 2), 16));
const ratio = (a, b) => contrastRatio(rgb(a), rgb(b));
const lc = (text, background) => apcaContrast(rgb(text), rgb(background));

describe("the WCAG 2.1 contrast ratio", () => {
  it("runs from 1 to 21, the same either way round", () => {
    expect(ratio("#000000", "#ffffff")).toBe(21);
    expect(ratio("#ffffff", "#000000")).toBe(21);
    expect(ratio("#ffffff", "#ffffff")).toBe(1);
    expect(relativeLuminance(rgb("#ffffff"))).toBe(1);
    expect(relativeLuminance(rgb("#000000"))).toBe(0);
  });

  it("gives the published figures for mid-tones, so the curve is checked and not just its ends", () => {
    expect(ratio("#767676", "#ffffff")).toBeCloseTo(4.5422, 4);
    expect(ratio("#888888", "#ffffff")).toBeCloseTo(3.5448862152994005, 10);
    // The sRGB curve turns straight only below 0.04045, so a channel of 0x59 (0.35) is on the
    // curve: #595959 on white is the familiar 7:1.
    expect(ratio("#595959", "#ffffff")).toBeCloseTo(7.004729208035935, 10);
  });

  it("is straight below the sRGB knee and curved above it", () => {
    // A channel of 10 (0.0392) is under 0.04045, so it is divided by 12.92: 0.0030353. One of 11
    // (0.0431) is on the curve, ((0.0431 + 0.055) / 1.055) ^ 2.4: 0.0033466. The dark palettes
    // live down here: night's canvas, #010409, is straight in every channel.
    expect(relativeLuminance([10, 10, 10])).toBeCloseTo(0.003035269835488375, 15);
    expect(relativeLuminance([11, 11, 11])).toBeCloseTo(0.0033465357638991604, 15);
    expect(ratio("#0a0a0a", "#ffffff")).toBeCloseTo(19.79814571052481, 10);
  });
});

describe("APCA lightness contrast", () => {
  it("gives the reference values APCA publishes for this build, signed by polarity", () => {
    // Both polarities, the soft clamp near black (#000, #123), and the low clip that reads a
    // faint difference as none at all.
    expect(lc("#888888", "#ffffff")).toBeCloseTo(63.056469930209424, 10);
    expect(lc("#ffffff", "#888888")).toBeCloseTo(-68.54146436644962, 10);
    expect(lc("#000000", "#aaaaaa")).toBeCloseTo(58.146262578561334, 10);
    expect(lc("#aaaaaa", "#000000")).toBeCloseTo(-56.24113336839742, 10);
    expect(lc("#112233", "#ddeeff")).toBeCloseTo(91.66830811481631, 10);
    expect(lc("#ddeeff", "#112233")).toBeCloseTo(-93.06770049484275, 10);
    expect(lc("#112233", "#444444")).toBeCloseTo(8.32326136957393, 10);
    expect(lc("#444444", "#112233")).toBeCloseTo(-7.526878460278154, 10);
    expect(lc("#fafafa", "#ffffff")).toBe(0);
    expect(lc("#ffffff", "#fafafa")).toBe(0);
  });
});
