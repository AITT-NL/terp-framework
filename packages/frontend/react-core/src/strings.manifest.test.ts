import { readFileSync } from "node:fs";

import { describe, expect, it } from "vitest";

import { LOCALE_NL, defineAppLocales } from "./locale";
import { DEFAULT_STRINGS, PLURAL_CATEGORIES } from "./uiText";

// The published framework-string table against the one the runtime enforces.
//
// `strings.manifest.json` exists so that a check outside the running app — the lint's
// `locale-catalogs-complete` — can hold an app's own catalogs to what `defineAppLocales` and
// `LocaleProvider` refuse when the app starts. It is read out of the app's own node_modules, so
// a release that adds a framework string is caught by the lint of every app with a catalog of
// its own, before the app is deployed, rather than by the app refusing to start.
//
// Both directions of drift are live defects:
//
//   * A key `DEFAULT_STRINGS` has and the manifest omits passes the lint and is refused at
//     startup: the exact failure the manifest exists to move earlier.
//   * A key the manifest lists and `DEFAULT_STRINGS` lacks is worse: the lint asks every app
//     for a string, and the runtime then refuses the app for having it.
//
// Hand-written once from `DEFAULT_STRINGS` and held to it here, as `layout.manifest.json` is
// held to the layout declaration: generating it would need a TypeScript loader in a build step
// this package does not have. A failure below lists the keys to add or remove, in table order.

interface StringsManifest {
  $comment: string;
  pluralCategories: string[];
  strings: Record<string, "text" | "plural">;
}

const manifest: StringsManifest = JSON.parse(
  readFileSync(new URL("./strings.manifest.json", import.meta.url), "utf-8"),
);

describe("strings.manifest.json", () => {
  it("lists every framework string, in table order, and no other", () => {
    expect(Object.keys(manifest.strings)).toEqual(Object.keys(DEFAULT_STRINGS));
  });

  it("gives each string the kind its default has", () => {
    const kinds = Object.fromEntries(
      Object.entries(DEFAULT_STRINGS).map(([key, value]) => [
        key,
        typeof value === "string" ? "text" : "plural",
      ]),
    );
    expect(manifest.strings).toEqual(kinds);
  });

  it("names the plural categories a plural string may use", () => {
    expect(manifest.pluralCategories).toEqual([...PLURAL_CATEGORIES]);
  });

  it("asks of a catalog exactly what defineAppLocales asks", () => {
    // The manifest is only useful if a catalog built from it is accepted and one missing any
    // key it lists is refused. Built from the manifest alone, with no value from LOCALE_NL.
    const strings = Object.fromEntries(
      Object.entries(manifest.strings).map(([key, kind]) => [
        key,
        kind === "text" ? `de:${key}` : { one: `de:${key}`, other: `de:${key}` },
      ]),
    );
    const declaration = (catalog: Record<string, unknown>) => ({
      sourceLocale: "en",
      locales: { en: {}, de: { strings: catalog } },
    });
    expect(() => defineAppLocales(declaration(strings))).not.toThrow();
    const [first] = Object.keys(manifest.strings);
    const { [first]: _missing, ...short } = strings;
    expect(() => defineAppLocales(declaration(short))).toThrow(first);
    expect(Object.keys(LOCALE_NL.strings ?? {}).sort()).toEqual(Object.keys(manifest.strings).sort());
  });

  it("is published at the subpath a check resolves it by", () => {
    const pkg: { exports: Record<string, string> } = JSON.parse(
      readFileSync(new URL("../package.json", import.meta.url), "utf-8"),
    );
    expect(pkg.exports["./strings.manifest.json"]).toBe("./src/strings.manifest.json");
  });
});
