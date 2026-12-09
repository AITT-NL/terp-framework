/**
 * A colour as an sRGB screen paints it, and the two contrast measures the framework holds its
 * palettes to: the WCAG 2.1 ratio and APCA lightness contrast (ADR 0170). Read by
 * `terp/token-contrast` (ADR 0239), which measures the colours an app's token sheets set.
 *
 * A value is read the way a browser reads it, or not at all. The forms read here are the ones a
 * person or a styling tool writes for a palette: `#rgb` and `#rrggbb` (with an alpha digit pair
 * only when it is opaque), `rgb()` and `hsl()` in either syntax, `oklch()` and `oklab()` inside
 * sRGB, and the CSS named colours. Anything else (a translucent colour, `currentColor`,
 * `color-mix()`, `light-dark()`, `lab()`, `color()`, a `calc()` inside a channel) is returned as
 * a reason it cannot be measured, and never as a guess: a contrast that cannot be measured is not
 * a contrast that passed. The named colours and every conversion are held to Chromium's own
 * reading of the same text by colors.test.js.
 */

/** The APCA build {@link apcaContrast} implements; the token manifest must name the same one. */
export const APCA_VERSION = "0.0.98G-4g";

/** The CSS named colours as Chromium computes them (measured, colors.test.js holds the table). */
const NAMED = new Map(
  `
  aliceblue f0f8ff antiquewhite faebd7 aqua 00ffff aquamarine 7fffd4 azure f0ffff beige f5f5dc
  bisque ffe4c4 black 000000 blanchedalmond ffebcd blue 0000ff blueviolet 8a2be2 brown a52a2a
  burlywood deb887 cadetblue 5f9ea0 chartreuse 7fff00 chocolate d2691e coral ff7f50
  cornflowerblue 6495ed cornsilk fff8dc crimson dc143c cyan 00ffff darkblue 00008b darkcyan 008b8b
  darkgoldenrod b8860b darkgray a9a9a9 darkgreen 006400 darkgrey a9a9a9 darkkhaki bdb76b
  darkmagenta 8b008b darkolivegreen 556b2f darkorange ff8c00 darkorchid 9932cc darkred 8b0000
  darksalmon e9967a darkseagreen 8fbc8f darkslateblue 483d8b darkslategray 2f4f4f
  darkslategrey 2f4f4f darkturquoise 00ced1 darkviolet 9400d3 deeppink ff1493 deepskyblue 00bfff
  dimgray 696969 dimgrey 696969 dodgerblue 1e90ff firebrick b22222 floralwhite fffaf0
  forestgreen 228b22 fuchsia ff00ff gainsboro dcdcdc ghostwhite f8f8ff gold ffd700 goldenrod daa520
  gray 808080 green 008000 greenyellow adff2f grey 808080 honeydew f0fff0 hotpink ff69b4
  indianred cd5c5c indigo 4b0082 ivory fffff0 khaki f0e68c lavender e6e6fa lavenderblush fff0f5
  lawngreen 7cfc00 lemonchiffon fffacd lightblue add8e6 lightcoral f08080 lightcyan e0ffff
  lightgoldenrodyellow fafad2 lightgray d3d3d3 lightgreen 90ee90 lightgrey d3d3d3 lightpink ffb6c1
  lightsalmon ffa07a lightseagreen 20b2aa lightskyblue 87cefa lightslategray 778899
  lightslategrey 778899 lightsteelblue b0c4de lightyellow ffffe0 lime 00ff00 limegreen 32cd32
  linen faf0e6 magenta ff00ff maroon 800000 mediumaquamarine 66cdaa mediumblue 0000cd
  mediumorchid ba55d3 mediumpurple 9370db mediumseagreen 3cb371 mediumslateblue 7b68ee
  mediumspringgreen 00fa9a mediumturquoise 48d1cc mediumvioletred c71585 midnightblue 191970
  mintcream f5fffa mistyrose ffe4e1 moccasin ffe4b5 navajowhite ffdead navy 000080 oldlace fdf5e6
  olive 808000 olivedrab 6b8e23 orange ffa500 orangered ff4500 orchid da70d6 palegoldenrod eee8aa
  palegreen 98fb98 paleturquoise afeeee palevioletred db7093 papayawhip ffefd5 peachpuff ffdab9
  peru cd853f pink ffc0cb plum dda0dd powderblue b0e0e6 purple 800080 rebeccapurple 663399
  red ff0000 rosybrown bc8f8f royalblue 4169e1 saddlebrown 8b4513 salmon fa8072 sandybrown f4a460
  seagreen 2e8b57 seashell fff5ee sienna a0522d silver c0c0c0 skyblue 87ceeb slateblue 6a5acd
  slategray 708090 slategrey 708090 snow fffafa springgreen 00ff7f steelblue 4682b4 tan d2b48c
  teal 008080 thistle d8bfd8 tomato ff6347 turquoise 40e0d0 violet ee82ee wheat f5deb3 white ffffff
  whitesmoke f5f5f5 yellow ffff00 yellowgreen 9acd32
`.trim().split(/\s+/).reduce((pairs, word, index, words) => {
    if (index % 2 === 0) pairs.push([word, `#${words[index + 1]}`]);
    return pairs;
  }, []),
);

const NUMBER = String.raw`[+-]?(?:\d+\.?\d*|\.\d+)(?:e[+-]?\d+)?`;
const COMPONENT = new RegExp(String.raw`^(${NUMBER})(%|deg|grad|rad|turn)?$`, "i");

/** One channel of a function's arguments: a number with its unit, or `none` (which is zero). */
function component(text) {
  if (/^none$/i.test(text)) return { value: 0, unit: "" };
  const match = COMPONENT.exec(text);
  return match ? { value: Number(match[1]), unit: (match[2] ?? "").toLowerCase() } : null;
}

/** A hue in degrees, from a bare number or an angle. */
function hue({ value, unit }) {
  const degrees = { "": 1, deg: 1, grad: 0.9, rad: 180 / Math.PI, turn: 360 }[unit];
  return degrees === undefined ? null : value * degrees;
}

/**
 * The channels and alpha of `name(...)`, as either syntax writes them: the legacy one with commas
 * and the alpha as a fourth argument, or the modern one with spaces and the alpha after a slash.
 * Null when the arguments are not three channels and an optional alpha.
 */
function argumentsOf(body) {
  const halves = body.split("/");
  if (halves.length > 2) return null;
  const head = halves[0].trim();
  const legacy = head.includes(",");
  if (legacy && halves.length === 2) return null;
  const parts = legacy ? head.split(",").map((part) => part.trim()) : head.split(/\s+/).filter(Boolean);
  let alphaText = halves.length === 2 ? halves[1].trim() : undefined;
  if (legacy && parts.length === 4) alphaText = parts.pop();
  if (parts.length !== 3) return null;
  // `none` is a channel of the modern syntax only.
  if (legacy && parts.some((part) => /^none$/i.test(part))) return null;
  const channels = parts.map(component);
  if (channels.some((part) => part === null)) return null;
  let alpha = 1;
  if (alphaText !== undefined) {
    const read = component(alphaText);
    if (read === null || (read.unit !== "" && read.unit !== "%")) return null;
    alpha = read.unit === "%" ? read.value / 100 : read.value;
  }
  return { channels, alpha, legacy };
}

const clamp = (value, low, high) => Math.min(high, Math.max(low, value));

/** sRGB channels 0 – 1, encoded, to the 0 – 255 integers a screen paints. */
const toBytes = (channels) => channels.map((channel) => Math.round(clamp(channel, 0, 1) * 255));

const INVALID = { invalid: true };

function fromRgb({ channels, legacy }) {
  const units = channels.map(({ unit }) => unit);
  if (units.some((unit) => unit !== "" && unit !== "%")) return INVALID;
  // The legacy syntax takes three numbers or three percentages, never a mix.
  if (legacy && new Set(units).size > 1) return INVALID;
  return { channels: channels.map(({ value, unit }) => clamp(unit === "%" ? value / 100 : value / 255, 0, 1)) };
}

function fromHsl({ channels: [h, s, l], legacy }) {
  const degrees = hue(h);
  const ok = (unit) => unit === "%" || (!legacy && unit === "");
  if (degrees === null || !ok(s.unit) || !ok(l.unit)) return INVALID;
  const saturation = clamp(s.value / 100, 0, 1);
  const lightness = clamp(l.value / 100, 0, 1);
  const turn = (((degrees % 360) + 360) % 360) / 30;
  const reach = saturation * Math.min(lightness, 1 - lightness);
  return {
    channels: [0, 8, 4].map((offset) => {
      const k = (offset + turn) % 12;
      return lightness - reach * Math.max(-1, Math.min(k - 3, 9 - k, 1));
    }),
  };
}

/** OKLab to encoded sRGB 0 – 1, or `outside` beyond the sRGB gamut, which no sRGB screen paints. */
function fromOklab(lightness, a, b) {
  const l = (lightness + 0.3963377774 * a + 0.2158037573 * b) ** 3;
  const m = (lightness - 0.1055613458 * a - 0.0638541728 * b) ** 3;
  const s = (lightness - 0.0894841775 * a - 1.291485548 * b) ** 3;
  const linear = [
    4.0767416621 * l - 3.3077115913 * m + 0.2309699292 * s,
    -1.2684380046 * l + 2.6097574011 * m - 0.3413193965 * s,
    -0.0041960863 * l - 0.7034186147 * m + 1.707614701 * s,
  ];
  const encoded = linear.map((channel) =>
    channel <= 0.0031308 ? 12.92 * channel : 1.055 * channel ** (1 / 2.4) - 0.055,
  );
  // Half a step of an 8-bit channel either side: what still rounds onto the screen's range.
  const inside = encoded.every((channel) => channel >= -0.5 / 255 && channel <= 1 + 0.5 / 255);
  return inside ? { channels: encoded } : { outside: true };
}

const lightnessOf = ({ value, unit }) =>
  unit === "%" ? clamp(value / 100, 0, 1) : unit === "" ? clamp(value, 0, 1) : null;
const axisOf = ({ value, unit }) => (unit === "%" ? (value / 100) * 0.4 : unit === "" ? value : null);

function fromOklch({ channels: [l, c, h], legacy }) {
  const lightness = lightnessOf(l);
  const chroma = axisOf(c);
  const degrees = hue(h);
  if (legacy || lightness === null || chroma === null || degrees === null) return INVALID;
  const radians = (degrees * Math.PI) / 180;
  const reach = Math.max(chroma, 0);
  return fromOklab(lightness, reach * Math.cos(radians), reach * Math.sin(radians));
}

function fromOklabArguments({ channels: [l, a, b], legacy }) {
  const lightness = lightnessOf(l);
  const [x, y] = [axisOf(a), axisOf(b)];
  if (legacy || lightness === null || x === null || y === null) return INVALID;
  return fromOklab(lightness, x, y);
}

const FUNCTIONS = {
  rgb: fromRgb,
  rgba: fromRgb,
  hsl: fromHsl,
  hsla: fromHsl,
  oklch: fromOklch,
  oklab: fromOklabArguments,
};

const TRANSLUCENT = { problem: "it is translucent, so what shows through it decides its contrast" };

function fromHex(text) {
  const digits = text.slice(1);
  if (!/^(?:[0-9a-f]{3,4}|[0-9a-f]{6}|[0-9a-f]{8})$/i.test(digits)) return { problem: `${text} is not a hex colour` };
  const full = digits.length <= 4 ? [...digits].map((digit) => digit + digit).join("") : digits;
  if (full.length === 8 && full.slice(6).toLowerCase() !== "ff") return TRANSLUCENT;
  return { rgb: [0, 2, 4].map((offset) => Number.parseInt(full.slice(offset, offset + 2), 16)) };
}

/**
 * The colour *text* paints, as `{ rgb: [r, g, b] }` with 0 – 255 channels, or `{ problem }`
 * naming why it cannot be measured.
 */
export function readColour(text) {
  const value = text.trim();
  if (value.startsWith("#")) return fromHex(value);
  const named = NAMED.get(value.toLowerCase());
  if (named) return fromHex(named);
  if (/^transparent$/i.test(value)) return { problem: "it is transparent, so what shows through it decides its contrast" };
  if (/^currentcolor$/i.test(value)) return { problem: "it takes the colour of the text around it, which differs from one element to the next" };
  const call = /^([a-z-]+)\(([^()]*)\)$/i.exec(value);
  const name = (call?.[1] ?? /^([a-z-]+)\(/i.exec(value)?.[1])?.toLowerCase();
  const convert = call ? FUNCTIONS[name] : undefined;
  if (!convert) {
    return { problem: name ? `this check does not read ${name}()` : `${value} is not a colour this check reads` };
  }
  const parsed = argumentsOf(call[2]);
  if (!parsed) return { problem: `${value} does not parse as ${name}()` };
  const result = convert(parsed);
  if (result.invalid) return { problem: `${value} does not parse as ${name}()` };
  if (parsed.alpha < 1) return TRANSLUCENT;
  if (result.outside) return { problem: "it lies outside sRGB, so what a screen paints for it is the screen's own choice" };
  return { rgb: toBytes(result.channels) };
}

/** `#rrggbb` for 0 – 255 channels, for a message. */
export const hexOf = (rgb) => `#${rgb.map((channel) => channel.toString(16).padStart(2, "0")).join("")}`;

/** sRGB channel → linear light, per WCAG 2.1 relative luminance. */
function linearise(channel) {
  const scaled = channel / 255;
  return scaled <= 0.04045 ? scaled / 12.92 : ((scaled + 0.055) / 1.055) ** 2.4;
}

function relativeLuminance(rgb) {
  const [red, green, blue] = rgb.map(linearise);
  return 0.2126 * red + 0.7152 * green + 0.0722 * blue;
}

/** WCAG 2.1 contrast ratio between two colours, 1.0 – 21.0: the computation the palettes' own gate makes. */
export function contrastRatio(a, b) {
  const [darker, lighter] = [relativeLuminance(a), relativeLuminance(b)].sort((x, y) => x - y);
  return (lighter + 0.05) / (darker + 0.05);
}

/**
 * APCA lightness contrast (Lc) of *text* on *background*, by the APCA-W3 0.0.98G-4g constants,
 * as the palettes' own gate measures it: positive for dark on light, negative for light on dark.
 */
export function apcaContrast(text, background) {
  const luminance = (rgb) => {
    const [red, green, blue] = rgb.map((channel) => (channel / 255) ** 2.4);
    const y = 0.2126729 * red + 0.7151522 * green + 0.072175 * blue;
    return y > 0.022 ? y : y + (0.022 - y) ** 1.414;
  };
  const textY = luminance(text);
  const backgroundY = luminance(background);
  if (Math.abs(backgroundY - textY) < 0.0005) return 0;
  if (backgroundY > textY) {
    const sapc = (backgroundY ** 0.56 - textY ** 0.57) * 1.14;
    return sapc < 0.1 ? 0 : (sapc - 0.027) * 100;
  }
  const sapc = (backgroundY ** 0.65 - textY ** 0.62) * 1.14;
  return sapc > -0.1 ? 0 : (sapc + 0.027) * 100;
}
