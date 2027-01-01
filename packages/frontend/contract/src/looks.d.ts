type Tokens = Record<string, string>;

interface Paint {
  canvas: string;
  summary?: string;
  surface: string;
  subtle?: string;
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
  current: { background: string; ink: string };
  sidebar: { background: string; ink: string; muted: string; selected: string };
}

export interface LookShell {
  density: "comfortable" | "compact";
  navPlacement: "sidebar" | "header";
  contentWidth: "full" | "measured";
}

export interface LookOverview {
  summary: "inline" | "columns" | "tiles";
  records: "table" | "grid" | "list";
  gridColumns: "auto" | "two" | "three" | "four";
  detail: "2:1" | "1:1" | "1:2" | "stack";
  createAt: "title" | "toolbar";
}

export interface LookAppearance {
  mark: import("./marks.js").MarkName;
  symbols: "standard" | "nautical" | "editorial" | "technical" | "rounded" | "geometric" | "botanical" | "orbital" | "modular";
  composition: "standard" | "dashboard" | "index" | "console" | "gallery" | "inspector" | "report" | "monitor" | "board";
  signIn: "card" | "coast" | "masthead" | "signal" | "petals" | "compass" | "leaves" | "orbit" | "weave";
  hubLayout: "cards" | "feature" | "register" | "rows" | "launcher" | "split" | "chapters" | "metrics" | "board";
  formLayout: "standard" | "panel" | "numbered" | "aligned" | "focus" | "split" | "letter" | "rail" | "columns";
  detailLayout: "standard" | "highlights" | "register" | "ledger" | "tiles" | "sidebar" | "article" | "metrics" | "bands";
  listMarker: "auto" | "plain" | "initials" | "number";
  icons: "line" | "sharp" | "duotone" | "solid";
  buttonFace: "solid" | "outline" | "tonal" | "raised";
  iconSide: "start" | "end";
  navFrame: "flush" | "floating";
  navLabels: "beside" | "below";
  indicator: "bar" | "underline" | "dot";
  mobileNav: "menu" | "top" | "bottom";
  mobileMenu: "drawer" | "sheet" | "panel";
  actionAlign: "end" | "near" | "below";
}
export const appearanceOptions: { readonly [K in keyof LookAppearance]: readonly LookAppearance[K][] };
export const overviewOptions: { readonly [K in keyof LookOverview]: readonly LookOverview[K][] };
export const defaultAppearance: LookAppearance;
export const defaultOverview: LookOverview;
export function overviewSource(options: LookOverview, appearance?: LookAppearance): string;

export interface Look {
  overview: LookOverview;
  appearance: LookAppearance;
  name: string;
  shell: LookShell;
  form: Tokens;
  midday: Paint;
  night: Paint;
}

export const looks: Readonly<Record<string, Look>>;
export const componentOptions: Readonly<Record<string, readonly string[]>>;
export function lookSheet(groups: {
  colors?: Look;
  type?: Look;
  shape?: Look;
  brand?: string;
  navColor?: string;
  components?: Tokens;
}): string;
