import { useState } from "react";
import { markSvg } from "@terpjs/contract/marks";
import { ICON_NAMES } from "@terpjs/contract";
import {
  appearanceOptions, componentOptions, defaultAppearance, defaultOverview, looks, overviewOptions,
  overviewSource, type LookAppearance, type LookOverview, type LookShell,
} from "@terpjs/contract/looks";
import { AppearanceProvider, Button, Checkbox, Icon, Input, Select, TerpMark, saveBlob, useCopyToClipboard, type Theme } from "@terpjs/react-core";

import manifest from "@terpjs/contract/tokens.manifest.json" with { type: "json" };
import { LookGallery, screens } from "./LookGallery";
import { THEMES } from "./themes";
import styles from "./LookControls.module.css";

function paletteDefault(name: string, theme: Theme) {
  const values = manifest.tokens.find(t => t.name === name)!.values;
  return values[theme as keyof typeof values] ?? values.midday;
}

const presets = [
  { label: "Default", value: "" },
  ...Object.entries(looks).map(([value, look]) => ({ value, label: look.name })),
];
const groups = { colors: "Base colors", type: "Typography", shape: "Shape & spacing" };
const layout = {
  navPlacement: ["sidebar", "header"],
  density: ["comfortable", "compact"],
  contentWidth: ["full", "measured"],
  ...overviewOptions,
  ...appearanceOptions,
} as const;
type Layout = LookShell & LookOverview & LookAppearance;
const labels: Record<keyof Layout, string> = {
  navPlacement: "Navigation", density: "Density", contentWidth: "Content width",
  summary: "Summary", records: "Desktop records",
  mark: "Brand mark", symbols: "Symbol set", composition: "Page layout",
  formLayout: "Form layout", detailLayout: "Record style",
  signIn: "Sign-in design", hubLayout: "Home layout", listMarker: "List markers",
  icons: "Icon style", buttonFace: "Primary button", iconSide: "Icon position",
  navFrame: "Nav frame", navLabels: "Nav labels", indicator: "Active marker", mobileNav: "Phone links", mobileMenu: "Mobile menu",
  gridColumns: "Grid columns", detail: "Detail layout", createAt: "Create action", actionAlign: "Title actions",
};
const basic = ["composition", "mark", "symbols", "navPlacement", "density", "contentWidth", "summary", "records"] as const;
const buttonSettings = ["icons", "buttonFace", "iconSide"] as const;
const sections = [
  ["Sign-in, home & lists", ["signIn", "hubLayout", "listMarker"]],
  ["Forms & records", ["formLayout", "detailLayout"]],
  ["Icons & buttons", buttonSettings],
  ["Navigation & mobile", ["navFrame", "navLabels", "indicator", "mobileNav", "mobileMenu"]],
  ["Grids & actions", ["gridColumns", "detail", "createAt", "actionAlign"]],
] as const;
const componentLabels: Record<string, string> = {
  "--radius-button": "Button corners",
  "--button-label-weight": "Button weight",
  "--radius-field": "Field corners",
  "--field-baseline-width": "Field baseline",
  "--radius-nav": "Nav corners",
  "--card-border-width": "Card border",
  "--card-padding": "Card padding",
  "--table-heading-case": "Column titles",
  "--table-heading-spacing": "Letter spacing",
};
const choiceLabels: Record<string, string> = { "9999px": "Pill", none: "As written", uppercase: "Uppercase" };

export type Design = Layout & Record<keyof typeof groups | "look" | "brand" | "navColor", string> & {
  components: Record<string, string>;
};
type Part = Exclude<keyof Design, "look" | "components">;
const parts = [...Object.keys(groups), ...Object.keys(layout), "brand", "navColor"] as Part[];

function preset(look: string): Design {
  if (look && !Object.hasOwn(looks, look)) throw new Error("Unknown reference look");
  return {
    look, colors: look, type: look, shape: look, brand: "", navColor: "", components: {},
    ...(looks[look]?.overview ?? defaultOverview),
    ...(looks[look]?.appearance ?? defaultAppearance),
    ...(looks[look]?.shell ?? { density: "comfortable", navPlacement: "sidebar", contentWidth: "full" }),
  };
}

// A shared URL can select published options and two six-digit colours.
export function readDesign(params: URLSearchParams): Design {
  const design = preset(params.get("look") ?? "");
  for (const [name, values] of Object.entries(componentOptions)) {
    const value = params.get(name);
    if (value && values.includes(value)) design.components[name] = value;
  }
  for (const key of parts) {
    const value = params.get(key);
    if (value === null) continue;
    if (key === "brand" || key === "navColor") {
      if (/^#[0-9a-f]{6}$/i.test(value)) design[key] = value;
    } else if (key in layout) {
      const options: readonly string[] = layout[key as keyof Layout];
      if (options.includes(value)) Object.assign(design, { [key]: value });
    } else if (value === "" || Object.hasOwn(looks, value)) {
      Object.assign(design, { [key]: value });
    }
  }
  return design;
}

export function designParams(design: Design) {
  const base = preset(design.look);
  const changed = parts.filter(key => design[key] !== base[key]).map(key => [key, design[key]]);
  return { ...Object.fromEntries(changed), ...design.components };
}

// Remember only the most recent custom mix. Use the same allow-list on
// restore as on a shared URL, including after a full-page record navigation.
const savedKey = "terp.workbench.review.previousDesign";
function previousDesign() {
  try {
    const saved = sessionStorage.getItem(savedKey);
    return saved ? readDesign(new URLSearchParams(saved)) : null;
  } catch {
    return null;
  }
}

function ExportFile({ file, text, label }: { file: string; text: string; label: string }) {
  const { copy, copied, failed } = useCopyToClipboard();
  const type = file.endsWith(".svg") ? "image/svg+xml" : file.endsWith(".css") ? "text/css" : file.endsWith(".ts") ? "text/plain" : "application/json";
  return (
    <div className={styles.file}>
      <strong>{file}</strong>
      <span>{label}</span>
      {text ? <>
        <pre tabIndex={0}>{text}</pre>
        <div className={styles.actions}>
          <Button size="sm" variant="secondary" icon={<Icon name={copied ? "check" : "clipboard"} size="1em" />}
            onClick={() => void copy(text)} aria-label={`Copy ${file}`}>{copied ? "Copied" : "Copy"}</Button>
          <Button size="sm" variant="ghost" icon={<Icon name="download" size="1em" />}
            onClick={() => saveBlob(new Blob([text], { type }), file)}>
            Download {file}
          </Button>
        </div>
        {failed && <span role="alert">Copy failed. Select the text or download the file.</span>}
      </> : <span>This combination inherits all tokens.</span>}
    </div>
  );
}

const samples = [
  ["primary", "check", "Save changes"], ["secondary", "edit", "Edit"],
  ["outline", "download", "Download"], ["tonal", "filter", "Filters"],
  ["raised", "plus", "New item"], ["ghost", "refresh", "Refresh"], ["danger", "trash", "Delete"],
] as const;

// Group common drawings first so switching families is easy to compare.
const featured: (typeof ICON_NAMES)[number][] = [
  "hub", "layers", "bell", "grid", "list", "users", "plus", "edit", "settings", "database", "cart", "wallet",
];
const libraryIcons = [...featured, ...ICON_NAMES.filter(name => !featured.includes(name))];

function Library({ design, theme, settings }: {
  design: Design;
  theme: Theme;
  settings: React.ReactNode;
}) {
  const [query, setQuery] = useState("");
  const [size, setSize] = useState<"sm" | "md" | "lg">("md");
  const [sample, setSample] = useState<typeof samples[number] | null>(null);
  const [selected, setSelected] = useState<typeof ICON_NAMES[number]>("hub");
  const snippet = sample
    ? `<Button size="${size}" variant="${sample[0]}" icon={<Icon name="${sample[1]}" size="1em" />}>{label}</Button>`
    : `<Icon name="${selected}" />`;
  const { copy, copied, failed } = useCopyToClipboard();
  const names = libraryIcons.filter(name => name.includes(query.trim().toLowerCase()));
  return (
    <div className={styles.library} role="region" aria-label="Component library" tabIndex={0}>
      <div className={styles.settings} data-theme="evening" data-density="compact">
        {settings}
        <label>Sample size
          <Select value={size} options={[
            { value: "sm", label: "Small" }, { value: "md", label: "Standard" }, { value: "lg", label: "Large" },
          ] as const} onValueChange={setSize} />
        </label>
        <label>Find an icon
          <Input value={query} onChange={event => setQuery(event.target.value)} />
        </label>
        <span className={styles.help}>Select a sample for its JSX.</span>
      </div>
      <AppearanceProvider appearance={design}>
        <div className={styles.samples} data-theme={theme} data-density={design.density}>
          <div className={styles.actions} role="group" aria-label="Button samples">
            {samples.map(item => {
              const [variant, name, label] = item;
              return (
                <Button key={variant} size={size} variant={variant} title={variant}
                  icon={<Icon name={name} size="1em" />} onClick={() => setSample(item)}>
                  {label}
                </Button>
              );
            })}
            <Button size={size} loading>Saving</Button>
            <Button size={size} disabled>Disabled</Button>
          </div>
          <div className={styles.snippet}>
            <code aria-live="polite">{snippet}</code>
            <Button size="sm" variant="secondary" onClick={() => void copy(snippet)}>
              {copied ? "Copied" : "Copy JSX"}
            </Button>
          </div>
          {failed && <span role="alert">Copy failed. Select the code above.</span>}
          <div className={styles.icons} role="group" aria-label="Icon samples">
            {names.map(name => (
              <Button key={name} fullWidth variant="ghost" aria-label={name} title={name}
                aria-pressed={!sample && selected === name}
                onClick={() => { setSelected(name); setSample(null); }}>
                <span className={styles.glyph}><Icon name={name} size="1.5rem" />{name}</span>
              </Button>
            ))}
          </div>
          {!names.length && <span role="status">No matching icons</span>}
        </div>
      </AppearanceProvider>
    </div>
  );
}

export type PhoneWidth = "" | "320" | "390";

export function LookControls({ design, theme, css, change, phone, setPhone, screen, openScreen, comparing, setComparing }: {
  comparing: boolean;
  setComparing: (active: boolean) => void;
  screen: string;
  openScreen: (id: string, design?: Design) => void;
  phone: PhoneWidth;
  setPhone: (width: PhoneWidth) => void;
  design: Design;
  theme: Theme;
  css: string;
  change: (design: Design, theme: Theme) => void;
}) {
  type Panel = "customize" | "library" | "export" | null;
  const [panel, updatePanel] = useState<Panel>(null);
  const setPanel = (next: Panel) => {
    setComparing(false);
    updatePanel(next);
  };
  const [openingPalette, setOpeningPalette] = useState<Theme | null>(null);
  const { look, density, navPlacement, contentWidth } = design;
  const custom = Object.keys(designParams(design)).length > 0;
  const [previous, setPrevious] = useState(previousDesign);
  const selectPreset = (name: string, reset = false, task = screen) => {
    setComparing(false);
    if (name === look && !reset && task === screen) return;
    if (custom) {
      setPrevious(design);
      const params = new URLSearchParams({ look, ...designParams(design) });
      try {
        sessionStorage.setItem(savedKey, params.toString());
      } catch { /* In-memory comparison still works with storage disabled. */ }
    }
    if (task !== screen) openScreen(task, preset(name));
    else change(preset(name), theme);
  };
  const highContrast = theme === "contrast";
  const paint = highContrast ? undefined : looks[design.colors]?.[theme === "midday" ? "midday" : "night"];
  const brand = (!highContrast && design.brand) || paint?.brand || paletteDefault("--color-brand-primary", theme);
  const nav = (!highContrast && design.navColor) || paint?.sidebar.background || paletteDefault("--color-sidebar-bg", theme);
  const overview = overviewSource(design, design);
  const collectionHint = design.composition === "board" && design.records !== "grid"
    ? "Choose grid in Desktop records to show the board."
    : design.composition === "inspector" && design.records !== "list"
      ? "Choose list in Desktop records to show the preview panel." : null;
  const shell = JSON.stringify({
    ...(openingPalette === theme && { defaultTheme: theme }),
    shell: { density, navPlacement, contentWidth },
  }, null, 2) + "\n";
  const set = (key: Part) => (value: string) => {
    // Switching the page layout also selects its starting collection. Otherwise
    // choosing a board from a table would keep the board invisible.
    const screen = key === "composition"
      ? Object.values(looks).find(look => look.appearance.composition === value)?.overview ?? defaultOverview
      : undefined;
    change({ ...design, ...screen, [key]: value }, theme);
  };
  const setting = (key: keyof Layout) => (
    <label key={key}>{labels[key]}
      <Select value={design[key]} options={layout[key].map(value => ({ value, label: value }))}
        onValueChange={set(key)} />
    </label>
  );
  const setComponent = (name: string, value: string) => {
    const components = { ...design.components };
    if (value) components[name] = value;
    else delete components[name];
    change({ ...design, components }, theme);
  };
  return (
    <nav aria-label="Reference looks">
      <div className={styles.tools} data-theme="evening" data-density="compact">
        <div className={styles.bar}>
          {location.protocol === "file:" ? (
            <span className={styles.back}><Icon name="grid" size="1.2em" /><span className={styles.backLabel}>Terp</span></span>
          ) : (
            <a className={styles.back} href="./" aria-label="Back to workbench">
              <Icon name="arrow-left" size="1.2em" /><span className={styles.backLabel}>Workbench</span>
            </a>
          )}
          <div className={styles.compact}>
            <Select aria-label="Starting look" value={look} options={presets}
              onValueChange={value => selectPreset(value)} />
          </div>
          <div className={styles.presets} role="group" aria-label="Starting look">
            {presets.map(({ value, label }) => (
              <Button key={value} size="sm" variant={look === value ? "primary" : "ghost"}
                aria-pressed={look === value} onClick={() => selectPreset(value)}>
                <AppearanceProvider appearance={looks[value]?.appearance}>
                  <span className={styles.emblem}><TerpMark /></span>
                </AppearanceProvider>
                {label}
              </Button>
            ))}
          </div>
          {!phone && <Button variant="secondary" aria-expanded={comparing}
            onClick={() => { setPanel(null); setComparing(!comparing); }}>
            {comparing ? "Close gallery" : "Compare"}
          </Button>}
          {!phone && !comparing && (
            <div className={styles.screens}>
              <Select<string> aria-label="Preview screen" value={screen} onValueChange={openScreen} options={screens} />
            </div>
          )}
          <div className={styles.palette}>
            <Select aria-label="Palette" value={theme} options={THEMES.map(value => ({ value, label: value }))}
              onValueChange={value => change(design, value)} />
          </div>
          <div className={styles.actions}>
            <Button fullWidth variant="secondary" aria-expanded={panel === "customize"}
              onClick={() => setPanel(panel === "customize" ? null : "customize")}>
              Customize
            </Button>
            <Button fullWidth variant="secondary" aria-expanded={panel === "library"}
              onClick={() => setPanel(panel === "library" ? null : "library")}>Library</Button>
            <Button fullWidth variant="secondary" aria-expanded={panel === "export"}
              onClick={() => setPanel(panel === "export" ? null : "export")}>Export</Button>
          </div>
        </div>
        {comparing && (
          <LookGallery screen={screen} theme={theme} select={(name, task) => selectPreset(name, true, task)} />
        )}
        {!comparing && previous && !custom && (
          <div className={styles.restore}>
            <Button size="sm" variant="ghost" onClick={() => change(previous, theme)}>
              Restore custom {looks[previous.look]?.name ?? "Default"}
            </Button>
          </div>
        )}
        {panel === "customize" && (
          <div className={styles.panel} role="region" aria-label="Customize look" tabIndex={0}>
            <div className={styles.settings}>
              {(Object.keys(groups) as (keyof typeof groups)[]).map(key => (
                <label key={key}>{groups[key]}
                  <Select value={design[key]} options={presets} onValueChange={set(key)} />
                </label>
              ))}
              {basic.map(setting)}
              {collectionHint && <span role="status" className={styles.hint}>{collectionHint}</span>}
              <label>Brand color
                <Input type="color" disabled={highContrast} value={brand}
                  onChange={event => set("brand")(event.target.value)} />
              </label>
              <label>Nav color
                <Input type="color" disabled={highContrast} value={nav}
                  onChange={event => set("navColor")(event.target.value)} />
              </label>
              <label>Preview width
                <Select value={phone} options={[
                  { value: "", label: "Window" },
                  { value: "390", label: "Phone · 390px" },
                  { value: "320", label: "Phone · 320px" },
                ] as const} onValueChange={setPhone} />
              </label>
              <Button variant="secondary" disabled={!custom} onClick={() => selectPreset(look, true)}>Reset</Button>
              <div className={styles.hint}>
                {design.brand || design.navColor ? <>
                  Colors adjust for readability. High contrast keeps its own colors.
                  {design.brand && <Button size="sm" variant="ghost" onClick={() => set("brand")("")}>
                    Clear brand {design.brand}
                  </Button>}
                  {design.navColor && <Button size="sm" variant="ghost" onClick={() => set("navColor")("")}>
                    Clear nav {design.navColor}
                  </Button>}
                </> : "Accent colors follow the palette. High contrast keeps its own colors."}
              </div>
              {sections.map(([title, keys]) => (
                <details key={title} className={styles.components}>
                  <summary>{title}</summary>
                  <div className={styles.settings}>{keys.map(setting)}</div>
                </details>
              ))}
              <details className={styles.components}>
                <summary>Component details ({Object.keys(design.components).length} changed)</summary>
                <div className={styles.settings}>
                  {Object.entries(componentOptions).map(([name, values]) => (
                    <label key={name}>{componentLabels[name]}
                      <Select value={design.components[name] ?? ""} options={[
                        { value: "", label: "Inherit" },
                        ...values.map(value => ({ value, label: choiceLabels[value] ?? value })),
                      ]} onValueChange={value => setComponent(name, value)} />
                    </label>
                  ))}
                </div>
              </details>
            </div>
          </div>
        )}
        {panel === "export" && (
          <div className={styles.panel} role="region" aria-label="Export look" tabIndex={0}>
            <p className={styles.hint}>
              Desktop records will open as a {design.records}. The table/card switch only changes the preview.
              {collectionHint && " " + collectionHint}
              {design.composition === "board" && design.records === "grid" && " Supply groupCardsBy on DataView to name your columns."}
              {design.composition === "inspector" && design.records === "list" && " Supply cardPreview on DataView for the record panel."}
            </p>
            <Checkbox label={`Include ${theme} as defaultTheme in layout-contract.json`}
              checked={openingPalette === theme} onChange={checked => setOpeningPalette(checked ? theme : null)}
              hint="Leave unchecked to keep your opening palette. Declare it in one place only." />
            <div className={styles.files}>
              <ExportFile key={css} file="theme.css" text={css}
                label="Merge into frontend/src/theme.css. Keep house-style.css intact." />
              <ExportFile key={overview} file="overview.ts" text={overview}
                label="Pass appearance to renderTerpApp. Use overview for StatGroup, DataView and the create action. Give DetailPage two or three Cards and columns={overview.detail}." />
              <ExportFile key={design.mark} file="favicon.svg" text={markSvg(design.mark)}
                label="Browser tab only. For older starters, remove the placeholder shell.brand.logo pointing to /favicon.svg to use the chosen mark. Keep custom logos." />
              <ExportFile key={shell} file="shell.json" text={shell}
                label="Merge these keys into frontend/layout-contract.json. Keep your brand and routes." />
            </div>
          </div>
        )}
      </div>
      {panel === "library" && <Library design={design} theme={theme} settings={["symbols" as const, ...buttonSettings].map(setting)} />}
    </nav>
  );
}
