import fs from "node:fs";
import { fileURLToPath } from "node:url";

import { describe, expect, it } from "vitest";

import { APPEARANCE_MECHANISM_TOKENS } from "./appearance-mechanism.js";
import { parseRules } from "./css-rules.js";

// The published token manifest: the same tokens as machine-readable data.
//
// It exists because three consumers could not get the list any other way. A theme editor had
// to hard-code its own copy — `tokens.json` is Style-Dictionary-shaped and was never exported
// from the package, only the compiled CSS was. An agent editing a theme had to infer names
// from whatever it found in `node_modules`, with no way to tell which tokens are safe to theme
// or which must stay legible against which. A human had no list at all.
//
// A manifest that disagrees with the stylesheet beside it is worse than none, because it is
// the copy a tool trusts. So it is generated in the same run from the same sources, and these
// tests hold the two together.

const here = (name) => fileURLToPath(new URL(name, import.meta.url));

const manifest = JSON.parse(fs.readFileSync(here("./tokens.manifest.json"), "utf8"));
const tokensCss = fs.readFileSync(here("./tokens.css"), "utf8");
const pairsSource = JSON.parse(fs.readFileSync(here("../token-pairs.json"), "utf8"));
const registry = JSON.parse(fs.readFileSync(here("../themes.json"), "utf8"));

const rules = parseRules(tokensCss);
// The rule whose selector LIST names `selector`: a renamed theme's rule lists its earlier names
// beside its own (themes.json aliases).
const declarationsFor = (selector) =>
  rules.find((rule) => rule.selector.split(",").map((part) => part.trim()).includes(selector))
    .declarations;
const base = declarationsFor(":root");

/** Each theme's own block: the base on `:root`, every other on its attribute selector. */
const blocks = new Map(
  registry.themes.map((theme) => [
    theme.name,
    theme.name === registry.base ? base : declarationsFor(`[data-theme='${theme.name}']`),
  ]),
);

const tokenByName = new Map(manifest.tokens.map((token) => [token.name, token]));

describe("token manifest", () => {
  it("names exactly the tokens the base root declares", () => {
    // Either direction is a real failure: a token missing from the manifest is invisible to
    // every tool that reads it, and a token in the manifest that the sheet does not declare
    // is a control that would silently do nothing.
    //
    // The appearance switch is the exception and is subtracted by name. It is the theme's own
    // `appearance` in the form a stylesheet can branch on, not a value anyone designs, and its
    // values are `block` / `none` — a theme editor offering that pair offers a way to break the
    // switch rather than a way to theme anything. The list is exact, so a third such property
    // has to arrive here and say the same thing about itself.
    const manifestNames = manifest.tokens.map((token) => token.name).sort();
    const declaredNames = [...base.keys()].filter(
      (name) => !APPEARANCE_MECHANISM_TOKENS.includes(name),
    );
    expect(manifestNames).toEqual(declaredNames.sort());
    // And they really are declared — subtracting a name that is not there would hide a
    // manifest gap rather than an exemption.
    for (const name of APPEARANCE_MECHANISM_TOKENS) {
      expect(base.has(name), `${name} is not declared on the base root`).toBe(true);
    }
  });

  it("publishes the theme list the sheet was generated from", () => {
    // This is the list a consumer builds a theme picker from, and the set of keys a `values`
    // map is allowed to use. A manifest naming a theme the sheet has no block for would hand
    // a tool a theme it cannot apply.
    expect(manifest.base).toBe(registry.base);
    expect(manifest.systemDark).toBe(registry.systemDark);
    // `aliases` on every theme, empty where it has none, so a tool mapping a stored or
    // hand-written old name (dark, midnight, light) to today's needs no special case.
    expect(manifest.themes).toEqual(
      registry.themes.map(({ name, label, appearance, description, minimumContrast, aliases }) => ({
        name,
        label,
        aliases: aliases ?? [],
        appearance,
        description,
        minimumContrast: minimumContrast ?? 4.5,
      })),
    );
    for (const theme of manifest.themes) {
      expect(blocks.has(theme.name), `${theme.name} has no block in the sheet`).toBe(true);
    }
  });

  it("publishes an effective contrast floor on every theme, never below AA", () => {
    // The floor is published as a number on EVERY theme, including the four that take the
    // default, because the consumer this file exists for is a theme editor holding an app's own
    // palette to the same bar. A field present only on `contrast` would make the other four
    // "unknown", and a consumer that guesses is a consumer that can disagree with the gate.
    //
    // `tokens.contrast.test.js` reads these numbers rather than the registry, so a wrong value
    // here does not merely mislead a reader — it moves the bar the framework's own palettes are
    // measured against, and the theme-list assertion above is what stops it from moving.
    for (const theme of manifest.themes) {
      expect(typeof theme.minimumContrast, `${theme.name} floor type`).toBe("number");
      expect(theme.minimumContrast, `${theme.name} floor`).toBeGreaterThanOrEqual(4.5);
    }
    // And the mechanism must still be exercised by at least one theme, or "publishes a floor"
    // decays into publishing the same constant five times.
    expect(
      manifest.themes.filter((theme) => theme.minimumContrast > 4.5).map((t) => t.name),
    ).not.toEqual([]);
    // The non-text floor is one number for the whole file, not one per theme, because WCAG
    // defines no AAA tier for non-text contrast. Published at the top level so the two pairing
    // sections cannot be read as sharing a bar — and asserted as BELOW every text floor, which
    // is the relationship a consumer would otherwise have to infer.
    expect(manifest.nonTextMinimumContrast).toBe(3);
    for (const theme of manifest.themes) {
      expect(
        manifest.nonTextMinimumContrast,
        `${theme.name}: the non-text bar must not exceed the text bar`,
      ).toBeLessThan(theme.minimumContrast);
    }
    // The APCA floors, which the gate reads back the same way, published with the build they
    // were measured under because an Lc means nothing without its constants. Pinned whole: a
    // floor that moved is a decision for ADR 0170 to record, not a side effect of editing the
    // builder, and the gate would follow it silently because it reads this value.
    expect(manifest.apca).toEqual({
      version: "0.0.98G-4g",
      minimumLc: { body: 90, secondary: 75, incidental: 60 },
    });
  });

  it("records the value each token resolves to, in every theme", () => {
    // `values` carries only the themes that declare the token; a theme absent from it inherits
    // the base value. That is the cascade stated as data, so both halves are checked: a
    // recorded value must match the theme's own block, and an omission must mean the block
    // really does not declare it.
    for (const token of manifest.tokens) {
      for (const [name, block] of blocks) {
        const recorded = token.values[name];
        if (recorded === undefined) {
          expect(
            block.has(token.name),
            `${token.name} is omitted for ${name} but ${name} declares it`,
          ).toBe(false);
        } else {
          expect(recorded, `${token.name} in ${name}`).toBe(block.get(token.name));
        }
      }
      // The base value is never omitted: it is what every other theme falls back to.
      expect(token.values[registry.base], `${token.name} base value`).toBe(
        base.get(token.name),
      );
      expect(Object.keys(token.values)[0], `${token.name} value order`).toBe(registry.base);
    }
  });

  it("names no theme in a values map that the theme list omits", () => {
    const known = new Set(manifest.themes.map((theme) => theme.name));
    for (const token of manifest.tokens) {
      expect(
        Object.keys(token.values).filter((name) => !known.has(name)),
        token.name,
      ).toEqual([]);
    }
  });

  it("marks a token themeable exactly when some non-base theme overrides it", () => {
    // This is the flag an editor uses to decide whether to offer a per-theme control, so
    // getting it wrong means either a missing control or one that has no effect.
    const overlays = registry.themes.filter((theme) => theme.name !== registry.base);
    for (const token of manifest.tokens) {
      const overridden = overlays.some((theme) => blocks.get(theme.name).has(token.name));
      expect(token.themeable, `${token.name} themeable`).toBe(overridden);
      // Geometry is declared once and inherited, so a non-themeable token carries exactly one
      // value. A themeable one carries every theme's, because each theme is a full colour set.
      expect(Object.keys(token.values), `${token.name} values`).toHaveLength(
        overridden ? registry.themes.length : 1,
      );
    }
  });

  it("gives every token a category from its source family", () => {
    // `zIndex.base` flattens to `--z-index-base`; splitting the CSS name would call its
    // family `z`, which is why the category comes from the source tree instead.
    const categories = new Set(manifest.tokens.map((token) => token.category));
    expect(categories.has("z")).toBe(false);
    expect(categories.has("zIndex")).toBe(true);
    for (const token of manifest.tokens) {
      expect(token.category, token.name).toBeTruthy();
    }
  });

  it("publishes the pairings the contrast gate enforces, unchanged", () => {
    // The manifest is a claim about what is guaranteed; the gate is what guarantees it. If
    // the two lists could differ, the published claim would be unverified.
    expect(manifest.textPairs).toEqual(pairsSource.textPairs);
    expect(manifest.nonTextPairs).toEqual(pairsSource.nonTextPairs);
  });

  it("publishes both sections, so a missing one cannot read as no requirement", () => {
    // `nonTextPairs` reached the manifest by being added to the builder's literal, which is a
    // line that can be deleted without any other test noticing: a consumer would then see only
    // the text pairings and read the absence of a boundary pairing as "nothing is required
    // here" rather than "held in a section you were not given". Both sections are named
    // explicitly rather than derived, because deriving them from the source file is what the
    // assertion above already does — this one is about the shape the package publishes.
    expect(Array.isArray(manifest.textPairs)).toBe(true);
    expect(Array.isArray(manifest.nonTextPairs)).toBe(true);
    expect(manifest.nonTextPairs.length).toBeGreaterThan(0);
  });

  it("references only tokens that exist, in both directions of every pairing", () => {
    // Both sections. A typo in a token name is the failure this catches, and it is the only
    // check that catches it for a pairing naming a token the sheet declares nowhere — the
    // contrast gate would report it as an undefined declaration, which reads as a sheet
    // problem rather than as a pairing problem.
    for (const pair of [...manifest.textPairs, ...manifest.nonTextPairs]) {
      expect(tokenByName.has(pair.fg), `${pair.id} fg ${pair.fg}`).toBe(true);
      expect(tokenByName.has(pair.bg), `${pair.id} bg ${pair.bg}`).toBe(true);
    }
  });

  it("publishes a role as a reference to its scale step, spelled the way the sheet spells it", () => {
    // ADR 0223's four roles default to the step their readers used before, by reference, so a
    // theme that moves the step moves the role with it until it sets the role itself. The
    // source writes a reference in Style Dictionary's own syntax, `{radius.md}`, which no
    // consumer can read: scoped onto an element, as the Studio's preview scopes the shipped
    // values, the browser drops it and the preview shows the inherited value instead.
    const roles = {
      "--page-title-size": "var(--font-size-xl)",
      "--page-section-gap": "var(--space-6)",
      "--font-family-heading": "var(--font-family-sans)",
      "--font-weight-heading": "var(--font-weight-semibold)",
      "--radius-control": "var(--radius-md)",
      "--radius-container": "var(--radius-lg)",
    };
    for (const [name, reference] of Object.entries(roles)) {
      const token = tokenByName.get(name);
      expect(token, `${name} is not published`).toBeDefined();
      expect(token.values, name).toEqual({ [registry.base]: reference });
      // Theme-invariant, like every type and shape token: a per-theme control for it would
      // let an app's corners change when someone switched palette.
      expect(token.themeable, `${name} themeable`).toBe(false);
    }
    // And no value anywhere leaks the source's syntax, while every reference names a token
    // the manifest itself publishes, so a consumer can resolve it from this file alone.
    for (const token of manifest.tokens) {
      for (const [theme, value] of Object.entries(token.values)) {
        expect(value, `${token.name} in ${theme}`).not.toMatch(/[{}]/);
        for (const [, target] of value.matchAll(/var\((--[a-z0-9-]+)\)/g)) {
          expect(tokenByName.has(target), `${token.name} refers to ${target}`).toBe(true);
        }
      }
    }
  });

  it("publishes the part, type, readers and fallback of every component role", () => {
    const parts = JSON.parse(fs.readFileSync(here("../component-roles.json"), "utf8"));
    const roles = manifest.tokens.filter(({ role }) => role);
    expect(roles.map(({ name }) => name).sort()).toEqual(Object.keys(parts).sort());
    for (const { name, role, themeable, values } of roles) {
      expect(role, name).toEqual({
        ...parts[name],
        kind: themeable ? "paint" : "form",
        fallback: base.get(name),
      });
      expect(role.readers.length, name).toBeGreaterThan(0);
      expect(new Set(Object.values(values)), name).toEqual(new Set([role.fallback]));
      if (themeable) {
        expect(role.type).toBe("opaque-color");
        expect(manifest.textPairs.some(({ fg, bg, reading }) =>
          (fg === name || bg === name) && reading === "secondary"), name).toBe(true);
      }
    }
  });

  it("says it is generated", () => {
    // The file is committed, so the next person to open it needs to know editing it is futile.
    expect(manifest.$comment).toContain("Generated");
    expect(manifest.$comment).toContain("build-tokens.mjs");
  });
});
