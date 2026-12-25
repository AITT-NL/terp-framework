/** The app's own `index.html`, put on the page in which `frontend-screens` opens the app (ADR 0257). */
import { inNode } from "./servedApi";

/** What a browser runs. A script of any other type is data, which the app reads from the page. */
const PROGRAM = /^(?:|module|(?:text|application)\/(?:x-)?(?:java|ecma)script)$/i;

export interface Shown {
  /** The entry files: the module scripts of the page, from its folder. */
  entries: string[];
  /** What the scripts of the page threw. */
  thrown: unknown[];
  /** The scripts that a browser runs and this check does not. */
  leftOut: string[];
}

/** Put the tags of *text* on this page, run its scripts as a browser does, and give its entry files. */
export function showPage(text: string): Shown {
  // The build writes the address of the app there, and here that is the start.
  const page = new DOMParser().parseFromString(text.replaceAll("%BASE_URL%", "/"), "text/html");
  const here = window.location.origin;
  const shown: Shown = { entries: [], thrown: [], leftOut: [] };
  const programs: [string, string][] = [];
  for (const script of page.querySelectorAll("script")) {
    const type = (script.getAttribute("type") ?? "").trim();
    if (!PROGRAM.test(type)) continue;
    script.remove();
    if (script.hasAttribute("nomodule")) continue;
    const src = script.getAttribute("src");
    const isModule = type.toLowerCase() === "module";
    // From the folder of index.html, as Vite reads them, and not from the file of this check.
    const { origin, pathname } = URL.parse(src ?? "", here) ?? {};
    const text = src === null ? script.textContent : origin === here ? inNode.publicFile(pathname!) : null;
    if (isModule && src !== null && origin === here) shown.entries.push(pathname!);
    else if (isModule || text === null) shown.leftOut.push(src ?? "a module written in the page");
    else programs.push([text, src ?? "index.html"]);
  }
  for (const tag of ["documentElement", "body"] as const) {
    for (const { name, value } of page[tag].attributes) document[tag].setAttribute(name, value);
  }
  document.head.append(...page.head.childNodes);
  document.body.replaceChildren(...page.body.childNodes);
  for (const [program, name] of programs) {
    try {
      inNode.run(program, name);
    } catch (error) {
      shown.thrown.push(error);
    }
  }
  return shown;
}
