import { useEffect, useRef, useState } from "react";
import type { NavItem } from "@terpjs/contract";
import { AppearanceProvider, AppShell, Button, Field, Input, LoginFrame, NavLinkContext, Select, Stack, useTheme, type Theme } from "@terpjs/react-core";

import { markSvg } from "@terpjs/contract/marks";
import { lookSheet, looks } from "@terpjs/contract/looks";
import { THEMES } from "./themes";
import { usePhoneSession, useSampleSession, type ReviewDraft } from "./reviewSession";
import { ReviewWorkflow } from "./ReviewWorkflow";
import { LookControls, designParams, readDesign, type Design, type PhoneWidth } from "./LookControls";

import styles from "./ReferenceReview.module.css";

const pages: NavItem[] = [
  { to: "/hub-page", label: "Records", icon: "hub" },
  { to: "/overview-page", label: "Sync definitions", icon: "layers" },
  { to: "/attention-page", label: "Needs attention", icon: "bell" },
];

const routes = new Map([
  ["/records", "hub-page"],
  ["/records/directory", "directory-page"],
  ["/records/syncs", "overview-page"],
  ["/records/attention", "attention-page"],
]);

// Preview the real signed-out frame without mounting an auth provider or
// asking the browser for credentials. These are read-only presentation values.
function SignInPreview({ title, open }: { title: string; open: () => void }) {
  return (
    <LoginFrame title={title}>
      <Stack gap={4}>
        <Field label="Email">
          <Input value="demo@example.test" autoComplete="off" readOnly />
        </Field>
        <Field label="Password">
          <Input value="••••••••••" autoComplete="off" readOnly />
        </Field>
        <Button fullWidth onClick={open}>Open workspace preview</Button>
      </Stack>
    </LoginFrame>
  );
}

// Only send the public, serialised appearance choices. Keep src stable so a
// palette or size change preserves the preview's current page and live form.
function PhonePreview({ width, url, settings, drafts }: {
  drafts: Map<string, ReviewDraft>;
  width: Exclude<PhoneWidth, "">; url: string; settings: string }) {
  const frame = useRef<HTMLIFrameElement>(null);
  const name = usePhoneSession(frame, drafts);
  const [start] = useState(url);
  const update = () => {
    // A standalone file has an opaque origin. The frame checks its parent in both modes.
    const origin = location.protocol === "file:" ? "*" : location.origin;
    frame.current?.contentWindow?.postMessage({ type: "terp-review-design", settings }, origin);
  };
  useEffect(update, [settings]);
  return <iframe ref={frame} name={name} title="Phone preview" width={width} height={width === "320" ? 640 : 844}
    src={start} onLoad={update} />;
}

/** The shell and token sheet use the same design that the toolbar exports. */
export function ReferenceReview({ id, startInGallery = false }: { id: string; startInGallery?: boolean }) {
  const params = new URLSearchParams(location.search);
  const gallery = window.parent !== window && params.get("frame") === "gallery";
  const embedded = gallery || (window.parent !== window && params.get("frame") === "phone");
  const [comparing, setComparing] = useState(startInGallery);
  const [phone, setPhone] = useState<PhoneWidth>("");
  const draftKey = !gallery && id === "form-page" ? params.get("record") ?? "" : null;
  const session = useSampleSession(!!phone, draftKey);
  const [design, setDesign] = useState(() => readDesign(params));
  const { theme, setTheme } = useTheme()!;
  const { density, navPlacement, contentWidth, colors, type, shape } = design;
  const css = lookSheet({
    colors: looks[colors], type: looks[type], shape: looks[shape],
    brand: design.brand, navColor: design.navColor, components: design.components,
  });
  const nested = id === "detail-page" || id === "form-page";
  if (!nested && id !== "login-page" && id !== "directory-page" && !pages.some((page) => page.to === "/" + id)) {
    throw new Error(`Unknown reference screen: ${id}`);
  }
  const link = (screen: string, record?: string, next = design, palette = theme) =>
    location.pathname + "?" + new URLSearchParams({
      review: screen, look: next.look, theme: palette, ...designParams(next), ...(record && { record }),
      ...(embedded && { frame: "phone" }),
    });
  useEffect(() => {
    if (!embedded || gallery) return;
    const receive = (event: MessageEvent) => {
      // Chromium and WebKit serialize a file sender as "null" even when
      // location.origin reports "file://". Never admit that origin over HTTP.
      const localFile = location.protocol === "file:" && event.origin === "null";
      if (event.source !== window.parent || (!localFile && event.origin !== location.origin) ||
          event.data?.type !== "terp-review-design" || typeof event.data.settings !== "string") return;
      const incoming = new URLSearchParams(event.data.settings);
      const palette = THEMES.find(value => value === incoming.get("theme"));
      const look = incoming.get("look");
      if (!palette || (look && !Object.hasOwn(looks, look))) return;
      const next = readDesign(incoming);
      const record = new URLSearchParams(location.search).get("record");
      history.replaceState(null, "", link(id, record ?? undefined, next, palette));
      setDesign(next);
      setTheme(palette);
    };
    window.addEventListener("message", receive);
    return () => window.removeEventListener("message", receive);
  }, [embedded, gallery, id, setTheme]);
  const change = (next: Design, palette: Theme) => {
    const record = params.get("record");
    history.replaceState(null, "", link(id, record ?? undefined, next, palette));
    setDesign(next);
    setTheme(palette);
  };
  return (
    <>
      <link rel="icon" type="image/svg+xml" href={"data:image/svg+xml," + encodeURIComponent(markSvg(design.mark))} />
      <style>{css}</style>
      {!embedded && <LookControls design={design} theme={theme} css={css} change={change}
        phone={phone} setPhone={setPhone} screen={id} comparing={comparing} setComparing={setComparing}
        openScreen={(screen, next) => location.assign(link(screen, undefined, next))} />}
      {phone && (
        <div className={styles.stage} data-theme="evening">
          <div className={styles.actions} data-density="compact">
            <Select aria-label="Phone size" value={phone} options={[
              { value: "320", label: "320px" }, { value: "390", label: "390px" },
            ] as const} onValueChange={setPhone} />
            <Button size="sm" variant="secondary" onClick={() => setPhone("")}>Exit preview</Button>
          </div>
          <PhonePreview drafts={session.drafts} width={phone} url={link(id, params.get("record") ?? undefined) + "&frame=phone"}
            settings={new URLSearchParams({ look: design.look, theme, ...designParams(design) }).toString()} />
        </div>
      )}
      <div hidden={!!phone || comparing}>
        <AppearanceProvider appearance={design}>
          {id === "login-page" ? (
            <SignInPreview title={looks[design.look]?.name ?? "Operations"} open={() => location.assign(link("hub-page"))} />
          ) : (
            <AppShell
              title={looks[design.look]?.name ?? "Operations"}
              mobileTitle={looks[design.look]?.name ?? "Operations"}
              renderBrandLink={({ children, attributes }) => <a {...attributes} href={link("hub-page")}>{children}</a>}
              nav={pages}
              activePath={nested ? "/overview-page" : id === "directory-page" ? "/hub-page" : "/" + id}
              density={density}
              navPlacement={navPlacement}
              contentWidth={contentWidth}
              renderLink={(item, children, { active }) => (
                <a href={link(item.to.slice(1))} aria-current={active ? "page" : undefined}>{children}</a>
              )}
            >
              <NavLinkContext.Provider value={({ to, children, attributes }) => {
                const href = to.startsWith("/records/syncs/") ? link("detail-page", to.split("/").pop())
                  : link(routes.get(to) ?? "hub-page");
                return <a {...attributes} href={href}>{children}</a>;
              }}>
                {session.data !== undefined && (
                  <ReviewWorkflow id={id} link={link} layout={design} draft={session.draft} changeDraft={session.changeDraft}
                    sample={gallery ? null : session.data} save={session.save} />
                )}
              </NavLinkContext.Provider>
            </AppShell>
          )}
        </AppearanceProvider>
      </div>
    </>
  );
}
