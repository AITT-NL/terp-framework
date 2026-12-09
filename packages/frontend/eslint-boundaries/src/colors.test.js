/**
 * The colour reader terp/token-contrast measures with (ADR 0239), held to a browser.
 *
 * Every expected colour below is Chromium's own reading of the same text: each value was painted
 * into a one-pixel canvas in the headless shell Playwright 1.65.1 ships (Chromium build 1255) and
 * read back as the 8-bit sRGB pixel a screen shows, and the named colours were read back through
 * getComputedStyle. A value Chromium refuses is refused here too; a value Chromium paints and this
 * reader cannot measure (a translucent colour, a mix, a colour outside sRGB) is refused with its
 * reason, never guessed. The contrast figures are APCA's own published reference values, the
 * ones @terpjs/contract's palette test pins for its copy of the same build.
 */

import { describe, expect, it } from "vitest";

import { APCA_VERSION, apcaContrast, contrastRatio, hexOf, readColour } from "./colors.js";

const hex = (text) => {
  const read = readColour(text);
  return read.rgb ? hexOf(read.rgb) : `refused: ${read.problem}`;
};

describe("readColour reads a colour as Chromium paints it", () => {
  // [text, the pixel Chromium painted for it]
  const PAINTED = [
    ["#2563eb", "#2563eb"],
    ["#abc", "#aabbcc"],
    ["#abcf", "#aabbcc"],
    ["#112233ff", "#112233"],
    ["white", "#ffffff"],
    ["RebeccaPurple", "#663399"],
    ["rgb(255 0 0)", "#ff0000"],
    ["rgb(255, 0, 0)", "#ff0000"],
    ["rgba(10, 20, 30, 1)", "#0a141e"],
    ["rgb(100% 50% 0%)", "#ff8000"],
    ["rgb(100%, 50%, 0%)", "#ff8000"],
    ["rgb(12.4 200.6 99.5)", "#0cc964"],
    ["rgb(300 -20 0)", "#ff0000"],
    ["rgb(none 10 20)", "#000a14"],
    ["rgb(10 20 30 / 100%)", "#0a141e"],
    ["hsl(210 50% 40%)", "#336699"],
    ["hsl(210, 50%, 40%)", "#336699"],
    ["hsl(210 50 40)", "#336699"],
    ["hsl(0.5turn 60% 45%)", "#2eb8b8"],
    ["hsl(-30deg 80% 30%)", "#8a0f4d"],
    ["hsl(100grad 100% 50%)", "#80ff00"],
    ["hsl(1.5rad 100% 50%)", "#91ff00"],
    ["hsla(120, 100%, 25%, 1)", "#008000"],
    ["oklch(62.8% 0.2577 29.23)", "#ff0000"],
    ["oklch(0.55 0.15 260)", "#396fc8"],
    ["oklch(45% 0.12 150)", "#09672e"],
    ["oklch(30% 0.05 0.25turn)", "#382c0c"],
    ["oklab(0.5 0.1 -0.1)", "#81459a"],
    ["oklab(60% -20% 10%)", "#539067"],
  ];
  for (const [text, painted] of PAINTED) {
    it(`${text} -> ${painted}`, () => expect(hex(text)).toBe(painted));
  }
});

describe("readColour refuses what Chromium refuses", () => {
  // Each is invalid CSS: the legacy comma syntax mixes no units, takes no `none`, puts no alpha
  // after a slash, and wants hsl()'s saturation and lightness as percentages; oklch() has no comma
  // syntax at all.
  for (const text of [
    "rgb(255, 50%, 0)",
    "rgb(none, 10, 20)",
    "rgb(0, 0, 0 / 1)",
    "hsl(120, 100%, 25% / 1)",
    "hsl(210, 50, 40)",
    "oklch(0.5, 0.1, 200)",
  ]) {
    it(text, () => expect(hex(text)).toMatch(/^refused: .* does not parse as [a-z]+\(\)$/));
  }
  it("a word that is no colour", () => expect(hex("notacolour")).toBe("refused: notacolour is not a colour this check reads"));
});

describe("readColour refuses, with its reason, what a screen paints but this check cannot measure", () => {
  const REFUSED = [
    ["#11223380", "it is translucent, so what shows through it decides its contrast"],
    ["rgb(10 20 30 / 0.5)", "it is translucent, so what shows through it decides its contrast"],
    ["transparent", "it is transparent, so what shows through it decides its contrast"],
    ["currentColor", "it takes the colour of the text around it, which differs from one element to the next"],
    // Chromium maps these into sRGB its own way; this reader never guesses which.
    ["oklch(70% 40% 200)", "it lies outside sRGB, so what a screen paints for it is the screen's own choice"],
    ["oklch(70% 0.4 150)", "it lies outside sRGB, so what a screen paints for it is the screen's own choice"],
    // Two and a half 8-bit steps past the gamut's edge, where oklch(45% 0.12 150), read above,
    // is inside it once rounded: the edge is half a step, not a margin.
    ["oklch(45% 0.125 150)", "it lies outside sRGB, so what a screen paints for it is the screen's own choice"],
    ["color-mix(in srgb, red, blue)", "this check does not read color-mix()"],
    ["lab(50% 20 30)", "this check does not read lab()"],
    ["light-dark(#fff, #000)", "this check does not read light-dark()"],
    ["hwb(200 10% 20%)", "this check does not read hwb()"],
  ];
  for (const [text, reason] of REFUSED) {
    it(text, () => expect(hex(text)).toBe(`refused: ${reason}`));
  }
});

describe("the named colours", () => {
  it("are read in any letter case, each as Chromium computes it", () => {
    // A sample across the table, including the grey/gray pairs and the one added by CSS Color 4.
    const SAMPLE = {
      aliceblue: "#f0f8ff", darkgray: "#a9a9a9", darkgrey: "#a9a9a9", lightslategrey: "#778899",
      rebeccapurple: "#663399", MediumSpringGreen: "#00fa9a", NAVY: "#000080", yellowgreen: "#9acd32",
    };
    for (const [name, painted] of Object.entries(SAMPLE)) expect(hex(name), name).toBe(painted);
  });

  it("are every CSS named colour", () => {
    // Chromium knows 148 names besides transparent and currentColor; a name missing from the table
    // would be refused as no colour, which a person would read as this check being wrong.
    const NAMES = `aliceblue antiquewhite aqua aquamarine azure beige bisque black blanchedalmond blue
      blueviolet brown burlywood cadetblue chartreuse chocolate coral cornflowerblue cornsilk crimson
      cyan darkblue darkcyan darkgoldenrod darkgray darkgreen darkgrey darkkhaki darkmagenta
      darkolivegreen darkorange darkorchid darkred darksalmon darkseagreen darkslateblue darkslategray
      darkslategrey darkturquoise darkviolet deeppink deepskyblue dimgray dimgrey dodgerblue firebrick
      floralwhite forestgreen fuchsia gainsboro ghostwhite gold goldenrod gray green greenyellow grey
      honeydew hotpink indianred indigo ivory khaki lavender lavenderblush lawngreen lemonchiffon
      lightblue lightcoral lightcyan lightgoldenrodyellow lightgray lightgreen lightgrey lightpink
      lightsalmon lightseagreen lightskyblue lightslategray lightslategrey lightsteelblue lightyellow
      lime limegreen linen magenta maroon mediumaquamarine mediumblue mediumorchid mediumpurple
      mediumseagreen mediumslateblue mediumspringgreen mediumturquoise mediumvioletred midnightblue
      mintcream mistyrose moccasin navajowhite navy oldlace olive olivedrab orange orangered orchid
      palegoldenrod palegreen paleturquoise palevioletred papayawhip peachpuff peru pink plum
      powderblue purple rebeccapurple red rosybrown royalblue saddlebrown salmon sandybrown seagreen
      seashell sienna silver skyblue slateblue slategray slategrey snow springgreen steelblue tan teal
      thistle tomato turquoise violet wheat white whitesmoke yellow yellowgreen`.split(/\s+/);
    expect(new Set(NAMES).size).toBe(148);
    for (const name of NAMES) expect(readColour(name).rgb, name).toBeDefined();
    expect(readColour("darkblack").problem).toBe("darkblack is not a colour this check reads");
  });
});

describe("the contrast measures", () => {
  it("the WCAG ratio is symmetric and runs from 1 to 21", () => {
    const [black, white, grey] = ["#000000", "#ffffff", "#888888"].map((text) => readColour(text).rgb);
    expect(contrastRatio(black, white)).toBe(21);
    expect(contrastRatio(white, black)).toBe(21);
    expect(contrastRatio(grey, grey)).toBe(1);
    expect(contrastRatio(grey, white)).toBeCloseTo(3.5448862152994005, 10);
    // The sRGB curve turns straight only below 0.04045, so a channel of 0x59 (0.35) is on the
    // curve: #595959 on white is the familiar 7:1.
    expect(contrastRatio(readColour("#595959").rgb, white)).toBeCloseTo(7.004729208035935, 10);
  });

  it("APCA gives the published reference values, signed by polarity", () => {
    expect(APCA_VERSION).toBe("0.0.98G-4g");
    const lc = (text, background) => apcaContrast(readColour(text).rgb, readColour(background).rgb);
    expect(lc("#888888", "#ffffff")).toBeCloseTo(63.056469930209424, 10);
    expect(lc("#ffffff", "#888888")).toBeCloseTo(-68.54146436644962, 10);
    expect(lc("#000000", "#aaaaaa")).toBeCloseTo(58.146262578561334, 10);
    expect(lc("#aaaaaa", "#000000")).toBeCloseTo(-56.24113336839742, 10);
    expect(lc("#112233", "#ddeeff")).toBeCloseTo(91.66830811481631, 10);
    expect(lc("#ddeeff", "#112233")).toBeCloseTo(-93.06770049484275, 10);
    expect(lc("#777777", "#777777")).toBe(0);
  });
});
