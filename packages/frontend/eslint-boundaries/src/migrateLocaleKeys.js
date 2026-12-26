#!/usr/bin/env node
/** Preview or apply module prefixes to static UiText ids and their i18n.json entries. */
import fs from "node:fs";
import path from "node:path";
import { pathToFileURL } from "node:url";
import tseslint from "typescript-eslint";

import { sourceFiles } from "./budget.js";
import {
  activeI18nDeclaration, i18nDeclarationProblem, literalUiText, translationOwner,
} from "./index.js";

function visitSource(source, filePath, onNode) {
  let parsed;
  try {
    parsed = tseslint.parser.parseForESLint(source, { filePath, range: true });
  } catch (error) {
    throw new Error(`${filePath}:${error.lineNumber}: ${error.message}`, { cause: error });
  }
  const { ast, visitorKeys } = parsed;
  function visit(node) {
    if (!node) return;
    onNode(node);
    for (const key of visitorKeys[node.type]) {
      const child = node[key];
      if (Array.isArray(child)) child.forEach(visit);
      else visit(child);
    }
  }
  visit(ast);
}

// JSON.parse keeps just the last value of a repeated key. Rewriting that object
// would silently discard the other translations, including unrelated entries.
function checkCatalogKeys(source) {
  visitSource(`(${source})`, "catalog.ts", (node) => {
    if (node.type !== "ObjectExpression") return;
    const seen = new Set();
    for (const { key } of node.properties) {
      if (seen.has(key.value)) throw new Error(`i18n.json: duplicate key ${key.value}`);
      seen.add(key.value);
    }
  });
}

function descriptors(source, filePath) {
  const found = [];
  visitSource(source, filePath, (node) => {
    const text = literalUiText(node);
    if (!text) return;
    // A spread before both fields is safe. A later one could override either.
    const seen = new Set();
    for (const field of node.properties ?? node.attributes) {
      const name = field.name?.name ?? field.key?.name ?? field.key?.value;
      const dynamic = field.computed || field.type === "SpreadElement" || field.type === "JSXSpreadAttribute";
      if ((dynamic && seen.size) || seen.has(name)) {
        throw new Error(`${filePath}:${field.loc.start.line}: ambiguous translation id or message`);
      }
      if (!dynamic && (name === "id" || name === "message")) seen.add(name);
    }
    found.push(text);
  });
  return found;
}

function migrateCatalogs(locales, moves, retained, originals) {
  for (const [locale, catalog] of Object.entries(locales)) {
    const { messages, allowIdentical } = catalog;
    if (!messages) continue;
    const original = { ...messages };
    const allowed = new Set(allowIdentical);
    for (const [destination, id] of moves) {
      if (!Object.hasOwn(original, id)) {
        // An entry under the new key that no source text uses belongs to an older text.
        if (Object.hasOwn(original, destination) && !retained.has(destination)) {
          throw new Error(`${locale}: ${destination} already has a translation, and ${id}, ` +
            `which becomes ${destination}, has none: translate ${id} or remove the entry of ${destination}`);
        }
        continue;
      }
      if (originals.get(id) === null) {
        throw new Error(`${locale}: conflicting source messages share the translation for ${id}`);
      }
      if (Object.hasOwn(original, destination) &&
          (original[id] !== original[destination] || allowed.has(id) !== allowed.has(destination))) {
        throw new Error(`${locale}: conflicting catalog entries for ${id} and ${destination}`);
      }
      messages[destination] = original[id];
      if (allowed.has(id) && !allowed.has(destination)) allowIdentical.push(destination);
    }
    // A key can be shared by two modules and by code outside either of them.
    for (const id of new Set(moves.values())) {
      if (retained.has(id) || moves.has(id)) continue;
      delete messages[id];
      if (allowed.has(id)) catalog.allowIdentical = catalog.allowIdentical.filter((key) => key !== id);
    }
  }
}

function checkPath(file) {
  if (fs.lstatSync(file).isSymbolicLink()) throw new Error(`Refusing a symbolic link: ${file}`);
}

function requireUnchanged(file, expected) {
  checkPath(file);
  if (!fs.readFileSync(file).equals(Buffer.from(expected))) {
    throw new Error(`File changed during migration: ${file}`);
  }
}

// Stage beside each destination. If a rollback fails, keep that file's original
// and keep restoring the other files.
function applyEdits(edits) {
  const stages = [];
  try {
    for (const [file, { before, after }] of edits) {
      const dir = fs.mkdtempSync(path.join(path.dirname(file), ".terp-keys-"));
      const next = path.join(dir, "next");
      const backup = path.join(dir, "previous");
      stages.push({ dir, file, next, backup, before, after });
      checkPath(file);
      fs.copyFileSync(file, backup);
      requireUnchanged(backup, before);
      fs.writeFileSync(next, after);
      fs.chmodSync(next, fs.statSync(backup).mode);
    }
    for (const stage of stages) {
      requireUnchanged(stage.file, stage.before);
      fs.renameSync(stage.next, stage.file);
      stage.applied = true;
    }
  } catch (error) {
    const recovery = [];
    for (const stage of stages.reverse()) {
      if (!stage.applied) continue;
      try {
        requireUnchanged(stage.file, stage.after);
        fs.renameSync(stage.backup, stage.file);
      } catch (failure) {
        stage.keep = true;
        recovery.push(`${stage.file} (${failure.message}). Original saved at ${stage.backup}`);
      }
    }
    if (recovery.length) throw new Error([error.message, ...recovery].join("\n"), { cause: error });
    throw error;
  } finally {
    for (const { dir, keep } of stages) {
      if (!keep) fs.rmSync(dir, { recursive: true, force: true });
    }
  }
}

function remember(messages, key, message) {
  messages.set(key, messages.has(key) && messages.get(key) !== message ? null : message);
}

/** Validate every input and destination before writing the first change. */
export function migrateLocaleKeys(root, apply = false) {
  checkPath(path.join(root, "src"));
  checkPath(path.join(root, "i18n.json"));
  const active = activeI18nDeclaration(root);
  if (!active) throw new Error("Missing i18n.json");
  const problem = i18nDeclarationProblem(active);
  if (problem) throw new Error(problem);
  const { declaration, file: catalog } = active;
  const moves = new Map();
  const retained = new Set();
  const originals = new Map();
  const messages = new Map();
  const edits = new Map();
  const plan = [];
  for (const file of sourceFiles(root, { rejectLinks: true }).sort()) {
    const relative = path.relative(root, file);
    const owner = translationOwner(relative);
    const source = fs.readFileSync(file, "utf8");
    const offsets = [];
    for (const { id, message, literal } of descriptors(source, relative)) {
      const move = owner && !id.startsWith(owner + ".");
      const key = move ? owner + "." + id : id;
      remember(originals, id, message);
      remember(messages, key, message);
      if (!move) {
        retained.add(id);
        continue;
      }
      if (!/^[a-zA-Z0-9_-]+$/.test(owner) || !id.trim() || !message.trim()) {
        throw new Error(`${relative}: check module name and empty translations before migrating`);
      }
      offsets.push(literal.range[0] + 1);
      moves.set(key, id);
      plan.push(`${relative}:${literal.loc.start.line}  ${id} -> ${key}`);
    }
    if (!offsets.length) continue;
    let updated = source;
    for (const at of offsets.sort((a, b) => b - a)) {
      updated = updated.slice(0, at) + owner + "." + updated.slice(at);
    }
    edits.set(file, { before: source, after: updated });
  }
  for (const [key, id] of moves) {
    if (messages.get(key) === null) {
      throw new Error(`Conflicting source messages for ${key}, which ${id} becomes: give each message an id of its own`);
    }
  }
  const before = JSON.stringify(declaration);
  migrateCatalogs(declaration.locales, moves, retained, originals);
  if (before !== JSON.stringify(declaration)) {
    checkCatalogKeys(active.source);
    plan.push("i18n.json  update messages and allowIdentical");
    edits.set(catalog, { before: active.source, after: JSON.stringify(declaration, null, 2) + "\n" });
  }
  if (apply) applyEdits(edits);
  return { plan, files: edits.size, keys: moves.size };
}

if (process.argv[1] && import.meta.url === pathToFileURL(fs.realpathSync(process.argv[1])).href) {
  try {
    const args = process.argv.slice(2);
    if (args.length > 1 || (args.length && args[0] !== "--apply")) {
      throw new Error("Usage: terp-migrate-locale-keys [--apply] (from the frontend directory)");
    }
    const apply = args[0] === "--apply";
    const { plan, files, keys } = migrateLocaleKeys(process.cwd(), apply);
    for (const line of plan) console.log(line);
    console.log(`${apply ? "Applied" : "Preview"}: ${keys} keys in ${files} files.`);
    if (!apply && files) console.log("Review the plan, then run terp-migrate-locale-keys --apply.");
    if (files) console.log("Check dynamic lookups, test expectations and snapshots separately.");
  } catch (error) {
    console.error(error.message);
    process.exitCode = 1;
  }
}
