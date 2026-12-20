import type { NavItem } from "@terpjs/contract";
import { AppShell, NavLinkContext } from "@terpjs/react-core";

import { looks } from "./referenceLooks";
import { ReviewWorkflow } from "./ReviewWorkflow";
import { THEMES } from "./themes";
import "./referenceReview.css";

const pages: NavItem[] = [
  { to: "/hub-page", label: "Records", icon: "home" },
  { to: "/overview-page", label: "Sync definitions", icon: "layers" },
  { to: "/attention-page", label: "Needs attention", icon: "list" },
];

const routes = new Map([
  ["/records", "hub-page"],
  ["/records/syncs", "overview-page"],
  ["/records/attention", "attention-page"],
]);

/** The same specimen in the same shell for every look. No app styles on the components. */
export function ReferenceReview({ id, look, theme }: { id: string; look: string; theme: string }) {
  const nested = id === "detail-page" || id === "form-page";
  if (!nested && !pages.some((page) => page.to === "/" + id)) {
    throw new Error(`Unknown reference screen: ${id}`);
  }
  const link = (screen: string, record?: string) => location.pathname + "?" +
    new URLSearchParams({ review: screen, look, theme, ...(record && { record }) });
  const choice = (key: string, value: string) => {
    const url = new URL(window.location.href);
    url.searchParams.set(key, value);
    return url.href;
  };
  return (
    <>
      <nav aria-label="Reference looks" className="review-toolbar">
        <a href="./">← Workbench</a>
        <div>
          {["", ...Object.keys(looks)].map((key) => (
            <a key={key} aria-current={key === look ? "page" : undefined}
              href={choice("look", key)}>
              {looks[key]?.name ?? "Default"}
            </a>
          ))}
        </div>
        <label>
          Palette{" "}
          <select value={theme} onChange={(e) => window.location.assign(choice("theme", e.target.value))}>
            {THEMES.map((name) => <option key={name}>{name}</option>)}
          </select>
        </label>
      </nav>
      <AppShell
        title="Operations"
        mobileTitle="Operations"
        nav={pages}
        activePath={nested ? "/overview-page" : "/" + id}
        density={looks[look]?.density}
        renderLink={(item, children, { active }) => (
          <a href={link(item.to.slice(1))} aria-current={active ? "page" : undefined}>{children}</a>
        )}
      >
        <NavLinkContext.Provider value={({ to, children, attributes }) => {
          const href = to.startsWith("/records/syncs/") ? link("detail-page", to.split("/").pop())
            : link(routes.get(to) ?? "hub-page");
          return <a {...attributes} href={href}>{children}</a>;
        }}>
          <ReviewWorkflow id={id} link={link} />
        </NavLinkContext.Provider>
      </AppShell>
    </>
  );
}
