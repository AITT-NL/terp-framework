// ADR 0246 experiments. These are app token sheets, not extra framework palettes.
// Keep geometry independent of the selected palette. A colour on :root would also
// win on the high-contrast palette and bleed into new themes.
type Tokens = Record<string, string>;

interface Paint {
  canvas: string;
  surface: string;
  ink: string;
  muted: string;
  line: string;
  edge: string;
  brand: string;
  label: string;
  hover: string;
  tint: string;
  accent: string;
  chart3?: string;
  sidebar: { background: string; ink: string; muted: string; selected: string };
}

function colours(p: Paint): Tokens {
  return {
    "--color-bg-canvas": p.canvas,
    "--color-bg-summary": p.canvas,
    "--color-bg-surface": p.surface,
    "--color-bg-raised": p.surface,
    "--color-bg-subtle": p.surface,
    "--color-neutral-0": p.surface,
    "--color-neutral-50": p.canvas,
    "--color-neutral-200": p.line,
    "--color-neutral-600": p.muted,
    "--color-neutral-900": p.ink,
    "--color-fg-default": p.ink,
    "--color-fg-muted": p.muted,
    "--color-fg-accent": p.accent,
    "--color-border-default": p.line,
    "--color-border-subtle": p.line,
    "--color-border-strong": p.edge,
    "--color-brand-primary": p.brand,
    "--color-brand-primary-contrast": p.label,
    "--color-brand-primary-hover": p.hover,
    "--color-brand-primary-soft": p.tint,
    "--color-interactive-selected": p.tint,
    "--color-sidebar-bg": p.sidebar.background,
    "--color-sidebar-fg": p.sidebar.ink,
    "--color-sidebar-muted": p.sidebar.muted,
    "--color-sidebar-accent": p.sidebar.selected,
    "--color-chart-1": p.brand,
    ...(p.chart3 ? { "--color-chart-3": p.chart3 } : {}),
  };
}

export interface ReferenceLook {
  name: string;
  density: "comfortable" | "compact";
  form: Tokens;
  midday: Paint;
  night: Paint;
}

const square = {
  "--radius-control": "0px",
  "--radius-container": "0px",
  "--radius-sm": "0px",
  "--radius-md": "0px",
  "--radius-lg": "0px",
};

export const looks: Record<string, ReferenceLook> = {
  civic: {
    name: "Civic",
    density: "comfortable",
    form: {
      ...square,
      "--font-family-heading": 'Rockwell, "Bitstream Charter", Georgia, serif',
      "--font-weight-heading": "700",
      "--font-size-base": "1.125rem",
      "--font-size-sm": "0.9375rem",
      "--page-title-size": "2.25rem",
      "--shell-header-height": "4rem",
      "--density-comfortable-control-min-height": "3rem",
      "--motion-duration-instant": "0ms",
      "--motion-duration-fast": "0ms",
      "--motion-duration-base": "0ms",
      "--motion-duration-slow": "0ms",
    },
    midday: {
      canvas: "#ffffff", surface: "#f6f1fa", ink: "#1e1a24", muted: "#504659",
      line: "#e0d8e8", edge: "#7d7389", brand: "#74389c", label: "#ffffff",
      hover: "#5c2b7e", tint: "#f3ebf9", accent: "#602780", chart3: "#a3542b",
      sidebar: { background: "#f6f1fa", ink: "#1e1a24", muted: "#504659", selected: "#eee3f6" },
    },
    night: {
      canvas: "#131118", surface: "#1c1923", ink: "#eeeaf3", muted: "#dcd4e8",
      line: "#383343", edge: "#867d93", brand: "#dec3fc", label: "#1d0f2b",
      hover: "#ead4ff", tint: "#32223e", accent: "#e4d2f5",
      sidebar: { background: "#1c1923", ink: "#eeeaf3", muted: "#dcd4e8", selected: "#43205f" },
    },
  },
  dispatch: {
    name: "Dispatch",
    density: "compact",
    form: {
      ...square,
      "--font-family-sans": '"Arial Narrow", "Liberation Sans", sans-serif',
      "--font-family-heading": 'ui-monospace, "Liberation Mono", monospace',
      "--font-weight-heading": "600",
      "--font-size-base": "0.8125rem",
      "--font-size-sm": "0.8125rem",
      "--font-size-caption": "0.75rem",
      "--page-title-size": "1.25rem",
      "--page-section-gap": "0.75rem",
      "--shell-header-height": "2.5rem",
      "--shell-sidebar-width-expanded": "14rem",
      "--shell-sidebar-width-collapsed": "3.5rem",
      "--shell-gutter": "1rem",
      "--motion-duration-fast": "100ms",
    },
    midday: {
      canvas: "#eff4f1", surface: "#f7faf8", ink: "#101714", muted: "#384840",
      line: "#c0cbc6", edge: "#67756f", brand: "#00697e", label: "#ffffff",
      hover: "#005263", tint: "#e1f3f5", accent: "#004e61",
      sidebar: { background: "#121815", ink: "#e8f5f0", muted: "#ceddd6", selected: "#1b3435" },
    },
    night: {
      canvas: "#0d1210", surface: "#141a18", ink: "#ebf5f0", muted: "#cddbd6",
      line: "#26302c", edge: "#6b7a74", brand: "#67deee", label: "#04181c",
      hover: "#87e8fa", tint: "#0e3236", accent: "#83e6f5",
      sidebar: { background: "#060908", ink: "#ebf5f0", muted: "#cddbd6", selected: "#1b3435" },
    },
  },
  livery: {
    name: "Livery",
    density: "comfortable",
    form: {
      "--radius-control": "0.75rem",
      "--radius-container": "1rem",
      "--radius-md": "0.75rem",
      "--radius-lg": "1rem",
      "--font-family-heading": 'ui-rounded, "Avenir Next", Inter, sans-serif',
      "--font-weight-heading": "800",
      "--font-size-base": "0.9375rem",
      "--page-title-size": "2rem",
      "--shell-sidebar-width-expanded": "15.5rem",
      "--shell-sidebar-width-collapsed": "4.5rem",
      "--density-comfortable-control-min-height": "2.5rem",
      "--motion-duration-base": "240ms",
    },
    midday: {
      canvas: "#fcf4f7", surface: "#ffffff", ink: "#2a1621", muted: "#5c3c4d",
      line: "#eedde5", edge: "#917783", brand: "#b3145e", label: "#ffffff",
      hover: "#8f0f4b", tint: "#fbe3ee", accent: "#8f0f4b",
      sidebar: { background: "#8f0f4b", ink: "#ffffff", muted: "#ffdeeb", selected: "#640d36" },
    },
    night: {
      canvas: "#170e13", surface: "#22161d", ink: "#f8edf2", muted: "#e9d2de",
      line: "#3a2a33", edge: "#8c7281", brand: "#ffbada", label: "#2a0716",
      hover: "#ffd1e1", tint: "#4a1f33", accent: "#ffc2dc",
      sidebar: { background: "#5e0a33", ink: "#ffffff", muted: "#ffdeeb", selected: "#811746" },
    },
  },
};

function block(selector: string, values: Tokens) {
  const declarations = Object.entries(values).map(([key, value]) => `  ${key}: ${value};`);
  return `${selector} {\n${declarations.join("\n")}\n}\n`;
}

export function lookSheet(look: ReferenceLook): string {
  const light = colours(look.midday);
  const dark = colours(look.night);
  return block(":root", look.form)
    + block("[data-theme='midday'], [data-theme='light']", light)
    + block("[data-theme='night'], [data-theme='midnight']", dark)
    + `@media (prefers-color-scheme: light) {\n${block(":root:not([data-theme])", light)}}\n`
    + `@media (prefers-color-scheme: dark) {\n${block(":root:not([data-theme])", dark)}}\n`;
}
