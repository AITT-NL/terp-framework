import type { NavItem } from "@terpjs/contract";
import { AppShell, NavLinkContext } from "@terpjs/react-core";

import { looks } from "./referenceLooks";
import { ALL_SPECIMENS } from "./specimens";
import { THEMES } from "./themes";
import "./referenceReview.css";

const pages: NavItem[] = [
  { to: "/overview-page", label: "Overview", icon: "list" },
  { to: "/detail-page", label: "Record", icon: "layers" },
  { to: "/form-page", label: "Form", icon: "settings" },
  { to: "/hub-page", label: "Hub", icon: "home" },
];

const routes = new Map([
  ["/records", "hub-page"],
  ["/records/syncs", "overview-page"],
]);

/** The same specimen in the same shell for every look. No app styles on the components. */
export function ReferenceReview({ id, look, theme }: { id: string; look: string; theme: string }) {
  const specimen = ALL_SPECIMENS.find((item) => item.id === id);
  if (!specimen || !pages.some((page) => page.to === "/" + id)) {
    throw new Error(`Unknown reference screen: ${id}`);
  }
  const link = (screen: string) => "?" + new URLSearchParams({ review: screen, look, theme });
  const choose = (key: string, value: string) => {
    const url = new URL(window.location.href);
    url.searchParams.set(key, value);
    window.location.assign(url);
  };
  return (
    <>
      <nav aria-label="Reference looks" className="review-toolbar">
        <a href="./">← Workbench</a>
        <div>
          {["", ...Object.keys(looks)].map((key) => (
            <a key={key} aria-current={key === look ? "page" : undefined}
              href={"?" + new URLSearchParams({ review: id, look: key, theme })}>
              {looks[key]?.name ?? "Default"}
            </a>
          ))}
        </div>
        <label>
          Palette{" "}
          <select value={theme} onChange={(e) => choose("theme", e.target.value)}>
            {THEMES.map((name) => <option key={name}>{name}</option>)}
          </select>
        </label>
      </nav>
      <AppShell
        title="Operations"
        nav={pages}
        activePath={"/" + id}
        density={looks[look]?.density}
        renderLink={(item, children, { active }) => (
          <a href={link(item.to.slice(1))} aria-current={active ? "page" : undefined}>{children}</a>
        )}
      >
        <NavLinkContext.Provider value={({ to, children, attributes }) => {
          const target = routes.get(to);
          if (target) return <a {...attributes} href={link(target)}>{children}</a>;
          // Sample cards without a corresponding review page should never
          // send someone to an unrelated URL on the workbench server.
          return <a {...attributes} role="link" aria-disabled="true" title="No example page available">{children}</a>;
        }}>
          {specimen.node}
        </NavLinkContext.Provider>
      </AppShell>
    </>
  );
}
