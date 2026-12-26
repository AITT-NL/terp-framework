import fs from "node:fs";
import path from "node:path";

import { ESLint } from "eslint";
import { afterEach, describe, expect, it } from "vitest";

import terpBoundaries from "./index.js";

const roots = [];

afterEach(() => {
  for (const root of roots.splice(0)) fs.rmSync(root, { recursive: true, force: true });
});

async function lintAt(root, source, relative = "src/modules/widgets/Widget.tsx") {
  const filePath = path.join(root, relative);
  const eslint = new ESLint({ cwd: root, overrideConfigFile: true, overrideConfig: terpBoundaries });
  const [result] = await eslint.lintText(source, { filePath });
  return result.messages;
}

async function lintWithCatalog(catalog, source, relative) {
  const root = fs.mkdtempSync(path.join(process.cwd(), ".terp-i18n-test-"));
  roots.push(root);
  fs.writeFileSync(path.join(root, "i18n.json"), JSON.stringify(catalog));
  return lintAt(root, source, relative);
}

async function lintWithoutCatalog(source, relative) {
  const root = fs.mkdtempSync(path.join(process.cwd(), ".terp-i18n-test-"));
  roots.push(root);
  return lintAt(root, source, relative);
}

function publicUiTextPropertyNames() {
  const rootsToScan = [
    path.resolve(import.meta.dirname, "../../react-core/src"),
    path.resolve(import.meta.dirname, "../../contract/src"),
  ];
  const names = new Set();
  const walk = (dir) => {
    for (const item of fs.readdirSync(dir, { withFileTypes: true })) {
      const full = path.join(dir, item.name);
      if (item.isDirectory()) {
        walk(full);
      } else if (/\.(?:ts|tsx)$/.test(item.name) && !/\.test\.tsx?$/.test(item.name)) {
        const sourceText = fs.readFileSync(full, "utf8");
        for (const match of sourceText.matchAll(/^\s*(\w+)\??:\s*UiText\b/gm)) {
          names.add(match[1]);
        }
      }
    }
  };
  rootsToScan.forEach(walk);
  return [...names].sort();
}

const source = 'export const title = { id: "widgets.title", message: "Widgets" };';

describe("the kinds of a route's parameters (ADR 0277)", () => {
  const route = (declaration) => `import { defineModuleManifest } from "@terpjs/contract";
export const manifest = defineModuleManifest({ name: "books", routes: [
  { path: "/books/:label/:title", view: "Book", ${declaration} },
] });`;
  const lint = async (declaration) => (await lintWithCatalog(
    { sourceLocale: "en", locales: { en: {} } }, route(declaration), "src/modules/books/module.tsx",
  )).map(({ ruleId }) => ruleId);

  it("are no text for a person, also where a parameter is named like one", async () => {
    expect(await lint('params: { label: "slug", title: "string" }')).toEqual([]);
    expect(await lint('params: { "label": "integer", "title": "uuid" }')).toEqual([]);
  });

  it("are only the four words, and only in params", async () => {
    expect(await lint('params: { label: "slug", title: "A good book" }')).toEqual(["terp/no-untranslated-ui"]);
    expect(await lint('other: { label: "slug" }')).toEqual(["terp/no-untranslated-ui"]);
    expect(await lint('params: { inner: { title: "string" } }')).toEqual(["terp/no-untranslated-ui"]);
  });
});

describe("locale catalog completeness", () => {
  it("fails closed when authored descriptors have no i18n declaration", async () => {
    const messages = await lintWithoutCatalog(source);
    expect(messages.map((message) => message.ruleId)).toContain("terp/locale-catalogs-complete");
    expect(messages.find((message) => message.ruleId === "terp/locale-catalogs-complete")?.message)
      .toContain("has no frontend/i18n.json declaration");
  });

  it("does not let a nested i18n.json shadow the authoritative app catalog", async () => {
    const root = fs.mkdtempSync(path.join(process.cwd(), ".terp-i18n-test-"));
    roots.push(root);
    const nested = path.join(root, "src", "modules", "widgets");
    fs.mkdirSync(nested, { recursive: true });
    fs.writeFileSync(
      path.join(nested, "i18n.json"),
      JSON.stringify({
        sourceLocale: "en",
        locales: { en: {}, nl: { messages: { "widgets.title": "Onderdelen" } } },
      }),
    );
    const messages = await lintAt(root, source);
    expect(messages.find((message) => message.ruleId === "terp/locale-catalogs-complete")?.message)
      .toContain("has no frontend/i18n.json declaration");
  });

  it("reports every target locale missing an authored id", async () => {
    const messages = await lintWithCatalog(
      { sourceLocale: "en", locales: { en: {}, nl: { messages: {} }, de: {} } },
      source,
    );
    expect(messages.map((message) => message.ruleId)).toContain("terp/locale-catalogs-complete");
    expect(messages[0].message).toContain("nl: missing");
    expect(messages[0].message).toContain("de: missing");
  });

  it("refuses copied source text unless the id is explicitly allowlisted", async () => {
    const messages = await lintWithCatalog(
      { sourceLocale: "en", locales: { en: {}, nl: { messages: { "widgets.title": "Widgets" } } } },
      source,
    );
    expect(messages[0].message).toContain("copied source");
  });

  it("accepts complete translations and documented identical proper nouns", async () => {
    const messages = await lintWithCatalog(
      {
        sourceLocale: "en",
        locales: {
          en: {},
          nl: { messages: { "widgets.title": "Widgets" }, allowIdentical: ["widgets.title"] },
        },
      },
      source,
    );
    expect(messages).toEqual([]);
  });

  it("refuses malformed declarations, descriptors, and stale allowlist entries", async () => {
    const malformed = await lintWithCatalog(
      { sourceLocale: "en", locales: { en: {}, nl: { messages: { stale: "" } } } },
      source,
    );
    expect(malformed[0].message).toContain("empty or invalid message entry");

    const blank = await lintWithCatalog(
      { sourceLocale: "en", locales: { en: {}, nl: {} } },
      'export const title = { id: "", message: "Widgets" };',
    );
    expect(blank.map((message) => message.ruleId)).toContain("terp/locale-catalogs-complete");
    expect(blank.find((message) => message.ruleId === "terp/locale-catalogs-complete")?.message)
      .toContain("non-empty static id and message");

    const dynamicDescriptor = await lintWithCatalog(
      { sourceLocale: "en", locales: { en: {}, nl: {} } },
      'export const title = { id: getId(), message: "Widgets" };',
    );
    expect(dynamicDescriptor
      .find((message) => message.ruleId === "terp/locale-catalogs-complete")?.message)
      .toContain("static non-empty id and message");

    const dynamicTrans = await lintWithCatalog(
      { sourceLocale: "en", locales: { en: {}, nl: {} } },
      'export const W = ({ id }) => <Trans id={id} message="Widgets" />;',
    );
    expect(dynamicTrans.find((message) => message.ruleId === "terp/locale-catalogs-complete")?.message)
      .toContain("requires static non-empty id and message");

    // A spread is still refused - the catalog is inventoried statically - but it is the
    // one shape with a sanctioned alternative, so the refusal names it. Sharing one
    // descriptor between two screens is ordinary; only its JSX-body spelling is not.
    const spreadTrans = await lintWithCatalog(
      { sourceLocale: "en", locales: { en: {}, nl: {} } },
      'export const W = () => <Trans {...TITLE} />;',
    );
    const spreadMessage = spreadTrans
      .find((message) => message.ruleId === "terp/locale-catalogs-complete")?.message;
    expect(spreadMessage).toContain("useUiText");
    expect(spreadMessage).toContain("text(DESCRIPTOR)");

    const staleAllowlist = await lintWithCatalog(
      {
        sourceLocale: "en",
        locales: {
          en: {},
          nl: { messages: { "widgets.title": "Onderdelen" }, allowIdentical: ["widgets.title"] },
        },
      },
      source,
    );
    expect(staleAllowlist[0].message).toContain("stale allowIdentical entry");
  });

  it("does not mistake dynamic business records for UiText descriptors", async () => {
    // A record keeps its id/message shape when it is built from the record: from a member
    // of it, or from a destructured object. Neither is the caller's literal under another
    // name, so neither hides copy from the catalog.
    for (const record of [
      "export const toRecord = (record) => ({ id: record.id, message: record.text });",
      "export const toRecords = (rows) => rows.map(({ id, message }) => ({ id, message }));",
      "export const fromApi = async (fetchOne) => { const { id, message } = await fetchOne(); return { id, message }; };",
      // One parameter is a key into data, not a descriptor's worth of caller literals.
      "export const labelled = (ids, labels) => ids.map((id) => ({ id, message: labels[id] }));",
      "export const lookedUp = (id, labels) => { const message = labels[id]; return { id, message }; };",
    ]) {
      const messages = await lintWithCatalog(
        { sourceLocale: "en", locales: { en: {}, nl: {} } },
        record,
      );
      expect(messages, record).toEqual([]);
    }
  });

  it.each([
    ["an arrow factory", "export const msg = (id, message) => ({ id, message });"],
    ["typed parameters", "export const msg = (id: string, message: string) => ({ id, message });"],
    ["a declared function", "export function msg(id, message) { return { id: id, message: message }; }"],
    ["a function expression", "export const msg = function (id, message) { return { message, id }; };"],
    ["a defaulted parameter", 'export const msg = (id, message = "") => ({ id, message } as const);'],
  ])("refuses a descriptor factory written as %s", async (_label, factory) => {
    const messages = await lintWithCatalog(
      { sourceLocale: "en", locales: { en: {}, nl: {} } },
      `${factory}\nexport const W = () => <Page title={msg("widgets.title", "Widgets")} />;`,
    );
    const findings = messages.filter(
      (message) => message.ruleId === "terp/locale-catalogs-complete",
    );
    expect(findings).toHaveLength(1);
    expect(findings[0].message).toContain("built from a function's parameters");
    expect(findings[0].message).toContain("record.id");
  });

  it("keeps a helper that takes one descriptor checkable at its call site", async () => {
    const messages = await lintWithCatalog(
      { sourceLocale: "en", locales: { en: {}, nl: {} } },
      [
        "const withTitle = (descriptor) => ({ title: descriptor });",
        'export const props = withTitle({ id: "widgets.title", message: "Widgets" });',
      ].join("\n"),
    );
    // Not refused as a factory, and the literal at the call site is still inventoried:
    // the Dutch entry is missing, and that is what gets reported.
    expect(messages.map((message) => message.message)).toEqual([
      'Translation "widgets.title" is incomplete in frontend/i18n.json (nl: missing).',
    ]);
  });

  it("honours the catalog-derived governed marker for an intentional exception", async () => {
    const messages = await lintWithoutCatalog(
      [
        "// terp-allow-locale-catalogs-complete: documented temporary catalog migration",
        'export const title = { id: "widgets.title", message: "Widgets" };',
      ].join("\n"),
    );
    expect(messages).toEqual([]);
  });
});

describe("untranslated UI coverage", () => {
  const declaration = { sourceLocale: "en", locales: { en: {}, nl: {} } };

  it("applies across src, not only module directories", async () => {
    const messages = await lintWithCatalog(
      declaration,
      'export const bootstrap = { label: "Single sign-on" };',
      "src/main.tsx",
    );
    expect(messages.map((message) => message.ruleId)).toContain("terp/no-untranslated-ui");
  });

  it.each([
    ['<ModuleNav ariaLabel="Modules" />', "ariaLabel"],
    ['<Tooltip content="More information" />', "content"],
    ['<Combobox loadingText="Loading options" />', "loadingText"],
    ['<Markdown source="Read the documentation" />', "source"],
    ['<DataView searchPlaceholder="Search widgets" />', "searchPlaceholder"],
    ['<div aria-description="Extra context" />', "aria-description"],
  ])("refuses literal UI copy in %s", async (jsx) => {
    const messages = await lintWithCatalog(declaration, `export const W = () => ${jsx};`);
    expect(messages.map((message) => message.ruleId)).toContain("terp/no-untranslated-ui");
  });

  it("refuses a framework-string reference in app source, and asks no catalog entry for it", async () => {
    // `{ framework: key }` names react-core's own table, for the manifests react-core ships;
    // what it renders is framework copy, which LocaleProvider already requires of every
    // non-English catalog. An app's nav entry is the app's copy and keeps its own descriptor,
    // so here the key reads as a literal under `label`, which is what it is to this rule. The
    // catalog rule stays silent: there is no app id to look up, so nothing to demand.
    const messages = await lintWithCatalog(
      declaration,
      'export const nav = [{ label: { framework: "admin" }, to: "/admin" }];',
    );
    expect(messages.map((message) => message.ruleId)).toEqual(["terp/no-untranslated-ui"]);
  });

  it.each([
    ['<Grid columns="auto" />', "a layout keyword on Grid"],
    ['<DetailList columns="auto" />', "a layout keyword on DetailList"],
    ['<DataView columns={[]} loading="eager" empty="none" selected="first" />', "non-text props"],
    ['<img loading="lazy" alt={{ id: "w.logo", message: "Logo" }} />', "an image's loading hint"],
  ])("does not read %s as copy (%s)", async (jsx) => {
    const messages = await lintWithCatalog(
      { sourceLocale: "en", locales: { en: {}, nl: { messages: { "w.logo": "Beeldmerk" } } } },
      `export const W = () => ${jsx};`,
    );
    expect(messages.filter((message) => message.ruleId === "terp/no-untranslated-ui"))
      .toEqual([]);
  });

  it("still reads DataView's own keys as copy inside its strings object", async () => {
    const messages = await lintWithCatalog(
      declaration,
      'export const W = () => <DataView strings={{ columns: "Kolommen", pageOf: "Pagina {page}" }} />;',
    );
    expect(messages.filter((message) => message.ruleId === "terp/no-untranslated-ui"))
      .toHaveLength(2);
  });

  it("covers UiText-bearing data properties beyond the original short list", async () => {
    const messages = await lintWithCatalog(
      declaration,
      'export const text = { actions: "Actions", "aria-label": "Open widget", cardView: "Card view", clearFilters: "Clear filters", clearSelection: "Clear selection", openRow: "Open details", pageOf: "Page of" };',
    );
    expect(messages.filter((message) => message.ruleId === "terp/no-untranslated-ui"))
      .toHaveLength(7);
  });

  it("tracks every public UiText property so new component copy cannot bypass the rule", async () => {
    const names = publicUiTextPropertyNames();
    expect(names.length).toBeGreaterThan(20);
    const sourceText = [
      "export const copy = {",
      ...names.map((name) => `  ${name}: "Translate ${name}",`),
      "};",
    ].join("\n");
    const messages = await lintWithCatalog(declaration, sourceText);
    const findingLines = new Set(
      messages
        .filter((message) => message.ruleId === "terp/no-untranslated-ui")
        .map((message) => message.line),
    );
    for (const [index, name] of names.entries()) {
      expect(findingLines.has(index + 2), `public UiText property "${name}" escaped`).toBe(true);
    }
  });

  it.each([
    '<Conversation transcriptLabel="Chat history" />',
    '<Conversation workingLabel="Thinking" />',
    '<Conversation messages={[{authorLabel: "Assistant"}]} />',
    '<>{"Save changes"}</>',
    '<Text>{ready ? "Ready" : "Waiting"}</Text>',
    '<Page title={ready && "Ready"} />',
    '<Text>{["First item", "Second item"]}</Text>',
  ])("refuses authored copy in nontrivial rendered expressions: %s", async (jsx) => {
    const messages = await lintWithCatalog(
      declaration,
      `export const W = ({ ready }) => ${jsx};`,
    );
    expect(messages.map((message) => message.ruleId)).toContain("terp/no-untranslated-ui");
  });

  it.each([
    ['<Text>{status === "paused" && <Trans id="w.p" message="Paused" />}</Text>', "==="],
    ['<Text>{status !== "archived" && <Trans id="w.a" message="Live" />}</Text>', "!=="],
    ['<Text>{kind == "draft" && <Trans id="w.d" message="Draft" />}</Text>', "=="],
    ['<Text>{kind != "draft" && <Trans id="w.f" message="Final" />}</Text>', "!="],
    ['<Text>{stage > "Stage 2" && <Trans id="w.l" message="Late" />}</Text>', ">"],
    ['<Text>{"paused" === status && <Trans id="w.r" message="Paused" />}</Text>', "reversed"],
    ['<Page title={"Loading widgets" && loading} />', "&& left operand"],
  ])("accepts a state token compared in a guard (%s)", async (jsx) => {
    const messages = await lintWithCatalog(
      declaration,
      `export const W = ({ status, kind, stage, loading }) => ${jsx};`,
    );
    expect(messages.filter((message) => message.ruleId === "terp/no-untranslated-ui"))
      .toHaveLength(0);
  });

  it.each([
    ['<Page title={loading && "Loading widgets"} />', "&& right operand renders"],
    ['<Page title={label || "Untitled widget"} />', "|| renders either side"],
    ['<Page title={label ?? "Untitled widget"} />', "?? renders either side"],
    ['<Page title={"Page " + index} />', "+ concatenates into copy"],
  ])("still refuses copy the operator does render (%s)", async (jsx) => {
    const messages = await lintWithCatalog(
      declaration,
      `export const W = ({ loading, label, index }) => ${jsx};`,
    );
    expect(messages.map((message) => message.ruleId)).toContain("terp/no-untranslated-ui");
  });

  it("refuses conditional object-property copy and unwraps TypeScript const assertions", async () => {
    const conditional = await lintWithCatalog(
      declaration,
      'export const action = { label: ready ? "Save changes" : "Cancel changes" };',
    );
    expect(conditional.map((message) => message.ruleId)).toContain("terp/no-untranslated-ui");

    const descriptor = await lintWithCatalog(
      {
        sourceLocale: "en",
        locales: { en: {}, nl: { messages: { "widgets.title": "Onderdelen" } } },
      },
      'export const title = { id: "widgets.title" as const, message: "Widgets" as const };',
    );
    expect(descriptor).toEqual([]);
  });

  it("keeps authored code samples exempt, including expression forms", async () => {
    const messages = await lintWithCatalog(
      declaration,
      'export const W = ({ ready }) => <Code>{ready ? "npm run build" : "npm run lint"}</Code>;',
    );
    expect(messages).toEqual([]);
  });

  it("refuses bare copy sent through the standard toast feedback channel", async () => {
    const messages = await lintWithCatalog(
      declaration,
      [
        'import { useToast as useFeedback } from "@terpjs/react-core";',
        "export function SaveButton({ ready }) {",
        "  const feedback = useFeedback();",
        "  const { warning: warn } = useFeedback();",
        '  feedback.success(ready ? "Saved" : "Still saving");',
        '  warn("Could not save");',
        "  return null;",
        "}",
      ].join("\n"),
    );
    expect(
      messages.filter((message) => message.ruleId === "terp/no-untranslated-ui"),
    ).toHaveLength(2);
  });

  it("accepts toast copy resolved from a catalog descriptor", async () => {
    const messages = await lintWithCatalog(
      {
        sourceLocale: "en",
        locales: { en: {}, nl: { messages: { "widgets.save.done": "Opgeslagen" } } },
      },
      [
        'import { useToast, useUiText } from "@terpjs/react-core";',
        "export function SaveButton({ error }) {",
        "  const toast = useToast();",
        "  const text = useUiText();",
        '  toast.success(text({ id: "widgets.save.done", message: "Saved" }));',
        "  toast.error(error.message);",
        "  return null;",
        "}",
      ].join("\n"),
    );
    expect(messages).toEqual([]);
  });

  describe("a locale catalog written in code", () => {
    // A catalog's label and five framework strings share a name with a component's text
    // property; without the catalog read as one, each of these six would be reported.
    const GERMAN =
      '{ label: "Deutsch", strings: { clearSelection: "Auswahl aufheben", loading: "Wird geladen", ' +
      'moreActions: "Weitere Aktionen", errorTitle: "Etwas ist schiefgelaufen", description: "Beschreibung" } }';
    const TYPES = 'import type { AppI18nDeclaration, LocaleCatalog, TerpStrings } from "@terpjs/react-core";\n';
    const CORE =
      'import { LOCALE_EN, LOCALE_NL, LocaleProvider, defineAppLocales, renderTerpApp } from "@terpjs/react-core";\n' +
      'import i18n from "../i18n.json";\n';
    const untranslated = (messages) => messages.filter(({ ruleId }) => ruleId === "terp/no-untranslated-ui");

    it.each([
      ["typed LocaleCatalog", `${TYPES}export const LOCALE_DE: LocaleCatalog = ${GERMAN};`],
      ["satisfies LocaleCatalog", `${TYPES}export const LOCALE_DE = ${GERMAN} satisfies LocaleCatalog;`],
      ["as const satisfies LocaleCatalog", `${TYPES}export const LOCALE_DE = ${GERMAN} as const satisfies LocaleCatalog;`],
      [
        "strings typed Partial<TerpStrings>",
        `${TYPES}const strings: Partial<TerpStrings> = { clearSelection: "Auswahl aufheben", loading: "Wird geladen" };\n` +
          'export const LOCALE_DE: LocaleCatalog = { label: "Deutsch", strings };',
      ],
      ["catalogs typed Record<string, LocaleCatalog>", `${TYPES}export const catalogs: Readonly<Record<string, LocaleCatalog>> = { de: ${GERMAN} };`],
      ["a declaration typed AppI18nDeclaration", `${TYPES}export const i18n: AppI18nDeclaration = { sourceLocale: "en", locales: { en: {}, de: ${GERMAN} } };`],
      ["inline in defineAppLocales", `${CORE}export const locales = defineAppLocales(i18n, { en: LOCALE_EN, de: ${GERMAN} });`],
      [
        "a const passed to defineAppLocales",
        `${CORE}const LOCALE_DE = ${GERMAN};\nconst catalogs = { en: LOCALE_EN, de: LOCALE_DE };\n` +
          "export const locales = defineAppLocales(i18n, catalogs);",
      ],
      ["renderTerpApp's locales", `${CORE}renderTerpApp({ locales: { en: LOCALE_EN, de: ${GERMAN} } });`],
      ["LocaleProvider's locales", `${CORE}export const App = () => <LocaleProvider locales={{ en: LOCALE_EN, de: ${GERMAN} }}>{null}</LocaleProvider>;`],
      [
        "a spread of LOCALE_NL and its strings",
        `${CORE}export const LOCALE_NL_BE = { ...LOCALE_NL, label: "Nederlands (België)", ` +
          'strings: { ...LOCALE_NL.strings, clearSelection: "Selectie wissen", loading: "Bezig met laden" } };',
      ],
      [
        "react-core through a namespace",
        'import * as terp from "@terpjs/react-core";\nimport i18n from "../i18n.json";\n' +
          `export const LOCALE_DE: terp.LocaleCatalog = ${GERMAN};\n` +
          `export const locales = terp.defineAppLocales(i18n, { de: ${GERMAN} });`,
      ],
      ["a catalog's messages", `${TYPES}export const LOCALE_DE: LocaleCatalog = { label: "Deutsch", messages: { title: "Titel" } };`],
    ])("reads %s as translation, not copy", async (_, source) => {
      expect(untranslated(await lintWithCatalog(declaration, source, "src/locales.tsx"))).toEqual([]);
    });

    it.each([
      ["a catalog nothing marks as one", `export const LOCALE_DE = ${GERMAN};`, 6, true],
      ["a LocaleCatalog type that is not react-core's", `import type { LocaleCatalog } from "./types";\nexport const LOCALE_DE: LocaleCatalog = ${GERMAN};`, 6, true],
      ["a property a catalog does not have", `${TYPES}export const LOCALE_DE = { label: "Deutsch", title: "Speichern" } as LocaleCatalog;`, 1, false],
      ["a DataView strings override", 'export const W = () => <DataView strings={{ clearSelection: "Auswahl aufheben" }} />;', 1, false],
      ["a label beside a catalog", `${CORE}export const nav = [{ label: "Einstellungen", to: "/settings" }];\nexport const locales = defineAppLocales(i18n, { en: LOCALE_EN });`, 1, false],
      ["copy given to the language picker", `${CORE}export const Picker = () => <LanguageSwitcher title="Sprache" />;`, 1, false],
    ])("still reports %s", async (_, source, count, hint) => {
      const reported = untranslated(await lintWithCatalog(declaration, source, "src/locales.tsx"));
      expect(reported).toHaveLength(count);
      for (const { message } of reported) {
        expect(message.startsWith("Static user-facing text must use a UiText descriptor")).toBe(true);
        expect(message.includes("If this is a locale catalog, type it LocaleCatalog")).toBe(hint);
      }
    });

    it("follows a const read in many places once, and still reports its copy", async () => {
      // A label read a hundred times at each of four levels of consts, as deep as a value is
      // followed. Following every read again would be 10^8 visits for this one property, and
      // the lint would not finish.
      const levels = ['const o0 = { label: "Opslaan" };'];
      for (let level = 1; level <= 4; level += 1) {
        const reads = Array.from({ length: 100 }, (_, read) => `k${read}: o${level - 1}`).join(", ");
        levels.push(`const o${level} = { ${reads} };`);
      }
      levels.push("export const all = o4;");
      const reported = untranslated(await lintWithCatalog(declaration, levels.join("\n"), "src/locales.tsx"));
      expect(reported).toHaveLength(1);
    }, 10_000);
  });
});


it("refuses a module's foreign key even when every translation is present", async () => {
  const messages = await lintWithCatalog(
    { sourceLocale: "en", locales: { en: {}, nl: { messages: { "notes.title": "Notities" } } } },
    'export const title = { id: "notes.title", message: "Notes" };',
  );
  expect(messages.some(({ message }) => /widgets.*notes.title.*widgets\./.test(message))).toBe(true);
});
