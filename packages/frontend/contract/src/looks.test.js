import { spawnSync } from "node:child_process";
import { fileURLToPath } from "node:url";
import { expect, it } from "vitest";
import { componentOptions, looks, lookSheet, overviewSource } from "./looks.js";
import { marks, markSvg } from "./marks.js";
import { parseRules } from "./css-rules.js";
import { contrastRatio, apcaContrast } from "./contrast.js";
import manifest from "./tokens.manifest.json" with { type: "json" };

const cli = (...args) => spawnSync(process.execPath, [
  fileURLToPath(new URL("../bin/terp-look.js", import.meta.url)), ...args,
], { encoding: "utf8" });
const full = look => ({ colors: look, type: look, shape: look });

it("lists every starting point and refuses unknown arguments without emitting CSS", () => {
  const help = cli("--help");
  expect(help.status).toBe(0);
  for (const name of Object.keys(looks)) expect(help.stdout).toContain(name);
  for (const args of [["constructor"], ["harbor", "--mark", "--overview"], ["harbor", "--mark", "--nav", "#31416c"], ["harbor", "--overview", "--shell"], ["civic", "--write"], ["dispatch", "--brand"],
    ["harbor", "--brand", "#00ff44;"], ["civic", "--nav", "red"],
    ["harbor", "--shell", "--brand", "#fff000"], ["livery", "--shell", "other"]]) {
    const result = cli(...args);
    expect(result.status).toBe(2);
    expect(result.stdout).toBe("");
  }
});

it.each(Object.keys(looks))("prints the same %s design as the workbench, including layout", name => {
  const look = looks[name];
  const css = lookSheet(full(look));
  expect(cli(name).stdout).toBe(css);
  expect(cli(name, "--mark").stdout).toBe(markSvg(look.appearance.mark));
  expect(cli(name, "--overview").stdout).toEqual(overviewSource(look.overview, look.appearance));
  expect(overviewSource(look.overview, look.appearance)).toContain(JSON.stringify(look.appearance, null, 2));
  expect(overviewSource(look.overview, look.appearance)).toContain(JSON.stringify(look.overview, null, 2));
  for (const name of ["twilight", "evening"]) {
    const rule = parseRules(css).find(r => r.selector.includes(`'${name}'`));
    expect(rule.declarations.get("--color-brand-primary")).toEqual(look.night.brand);
    expect(rule.declarations.has("--color-bg-canvas")).toBe(false);
  }
  expect(JSON.parse(cli(name, "--shell").stdout)).toEqual({ shell: look.shell });
  expect(cli(name, "--brand", "#ffeeaa").stdout).toBe(lookSheet({ ...full(look), brand: "#ffeeaa" }));
  expect(cli(name, "--brand", "#ff7000", "--nav", "#142748").stdout).toBe(
    lookSheet({ ...full(look), brand: "#ff7000", navColor: "#142748" }));
  const rules = parseRules(css);
  expect(Object.fromEntries(rules[0].declarations)).toEqual(look.form);
  for (const [palette, alias] of [["midday", "light"], ["night", "midnight"]]) {
    const index = rules.findIndex(({ selector }) => selector === `[data-theme='${palette}'], [data-theme='${alias}']`);
    expect(index).toBeGreaterThan(0);
    expect(rules[index].declarations.get("--color-brand-primary")).toBe(look[palette].brand);
    expect(rules[index + 1].selector).toBe(":root:not([data-theme])");
    expect(rules[index + 1].declarations).toEqual(rules[index].declarations);
  }
  expect(css).not.toContain("contrast']");
});

it("mixes groups without pinning omitted house style choices", () => {
  expect(lookSheet({})).toBe("");
  const css = lookSheet({ type: looks.dispatch, shape: looks.livery });
  expect(css).toContain("ui-monospace");
  expect(css).toContain("--table-heading-case: uppercase");
  expect(css).toContain("--radius-field: 0.5rem");
  expect(css).not.toContain("--color-");
  expect(css).not.toContain("ui-rounded");
  expect(css).not.toContain("--motion-duration-fast");
  expect(lookSheet({ colors: looks.civic })).not.toContain("--radius");
  expect(() => lookSheet({ brand: "#000000; }" })).toThrow("six-digit");
});

it("accepts only published component choices and writes each override exactly once", () => {
  const form = manifest.tokens.filter(({ role }) => role?.kind === "form").map(t => t.name);
  expect(Object.keys(componentOptions).sort()).toEqual(form.sort());
  for (const [name, values] of Object.entries(componentOptions)) {
    for (const value of values) {
      const css = lookSheet({ ...full(looks.dispatch), components: { [name]: value } });
      expect(css.split(name + ":")).toHaveLength(2);
      expect(parseRules(css)[0].declarations.get(name)).toBe(value);
    }
  }
  for (const components of [{ "--unknown": "1px" }, { "--radius-field": "4px; }" }, { constructor: "0" }]) {
    expect(() => lookSheet({ components })).toThrow("Unknown component option");
  }
});

it("can adjust the navigation without changing any action colours", () => {
  const css = lookSheet({ navColor: "#112233" });
  expect(css).toContain("--color-sidebar-bg: #112233;");
  expect(css).toContain("--color-nav-current-fg: #112233;");
  expect(css).not.toContain("--color-brand-");
  expect(css).not.toContain("contrast']");
  expect(() => lookSheet({ navColor: "#000;" })).toThrow("six-digit");
});

const rgb = hex => hex.slice(1).match(/../g).map(channel => parseInt(channel, 16));

it.each(["#000000", "#FFFFFF", "#1a30bb", "#ef5538", "#fff600", "#87eaff"])(
  "adapts %s for the declared contrast of each palette and preserves high contrast", brand => {
    const css = lookSheet({ brand, navColor: brand });
    expect(css).not.toContain("contrast']");
    expect(css).toContain("[data-theme='evening'], [data-theme='dark']");
    const rules = parseRules(css);
    for (const theme of manifest.themes.filter(t => t.name !== "contrast")) {
      const rule = rules.find(r => r.selector.includes(`'${theme.name}'`));
      const read = name => rgb(rule.declarations.get(name) ?? manifest.tokens.find(t => t.name === name).values[theme.name]);
      expect(read("--color-brand-primary")).not.toEqual(read("--color-brand-primary-hover"));
      for (const pair of [...manifest.textPairs, ...manifest.nonTextPairs]) {
        if (!rule.declarations.has(pair.fg) && !rule.declarations.has(pair.bg)) continue;
        const ink = read(pair.fg);
        const fill = read(pair.bg);
        expect(contrastRatio(ink, fill), pair.id).toBeGreaterThanOrEqual(
          pair.reading ? theme.minimumContrast : manifest.nonTextMinimumContrast);
        if (pair.reading) expect(Math.abs(apcaContrast(ink, fill)), pair.id)
          .toBeGreaterThanOrEqual(manifest.apca.minimumLc[pair.reading]);
      }
    }
  },
);

it("limits the exported TypeScript to known appearance and layout choices", () => {
  const extra = { navColor: "#111111", unknown: "secret", components: { arbitrary: "secret" } };
  const { overview, appearance } = looks.atlas;
  expect(overviewSource({ ...overview, ...extra }, { ...appearance, ...extra })).toBe(overviewSource(overview, appearance));
  expect(() => overviewSource({ ...overview, records: "bad" })).toThrow("records");
  expect(() => overviewSource(overview, { ...appearance, icons: "bad" })).toThrow("icons");
});

it("exports distinct transparent marks from a closed set of paths", () => {
  const paths = Object.values(looks).map(({ appearance }) => marks[appearance.mark]);
  expect(new Set(paths).size).toBe(Object.keys(looks).length);
  for (const [name, path] of Object.entries(marks)) {
    const svg = markSvg(name);
    expect(svg).toContain(`d="${path}"`);
    expect(svg).not.toContain("<rect");
    expect(svg).toContain("prefers-color-scheme: dark");
  }
  for (const name of ["constructor", "<svg>", ["fold"]]) expect(() => markSvg(name)).toThrow("Unknown brand mark");
});

it("exports independent, closed choices for forms and records", () => {
  const designs = Object.values(looks).map(({ appearance }) => appearance);
  for (const key of ["formLayout", "detailLayout"]) {
    expect(new Set(designs.map(appearance => appearance[key])).size).toBe(designs.length);
    expect(() => overviewSource(looks.civic.overview, { [key]: "other" })).toThrow(key);
  }
  const mix = { ...looks.atlas.appearance, formLayout: "numbered", detailLayout: "bands" };
  expect(overviewSource(looks.atlas.overview, mix)).toContain(JSON.stringify(mix, null, 2));
});
