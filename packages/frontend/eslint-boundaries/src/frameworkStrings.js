import fs from "node:fs";
import { createRequire } from "node:module";
import path from "node:path";

/**
 * The framework-string half of `terp/locale-catalogs-complete` (ADR 0105).
 *
 * When the app starts, `defineAppLocales` refuses three things in a locale catalog:
 *   - a declared non-English locale whose framework strings are incomplete;
 *   - a framework string the installed `@terpjs/react-core` does not read;
 *   - a value out of its kind's shape.
 * So a release that adds a framework string stops every app that has a catalog of its own, at
 * startup, after a clean lint. This check moves that refusal into the lint. It reports at the
 * `defineAppLocales` call and checks against the `strings.manifest.json` of the react-core
 * that the call resolves, which is the release the app runs.
 *
 * It judges only what it can read, so it never asks for a string the app already supplies.
 * It reads:
 *   - the app's `i18n.json`;
 *   - `LOCALE_NL`, which has every key;
 *   - a catalog written as an object literal in the calling file;
 *   - a JSON file the calling file imports.
 * It does not check the completeness of a locale whose catalog it cannot read, such as a
 * TypeScript module's export or a value built at run time; `defineAppLocales` refuses that one
 * at startup, as before. corpus/RESIDUALS.json records those forms. The checks themselves
 * mirror the runtime's: `assertLocaleCatalogs`, `assertPluralShape` and
 * `assertFrameworkStringsComplete` in react-core's locale.tsx and uiText.tsx.
 */

const REACT_CORE = "@terpjs/react-core";
export const STRINGS_MANIFEST = "@terpjs/react-core/strings.manifest.json";
const LISTED = 10;
const REFUSED = "defineAppLocales refuses the locale when the app starts";
// A catalog the check cannot read: something is passed, so nothing is asked of it.
const UNREAD = Symbol("unread");
// The strings of LOCALE_NL: every framework string the release reads.
const DUTCH = Symbol("LOCALE_NL");

const manifests = new Map();

function isRecord(value) {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

/**
 * Return the manifest of the react-core installed where *physicalFilename* is.
 * The result is `{ kinds, categories, version }`, "unresolved" or "unread".
 */
function installedManifest(physicalFilename) {
  const require = createRequire(physicalFilename);
  try {
    require.resolve(REACT_CORE);
  } catch {
    // An import of react-core that does not resolve is the bundler's to refuse.
    return "unresolved";
  }
  let file;
  let stamp;
  try {
    file = require.resolve(STRINGS_MANIFEST);
    stamp = fs.statSync(file).mtimeMs;
  } catch {
    return "unread";
  }
  const cached = manifests.get(file);
  if (cached?.stamp === stamp) return cached.value;
  let value = "unread";
  try {
    const parsed = JSON.parse(fs.readFileSync(file, "utf8"));
    const kinds = new Map(Object.entries(isRecord(parsed.strings) ? parsed.strings : {}));
    if (
      kinds.size > 0 &&
      [...kinds.values()].every((kind) => kind === "text" || kind === "plural") &&
      Array.isArray(parsed.pluralCategories) &&
      parsed.pluralCategories.includes("other")
    ) {
      value = { kinds, categories: parsed.pluralCategories, version: versionOf(file) };
    }
  } catch {
    value = "unread";
  }
  manifests.set(file, { stamp, value });
  return value;
}

/** The version in the react-core package.json above *file*, or null. */
function versionOf(file) {
  let current = path.dirname(file);
  for (;;) {
    try {
      const parsed = JSON.parse(fs.readFileSync(path.join(current, "package.json"), "utf8"));
      if (parsed.name === REACT_CORE) return typeof parsed.version === "string" ? parsed.version : null;
    } catch {
      // No package.json here, or not one that parses: look further up.
    }
    const parent = path.dirname(current);
    if (parent === current) return null;
    current = parent;
  }
}

function unwrap(node) {
  let current = node;
  while (
    current &&
    ["TSAsExpression", "TSSatisfiesExpression", "TSNonNullExpression", "TypeCastExpression"].includes(
      current.type,
    )
  ) {
    current = current.expression;
  }
  return current;
}

function keyOf(property) {
  if (property.type !== "Property" || property.computed) return null;
  if (property.key.type === "Identifier") return property.key.name;
  return typeof property.key.value === "string" ? property.key.value : null;
}

/**
 * Return what *identifier* is bound to in its file, or null.
 *
 * An import is `{ kind: "import", source, imported }`. A const is `{ kind: "const", init }`, and
 * only when its value is the one written at its declaration: not exported, and read once, at
 * the use being read. A const that is read again may be changed in place (`catalogs.de = …`), so
 * its initialiser no longer says what it holds.
 */
function bindingOf(context, identifier) {
  let scope = context.sourceCode.getScope(identifier);
  while (scope) {
    const variable = scope.set.get(identifier.name);
    if (variable) {
      const definition = variable.defs[0];
      if (definition?.type === "ImportBinding") {
        const specifier = definition.node;
        return {
          kind: "import",
          source: definition.parent.source.value,
          imported:
            specifier.type === "ImportSpecifier"
              ? (specifier.imported.name ?? specifier.imported.value)
              : specifier.type === "ImportDefaultSpecifier"
                ? "default"
                : "*",
        };
      }
      if (
        definition?.type === "Variable" &&
        definition.parent.kind === "const" &&
        definition.node.id.type === "Identifier" &&
        definition.node.init &&
        definition.parent.parent?.type !== "ExportNamedDeclaration" &&
        variable.references.filter((reference) => reference.isRead()).length === 1
      ) {
        return { kind: "const", init: definition.node.init };
      }
      return null;
    }
    scope = scope.upper;
  }
  return null;
}

/** The react-core export that *node* names (`defineAppLocales`, `LOCALE_NL`, …), or null. */
function reactCoreExport(context, node) {
  const value = unwrap(node);
  if (value?.type === "Identifier") {
    const binding = bindingOf(context, value);
    return binding?.kind === "import" &&
      binding.source === REACT_CORE &&
      binding.imported !== "default" &&
      binding.imported !== "*"
      ? binding.imported
      : null;
  }
  if (value?.type === "MemberExpression" && !value.computed && value.object.type === "Identifier") {
    const binding = bindingOf(context, value.object);
    if (binding?.kind === "import" && binding.source === REACT_CORE && binding.imported === "*") {
      return value.property.name;
    }
  }
  return null;
}

function isDutchStrings(context, node) {
  const value = unwrap(node);
  return (
    value?.type === "MemberExpression" &&
    !value.computed &&
    value.property.type === "Identifier" &&
    value.property.name === "strings" &&
    reactCoreExport(context, value.object) === "LOCALE_NL"
  );
}

/** The absolute path of the JSON file that *node* is imported from by a relative path, or null. */
function importedJson(context, node) {
  const value = unwrap(node);
  if (value?.type !== "Identifier") return null;
  const binding = bindingOf(context, value);
  if (binding?.kind !== "import" || (binding.imported !== "default" && binding.imported !== "*")) {
    return null;
  }
  if (!/^\.\.?\//.test(binding.source) || !binding.source.endsWith(".json")) return null;
  return path.resolve(path.dirname(context.physicalFilename), binding.source);
}

/**
 * Read a framework catalog's strings as far as the check can, or return UNREAD.
 *
 * The result is `{ dutch, strings, origin }`:
 *   - `dutch` is true when the strings include all of `LOCALE_NL`'s;
 *   - `strings` maps a key to `{ json }` (from a JSON file), `{ node }` (written here) or
 *     `{ overridden: true }` (replaced by a later `...LOCALE_NL.strings`);
 *   - `origin` names the catalog in messages.
 * A JSON catalog whose `strings` is not an object comes back as `{ invalid: true, origin }`.
 */
function readCatalog(context, node, origin, depth = 0) {
  if (depth > 4) return UNREAD;
  const value = unwrap(node);
  if (reactCoreExport(context, value) === "LOCALE_NL") {
    return { dutch: true, builtIn: true, strings: new Map(), origin };
  }
  const jsonFile = importedJson(context, value);
  if (jsonFile !== null) {
    try {
      const parsed = JSON.parse(fs.readFileSync(jsonFile, "utf8"));
      return isRecord(parsed) ? jsonCatalog(parsed, `${origin} (${path.basename(jsonFile)})`) : UNREAD;
    } catch {
      return UNREAD;
    }
  }
  if (value?.type === "Identifier") {
    const binding = bindingOf(context, value);
    return binding?.kind === "const" ? readCatalog(context, binding.init, origin, depth + 1) : UNREAD;
  }
  if (value?.type !== "ObjectExpression") return UNREAD;
  // The last of `strings: …` and `...LOCALE_NL` decides the strings; anything else spread in
  // may carry strings of its own, so it leaves the catalog unread.
  let table = null;
  for (const entry of value.properties) {
    if (entry.type === "SpreadElement") {
      if (reactCoreExport(context, entry.argument) !== "LOCALE_NL") return UNREAD;
      table = DUTCH;
      continue;
    }
    const key = keyOf(entry);
    if (key === null) return UNREAD;
    if (key === "strings") table = entry.value;
  }
  const catalog = { dutch: false, builtIn: false, strings: new Map(), origin };
  if (table === null) return catalog;
  if (table === DUTCH || isDutchStrings(context, table)) return { ...catalog, dutch: true };
  const strings = unwrap(table);
  if (strings?.type !== "ObjectExpression") return UNREAD;
  for (const entry of strings.properties) {
    if (entry.type === "SpreadElement") {
      if (!isDutchStrings(context, entry.argument)) return UNREAD;
      // LOCALE_NL has every key the release reads, so it overrides every one written before
      // it; a key the release does not read stays, and is refused.
      catalog.dutch = true;
      for (const key of catalog.strings.keys()) catalog.strings.set(key, { overridden: true });
      continue;
    }
    const key = keyOf(entry);
    if (key === null) return UNREAD;
    catalog.strings.set(key, { node: entry.value });
  }
  return catalog;
}

function jsonCatalog(catalog, origin) {
  if (catalog.strings === undefined) return { dutch: false, builtIn: false, strings: new Map(), origin };
  if (!isRecord(catalog.strings)) return { invalid: true, origin };
  return {
    dutch: false,
    builtIn: false,
    strings: new Map(Object.entries(catalog.strings).map(([key, json]) => [key, { json }])),
    origin,
  };
}

/** *node* as the JSON value it writes, as far as that is static; UNREAD where it is not. */
function staticValue(node) {
  const value = unwrap(node);
  if (value?.type === "Literal") return value.value;
  if (value?.type === "TemplateLiteral") {
    return value.expressions.length === 0
      ? value.quasis.map((part) => part.value.cooked ?? part.value.raw).join("")
      : UNREAD;
  }
  if (value?.type !== "ObjectExpression") return UNREAD;
  const forms = Object.create(null);
  for (const entry of value.properties) {
    const key = keyOf(entry);
    if (key === null) return UNREAD;
    forms[key] = staticValue(entry.value);
  }
  return forms;
}

const PLURAL_SHAPE =
  'counts something, so it takes one form per plural category, at least { "other": "…" }, ' +
  "not a single string";

/**
 * Why *entry*'s value does not have the shape its *kind* takes, or null. Null also when the
 * value cannot be read. This mirrors `assertLocaleCatalogs` and `assertPluralShape`.
 */
function shapeProblem(entry, kind, categories) {
  if (entry.overridden) return null;
  const value = "json" in entry ? entry.json : staticValue(entry.node);
  if (value === UNREAD) return null;
  if (kind === "text") {
    return typeof value === "string" && value.trim() !== "" ? null : "must be a non-empty string";
  }
  if (typeof value !== "object" || value === null || Array.isArray(value)) return PLURAL_SHAPE;
  const stray = Object.keys(value).find((category) => !categories.includes(category));
  if (stray !== undefined) {
    return `has a "${stray}" form, which is not a plural category (${categories.join(", ")})`;
  }
  for (const category of ["other", ...Object.keys(value)]) {
    const form = value[category];
    if (form === UNREAD) continue;
    if (typeof form !== "string" || form.trim() === "") {
      return `has no "${category}" form` + (category === "other" ? ", which every language uses" : "");
    }
  }
  return null;
}

function listed(keys, quote = false) {
  const named = keys.slice(0, LISTED).map((key) => (quote ? `"${key}"` : key)).join(", ");
  return keys.length > LISTED ? `${named}, and ${keys.length - LISTED} more` : named;
}

/**
 * The visitor that checks each `defineAppLocales` call on the app's `i18n.json` against the
 * installed react-core. *active* is the declaration as `activeI18nDeclaration` read it, once
 * the rule has found its shape sound, or null when the app declares none.
 */
export function frameworkStringsVisitor(context, active) {
  return {
    CallExpression(node) {
      if (active === null) return;
      if (reactCoreExport(context, node.callee) !== "defineAppLocales") return;
      // Only the call on the app's own i18n.json is the one the app starts with.
      if (importedJson(context, node.arguments[0]) !== active.file) return;
      const manifest = installedManifest(context.physicalFilename);
      if (manifest === "unresolved") return;
      if (manifest === "unread") {
        context.report({
          node,
          message:
            "The framework strings of this app's locales went unchecked: @terpjs/react-core " +
            "resolves here, but its strings.manifest.json does not. Install the " +
            "@terpjs/react-core release that matches @terpjs/eslint-boundaries.",
        });
        return;
      }
      const reactCore = `@terpjs/react-core${manifest.version ? ` ${manifest.version}` : ""}`;
      const keys = [...manifest.kinds.keys()];
      const report = (message) => context.report({ node, message });

      // The framework catalogs passed, by locale code. A spread or a computed code may
      // supply any locale, so a locale not named in the call is then not asked for anything.
      const framework = new Map();
      let open = false;
      let second = unwrap(node.arguments[1]);
      if (second?.type === "Identifier") {
        const binding = bindingOf(context, second);
        if (binding?.kind === "const") second = unwrap(binding.init);
      }
      if (second !== undefined) {
        if (second.type !== "ObjectExpression") {
          open = true;
        } else {
          for (const entry of second.properties) {
            const code = keyOf(entry);
            if (code === null) {
              open = true;
              continue;
            }
            framework.set(code, readCatalog(context, entry.value, `the catalog passed for "${code}"`));
          }
        }
      }

      const checkStrings = (code, catalog) => {
        if (catalog.invalid) {
          report(`Locale "${code}" framework strings in ${catalog.origin} must be an object; ${REFUSED}.`);
          return;
        }
        const unknown = [...catalog.strings.keys()].filter((key) => !manifest.kinds.has(key));
        if (unknown.length > 0) {
          const many = unknown.length > 1;
          report(
            `Locale "${code}" has framework string${many ? "s" : ""} ${listed(unknown, true)} in ` +
              `${catalog.origin}, which ${reactCore} does not read; ${REFUSED}. ` +
              `Remove ${many ? "them" : "it"}.`,
          );
        }
        for (const [key, entry] of catalog.strings) {
          if (!manifest.kinds.has(key)) continue;
          const problem = shapeProblem(entry, manifest.kinds.get(key), manifest.categories);
          if (problem !== null) {
            report(`Locale "${code}" framework string "${key}" in ${catalog.origin} ${problem}; ${REFUSED}.`);
          }
        }
      };

      // defineAppLocales checks every framework catalog passed, declared in i18n.json or not.
      for (const [code, catalog] of framework) {
        if (catalog !== UNREAD && !catalog.builtIn) checkStrings(code, catalog);
      }
      for (const [code, entry] of Object.entries(active.declaration.locales)) {
        const app = jsonCatalog(entry, "frontend/i18n.json");
        checkStrings(code, app);
        if (app.invalid || code.split("-")[0].toLowerCase() === "en") continue;
        const supplied = framework.has(code) ? framework.get(code) : open ? UNREAD : null;
        if (supplied === UNREAD || supplied?.invalid || supplied?.dutch) continue;
        const present = new Set(app.strings.keys());
        for (const key of supplied?.strings.keys() ?? []) present.add(key);
        const missing = keys.filter((key) => !present.has(key));
        if (missing.length === 0) continue;
        let where = `locales.${code}.strings in frontend/i18n.json`;
        if (supplied !== null) where = `the strings of ${supplied.origin}, or to ${where}`;
        else if (code.split("-")[0].toLowerCase() === "nl") {
          where = `${where}, or pass LOCALE_NL for "${code}" to defineAppLocales`;
        }
        report(
          `Locale "${code}" lacks ${missing.length} of the ${keys.length} framework strings ` +
            `${reactCore} reads: ${listed(missing)}; ${REFUSED}. Add each to ${where}. ` +
            "LOCALE_NL has every one, in Dutch, to translate from.",
        );
      }
    },
  };
}
