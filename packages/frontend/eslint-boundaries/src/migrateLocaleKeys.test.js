import { spawnSync } from "node:child_process";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { afterEach, beforeEach, expect, it, vi } from "vitest";

import { migrateLocaleKeys } from "./migrateLocaleKeys.js";

let root;
const write = (name, value) => {
  const file = path.join(root, name);
  fs.mkdirSync(path.dirname(file), { recursive: true });
  fs.writeFileSync(file, value);
};
const read = (name) => fs.readFileSync(path.join(root, name), "utf8");
const notes = "src/modules/notes/Entry.tsx";
const catalog = (messages, allowIdentical = []) => write("i18n.json", JSON.stringify({
  sourceLocale: "en",
  locales: { en: { label: "English" }, nl: { label: "Nederlands", messages, allowIdentical } },
}));

beforeEach(() => {
  root = fs.mkdtempSync(path.join(os.tmpdir(), "terp-locales-"));
  catalog({ title: "Titel", sku: "SKU" }, ["sku"]);
});
afterEach(() => fs.rmSync(root, { force: true, recursive: true }));

it("previews changes, preserves authored syntax and migrates allowIdentical with the message", () => {
  const source = [
    'const ordinary = { id: "title", value: 1 }; // keep "title"',
    'const dynamic = { id: record.id, message: record.text };',
    "const text = { id: 'title' as const, message: 'Title' };",
    'const header = <Trans id={"title"} message="Title" />;',
    'const stock = <Trans id="sku" message="SKU" />;',
    "const again = { message: 'SKU', id: `sku` };",
  ].join("\r\n");
  write(notes, source);
  const original = read("i18n.json");
  const preview = migrateLocaleKeys(root);
  expect(preview).toMatchObject({ files: 2, keys: 2 });
  expect(read(notes)).toBe(source);
  expect(read("i18n.json")).toBe(original);
  expect(migrateLocaleKeys(root, true)).toEqual(preview);
  expect(read(notes)).toBe(source.replace("'title'", "'notes.title'")
    .replace('{"title"}', '{"notes.title"}').replace('"sku"', '"notes.sku"')
    .replace("`sku`", "`notes.sku`"));
  expect(JSON.parse(read("i18n.json")).locales.nl).toEqual({
    label: "Nederlands", messages: { "notes.title": "Titel", "notes.sku": "SKU" },
    allowIdentical: ["notes.sku"],
  });
  expect(migrateLocaleKeys(root, true)).toEqual({ files: 0, keys: 0, plan: [] });
});

it("copies shared keys into both modules while preserving a user outside them", () => {
  const source = 'export const text = { id: "sku", message: "SKU" };';
  for (const name of [notes, "src/modules/parts/sub/index.js", "src/shared.ts"]) write(name, source);
  migrateLocaleKeys(root, true);
  expect(read("src/shared.ts")).toBe(source);
  const { messages, allowIdentical } = JSON.parse(read("i18n.json")).locales.nl;
  expect(messages).toEqual({ title: "Titel", sku: "SKU", "notes.sku": "SKU", "parts.sku": "SKU" });
  expect(allowIdentical).toEqual(["sku", "notes.sku", "parts.sku"]);
});

it("refuses source and catalog collisions before applying any edits", () => {
  const source = 'const text = { id: "title", message: "Title" };';
  write(notes, source);
  write("src/shared.ts", 'const text = { id: "notes.title", message: "Other" };');
  expect(() => migrateLocaleKeys(root, true)).toThrow(/Conflicting source.*notes\.title, which title becomes/);
  write("src/shared.ts", "");
  catalog({ title: "Titel", "notes.title": "Anders" });
  const original = read("i18n.json");
  expect(() => migrateLocaleKeys(root, true)).toThrow(/nl: conflicting catalog/);
  expect(read("i18n.json")).toBe(original);
  expect(read(notes)).toBe(source);
});

it("leaves a source-only catalog byte-for-byte intact and rejects a symlink", () => {
  write("i18n.json", '{"sourceLocale":"en","locales":{"en":{}}}');
  write(notes, 'const label = <Trans id="a&amp;b" message="Title" />;');
  expect(migrateLocaleKeys(root, true).files).toBe(1);
  expect(read(notes)).toContain('id="notes.a&amp;b"');
  fs.symlinkSync(path.join(root, notes), path.join(root, "src/link.tsx"));
  expect(() => migrateLocaleKeys(root, true)).toThrow(/symbolic link/);
});

it("restores source files if the catalog replacement fails", () => {
  const source = 'const text = { id: "title", message: "Title" };';
  write(notes, source);
  const catalogBefore = read("i18n.json");
  const rename = fs.renameSync;
  const spy = vi.spyOn(fs, "renameSync").mockImplementation((from, to) => {
    if (to === path.join(root, "i18n.json")) throw new Error("locked catalog");
    rename(from, to);
  });
  try {
    expect(() => migrateLocaleKeys(root, true)).toThrow("locked catalog");
  } finally {
    spy.mockRestore();
  }
  expect(read(notes)).toBe(source);
  expect(read("i18n.json")).toBe(catalogBefore);
});

it("keeps a recoverable backup and restores other files when a rollback fails", () => {
  const source = 'const text = { id: "title", message: "Title" };';
  const parts = "src/modules/parts/Entry.tsx";
  write(notes, source);
  write(parts, source);
  const rename = fs.renameSync;
  let original;
  const spy = vi.spyOn(fs, "renameSync").mockImplementation((from, to) => {
    if (to === path.join(root, "i18n.json")) throw new Error("locked catalog");
    if (to === path.join(root, parts) && path.basename(from) === "previous") {
      original = from;
      throw new Error("locked source");
    }
    rename(from, to);
  });
  try {
    expect(() => migrateLocaleKeys(root, true)).toThrow(/locked catalog[\s\S]*locked source.*previous/);
  } finally {
    spy.mockRestore();
  }
  expect(read(notes)).toBe(source);
  expect(fs.readFileSync(original, "utf8")).toBe(source);
});

it("leaves concurrent edits alone and rolls back earlier files", () => {
  const source = 'const text = { id: "title", message: "Title" };';
  write(notes, source);
  const rename = fs.renameSync;
  const spy = vi.spyOn(fs, "renameSync").mockImplementation((from, to) => {
    if (to === path.join(root, notes)) write("i18n.json", "another edit");
    rename(from, to);
  });
  try {
    expect(() => migrateLocaleKeys(root, true)).toThrow(/changed during migration/);
  } finally {
    spy.mockRestore();
  }
  expect(read(notes)).toBe(source);
  expect(read("i18n.json")).toBe("another edit");
});

it("refuses to reuse a translation for two different source messages", () => {
  const source = 'const text = { id: "title", message: "Title" };';
  write(notes, source);
  write("src/modules/parts/index.js", 'const text = { id: "title", message: "Job title" };');
  expect(() => migrateLocaleKeys(root, true)).toThrow(/conflicting source messages.*title/);
  expect(read(notes)).toBe(source);
});

it("does not take the translation of an older text for one that has none", () => {
  const source = 'const text = { id: "title", message: "Title" };';
  write(notes, source);
  catalog({ "notes.title": "Een oude titel" });
  const original = read("i18n.json");
  expect(() => migrateLocaleKeys(root, true)).toThrow(
    /nl: notes\.title already has a translation, and title, which becomes notes\.title, has none/,
  );
  expect(read(notes)).toBe(source);
  expect(read("i18n.json")).toBe(original);
});

it("keeps a translation that the same text already uses under the new key", () => {
  write(notes, 'const old = { id: "title", message: "Title" }; const next = { id: "notes.title", message: "Title" };');
  catalog({ "notes.title": "Titel" });
  expect(migrateLocaleKeys(root, true)).toMatchObject({ files: 1, keys: 1 });
  expect(JSON.parse(read("i18n.json")).locales.nl.messages).toEqual({ "notes.title": "Titel" });
});

it("moves a text that has no translation in any language", () => {
  write(notes, 'const text = { id: "subtitle", message: "Subtitle" };');
  expect(migrateLocaleKeys(root, true)).toMatchObject({ files: 1, keys: 1 });
  expect(JSON.parse(read("i18n.json")).locales.nl.messages).toEqual({ title: "Titel", sku: "SKU" });
});

it("names the file that it cannot parse", () => {
  write(notes, "const text = ;");
  expect(() => migrateLocaleKeys(root, true)).toThrow(/^src\/modules\/notes\/Entry\.tsx:1: /);
});

it("protects duplicate catalog entries from silent loss on rewrite", () => {
  const source = 'const text = { id: "title", message: "Title" };';
  write(notes, source);
  const duplicate = read("i18n.json").replace('"title":', '"title":"one","title":');
  write("i18n.json", duplicate);
  expect(() => migrateLocaleKeys(root, true)).toThrow(/duplicate key title/);
  expect(read(notes)).toBe(source);
  expect(read("i18n.json")).toBe(duplicate);
});

it.each([
  'const t = { id: "title", message: "Title", id: other };',
  'const t = { id: "title", ...props, message: "Title" };',
  'const t = <Trans id="title" message="Title" {...props} />;',
])("leaves potentially overridden descriptors alone in %s", (source) => {
  write(notes, source);
  expect(() => migrateLocaleKeys(root, true)).toThrow(/ambiguous translation/);
  expect(read(notes)).toBe(source);
});

it("runs through a package bin symlink and requires an explicit --apply", () => {
  const cli = path.join(root, "terp-migrate-locale-keys");
  fs.symlinkSync(fileURLToPath(new URL("./migrateLocaleKeys.js", import.meta.url)), cli);
  const run = (...args) => spawnSync(process.execPath, [cli, ...args], { cwd: root, encoding: "utf8" });
  const source = 'const text = { id: "title", message: "Title" };';
  write(notes, source);
  expect(run("--write").status).toBe(1);
  expect(run().stdout).toContain("title -> notes.title");
  expect(read(notes)).toBe(source);
  const applied = run("--apply");
  expect(applied.status).toBe(0);
  expect(applied.stdout).toContain("test expectations and snapshots");
  expect(read(notes)).toContain("notes.title");
});
