#!/usr/bin/env node
// Print an editable starting point. The app owns the exported files (ADR 0224).
import { markSvg } from "../src/marks.js";
import { parseArgs } from "node:util";
import { looks, lookSheet, overviewSource } from "../src/looks.js";

function help() {
  console.log("Usage: terp-look <name> [--brand '#rrggbb'] [--nav '#rrggbb']");
  console.log("       terp-look <name> --shell | --overview | --mark\n");
  console.log("Print tokens for src/theme.css, --shell for layout-contract.json --overview for overview.ts or --mark for favicon.svg.");
  for (const [key, { shell, appearance, overview }] of Object.entries(looks)) {
    console.log(`  ${key}  ${shell.navPlacement}, ${shell.density}, ${shell.contentWidth}, ` +
      `${appearance.icons} icons, ${appearance.buttonFace} buttons, ${overview.records}`);
  }
}

function main() {
  if (!process.argv[2] || process.argv[2] === "--help") return help();
  const { positionals, values } = parseArgs({
    options: { brand: { type: "string" }, nav: { type: "string" }, shell: { type: "boolean" }, overview: { type: "boolean" }, mark: { type: "boolean" } },
    allowPositionals: true,
  });
  const [name] = positionals;
  if (positionals.length !== 1 || !Object.hasOwn(looks, name)) {
    throw new Error("Choose one starting look.");
  }
  const { brand, nav: navColor, shell, overview, mark } = values;
  const formats = [shell, overview, mark].filter(Boolean).length;
  if (formats > 1 || (formats && (brand !== undefined || navColor !== undefined))) {
    throw new Error("Use --shell, --overview or --mark separately.");
  }
  for (const value of [brand, navColor]) {
    if (value !== undefined && !/^#[a-f0-9]{6}$/i.test(value)) throw new Error("Use a six-digit hex color.");
  }
  const look = looks[name];
  if (mark) return process.stdout.write(markSvg(look.appearance.mark));
  if (overview) return process.stdout.write(overviewSource(look.overview, look.appearance));
  process.stdout.write(shell
    ? JSON.stringify({ shell: look.shell }, null, 2) + "\n"
    : lookSheet({ colors: look, type: look, shape: look, brand, navColor }));
}

try {
  main();
} catch (error) {
  console.error(error.message, "Run terp-look --help for usage.");
  process.exitCode = 2;
}
