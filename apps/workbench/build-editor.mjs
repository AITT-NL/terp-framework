import { mkdir, writeFile } from "node:fs/promises";
import react from "@vitejs/plugin-react";
import { build } from "vite";

// Bundle the editor separately from the specimen catalog and dev server.
// Check the output graph before promising that a single file is enough.
const { output } = await build({
  configFile: false,
  plugins: [react()],
  build: {
    write: false,
    assetsInlineLimit: Number.MAX_SAFE_INTEGER,
    cssCodeSplit: false,
    rolldownOptions: { input: "src/editor.tsx" },
  },
});
const script = output.find(asset => asset.type === "chunk" && asset.isEntry);
const styles = output.find(asset => asset.type === "asset" && asset.fileName.endsWith(".css"));
if (output.length !== 2 || !script || !styles || script.imports.length || script.dynamicImports.length) {
  throw new Error("The editor needs exactly one script and one stylesheet with embedded fonts.");
}
const css = styles.source.toString();
if (/<\/style/i.test(css) || /url\(\s*["']?(?!data:|["'])/i.test(css)) {
  throw new Error("The editor stylesheet must be self-contained.");
}
const html = `<!doctype html>
<html lang="en"><head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Terp · Compare looks</title>
<style>${css}</style>
</head><body>
<div id="root"></div>
<script type="module">${script.code.replace(/<\/script/gi, "<\\/script")}</script>
</body></html>`;
await mkdir("dist", { recursive: true });
await writeFile("dist/terp-editor.html", html);
console.log("Wrote dist/terp-editor.html");
