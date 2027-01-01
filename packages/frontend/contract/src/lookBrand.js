import { apcaContrast, contrastRatio } from "./contrast.js";
import manifest from "./tokens.manifest.json" with { type: "json" };

// Work in the same integer sRGB channels as the exported opaque hex values.
function rgb(hex) {
  if (!/^#[a-f0-9]{6}$/i.test(hex)) throw new Error("Expected an opaque six-digit hex colour");
  return hex.slice(1).match(/../g).map(channel => parseInt(channel, 16));
}
function mix(from, to, amount) {
  const end = rgb(to);
  const bytes = rgb(from).map((start, i) => Math.round(start + (end[i] - start) * amount));
  return "#" + bytes.map(n => n.toString(16).padStart(2, "0")).join("");
}

const pairs = [...manifest.textPairs, ...manifest.nonTextPairs];
const defaults = new Map(manifest.tokens.map(({ name, values }) => [name, values]));

function checkContrast(theme, overrides, colors) {
  const read = name => rgb(colors[name] ?? overrides[name] ?? defaults.get(name)[theme.name]);
  return function passes({ fg, bg, reading }) {
    const ink = read(fg);
    const fill = read(bg);
    if (!reading) return contrastRatio(ink, fill) >= manifest.nonTextMinimumContrast;
    return contrastRatio(ink, fill) >= theme.minimumContrast &&
      Math.abs(apcaContrast(ink, fill)) >= manifest.apca.minimumLc[reading];
  };
}

// Keep the chosen navigation surface as close as possible to the original.
// Try both label polarities at each step. The current item reverses them and
// retains its inset mark even when the action colour matches the navigation.
export function navigationTokens(surface, theme, overrides) {
  const colors = {};
  const passes = checkContrast(theme, overrides, colors);
  const checks = pairs.filter(({ fg, bg }) => [fg, bg].some(name =>
    name.startsWith("--color-sidebar-") || name.startsWith("--color-nav-current-")));
  for (let step = 0; step <= 100; step++) {
    for (const [end, ink] of [["#000000", "#ffffff"], ["#ffffff", "#09141b"]]) {
      const background = mix(surface, end, step / 100);
      Object.assign(colors, {
        "--color-sidebar-bg": background,
        "--color-sidebar-fg": ink,
        "--color-sidebar-muted": mix(ink, background, 0.1),
        "--color-sidebar-accent": mix(background, ink, 0.1),
        "--color-nav-current-bg": ink,
        "--color-nav-current-fg": background,
      });
      if (checks.every(passes)) return colors;
    }
  }
  throw new Error(`No legible navigation colour for ${theme.name}`);
}

// The brand is a starting colour. Search toward the legible end of the ramp
// independently for fills and ink. Keep status colours and high contrast intact.
export function brandTokens(brand, theme, overrides) {
  const dark = theme.appearance === "dark";
  const end = dark ? "#ffffff" : "#000000";
  const label = dark ? "#09141b" : "#ffffff";
  const tint = mix(label, brand, dark ? 0.1 : 0.06);
  const colors = {
    "--color-brand-primary-contrast": label,
    "--color-brand-primary-soft": tint,
    "--color-interactive-selected": tint,
    "--color-nav-current-fg": label,
    "--color-tab-current-bg": tint,
  };
  const passes = checkContrast(theme, overrides, colors);
  function shade(names) {
    const checks = pairs.filter(({ fg, bg }) => names.includes(fg) || names.includes(bg));
    for (let step = 0; step <= 100; step++) {
      const candidate = mix(brand, end, step / 100);
      for (const name of names) colors[name] = candidate;
      if (checks.every(passes)) return candidate;
    }
    throw new Error(`No legible shade for ${theme.name} (${names.join(", ")})`);
  }
  const fill = shade(["--color-brand-primary", "--color-chart-1", "--color-nav-current-bg"]);
  shade(["--color-fg-accent", "--color-tab-current-fg"]);
  // At the end of the ramp, hover back towards the label instead.
  const hover = contrastRatio(rgb(fill), rgb(end)) < 1.08 ? label : end;
  colors["--color-brand-primary-hover"] = mix(fill, hover, 0.12);
  for (const pair of pairs) {
    if ((pair.fg in colors || pair.bg in colors) && !passes(pair)) {
      throw new Error(`Brand colour fails ${pair.id} in ${theme.name}`);
    }
  }
  return colors;
}
