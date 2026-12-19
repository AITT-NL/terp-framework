import fs from "node:fs";
import { fileURLToPath } from "node:url";

import { describe, expect, it } from "vitest";

// The fonts the token sheet loads. A broken or missing font fails silently in the browser:
// the face does not load and its text is drawn in the system font, so nothing on screen says
// which file is at fault.

const here = (name) => fileURLToPath(new URL(name, import.meta.url));
const tokensCss = fs.readFileSync(here("./tokens.css"), "utf8");
const fontFiles = fs
  .readdirSync(here("./fonts/"))
  .filter((name) => name.endsWith(".woff2"))
  .sort();
const faces = [...tokensCss.matchAll(/@font-face\s*\{([^}]*)\}/g)].map((match) => match[1]);

describe("the token sheet's fonts", () => {
  it("names every font file once, and only files that exist", () => {
    const named = faces.flatMap((face) =>
      [...face.matchAll(/url\("\.\/fonts\/([^"]+)"\)/g)].map((match) => match[1]),
    );
    expect(named.sort()).toEqual(fontFiles);
  });

  it("puts the Latin face last, with no unicode-range", () => {
    // A browser tries the face defined last first. Last and unbounded, the Latin file draws
    // every character it holds, and a page fetches another subset only for one it lacks.
    expect(faces.at(-1)).toContain('url("./fonts/inter-latin-wght.woff2")');
    expect(faces.at(-1)).not.toContain("unicode-range");
    for (const face of faces.slice(0, -1)) expect(face).toContain("unicode-range");
  });

  it.each(fontFiles)("%s is whole", (name) => {
    // A WOFF2 header records the file's length at byte 8. A font that Git stores as text loses
    // a byte at every CR LF pair, as `packages/frontend/** text eol=lf` would do to two of
    // Inter's subsets; .gitattributes marks fonts binary for that reason.
    const bytes = fs.readFileSync(here(`./fonts/${name}`));
    expect(bytes.subarray(0, 4).toString("latin1")).toBe("wOF2");
    expect(bytes.readUInt32BE(8)).toBe(bytes.length);
  });
});
