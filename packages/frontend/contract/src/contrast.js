/**
 * The two measures the palettes are held to (ADR 0170): the WCAG 2.1 contrast ratio and APCA
 * lightness contrast (Lc), on colours given as sRGB channels, `[red, green, blue]`, 0 – 255.
 *
 * Published so that everything measuring a Terp palette measures it with the same code: the
 * contract's own gate (`tokens.contrast.test.js`) holds the framework's palettes to the floors
 * the token manifest publishes, and `terp/token-contrast` in `@terpjs/eslint-boundaries` holds
 * the colours an app sets to the same floors (ADR 0239). A tool that writes colours can measure
 * them here before it writes. The manifest's `apca.version` is {@link APCA_VERSION}, written from
 * this module, so the floors it publishes and the build that measures them are one number.
 */

/** The APCA build {@link apcaContrast} implements, as the token manifest publishes it. */
export const APCA_VERSION = "0.0.98G-4g";

/** sRGB channel → linear light, per WCAG 2.1 relative luminance. */
function linearise(channel) {
  const scaled = channel / 255;
  return scaled <= 0.04045 ? scaled / 12.92 : ((scaled + 0.055) / 1.055) ** 2.4;
}

/** WCAG 2.1 relative luminance of a colour, 0 – 1. */
export function relativeLuminance(rgb) {
  const [red, green, blue] = rgb.map(linearise);
  return 0.2126 * red + 0.7152 * green + 0.0722 * blue;
}

/** WCAG 2.1 contrast ratio between two colours, 1.0 – 21.0, the same either way round. */
export function contrastRatio(a, b) {
  const [darker, lighter] = [relativeLuminance(a), relativeLuminance(b)].sort((x, y) => x - y);
  return (lighter + 0.05) / (darker + 0.05);
}

/**
 * APCA lightness contrast (Lc) of `text` on `background`, by the APCA-W3 0.0.98G-4g constants.
 *
 * Unlike the WCAG ratio it is not symmetric: dark text on a light ground is measured with one
 * pair of exponents and light text on a dark ground with another, which is what lets it rate
 * light-on-dark the way it reads instead of flattering it. Positive for dark text on light,
 * negative for light text on dark; a floor is held against the magnitude. Near-black is
 * soft-clamped before the exponents, and a result under the low clip reads as no contrast.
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
