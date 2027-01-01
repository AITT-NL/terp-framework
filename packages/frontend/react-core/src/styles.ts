/**
 * The one stylesheet for react-core: component base styles, variants and
 * interaction states, keyed by the `data-terp` / `data-variant` attributes the
 * components stamp on their roots (ADR 0094).
 *
 * Rules are attribute selectors, never class names, so they meet no class an app
 * writes: the boundary lint refuses `style` in app modules and lets a class from a
 * sibling CSS Module onto a native element only, never onto a framework control
 * (ADR 0217). react-core itself is allowed to inject a stylesheet; the rule
 * targets *app modules*.
 *
 * THIS SHEET CARRIES NO `!important`. It carried 35 at 0.7.0, and the count going
 * to zero is what the migration was for: every rule here is now beatable by an
 * app's own unlayered stylesheet without `!important` and without out-specifying
 * anything (since ADR 0225 that is a sheet under the no-style-imports marker;
 * `theme.css` sets tokens). A new escalation is therefore a claim that some element still styles
 * itself inline on the same property — state it, with the file, or do not add it.
 *
 * THE LEDGER IS EMPTY. No module declares a module-scope base style object any more,
 * and the unmarked-surface worklist is empty with it — both gated in markers.test.ts,
 * both kept rather than deleted, for the reason the escalation ledger below is kept:
 * an empty gate is where the next entry has to justify itself.
 *
 * And the measure is now the whole surface rather than the annotated part of it. The
 * ledger counts module-scope `CSSProperties` declarations, which a call-site literal and
 * an unannotated style object both slip past — that is how the built-in admin views kept
 * five base styles through the entire migration with both ratchets reading clean. A third
 * gate counts inline style SITES per file, so the only way out of it is to render none;
 * the nine that remain are ADR 0094 §3's permanent inline side and nothing else, named
 * one by one in markers.test.ts.
 *
 * A migrated component gets its base here and renders no `style={}` for it —
 * though it may still pass an inline value the sheet has no business owning, which
 * is why `Stack` keeps `align` / `justify` inline and why DataViewTable keeps a
 * dragged column width.
 *
 * The mechanism is worth keeping even with the ledger empty, because it is what a
 * new rule has to reason about: `style={}` outranks any author rule, in any layer,
 * for `:hover` / `:focus` / `:disabled` alike, so a state rule aimed at an element
 * that styles itself inline is INERT — it works, nothing renders differently, and
 * the claim quietly becomes a lie. And the escalation that fixes it comes off per
 * CONSUMER, not per rule: several selectors are shared, so a shared rule may drop
 * its `!important` only when the LAST element it matches has migrated. Dropping
 * `input`'s when the first three had left a disabled `Combobox` painted exactly
 * like an enabled one.
 *
 * It runs the other way too, and that direction is quieter: an escalation kept
 * after its last inline consumer migrated still outranks an app's own unlayered
 * stylesheet, which this phase exists to empower, and nothing renders differently to say so.
 * `tab` was in that state until its rules were relaxed.
 *
 * ## Layers
 *
 * The sheet is ordered by cascade layer rather than by source order, because
 * source order is what actually decides these rules and it is not something a
 * reader can see. `[data-terp]:focus-visible` and
 * `[data-terp="button"][data-variant="primary"]` both weigh (0,2,0) — an
 * attribute plus a pseudo-class against two attributes — so nothing but their
 * order in this file separates them. The shared focus ring has always been
 * declared near the top; the moment the primary button's resting shadow became
 * a rule here instead of an inline style, the ring stopped painting on the most
 * focus-relevant control in the package. Measured, not reasoned about: with
 * both in one layer the focused primary button computes
 * `rgba(15,23,42,0.06) 0 1px 2px` — its resting shadow — and with the ring in
 * `terp.state` it computes `rgba(37,99,235,0.35) 0 0 0 3px`.
 *
 * `terp.state` sits above `terp.base`, so a state rule wins on layer order
 * whatever its specificity and wherever it sits in the file, and needs no
 * `!important`. `terp.motion` sits above both so the reduced-motion override
 * beats every transition.
 *
 * Two things are deliberately left UNLAYERED, and the reason is the same for
 * both: unlayered author declarations beat layered ones regardless of
 * specificity. The density re-scoping must therefore stay unlayered, or the
 * contract's own unlayered `:root` token values would beat it and the compact
 * attribute would do nothing. And an app's own sheets are unlayered too: its
 * `theme.css` overrides any token, and a stylesheet it imports under the
 * no-style-imports marker (ADR 0225) any framework rule, without `!important` —
 * the restyling this phase exists to enable.
 *
 * ## Roles
 *
 * A heading reads `--font-family-heading` and `--font-weight-heading`, a control
 * `--radius-control` and a container `--radius-container`, never the scale step behind
 * them (ADR 0223). Each role defaults to a reference to that step, so a theme that moves
 * the scale still moves every reader, and a theme that sets a role separates its readers
 * from the scale. Which rules read which role, and which still read `--radius-md` or
 * `--radius-lg` directly, are exact lists in `roles.test.ts`: a new corner or a new title
 * is a choice between a role and a step, recorded there.
 *
 * ## Motion
 *
 * Every `transition` here names the published motion scale rather than a literal.
 * It wrote `150ms ease` 28 times and `100ms ease` once while reading a motion token
 * zero times — four duration tokens and three easings published in 2a with no reader,
 * which is the shape `--color-fg-on-brand` was deleted for. Wiring them was provably
 * inert: `--motion-duration-fast` IS `150ms`, `--motion-duration-instant` IS `100ms`
 * and `--motion-easing-standard` IS `ease`, so all 29 literals mapped onto a token
 * pair and no computed value changed.
 *
 * Four tokens stay unread, and that is a recorded position rather than an oversight:
 * `--motion-duration-base`, `--motion-duration-slow`, `--motion-easing-entrance` and
 * `--motion-easing-exit` map onto no literal this sheet contains. Deleting them is a
 * contract change (the manifest publishes them); giving them readers means inventing
 * overlay entrance/exit animations, which is a behaviour change dressed as a token
 * wiring — and the screenshot lane runs with `animations: "disabled"`, so it could not
 * see either the animation or a wrong duration in it. They are named in
 * `tokens.guard.test.ts` as an exact list, so wiring one shrinks that list and
 * publishing an eighth forces the decision instead of drifting.
 *
 * The spinner's `0.8s` is the one deliberate literal left. It is a rotation period
 * rather than an interaction step, and the scale tops out at 400ms, so there is no
 * token to name — the gate is scoped to `transition` for exactly that reason.
 *
 * The injector is idempotent, SSR-safe (guarded on `document`), and appends
 * the rules through `textContent` — never `innerHTML` — so no HTML sink is
 * touched.
 */

import { recordAnchor, recordLinkWrapper } from "./dataview/recordLink";
import { MEDIUM_VIEWPORT, NARROW_VIEWPORT, ROOMY_VIEWPORT_QUERY, WIDE_VIEWPORT_QUERY } from "./breakpoints";

/** The `<style>` element id used to detect a prior injection. */
export const TERP_STYLES_ID = "terp-core-styles";

// Limit presets to the ordinary Stack form and the record's own Cards.
// A DataView or editor inside a Card keeps its independent layout.
const fieldForm = 'form[data-terp="stack"][data-direction="column"]:has(> [data-terp="field"]):not([data-padding], [data-direction-wide], :has(> [data-terp="card"]))';
const recordCard = ':is([data-terp="page"] > *, [data-terp="page"] > :is([data-terp="grid"], [data-terp="stack"]) > *, [data-terp="page"] > [data-terp="grid"] > [data-terp="stack"] > *)[data-terp="card"]:not([data-variant])';

/** The component base, variant and interaction rules react-core injects once. */
export const TERP_STYLES_CSS = `
@layer terp.reset, terp.base, terp.state, terp.motion;

/* Density: a subtree stamped data-density="compact" re-scopes the live density
   tokens to their compact counterparts, and every rule reading a live token
   follows via custom-property inheritance. Two dimensions today: control
   height, read by Button, Input, Select and the date-picker trigger; and cell
   padding, read by the DataView's header and body cells, its cards, its
   expanded-row cell and the inline padding of its toolbar and pagination bars.
   The cell tokens were published one stage before anything read them and were
   deleted for it — they are back here, with their readers, in the same commit.

   The bars read only the inline half (--density-cell-pad-x, with --space-2
   vertically) so a bar's left edge stays flush with the first cell's text at
   either density. The header reads the same inline half and keeps --space-2
   vertically, because its comfortable value already IS the compact cell value:
   density moves the header's inline axis only, and tying a comfortable header
   to the compact scale would surprise anyone moving it from theme.css.

   An app sets density per subtree (the shell for an app-wide default, an
   embedded DataView for one table), never per rule. "comfortable" is the token
   sheet's :root value and has a rule of its own below, so a comfortable island
   inside a compact subtree works.

   Unlayered on purpose: the contract's token sheet declares these on :root
   without a layer, and an unlayered declaration beats a layered one whatever
   its specificity — inside a layer this rule would lose to :root whenever the
   attribute sits on the same element as those :root declarations (the app sets
   data-density on <html> for an app-wide default), and the attribute would
   silently do nothing. On any element BELOW the root the mechanism does not
   depend on that at all: a custom property declared on an ancestor is inherited
   rather than cascaded against, so a DataView stamping the attribute on itself
   wins over :root whatever the source order. */
/* The comfortable island, which ADR 0094 deferred "until something asks" — and the shell
   taking a density of its own is what asked. DataView's own docstring names the gap: inside an
   already-compact subtree, density="comfortable" did not make anything comfortable, because
   comfortable was the ABSENCE of an attribute and absence cannot override an ancestor.
   That was fine while nothing could put a DataView inside a compact subtree. With
   AppShell density="compact" it becomes a legal prop combination that silently does nothing —
   the shape this phase keeps refusing, most recently in Select's options union. (A running tally
   lived here and in four other places, and two of them said three. A citation keeps.)
   The mechanism is the compact rule mirrored, and it works through INHERITANCE rather than
   specificity: the nearest ancestor carrying either attribute sets the live tokens for its
   subtree, so an island simply re-sets them. The two selectors never match the same element,
   so they never compete. Unlayered for the compact rule's reason — inside a layer it would
   tie with the contract's own unlayered :root values whenever the attribute lands on <html>,
   which is what the :root-qualified copies below settle.
   The values are the :root values by construction, so stamping comfortable where nothing is
   compact computes exactly what it computed before: provably zero-diff. */
/* Each selector is written twice, and the :root-qualified copy is the load-bearing one. The
   contract declares these same custom properties on :root, unlayered, at (0,1,0) — and a
   bare [data-density="..."] on <html> is ALSO (0,1,0), so the two tied and only the order
   the two sheets happened to load decided the winner. A production build extracts tokens.css
   to a <link> that precedes the injected sheet, so react-core won by construction and the
   exposure was the dev server and any host loading the tokens late. :root[data-density] is
   (0,2,0) and wins outright; the unqualified copy stays for a density island on a subtree,
   where there is no :root to qualify and nothing to compete with. */
:root[data-density="comfortable"],
[data-density="comfortable"] {
  --density-control-min-height: var(--density-comfortable-control-min-height);
  --density-cell-pad-y: var(--density-comfortable-cell-pad-y);
  --density-cell-pad-x: var(--density-comfortable-cell-pad-x);
}
:root[data-density="compact"],
[data-density="compact"] {
  --density-control-min-height: var(--density-compact-control-min-height);
  --density-cell-pad-y: var(--density-compact-cell-pad-y);
  --density-cell-pad-x: var(--density-compact-cell-pad-x);
}
/* The content column's gutter, tightened for a phone. One remap, and it replaces the two
   base-plus-variant pairs the header and main each used to carry: everything that has to
   start on the same vertical line now reads --shell-gutter and the variant moves the value
   once. The band the page header renders also reads it as a NEGATIVE margin to bleed to the
   column's edge, so a fourth and fifth copy of the same measure would have arrived with it —
   which is what turned this from a nice-to-have into the mechanism.

   UNLAYERED, beside the density remap, for the reason recorded there and not by analogy:
   tokens.css declares --shell-gutter on :root and ships as an extracted <link> that PRECEDES
   the injected sheet, so a layered copy of this rule would lose to it in a production build
   while winning in dev. (0,2,0) against :root's (0,1,0) settles it here in either. */
[data-terp="appshell"][data-variant="mobile"] {
  --shell-gutter: var(--space-4);
}

@layer terp.reset {
/* Document reset: the app shell owns the full canvas. Without this the
   browser's default 8px body margin leaves the document's own (white)
   canvas visible as a ring around the shell — most obvious in Studio's
   preview iframe and in dark mode. The body carries the same canvas token
   as the shell so overscroll never flashes white. */
html, body {
  margin: 0;
}
body {
  background: var(--color-bg-canvas);
}
/* Border-box baseline: react-core sizes components as padding-inclusive
   (e.g. LoginView's 100vh page with padding, inputs at width:100% with
   padding) and app modules cannot ship a stylesheet of their own, so the
   framework owns this. Under the browser default (content-box) a
   min-height:100vh + padding screen overflows the viewport by exactly its
   padding — phantom scrollbars on pages that fit. */
*,
*::before,
*::after {
  box-sizing: border-box;
}

/* Themed scrollbars: the OS default chrome (thick, grey, light-only) ignores
   the app theme and looks foreign against a token-styled surface — most
   obvious on the horizontal overflow of a DataView table. These rules give
   every scroll container a thin, token-coloured bar that tracks light/dark.
   Firefox uses the inheritable scrollbar-* properties (set once on the root);
   WebKit/Blink use the ::-webkit-scrollbar pseudo-elements (not inherited, so
   they match every scrollable element globally). Paired with the color-scheme
   declaration on the token roots so any native chrome we do not restyle here
   (notably the native <select> option popup) also follows the theme. */
/* And the gutter is reserved whether or not the page is currently long enough to need
   it. Without this, every navigation between a page that fits and a page that does not
   changes the width of the content box by the scrollbar's width, so the whole layout —
   the header, the table, the centred login card — jumps sideways on the way in and back
   on the way out. The document is the scroll container here (the sidebar is sticky in
   normal flow rather than a scroller of its own), so the root is the right and only
   place for it.

   stable, not "stable both-edges": the gutter belongs where the scrollbar goes. The
   cost is that a page which never scrolls is off true viewport centre by the gutter,
   most visibly on the sign-in screen, and that is the trade every app that reserves the
   gutter takes. It is layered, so an app that would rather have the jump can turn it off
   from an unlayered stylesheet of its own: a rule on html is not a token, so that sheet is
   one imported under the no-style-imports marker (ADR 0225), not theme.css.

   This one moves pixels, which is why it is a deliberate line here rather than something
   to slip in beside a refactor: it narrows the content box of every scroll-free page. */
html {
  scrollbar-width: thin;
  scrollbar-color: var(--color-neutral-300) transparent;
  scrollbar-gutter: stable;
}
::-webkit-scrollbar {
  width: 10px;
  height: 10px;
}
::-webkit-scrollbar-track {
  background: transparent;
}
::-webkit-scrollbar-thumb {
  background-color: var(--color-neutral-300);
  border: 2px solid transparent;
  background-clip: padding-box;
  border-radius: var(--radius-full);
}
::-webkit-scrollbar-thumb:hover {
  background-color: var(--color-neutral-400);
}
::-webkit-scrollbar-corner {
  background: transparent;
}
}

@layer terp.base {
/* Buttons ------------------------------------------------------------------ */
[data-terp="button"] {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: var(--space-2);
  width: fit-content;
  max-width: 100%;
  min-height: var(--density-control-min-height);
  padding: 0 var(--space-4);
  border: var(--border-width-thin) solid transparent;
  border-radius: var(--radius-button);
  box-sizing: border-box;
  cursor: pointer;
  white-space: normal;
  text-align: center;
  font-family: var(--font-family-sans);
  font-size: var(--font-size-sm);
  font-weight: clamp(500, var(--button-label-weight), 900);
  line-height: 1.2;
  transition:
    background-color var(--motion-duration-fast) var(--motion-easing-standard),
    color var(--motion-duration-fast) var(--motion-easing-standard),
    border-color var(--motion-duration-fast) var(--motion-easing-standard),
    box-shadow var(--motion-duration-fast) var(--motion-easing-standard),
    transform var(--motion-duration-instant) var(--motion-easing-standard);
}
[data-terp="button"][data-variant="primary"] {
  background: var(--color-brand-primary);
  color: var(--color-brand-primary-contrast);
}
[data-terp="button"][data-variant="secondary"] {
  background: var(--color-bg-surface);
  color: var(--color-fg-default);
  border-color: var(--color-border-subtle);
}
/* The danger as a filled surface, on tokens of its own (ADR 0170 §6, the split ADR 0093 §5
   made for the accent): the danger INK is light in a dark palette so it reads on the app's own
   ground, and a fill in that ink is a pale button that outshouts the primary one. */
[data-terp="button"][data-variant="danger"] {
  background: var(--color-status-danger-fill);
  color: var(--color-status-danger-fill-contrast);
}
[data-terp="button"][data-variant="ghost"] {
  background: transparent;
  color: var(--color-neutral-700);
}
/* Size. Two rules, not three: the standard control's geometry is the base rule above, so
   md is the absence of an attribute — the same shape density takes, where "comfortable" is
   the token sheet's own :root value and the attribute for it matches no rule.

   The heights are a calc() off the density token rather than a second family of tokens,
   and that is what makes size and density compose without either knowing about the other:
   a small button in a compact subtree resolves 2rem - 0.5rem, because the compact
   re-scoping has already moved the token this reads. A --control-height-sm of its own
   would have needed a compact counterpart, a re-scoping line, and a rule to keep the two
   in step, to express something the space scale already says. */
/* An app can change its primary face while an individual secondary
   action can explicitly choose the same treatment. */
[data-terp="button"]:is([data-variant="outline"], [data-button-face="outline"]) {
  color: var(--color-fg-accent);
  background: var(--color-bg-surface);
  border: var(--border-width-base) solid currentColor;
}
[data-terp="button"]:is([data-variant="tonal"], [data-button-face="tonal"]) {
  color: var(--color-fg-accent);
  background: var(--color-brand-primary-soft);
  border-color: currentColor;
}
[data-terp="button"]:is([data-variant="raised"], [data-button-face="raised"]) {
  background: var(--color-brand-primary);
  color: var(--color-brand-primary-contrast);
  box-shadow: var(--shadow-button);
  border-block-end: var(--border-width-thick) solid var(--color-brand-primary-hover);
}
[data-terp="button"][data-size="sm"] {
  min-height: calc(var(--density-control-min-height) - var(--space-2));
  padding: 0 var(--space-3);
  font-size: var(--font-size-xs);
}
[data-terp="button"][data-size="lg"] {
  min-height: calc(var(--density-control-min-height) + var(--space-2));
  padding: 0 var(--space-6);
  font-size: var(--font-size-base);
}
/* Full width beats the base rule's width: fit-content on specificity — (0,2,0) against
   (0,1,0) in the same layer — so it needs neither a layer of its own nor an escalation.
   It exists as a prop because the only other way to reach it was the caller writing
   style={{ width: "100%" }}, which app modules may not do. */
[data-terp="button"][data-full-width="true"] {
  width: 100%;
}
[data-terp="button-icon"] {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  flex-shrink: 0;
}

/* Badges ------------------------------------------------------------------- */
/* The border matches the soft fill exactly, so it reads as one flat pill while
   still occupying a border box — which is what keeps a Badge the same height
   next to a bordered control.

   A label longer than its container wraps inside it. It did not: nowrap with no width cap let a
   phrase in a narrow column run out of it, cover the next one and widen a phone's page. The
   radius is what keeps one line a pill. 0.75rem is more than half a one-line badge's height,
   so the corners clamp to a full round, exactly as 9999px did, and less than half of two lines',
   so a wrapped badge is a rounded box rather than a lozenge.

   It wraps between words, and inside a word only once a word alone is wider than the
   container. break-word on an inline block, not anywhere on an inline flex: anywhere also
   shrinks the badge's narrowest width to one glyph, so an auto-layout table squeezed the
   badge column first and split "Cancelled" mid-word over three lines. A badge holds text
   only, so the inline block draws one line exactly as the inline flex did. */
[data-terp="badge"] {
  display: inline-block;
  max-inline-size: 100%;
  border: 1px solid;
  border-radius: var(--radius-lg);
  padding: 2px var(--space-2);
  font-size: var(--font-size-xs);
  font-weight: var(--font-weight-semibold);
  line-height: 1.4;
  overflow-wrap: break-word;
}
[data-terp="badge"][data-tone="neutral"] {
  color: var(--color-fg-muted);
  background: var(--color-neutral-100);
  border-color: var(--color-neutral-100);
}
[data-terp="badge"][data-tone="info"] {
  color: var(--color-status-info);
  background: var(--color-status-info-soft);
  border-color: var(--color-status-info-soft);
}
[data-terp="badge"][data-tone="success"] {
  color: var(--color-status-success);
  background: var(--color-status-success-soft);
  border-color: var(--color-status-success-soft);
}
[data-terp="badge"][data-tone="warning"] {
  color: var(--color-status-warning);
  background: var(--color-status-warning-soft);
  border-color: var(--color-status-warning-soft);
}
[data-terp="badge"][data-tone="danger"] {
  color: var(--color-status-danger);
  background: var(--color-status-danger-soft);
  border-color: var(--color-status-danger-soft);
}

/* Alerts ------------------------------------------------------------------- */
/* The tone sets the root's color, which the border picks up as currentColor
   and the icon inherits — so a tone is one declaration pair rather than three
   places to keep in step. The body restates the reading colour, because the
   copy must stay neutral-900 while the frame and glyph carry the tone. */
/* Disclosure. The toggle is a text button that happens to carry a chevron, so it
   inherits the reading colour rather than the accent -- a row of accent-coloured
   "Technical details" links reads as navigation, and this navigates nowhere. The
   chevron rotates by swapping the glyph rather than by transform, which keeps the
   two states legible with animation disabled.

   The panel is indented to the width of the chevron plus its gap, so the revealed
   content lines up with the label above it instead of with the glyph. */
[data-terp="disclosure"] {
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
}
[data-terp="disclosure-toggle"] {
  display: inline-flex;
  align-items: center;
  gap: var(--space-2);
  align-self: flex-start;
  padding: var(--space-1) var(--space-2);
  margin-inline-start: calc(var(--space-2) * -1);
  border: none;
  border-radius: var(--radius-sm);
  background: none;
  color: var(--color-neutral-700);
  font: inherit;
  font-weight: 500;
  cursor: pointer;
}
[data-terp="disclosure-panel"] {
  padding-inline-start: calc(var(--space-4) + var(--space-2));
}
[data-terp="alert"] {
  display: grid;
  grid-template-columns: auto 1fr;
  gap: var(--space-3);
  padding: var(--space-3) var(--space-4);
  border: 1px solid;
  border-radius: var(--radius-md);
}
/* The neutral tone's wash is --color-neutral-100, the value Badge and a neutral-toned
   row already spell for the same tone. It was --color-neutral-50, which is the canvas: on
   a card with no fill the alert kept its border and lost its wash entirely. */
[data-terp="alert"][data-tone="neutral"] {
  color: var(--color-fg-muted);
  background: var(--color-neutral-100);
}
[data-terp="alert"][data-tone="info"] {
  color: var(--color-status-info);
  background: var(--color-status-info-soft);
}
[data-terp="alert"][data-tone="success"] {
  color: var(--color-status-success);
  background: var(--color-status-success-soft);
}
[data-terp="alert"][data-tone="warning"] {
  color: var(--color-status-warning);
  background: var(--color-status-warning-soft);
}
[data-terp="alert"][data-tone="danger"] {
  color: var(--color-status-danger);
  background: var(--color-status-danger-soft);
}
[data-terp="alert-icon"] {
  display: inline-flex;
  align-items: flex-start;
  padding-top: 2px;
}
[data-terp="alert-body"] {
  display: grid;
  gap: var(--space-1);
  min-width: 0;
  color: var(--color-neutral-900);
}
[data-terp="alert-title"] {
  font-weight: var(--font-weight-semibold);
}
/* What to do about it, under what happened, inside the alert's own tint: a wrapping row of
   buttons, so two actions sit side by side on a desk and stack on a phone without leaving the
   alert they answer. */
[data-terp="alert-actions"] {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-2);
  margin-block-start: var(--space-2);
}

/* Text controls ------------------------------------------------------------ */
/* Input, Select and Textarea deliberately share one marker, because the focus
   ring, the hover border and the disabled treatment are the same control
   affordance in all three. Only their geometry differs, so the element type
   carries that — no second attribute for a distinction the tag name already
   makes. */
[data-terp="input"] {
  border: var(--border-width-thin) solid var(--color-border-strong);
  border-block-end-width: clamp(1px, var(--field-baseline-width), 4px);
  border-radius: var(--radius-field);
  color: var(--color-fg-default);
  background: var(--color-bg-surface);
  box-sizing: border-box;
  font-family: var(--font-family-sans);
  font-size: var(--font-size-sm);
  font-weight: var(--font-weight-normal);
  line-height: 1.25;
  transition:
    border-color var(--motion-duration-fast) var(--motion-easing-standard),
    box-shadow var(--motion-duration-fast) var(--motion-easing-standard);
}
input[data-terp="input"] {
  min-height: var(--density-control-min-height);
  padding: 0 var(--space-3);
  line-height: 1.2;
}
/* Keep the native dropdown indicator for the active writing direction and system
   colours. The shared input rule supplies its surface, ink, border and corner. */
select[data-terp="input"] {
  max-width: 100%;
  min-width: 0;
  min-height: var(--density-control-min-height);
  padding-block: 0;
  padding-inline: var(--space-3) var(--space-2);
  line-height: 1.2;
  appearance: auto;
}
/* A multi-line field wears the field corner up to the container's, and no rounder: a
   pill (--radius-field: var(--radius-full)) suits a one-line field, but on a
   box of several lines it draws a stadium whose curved ends cut into the text. By default
   the control corner is the smaller of the two, so the cap changes nothing until a style
   rounds its controls past its containers. */
textarea[data-terp="input"] {
  padding: var(--space-2) var(--space-3);
  line-height: 1.4;
  border-radius: min(var(--radius-field), var(--radius-container));
}
/* A select that is a list box (multiple, or a size above one) is a box of several rows like the
   textarea, so it is capped the same way; it opens no dropdown, so it draws no chevron and
   reserves no room for one. */
select[data-terp="input"][multiple],
select[data-terp="input"][size]:not([size="0"]):not([size="1"]) {
  padding: var(--space-1);
  border-radius: min(var(--radius-field), var(--radius-container));
}

/* Plain messages and queued drafts preserve indentation in a narrow sidebar. */
[data-terp="conversation-text"] {
  white-space: pre-wrap;
  overflow-wrap: anywhere;
}

/* Stack -------------------------------------------------------------------- */
/* direction, gap and wrap are closed sets, so they are attributes with a rule
   each. align and justify are not: they take any alignment keyword CSS
   accepts, and minting a rule per keyword would be inventing a vocabulary the
   platform already has. Those two stay inline — the boundary ADR 0094 draws
   between styling policy and a value the caller measures. */
[data-terp="stack"] {
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
  margin: 0;
  /* The list reset both of these primitives document a use for and neither had. as="ul" is
     offered by Stack and Grid alike, and a <ul> arrives with a 40px inline padding and a
     marker per child from the UA sheet — so the documented use rendered bulleted and indented.
     hubpage-grid and resource-list-items already carry exactly this, because both are always
     lists; these two are lists only when asked, which is why it was missed. A no-op on a div,
     and the data-padding rules outweigh it at (0,2,0) when an inset is asked for. */
  padding: 0;
  list-style: none;
}
[data-terp="stack"][data-direction="row"] { flex-direction: row; }
[data-terp="stack"][data-gap="0"] { gap: var(--space-0); }
[data-terp="stack"][data-gap="1"] { gap: var(--space-1); }
[data-terp="stack"][data-gap="2"] { gap: var(--space-2); }
[data-terp="stack"][data-gap="3"] { gap: var(--space-3); }
[data-terp="stack"][data-gap="4"] { gap: var(--space-4); }
[data-terp="stack"][data-gap="6"] { gap: var(--space-6); }
[data-terp="stack"][data-gap="8"] { gap: var(--space-8); }
[data-terp="stack"][data-wrap="true"] { flex-wrap: wrap; }
/* Padding, the dimension Stack did not have — which is why a padded region was reachable
   only through a Card, whose border and background came along whether or not they were
   wanted. A step on the same token scale as gap, so there are no arbitrary insets. */
[data-terp="stack"][data-padding="0"] { padding: var(--space-0); }
[data-terp="stack"][data-padding="1"] { padding: var(--space-1); }
[data-terp="stack"][data-padding="2"] { padding: var(--space-2); }
[data-terp="stack"][data-padding="3"] { padding: var(--space-3); }
[data-terp="stack"][data-padding="4"] { padding: var(--space-4); }
[data-terp="stack"][data-padding="6"] { padding: var(--space-6); }
[data-terp="stack"][data-padding="8"] { padding: var(--space-8); }
/* The wide half of a responsive Stack. This block must stay AFTER the rules above and not
   merely above the Grid family: a stack with direction {narrow: "row", wide: "column"}
   carries both data-direction="row" and data-direction-wide="column", and the two selectors
   weigh the same (0,2,0), so nothing but source order decides which wins above the cutover.
   Same for every gap pair. styles.test.ts pins the order, because getting it backwards
   renders the narrow value at every width and looks like the prop not working.

   The query is INTERPOLATED from ./breakpoints, and that is deliberate rather than a slip:
   it is the complement of the exact string AppShell and DataView hand to matchMedia, so the
   two halves of the cutover partition the viewport by construction. Written out here they
   would be two literals that agree until someone edits one.

   There are FOUR \${…} in this sheet now: this one, the page band's ROOMY block, and the
   two halves of the band's own cutover (its WIDE two-row form and its NARROW single
   column). Every one of them comes from ./breakpoints and none spells a number, which is
   the property worth grepping for: a further interpolation is fine if it names a constant
   from that module, and a literal pixel width in a media query here is not. */
@media ${WIDE_VIEWPORT_QUERY} {
  [data-terp="stack"][data-direction-wide="column"] { flex-direction: column; }
  [data-terp="stack"][data-direction-wide="row"] { flex-direction: row; }
  [data-terp="stack"][data-gap-wide="0"] { gap: var(--space-0); }
  [data-terp="stack"][data-gap-wide="1"] { gap: var(--space-1); }
  [data-terp="stack"][data-gap-wide="2"] { gap: var(--space-2); }
  [data-terp="stack"][data-gap-wide="3"] { gap: var(--space-3); }
  [data-terp="stack"][data-gap-wide="4"] { gap: var(--space-4); }
  [data-terp="stack"][data-gap-wide="6"] { gap: var(--space-6); }
  [data-terp="stack"][data-gap-wide="8"] { gap: var(--space-8); }
  /* The split's two columns, at the one cutover the chrome around it already uses.
     Three list tracks, three rules, no length ever handed in as a style — the listWidth
     prop is a step for the reason Grid's minColumn is (ADR 0097 §4). The detail track is
     minmax(0, 1fr) so it takes the remainder and still lets a wide table scroll inside
     itself rather than widening the row. */
  [data-terp="splitpage-panes"][data-list-width="sm"] {
    grid-template-columns: minmax(0, 18rem) minmax(0, 1fr);
  }
  [data-terp="splitpage-panes"][data-list-width="md"] {
    grid-template-columns: minmax(0, 24rem) minmax(0, 1fr);
  }
  [data-terp="splitpage-panes"][data-list-width="lg"] {
    grid-template-columns: minmax(0, 32rem) minmax(0, 1fr);
  }
  /* DetailList's multi-column half. Mobile-first, like SplitPage's panes above: the narrow
     shape is one column with the term as a block above its value, which is the BASE rule and
     therefore needs no query at all — this block is only the widths at which a shared label
     column, or two pairs per row, fit.

     They ran at every width before, and 430px is where that showed: four tracks in ~370px, and
     detail-list-value's overflow-wrap: anywhere then broke words mid-token rather than letting
     a value have its own line. The anywhere is right — it is what stops an unbreakable digest
     overflowing its column — so the fix is to stop asking a phone to hold four tracks.

     Why a viewport query and not a container query, which would be the more nearly right
     instrument: container queries appear nowhere in this sheet, so introducing one for a single
     component is a mechanism change that wants its own record rather than a line in a defect
     fix, and the cutover the framework already has covers the width the failure was measured
     at. It is also why DetailList reflows itself while Grid deliberately refuses to for a fixed
     column count — Grid publishes columns="auto" as its responsive answer, and DetailList's
     closed one-or-two has no such escape, so the reflow has to be the component's own.

     PLACEMENT: the detail-list base rules are declared ~100 lines BELOW this block, so source
     order cannot settle these. Specificity does, and deliberately: every selector here carries
     the marker plus at least one attribute (0,2,0) against the base rule's (0,1,0). That is
     exactly how splitpage-panes above already wins over its own base rule further down, and
     styles.test.ts pins the property, because a reader cannot see it from the rule. The one
     thing this block must NOT declare is row-gap: that belongs to the gap prop, whose roll-call
     weighs the same (0,2,0) and is therefore declared later on purpose. */
  [data-terp="detail-list"][data-columns="2"] {
    grid-template-columns: repeat(2, minmax(0, 1fr));
    column-gap: var(--space-4);
  }
  /* minmax(0, max-content) rather than a bare auto for the label track. An auto track floors
     at min-content, which makes it the one track in this component that was never floored at
     zero — so a label with nothing to break on widened the column and pushed the list past its
     container, the same failure the value track's minmax(0, 1fr) was written to stop. Capping at
     max-content also stops the label column claiming width no label is using: measured in a
     565px card, two independently-sized auto label tracks left a value track of ~400px holding
     ~60px of text. */
  [data-terp="detail-list"][data-layout="aligned"] {
    grid-template-columns: minmax(0, max-content) minmax(0, 1fr);
    column-gap: var(--space-3);
    /* The pair's alignment, and it belongs to the shared column rather than to the grid. A
       dt and a dd are separate grid items here -- that is what display: contents below does
       -- so under the default stretch each box starts at the row's top and each text sits at
       the top of its own line box. The two line boxes are not the same height, because the
       term is a type step smaller than the value, so the label rides ABOVE the value it
       labels: measured at 4px on every row of a two-column card, which is precisely the
       misalignment a shared label column exists to remove.

       baseline rather than center, and the difference shows on the second line rather than
       the first: a value that wraps would pull a centred label to the middle of a block it
       is not describing, while a baseline holds the label on the line the value STARTS on.
       That is also why it is align-items on the container rather than align-self on the dt --
       a grid baseline group spans the row, so at two pairs per row all four items share one
       line, which one item aligning itself cannot produce. */
    align-items: baseline;
  }
  [data-terp="detail-list"][data-layout="aligned"][data-columns="2"] {
    grid-template-columns: repeat(2, minmax(0, max-content) minmax(0, 1fr));
  }
  /* display: contents is what makes the dt and dd grid items of the dl itself, so labels align
     ACROSS rows without a DOM change — and it belongs in here rather than in the base rules
     because it is the mechanism of the shared column, which exists only above the cutover.
     Narrow, the row wrapper stays a block and each pair reads as two lines.

     EVERY ROW BUT THE FULL ONE, and the exclusion is the whole of how full works rather than
     a special case bolted onto it. A box that generates no box has no grid area, so the
     grid-column the full row asks for is DROPPED and its span silently does not happen. Said
     as :not() here, the full row is simply never a contents box — in this rule, in the auto
     rule below, and in any third one someone adds — instead of being un-contents-ed again
     afterwards by a rule that has to out-specify each of them in turn. The first version did
     it that way and the auto list was the case it lost: same weight, declared earlier, so
     full did nothing there at any width. */
  [data-terp="detail-list"][data-layout="aligned"]
    [data-terp="detail-list-row"]:not([data-full="true"]) {
    display: contents;
  }
  /* The shared measure across several lists (ADR 0113). The GROUP owns the track list -- see
     its base rule below -- and each aligned list inside becomes a subgrid of it, so every
     label in every list is measured against one track instead of each list measuring its own.
     Four lists on a card had four different gutters before this, none of them wrong by that
     list's own rules, which is why it read as sloppy rather than broken.

     Keyed on :not([data-columns]) rather than on the marker alone, and that exclusion is the
     honest half: a two-pair list needs FOUR tracks and the group publishes two, so folding it
     in would reflow its pairs to one per row -- a layout change wearing an alignment fix's
     clothes. It keeps its own tracks and its own measure, which is what it renders today.

     Inside the wide block because that is where the shared column exists at all: below the
     cutover every list is one column with the label above its value, so there is nothing to
     share and the group is a plain stack of lists.

     No feature query, and that is a property of subgrid rather than an omission: where it is
     unsupported the declaration is dropped and each list keeps its own tracks, which is
     exactly today's output. Baseline-wide since Chrome 117, Safari 16, Firefox 71. */
  [data-terp="detail-list-group"]
    > [data-terp="detail-list"][data-layout="aligned"]:not([data-columns]) {
    grid-template-columns: subgrid;
  }
  /* FieldRow's wide half: the two shared lines, and the columns that hold them.
     align-items: start so a field shorter than its neighbour does not stretch, and
     justify-content: start so the row is as wide as its fields rather than as wide as the
     page.

     TWO lines, label and body, where there were three -- label, control, messages. The
     messages now live in the field's body under its control (see Field), and that retired
     the third line's one cost: a line nobody on the row had anything for was still a line,
     with a gutter on either side of it. */
  [data-terp="field-row"] {
    grid-auto-flow: column;
    grid-auto-columns: minmax(0, auto);
    grid-template-rows: auto auto;
    align-items: start;
    justify-content: start;
  }
  /* Each field spans both lines and subgrids them, which is what puts every label on one
     line and every control on the next whatever any one field has to say. */
  [data-terp="field-row"] > [data-terp="field"] {
    display: grid;
    grid-template-rows: subgrid;
    grid-row: 1 / -1;
  }
  /* The label element generates no box, so the label TEXT and the body become items of the
     field and can land on separate shared lines. It stays a <label> wrapping its control in
     the DOM, which is what names the control -- display: contents changes the box tree, and
     the accessible name is computed from the DOM. Field additionally points aria-labelledby
     at the text, so the name is exact either way. */
  [data-terp="field-row"] > [data-terp="field"] > [data-terp="field-label"] {
    display: contents;
  }
  /* Anything that is not a field -- a remove button, an add button -- lands on the control
     line rather than at the top of the row, which is where a box with no label of its own
     would otherwise sit. */
  [data-terp="field-row"] > :not([data-terp="field"]) {
    grid-row: 2;
  }
}

/* Grids -------------------------------------------------------------------- */
/* The two-dimensional primitive. The base rule is the DEFAULT shape — auto-fit at the
   sm track floor, stretched cells — so the three defaults match no attribute, exactly
   as density's "comfortable" and Button's md do.

   min(16rem, 100%) rather than a bare 16rem, and the min() is load-bearing rather than
   defensive: a bare floor wider than the container makes the single track overflow it,
   so a grid in a narrow panel would scroll sideways instead of going one-column. Same
   mechanism the hub grid uses, and the same 16rem, so the two agree by construction
   rather than by coincidence.

   The four floors are rem literals rather than tokens on purpose. They are a design
   scale with exactly one consumer today, and vocabulary published before something
   reads it gets retired here — the four density cell tokens were deleted for precisely
   that and came back with their readers. They become tokens the day an app asks to move
   them, which is also when a compact counterpart would have to be decided. */
[data-terp="grid"] {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(min(16rem, 100%), 1fr));
  gap: var(--space-4);
  align-items: stretch;
  min-width: 0;
  margin: 0;
  /* See the note on stack above: the same reset, for the same documented as="ul". */
  padding: 0;
  list-style: none;
}
[data-terp="grid"][data-min-column="xs"] {
  grid-template-columns: repeat(auto-fit, minmax(min(10rem, 100%), 1fr));
}
[data-terp="grid"][data-min-column="md"] {
  grid-template-columns: repeat(auto-fit, minmax(min(20rem, 100%), 1fr));
}
[data-terp="grid"][data-min-column="lg"] {
  grid-template-columns: repeat(auto-fit, minmax(min(26rem, 100%), 1fr));
}
/* A fixed count. minmax(0, 1fr) rather than a bare 1fr, because 1fr floors at the
   track's min-content size — so one long unbroken word in a cell widens its column and
   the grid overflows its container, which is the failure a two-column form of long field
   labels walks straight into. */
[data-terp="grid"][data-columns="1"] { grid-template-columns: minmax(0, 1fr); }
[data-terp="grid"][data-columns="2"] { grid-template-columns: repeat(2, minmax(0, 1fr)); }
[data-terp="grid"][data-columns="3"] { grid-template-columns: repeat(3, minmax(0, 1fr)); }
[data-terp="grid"][data-columns="4"] { grid-template-columns: repeat(4, minmax(0, 1fr)); }
/* The named track templates (ADR 0169 §2): proportions read left to right, each track
   minmax(0, n fr) for the reason the fixed counts above give. A closed set on the parent rather
   than a span on a child, so a row cannot go ragged whatever renders in it.

   Each one gives up its tracks at the one cutover, which is the property a fixed count lacks
   and the reason a template exists beside it: columns={4} keeps four tracks on a phone and
   clips, a template does not. Every template becomes one track there, except the four-track set,
   which becomes two — four small blocks as a square rather than a column four screens long.
   The collapse is a viewport query, unlike "auto"'s container reflow, because a template is the
   layout of a page section and the page changes shape at the cutover with the shell around it. */
[data-terp="grid"][data-template="1:1"] { grid-template-columns: repeat(2, minmax(0, 1fr)); }
[data-terp="grid"][data-template="1:1:1"] { grid-template-columns: repeat(3, minmax(0, 1fr)); }
[data-terp="grid"][data-template="1:1:1:1"] { grid-template-columns: repeat(4, minmax(0, 1fr)); }
[data-terp="grid"][data-template="2:1"] { grid-template-columns: minmax(0, 2fr) minmax(0, 1fr); }
[data-terp="grid"][data-template="1:2"] { grid-template-columns: minmax(0, 1fr) minmax(0, 2fr); }
[data-terp="grid"][data-template="3:1"] { grid-template-columns: minmax(0, 3fr) minmax(0, 1fr); }
@media ${NARROW_VIEWPORT} {
  [data-terp="grid"][data-template] { grid-template-columns: minmax(0, 1fr); }
  [data-terp="grid"][data-template="1:1:1:1"] { grid-template-columns: repeat(2, minmax(0, 1fr)); }
}
[data-terp="grid"][data-gap="0"] { gap: var(--space-0); }
[data-terp="grid"][data-gap="1"] { gap: var(--space-1); }
[data-terp="grid"][data-gap="2"] { gap: var(--space-2); }
[data-terp="grid"][data-gap="3"] { gap: var(--space-3); }
[data-terp="grid"][data-gap="4"] { gap: var(--space-4); }
[data-terp="grid"][data-gap="6"] { gap: var(--space-6); }
[data-terp="grid"][data-gap="8"] { gap: var(--space-8); }
[data-terp="grid"][data-align="start"] { align-items: start; }
[data-terp="grid"][data-align="center"] { align-items: center; }
[data-terp="grid"][data-align="end"] { align-items: end; }
[data-terp="grid"][data-padding="0"] { padding: var(--space-0); }
[data-terp="grid"][data-padding="1"] { padding: var(--space-1); }
[data-terp="grid"][data-padding="2"] { padding: var(--space-2); }
[data-terp="grid"][data-padding="3"] { padding: var(--space-3); }
[data-terp="grid"][data-padding="4"] { padding: var(--space-4); }
[data-terp="grid"][data-padding="6"] { padding: var(--space-6); }
[data-terp="grid"][data-padding="8"] { padding: var(--space-8); }
/* A grid of fields lines its fields up by itself: every label on one line and every control
   on the next, in each row of the grid, however long any label runs or whatever any field
   says under its control. Before this, a grid of fields aligned their TOPS (or, with
   align="end", their bottoms), so one label that wrapped to two lines pushed its control below
   its neighbours', and one hint lifted a control above them. FieldRow had the fix, and only
   for the fields placed in it on purpose; the ordinary composition -- a form's fields in a
   Grid -- never got it.

   Each field spans two of the grid's rows and subgrids them, label and body, the shape
   FieldRow uses. Two rows rather than three because the body holds the control AND its
   messages, so no row is ever empty: a row of fields with no hint has no zero-height messages
   line carrying the grid's gap twice.

   The grid's row gap is the caller's spacing BETWEEN rows of fields, and that is what it
   stays. Inside a field the label sits var(--space-1) above its control as it does anywhere
   else: the subgrid declares that gap, and a subgrid's own gap is honoured by moving its edge
   items into the parent's gutter, so the label and the control meet at 4px while the grid's
   tracks keep the caller's spacing.

   Only a grid whose children are ALL fields. A grid mixing fields with other things -- a card,
   a button -- keeps its ordinary cells, because a one-row item placed among two-row fields
   would take a field's label line and push the auto-placement out of step for every row after
   it. A row of fields with an action beside them is FieldRow's job, which puts the action on
   the control line. */
[data-terp="grid"]:not(:has(> :not([data-terp="field"]))) > [data-terp="field"] {
  display: grid;
  grid-row: span 2;
  grid-template-rows: subgrid;
  row-gap: var(--space-1);
}
[data-terp="grid"]:not(:has(> :not([data-terp="field"])))
  > [data-terp="field"]
  > [data-terp="field-label"] {
  display: contents;
}
/* The label at the FOOT of its line, directly above its control, in a grid of fields and in a
   field row alike. The line is as tall as the longest label in the row, so a one-line label
   beside a two-line one has a line of space to stand in, and at the top of it the short label
   floated a line away from the control it names. Its spare space goes above it instead. */
[data-terp="grid"]:not(:has(> :not([data-terp="field"])))
  > [data-terp="field"]
  > [data-terp="field-label"]
  > [data-terp="field-label-text"],
[data-terp="field-row"] > [data-terp="field"] > [data-terp="field-label"] > [data-terp="field-label-text"] {
  align-self: end;
}

/* Detail lists ------------------------------------------------------------- */
/* The term and value are inline boxes inside a block row, which is what makes
   "Label: value" read as one line and wrap as one paragraph. */
[data-terp="detail-list"] {
  margin: 0;
  display: grid;
  gap: var(--space-1);
  grid-template-columns: minmax(0, 1fr);
}
[data-terp="detail-list-row"] {
  min-width: 0;
}
/* One pair across every track, for the value that cannot live in a column: a paragraph, a
   payload, a code block. Declared at every width, which costs nothing where there is one track
   to span and is the point where there are four -- and it is what stopped a wide value from
   needing a SECOND list, whose independently measured label column put its values on a
   different vertical line from the first list's.

   1 / -1 rather than a span count, so it does not have to know whether the list is one pair
   wide, two, or an auto-fit count nobody wrote down. It is a grid item in every layout,
   because the two rules that make a row a display: contents box both exclude it by
   selector — a contents box has no grid area and would drop this declaration silently. */
[data-terp="detail-list-row"][data-full="true"] {
  grid-column: 1 / -1;
}
[data-terp="detail-list-term"] {
  display: inline;
  font-weight: var(--font-weight-medium);
}
/* The colon belongs to the inline layout alone, so it is a rule rather than a text node —
   aligned and stacked must not have one, and no rule can withdraw a text node. Decorative
   either way: the dt/dd pairing is what carries the relationship to assistive tech. */
[data-terp="detail-list"]:not([data-layout]) [data-terp="detail-list-term"]::after {
  content: ": ";
  white-space: pre;
}
[data-terp="detail-list-value"] {
  display: inline;
  margin: 0;
  min-width: 0;
  /* Flooring the track at 0 is not enough on its own, and the specimen is what showed it: a
     64-character digest has nothing to break at, so it overflows the column whatever the
     column's floor. This is the declaration that makes it wrap. Same answer profile-email
     already uses for a long address — where it is noted as unobservable, because that
     screen's session is a fixed short one; detail-list-long-value is the first picture of
     the mechanism anywhere in the suite. */
  overflow-wrap: anywhere;
}
/* The tracks for two pairs per row, and for aligned, live in the wide-viewport block above
   rather than here: one column is the narrow shape and therefore the base. What stays here is
   everything that holds at every width.

   Both non-inline layouts open their rows to --space-3. At the base --space-1 the distance
   WITHIN a pair and the distance BETWEEN pairs were the same 4px, so a card of five labelled
   values had nothing grouping it — five pairs read as ten equally-spaced lines. inline keeps
   --space-1, because there a pair IS one line of a paragraph and 4px is the leading between
   lines of one block; opening it would space out a run of sentences.

   row-gap rather than gap, and the distinction is load-bearing: the column gap in aligned is
   the label-to-value distance, and at two pairs per row it is the space between pair groups —
   both owned by the rules in the wide block. A shorthand here would silently reset them. */
[data-terp="detail-list"][data-layout="aligned"],
[data-terp="detail-list"][data-layout="stacked"] {
  row-gap: var(--space-3);
}
/* columns="auto", and its tracks live HERE rather than in the wide-viewport block above --
   which is the whole of what it is for. The closed counts need a cutover because a number
   cannot fit a phone; an auto-fit floor needs none, so this list follows its CONTAINER instead
   of the window. That is the difference that matters for a list inside a card inside a split
   pane, where the window says nothing about the width the list actually got.

   Two published floors, and they are the behaviour rather than a detail: a pair is at least
   9rem of label and 13rem of value. Measured across seven container widths -- three pairs at
   1200px, two at 900px, one from 700px down.

   The percentage cap is the part that is not obvious, and it is a real failure rather than
   defensive. Grid's floor is min(16rem, 100%) because ONE track wider than its container
   overflows it; a PAIR has two floors and 100% each lets their sum reach 200%, so a detail
   list in a narrow panel scrolled sideways -- measured overflowing at 120px with both floors
   capped at 100%. 30% and 60% leave the gap its share, so one pair always fits: no sideways
   scroll at 240px.

   A zero floor is not an option here even though every other track in this component takes
   one. minmax(0, max-content) inside an auto-fit repeat makes the repetition count unbounded:
   measured, Chromium generated 35 pair repetitions and collapsed 31 of them to 0px, putting
   every pair on one row. Floors are what make auto-fit mean anything.

   16rem for the layouts with no label column, which is Grid's own floor -- so a stacked auto
   list and a Grid of cards break at the same width by construction rather than by coincidence,
   the same argument the hub grid's floor already makes. */
[data-terp="detail-list"][data-columns="auto"] {
  grid-template-columns: repeat(auto-fit, minmax(min(16rem, 100%), 1fr));
  column-gap: var(--space-4);
}
[data-terp="detail-list"][data-layout="aligned"][data-columns="auto"] {
  grid-template-columns: repeat(
    auto-fit,
    minmax(min(9rem, 30%), max-content) minmax(min(13rem, 60%), 1fr)
  );
  column-gap: var(--space-3);
  /* The baseline the wide block's aligned rule takes, declared again HERE and therefore at
     every width. An auto list keeps its shared column below the cutover -- the contents rule
     two blocks down says so -- so it is the one aligned list whose pairs are grid items in a
     phone's width, and it would be the one place the label went back to riding above its
     value. */
  align-items: baseline;
}
/* The shared column for an auto list, at EVERY width, which the aligned rule in the wide block
   only gives above the cutover. Without it an auto list below the cutover would place each pair
   BLOCK into one auto track, so the label would sit above its value in a list that had asked to
   be measured -- the reflow this prop exists to replace, arriving through the back door. */
[data-terp="detail-list"][data-layout="aligned"][data-columns="auto"]
  [data-terp="detail-list-row"]:not([data-full="true"]) {
  display: contents;
}
/* The ruled grid (ADR 0169 §5): a record's facts as a sheet. Each pair is a cell -- its label
   above its value -- padded half a gap all round, as many to a row as fit, and the list reaches
   out by that half on both sides so the labels start on the line the content around them does.
   StatGroup's construction, with a second rule: each cell draws a 1px shadow outside its start
   edge and one outside its top edge, and the list's overflow clips the ones that fall outside it
   -- so a cell that starts a row has no rule before it and the first row none above it, however
   many render. The tracks meet with no gap, so the rules are continuous; the clip sits half a gap
   outside the text, so a focus ring inside a cell keeps its sides.

   12.5rem is 11rem of fact and the 1.5rem of its padding. A gap from the gap prop opens space
   between ruled rows on top of this (its rules are declared later and win on source order). */
[data-terp="detail-list"][data-layout="grid"] {
  gap: 0;
  margin-inline: calc(-1 * var(--space-3));
  overflow: hidden;
}
[data-terp="detail-list"][data-layout="grid"][data-columns="auto"] {
  grid-template-columns: repeat(auto-fit, minmax(min(12.5rem, 100%), 1fr));
  column-gap: 0;
}
[data-terp="detail-list"][data-layout="grid"] > [data-terp="detail-list-row"] {
  display: flex;
  flex-direction: column;
  gap: var(--space-1);
  padding: var(--space-3);
  box-shadow:
    calc(-1 * var(--border-width-thin)) 0 0 0 var(--color-border-subtle),
    0 calc(-1 * var(--border-width-thin)) 0 0 var(--color-border-subtle);
}
[data-terp="detail-list"][data-layout="aligned"] [data-terp="detail-list-term"],
[data-terp="detail-list"][data-layout="aligned"] [data-terp="detail-list-value"],
[data-terp="detail-list"][data-layout="stacked"] [data-terp="detail-list-term"],
[data-terp="detail-list"][data-layout="stacked"] [data-terp="detail-list-value"],
[data-terp="detail-list"][data-layout="grid"] [data-terp="detail-list-term"],
[data-terp="detail-list"][data-layout="grid"] [data-terp="detail-list-value"] {
  display: block;
}
/* The label takes the muted, smaller, regular step so a pair reads as one unit rather than two
   lines of equal weight — and aligned shares the rule rather than getting a second treatment
   of its own. It did not, and that was the defect: an aligned term measured 16px / weight 500 /
   near-black, which is the value's own typography, so a card of five labelled values rendered
   as a wall of bold text with nothing telling a reader which half to read first.

   inline is deliberately NOT here. There the term is half a sentence — the colon comes from
   the ::after above — and muting half a sentence is a different defect from the one this fixes.
   Two layouts diverging was the bug; three converging would be another. */
[data-terp="detail-list"][data-layout="aligned"] [data-terp="detail-list-term"],
[data-terp="detail-list"][data-layout="stacked"] [data-terp="detail-list-term"],
[data-terp="detail-list"][data-layout="grid"] [data-terp="detail-list-term"] {
  font-size: var(--font-size-caption);
  font-weight: var(--font-weight-normal);
  color: var(--color-fg-muted);
}
/* And the value comes down to meet it. Muting the term above moved one half of the pair and
   left the other at the inherited base, which is 12px against 16px -- two steps apart, far
   enough that a reader sees two kinds of text rather than a label and the thing it labels.
   Reported as the value being too big for its label, which is the same observation from the
   other end.

   sm is not a fresh judgement about this component. It is what every other dense record
   surface in this sheet already renders: a DataView header cell is xs and its body cell is
   sm, which IS this pair in a table, and card-description, input and field-label-text are all
   sm. An aligned detail list beside a table on the same page was the one surface reading a
   step larger than the record it describes.

   inline is excluded for the reason the muting rule above gives. There the value is the second
   half of a sentence whose first half is the term, so stepping one half down would break the
   line rather than group it.

   It sets the dd, so a value that declares its own size keeps it -- a Text inside a value
   still renders at the step that Text asked for. That is the correct outcome for a caller who
   said a size and the thing to know about a caller who did not. */
[data-terp="detail-list"][data-layout="aligned"] [data-terp="detail-list-value"],
[data-terp="detail-list"][data-layout="stacked"] [data-terp="detail-list-value"],
[data-terp="detail-list"][data-layout="grid"] [data-terp="detail-list-value"] {
  font-size: var(--font-size-sm);
}
/* The gap prop, and this block must stay AFTER the layout rules above. Both
   [data-terp="detail-list"][data-gap="3"] and [data-terp="detail-list"][data-layout="aligned"]
   weigh (0,2,0), so nothing but source order decides which row-gap a list carrying both
   attributes renders — backwards, the prop silently does nothing, which looks like the prop not
   working rather than like a cascade mistake. The same tie the responsive Stack rules turn on,
   pinned the same way in styles.test.ts.

   row-gap only, for the reason the layout rules above give. The prop is documented as the
   distance BETWEEN pairs, and the column gap stays the layout's. */
[data-terp="detail-list"][data-gap="0"] { row-gap: var(--space-0); }
[data-terp="detail-list"][data-gap="1"] { row-gap: var(--space-1); }
[data-terp="detail-list"][data-gap="2"] { row-gap: var(--space-2); }
[data-terp="detail-list"][data-gap="3"] { row-gap: var(--space-3); }
[data-terp="detail-list"][data-gap="4"] { row-gap: var(--space-4); }
[data-terp="detail-list"][data-gap="6"] { row-gap: var(--space-6); }
[data-terp="detail-list"][data-gap="8"] { row-gap: var(--space-8); }

/* The detail-list group (ADR 0113): several lists, one measured label column.
   The subgrid half is in the wide-viewport block above, where the shared column exists; this
   is the container that owns the tracks it shares.

   THE TRACK LIST IS DECLARED ONCE, HERE, AND AT EVERY WIDTH -- not split into a narrow shape
   and a wide override, and that is a placement decision rather than a shortcut. The wide block
   sits ~100 lines above this section, so an override there would have to out-specify a rule
   that comes later in source; the group root has no second attribute to spend on that. It does
   not need one: with every child spanning 1 / -1, a group whose children are NOT subgrids
   renders exactly as a stack of full-width lists, because the label track is then sized by
   nothing and collapses to zero. So the narrow shape needs no rule at all and the two shapes
   cannot drift apart.

   It must be the aligned track list, verbatim, and column-gap with it: a subgrid takes the
   PARENT's gutters along the axis it subgrids, so the group's column-gap becomes the
   label-to-value distance inside every list in it. styles.test.ts pins the two against each
   other, because a group whose tracks disagreed with aligned's would align the lists to each
   other and to nothing else on the card. */
[data-terp="detail-list-group"] {
  display: grid;
  grid-template-columns: minmax(0, max-content) minmax(0, 1fr);
  column-gap: var(--space-3);
  row-gap: var(--space-4);
  min-width: 0;
}
/* Every child spans the group, lists and everything between them alike -- a heading, a
   divider, a paragraph. A list that becomes a subgrid needs the span to reach both tracks;
   a child that does not is simply full width, which is what it would have been on its own. */
[data-terp="detail-list-group"] > * {
  grid-column: 1 / -1;
  min-width: 0;
}
/* The distance between the lists. row-gap only, for the reason the list's own gap prop gives:
   the column gap is the shared measure and belongs to the group's rule above, not to a caller. */
[data-terp="detail-list-group"][data-gap="0"] { row-gap: var(--space-0); }
[data-terp="detail-list-group"][data-gap="1"] { row-gap: var(--space-1); }
[data-terp="detail-list-group"][data-gap="2"] { row-gap: var(--space-2); }
[data-terp="detail-list-group"][data-gap="3"] { row-gap: var(--space-3); }
[data-terp="detail-list-group"][data-gap="4"] { row-gap: var(--space-4); }
[data-terp="detail-list-group"][data-gap="6"] { row-gap: var(--space-6); }
[data-terp="detail-list-group"][data-gap="8"] { row-gap: var(--space-8); }

/* Checkboxes / radios / switches ------------------------------------------- */
/* One label shape for all three, so the marker is shared: the control differs,
   the "box or dot, gap, then its text" arrangement does not. accent-color is
   what paints the control itself — the browser picks the check colour, so the
   contrast that matters is the control against the page, which is why this is
   the ink token and not the filled-surface one (ADR 0093). */
[data-terp="control-label"] {
  display: inline-flex;
  align-items: center;
  gap: var(--space-2);
  color: var(--color-neutral-900);
  cursor: pointer;
  font-size: var(--font-size-sm);
}
[data-terp="checkbox"],
[data-terp="radio"] {
  inline-size: 1rem;
  block-size: 1rem;
  accent-color: var(--color-fg-accent);
  cursor: pointer;
}
[data-terp="switch"] {
  inline-size: 2.25rem;
  block-size: 1.25rem;
  accent-color: var(--color-fg-accent);
  cursor: pointer;
  transition: background-color var(--motion-duration-fast) var(--motion-easing-standard);
}
[data-terp="tile-group"] {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(11rem, 1fr));
  gap: var(--space-2);
}
[data-terp="tile"] {
  display: flex;
  flex-direction: column;
  gap: var(--space-1);
  padding: var(--space-3);
  border: var(--border-width-thin) solid var(--color-border-strong);
  border-radius: var(--radius-md);
  background: var(--color-bg-surface);
  cursor: pointer;
  transition: border-color var(--motion-duration-fast) var(--motion-easing-standard);
}
[data-terp="tile"]:hover:not([aria-disabled="true"]) {
  border-color: var(--color-neutral-600);
}
[data-terp="tile"][data-selected] {
  border-color: var(--color-fg-accent);
  background: var(--color-neutral-100);
}
/* The floor: a rung already reached some other way (an inherited rung, say). Marked so the
   reader can see that the tier in force is not the one they picked, without it looking
   selected — those are different facts and a single visual state would conflate them. */
[data-terp="tile"][data-floor] {
  border-style: dashed;
  border-color: var(--color-fg-accent);
}
/* Deliberately not the visual gravity a plan picker gives its top tier. This control exists to
   bias downward, so the most privileged tile reads as a decision rather than a recommendation:
   the danger colour is on the border and the label, and there is no fill to make it inviting. */
[data-terp="tile"][data-tone="danger"] {
  border-color: var(--color-status-danger);
}
[data-terp="tile"][data-tone="danger"] [data-terp="tile-label"] {
  color: var(--color-status-danger);
}
[data-terp="tile"][aria-disabled="true"] {
  cursor: not-allowed;
  color: var(--color-fg-subtle);
  background: var(--color-neutral-100);
}
[data-terp="tile-label"] {
  font-weight: var(--font-weight-semibold);
  font-size: var(--font-size-sm);
}
[data-terp="tile-body"] {
  font-size: var(--font-size-xs);
  color: var(--color-fg-muted);
  display: grid;
  gap: var(--space-1);
}
/* A tile's body is read to make the choice, so it carries the muted ink rather than the
   subtle one; a disabled tile is not a choice, and its body fades with the rest of it. */
[data-terp="tile"][aria-disabled="true"] [data-terp="tile-body"] {
  color: inherit;
}
[data-terp="radio-group"] {
  display: grid;
  gap: var(--space-2);
  border: 0;
  padding: 0;
  margin: 0;
}
[data-terp="radio-group-legend"] {
  font-weight: var(--font-weight-medium);
  padding: 0;
  margin-block-end: var(--space-1);
  font-size: var(--font-size-sm);
  color: var(--color-neutral-700);
}
[data-terp="radio-group-options"] {
  display: grid;
  gap: var(--space-2);
}

/* Cards -------------------------------------------------------------------- */
/* Peer surfaces share a fill, hairline, corner and resting shadow. Use the subtle
   fill inside a surface for headers and chrome. Plain regions borrow their host. */
[data-terp="card"] {
  display: flex;
  flex-direction: column;
  gap: var(--space-3);
  background: var(--color-bg-surface);
  border: var(--card-border-width) solid var(--color-border-subtle);
  border-radius: var(--radius-container);
  box-shadow: var(--shadow-surface);
  padding: var(--card-padding);
  min-width: 0;
}
[data-terp="card"][data-gap="0"] { gap: var(--space-0); }
[data-terp="card"][data-gap="1"] { gap: var(--space-1); }
[data-terp="card"][data-gap="2"] { gap: var(--space-2); }
[data-terp="card"][data-gap="3"] { gap: var(--space-3); }
[data-terp="card"][data-gap="4"] { gap: var(--space-4); }
[data-terp="card"][data-gap="6"] { gap: var(--space-6); }
[data-terp="card"][data-gap="8"] { gap: var(--space-8); }
/* A card's header is the page band's shape at a card's size: the title, the actions beside it
   when they fit, and the description on a line of its own under both -- then the body. The
   card used to put the title and the description in ONE column with the actions in a second
   one beside the pair, so the actions took their width out of the description: a sentence of
   description wrapped in a narrow column next to a single button, and grew the header three
   lines deep to say what one line under the title would have.

   The same wrapping line the band uses (see page-header), for the same reasons. The heading
   group generates no box, so the title and the description are items of the header itself;
   order puts the actions straight after the title and the description last, with a full-line
   basis so it never sits beside them. The title claims 10rem before the actions must wrap, and
   wrapped actions are pushed to the end and wrap their own buttons.

   align-items: center for the title's line: the actions are controls, a control is taller than
   a line of title, and the title belongs in the middle of the line it shares with them. The
   description sits var(--space-2) under that line, and the card's own gap separates the header
   from the body -- header, a little space, the description, a little more, the content. */
[data-terp="card-header"] {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  column-gap: var(--space-3);
  row-gap: var(--space-2);
}
[data-terp="card-heading"] {
  display: contents;
}
/* Chrome off, heading kept. Three declarations removed rather than a second component
   with six markers of its own describing the same DOM: a titled region inside something
   that is already a surface wants no second frame, and the commonest instance is a
   section whose body is a DataView — boxed, the table gets a border inside a border and
   loses the full width its own scroll container gives it.

   background: none is back, and it is the un-declaration the base rule's note warns
   about, kept deliberately: this variant's whole meaning is "the surface you are already
   on", so the one thing it must not do is paint a second one. A plain card nested in a
   card would otherwise be a lighter rectangle inside a lighter rectangle in every dark
   theme, where surface and raised differ.

   padding: 0 rather than dropping the declaration, because the base rule sets it and an
   absent value inherits nothing useful. */
[data-terp="card"][data-variant="plain"] {
  background: none;
  box-shadow: none;
  border: var(--border-width-thin) solid transparent;
  padding: 0;
}

/* Prose --------------------------------------------------------------------- */
/* The first readers of the published type scale. --font-line-height-* and
   --font-letter-spacing-* shipped in 0.7.0 with nothing reading them, and unlike the
   motion family they could not simply be wired in: this sheet writes line heights of
   1.2, 1.25, 1.3, 1.4 and 1.5, and the scale offers 1.2, 1.35, 1.5 and 1.7 — so only 8
   of 32 literals map, and converting the rest would change rendered line heights across
   a dozen components. That is a typography pass with its own baselines. New components
   have nothing depending on their metrics, so they take the published scale and the
   family gets honest consumers; tokens.guard.test.ts tracks what is still unread.

   Headings carry no colour: they inherit the page's ink, so a heading inside a tinted
   surface stays legible without a rule per surface. margin: 0 because the browser
   default fights the parent's gap, which is the same reason page-title and card-title
   both declare it.

   They do carry a face and a weight of their own: --font-family-heading and
   --font-weight-heading (ADR 0223), read here and by every other element that names a page,
   a section, a dialog or the app. Both default to the body's face and the semibold step, so
   a heading looks as it did until a house style or theme.css sets them; roles.test.ts holds
   the exact list of readers. */
[data-terp="heading"] {
  margin: 0;
  font-family: var(--font-family-heading);
  font-weight: var(--font-weight-heading);
  line-height: var(--font-line-height-tight);
  letter-spacing: var(--font-letter-spacing-tight);
}
[data-terp="heading"][data-size="sm"] {
  font-size: var(--font-size-sm);
  line-height: var(--font-line-height-snug);
  letter-spacing: var(--font-letter-spacing-base);
}
[data-terp="heading"][data-size="base"] {
  font-size: var(--font-size-base);
  line-height: var(--font-line-height-snug);
  letter-spacing: var(--font-letter-spacing-base);
}
[data-terp="heading"][data-size="lg"] { font-size: var(--font-size-lg); }
[data-terp="heading"][data-size="xl"] { font-size: var(--font-size-xl); }

/* Body copy. The base rule is the default tone and step, so neither stamps an
   attribute. A measure is capped in ch rather than rem, because the readable line
   length is a count of characters and follows the font size — in rem it would stop
   being a measure the moment an app changed the type scale. */
[data-terp="text"] {
  margin: 0;
  font-family: var(--font-family-sans);
  font-size: var(--font-size-base);
  line-height: var(--font-line-height-base);
  color: var(--color-fg-default);
}
[data-terp="text"][data-size="xs"] { font-size: var(--font-size-xs); }
[data-terp="text"][data-size="sm"] { font-size: var(--font-size-sm); }
[data-terp="text"][data-size="lg"] {
  font-size: var(--font-size-lg);
  line-height: var(--font-line-height-relaxed);
}
/* Emphasis. Opt-in only: the base rule deliberately sets no font-weight, so a Text that
   asks for nothing keeps inheriting exactly what it inherited before this axis existed.
   Stating the default here would be tidier and would re-weight every Text nested in an
   emphasised container, which is a rendering change dressed as a tidy-up. */
[data-terp="text"][data-weight="medium"] { font-weight: var(--font-weight-medium); }
[data-terp="text"][data-weight="semibold"] { font-weight: var(--font-weight-semibold); }
[data-terp="text"][data-tone="muted"] { color: var(--color-fg-muted); }
[data-terp="text"][data-tone="subtle"] { color: var(--color-fg-subtle); }
[data-terp="text"][data-measure="narrow"] { max-width: 48ch; }
[data-terp="text"][data-measure="base"] { max-width: 72ch; }

/* Code. The inline form takes a tinted chip so an identifier reads as one inside a
   sentence; the block form drops the chip — a bordered box around a bordered box again —
   and keeps the border on the <pre>. overflow-x on the block is what makes a long line
   scroll rather than widen the page, and it is the reason the <pre> is focusable: a
   scroll container a keyboard cannot reach cannot be scrolled at all (SC 2.1.1). */
[data-terp="code"] {
  font-family: var(--font-family-mono);
  font-size: 0.875em;
  padding: 0.1em 0.32em;
  border-radius: var(--radius-sm);
  background: var(--color-neutral-100);
  color: var(--color-fg-default);
}
/* An identifier in a table cell stays one token. Broken at a hyphen, its chip became two chips
   on two lines; whole, the column widens to it, and the table scrolls where the page cannot. */
[data-terp="dataview-table"] td [data-terp="code"] {
  white-space: nowrap;
}
/* The same wash as inline code, and that is new: the block was --color-neutral-50 while
   the chip above it was --color-neutral-100, so two renderings of one thing disagreed —
   and the block's half was the canvas, which a card with no fill would have shown
   through. One value now, for both. */
[data-terp="code-block"] {
  margin: 0;
  padding: var(--space-3);
  border: var(--border-width-thin) solid var(--color-border-subtle);
  border-radius: var(--radius-md);
  background: var(--color-neutral-100);
  overflow-x: auto;
  font-size: var(--font-size-sm);
  line-height: var(--font-line-height-base);
}
[data-terp="code-block"] [data-terp="code"] {
  padding: 0;
  background: none;
  border-radius: 0;
  font-size: inherit;
}

/* Links. Two selector shapes for one marker, because an in-app link's marker lands on a
   wrapper: navLink accepts { to, children } and nothing else, so the router's own Link
   cannot be handed an attribute. The external case marks the anchor itself. Same shape
   HubCard already uses, for the same reason. */
[data-terp="link"],
[data-terp="link"] a {
  color: var(--color-fg-accent);
  text-decoration: underline;
  text-underline-offset: 2px;
  border-radius: var(--radius-sm);
}

/* Dividers ----------------------------------------------------------------- */
/* An <hr>, so the separation reaches the accessibility tree and not only the pixels.
   Its own border reset first: a bare <hr> comes with a browser border and margin that
   differ between engines, which is most of why a module reaches for a bordered div.

   The vertical form takes its height from its flex or grid line rather than inventing
   one, so it works between the items of a row Stack and is zero-height in a block
   parent. That is worth knowing before reaching for it, and it is why its specimen
   renders inside a fixed-height row — with equal-height siblings there would be nothing
   to see either way. */
[data-terp="divider"] {
  border: 0;
  margin: 0;
  align-self: stretch;
  background: var(--color-border-subtle);
  block-size: var(--border-width-thin);
  inline-size: auto;
}
[data-terp="divider"][data-orientation="vertical"] {
  block-size: auto;
  inline-size: var(--border-width-thin);
}

/* The actions: one item, after the title, pushed to the end of whichever line it lands on, and
   allowed to shrink to that line -- min-width: 0, or a flex item refuses to go below its
   content and a row of buttons runs past the card's edge. Its own buttons wrap when it does. */
[data-terp="card-actions"] {
  order: 2;
  flex: 0 1 auto;
  min-width: 0;
  margin-inline-start: auto;
  display: flex;
  flex-wrap: wrap;
  justify-content: flex-end;
  align-items: center;
  gap: var(--space-2);
}
/* Section titles sit one step below the default page title and one above body text. */
[data-terp="card-title"] {
  margin: 0;
  font-family: var(--font-family-heading);
  font-size: var(--font-size-lg);
  font-weight: var(--font-weight-heading);
  line-height: 1.3;
}
[data-terp="card-description"] {
  margin: 0;
  color: var(--color-fg-muted);
  font-size: var(--font-size-sm);
}
/* Their places in the header line (see card-header): the title first, claiming 10rem before the
   actions must wrap; the description last, on a line of its own. After the two base rules
   rather than beside the header's, so the look of each is read first and its placement after. */
[data-terp="card-header"] [data-terp="card-title"] {
  order: 1;
  flex: 1 1 10rem;
  min-width: 0;
}
[data-terp="card-header"] [data-terp="card-description"] {
  order: 3;
  flex: 1 1 100%;
}

/* Tabs --------------------------------------------------------------------- */
/* Horizontal scrolling keeps each tab in one row. The inset makes room for keyboard focus. */
[data-terp="tabs"] {
  display: grid;
  gap: var(--space-3);
}
[data-terp="tab-list"] {
  display: flex;
  flex-wrap: nowrap;
  gap: var(--space-1);
  margin: calc(-1 * var(--space-1));
  padding: var(--space-1);
  overflow-x: auto;
  scrollbar-width: none;
}
[data-terp="tab-list"]::-webkit-scrollbar {
  display: none;
}
[data-terp="tab"] {
  font-family: var(--font-family-sans);
  font-size: var(--font-size-sm);
  font-weight: var(--font-weight-medium);
  line-height: 1.25;
  padding: var(--space-2) var(--space-3);
  border: 0;
  color: var(--color-fg-muted);
  background: transparent;
  cursor: pointer;
  flex: none;
  white-space: nowrap;
  transition:
    background-color var(--motion-duration-fast) var(--motion-easing-standard),
    color var(--motion-duration-fast) var(--motion-easing-standard),
    border-color var(--motion-duration-fast) var(--motion-easing-standard);
  border-radius: var(--radius-control);
}
[data-terp="tab-panel"] {
  color: var(--color-neutral-900);
}

/* Module navigation -------------------------------------------------------- */
/* Module links share the tab strip’s fill and focus treatment. */
[data-terp="module-nav"] {
  min-width: 0;
}
[data-terp="module-nav-list"] {
  list-style: none;
  margin: calc(-1 * var(--space-1));
  padding: var(--space-1);
  display: flex;
  flex-wrap: nowrap;
  gap: var(--space-3);
  overflow-x: auto;
  scrollbar-width: none;
}
[data-terp="module-nav-list"]::-webkit-scrollbar {
  display: none;
}
[data-terp="module-nav-link"] {
  display: inline-flex;
  align-items: center;
  padding: var(--space-2) var(--space-3);
  color: var(--color-fg-muted);
  text-decoration: none;
  white-space: nowrap;

  border-radius: var(--radius-control);
}

/* Breadcrumbs -------------------------------------------------------------- */
/* The trail owns its whole subtree, so the list and its items are addressed
   structurally and the current crumb by the aria-current it already carries —
   no marker for something the accessibility tree already states.

   ONE line-height for every crumb, declared here rather than left to inherit, and it is a
   repair rather than a tidy-up. The leaf declared 1.3 of its own (see page-title) while its
   ancestors inherited line-height: normal, so a row that centres its items was centring two
   different line boxes and the two could not share a baseline. Measured in the workbench at
   font-size-sm: the ancestors' line box resolved to 19.00px against the leaf's 18.19px, which
   left the leaf's glyphs 0.59px above the crumb it hangs off, with the chevron between them
   centred on a third line. Sub-pixel, and it reads as a trail whose end sits high.

   DECLARED rather than inherited for the second half of the same defect: normal is the FONT's
   own metric, so the size of the mismatch was whatever the app's typeface happened to say, and
   an app on a webfont with taller natural leading got a worse one than the system stack this
   was measured in. A published step is the one value the ancestor links and the h1 can agree
   on without either of them asking the font.

   What this does NOT fix is the chevron's optical centring, and that is a decision rather than
   an oversight. Its box centres on the line box at 95.48px while the crumb's ink centres at
   96.00px, because the font's ascent carries 5px of empty space above the caps against 4px of
   descent below the baseline — so a box-centred glyph sits half a pixel high. Correcting it
   means a nudge in em against ONE font's metrics, and this package renders system-ui: Segoe UI
   here, SF on macOS, Roboto on Android. A correction that is right on one is wrong on the other
   two, so the half pixel stays. */
[data-terp="breadcrumbs"] {
  font-size: var(--font-size-sm);
  line-height: var(--font-line-height-snug);
  color: var(--color-fg-muted);
}
/* NOWRAP on both, and the li is the one that matters. A crumb's chevron lives inside the li
   beside its label, so a wrapping li let a long label push its own separator onto the next
   line -- where it sat at the start of the row pointing at nothing. The ol follows for the
   band's sake: the trail is one row of the grid, and a trail that wraps is a row whose height
   nobody declared.

   The page header gives the heading its own line in a narrow space below. */
[data-terp="breadcrumbs"] ol,
[data-terp="breadcrumbs"] li {
  list-style: none;
  margin: 0;
  padding: 0;
  display: flex;
  flex-wrap: nowrap;
  align-items: center;
  gap: var(--space-2);
  min-width: 0;
}
/* Each crumb's own text: shrinkable, and cut rather than wrapped. The automatic minimum of a
   flex item is its content's, so min-width: 0 is what admits the other three declarations --
   the same pairing the lead line makes, one level in. */
[data-terp="breadcrumbs"] li > a,
[data-terp="breadcrumbs"] li > h1,
[data-terp="breadcrumbs"] li > span:not([data-terp="breadcrumbs-separator"]) {
  min-width: 0;
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
}
/* The chevron is 0.85em of glyph and never the thing worth losing. */
[data-terp="breadcrumbs"] li > [data-terp="breadcrumbs-separator"] {
  flex: 0 0 auto;
}
/* A crumb whose label is not known yet and never was at this path (ADR 0173): a quiet bar of
   one width where its words will be, in em so it scales with the crumb or the heading it sits
   in. Not a stand-in word: the parent's name in the leaf was a wrong title for as long as the
   record loaded. The words are its visually hidden "Loading", read where the bar is shown. */
[data-terp="breadcrumbs-pending"] {
  display: inline-block;
  inline-size: 8em;
  max-inline-size: 100%;
  block-size: 0.9em;
  vertical-align: middle;
  border-radius: var(--radius-sm);
  background: var(--color-neutral-100);
}
/* Keyed on our own marker, not on [aria-current="page"]. The trail's ancestor
   crumbs are the app router's links, and TanStack stamps aria-current="page" on
   every link whose path is a PREFIX of the current one — which every ancestor
   crumb is, by definition. Borrowing the attribute therefore painted the whole
   trail as the current page. */
[data-terp="breadcrumbs-current"] {
  color: var(--color-fg-default);
  font-weight: var(--font-weight-medium);
}
[data-terp="breadcrumbs"] a {
  color: var(--color-fg-muted);
  text-decoration: none;
  transition: color var(--motion-duration-fast) var(--motion-easing-standard);
}
[data-terp="breadcrumbs-separator"] {
  display: inline-flex;
  color: var(--color-neutral-400);
  line-height: 0;
}

/* The app shell -------------------------------------------------------------- */
/* Twenty-two style objects came out of AppShell.tsx into this block, and with them the
   last five escalations in the sheet. Three facts drive every rule here and each has
   exactly one owner in the DOM:

     data-variant on the SHELL ROOT says mobile or desktop. The breakpoint itself stays in
     the component's media query rather than being restated as a CSS @media rule that
     could drift from it, so everything the viewport decides descends from this one
     attribute.
     data-collapsed on the SIDEBAR says icon rail. Everything the rail decides — its
     width, the brand's centring, the two hidden labels — descends from that.
     aria-current="page" on a nav link says active route. Every router sets it; the
     shell's hover rule has keyed on it since before this migration.

   That is why nothing here needs a style object handed across a public boundary, which
   is what AppShellLinkContext.style and RenderBrandLink's style param used to be.

   The sidebar paints from its OWN colour family now — --color-sidebar-bg / -fg / -muted /
   -accent / -border — rather than from the neutral ramp. Those five were declared in all five
   themes and read by NOTHING, which is exactly the offence --color-fg-on-brand was deleted
   for; the difference is that here the vocabulary is right and the readers were missing, so
   wiring is the fix and deleting would have been the mistake. It went unnoticed for four
   releases because tokens.guard.test.ts tracked three families and --color- was not one.

   Mostly inert, and recounted rather than estimated: of the twenty-five declarations, FIFTEEN
   already equalled the neutral the sheet was reading — background, foreground and border agree
   in every theme except the light background. Ten move, in three groups.

   The light sidebar goes #ffffff -> #f8fafc, a faint separation from the canvas that the dark
   themes always had and light never did. The nav link's resting ink dims in every theme (light
   #334155 -> #475569, dark #e2e8f0 -> #b4c0d0), which is the deliberate half: a sidebar's
   resting links are secondary to the page and the active one should carry the weight. And the
   hover wash changes in four themes — every one but light, where the two values agree — which
   an earlier version of this comment did not mention at all, because it counted the resting
   declarations and forgot that accent is one of the five.

   Every text pairing was checked before being wired, not after: 7.24:1 light, 7.94 dark, 7.50
   midnight, 7.60 twilight, and 18.42 for contrast against its AAA floor. */
[data-terp="appshell"] {
  display: flex;
  align-items: stretch;
  min-height: 100vh;
  font-family: var(--font-family-sans);
  color: var(--color-fg-default);
  background: var(--color-bg-canvas);
}
/* The sidebar. width is a rule now rather than an inline value chosen per render, which
   is what finally puts its transition inside terp.motion's reach: the aside carried no
   marker, so the reduced-motion block matched nothing on it and a reduced-motion user
   watched the rail animate. The sheet's own comment said so and named this commit.
   border-inline-end rather than border-right: RTL-correct and zero-diff in LTR. */
[data-terp="appshell-sidebar"] {
  display: flex;
  flex-direction: column;
  gap: var(--space-4);
  padding: var(--space-3);
  box-sizing: border-box;
  flex-shrink: 0;
  position: sticky;
  top: 0;
  height: 100vh;
  overflow-x: hidden;
  width: var(--shell-sidebar-width-expanded);
  background: var(--color-sidebar-bg);
  border-inline-end: var(--border-width-thin) solid var(--color-sidebar-border);
  transition: width var(--motion-duration-fast) var(--motion-easing-standard);
}
[data-terp="appshell-sidebar"][data-collapsed="true"] {
  width: var(--shell-sidebar-width-collapsed);
}
/* The mobile drawer, reached from the shell root's variant rather than from an attribute
   of its own — the viewport is one fact and the root owns it. 100dvh rather than 100vh so
   a mobile browser's collapsing toolbar does not clip the drawer's footer.
   --z-index-drawer's FIRST reader anywhere: the token shipped with the family and the
   only thing that ever wanted it hardcoded 50, which is how the one binding that existed
   ended up pointing at the popover level instead. --z-index-backdrop and
   --z-index-sticky below are likewise first readers. */
[data-terp="appshell"][data-variant="mobile"] [data-terp="appshell-sidebar"] {
  position: fixed;
  inset: 0 auto 0 0;
  height: 100dvh;
  z-index: var(--z-index-drawer);
  box-shadow: var(--shadow-lg);
}
/* The same dialog, focus loop, dismissal and scroll lock serve all mobile surfaces. */
[data-terp="appshell"][data-mobile-menu="sheet"] [data-terp="appshell-sidebar"] {
  inset: auto 0 0;
  width: 100%;
  height: auto;
  max-height: 85dvh;
  padding-bottom: max(var(--space-4), env(safe-area-inset-bottom));
  border-start-start-radius: var(--radius-container);
  border-start-end-radius: var(--radius-container);
}
[data-terp="appshell"][data-mobile-menu="panel"] [data-terp="appshell-sidebar"] {
  inset: 0;
  margin: auto;
  width: min(28rem, calc(100% - var(--space-6)));
  height: fit-content;
  max-height: calc(100dvh - var(--space-8));
  border-radius: var(--radius-container);
}
[data-terp="appshell"][data-nav-frame="floating"] [data-terp="appshell-sidebar"],
[data-terp="appshell"][data-nav-frame="floating"][data-nav-placement="header"] [data-terp="appshell-header"] {
  margin: var(--space-3);
  top: var(--space-3);
  border: var(--border-width-thin) solid var(--color-sidebar-border);
  border-radius: var(--radius-container);
  box-shadow: var(--shadow-surface);
}
[data-terp="appshell"][data-nav-frame="floating"] [data-terp="appshell-sidebar"] {
  margin-inline-end: 0;
  height: calc(100dvh - var(--space-6));
}
[data-terp="appshell"][data-nav-labels="below"] [data-terp="appshell-sidebar"] {
  width: min(9rem, var(--shell-sidebar-width-expanded));
  padding-inline: var(--space-2);
}
[data-terp="appshell"][data-nav-labels="below"] [data-terp="appshell-sidebar"] [data-terp="appshell-brand"],
[data-terp="appshell"][data-nav-labels="below"] [data-terp="appshell-brand-row"] {
  flex-direction: column;
  text-align: center;
  align-items: center;
}
[data-terp="appshell"][data-nav-labels="below"] [data-terp="appshell-sidebar"] [data-terp="appshell-brand-title"] {
  white-space: normal;
  overflow-wrap: anywhere;
  font-size: var(--font-size-sm);
}
[data-terp="appshell"][data-nav-labels="below"] [data-terp="appshell-nav"] a {
  flex-direction: column;
  gap: var(--space-1);
  justify-content: center;
  min-height: 4rem;
  padding-block: var(--space-3);
}
[data-terp="appshell"][data-nav-labels="below"] [data-terp="appshell-nav-label"] {
  text-align: center;
  font-size: var(--font-size-caption);
  overflow-wrap: anywhere;
  white-space: normal;
}
[data-terp="appshell"][data-nav-labels="below"] [data-terp="nav-icon"] {
  font-size: var(--font-size-lg);
}
[data-terp="appshell-backdrop"] {
  position: fixed;
  inset: 0;
  z-index: var(--z-index-backdrop);
  background: rgb(0 0 0 / 0.4);
}
/* The brand, in its three looks. Only the first is a rule about the brand itself; the
   other two are rules about where it sits, which is what let the style-object parameter
   go. The collapsed look descends from the sidebar's attribute; the mobile look descends
   from the drawer's brand row, which exists only on mobile — so the DOM already says
   which look applies and the shell no longer has to compute one. */
[data-terp="appshell-brand"] {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  padding: var(--space-1) var(--space-2);
  min-height: 2.25rem;
  color: var(--color-sidebar-fg);
  text-decoration: none;
  border-radius: var(--radius-md);
  box-sizing: border-box;
  transition: background-color var(--motion-duration-fast) var(--motion-easing-standard);
}
[data-terp="appshell-sidebar"][data-collapsed="true"] [data-terp="appshell-brand"] {
  justify-content: center;
  padding-inline: 0;
}
/* Align the visible mark with the page gutter while keeping padding inside its link. */
[data-terp="appshell-header"] > [data-terp="appshell-brand"] {
  margin-inline-start: calc(-1 * var(--space-2));
}
[data-terp="appshell"][data-variant="mobile"] [data-terp="appshell-header"] {
  display: grid;
  grid-template-columns: auto minmax(0, 1fr) auto;
  gap: 0 var(--space-1);
}
/* The closed mobile header uses the regular surface, even with a dark sidebar. */
[data-variant="mobile"] [data-terp="appshell-header"] > [data-terp="appshell-brand"] {
  color: var(--color-fg-default);
  --shell-brand-size: 1.5rem;
  inline-size: 2.75rem;
  min-height: 2.75rem;
  justify-content: center;
  padding: 0;
  margin-inline-start: calc((var(--shell-brand-size) - 2.75rem) / 2);
}
[data-variant="mobile"] [data-terp="appshell-header"] [data-terp="appshell-brand-title"] {
  position: absolute;
  inline-size: 1px;
  block-size: 1px;
  overflow: hidden;
  clip-path: inset(50%);
  white-space: nowrap;
}
[data-variant="mobile"] [data-terp="appshell-header"] > [data-part="section-label"] {
  grid-column: 2;
  min-inline-size: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-size: var(--font-size-sm);
  font-weight: var(--font-weight-semibold);
  color: var(--color-fg-default);
}
[data-variant="mobile"] [data-terp="appshell-header"] > [data-terp="iconbutton"] {
  grid-column: 3;
  inline-size: 2.75rem;
  block-size: 2.75rem;
}
[data-variant="mobile"] [data-terp="appshell-header"] > [data-terp="appshell-header-group"] {
  grid-column: 1 / -1;
  min-inline-size: 0;
  flex-wrap: wrap;
  overflow-wrap: anywhere;
  padding-block-end: var(--space-2);
}
[data-terp="appshell"][data-variant="mobile"] [data-terp="appshell-header"][data-inline-actions] {
  grid-template-columns: auto minmax(0, 1fr) auto auto;
}
[data-variant="mobile"] [data-terp="appshell-header"][data-inline-actions] > [data-terp="appshell-header-group"] {
  grid-column: 3;
  padding-block-end: 0;
}
[data-variant="mobile"] [data-terp="appshell-header"][data-inline-actions] > [data-terp="iconbutton"] {
  grid-column: 4;
}
[data-variant="mobile"] [data-terp="appshell-header-group"]:empty {
  display: none;
}

/* The brand mark's box (ADR 0098 §9). The brand link used to hand whatever it was given
   straight into a flex row, so an app's asset sized itself and an oversized one was clipped by
   the aside's overflow-x: hidden with nothing to say so — in the 4rem rail, which is exactly
   where a brand most needs to survive. One declared size, published as --shell-brand-size, caps
   it in every placement, and the descendant rule catches the img or svg inside a wrapper rather
   than only a direct child.
   The fallback artwork fills the same box as an app asset. */
[data-terp="appshell-mark"] {
  display: inline-flex;
  flex: none;
  align-items: center;
  justify-content: center;
  width: var(--shell-brand-size);
  height: var(--shell-brand-size);
}
[data-terp="appshell-mark"] * {
  max-width: 100%;
  max-height: 100%;
}
/* The light/dark pair, and the switch is a token because the alternative rots. The framework
   ships five themes and three of them are dark; a company mark with dark ink is invisible on
   those three, and the bundled icons' currentColor answer is not available to a brand asset.
   Enumerating the dark themes HERE would be a list that goes stale the first time one is added,
   so the token build emits --appearance-show-light / --appearance-show-dark from each theme's
   declared appearance — the same field it already emits color-scheme from, and one
   themes.json requires. A sixth theme cannot forget to answer.
   The values are block / none rather than this rule's own display type, so a theme never has
   to know what layout the shell uses: the box above does the centring, not the mark. */
[data-terp="appshell-mark"] > [data-appearance="light"] {
  display: var(--appearance-show-light);
}
[data-terp="appshell-mark"] > [data-appearance="dark"] {
  display: var(--appearance-show-dark);
}
[data-terp="appshell-brand-row"] {
  display: flex;
  align-items: center;
  gap: var(--space-2);
}
[data-terp="appshell-brand-row"] > [data-terp="appshell-brand"] {
  flex: 1;
  min-width: 0;
}
[data-terp="appshell-sidebar"][data-collapsed="true"] [data-terp="appshell-brand-row"] {
  flex-direction: column;
}
[data-terp="appshell-brand-row"] > button {
  flex-shrink: 0;
}
[data-terp="appshell-brand-title"] {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-family: var(--font-family-heading);
  font-size: 1.0625rem;
  font-weight: var(--font-weight-heading);
  color: var(--color-sidebar-fg);
  letter-spacing: var(--font-letter-spacing-tight);
}
[data-terp="appshell-nav"] {
  flex-grow: 1;
  overflow-y: auto;
  min-height: 0;
}
[data-terp="appshell-nav-list"] {
  list-style: none;
  margin: 0;
  padding: 0;
  display: grid;
  gap: var(--space-1);
}
/* Navigation groups. The wrapper itself declares nothing in the sidebar: it is a plain block
   containing the same list, which is what makes adding it to the ungrouped case free.

   The separation is on the ADJACENT SIBLING, and these two rules are the first + combinators in
   this sheet. That is deliberate rather than careless: what is wanted is a separation BETWEEN
   siblings, which is exactly what + expresses, and the alternatives are worse here. A gap on the
   nav would make the nav a grid or flex container, and a stretched single row would then resize
   the one group every app has today. A margin on every group would need a :first-child to undo
   it, which is a positional selector where a sibling one says the thing directly. With one group
   neither rule matches at all, so the flat sidebar is untouched to the pixel.

   SCOPED TO THE SIDEBAR, and that scope is load-bearing. In header placement the nav is a flex
   ROW (below), where margin-block-start is a CROSS-axis margin — never collapsed, applied to a
   flex item — so an unscoped rule would push every group after the first down by 1rem and grow
   the sticky header with it. The mobile drawer is the same aside carrying the same marker, so it
   keeps this rule, which is correct: the drawer stacks. */
[data-terp="appshell-sidebar"] [data-terp="appshell-nav-group"] + [data-terp="appshell-nav-group"] {
  margin-block-start: var(--space-4);
}
/* The group label. Not a heading element — see the AppShell render for why the outline is the
   binding constraint and why axe cannot see it.

   The horizontal padding matches the nav link's own (var(--space-3)), so the label sits on the
   same left edge as the icons under it rather than floating in the rail's gutter.

   letter-spacing comes from the published scale rather than a bare literal, and this is the rule
   the scale was waiting for: tokens.guard.test.ts records --font-letter-spacing-wide as unread
   with the comment "for the uppercase-label treatment nothing in the package uses". This is that
   treatment, so the token gets its first reader and leaves the unread list. font-weight is our
   own choice and not inherited from the login separator, which declares none — a group label
   competing with the links under it needs the weight to read as a header rather than as a
   disabled item. */
[data-terp="appshell-nav-group-label"] {
  display: block;
  padding: var(--space-1) var(--space-3);
  font-size: var(--font-size-xs);
  font-weight: var(--font-weight-semibold);
  letter-spacing: var(--font-letter-spacing-wide);
  text-transform: uppercase;
  color: var(--color-sidebar-muted);
}
/* Sidebar navigation links, and this is the rule the whole shell migration was for. The
   geometry used to be NAV_LINK_STYLE, a CSSProperties object exported from AppShell for
   every router's link renderer to spread — so an app could not restyle a nav link at all
   (a style attribute outranks any author rule in any layer) and every stack duplicated the
   spread. The selector already existed here for the transition and the hover; it carries
   the resting look now, so the exported constants and the two style parameters are gone.

   The selector deliberately stays a descendant of the nav rather than gaining a marker of
   its own: the link element belongs to the caller's router, not to the shell, so there is
   no element here to stamp. */
[data-terp="appshell-nav"] a {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  padding: var(--space-2) var(--space-3);
  border-radius: var(--radius-nav);
  color: var(--color-sidebar-muted);
  font-size: var(--font-size-sm);
  font-weight: var(--font-weight-medium);
  text-decoration: none;
  white-space: nowrap;
  overflow: hidden;
  box-sizing: border-box;
  min-height: 2.25rem;
  transition:
    background-color var(--motion-duration-fast) var(--motion-easing-standard),
    color var(--motion-duration-fast) var(--motion-easing-standard);
}
/* The collapsed rail's link geometry: one centred fixed-size icon in the content track.
   (0,3,1) against the base's (0,1,1), so it wins on specificity with no source-order
   dependency. */
[data-terp="appshell-sidebar"][data-collapsed="true"] [data-terp="appshell-nav"] a {
  justify-content: center;
  gap: 0;
  padding: var(--space-2);
  width: 100%;
}
[data-terp="appshell-nav-label"] {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
/* Visually hidden, one rule. One is the skip link, which is the whole point of
   the block for it: hidden at rest and un-hidden by a rule in terp.state. Two are the drawer's
   focus sentinels, which
   must stay focusable and so cannot be display: none. Two are a figure's words for what its
   colours and its sparkline show (see Stat): read out, never drawn. The rest are the brand title
   and the nav labels in the icon rail, which were a style-object TERNARY before this —
   the component picked between two objects per render, and the collapsed branch was
   painted by nothing, because the rail state was internal and no specimen could reach it.
   That is what defaultCollapsed is for.

   Every element named here is a block or an inline box, never a table: a table's width and
   height are minimums, so this rule cannot shrink one. A chart's data table is hidden through
   its wrapper for that reason. Marked on the table itself, it kept its full size, hung below the
   chart, stretched the document, and a page whose content fitted could scroll, carrying the
   shell's sticky sidebar away with it. */
[data-terp="appshell-skip-link"],
[data-terp="drawer-focus-start"],
[data-terp="drawer-focus-end"],
[data-terp="stat-sentiment"],
[data-terp="stat-trend-data"],
[data-terp="chart-table"],
[data-terp="status-history-data"],
[data-terp="breadcrumbs-pending-text"],
[data-terp="page-header"][data-title-hidden],
[data-terp="appshell-sidebar"][data-collapsed="true"] [data-terp="appshell-brand-title"],
[data-terp="appshell-sidebar"][data-collapsed="true"] [data-terp="appshell-nav-label"],
[data-terp="appshell-sidebar"][data-collapsed="true"] [data-terp="appshell-nav-group-label"] {
  position: absolute;
  width: 1px;
  height: 1px;
  padding: 0;
  margin: -1px;
  overflow: hidden;
  clip: rect(0 0 0 0);
  white-space: nowrap;
  border: 0;
}
[data-terp="appshell-column"] {
  display: flex;
  flex-direction: column;
  flex-grow: 1;
  min-width: 0;
}
/* The header's INLINE padding is the content column's gutter, and it is a shared measure
   rather than a value this rule is free to pick. Four boxes have to start on the same
   vertical line — this header, appshell-main, appshell-footer, and the band the page header
   renders, which reaches the column's edge by reading the same value as a negative margin.

   It was var(--space-4) here against var(--space-6) on main and on the footer, which put
   the breadcrumb trail 0.5rem right of the header's own toggle on every desktop shell and
   lined it up with nothing: two of the three boxes already agreed and the header was the
   outlier. Not a clean indent either, which is why it read as broken rather than deliberate
   — the toggle is a 2.25rem box centring a 1em glyph at font-size-sm, so its BOX sat 8px
   left of the trail while its GLYPH sat 3px right of it. On mobile it happened to be
   correct, because main stepped down to var(--space-4) and met the header's fixed value by
   accident.

   Every reader now names --shell-gutter and the variant moves the value once, at the remap
   above. That is a published contract token rather than a private property because
   tokens.guard.test.ts refuses a fallback-less var() against anything tokens.css does not
   declare — and a shell measure an app may want to move is what ADR 0097 §1 says a contract
   token is for.

   The BLOCK padding is ZERO, and that is what makes --shell-header-height mean anything. It
   was var(--space-2) under the min-height floor and the floor never once applied: this header
   ALWAYS carries a control — the sidebar toggle, the theme and language triggers — and a
   control is --density-control-min-height, 2.25rem. 36px of control plus 8px of padding plus
   the 1px border is 53px against a floor of 48, so the token an app reads to line its own
   chrome up with this header was 5px short of the header itself, and the page band below
   (which reads the same token, and carries a control only on a page that has actions) was 48px
   on some pages and 53px on others. Measured, both of them, in the workbench.

   Zero rather than a step, and the step is what the first attempt used: var(--space-1) leaves
   a 39px content box, which clears the 2.25rem control and NOT the 2.75rem one the package
   also ships (Button size="lg" is --density-control-min-height plus --space-2). Measured: a
   band whose action button was large came out at 53px again — the same defect, on a legal
   composition, four pixels of padding away. At zero the content box is the floor less its
   border, 47px, which clears every control this package has; the row centres its content, so
   a 36px control sits with 5.5px above and below it either way and nothing about the ordinary
   band moves.

   What zero costs is the WRAPPED row's breathing room, and the row gap is what pays for it:
   a band that wraps grows past the floor and its two lines stay var(--space-2) apart, but the
   first line now starts at the border. That is the trade — a rare row a little tight against
   its edge, against a common row whose height depended on which control the page happened to
   put in it.

   A headroom argument rather than a proof, so it is pinned where a resolved height can be read
   instead of inferred: the workbench's computed lane asserts both chrome rows come out at
   --shell-header-height with no control, with the default one, and with the largest one the
   package ships.

   Not solved by raising the token instead, which was the other candidate. 3rem is published
   geometry an app can already move from its own theme.css, and a consumer reading it to
   offset something against this header is entitled to the number being true — so the fix is
   to make the header the height it claims, not to redefine the claim around the padding.

   No backticks anywhere above, and that is not a style preference: one here terminates
   TERP_STYLES_CSS and the parse then fails somewhere else entirely with "try inserting a
   semicolon". This comment cost that mistake once too, which is twice in one sheet. */
[data-terp="appshell-header"] {
  position: sticky;
  top: 0;
  z-index: var(--z-index-sticky);
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-3);
  padding: var(--space-0) var(--shell-gutter);
  min-height: var(--shell-header-height);
  box-sizing: border-box;
  background: var(--color-bg-surface);
  border-block-end: var(--border-width-thin) solid var(--color-border-subtle);
}
[data-terp="appshell-header-group"] {
  display: flex;
  align-items: center;
  gap: var(--space-2);
}
/* The shell's two toggles: the header's sidebar control and the drawer's close button.
   Both already wore the shared iconbutton marker and overrode every one of that marker's
   would-be declarations from toggleStyle, which is what kept the shared hover rule
   shouting — a style attribute outranks any author rule in any layer, so
   [data-terp="iconbutton"]:hover needed !important on background and colour to reach
   these two elements and only these two. They are the last such consumers, so those two
   escalations retire here.
   Reached structurally rather than by a marker of their own, the combobox-clear-button
   precedent: each is an icon button and the only thing distinguishing it is where it
   sits. The typography was CONTROL_TEXT_STYLE, whose only consumer this was — the module
   is deleted with it. */
[data-terp="appshell-header"] > [data-terp="iconbutton"],
[data-terp="appshell-brand-row"] > [data-terp="iconbutton"] {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 2.25rem;
  height: 2.25rem;
  padding: 0;
  color: var(--color-neutral-700);
  background: transparent;
  border: var(--border-width-thin) solid transparent;
  border-radius: var(--radius-control);
  cursor: pointer;
  font-family: var(--font-family-sans);
  font-size: var(--font-size-sm);
  font-weight: var(--font-weight-normal);
  line-height: 1.25;
}
/* The drawer's close button sits INSIDE the sidebar, so its INK comes from the sidebar family
   and not from the header toggle's neutral. Everything else it shares with the toggle above —
   both are icon buttons in shell chrome, and only the colour depends on which chrome.
   Wiring the sidebar family without this left two adjacent controls in the same drawer on two
   different ramps: in dark a nav link hovering to #334155 beside a close button hovering to
   #263449, and in contrast a blue wash beside a grey one.
   An override, NOT a split of the rule above. Splitting it was the first attempt and it moved
   the shared declarations into this selector, so the header toggle lost its background, border,
   radius, cursor and type — visible immediately as ~1,160 repainted pixels on every shell
   specimen, which is how a one-line edit to a grouped selector announces itself. */
[data-terp="appshell-brand-row"] > [data-terp="iconbutton"] {
  color: var(--color-sidebar-muted);
}
/* Main, the footer and the page band all read the same gutter as the header — see that rule
   for why they are one measure. The mobile override this pair used to carry is gone into the
   remap: --shell-gutter is 1.5rem on desktop and 1rem on a phone, which is exactly what main's
   two rules computed, so main does not move and it has one owner instead of two.

   THE FOOTER DOES MOVE, and it is the one thing here that is a change rather than a
   refactor. It carried var(--space-6) with no mobile override, so its inline padding stayed
   1.5rem at every width while main stepped down to 1rem beside it; reading the gutter now
   tightens it to 1rem on a phone, 8px left of where it was. That is the point of the measure
   rather than a casualty of it — a footer indented past the content above it was the same
   disagreement this token exists to end — but no baseline covers it, because the 420x900
   phone specimens put the footer below the fold. Stated here because it is invisible to the
   lanes and would otherwise read as an accident to whoever finds it. */
[data-terp="appshell-main"] {
  flex-grow: 1;
  padding: var(--shell-gutter);
  min-width: 0;
}
[data-terp="appshell-footer"] {
  padding: var(--space-3) var(--shell-gutter);
  border-block-start: var(--border-width-thin) solid var(--color-border-subtle);
  color: var(--color-fg-subtle);
  font-size: var(--font-size-xs);
}
/* The header placement (ADR 0098 §8): the nav moves into the header and the sidebar is not
   rendered at all. Three rules, and the attribute is stamped only on desktop and only when the
   prop asked for it, so none of them needs a [data-variant] guard and no existing shell is in
   scope of any of them.

   The header BECOMES the sidebar surface, which is one declaration doing the work of six.
   Every part of the navigation — the brand, its title, the resting link, the hover wash, the
   active link — already reads --color-sidebar-*, so moving the surface carries the whole family
   with it and not one property is overridden here. It is also the only reading that survives
   theming: an app that paints its sidebar navy gets a navy header with the same legible ink,
   where per-property overrides would have given it navy ink on a white header. The declared
   sidebar pairings are therefore still exactly the pairings in play and the contrast gate needs
   nothing new — which is the check that the mechanism is right rather than merely short.

   In the shipped themes this moves almost nothing: --color-sidebar-bg equals
   --color-neutral-0 in four of the five, and in light it is the same #f8fafc the sidebar
   already uses. The rule is load-bearing for an app's theme, not for ours. */
[data-terp="appshell"][data-nav-placement="header"] [data-terp="appshell-header"] {
  background: var(--color-sidebar-bg);
  border-block-end-color: var(--color-sidebar-border);
}
/* The list turns horizontal. Flex rather than a row of grid columns, because the header is
   already a wrapping row: a nav with more items than fit takes a second line and the header
   grows, instead of overflowing to somewhere no pointer can reach. */
[data-terp="appshell"][data-nav-placement="header"] [data-terp="appshell-nav-list"] {
  display: flex;
  flex-wrap: wrap;
}
/* The nav keeps its flex-grow from the sidebar rule, which here takes the slack between the
   brand and the header group and pins the controls right with no margin of its own.
   overflow is a FIX rather than a reset: the sidebar's nav is a vertical scroll container, and
   a computed overflow-y of auto forces overflow-x to auto as well, so in a header — where the
   box is exactly one link tall — a focused link's 2px outline and 3px ring would be clipped on
   both edges by a scroller that can never scroll. */
[data-terp="appshell"][data-nav-placement="header"] [data-terp="appshell-nav"] {
  overflow: visible;
  /* The groups are a ROW here, not a column. Without this each group wrapper is a block and a
     two-group header renders one stacked list per group — a nav placed in the header to avoid
     permanent chrome, growing the header instead.

     The row lives on the NAV rather than on the wrappers because the wrappers are what has to
     line up, and it is why the stacking margin above is scoped away from this placement: a
     block-start margin on a flex item is a cross-axis margin and is never collapsed.

     With one group this changes nothing measurable. The single wrapper becomes a flex item
     sized to its content instead of a full-width block, and its list is laid out from the same
     left edge either way; the existing app-shell-header-nav baseline is what says so. */
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-5);
}
/* A group in the header: its label sits beside its links rather than above them, since a header
   row has no second line to put it on. The gap is the label-to-list separation and nothing
   else — the list keeps its own var(--space-1) between links. */
[data-terp="appshell"][data-nav-placement="header"] [data-terp="appshell-nav-group"] {
  display: flex;
  align-items: center;
  gap: var(--space-2);
}
/* The label's block padding is the sidebar's, where it separates the label from the links BELOW
   it. In a row that padding is on the wrong axis: it adds to the group gap and pushes the label
   off the links' centre line. Zeroed to the inline axis only, so the label keeps the horizontal
   rhythm and loses the vertical. */
[data-terp="appshell"][data-nav-placement="header"] [data-terp="appshell-nav-group-label"] {
  padding-block: 0;
}

/* The page frame ----------------------------------------------------------- */
/* Every routed view is this shape: one header carrying the breadcrumb trail (when
   there is a path back up) and the title row, then the body. HubPage, OverviewPage
   and DetailPage are all this frame with a different trail.

   The header is a <header> ELEMENT and Page has to keep it one, which is a
   constraint this sheet cannot express and the component records at the site: the
   layout contract's runtime slot check reads article.children and drops the header
   by TAG NAME, so re-rendering it as a marked <div> would put it back into the body
   set and fail every governed OverviewPage and DetailPage closed. Marking it is
   additive; retagging it is not. The body likewise takes no wrapper — not even a
   display: contents one, since that check is a DOM traversal and would see the node
   whether or not it generates a box.

   align-content: start is what keeps the rows at the top of a page taller than its
   content — the loading and error frames, where the body is one small block. With
   the default the two rows would spread to fill the height. It needs something to
   stretch the article before it is observable at all, which is why page-loading and
   page-error render inside a grid box rather than a plain tall div.

   --page-section-gap is the room between SECTIONS (ADR 0174). Its default is one step
   wider than the gap inside a section: --space-6 against the --space-4 a grid and a hub's cards keep between the blocks of a
   section. At one shared --space-4, a row of cards was as far from
   the table under it as the cards were from each other, so nothing said where a section
   ended. Two rules below cancel or repeat this value and name the same token: the summary
   band's flush margin and the sequence bar's room above it. */
[data-terp="page"] {
  display: grid;
  grid-template-columns: minmax(0, 1fr);
  gap: var(--page-section-gap);
  align-content: start;
  min-width: 0;
}
/* The narrow frame: a form or a settings screen, capped header and all.
   32rem is not a new number. It is what the packaged create screens declared by hand before they
   moved onto this frame, and what ProfileView's card carries, which 4b already named as a page
   measure wearing a card's clothes.
   max-width on the ARTICLE, not width on its children, which is the opposite of the shell's
   content measure one rule above. Two reasons. The header is meant to be capped here — a Save
   button a screen-width from its field is worse than one over it — so there is nothing to
   exempt and no :not() to write. And capping the article composes with the shell measure by
   construction instead of competing with it: the article is already at most the shell's measure,
   and this takes it narrower still. */
[data-terp="page"][data-measure="narrow"] {
  max-width: 32rem;
}
/* A direct rule separates two sections. Count its surrounding whitespace
   once, while keeping more room than the gap between controls in a group. */
[data-terp="page"] > [data-terp="divider"]:not([data-orientation="vertical"]) {
  margin-block: calc(var(--page-section-gap) / -3);
  background: var(--color-border-default);
}
/* Keep an opening sentence with its heading. Lists and cards keep the full
   section gap, as do the controls following the introduction. */
[data-terp="page"] > [data-terp="page-header"] + [data-terp="text"] {
  margin-block-start: calc(var(--page-section-gap) / -2);
}
/* A plain form gets one continuous reading surface. Forms made of their own
   cards already have boundaries and keep their chosen treatment. */
[data-terp="page"][data-measure="narrow"] > form[data-terp="stack"]:has(> [data-terp="field"]):not(:has(> [data-terp="card"])) {
  background: var(--color-bg-surface);
  border: var(--border-width-thin) solid var(--color-border-subtle);
  border-radius: var(--radius-container);
  box-shadow: var(--shadow-surface);
  box-sizing: border-box;
  min-width: 0;
}
[data-terp="page"][data-measure="narrow"] > form[data-terp="stack"]:has(> [data-terp="field"]):not([data-padding], :has(> [data-terp="card"])) {
  padding: min(var(--shell-gutter), var(--space-5));
}
/* The page band (ADR 0097 §2, amended by building it).

   ONE row, and the row IS the title. The frame used to spend two: a crumb row with a 2rem
   floor, then an h1 row at font-size-xl. Those two rows said the same thing twice, and the
   duplication was in the component rather than in the eye of a reviewer — Page built its
   trail as [...breadcrumbs, { label: title }] and then rendered <h1>{title}</h1>, so every
   DetailPage in every app printed its own name as the leaf crumb and again 24px below it.
   Removing one of the two was therefore the whole design question, and the answer is that
   the TRAIL survives: it carries the path back up, which an h1 cannot, and its leaf is a
   heading, which a crumb need not be. So the leaf is the h1 (see page-title below) and the
   band is the trail with the page's badges, its lead line and its actions on the same line.

   The title defaults to xl. A house style can choose a different size with
   --page-title-size. In a narrow header the parent link sits above that same h1,
   so both labels stay readable and the title still appears only once.

   align-items: center rather than baseline, because the row mixes a heading, pill badges and
   a button cluster: baseline alignment lines up the text and leaves the pills sitting low.

   A WRAPPING FLEX LINE, and this is the third shape the band has had. It was a wrapping flex
   row first; ADR 0135 made it a grid of named areas, because a source-ordered wrap could not
   keep the meta group and the cluster as two groups and justify-content: space-between spread
   a wrapped cluster across the width. Both objections are answered here without areas:
   order puts the cluster straight after the trail and the meta group after both, and the
   cluster is ONE item pushed to the end by margin-inline-start: auto, so no free space is ever
   distributed among buttons.

   What areas could not do is the reason for the change. "Beside the trail if it fits, under it
   if not" is a question about content, and a grid template answers it per viewport: above the
   first cutover the cluster stayed beside the trail however wide it was -- squeezing the trail
   to nothing, and with enough actions running past the window's edge -- and below it the
   cluster took a row of its own even when a single button would have fitted beside a short
   title. Reported on exactly the pages that have one action and one crumb: an overview's "New"
   button sitting alone under its title on a phone. On a phone the cluster shares the line
   when it fits. On a desk the trail can also wrap inside its own column. */
[data-terp="page-header"] {
  container-type: inline-size;
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: var(--space-2) var(--space-4);
  min-width: 0;
}
/* WHICH meta decides whether it shows, not whether there is any. Badges show at every width.
   A lead line shows only above the SECOND cutover (see page-description below), so a band
   whose only meta is a lead line has nothing to put on its meta line anywhere beneath it -- and
   an empty flex item with a full-width basis is still a line, with the band's gap above it.
   Page stamps the kind (data-has-meta="badges" or "description"), and the description-only
   group is out of flow until the correction at the second cutover brings it back: the same
   mobile-first shape the lead line itself is written in. */
[data-terp="page-header"][data-has-meta="description"] [data-terp="page-meta"] {
  display: none;
}
@media ${ROOMY_VIEWPORT_QUERY} {
  [data-terp="page-header"][data-has-meta="description"] [data-terp="page-meta"] {
    display: flex;
  }
}
/* Below the first cutover the trail keeps the leaf and one ancestor: every crumb carries
   min-width: 0 and an ellipsis while the separators are flex: 0 0 auto, so a trail with no
   room does not degrade to short labels -- it degrades to a row of bare chevrons with the h1
   among the casualties. Measured at 360px on a six-crumb page: six labels under 8px and no
   page title on screen at all. Dropping the ancestors takes their separators with them, which
   is the only degradation here that leaves something readable. */
@media ${NARROW_VIEWPORT} {
  [data-terp="breadcrumbs"] li:not(:last-child):not(:nth-last-child(2)) {
    display: none;
  }
  [data-terp="breadcrumbs"]:not(:has(h1)) li:nth-last-child(2):not(:first-child)::before {
    content: "…";
    margin-inline-end: var(--space-2);
    color: var(--color-fg-muted);
  }
}
/* The band's left group, and it generates NO box. The trail and the meta group have to be
   items of the band itself -- the trail shares a line with the cluster and the meta group
   takes one of its own -- and a wrapper that boxed them would make them one item.
   display: contents keeps the marker for the scanner and for anything reading the DOM. */
[data-terp="page-heading"] {
  display: contents;
}
/* The trail grows into whatever space the actions leave. It lives inside
   page-heading, whose display: contents removes the box but keeps the node. */
[data-terp="page-header"] [data-terp="breadcrumbs"] {
  order: 1;
  flex: 1 1 auto;
  min-width: 0;
}
/* Align the group without changing focus order. Narrow bands keep the
   full-width primary action and wrapping rules below. */
@container not ${NARROW_VIEWPORT} {
  [data-terp="page-header"][data-action-align="near"] [data-terp="breadcrumbs"] {
    flex: 0 1 auto;
  }
  [data-terp="page-header"][data-action-align="near"] > [data-terp="page-actions"],
  [data-terp="page-header"][data-action-align="below"] > [data-terp="page-actions"] {
    margin-inline-start: 0;
    justify-content: flex-start;
  }
  [data-terp="page-header"][data-action-align="below"] > [data-terp="page-actions"] {
    flex-basis: 100%;
  }
}
/* The cluster: one item, pushed to the line's end. It may shrink to the line it is on, and
   min-width: 0 is what lets it -- a flex item's automatic minimum is its content's, so a
   cluster wider than the window would otherwise refuse to shrink and run off the edge. Shrunk,
   its own flex-wrap (see page-actions) breaks its buttons onto further lines. */
[data-terp="page-header"] > [data-terp="page-actions"] {
  order: 2;
  flex: 0 1 auto;
  min-width: 0;
  margin-inline-start: auto;
}
/* Badges and the lead line, grouped as one item with a full-line basis, so they always take a
   line of their own under the trail and the cluster rather than competing with either. */
[data-terp="page-meta"] {
  order: 3;
  flex: 1 1 100%;
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: var(--space-2) var(--space-3);
  min-width: 0;
}
/* The lead line is desktop-only, and it is written as the correction rather than the rule:
   hidden at every width, shown again above the SECOND cutover. Mobile-first in the literal
   sense, and it is what lets the three regions come out of two queries (see ./breakpoints) —
   the middle region is simply the width at which this correction has not applied yet.

   A sentence about the page is the first thing to go when the band is short of room: the
   trail says where you are and the cluster says what you can do, and neither has a smaller
   form that still works. */
[data-terp="page-description"] {
  display: none;
}
@media ${ROOMY_VIEWPORT_QUERY} {
  [data-terp="page-description"] {
    display: block;
  }
}
/* The single h1 of the view, and now also the trail's current crumb: one node instead of two
   copies of one string. margin: 0 is load-bearing twice over — the browser default h1 margin
   would fight the band's own gap, and an h1 inside the trail's <li> would otherwise break the
   row. font-size is declared rather than inherited because the UA sheet sets h1 { font-size:
   2em } ON the element, and a declaration on the element beats an inherited value however
   specific the ancestor rule is: without this the leaf renders at twice the trail.

   The title has a size of its own. It shares the trail's line-height ratio while
   the labels are inline and uses tighter leading when it wraps below its parent. */
[data-terp="page-title"] {
  margin: 0;
  font-family: var(--font-family-heading);
  font-size: var(--page-title-size);
  font-weight: var(--font-weight-heading);
  letter-spacing: 0;
  color: var(--color-fg-default);
}
/* The heading and the links can have very different faces and sizes. Align the
   text on a shared baseline in a wide trail. Each chevron stays with its link. */
[data-terp="page-header"] [data-terp="breadcrumbs"] ol {
  align-items: baseline;
}
/* Reserve at least half the wide header for context. Let whole crumbs move
   together and a long title wrap before abbreviating every link or pushing
   the actions between the title and its description. */
@container not ${NARROW_VIEWPORT} {
  [data-terp="page-header"] [data-terp="breadcrumbs"] {
    flex-basis: 50%;
  }
  [data-terp="page-header"] > [data-terp="page-actions"] {
    align-self: flex-start;
  }
  [data-terp="page-header"] [data-terp="breadcrumbs"] ol {
    flex-wrap: wrap;
    row-gap: var(--space-1);
  }
  [data-terp="page-header"] [data-terp="breadcrumbs"] li {
    max-width: 100%;
  }
  [data-terp="page-header"] [data-terp="breadcrumbs"] li > h1 {
    white-space: normal;
    text-wrap: balance;
    overflow-wrap: anywhere;
  }
}
/* A capped form has the same constraints as a phone even on a wide screen.
   Only change the page trail here. Standalone Breadcrumbs keep their own layout. */
@container ${NARROW_VIEWPORT} {
  [data-terp="page-header"] [data-terp="breadcrumbs"] ol {
    display: grid;
    grid-template-columns: minmax(0, 1fr);
    gap: var(--space-1);
  }
  [data-terp="page-header"] [data-terp="breadcrumbs"] li:not(:last-child):not(:nth-last-child(2)),
  [data-terp="page-header"] [data-terp="breadcrumbs-separator"] {
    display: none;
  }
  /* A single ancestor reads as a back action on a narrow trail. */
  [data-terp="page-header"] [data-terp="breadcrumbs"] a::before {
    content: "";
    display: inline-block;
    width: 0.42em;
    height: 0.42em;
    border-inline-start: var(--border-width-base) solid currentColor;
    border-block-end: var(--border-width-base) solid currentColor;
    transform: rotate(45deg);
    vertical-align: 0.07em;
    margin-inline: var(--space-1) var(--space-2);
  }
  [data-terp="page-header"] [data-terp="breadcrumbs"] a:dir(rtl)::before {
    transform: rotate(-45deg);
  }
  [data-terp="page-header"] [data-terp="breadcrumbs"] li > :is(a, h1) {
    white-space: normal;
    overflow-wrap: anywhere;
    overflow: visible;
  }
  [data-terp="page-header"] li + li > [data-terp="page-title"] {
    line-height: var(--font-line-height-tight);
  }
  /* A parent and title get the full measure. A lone short title can still
     share its line with an action. Give it the spare room on a shared line,
     letting the actions grow to the full width when they wrap. */
  [data-terp="page-header"] [data-terp="breadcrumbs"] {
    flex-grow: 999;
  }
  [data-terp="page-header"] [data-terp="breadcrumbs"]:has(li + li) {
    flex-basis: 100%;
  }
  /* Keep the badge or record description with the title, above the buttons. */
  [data-terp="page"] > [data-terp="page-header"]:has([data-terp="breadcrumbs"] li + li) [data-terp="page-meta"] {
    order: 1;
    margin-block-start: 0;
    padding-block-end: 0;
  }
  [data-terp="page-header"]:has([data-terp="breadcrumbs"] li + li) > [data-terp="page-actions"] {
    margin-block-start: var(--space-2);
  }
  [data-terp="page-header"] > [data-terp="page-actions"],
  [data-terp="page-header"] > [data-terp="page-actions"] > [data-terp="page-actions"] {
    flex-grow: 1;
    min-width: 0;
  }
  /* Supporting actions can collapse to just an icon. Keep those and the
     overflow trigger compact while the labelled buttons share the row. */
  [data-terp="page-header"] [data-terp="page-actions"] > [data-terp="button"]:not([aria-label]:has(> [data-terp="button-icon"])) {
    flex: 1 1 0;
    min-inline-size: fit-content;
  }
}
/* Status pills next to the title. A row of its own so a page passing several keeps them
   together when the band wraps, rather than letting one pill orphan onto the second line. */
[data-terp="page-badges"] {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: var(--space-1);
  min-width: 0;
}
/* The lead line: one short sentence about the page, truncated rather than wrapped, because
   the band has a height and prose that wraps would set it. A page whose explanation does not
   fit on one line is describing its body, and that belongs in the body.

   Zero basis for the same reason the heading has one, one level in: nowrap makes this box's
   max-content the whole unwrapped sentence, so an auto basis breaks the heading's line before
   any of the three declarations below get a chance to run. The truncation is only reachable
   from a line the box actually shares. */
[data-terp="page-description"] {
  margin: 0;
  flex: 1 1 0;
  min-width: 0;
  color: var(--color-fg-muted);
  font-size: var(--font-size-sm);
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
}
/* A detail description can carry a record reference, address or location. Keep it readable
   on phones even when shorter overview introductions collapse. */
@media ${MEDIUM_VIEWPORT} {
  [data-terp="page-header"][data-record-context] [data-terp="page-meta"] {
    display: flex;
  }
  [data-terp="page-header"][data-record-context] [data-terp="page-description"] {
    display: block;
    flex-basis: 100%;
    white-space: normal;
    overflow-wrap: anywhere;
  }
}
/* The band's CHROME, which needs no shell above it and so is not gated on one. Its height
   and its border are what make the row a band rather than a title line, and they are correct
   wherever Page renders — the workbench's specimen cards and the unit tests included.

   box-sizing: border-box so the floor counts the padding, matching appshell-header, whose
   height this is reading. Without it the two are a padding apart.

   ONE calc((var(--shell-header-height) - 1px - var(--density-control-min-height)) / 2), spent at the edges and between lines alike. Every line of the band is at least a
   control tall (the rule after this one), and the inset is what the header height leaves around
   one control, halved: (48px - 1px rule - 36px) / 2 = 5.5px at comfortable density. So a band
   of one line is inset + control + inset + rule = the header's 48px exactly, and every line it
   adds is a control and one more inset -- the second line as far from the first as the first is
   from the border. The two shapes before this each got half of that wrong: content-sized lines
   with 4px of padding crammed a multi-line band against its border, and lines a full 47px tall
   each stacked their centring space where two met, about 26px between the trail and the badges
   against 13px from the border.

   On EVERY chrome band rather than on the kinds known to be multi-line, which is what the flex
   line changed: whether the cluster wraps depends on its content, and no selector can see that
   it did. Spent everywhere, a band that wraps for any reason gets the same inset, and a band
   that does not is the 48px it always was. The one price is the large control: 2.75rem plus the
   inset either side is 56px, so a band carrying a size="lg" button grows by 8px, where the
   zero padding this replaces held it at 48. A band's own actions are default size, and a page
   that chooses a large one has chosen a taller band.

   :not([data-measure="narrow"]) because a form is capped WITH its header (ADR 0098 §3) — a
   Save button a screen-width from its field is worse than one over it — so a form gets the
   band with no chrome at all: a title row, which is what it wants.

   padding-BLOCK only. The inline gutter belongs to the bleed below, because standalone there
   is nothing to bleed into and an inline pad with no negative margin would inset the band's
   content from the body beneath it for no reason. The inset is written out rather than named:
   a custom property declared here is one the token sheet does not publish, which
   tokens.guard.test.ts refuses. */
[data-terp="page"]:not([data-measure="narrow"]) > [data-terp="page-header"] {
  padding-block: calc((var(--shell-header-height) - 1px - var(--density-control-min-height)) / 2);
  row-gap: calc((var(--shell-header-height) - 1px - var(--density-control-min-height)) / 2);
  min-height: var(--shell-header-height);
  box-sizing: border-box;
  border-block-end: var(--border-width-thin) solid var(--color-border-subtle);
}
/* The trail's line and the cluster's are at least a control tall, so the trail alone is the
   same height as a line holding the cluster, and centres in it. The trail's own list is centred
   inside it by making the nav a flex box here; outside the band a trail is just the list. */
[data-terp="page"]:not([data-measure="narrow"]) > [data-terp="page-header"] [data-terp="breadcrumbs"],
[data-terp="page"]:not([data-measure="narrow"]) > [data-terp="page-header"] > [data-terp="page-actions"] {
  min-height: var(--density-control-min-height);
}
/* The meta line -- badges, the lead sentence -- is not a control's line. It takes its own height
   and sits directly under the line above it, the band's gap cancelled, and keeps one inset under
   it: with the band's inset that is the room the title has above its ink, so the band reads as a
   title and its subtitle and neither hugs a border. As a control-tall line of its own, the lead
   sentence sat 42px under a 14px title, in a band nearly twice the header's height. */
[data-terp="page"]:not([data-measure="narrow"]) > [data-terp="page-header"] [data-terp="page-meta"] {
  margin-block-start: calc((var(--shell-header-height) - 1px - var(--density-control-min-height)) / -2);
  padding-block-end: max(0px, calc((var(--shell-header-height) - 1px - var(--density-control-min-height)) / 2));
}
[data-terp="page"]:not([data-measure="narrow"]) > [data-terp="page-header"] [data-terp="breadcrumbs"] {
  display: flex;
  align-items: center;
}
/* Inside the shell, align the breadcrumb and actions with the main content gutter.
   With equal insets a single control line fills the header height in either density. */
[data-terp="appshell-main"]
  > [data-terp="page"]:not([data-measure="narrow"])
  > [data-terp="page-header"] {
  margin: calc(-1 * var(--shell-gutter)) calc(-1 * var(--shell-gutter)) 0;
  padding-inline: var(--shell-gutter);
  border-block-end: 0;
  padding-block: max(0px, calc((var(--shell-header-height) - var(--density-control-min-height)) / 2));
  row-gap: var(--space-1);
}
[data-terp="appshell-main"] > [data-terp="page"]:not([data-measure="narrow"]) > [data-terp="page-header"] [data-terp="page-meta"] {
  margin-block-start: 0;
  padding-block-end: 0;
}
/* Give the page name the same breathing room as the side gutter. The
   workspace still needs its full canvas height and existing header inset. */
[data-terp="appshell-main"] > [data-terp="page"]:not([data-measure="narrow"], [data-fill="workspace"]) > [data-terp="page-header"] {
  margin-block-start: calc(-1 * var(--space-1));
}
/* Summary figures share the page ground. The published background role remains available to
   house styles. The strip fits its contents and aligns with the title and table. */
[data-terp="page-summary"] {
  display: flex;
  flex-wrap: wrap;
  align-items: flex-start;
  gap: var(--space-4) var(--space-6);
  min-width: 0;
  padding: var(--space-2) var(--space-4);
  box-sizing: border-box;
  border-radius: var(--radius-container);
  background: var(--color-bg-summary);
  color: var(--color-fg-default);
}
[data-terp="page-summary"] > [data-terp="stat-group"] {
  flex: 999 1 24rem;
}
[data-terp="page-summary"] > [data-terp="stat"] {
  flex: 1 1 14rem;
  max-inline-size: 22rem;
  padding: 0;
}
[data-terp="page-summary"] > [data-terp="text"] {
  flex: 1 1 100%;
}
[data-terp="appshell-main"]
  > [data-terp="page"]:not([data-measure="narrow"])
  > [data-terp="page-summary"] {
  /* A unitless zero in either token must not invalidate the other axis. */
  margin-block-start: calc(-1 * var(--page-section-gap));
  margin-inline: calc(-1 * var(--shell-gutter));
  padding-inline: var(--shell-gutter);
  border-radius: 0;
}
/* The content measure, and the subheader band, which are ONE declaration rather than two
   features (ADR 0097 §2). A full-width band only means anything once the column beside it is
   constrained, and constraining the column is what leaves the header spanning the full track.

   No new element and no portal, and both were considered rather than assumed. A wrapper
   around the body — display: contents included — becomes the sole child of article.children
   and fails every governed page closed, because that slot check is a DOM traversal and sees
   the node whether or not it generates a box. A portal leaves no node and survives that, but
   createPortal needs a container that exists when the child renders and the shell can only
   publish one through state: first commit local, second commit in the band, a one-frame jump
   on every navigation traded for nothing.

   Neither is needed, because [data-terp="page"] is ALREADY a single-column grid. The header
   keeps the track; every other child takes the measure. So the band is the header that was
   always there.

   The exemption is keyed on the page-header MARKER rather than on the header TAG, and that
   distinction is a fix rather than a detail. A :not(header) exempts every <header> that happens
   to be a direct child, so a bespoke screen writing
   <Page><header>section head</header><DataView/></Page> — legal, since the plain Page is
   deliberately unconstrained by the layout contract — would get a second full-width band it
   never asked for, silently. The frame's own header is the only thing meant to span the track,
   and the marker says so. (The layout contract's runtime check still drops the header by TAG
   name, because that check runs where no marker is guaranteed; the two mechanisms answer
   different questions and only this one is a style.) The summary band is the frame's too, and
   spans the track for the same reason; a selector list inside the one :not() counts as its
   most specific argument, so naming it leaves the weight below where it was.

   And no backticks in this block, which is not a style note: a backtick here TERMINATES
   TERP_STYLES_CSS and the parse fails somewhere else entirely with "try inserting a
   semicolon". This comment cost that mistake once while being written.

   Gated on an attribute the SHELL stamps, so nothing moves for any app today: with
   data-content-width absent this rule matches nothing at all. And "full width" means the full
   width of the article's own track — appshell-main's padding is outside it, so this is a
   measure within the content column rather than a bleed to the window edge, which would need
   a negative margin and therefore an inline site.

   WIDTH, not max-width, and that is the whole correctness of the rule rather than a
   preference. This selector weighs (0,4,0) — four attribute selectors, three of them here and
   one inside :not(), and the universal contributes nothing — so as a max-width it OUTRANKS
   every component that declares a narrower one, and
   five of them are legal children of a governed body: resource-list (40rem), admin-form
   (32rem), dialog (26rem) and text[data-measure] at 48ch and 72ch. Measured before it was
   fixed: an admin-form inside a measured shell computed max-width 1280px instead of 512px,
   so the packaged provisioning form rendered two and a half times too wide. The shell would
   have been WIDENING the very components that already carry their own measure — including the
   Text prop this mechanism was modelled on.

   As a width it composes instead of competing, because CSS resolves max-width AFTER width:
   min(100%, measure) caps a child that has no measure of its own, and a child that has one
   still wins with it. min() rather than a bare token so a track narrower than the measure is
   untouched rather than overflowing.

   A workspace's canvas host is exempt as the bands are (ADR 0179): the measure exists for
   reading, and a canvas is not read along a line. Capped, it stopped at the measure and sat
   against the start of a wider track, with the band above running past it. Adding it to the
   one :not() leaves the weight where it was, for the reason the summary band's entry does. */
[data-terp="appshell"][data-content-width="measured"]
  [data-terp="page"] > *:not([data-terp="page-header"], [data-terp="page-summary"], [data-terp="canvas-host"]) {
  width: min(100%, var(--shell-content-max-width));
}
/* A measured page can keep the action and the last figure against the end of
   its reading column. Both bands include the gutters outside that column. */
[data-terp="appshell"][data-content-width="measured"] [data-terp="appshell-main"]
  > [data-terp="page"]:not([data-measure="narrow"], [data-fill="workspace"])
  > :is([data-terp="page-header"], [data-terp="page-summary"]) {
  max-inline-size: calc(var(--page-band-max-width) + 2 * var(--shell-gutter));
}
/* The reach-through, for the one body child that generates no box of its own. Markdown is
   display: contents (see its rule, which used to claim no child-star selector existed in this
   sheet — the one above is exactly that selector, and the claim is corrected there). The rule
   above therefore MATCHES the markdown wrapper and then has nothing to apply a width to, since
   a non-inherited property on a boxless element is dropped. The result was prose running the
   full width of a measured shell, which is the one thing that mechanism exists to prevent, on
   the one component whose whole purpose is long-form text. Capping its blocks instead reaches
   the boxes the wrapper stands in for. */
[data-terp="appshell"][data-content-width="measured"]
  [data-terp="page"] > [data-terp="markdown"] > * {
  width: min(100%, var(--shell-content-max-width));
}

/* The sequence bar (ADR 0168) ---------------------------------------------- */
/* A page's previous and next neighbours and its place among them, rendered by Page after its
   article when the page is given a sequence. The band at the top says where the page is; this
   bar at the bottom says what comes before and after it.

   STICKY, and that is the reason it exists rather than a row of buttons under the body. A row
   placed after the content sits wherever the content ends, so stepping through a series moved
   the control on every page — a long record put "next" below the fold, a short one put it
   halfway up the screen — and the reader had to find it again each time. Pinned to the bottom
   it is in one place for the whole series.

   THREE CELLS, always rendered: an absent neighbour leaves its cell empty, so "next" is at the
   same spot on the first page as on the fortieth. The outer two are minmax(0, 1fr), which is
   what lets a long neighbour name truncate inside its half instead of pushing the position
   off centre.

   A surface of its own, which a block in this sheet does not usually paint: content scrolls
   UNDER a sticky bar, so a transparent one would print the body through itself. The same fill
   and border the band at the top carries — --color-bg-subtle, the chrome rung of ADR 0169's
   surface ladder — so the two read as one frame around the body.

   The safe-area inset is the phone's home indicator: max() keeps the ordinary padding where
   there is none and clears the indicator where there is. */
[data-terp="page-sequence"] {
  position: sticky;
  bottom: 0;
  z-index: var(--z-index-sticky);
  display: grid;
  grid-template-columns: minmax(0, 1fr) auto minmax(0, 1fr);
  align-items: center;
  gap: var(--space-3);
  /* The page's own section gap, so the body ends as far above the bar as it starts below the
     band. */
  margin-block-start: var(--page-section-gap);
  padding-block: var(--space-2) max(var(--space-2), env(safe-area-inset-bottom));
  border-block-start: var(--border-width-thin) solid var(--color-border-subtle);
  background: var(--color-bg-subtle);
  font-size: var(--font-size-sm);
}
[data-terp="page-sequence-previous"],
[data-terp="page-sequence-next"] {
  display: flex;
  min-width: 0;
}
[data-terp="page-sequence-next"] {
  justify-content: flex-end;
}
[data-terp="page-sequence-position"] {
  color: var(--color-fg-subtle);
  white-space: nowrap;
  font-variant-numeric: tabular-nums;
}
/* The links read as the ghost button they sit beside in every other toolbar — same height,
   same ink, same wash on hover (terp.state) — while staying links, which is the half a button
   could not be: a step to a sibling page is a navigation, so it opens in a new tab on a
   middle-click like any other link. Child selectors from the marked cells rather than a marker
   on the anchor, because the anchor is the router's: a renderer that forwards no attributes
   would otherwise leave the bar unstyled with no error, which is the reason Link's marker is
   on a wrapper too. */
[data-terp="page-sequence-previous"] > a,
[data-terp="page-sequence-next"] > a {
  display: inline-flex;
  align-items: center;
  gap: var(--space-1);
  max-width: 100%;
  min-height: var(--density-control-min-height);
  padding: 0 var(--space-2);
  border-radius: var(--radius-control);
  box-sizing: border-box;
  color: var(--color-neutral-700);
  font-weight: var(--font-weight-medium);
  text-decoration: none;
}
[data-terp="page-sequence-label"] {
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
/* A narrow frame caps the bar with it, as it caps its own band (ADR 0098 §3). */
[data-terp="page"][data-measure="narrow"] + [data-terp="page-sequence"] {
  max-width: 32rem;
}
/* Inside a shell the bar has to be at the BOTTOM of the content column even when the page is
   short, or a short page and a long one put it in different places and the bar has fixed
   nothing. appshell-main already fills the column — the shell is at least the viewport's
   height and main grows to fill what the header and footer leave — so the page only has to
   take up the rest of main, and that needs main to be a flex column.

   Scoped to a main that HAS a bar, with :has(), so no other page changes at all: a page with
   no sequence keeps main as the block it has always been. Inside the scope the article is a
   flex item of a column container, which stretches it across main exactly as block layout did
   (stretch fills the cross axis; the automatic minimum size applies to the main axis only),
   and flex-grow gives it the free height.

   The bar then bleeds through main's padding to the column's edges, by the same gutter the
   band at the top bleeds by, so the frame's bottom edge lines up with its top one. Bottom too,
   so a bar at rest and a bar pinned to the viewport sit on the same line rather than a gutter
   apart. A narrow frame keeps its cap and takes only the bottom bleed. */
[data-terp="appshell-main"]:has(> [data-terp="page-sequence"]) {
  display: flex;
  flex-direction: column;
}
[data-terp="appshell-main"] > [data-terp="page"]:has(+ [data-terp="page-sequence"]) {
  flex-grow: 1;
}
[data-terp="appshell-main"] > [data-terp="page-sequence"] {
  margin-block-end: calc(-1 * var(--shell-gutter));
}
[data-terp="appshell-main"]
  > [data-terp="page"]:not([data-measure="narrow"])
  + [data-terp="page-sequence"] {
  margin-inline: calc(-1 * var(--shell-gutter));
  padding-inline: var(--shell-gutter);
}
/* A bar pinned over the bottom of the viewport can cover what the browser just scrolled into
   view: tab to the last field of a long form and the field lands behind the bar (WCAG 2.2 SC
   2.4.11, focus not obscured). Scroll padding at the bottom of the document — its scroll
   container, see the gutter rule on html — keeps a focused or scrolled-to element above it.
   The bar's own height, from the tokens it is built of: a control, its two paddings and the
   border. The root's control height, which is the comfortable one and so never the shorter of
   the two densities. */
html:has([data-terp="page-sequence"]) {
  scroll-padding-block-end: calc(var(--density-control-min-height) + 2 * var(--space-2) + 1px);
}

/* The split archetype ------------------------------------------------------ */
/* A list beside the record it selects. Mobile-first: one column, list first, so the tab
   sequence is the reading order in both layouts and the stacked case needs no rule at all.
   The two-column form lives in the sheet's ONE existing wide-viewport block further down,
   rather than opening a second @media — same reason Stack's responsive rules went there.

   align-items: start so a short detail pane does not stretch to the list's height, which is
   what makes the two read as panes rather than as table cells. */
[data-terp="splitpage-panes"] {
  display: grid;
  grid-template-columns: minmax(0, 1fr);
  gap: var(--space-4);
  align-items: start;
  min-width: 0;
}
/* Each pane is a min-width: 0 grid item, or a wide DataView inside one refuses to shrink and
   pushes the row past its track — the same floor Grid's cells carry, for the same reason. */
[data-terp="splitpane"] {
  min-width: 0;
}

/* The workspace (ADR 0179) ------------------------------------------------ */
/* One canvas that fills the screen. Every other page lays its body out as blocks that take
   the height of their content; a canvas has none of its own and takes the box it is given, so
   the box has to come from here or from an inline style app code may not write.

   The same scoping the page-sequence bar uses: the shell's main area becomes a flex column
   only when it holds a workspace, the page grows into it, and inside the page the host grows
   into what the band and the summary leave. No other page changes. The page keeps its own gap,
   because a flex column honours gap exactly as the grid did. */
[data-terp="appshell-main"]:has(> [data-terp="page"][data-fill="workspace"]) {
  display: flex;
  flex-direction: column;
}
[data-terp="appshell-main"] > [data-terp="page"][data-fill="workspace"] {
  flex-grow: 1;
}
[data-terp="page"][data-fill="workspace"] {
  display: flex;
  flex-direction: column;
}
[data-terp="page"][data-fill="workspace"] > [data-terp="canvas-host"] {
  flex: 1 1 auto;
}
/* A state in the canvas's place takes the canvas's box: it grows as the host does, keeps the
   host's floor, and centres its message in it. Otherwise the frame is a short block while the
   canvas loads and jumps to the full height when it arrives. Only these three: an alert above
   the canvas is a line of the page, and the canvas takes what it leaves. */
[data-terp="page"][data-fill="workspace"] > [data-terp="loading-state"],
[data-terp="page"][data-fill="workspace"] > [data-terp="error-state"],
[data-terp="page"][data-fill="workspace"] > [data-terp="empty-state"] {
  flex: 1 1 auto;
  min-height: 24rem;
  align-content: center;
}
/* The host is a block of the page, painted as one: the surface fill, and the hairline and
   radius a card uses. It clips, so a canvas panned past its edge never paints over the band.
   clip rather than hidden: hidden makes the host a scroll container, so focusing something on
   the canvas near its edge could scroll the drawing inside its frame, and clip cannot. The
   floor keeps a canvas a canvas where nothing gives it height: standalone, and on a viewport
   shorter than the band plus the floor. */
[data-terp="canvas-host"] {
  position: relative;
  min-height: 24rem;
  min-width: 0;
  overflow: clip;
  background: var(--color-bg-surface);
  border: var(--border-width-thin) solid var(--color-border-subtle);
  border-radius: var(--radius-container);
  box-shadow: var(--shadow-surface);
}
/* An edge-to-edge workspace owns the space inside the drawing. Extend only
   the host, leaving visible headings, summaries and other pages aligned. */
[data-terp="canvas-host"][data-edge-to-edge] {
  border: 0;
  border-radius: 0;
  box-shadow: none;
}
[data-terp="appshell-main"] > [data-fill="workspace"] > [data-terp="canvas-host"][data-edge-to-edge] {
  margin-inline: calc(-1 * var(--shell-gutter));
  min-height: 0;
}
[data-terp="appshell-main"]:has(> [data-fill="workspace"]:only-child > [data-title-hidden] + [data-edge-to-edge]) {
  padding-block: 0;
}
[data-terp="appshell"]:has([data-fill="workspace"] > [data-edge-to-edge]) {
  min-height: 100dvh;
}
/* A drawing that fits the viewport needs no reserved scrollbar track. */
html:has([data-terp="appshell-main"] > [data-fill="workspace"] > [data-edge-to-edge]) {
  scrollbar-gutter: auto;
}
/* The layer the canvas is drawn in, laid over the whole host, and the framework's own element.
   The host's height comes from flex growth inside a column that is only min-height tall, so a
   percentage height resolved against the HOST is not definite. Positioning the canvas itself
   absolutely would sidestep that, but a canvas library's root is not ours to position: its
   own sheet sizes it (commonly position: relative and a 100% size), and an unlayered sheet beats
   every layered rule here. No library styles this layer, and an absolutely positioned box at
   inset 0 has a definite size, so its child takes 100% of it in both directions and that
   resolves: an svg fills it and scales its drawing by its viewBox, and a library root that
   sizes itself to its container gets all of it.

   The explicit 100% is there because an svg is a replaced element: given only a box to sit in,
   it takes its width from the box and its height from its viewBox's ratio, so a wide diagram sat
   at the top of a tall canvas instead of in its middle. The first recording of the workspace
   baseline showed exactly that. Every child takes the whole layer, which is why the host takes
   one: a second lands below the first and is clipped. A dialog is the exception, at its own
   size, because an open modal one is in the top layer and a 100% height would stretch it over
   the whole viewport. */
[data-terp="canvas-host-layer"] {
  position: absolute;
  inset: 0;
}
[data-terp="canvas-host-layer"] > :not([data-terp="dialog"]) {
  width: 100%;
  height: 100%;
}

/* Keep the drawing mounted as its panel opens. Base the breakpoint on the host's available
   width, which can be much smaller than the viewport inside a shell with navigation. */
[data-terp="canvas-host"]:has(> [data-terp="canvas-host-panel"]) {
  container-type: inline-size;
}
[data-terp="canvas-host-layer"]:has(+ [data-terp="canvas-host-panel"]) {
  inset-inline-end: min(24rem, 42%);
}
[data-terp="canvas-host-panel"] {
  position: absolute;
  inset-block: 0;
  inset-inline-end: 0;
  inline-size: min(24rem, 42%);
  box-sizing: border-box;
  background: var(--color-bg-surface);
  border-inline-start: var(--border-width-thin) solid var(--color-border-subtle);
  padding: var(--space-3);
  overflow: auto;
  overscroll-behavior: contain;
}
@container (max-width: 40rem) {
  [data-terp="canvas-host-panel"] {
    inset-block-start: 52%;
    inline-size: 100%;
    border-inline-start: 0;
    border-block-start: var(--border-width-thin) solid var(--color-border-subtle);
  }
  [data-terp="canvas-host-layer"]:has(+ [data-terp="canvas-host-panel"]) {
    inset-inline-end: 0;
    inset-block-end: 48%;
  }
}

/* The sign-in screen ------------------------------------------------------- */
/* The one screen an unauthenticated user sees, and the only full-viewport page in
   the package: a 100vh grid centring one card. The reset layer's box-sizing note
   already names this page as the reason it exists — content-box plus 100vh plus
   padding overflows the viewport by exactly the padding, which is a phantom
   scrollbar on a page that fits.

   The buttons fill their group, and that is a rule on the GROUP rather than a prop
   on Button, because it has exactly one consumer in the package. Button declares
   width: fit-content, which is a definite width — so grid stretch does NOT do this
   for free, and dropping the declaration shrinks all four buttons to their labels.
   Two selectors at (0,2,0) against the button's own (0,1,0), same layer, so
   specificity settles it and source order never enters into it. A block prop on
   Button would be a new public API minted for one internal caller; the sheet can
   already reach the thing, which is the test stage 4 set when it deleted Menu's
   style props.

   The separator's ink moves from --color-neutral-500 to --color-fg-subtle, which is
   the rest of the migration ec36a2b started rather than a new decision: the two
   tokens are byte-identical in light and dark, and only fg-subtle has a declared
   pairing (subtle-on-surface) for the gate to measure. So the screenshot themes do
   not move and midnight and twilight get the value the gate has been measuring all
   along. The "or" is aria-hidden but it is visible text, so it is held to AA rather
   than treated as an ornament.

   The error line has no specimen and cannot have one: the error is internal state set
   only in a catch, and sso.error needs a real failed callback, which needs a URL the
   lane owns. Its ink is gated statically instead — danger-on-card, declared for this
   surface and measured in all five themes. */
[data-terp="login-view"] {
  min-height: 100vh;
  display: grid;
  place-items: center;
  padding: var(--space-6);
  background: var(--color-bg-canvas);
  font-family: var(--font-family-sans);
  color: var(--color-fg-default);
}
[data-terp="login-card"] {
  width: 100%;
  max-width: 24rem;
  overflow-wrap: anywhere;
  display: grid;
  gap: var(--space-6);
  padding: clamp(var(--space-6), 3vw, var(--space-8));
  background: var(--color-bg-surface);
  border: var(--border-width-thin) solid var(--color-border-subtle);
  border-radius: var(--radius-container);
  box-shadow: var(--shadow-surface);
}
[data-terp="login-brand"] {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  color: var(--color-fg-default);
}
[data-terp="login-title"] {
  margin: 0;
  font-family: var(--font-family-heading);
  font-size: var(--font-size-xl);
  font-weight: var(--font-weight-bold);
  letter-spacing: var(--font-letter-spacing-tight);
}
[data-terp="login-form"],
[data-terp="login-sso"] {
  display: grid;
  gap: var(--space-3);
}
/* The form's named parts, found by whoever cannot read the labels -- the conformance
   helpers drive this screen in every locale an app ships. No box, so each field and the
   button stay grid items of login-form and its gap falls between them as it always has. */
[data-terp="login-email"],
[data-terp="login-password"],
[data-terp="login-submit"] {
  display: contents;
}
[data-terp="login-separator"] {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  color: var(--color-fg-subtle);
  font-size: var(--font-size-xs);
  text-transform: uppercase;
  letter-spacing: 0.06em;
}
[data-terp="login-separator-rule"] {
  flex: 1;
  border-block-start: var(--border-width-thin) solid var(--color-border-subtle);
}
[data-terp="login-error"] {
  margin: 0;
  color: var(--color-status-danger);
  font-size: var(--font-size-sm);
}

/* Each illustration occupies its own layer. Text and controls always have a
   solid surface under them, including when a long title or error wraps. */
[data-terp="login-view"][data-sign-in] {
  position: relative;
  min-height: 100svh;
  grid-template-columns: minmax(0, 1fr);
  isolation: isolate;
  padding: clamp(var(--space-4), 4vw, var(--space-10));
}
[data-sign-in] > [data-part="login-art"] {
  pointer-events: none;
  position: absolute;
  inset: 0;
  overflow: hidden;
  color: var(--color-brand-primary-contrast);
  background: var(--color-brand-primary);
}
[data-part="login-art"] svg { width: 100%; height: 100%; display: block; }
[data-sign-in] > [data-terp="login-card"] {
  position: relative;
  max-width: 27rem;
  grid-template-columns: minmax(0, 1fr);
  padding: clamp(var(--space-4), 4vw, var(--space-10));
  gap: var(--space-5);
}
[data-sign-in] [data-terp="login-brand"] {
  font-size: var(--font-size-lg);
  gap: var(--space-3);
}
[data-sign-in] [data-terp="login-title"] { font-size: var(--font-size-2xl); }
[data-sign-in] :is([data-terp="login-form"], [data-terp="login-sso"]) { grid-template-columns: minmax(0, 1fr); }
[data-sign-in="signal"] > [data-part="login-art"],
[data-sign-in="compass"] > [data-part="login-art"],
[data-sign-in="orbit"] > [data-part="login-art"] {
  color: var(--color-sidebar-fg);
  background: var(--color-sidebar-bg);
}
[data-sign-in="signal"] > [data-terp="login-card"] {
  max-width: 25rem;
  gap: var(--space-4);
  padding: var(--space-6);
  border-block-start: var(--space-1) solid var(--color-fg-accent);
}
[data-sign-in="signal"] [data-terp="login-brand"] {
  font-family: var(--font-family-mono);
  letter-spacing: var(--font-letter-spacing-wide);
  text-transform: uppercase;
}
[data-sign-in="petals"] [data-terp="login-brand"],
[data-sign-in="leaves"] [data-terp="login-brand"],
[data-sign-in="masthead"] [data-terp="login-brand"] {
  flex-direction: column;
  text-align: center;
  font-size: var(--font-size-xl);
  --shell-brand-size: 3rem;
}
:is([data-sign-in="petals"], [data-sign-in="masthead"], [data-sign-in="leaves"]) [data-terp="login-title"] {
  font-size: var(--font-size-xl);
  text-align: center;
}
:is([data-sign-in="masthead"], [data-sign-in="leaves"]) > [data-part="login-art"] {
  color: var(--color-fg-accent);
  background: var(--color-bg-canvas);
}
[data-sign-in="masthead"] > [data-part="login-art"] { inset-block-end: auto; height: clamp(8rem, 26vh, 18rem); }
[data-sign-in="masthead"] > [data-part="login-art"] svg { margin-inline: auto; max-width: 54rem; }
[data-terp="login-view"][data-sign-in="masthead"] {
  align-items: start;
  padding-block-start: clamp(8rem, 26vh, 18rem);
}
[data-sign-in="masthead"] > [data-terp="login-card"] {
  border: 0;
  box-shadow: none;
  background: var(--color-bg-canvas);
}
[data-sign-in="masthead"] [data-terp="login-brand"] {
  flex-direction: row;
  justify-content: center;
  padding-block-end: var(--space-4);
  border-block-end: var(--border-width-thin) solid var(--color-border-strong);
}
[data-sign-in="weave"] > [data-part="login-art"] { inset-block-end: 55%; }
[data-sign-in="weave"] > [data-terp="login-card"] { border-block-start: var(--space-2) solid var(--color-fg-accent); }
[data-sign-in="leaves"] > [data-terp="login-card"] { box-shadow: none; }
@media (min-width: 54rem) {
  [data-terp="login-view"]:is([data-sign-in="coast"], [data-sign-in="orbit"]) {
    grid-template-columns: repeat(2, minmax(0, 1fr));
    background: var(--color-bg-surface);
    padding: var(--space-6) 0;
  }
  [data-sign-in="coast"] > [data-part="login-art"] { inset-inline-end: 50%; }
  [data-sign-in="coast"] > [data-terp="login-card"] { grid-column: 2; }
  [data-sign-in="orbit"] > [data-part="login-art"] { inset-inline-start: 50%; }
  :is([data-sign-in="coast"], [data-sign-in="orbit"]) > [data-terp="login-card"] {
    box-shadow: none;
    border: 0;
  }
  [data-sign-in="petals"] > [data-terp="login-card"] {
    justify-self: end;
    margin-inline-end: 4vw;
    max-width: min(45%, 27rem);
  }
  [data-terp="login-view"][data-sign-in="compass"] {
    grid-template-columns: minmax(0, 26rem) minmax(0, 30rem);
    justify-content: center;
    align-content: center;
  }
  [data-sign-in="compass"] > [data-part="login-art"] {
    position: relative;
    place-self: stretch;
    border-start-start-radius: var(--radius-container);
    border-end-start-radius: var(--radius-container);
  }
  [data-sign-in="compass"] > [data-part="login-art"] svg { position: absolute; }
  [data-sign-in="compass"] > [data-terp="login-card"] {
    max-width: none;
    border-start-start-radius: 0;
    border-end-start-radius: 0;
  }
}
@media (max-width: 53.999rem) {
  [data-terp="login-view"]:is([data-sign-in="coast"], [data-sign-in="compass"], [data-sign-in="orbit"], [data-sign-in="petals"]) {
    align-items: start;
    padding-block-start: clamp(8rem, 24svh, 15rem);
  }
  :is([data-sign-in="coast"], [data-sign-in="compass"], [data-sign-in="orbit"], [data-sign-in="petals"]) > [data-part="login-art"] {
    height: clamp(12rem, 32svh, 19rem);
  }
  [data-sign-in="leaves"] > [data-part="login-art"] { height: 14rem; }
}
@media (forced-colors: active) {
  [data-part="login-art"] { visibility: hidden; }
}

/* The profile screen ------------------------------------------------------- */
/* The built-in /profile view: two cards, an avatar tile, and the identity lines.
   Its cards are its own rather than the Card component's — the same declarations on
   a different element — and folding the two together is a component decision, not a
   styling one, so it stays a follow-up rather than riding in on a migration whose
   whole contract is zero pixel movement.

   overflow-wrap on the address is real and unobservable: the workbench session is a
   fixed user whose address is short, so no specimen can paint the case it exists for
   (an address has no spaces to break at, so a long one widens the card past its own
   max-width instead of wrapping). Asserted in the unit test as the marker it keys on;
   there is no picture of it and cannot be until the mock session is variable. */
[data-terp="profile-card"] {
  display: grid;
  gap: var(--space-4);
  padding: var(--space-4);
  max-width: 32rem;
  background: var(--color-bg-surface);
  border: var(--border-width-thin) solid var(--color-border-subtle);
  border-radius: var(--radius-container);
  box-shadow: var(--shadow-surface);
}
/* The initials tile, once. This was two rules — profile-avatar and user-menu-avatar —
   of eleven declarations each, identical but for a width, a height and a font size,
   which is a component the framework happened to ship twice under two names.

   It is aria-hidden, so axe skips it by design and the declared pairing is the only
   thing measuring its ink: brand-primary-contrast on brand-primary is
   primary-button-label, which the contrast gate holds at AA in all five themes.
   Exactly the shape of NavIcon's fallback tile, which failed at 1.60 for as long as
   nothing declared it.

   md carries no attribute of its own, the way every other sized component here works:
   the base rule IS the default, and a data-size="md" rule would leave two places
   describing the same tile. */
[data-terp="avatar"] {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 3.5rem;
  height: 3.5rem;
  flex-shrink: 0;
  border-radius: var(--radius-full);
  background: var(--color-brand-primary);
  color: var(--color-brand-primary-contrast);
  font-size: var(--font-size-lg);
  font-weight: var(--font-weight-medium);
}
[data-terp="avatar"][data-size="sm"] {
  width: 2rem;
  height: 2rem;
  font-size: var(--font-size-sm);
}
[data-terp="profile-email"] {
  overflow-wrap: anywhere;
}
[data-terp="profile-role"] {
  margin: 0;
  color: var(--color-fg-muted);
}

/* The built-in admin screens ----------------------------------------------- */
/* The packaged /admin views. Three surfaces, and they were invisible to both
   ratchets for the entire migration — which is why they are here rather than in
   0.8.0. The worklist names files with NO marker at all, and every admin view
   rendered none, so it read as a view composition and was excluded on purpose. The
   ledger counts module-scope CSSProperties declarations, and these were four
   call-site literals plus one unannotated object. Neither gate was wrong; both were
   narrower than they looked, and the same commit widens the measure.

   The form box is what the page to work in another tenant caps its list with. The create
   screens had it too, until they became a FormPage. */
/* Where somebody works: a search field where there are many, and a row for each. The button fills
   its row, so the whole of it can be pressed, and a long name wraps inside it. */
[data-terp="choose-tenant"],
[data-terp="choose-tenant-list"] {
  display: grid;
  gap: var(--space-2);
  margin: 0;
  padding: 0;
  list-style: none;
}
[data-terp="choose-tenant-list"] [data-terp="button"] {
  width: 100%;
  padding-block: var(--space-2);
  justify-content: flex-start;
  text-align: start;
}
[data-terp="admin-form"] {
  max-width: 32rem;
}
/* A section heading inside a detail screen: the access a person or a group holds per
   module. An h3, the level a Card's title and a titled collection take, so the sections of
   one screen sit at one level of its outline. font-size-base rather than the UA default for a
   heading, which is larger than the page's own title -- so without this a section outranks
   the view it sits in. */
[data-terp="admin-section-title"] {
  margin: 0;
  font-family: var(--font-family-heading);
  font-size: var(--font-size-base);
}

/* Hub cards --------------------------------------------------------------- */
/* This whole family was in terp.state, resting declarations and all, for the same
   reason the icon button's transition was: that is where the hover rules needing it
   live. The resting half belongs here — a layer above is a layer an app's own state
   rule has to out-rank for no reason.

   The hub grid. auto-fit with a min(16rem, 100%) track floor is what makes a hub
   reflow from four columns to one with no media query anywhere, and the min() rather
   than a bare 16rem is what stops a viewport narrower than the track overflowing.
   grid-auto-rows: 1fr with align-items: stretch is what makes every card in a row the
   same height — which is the entire reason HubCard renders placeholder rows, so those
   two decisions are one mechanism split across a rule and a component. */
[data-terp="hubpage-grid"] {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(min(16rem, 100%), 1fr));
  grid-auto-rows: 1fr;
  gap: var(--space-4);
  align-items: stretch;
  list-style: none;
  margin: 0;
  padding: 0;
}
/* The card is one link. text-decoration and colour are the load-bearing pair here; the
   display and the height are belt, and saying which is which took measuring the whole
   chain in a row taller than the body's floor.

   What actually equalises two cards is ONE declaration, and it is not in this rule:
   hubcard-body's height: 100%. Percentage heights resolve against the nearest block
   container and skip inline boxes, so the body reaches past this anchor to the <li> the
   grid stretched — which is why forcing this anchor to display: inline with height: auto
   changes nothing in either configuration measured (both cards at the 10rem floor, and a
   row stretched to 189px by a long description). Removing the BODY's height: 100% in that
   same stretched row is the one change that shows: the bare card drops to 160 while its
   neighbour stays at 189.

   So these two declarations are kept as documentation of the intent rather than as the
   mechanism, and the one configuration not measured is the router path, where this marker
   is a <span> wrapping the stack's own Link rather than being the anchor itself. */
[data-terp="hubcard-link"],
[data-terp="hubcard"] a {
  text-decoration: none;
  color: inherit;
  display: block;
  height: 100%;
  min-height: 0;
}
/* The card and its body. The visible edge is on the BODY, not on the card: the card is
   the outer <li> and has no border at all. That distinction is what made the hover
   accent edge dead for as long as it was — see the state rules.

   The body's height: 100% is the single declaration that makes two cards in a row the
   same height, and the only one: measured in a row stretched past the 10rem floor,
   removing it drops a bare card to 160 while its neighbour stays at 189, while removing
   the grid's align-items: stretch, its grid-auto-rows: 1fr, the card's own height: 100%
   or the link's display/height changes nothing. Those four restate a default or resolve
   through an ancestor. hub-card-bare is what catches this one, and only because its full
   card is deliberately long enough to set the row height.

   The transition is ONE property on ONE element, and it used to be three across three.
   box-shadow and transform animated on the card and colour on the title, because the hover
   state lifted the card a pixel, gave it a shadow and took the title to accent alongside the
   edge. The movement is gone (see the state rules for why), and with it both of the card's
   transitions and the title's — a transition whose property nothing changes is dead weight
   that reads as a live intention. What remains is the body's border-color, declared on the
   element that owns the border. */
[data-terp="hubcard"] {
  height: 100%;
  min-height: 0;
}
[data-terp="hubcard-body"] {
  display: grid;
  grid-template-rows: auto minmax(3rem, 1fr) auto;
  gap: var(--space-2);
  height: 100%;
  min-height: 10rem;
  padding: var(--space-4);
  background: var(--color-bg-surface);
  border: var(--border-width-thin) solid var(--color-border-subtle);
  border-radius: var(--radius-container);
  box-shadow: var(--shadow-surface);
  color: var(--color-fg-default);
  box-sizing: border-box;
  transition: border-color var(--motion-duration-fast) var(--motion-easing-standard);
}
/* -heading, not -title: in this sheet a heading is the BOX holding a title
   (card-heading, dataview-card-heading) and a title is the text box itself
   (card-title, dialog-title, hubcard-title). This is the row. */
[data-terp="hubcard-heading"] {
  display: flex;
  align-items: center;
  gap: var(--space-3);
}
/* The icon tile. Its own marker rather than a structural hubcard-heading > span, and
   the reason is that the tile is CONDITIONAL while the title is not: a structural
   selector would move the tile's fill onto whatever else ends up first in that row the
   day the markup changes. fg-accent on brand-primary-soft measures 6.16 / 5.28 / 5.19 /
   5.29 / 7.98, so the glyph clears AA on its own tile in every theme. */
[data-terp="hubcard-icon"] {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 2.25rem;
  height: 2.25rem;
  flex-shrink: 0;
  border-radius: var(--radius-md);
  background: var(--color-brand-primary-soft);
  color: var(--color-fg-accent);
}
[data-terp="hubcard-title"] {
  color: var(--color-fg-default);
  font-family: var(--font-family-heading);
  font-size: 1.0625rem;
  font-weight: var(--font-weight-heading);
  letter-spacing: var(--font-letter-spacing-tight);
}
/* neutral-600 rather than fg-muted, and it is not the tinted-surface case: this text
   sits on the card's own neutral-0 and measures 7.58 / 7.94 / 7.50 / 7.60 / 18.42. */
[data-terp="hubcard-description"] {
  color: var(--color-fg-muted);
  font-size: var(--font-size-sm);
  line-height: 1.5;
}
[data-terp="hubcard-stat"] {
  color: var(--color-fg-default);
  font-size: var(--font-size-sm);
  font-weight: var(--font-weight-semibold);
}
/* The placeholder rows. The span still renders, carrying a non-breaking space, so its
   grid row keeps its height and a bare card stays flush with a full one — but that is the
   MARKUP's doing, not this rule's. This rule is invisible to every lane and it is not an
   oversight: a non-breaking space paints nothing, so a hidden placeholder and a visible
   one are pixel-identical. Measured — width 557 and height 89 either way.

   Which leaves exactly one reason for the declaration, and it is the reason it must be
   visibility rather than opacity: visibility: hidden also removes the text from the
   accessibility tree. Without it a screen reader reaches a card and announces a blank
   row. No screenshot and no axe run can see that, so the gate is a text assertion.

   Two markers and one rule: the shape is identical and there is nothing true of the stat
   here that is not true of the description. */
[data-terp="hubcard-description"][data-empty="true"],
[data-terp="hubcard-stat"][data-empty="true"] {
  visibility: hidden;
}
/* A list none of whose cards carries a figure keeps no figure row. The placeholder is there so
   a bare card stays flush with a full one beside it; with no full one there is nothing to stay
   flush with, and the row and the 10rem floor it helped pad out were blank space at the foot
   of every card — the admin hub's areas under its figures, an app's landing before its first
   figure. The cards in a row still share a height: the grid stretches them, and the
   description's track takes the slack. */
:is(ul, ol):not(:has([data-terp="hubcard-stat"]:not([data-empty="true"])))
  > [data-terp="hubcard"]
  [data-terp="hubcard-body"] {
  grid-template-rows: auto 1fr;
  min-height: 0;
}
:is(ul, ol):not(:has([data-terp="hubcard-stat"]:not([data-empty="true"])))
  > [data-terp="hubcard"]
  [data-terp="hubcard-stat"] {
  display: none;
}

/* DataView: the composition root ------------------------------------------- */
/* One display for both return paths, so it belongs on the bare marker rather than
   being duplicated per variant.

   And it is the one declaration in this block that NO lane gates, which is worth
   saying out loud rather than leaving for someone to discover by deleting it.
   Measured, not assumed: forcing this root to display: block leaves rootW, rootH,
   every child's width and the scroll wrapper's clientWidth/scrollWidth identical on
   dataview-wide, dataview-full and dataview-embedded alike — because the root's three
   children are full-width block boxes with no margins, which a single-column grid and
   a block container stack the same way. Deleting it would move no baseline. It is
   kept because the inline style declared it and this commit moves declarations rather
   than deciding them, and because it is not inert in the way a token with no reader
   is: the browser reads it, it simply cannot be told apart from the initial value by
   the compositions that exist.

   It also does not mean what the pairing story would have it mean, and the difference
   only shows up if the rule below is ever removed. A grid item's automatic minimum
   size is content-based unless its overflow is something other than visible, so under
   grid a wide table without overflow-x would widen the whole DataView, while under
   block the wrapper would stay at 100% and the table would simply spill out of it.
   Both are wrong; they are wrong differently. So the two rules are coupled, and
   dropping overflow-x is what dataview-wide catches — not this. */
[data-terp="dataview"] {
  display: grid;
}
/* The full variant's surface belongs to the TABLE, not to the whole view.
   It used to wrap everything: one card holding the toolbar, the table and the
   pagination, divided internally by a border under the toolbar and over the
   pagination. That reads as three bands of one object, and it costs twice — the
   table's cells are then flush against the outer frame (nothing between the first
   column's text and the card edge but cell padding), and the toolbar's controls sit
   inside a surface they do not belong to.

   So the surface moves down one level, onto whatever occupies the table's slot, and
   the toolbar and the pagination float on the page background instead. The table
   becomes the object; the controls above and below it become controls. That also
   dissolves the flush-to-the-edge problem rather than padding around it: the table's
   own frame is the edge now, and --density-cell-pad-x is already the inset from it.

   The table slot shares the resting card surface. Its toolbar and pager sit on the page.

   Keyed on [data-variant="full"] rather than the bare marker for the reason the
   previous rule gave and which still holds: [data-variant="embedded"] must declare
   nothing, and un-declaring a surface with background: transparent / border: 0 is the
   shape ADR 0094 exists to avoid. */
[data-terp="dataview"][data-variant="full"] > [data-terp="dataview-scroll"],
[data-terp="dataview"][data-variant="full"] > [data-terp="dataview-error"],
[data-terp="dataview"][data-variant="full"] > [data-terp="dataview-skeleton"] {
  background: var(--color-bg-surface);
  border: var(--border-width-thin) solid var(--color-border-subtle);
  border-radius: var(--radius-container);
  box-shadow: var(--shadow-surface);
}
/* The horizontal scroll container the reset's scrollbar comment already names. A
   marker rather than [data-terp="dataview"] > div, which also matches the toolbar.
   Marking it makes it match [data-terp]:focus-visible: DataView gives it a tabindex
   when no column sorts and no row has a control, so that the keyboard can scroll it
   in every browser, and such a view paints the accent ring around its table. */
[data-terp="dataview-scroll"] {
  overflow-x: auto;
}
/* The default error path's inset. Presence-conditional rather than
   value-conditional: this wrapper exists only when the caller supplies no
   renderError, so a caller-supplied error node gets no inset at all. The empty
   branch has no inset either — a pre-existing asymmetry visible in dataview-empty,
   and not something to tidy while moving declarations. */
[data-terp="dataview-error"] {
  padding: var(--space-4);
}
/* The loading skeleton. --space-3 stays --space-3 and does NOT become
   --density-cell-pad-x: comfortable is 0.75rem either way, so reading the token
   would be zero-diff in every existing baseline and a silent geometry change at
   compact — the trap the table header's comment already records, arriving here as
   the opposite decision because the skeleton's bars deliberately do not follow
   density. */
[data-terp="dataview-skeleton"] {
  display: grid;
  gap: var(--space-2);
  padding: var(--space-3);
}
/* The five placeholder bars. Structural rather than five markers, the card-main /
   actions-cell precedent: repeated identical boxes in a place where only bars sit.
   2.75rem is a literal — no published token carries it and the density family has
   no small-control step. In the contrast theme neutral-100 on neutral-0 is 1.12:1
   and so nearly invisible; that is pre-existing, non-text and aria-hidden.
   If this ever gains a shimmer: a transition here is caught by styles.test.ts,
   because the selector ends in a bare tag and its reduced-motion entry is then
   demanded — but an animation, the natural choice, is caught by nothing. */
[data-terp="dataview-skeleton"] > div {
  height: 2.75rem;
  background: var(--color-neutral-100);
  border-radius: var(--radius-md);
}

/* DataView: the toolbar ---------------------------------------------------- */
/* The band, both modes. The background is one of the ten declarations and that is
   deliberate: the inline style it replaces read
   selectionMode ? neutral-50 : neutral-0 — an explicit value in BOTH branches,
   not a conditional-or-nothing. Dropping it from the resting rule is invisible in
   every lane (the full variant's root and the workbench's specimen card are both
   neutral-0) and breaks the EMBEDDED variant in a real app, whose root declares
   nothing but display: grid — the band would go transparent and show the page
   canvas, body's neutral-50. dataview-toolbar-bare renders on a neutral-50 host
   precisely so that mutation fails a baseline instead of only a browser.

   Padding reads the inline half of the cell tokens with --space-2 vertically, so
   the bar's left edge stays flush with the first cell's text at either density —
   the same bargain the pagination bar strikes at the other end of the box, and
   the reader the density comment at the top of this file already claims to have.
   Comfortable --density-cell-pad-x IS --space-3, so only dataview-compact moves.

   The two radii are PHYSICAL, matching [data-terp="tab"], and they are
   load-bearing rather than decorative: DataView's root rounds its border with no
   overflow: hidden, so nothing else keeps the selection band's neutral-50 inside
   the rounded frame.

   min-height is inert at comfortable (1rem of block padding plus a 2.25rem
   control is 3.25rem) and exactly equal at compact (a 2rem control is 3.00rem),
   and it is not dead: it is the only floor when the embedded band renders for a
   caller's filter slot or trailing slot alone. It stays a literal for the same
   reason the pager arrows' 2rem does — no published token carries it.

   No colour declaration here on purpose. Two of this element's direct children
   are arbitrary caller slots, and inheriting a muted ink onto app-authored filter
   controls would be a silent restyle of app DOM. */
/* Floating: no background, no divider, and no inline padding. The divider was the
   seam between two bands of one card and there is no card now — a border under a strip
   that sits on the page background is a line drawn across nothing. Dropping the inline
   padding aligns the controls with the table's OUTER edge (its frame) rather than with
   its cell text, which is the alignment a floating control row wants: the eye follows
   the frame, and a control indented to meet the first column's text reads as belonging
   inside the table.

   The background's previous justification is worth answering rather than deleting: it
   was there for the EMBEDDED variant, whose root declares nothing but a display, so that
   the band would not show the page canvas through it. That is now the intent in both
   variants. A floating strip shows whatever is behind it — the page in the full variant,
   the app's own card in the embedded one — and in neither case is a neutral-0 rectangle
   under the controls something the design asks for. dataview-toolbar-bare still renders
   on a neutral-50 host, so the difference is visible in a baseline either way. */
[data-terp="dataview-toolbar"] {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  flex-wrap: wrap;
  padding-block: var(--space-2);
  min-height: 3rem;
}
/* Selection mode. A resting surface rather than an interaction state, so
   terp.base — and (0,2,0) against the base's (0,1,0) means it wins on
   specificity alone, needing no :not() and no source-order dependency. */
[data-terp="dataview-toolbar"][data-variant="selection"] {
  /* Still a filled surface, because it marks a MODE and losing that would make
     selection invisible — but now it is a surface of its own rather than a band of the
     card, so it takes the padding and radius that make it read as one.

     And the fill is the SELECTION token now, not --color-neutral-50: that value is the
     canvas, so the strip that floats on the canvas was painting a rectangle nobody could
     see. --color-interactive-selected is what the selected rows below it carry, which is
     the pairing this band wanted anyway — one mode, one colour, top to bottom. */
  padding-inline: var(--density-cell-pad-x);
  border-radius: var(--radius-md);
  background: var(--color-interactive-selected);
}
[data-terp="dataview-toolbar-count"] {
  font-weight: var(--font-weight-medium);
}
/* The batch-action group. NOT [data-terp="page-actions"] in disguise — that rule
   adds align-items: center and justify-content: flex-end. */
[data-terp="dataview-toolbar-actions"] {
  display: inline-flex;
  gap: var(--space-2);
  flex-wrap: wrap;
}
/* One name, two elements, both of them spacers — the dataview-card-meta call.
   A bare > span:empty would reach both with no marker at all and is rejected: the
   batch-action group above is legitimately empty whenever a caller passes no
   batchActions, and would take flex: 1 in the commonest selection configuration. */
[data-terp="dataview-toolbar-spacer"] {
  flex: 1;
}
/* The search box's positioning context, the anchor three descendant rules hang
   off — exactly as [data-terp="combobox-field"] anchors the combobox's input and
   clear button. align-items: center is what vertically centres the absolutely
   positioned glyph, which is why the icon rule below needs no
   inset-block-start / translateY pair the way the combobox's clear button does. */
[data-terp="dataview-toolbar-search"] {
  position: relative;
  display: inline-flex;
  align-items: center;
}
/* The search glyph. Structural, and safe HERE and only here: this wrapper holds
   no caller slot, and once the clear button wears data-terp="iconbutton" it is a
   <button>, so this is the wrapper's only span child. neutral-500 on an
   aria-hidden decorative glyph owes no token pairing and axe abstains on it — do
   not "fix" it to fg-subtle by analogy with the status text below. */
[data-terp="dataview-toolbar-search"] > span {
  position: absolute;
  inset-inline-start: var(--space-2);
  display: inline-flex;
  color: var(--color-fg-subtle);
  pointer-events: none;
}
/* The field. It must out-rank input[data-terp="input"] { padding: 0 var(--space-3) }
   and does so on SPECIFICITY rather than source order: two attributes (0,2,0)
   against an attribute plus a type (0,1,1). This is the equal-weight trap the
   header warns about, except the weights are not equal and that is the whole
   reason the rule is safe. The symmetric physical shorthand mirrors
   input[data-terp="input"][role="combobox"], which reserves room for its own clear
   button the same way; paired with logical insets above it is RTL-correct and
   zero-diff in LTR, the one place logical properties cost nothing here. 16rem is
   a fixed design width, not a caller measurement, so it is rule-side. */
[data-terp="dataview-toolbar-search"] > [data-terp="input"] {
  border-color: var(--color-border-subtle);
  padding: 0 var(--space-6);
  width: 16rem;
  max-width: 100%;
}
[data-terp="dataview-toolbar-search"] > input::-webkit-search-cancel-button {
  -webkit-appearance: none;
}
/* The clear-search button, the package's fourth bare-glyph icon button.
   Deliberately NOT merged into the combobox clear button's selector list: that
   rule adds min-width and min-height 1.75rem, a radius and a centring pair, so
   joining them would enlarge this hit area and round its hover chip — a
   hover-only diff no baseline can catch. It can never match :disabled (it takes
   no disabled prop and renders only while the field is non-empty), so the shared
   :disabled derivation is unaffected by its arrival. */
[data-terp="dataview-toolbar-search"] > [data-terp="iconbutton"] {
  position: absolute;
  inset-inline-end: var(--space-1);
  display: inline-flex;
  padding: var(--space-1);
  background: transparent;
  border: none;
  cursor: pointer;
  color: var(--color-fg-subtle);
}
/* The password field's reveal toggle, built on the search box above rather than beside
   it: same positioning context, same absolutely-placed control, same specificity
   argument. Only type="password" wraps, so every other input is still a bare element
   and the two child selectors in this sheet that reach for data-terp="input" — the
   toolbar search and the resource-list create field — can never meet a wrapper. */
[data-terp="input-password"] {
  position: relative;
  display: inline-flex;
  align-items: center;
}
/* Room for the toggle. It must out-rank input[data-terp="input"] { padding: 0
   var(--space-3) } and does so on SPECIFICITY — two attributes (0,2,0) against an
   attribute plus a type (0,1,1) — the same trap and the same escape the search field
   documents above. Asymmetric on purpose: the glyph sits at the end, and reserving room
   at both ends would indent the value for nothing. */
[data-terp="input-password"] > [data-terp="input"] {
  padding-inline-end: var(--space-6);
  width: 100%;
}
/* The toggle itself, the seventeenth element wearing the iconbutton marker. It takes
   that marker rather than one of its own because it is one: the shared rule already
   carries its transition, its hover wash and its disabled treatment, and duplicating
   those under a new name to avoid editing one enumeration would be the wrong trade. */
/* Edge ships its own reveal control inside every password field, so without this the user gets
   two: the native eye sitting on top of ours, in a box sized for one glyph. Same class of fix as
   the number stepper this sheet already suppresses -- an unthemeable browser affordance the
   framework replaces rather than competes with. */
input[data-terp="input"][type="password"]::-ms-reveal {
  display: none;
}
[data-terp="input-password"] > [data-terp="iconbutton"] {
  position: absolute;
  inset-inline-end: var(--space-1);
  display: inline-flex;
  padding: var(--space-1);
  background: transparent;
  border: none;
  cursor: pointer;
  color: var(--color-fg-subtle);
}
/* "Refreshing…", and this is the one place the prefer-an-existing-DOM-attribute
   rule is REFUSED with its own reasoning. [data-terp="dataview-toolbar"]
   > [role="status"] looks textbook — the component does own this span's role — but
   the selector's scope is the band's direct children, two of which are arbitrary
   caller slots, so a caller's live region in a filter slot would silently take the
   muted 14px treatment. Owning one instance of an attribute is not owning every
   element a selector reaches. The ink is fg-subtle for the same declared-pairing
   reason as the column-settings caption: neutral-500 fails AA on a tinted surface,
   and this band has one in selection mode. */
[data-terp="dataview-toolbar-status"] {
  font-size: var(--font-size-sm);
  color: var(--color-fg-subtle);
}
/* The layout-toggle group: the anchor for the two buttons, as dataview-pager is
   for the four arrows. NOT dataview-pager itself — that carries gap: var(--space-2)
   and align-items: center, so sharing it would move these two apart. */
[data-terp="dataview-toolbar-layout"] {
  display: inline-flex;
  gap: 0;
  background: var(--color-bg-inset);
  border-radius: calc(var(--radius-control) + 2px);
  padding: 2px;
}
/* The shared track groups both views. The selected fill carries the state. */
[data-terp="dataview-toolbar-layout"] > [data-terp="iconbutton"] {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  min-height: calc(var(--density-control-min-height) - 4px);
  padding: var(--space-1) var(--space-2);
  background: transparent;
  border: var(--border-width-thin) solid transparent;
  border-radius: var(--radius-control);
  cursor: pointer;
  color: var(--color-fg-subtle);
}

[data-terp="dataview-toolbar"] [data-terp="menu-trigger"] {
  min-height: var(--density-control-min-height);
  box-sizing: border-box;
}
[data-terp="appshell-header-group"] [data-terp="menu-trigger"][aria-label],
[data-terp="dataview-toolbar"] [data-terp="menu-trigger"] {
  border-color: transparent;
  color: var(--color-fg-muted);
}
[data-terp="login-form"] { gap: var(--space-4); }
/* A text input's intrinsic width can size the card past its phone gutter. */
[data-terp="login-form"] input[data-terp="input"] {
  inline-size: 100%;
  min-inline-size: 0;
}
[data-terp="login-form"] :is([data-terp="input"], [data-terp="button"]) { min-height: 2.625rem; }

@media (max-width: 480px) {
  [data-terp="dataview-toolbar"] {
    --density-control-min-height: max(2.75rem, var(--density-comfortable-control-min-height));
  }
  [data-terp="dataview-toolbar-search"] {
    flex: 1 1 100%;
    min-width: 0;
  }
  [data-terp="dataview-toolbar-search"] > [data-terp="input"] {
    width: 100%;
  }
  [data-terp="dataview-toolbar"]:has(> [data-terp="dataview-toolbar-search"]) > [data-terp="dataview-toolbar-spacer"] {
    display: none;
  }
  [data-terp="dataview-toolbar-layout"] > [data-terp="iconbutton"] {
    min-width: 2.5rem;
  }
  [data-terp="appshell-header-group"] [data-terp="menu-trigger"][aria-label] {
    min-height: 2.5rem;
    min-width: 2.5rem;
  }
  [data-terp="login-form"] input { font-size: 1rem; }
}

/* A linked record title reads like the row's label. The anchor stays in the tab order;
   secondary links and buttons keep their own targets and treatments. */
:is([data-terp="dataview-row"], [data-terp="dataview-card"], [data-terp="resource-list-row"]):has(${recordAnchor}) {
  cursor: pointer;
}
${recordLinkWrapper}, ${recordAnchor} {
  color: var(--color-fg-accent);
  font-weight: var(--font-weight-semibold);
  text-decoration: none;
}
/* DataView: the table ------------------------------------------------------ */
/* Cells are reached from the ROW rather than from the table. A
   "tbody td" descendant selector would also match the expanded row's cell,
   which has a padding and a border of its own and would then have to
   out-specify this rule rather than simply not match it. */
[data-terp="dataview-table"] {
  width: 100%;
  border-collapse: collapse;
  table-layout: auto;
}
/* The header cell's inline axis follows density; its block axis does not,
   because --space-2 is already worth what --density-compact-cell-pad-y is. The
   0.04em tracking stays a literal: the contract's letter-spacing scale offers
   tight / base / wide, and wide is 0.08em, which would double it.

   The fill is the canvas step, so the header row reads as a recess in the table's own
   surface rather than as a first row that happens to be shouting. It is the same step the
   washes take, and it inverts with them: darker than the surface in light, lighter in the
   three dark themes. Without it the only thing separating nine uppercase labels from the
   data under them is a hairline, and at xs that is not enough to stop the eye reading the
   header as a row.

   The ink moved one step WITH the fill, and that is the fill's cost rather than a separate
   opinion. --color-fg-subtle measured 4.76:1 on the surface it used to sit on, which is inside
   AA by six hundredths; against the recess it is 4.20 and axe failed every DataView specimen in
   light. A wash that dims its own label is not free, and the step that pays for it is
   --color-fg-muted: 6.69 light, and 8.14 at its worst across the other four. */
[data-terp="dataview-table"] > thead > tr > th {
  position: relative;
  padding: var(--space-2) var(--density-cell-pad-x);
  text-align: left;
  font-size: var(--font-size-caption);
  font-weight: var(--font-weight-semibold);
  color: var(--color-fg-muted);
  background: var(--color-bg-subtle);
  text-transform: var(--table-heading-case);
  letter-spacing: var(--table-heading-spacing);
  border-bottom: var(--border-width-thin) solid var(--color-border-subtle);
  white-space: nowrap;
  font-variant-numeric: tabular-nums;
}
/* The header row's outer corners, which the fill above made visible. The full variant's frame
   carries the radius and deliberately no overflow: hidden — clipping it would trap the
   horizontal scroll container and any overlay a cell renders (see the frame's own rule) — so a
   filled th paints a square corner over the curve, and the grey then pokes outside the border
   at both top corners. Rounding the two end cells to the same step is the fix that leaves the
   scroller alone. Keyed on the FULL variant: the embedded one has no frame, and a rounded
   header cell there would be a curve against nothing. */
[data-terp="dataview"][data-variant="full"] [data-terp="dataview-table"] > thead > tr > th:first-child {
  border-start-start-radius: var(--radius-container);
}
[data-terp="dataview"][data-variant="full"] [data-terp="dataview-table"] > thead > tr > th:last-child {
  border-start-end-radius: var(--radius-container);
}
/* A column's declared track. A MINIMUM rather than a width, because a specified width is only a
   preference under table-layout: auto and the algorithm shrinks it to fit — which is why the pixel
   hint this replaces did nothing at all, measured in the workbench at three columns asking for
   700px each and fitting the box exactly. What auto layout cannot take away is a minimum.

   Three steps, and no more: these are the three bands the framework's own tables declare, and a
   step is additive to add and breaking to remove. In rem, so a declared track follows the root
   font size; the system columns below keep their pixels on purpose, being chrome rather than
   content, and converting them is a density pass with its own baselines.

   Nothing here ever meets an inline width. A resized column stops emitting the attribute, so the
   user's own drag replaces the declared track instead of losing to it — the minimum would win the
   cascade, and a column springing back from a drag reads as a broken resizer. */
[data-terp="dataview-table"] > thead > tr > th[data-width="xs"] {
  min-inline-size: 5rem;
}
[data-terp="dataview-table"] > thead > tr > th[data-width="sm"] {
  min-inline-size: 6.5rem;
}
[data-terp="dataview-table"] > thead > tr > th[data-width="md"] {
  min-inline-size: 9.5rem;
}
[data-terp="dataview-row"] > td {
  padding: var(--density-cell-pad-y) var(--density-cell-pad-x);
  border-bottom: var(--border-width-thin) solid var(--color-border-subtle);
  font-size: var(--font-size-sm);
  color: var(--color-fg-default);
  overflow: hidden;
  text-overflow: ellipsis;
  line-height: var(--font-line-height-base);
  font-variant-numeric: tabular-nums;
}

/* The row marker was conditional on the row being clickable, which made every
   rule keyed on it conditional too: a toned but unclickable row carried
   data-tone on an element no selector could reach, and the row-tones baseline
   would have lost its tints the moment the tone moved out of a style object.
   It is unconditional now, and clickability is an attribute of its own. */
/* The last row draws no bottom border, which fixes two things the full variant's own
   comment had already named and deferred. The container carries a 1px border and a
   radius, so the last row's border sat a pixel inside it as a DOUBLE line, and with no
   overflow: hidden it also ran straight across the rounded bottom corners. Dropping the
   border is the fix rather than clipping the container: overflow: hidden here would trap
   the horizontal scroll container and any overlay a cell renders, which is why that
   comment refused it. tbody's last row, not the table's — a footer row would want its
   own rule. */
[data-terp="dataview-row"]:last-child > td {
  border-bottom: none;
}
[data-terp="dataview-row"][data-clickable="true"] {
  cursor: pointer;
}
/* Row tone: a flat rule per tone, the shape Badge, Alert and toast use, because
   a private plumbing custom property is what tokens.guard.test.ts refuses.

   A row's own state outranks the selection tint, and the :not() is what says so
   without depending on source order — both selectors weigh (0,2,0) otherwise,
   which is precisely the trap the layer comment at the top of this file
   describes. Selection stays legible through the checkbox and data-selected.

   The tint is --color-interactive-selected, the token's first reader. It was
   --color-neutral-50 — the canvas — which read as a tint only while the table sat on a
   filled card, and equalled the hover wash exactly, so a selected row and a pointed-at
   row looked the same. A brand-tinted row now says selected in every theme, and holds
   muted ink at AA there (5.19 at its narrowest, in midnight; declared as
   muted-on-selection so the gate measures it). */
[data-terp="dataview-row"][data-selected="true"]:not([data-tone]) {
  background: var(--color-interactive-selected);
}
[data-terp="dataview-row"][data-tone="neutral"] {
  background: var(--color-neutral-100);
}
[data-terp="dataview-row"][data-tone="info"] {
  background: var(--color-status-info-soft);
}
[data-terp="dataview-row"][data-tone="success"] {
  background: var(--color-status-success-soft);
}
[data-terp="dataview-row"][data-tone="warning"] {
  background: var(--color-status-warning-soft);
}
[data-terp="dataview-row"][data-tone="danger"] {
  background: var(--color-status-danger-soft);
}

/* The sort control. aria-sort sits on the th and only while the column IS
   sorted, so the unsorted glyph's dimming keys off its ABSENCE rather than off
   an attribute minted for it — this component owns aria-sort, unlike the
   breadcrumb's aria-current, which a router stamps on every ancestor link. */
/* font: inherit is not enough, and the gap it leaves split the header row in two.
   The font shorthand carries no text-transform and no letter-spacing, and the UA
   stylesheet resets both on form controls — so in any table mixing sortable and
   non-sortable columns the plain th rendered uppercase with 0.04em tracking while
   the sortable one rendered sentence case with none, side by side in one row. Both
   are named explicitly because inheritance is what the UA overrode.

   The block padding mirrors the th's so the button fills the cell it sits in,
   pulled back out by the negative margin. The control was a 17px-tall target inside
   a 34px cell — half the cell unused, and the most-used control in a data app
   clearing WCAG 2.5.8 only through the spacing exception. Filling the cell costs
   nothing and changes no layout: the button's box grows into padding the th
   already reserved. */
[data-terp="dataview-column-sort"] {
  display: inline-flex;
  align-items: center;
  gap: var(--space-1);
  font: inherit;
  text-transform: inherit;
  letter-spacing: inherit;
  color: inherit;
  background: transparent;
  border: none;
  padding: var(--space-2) 0;
  margin-block: calc(-1 * var(--space-2));
  cursor: pointer;
}
[data-terp="dataview-table"] > thead > tr > th:not([aria-sort]) > [data-terp="dataview-column-sort"] > svg {
  opacity: 0.5;
}
/* The resize handle sits flush with the cell's inline end. A negative offset
   would let the last column's handle spill past the table and trip the scroll
   container's overflow-x, adding a spurious scrollbar. The z-index is a local
   lift inside the cell's stacking context and deliberately NOT a place in the
   app-wide --z-index-* order. */
[data-terp="dataview-column-resizer"] {
  position: absolute;
  inset-block-start: 0;
  inset-inline-end: 0;
  width: 7px;
  height: 100%;
  cursor: col-resize;
  z-index: 1;
  touch-action: none;
}
/* System columns are pinned at pixel widths that ignore font size and density.
   Kept exactly as they were: a column-sizing model is on the debt list, and
   rewriting 40px as 2.5rem here would move them for any app whose root font
   size is not 16px. Scoped to th, which is where the width sits; the matching
   td wears the marker so the expand toggle has something to descend from. */
th[data-terp="dataview-expand-cell"],
th[data-terp="dataview-select-cell"] {
  width: 40px;
}
th[data-terp="dataview-actions-cell"] {
  width: 56px;
}
td[data-terp="dataview-actions-cell"] {
  text-align: right;
}
/* Visually hidden, twice over: the row's native activation button and the
   actions column's header text. The th qualifier is load-bearing — the actions
   BODY cell's only child is the row-actions cluster, and an unqualified
   descendant span would clip that out of the layout entirely. */
[data-terp="dataview-row-open"],
th[data-terp="dataview-actions-cell"] > span {
  position: absolute;
  width: 1px;
  height: 1px;
  padding: 0;
  margin: -1px;
  overflow: hidden;
  clip: rect(0 0 0 0);
  white-space: nowrap;
  border: 0;
}

/* DataView: the card layout ------------------------------------------------ */
/* The responsive stand-in for a row, so it reads the same cell-padding tokens:
   a card IS the row's padding, and having compact tighten the table while
   leaving the cards alone would make the attribute mean two things.

   The list has NO padding of its own. It is a direct child of the view, beside the toolbar
   and the pagination -- not inside the table's frame -- so the space-2 it used to carry inset
   every card 8px from the edge the toolbar, the pagination and the table frame all sit on.
   Measured at a phone width: toolbar 16-394px, cards 24-386px. The cards are the frame in
   this layout, so their edge is the one that lines up. */
[data-terp="dataview-card-list"] {
  list-style: none;
  margin: 0;
  padding: 0;
  display: grid;
  gap: var(--space-2);
}
[data-terp="dataview-card"] {
  display: grid;
  gap: var(--space-2);
  padding: var(--density-cell-pad-y) var(--density-cell-pad-x);
  background: var(--color-bg-surface);
  border: var(--border-width-thin) solid var(--color-border-subtle);
  border-radius: var(--radius-container);
  box-shadow: var(--shadow-surface);
}
/* Let the available track decide how many cards fit, including inside a split page. */
[data-terp="dataview-card-list"][data-layout="grid"] {
  grid-template-columns: repeat(auto-fill, minmax(min(100%, 19rem), 1fr));
  gap: var(--space-4);
}
/* For n tracks the gap is shared by the n cards. The minimum wins on a
   narrow track, including a split screen on a wide viewport. */
[data-terp="dataview-card-list"][data-columns="two"] {
  grid-template-columns: repeat(auto-fill, minmax(min(100%, max(17rem, (100% - var(--space-4)) / 2)), 1fr));
}
[data-terp="dataview-card-list"][data-columns="three"] {
  grid-template-columns: repeat(auto-fill, minmax(min(100%, max(17rem, (100% - 2 * var(--space-4)) / 3)), 1fr));
}
[data-terp="dataview-card-list"][data-columns="four"] {
  grid-template-columns: repeat(auto-fill, minmax(min(100%, max(15rem, (100% - 3 * var(--space-4)) / 4)), 1fr));
}
[data-terp="dataview-card-list"][data-layout="list"] [data-terp="dataview-card-body"] {
  container-type: inline-size;
}
[data-terp="dataview-card-list"][data-layout="list"] [data-terp="dataview-card"] {
  padding: var(--space-4) var(--space-5);
}
@container not ${NARROW_VIEWPORT} {
  [data-terp="dataview-card-list"][data-layout="list"] [data-terp="dataview-card-fields"] {
    grid-template-columns: minmax(0, 1fr) minmax(0, 3fr);
    gap: var(--space-4);
    align-items: center;
  }
  [data-terp="dataview-card-list"][data-layout="list"] [data-terp="dataview-card-fields"] > dl {
    grid-template-columns: repeat(auto-fit, minmax(min(100%, 9rem), 1fr));
    gap: var(--space-3);
  }
  [data-terp="dataview-card-list"][data-layout="list"] [data-terp="dataview-card-meta"] {
    grid-column: auto;
    grid-template-columns: minmax(0, 1fr);
    gap: var(--space-1);
  }
}
[data-terp="dataview-card-list"][data-layout="grid"] > li {
  display: grid;
  min-width: 0;
}
[data-terp="dataview-card-list"][data-layout="grid"] [data-terp="dataview-card"] {
  align-content: start;
  min-width: 0;
  padding: var(--card-padding);
  border-width: var(--card-border-width);
}
[data-terp="dataview-card-list"][data-layout="grid"] [data-terp="dataview-card-fields"] {
  gap: var(--space-3);
}
[data-terp="dataview-card-list"][data-layout="grid"] [data-terp="dataview-card-title"] {
  font-size: var(--font-size-lg);
}
[data-terp="dataview-card-list"][data-layout="grid"] [data-terp="dataview-card-fields"] > dl {
  row-gap: var(--space-2);
}
[data-terp="dataview-card"][data-clickable="true"] {
  cursor: pointer;
}
/* Tone outranks the resting surface on specificity alone — two attributes
   against one — so unlike the row's selection tint this needs no :not() and no
   source-order dependency. A card has no selected surface to compete with: the
   checkbox is the whole signal in card view. */
[data-terp="dataview-card"][data-tone="neutral"] {
  background: var(--color-neutral-100);
}
[data-terp="dataview-card"][data-tone="info"] {
  background: var(--color-status-info-soft);
}
[data-terp="dataview-card"][data-tone="success"] {
  background: var(--color-status-success-soft);
}
[data-terp="dataview-card"][data-tone="warning"] {
  background: var(--color-status-warning-soft);
}
[data-terp="dataview-card"][data-tone="danger"] {
  background: var(--color-status-danger-soft);
}
[data-terp="dataview-card-main"] {
  display: flex;
  align-items: flex-start;
  gap: var(--space-2);
}
/* The two inline-flex wrappers in the card head: the one stopping click
   propagation around the checkbox, and the row-actions cluster. Addressed
   structurally because that is all they are — a span whose only job is to be a
   box, in a place where only those two spans sit. */
[data-terp="dataview-card-main"] > span {
  display: inline-flex;
}
[data-terp="dataview-card-body"] {
  flex: 1;
  min-width: 0;
}
[data-terp="dataview-card-expanded"] {
  border-block-start: var(--border-width-thin) solid var(--color-border-subtle);
  padding-block-start: var(--space-2);
}
/* The auto-composed body: what the columns' mobileSlot meta produces when the
   caller supplies no renderCard. */
[data-terp="dataview-card-fields"] {
  display: grid;
  gap: var(--space-1);
}
[data-terp="dataview-card-heading"] {
  min-width: 0;
  overflow-wrap: anywhere;
}
[data-terp="dataview-card-title"] {
  font-weight: var(--font-weight-medium);
  font-size: .9375rem;
}
/* Share the label track across the facts of one card. Long values wrap in their own track. */
[data-terp="dataview-card-fields"] > dl {
  display: grid;
  grid-template-columns: fit-content(40%) minmax(0, 1fr);
  gap: var(--space-1) var(--space-3);
  margin: 0;
}
[data-terp="dataview-card-meta"] {
  display: grid;
  grid-template-columns: subgrid;
  grid-column: 1 / -1;
  align-items: baseline;
  color: var(--color-fg-muted);
  font-size: var(--font-size-caption);
  overflow-wrap: anywhere;
}
[data-terp="dataview-card-status"] {
  font-weight: var(--font-weight-medium);
}
[data-terp="dataview-card-meta"] > dd {
  min-width: 0;
  margin: 0;
  color: var(--color-fg-default);
  font-variant-numeric: tabular-nums;
}
/* The expand toggle, and the panel row it opens ---------------------------- */
/* The toggle wears the shared iconbutton marker rather than a name of its own,
   which is the third time the package has met this exact control: a bare
   chevron with no border, transparent, in muted ink. The toast dismisser and the
   combobox's clear button are the other two, and all three are addressed the
   same way — structurally, from the marked ancestor they sit in, because where
   it sits is the only thing distinguishing one from another.

   Two ancestors here, not one, and that is why this cannot key off the button.
   The same toggle renders in the table's expand column and in a card's head row.
   A descendant selector loose enough to cover both — anything like "an
   iconbutton inside a row" — would also catch an icon button an app renders
   inside one of its own cells, since a cell's content is arbitrary.

   Adopting the marker is an INTENTIONAL diff, and a hover-only one no baseline
   can see: the toggle gains the shared hover background and the transition every
   other icon button in the package already has. It had neither, which read as an
   oversight rather than a decision. */
[data-terp="dataview-expand-cell"] > [data-terp="iconbutton"],
[data-terp="dataview-card-main"] > [data-terp="iconbutton"] {
  display: inline-flex;
  padding: var(--space-1);
  background: transparent;
  border: none;
  border-radius: var(--radius-sm);
  cursor: pointer;
  color: var(--color-fg-subtle);
}
/* The panel cell spans every column. Its block padding follows density like any
   other cell; its inline padding is deliberately one step wider than a cell's
   and stays on the spacing scale, because the extra inset is what reads as
   "this belongs to the row above" rather than as another row. */
[data-terp="dataview-expanded-cell"] {
  padding: var(--density-cell-pad-y) var(--space-4);
  background: var(--color-neutral-100);
  border-block-end: var(--border-width-thin) solid var(--color-border-subtle);
}

/* DataView: the pagination bar --------------------------------------------- */
/* The bar reads only the inline half of the cell padding, with --space-2
   vertically, so its left edge stays flush with the first cell's text at either
   density — the same bargain the toolbar strikes at the other end of the box. */
/* min-height is what lets the bar say nothing. While the total is unknown the range span
   is empty and the pager is absent, so without a floor the bar collapses to its padding and
   the whole footer jumps the moment the count lands -- which is the layout shift the
   fixed-height skeleton above it exists to avoid. One line box of the bar's own type. */
[data-terp="dataview-pagination"] {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-3);
  flex-wrap: wrap;
  padding-block: var(--space-2);
  min-height: calc(var(--font-size-sm) * var(--font-line-height-base) + 2 * var(--space-2));
  box-sizing: border-box;
  font-size: var(--font-size-sm);
  color: var(--color-fg-subtle);
}
[data-terp="dataview-pager"] {
  display: inline-flex;
  align-items: center;
  gap: var(--space-2);
}
/* The four arrows: outlined icon buttons, addressed from the pager for the same
   reason the calendar's month arrows are addressed from the calendar header.
   The 2rem height is a literal and stays one: it happens to equal
   --density-compact-control-min-height, but reading that token would say these
   arrows are pinned to the compact scale, and moving the compact scale from
   theme.css would then resize a control at comfortable density. A small-control
   step in the density family is the honest fix and nothing has asked for one. */
[data-terp="dataview-pager"] > [data-terp="iconbutton"] {
  display: inline-flex;
  align-items: center;
  min-height: 2rem;
  padding: var(--space-1) var(--space-2);
  background: var(--color-bg-surface);
  border: var(--border-width-thin) solid var(--color-border-subtle);
  border-radius: var(--radius-control);
  cursor: pointer;
  color: var(--color-fg-muted);
}

/* DataView: the per-row action cluster ------------------------------------- */
[data-terp="dataview-row-actions"] {
  display: inline-flex;
  align-items: center;
  justify-content: flex-end;
  gap: var(--space-1);
}
/* The custom-control wrappers, addressed structurally rather than named: a span
   whose only job is to be a box, and the only span that is a DIRECT child here.
   Checked rather than assumed — the inline actions are buttons and the overflow
   menu's root is Popover's div, so neither is caught by this. */
[data-terp="dataview-row-actions"] > span {
  display: inline-flex;
}
/* An inline action: a bordered text-and-icon control. The font pair is
   order-dependent and stays in this order — the font shorthand resets font-size,
   so inheriting the row's font and THEN stepping the size down is the sequence
   that produces small text rather than inherited text. */
[data-terp="dataview-inline-action"] {
  font: inherit;
  font-size: var(--font-size-sm);
  display: inline-flex;
  align-items: center;
  min-height: 2rem;
  gap: var(--space-1);
  padding: var(--space-1) var(--space-2);
  background: transparent;
  border: var(--border-width-thin) solid var(--color-border-subtle);
  border-radius: var(--radius-control);
  cursor: pointer;
  color: var(--color-neutral-700);
}
/* The leading icon: the only span inside the control, its sibling being a text
   node. */
[data-terp="dataview-inline-action"] > span {
  display: inline-flex;
}
/* Destructive is the same vocabulary MenuItem already uses for the same idea, so
   the attribute name is data-destructive there and here rather than a second
   spelling of one concept. */
[data-terp="dataview-inline-action"][data-destructive="true"] {
  color: var(--color-status-danger);
}

/* DataView: the view-options panel ----------------------------------------- */
/* The panel content. It carries data-owner="dataview-column-settings" on the
   portalled panel too, so a panel-level rule has somewhere to hang if this ever
   needs geometry a menu's panel does not have. */
/* No rule for the trigger's text: [data-terp="menu-trigger"] already declares
   font-size: var(--font-size-sm) and the span inherits it, so a marker here would
   be a name and a rule that change nothing — which is the offence the density
   tokens were deleted for, in miniature. The span stays unmarked deliberately. */
[data-terp="dataview-column-settings"] {
  display: grid;
  gap: var(--space-1);
}
[data-terp="dataview-column-settings-title"] {
  padding: var(--space-1) var(--space-2);
  font-size: var(--font-size-sm);
  font-weight: var(--font-weight-medium);
  color: var(--color-fg-subtle);
}
[data-terp="dataview-column-option"] {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  padding: var(--space-1) var(--space-2);
  border-radius: var(--radius-sm);
}
/* The checkbox and its column name. The only label in the panel, so it is
   reached structurally rather than named. */
[data-terp="dataview-column-option"] > label {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  flex: 1;
  cursor: pointer;
  font-size: var(--font-size-sm);
}
/* The reorder arrows, which now wear the shared icon-button marker — the fourth
   instance of the bare-chevron archetype, after the toast dismisser, the
   combobox's clear button and the expand toggle. Same structural treatment: the
   geometry hangs off the row they sit in. */
[data-terp="dataview-column-option"] > [data-terp="iconbutton"] {
  display: inline-flex;
  padding: var(--space-1);
  background: transparent;
  border: none;
  border-radius: var(--radius-sm);
  cursor: pointer;
  color: var(--color-neutral-700);
}

/* Resource list ------------------------------------------------------------ */
/* The plain listing screen: a write-gated create row, then the rows. The DataView is
   the same job at scale, and this one stays deliberately simple, so its rules are
   geometry plus two inks.

   The create row keeps its flex layout and the input keeps flex: 1 as a RULE rather
   than becoming a 1fr auto grid, and that is a move rather than a decision. With
   flex: 1 the input's basis is 0 so it may shrink below its intrinsic width; a 1fr
   track floors at min-content instead. The two agree at this list's 40rem cap, so
   swapping them would have changed nothing anybody could see until some narrower
   container found the difference — which is the kind of diff this migration exists
   not to introduce.

   Neither paragraph resets its margin, and that is verbatim rather than an
   oversight: both are <p> elements whose default margin is what separates them from
   the form above and the rows below. Adding margin: 0 here would move the rows. */
[data-terp="resource-list"] {
  display: grid;
  align-content: start;
  /* A native input's intrinsic width and unbroken values must not set
     the minimum size of a page or of a list sharing a row with a panel. */
  grid-template-columns: minmax(0, 1fr);
  min-width: 0;
  overflow-wrap: anywhere;
  gap: var(--space-4);
  max-width: 40rem;
}
[data-terp="resource-list-create"] {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-2);
}
[data-terp="resource-list-create"] > [data-terp="input"] {
  min-width: 0;
  flex: 1 1 9rem;
}
[data-terp="resource-list-error"] {
  color: var(--color-status-danger);
}
[data-terp="resource-list-empty"],
[data-terp="resource-list-saved"] {
  color: var(--color-fg-muted);
}
[data-terp="resource-list-items"] {
  list-style: none;
  margin: 0;
  padding: 0;
  display: grid;
  gap: var(--space-2);
}
[data-terp="resource-list-row"] {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-3);
  padding: var(--space-3);
  background: var(--color-bg-surface);
  border: var(--border-width-thin) solid var(--color-border-subtle);
  border-radius: var(--radius-container);
  box-shadow: var(--shadow-surface);
}

/* Empty / error / loading states ------------------------------------------- */
[data-terp="empty-state"] {
  display: grid;
  justify-items: center;
  gap: var(--space-3);
  padding: var(--space-8) var(--space-6);
  text-align: center;
  color: var(--color-fg-muted);
  background: var(--color-bg-surface);
  border: var(--border-width-thin) solid var(--color-border-subtle);
  border-radius: var(--radius-container);
  box-shadow: var(--shadow-surface);
}
/* Compact: a section's emptiness rather than the page's. Same frame and same words,
   laid out as a row — the glyph beside the text instead of above it — so two of
   these stacked read as two quiet sections rather than 480px of repeated poster. */
[data-terp="empty-state"][data-size="compact"] {
  grid-template-columns: auto 1fr;
  justify-items: start;
  align-items: center;
  gap: var(--space-2) var(--space-3);
  padding: var(--space-3) var(--space-4);
  text-align: start;
}
[data-terp="empty-state"][data-size="compact"] > [data-terp="empty-state-title"] {
  font-size: var(--font-size-sm);
}
[data-terp="empty-state"][data-size="compact"] > [data-terp="empty-state-description"],
[data-terp="empty-state"][data-size="compact"] > :not([data-terp="empty-state-icon"]):not([data-terp="empty-state-title"]) {
  grid-column: 2;
}
[data-terp="empty-state-icon"] {
  color: var(--color-neutral-400);
  display: inline-flex;
}
[data-terp="empty-state-title"] {
  margin: 0;
  color: var(--color-neutral-900);
  font-family: var(--font-family-heading);
  font-size: var(--font-size-base);
  font-weight: var(--font-weight-heading);
}
[data-terp="empty-state-description"] {
  color: var(--color-fg-muted);
  font-size: var(--font-size-sm);
  line-height: 1.5;
  max-width: 36ch;
}
[data-terp="error-state"] {
  display: grid;
  justify-items: center;
  gap: var(--space-3);
  padding: var(--space-6);
  text-align: center;
  color: var(--color-neutral-700);
  background: var(--color-status-danger-soft);
  border: 1px solid var(--color-status-danger);
  border-radius: var(--radius-container);
}
[data-terp="error-state-icon"] {
  color: var(--color-status-danger);
  display: inline-flex;
}
[data-terp="error-state-title"] {
  margin: 0;
  color: var(--color-status-danger);
  font-family: var(--font-family-heading);
  font-size: var(--font-size-base);
  font-weight: var(--font-weight-heading);
}
[data-terp="error-state-description"] {
  color: var(--color-neutral-700);
  font-size: var(--font-size-sm);
  line-height: 1.5;
  max-width: 48ch;
}
[data-terp="loading-state"] {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: var(--space-2);
  padding: var(--space-6);
  color: var(--color-fg-subtle);
  font-size: var(--font-size-sm);
}
[data-terp="loading-state-spinner"] {
  color: var(--color-fg-accent);
}
/* The ring's box is inline (the caller passes a pixel size); everything about
   how it sits on the line is not. */
[data-terp="spinner-ring"] {
  display: inline-block;
  vertical-align: middle;
  line-height: 0;
}
[data-terp="spinner-ring"] > svg {
  display: block;
}

/* Icons -------------------------------------------------------------------- */
/* Icon takes any CSS length for its size, so width/height stay inline; the box
   it draws them in does not vary. */
[data-terp="icon"] {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  line-height: 1;
  color: inherit;
}
[data-terp="nav-icon"] {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 1.25rem;
  height: 1.25rem;
  flex: 0 0 1.25rem;
  font-size: 1rem;
  line-height: 1;
}
[data-terp="nav-icon-fallback"] {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 100%;
  height: 100%;
  border-radius: var(--radius-sm);
  background: var(--color-brand-primary-soft);
  color: var(--color-fg-accent);
  font-size: 0.7em;
  font-weight: var(--font-weight-medium);
  line-height: 1;
}

/* Combobox ----------------------------------------------------------------- */
/* The text box keeps the shared input marker, so it inherits the whole control
   surface; role="combobox" is already on it for ARIA and distinguishes its
   geometry here without minting an attribute for something the element
   already says. The extra inline-end padding reserves the clear button's box. */
input[data-terp="input"][role="combobox"] {
  width: 100%;
  min-width: 0;
  padding: 0 calc(var(--space-3) + 1.5rem) 0 var(--space-3);
}
[data-terp="combobox"],
[data-terp="combobox-field"] {
  position: relative;
  display: grid;
}
/* Multiple: the tokens share the field's box with the input, wrapping onto as many rows
   as the selection needs. A fixed-height field would either clip the third token or
   reserve room for tokens nobody has chosen — and a set-valued field whose height never
   changes is lying about how much is in it.

   The input keeps a minimum inline size so a filter is still typeable when the tokens have
   taken most of a row, and flex-basis 0 so it yields to them rather than pushing the last
   token out of the box. */
[data-terp="combobox-field"][data-multiple="true"] {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: var(--space-1);
  padding: var(--space-1);
  border: var(--border-width-thin) solid var(--color-border-strong);
  border-block-end-width: clamp(1px, var(--field-baseline-width), 4px);
  /* It wraps onto rows, so it is capped like a textarea's corner (see the text controls). */
  border-radius: min(var(--radius-field), var(--radius-container));
  background: var(--color-bg-surface);
}
[data-terp="combobox-field"][data-multiple="true"] > [data-terp="input"] {
  flex: 1 1 0;
  min-inline-size: 6rem;
  border: none;
  background: transparent;
  padding-inline: var(--space-1);
}
[data-terp="combobox-token"] {
  display: inline-flex;
  align-items: center;
  gap: var(--space-1);
  padding-block: 0;
  padding-inline: var(--space-2);
  font-size: var(--font-size-sm);
  color: var(--color-neutral-900);
  background: var(--color-neutral-100);
  border: var(--border-width-thin) solid var(--color-border-subtle);
  border-radius: var(--radius-sm);
  /* Matches the control height a token sits beside, so a row of tokens and the input
     share one baseline instead of the tokens riding high. */
  min-block-size: calc(var(--density-control-min-height) - var(--space-2));
}
/* The remove control is a real button and a real tab stop, which is the accessible half of
   the Backspace shortcut rather than a duplicate of it: the shortcut is discoverable only if
   you already know it, and a token nobody can reach by keyboard cannot be removed by one. */
[data-terp="combobox-token-remove"] {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  min-inline-size: var(--space-4);
  min-block-size: var(--space-4);
  padding: 0;
  color: var(--color-fg-muted);
  background: transparent;
  border: none;
  border-radius: var(--radius-sm);
  cursor: pointer;
  line-height: 1;
}
[data-terp="combobox-token-remove"]:hover:not(:disabled) {
  color: var(--color-neutral-900);
  background: var(--color-neutral-200);
}
[data-terp="combobox-token-remove"]:disabled {
  cursor: not-allowed;
  opacity: 0.5;
}
/* Addressed structurally rather than by a marker of its own: it is an
   iconbutton, and the only thing distinguishing it is where it sits. */
[data-terp="combobox-field"] > [data-terp="iconbutton"] {
  position: absolute;
  inset-inline-end: var(--space-1);
  inset-block-start: 50%;
  transform: translateY(-50%);
  border: none;
  background: transparent;
  color: var(--color-fg-subtle);
  cursor: pointer;
  min-width: 1.75rem;
  min-height: 1.75rem;
  border-radius: var(--radius-sm);
}
/* Stacked at the popover level, which is what this is: an anchored disclosure
   panel. It read --z-index-drawer, and was the token's only reader anywhere —
   while the actual drawer, AppShell's mobile sidebar, hardcodes 50. So the one
   binding that existed pointed at the wrong level. The drawer token keeps its
   place in the family because AppShell's own migration is its reader; it is a
   pending consumer, not an unread token. */
[data-terp="combobox-list"] {
  position: absolute;
  inset-inline-start: 0;
  inset-inline-end: 0;
  inset-block-start: calc(100% + var(--space-1));
  z-index: var(--z-index-popover);
  display: grid;
  gap: var(--space-1);
  max-height: 16rem;
  overflow-y: auto;
  padding: var(--space-1);
  background: var(--color-neutral-0);
  border: var(--border-width-thin) solid var(--color-border-default);
  border-radius: var(--radius-container);
  box-shadow: var(--shadow-lg);
}
[data-terp="combobox-option"] {
  font-family: var(--font-family-sans);
  font-size: var(--font-size-sm);
  font-weight: var(--font-weight-normal);
  line-height: 1.25;
  text-align: left;
  padding: var(--space-2) var(--space-3);
  border: none;
  border-radius: var(--radius-sm);
  background: transparent;
  color: var(--color-neutral-900);
  cursor: pointer;
}
[data-terp="combobox-empty"] {
  padding: var(--space-2) var(--space-3);
  color: var(--color-fg-subtle);
  font-size: var(--font-size-sm);
}

/* Date pickers ------------------------------------------------------------- */
/* The trigger is a button wearing the input surface, so the element type is
   again what separates its geometry from the three text controls. */
button[data-terp="input"] {
  min-height: var(--density-control-min-height);
  width: 100%;
  display: inline-flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-2);
  padding: 0 var(--space-3);
  line-height: 1.2;
  cursor: pointer;
}
button[data-terp="input"][data-placeholder="true"] {
  color: var(--color-fg-subtle);
}
[data-terp="calendar"] {
  display: grid;
  gap: var(--space-2);
  min-width: 18rem;
}
[data-terp="calendar-header"] {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-2);
}
[data-terp="calendar-header"] > [data-terp="iconbutton"] {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 2rem;
  height: 2rem;
  border: var(--border-width-thin) solid var(--color-border-subtle);
  border-radius: var(--radius-control);
  background: transparent;
  color: var(--color-neutral-700);
  cursor: pointer;
}
/* The title takes the space between the two button pairs, so the year and month buttons on
   each side sit together rather than being spread by space-between. It does not wrap: the
   four buttons leave the longest month name about its own width at 18rem, and a panel that
   grows a little reads better than a month name broken over two lines. */
[data-terp="calendar-title"] {
  flex: 1;
  text-align: center;
  white-space: nowrap;
  font-weight: var(--font-weight-semibold);
  color: var(--color-neutral-900);
}
/* The month grid holds six week rows; each row holds seven day cells. The split is
   what makes the ARIA grid valid, and the two gaps below are the one token the flat
   42-cell grid used for both axes, so the cells land unmoved. */
[data-terp="calendar-grid"] {
  display: grid;
  gap: var(--space-1);
}
[data-terp="calendar-week"] {
  display: grid;
  grid-template-columns: repeat(7, 1fr);
  gap: var(--space-1);
}
/* The weekday initials and the days outside the visible month are the calendar's two
   subdued surfaces, and both take the SEMANTIC subtle ink rather than a ramp step. The
   distinction is not cosmetic: token-pairs.json declares subtle-on-surface, so the
   contrast gate measures this pairing in every theme, while --color-neutral-500 is the
   raw step and two palettes deliberately lift --color-fg-subtle above it (midnight
   #8b949e vs #7d8590, twilight #a294bd vs #9d90b8) — exactly the correction 0.7.0 made
   after axe found neutral-500 used as muted copy. The weekday row is aria-hidden, so
   axe can never report it: an undeclared pairing there is permanently unmeasured. */
[data-terp="calendar-weekday"] {
  text-align: center;
  font-size: var(--font-size-xs);
  color: var(--color-fg-subtle);
}
[data-terp="calendar-day"] {
  font-family: var(--font-family-sans);
  font-size: var(--font-size-sm);
  font-weight: var(--font-weight-normal);
  line-height: 1.25;
  min-height: 2rem;
  border: var(--border-width-thin) solid transparent;
  border-radius: var(--radius-control);
  background: transparent;
  color: var(--color-neutral-900);
  cursor: pointer;
}
/* A day outside the visible month still occupies its grid cell — it is dimmed rather
   than hidden so the weeks keep their shape. Dimmed by INK, not by opacity, and that
   was a real defect rather than a preference: opacity: 0.45 composited the body ink
   against the panel to an effective colour that fails WCAG AA in all five themes
   (measured — light 2.93:1, dark 3.93:1, midnight 4.25:1, twilight 4.05:1, contrast
   3.36:1). Nothing could see it. axe never reached the subtree because nothing in the
   repo opened a calendar, and the static gate measures declared token PAIRINGS, which a
   composite of one token against another is not. The subtle ink is 4.76:1 at worst.

   Opacity also dimmed the cell's background, so an out-of-month day that is selected or
   inside a range used to render as a washed-out chip; it now paints at full strength,
   because a selected day should read as selected whichever month owns it. */
[data-terp="calendar-day"][data-outside-month="true"] {
  color: var(--color-fg-subtle);
}

/* Fields ------------------------------------------------------------------- */
[data-terp="field"],
[data-terp="field-label"],
[data-terp="field-body"] {
  display: grid;
  gap: var(--space-1);
}
/* The body holds its control at the control's own height. Where fields share lines, a body is
   stretched to the tallest body on its line -- a neighbour's control AND its hint -- and its
   grid track stretched with it, so a field with no hint grew a control half again as tall as
   the one beside it. align-content: start keeps the tracks their content's height and leaves
   the spare space below, where a hint would have been. */
[data-terp="field-body"] {
  align-content: start;
}
[data-terp="field-label-text"] > small {
  margin-inline-start: var(--space-2);
  color: var(--color-fg-muted);
  font-size: var(--font-size-xs);
  font-weight: var(--font-weight-normal);
}
[data-terp="field-label-text"] {
  font-weight: var(--font-weight-medium);
  font-size: var(--font-size-sm);
  color: var(--color-neutral-700);
}
/* The envelope for the three self-labelling controls (Switch, Checkbox, RadioGroup),
   which cannot use [data-terp="field"]: that one is a <label> wrapping its control, and
   these render their own. The justify-items:start is the load-bearing declaration — the
   control's own <label> is inline-flex, and a stretched grid item would grow its click
   target to the full column, so clicking empty space far from the text would toggle it. */
[data-terp="control-field"] {
  display: grid;
  gap: var(--space-1);
  justify-items: start;
}
/* The hint and the error as one box. It is emitted only when there is something to say, so
   a field with neither renders no envelope and no row -- see useControlMessages. The grid
   restates the gap the field used to put between two loose spans, so a field outside a row
   is unchanged to the pixel; justify-items keeps each message as wide as its own text
   rather than as wide as the field, which is what a stretched grid item would do. */
[data-terp="field-messages"] {
  display: grid;
  gap: var(--space-1);
  justify-items: start;
}
[data-terp="field-hint"] {
  color: var(--color-fg-muted);
  font-size: var(--font-size-xs);
}
[data-terp="field-error"] {
  color: var(--color-status-danger);
  font-size: var(--font-size-xs);
  font-weight: var(--font-weight-medium);
}


/* Field rows --------------------------------------------------------------- */
/* Three shared lines -- label, control, messages -- and each field a subgrid of them.

   THE BASE RULE IS THE NARROW SHAPE, mobile-first like SplitPage's panes and DetailList's
   columns: one column, each field full width, no subgrid and no alignment problem to solve.
   Everything below is the wide block's job. Declared this way round because three controls
   and an action do not fit a phone at any gap, so the row a caller writes is the one that
   has to give way, not the viewport.

   justify-content: start so the tracks take their content's width and the row does not
   stretch four controls across a 1600px page. grid-auto-columns keeps each track floored at
   zero -- an auto track floors at min-content, which a long option label would push past its
   container, the same failure DetailList's minmax(0, 1fr) exists to stop.

   ROW-GAP LIVES ON THE PARENT AND NOT ON THE SUBGRID. A subgrid takes its parent's gutters
   unless it declares its own, and a field that declared one would space its own three lines
   while the row's other tracks kept the parent's -- so a bare button, which is not a subgrid,
   sat 2px above every control on the row. Measured; it reads as a button that is almost
   aligned, which is worse than one that is obviously not. */
[data-terp="field-row"] {
  display: grid;
  row-gap: var(--space-1);
  column-gap: var(--space-2);
}
/* The gap prop, column only. Declared after the base rule for the reason DetailList's own
   roll-call is: both weigh the same, so source order is the only thing deciding, and
   backwards the prop silently does nothing. */
[data-terp="field-row"][data-gap="0"] { column-gap: var(--space-0); }
[data-terp="field-row"][data-gap="1"] { column-gap: var(--space-1); }
[data-terp="field-row"][data-gap="2"] { column-gap: var(--space-2); }
[data-terp="field-row"][data-gap="3"] { column-gap: var(--space-3); }
[data-terp="field-row"][data-gap="4"] { column-gap: var(--space-4); }
[data-terp="field-row"][data-gap="6"] { column-gap: var(--space-6); }
[data-terp="field-row"][data-gap="8"] { column-gap: var(--space-8); }
/* Quiet actions ------------------------------------------------------------ */
/* A value and the action attached to it, where the action is quiet until someone reaches for
   it. The row itself is unconditional -- inline-flex so it sits inside a sentence or a table
   cell rather than claiming a block, and baseline-aligned so a chip and its button sit on the
   value's own reading line. Only the FADE is conditional, and the whole of the condition is
   in the query below. */
[data-terp="quiet-actions"] {
  display: inline-flex;
  align-items: baseline;
  gap: var(--space-1);
}
[data-terp="quiet-actions"][data-gap="0"] { gap: var(--space-0); }
[data-terp="quiet-actions"][data-gap="1"] { gap: var(--space-1); }
[data-terp="quiet-actions"][data-gap="2"] { gap: var(--space-2); }
[data-terp="quiet-actions"][data-gap="3"] { gap: var(--space-3); }
[data-terp="quiet-actions"][data-gap="4"] { gap: var(--space-4); }
[data-terp="quiet-actions"][data-gap="6"] { gap: var(--space-6); }
[data-terp="quiet-actions"][data-gap="8"] { gap: var(--space-8); }
/* The slot holds the actions together and keeps them on the value's line. It exists at every
   width and in every pointer mode, because it is what reserves the space: the fade changes
   opacity and never layout, so nothing on the row moves when a pointer arrives. A value that
   reflows under the cursor is a value you cannot click. */
[data-terp="quiet-actions-slot"] {
  display: inline-flex;
  align-items: center;
  gap: var(--space-1);
  transition: opacity var(--motion-duration-fast) var(--motion-easing-standard);
}
/* THE ONLY hover-capability query in this sheet, and it is a correctness gate rather than a
   refinement. On a touch screen there is no hover to reveal anything, so an unconditional
   rule would leave the action permanently invisible and permanently tappable -- a control
   that is operable and unfindable, which is worse than a busy row. Where hovering exists the
   action fades in on hover of the ROW, so reaching for the value reveals its action, and on
   :focus-within, because opacity does not remove an element from the tab order and a keyboard
   user must never be sent to a control they cannot see.

   Introducing a media feature the sheet has not used before is a mechanism change; it is
   justified here because the alternative is not a worse-looking row but an unusable one, and
   styles.test.ts pins both halves so neither can be dropped without the other being noticed.

   No prefers-reduced-motion clause is needed: that block already sets transition: none on
   every [data-terp] element, and this slot is one. */
@media (hover: hover) {
  [data-terp="quiet-actions"] [data-terp="quiet-actions-slot"] {
    opacity: 0;
  }
  [data-terp="quiet-actions"]:hover [data-terp="quiet-actions-slot"],
  [data-terp="quiet-actions"]:focus-within [data-terp="quiet-actions-slot"] {
    opacity: 1;
  }
}

/* Meters ------------------------------------------------------------------- */
/* A bar and the value printed beside it. inline-flex so a meter sits in a sentence or a
   DetailList value as readily as in a stack, and it sets no colour and no size on the value:
   the printed number is text in its row and reads at that row's ink and step, which is also
   what keeps its contrast the row's own declared pairing rather than a new one. */
[data-terp="meter"] {
  display: inline-flex;
  align-items: center;
  gap: var(--space-2);
  max-inline-size: 100%;
}
/* The bar is the native element, so the browser draws the proportion from its attributes and
   nothing here needs a width that depends on the value. A fixed measure rather than a bar
   that grows with its container, because meters are read against each other: two bars of
   different lengths make a 60% and a 40% impossible to compare at a glance. 10rem is what the
   narrowest hub card -- 16rem, less its padding -- holds beside a three-digit percentage
   without shrinking; below that it shrinks, to a floor.

   An inline-size and not a flex-basis, and that was measured rather than chosen: an
   inline-flex root sizes itself from its items' own widths, and a meter's own width is the
   element's intrinsic 5em. With the measure written as a basis the bar came out 70px in a
   14px list and 80px in a 16px sentence -- a length set by the surrounding type.

   The track is --color-bg-inset, a recess, and every fill below holds 3:1 against it in all
   five themes -- declared in token-pairs.json, so the gate measures it rather than this
   comment. */
[data-terp="meter-bar"] {
  appearance: none;
  flex: 0 1 auto;
  inline-size: 10rem;
  min-inline-size: 4rem;
  block-size: var(--space-2);
  margin: 0;
  border: 0;
  border-radius: var(--radius-full);
  background: var(--color-bg-inset);
}
/* In a table cell the measure is shorter, and still one measure for the whole column, so its
   bars compare as any meters do. An automatic table layout sizes a column from what its cells
   cannot shrink below, and a 10rem bar beside its value made a bar column some 13rem wide
   however narrow it was declared -- the names and identifiers beside it wrapped to make room. */
[data-terp="dataview-table"] td [data-terp="meter-bar"] {
  inline-size: 6rem;
}
/* Blink draws the track and the fill as pseudo-elements, one per region, and this is the
   block the screenshot lane sees; WebKit documents the same pseudo-elements, and no lane runs
   it. Each engine's selectors are their own rules and must
   stay that way: a selector list naming a pseudo-element the engine does not know is invalid
   as a whole, and the engine drops the entire rule -- measured, the adopted sheet keeps every
   rule here in Chromium and drops only the -moz ones below. */
[data-terp="meter-bar"]::-webkit-meter-bar {
  block-size: 100%;
  border: 0;
  border-radius: var(--radius-full);
  background: var(--color-bg-inset);
}
[data-terp="meter-bar"]::-webkit-meter-optimum-value,
[data-terp="meter-bar"]::-webkit-meter-suboptimum-value,
[data-terp="meter-bar"]::-webkit-meter-even-less-good-value {
  border-radius: var(--radius-full);
  background: var(--color-fg-accent);
}
/* The bands, keyed on the region Meter computes rather than on which pseudo-element the
   engine chose. Unbanded, the browser still puts every value in its "optimum" region -- so
   styling by the engine's choice would paint a bare quota in the success tone, a judgement
   nobody made. The attribute is only stamped when a band is declared. */
[data-terp="meter-bar"][data-region="optimum"]::-webkit-meter-optimum-value,
[data-terp="meter-bar"][data-region="optimum"]::-webkit-meter-suboptimum-value,
[data-terp="meter-bar"][data-region="optimum"]::-webkit-meter-even-less-good-value {
  background: var(--color-status-success);
}
[data-terp="meter-bar"][data-region="suboptimum"]::-webkit-meter-optimum-value,
[data-terp="meter-bar"][data-region="suboptimum"]::-webkit-meter-suboptimum-value,
[data-terp="meter-bar"][data-region="suboptimum"]::-webkit-meter-even-less-good-value {
  background: var(--color-status-warning);
}
[data-terp="meter-bar"][data-region="even-less-good"]::-webkit-meter-optimum-value,
[data-terp="meter-bar"][data-region="even-less-good"]::-webkit-meter-suboptimum-value,
[data-terp="meter-bar"][data-region="even-less-good"]::-webkit-meter-even-less-good-value {
  background: var(--color-status-danger);
}
/* Gecko draws the element itself as the track and one ::-moz-meter-bar as the fill. NO LANE
   SEES THESE: the workbench runs one browser, and that browser drops them. They are written
   to Gecko's documented pseudo-element, unmeasured, and pinned in Meter.test.tsx so that at
   least deleting or retoning one is noticed. */
[data-terp="meter-bar"]::-moz-meter-bar {
  border-radius: var(--radius-full);
  background: var(--color-fg-accent);
}
[data-terp="meter-bar"][data-region="optimum"]::-moz-meter-bar {
  background: var(--color-status-success);
}
[data-terp="meter-bar"][data-region="suboptimum"]::-moz-meter-bar {
  background: var(--color-status-warning);
}
[data-terp="meter-bar"][data-region="even-less-good"]::-moz-meter-bar {
  background: var(--color-status-danger);
}
/* The value is the root's BASELINE, which is what puts a meter on the line of the text around
   it: the printed number sits on the baseline its label sits on, and the bar is centred on the
   number. Without it the root takes its baseline from the bar, whose own is its bottom edge.
   Tabular figures, so a value that changes does not change width and walk the row around. */
[data-terp="meter-value"] {
  align-self: baseline;
  font-variant-numeric: tabular-nums;
  white-space: nowrap;
}

/* Charts (ADR 0158, ADR 0169 §6) -------------------------------------------- */
/* A chart is a tile on the surface, the rung where data is read, as a figure is: the surface,
   its hairline and its small shadow. Every mark is SVG geometry in attributes and every colour
   is a rule here, keyed on the markers and on data-series / data-tone, so nothing is styled
   inline. The marks' colours hold 3:1 against the surface, declared in token-pairs.json; the
   gridlines are decorative and declare nothing. */
[data-terp="trend-chart"],
[data-terp="bar-chart"],
[data-terp="proportion-bar"] {
  display: flex;
  flex-direction: column;
  gap: var(--space-3);
  min-width: 0;
  margin: 0;
  padding: var(--space-4);
  box-sizing: border-box;
  border: var(--border-width-thin) solid var(--color-border-subtle);
  border-radius: var(--radius-container);
  box-shadow: var(--shadow-surface);
  background: var(--color-bg-surface);
  color: var(--color-fg-default);
}
[data-terp="chart-caption"] {
  color: var(--color-fg-default);
  font-size: var(--font-size-sm);
  font-weight: var(--font-weight-semibold);
  line-height: var(--font-line-height-snug);
}
/* The plot beside its value axis, and the period labels under the plot only. The axis takes
   three ticks in two equal steps, so space-between puts each label on its gridline with no
   position of its own; the plot's height is the axis's height. */
[data-terp="chart-body"] {
  display: grid;
  grid-template-columns: auto minmax(0, 1fr);
  column-gap: var(--space-2);
  row-gap: var(--space-1);
}
[data-terp="chart-axis"] {
  display: flex;
  flex-direction: column;
  justify-content: space-between;
  block-size: 10rem;
  color: var(--color-fg-muted);
  font-size: var(--font-size-xs);
  line-height: var(--font-line-height-tight);
  text-align: end;
  font-variant-numeric: tabular-nums;
}
/* The top and foot labels straddle their gridlines rather than hang from the one and stand on
   the other: half a line out of the axis's box each, so all three sit centred on their lines. */
[data-terp="chart-axis"] > :first-child {
  margin-block-start: -0.6em;
}
[data-terp="chart-axis"] > :last-child {
  margin-block-end: -0.6em;
}
[data-terp="chart-plot"] {
  display: block;
  inline-size: 100%;
  block-size: 10rem;
  overflow: visible;
}
[data-terp="chart-gridline"] {
  stroke: var(--color-neutral-200);
  stroke-width: 1;
  vector-effect: non-scaling-stroke;
}
[data-terp="trend-chart-line"] {
  fill: none;
  stroke: var(--color-chart-1);
  stroke-width: 2;
  stroke-linecap: round;
  stroke-linejoin: round;
  vector-effect: non-scaling-stroke;
}
[data-terp="trend-chart-area"] {
  fill: var(--color-chart-1);
  fill-opacity: 0.15;
}
[data-terp="trend-chart-column"] {
  fill: var(--color-chart-1);
}
/* The earlier period: the subtle ink, dashed, behind the series, so the two read apart by
   weight and by pattern as well as by colour. */
[data-terp="trend-chart-comparison"] {
  fill: none;
  stroke: var(--color-fg-subtle);
  stroke-width: 1.5;
  stroke-dasharray: 4 3;
  vector-effect: non-scaling-stroke;
}
/* A point with no neighbour -- a series of one, or a value between two gaps -- is a dot: a line
   needs two points, and a polyline of one is never stroked. It is a zero-length stroke with a
   round cap, so the plot's stretch cannot turn it into an ellipse the way a circle would. */
[data-terp="trend-chart-dot"] {
  fill: none;
  stroke: var(--color-chart-1);
  stroke-width: 6;
  stroke-linecap: round;
  vector-effect: non-scaling-stroke;
}
[data-terp="trend-chart-dot"][data-series="comparison"] {
  stroke: var(--color-fg-subtle);
  stroke-width: 4;
}
/* The period labels: a line's first, middle and last at the ends and the centre; a column
   chart's under each column in a slot of its own, the ones not printed still holding their
   place, so a label sits under its column. */
[data-terp="chart-labels"] {
  grid-column: 2;
  display: flex;
  justify-content: space-between;
  gap: var(--space-2);
  min-width: 0;
  color: var(--color-fg-muted);
  font-size: var(--font-size-xs);
}
/* No gap between a column chart's label slots: each is exactly its column's band, or the
   labels drift off their columns by the gaps they add up. */
[data-terp="chart-labels"][data-mark="columns"] {
  gap: 0;
}
/* A printed label is centred on its column and may be wider than its band: it overflows to
   both sides, over the neighbours that print nothing, rather than being cut to the band. */
[data-terp="chart-labels"][data-mark="columns"] > span {
  flex: 1 1 0;
  min-width: 0;
  display: flex;
  justify-content: center;
  white-space: nowrap;
}
/* A single point stands in the middle of the plot, and so does its label. */
[data-terp="chart-labels"] > :only-child {
  margin-inline: auto;
}
[data-terp="chart-labels"] > [data-quiet="true"] {
  visibility: hidden;
}
/* The legend: a word for every colour on the chart, and a swatch drawn the way its mark is. */
[data-terp="chart-legend"] {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-1) var(--space-4);
  margin: 0;
  padding: 0;
  list-style: none;
  color: var(--color-fg-muted);
  font-size: var(--font-size-xs);
}
[data-terp="chart-legend-item"] {
  display: inline-flex;
  align-items: center;
  gap: var(--space-2);
}
[data-terp="chart-legend-value"] {
  color: var(--color-fg-default);
  font-variant-numeric: tabular-nums;
}
[data-terp="chart-swatch"] {
  flex: none;
  inline-size: 0.75rem;
  block-size: 0.75rem;
  border-radius: var(--radius-sm);
  background: var(--color-chart-1);
}
/* A line's swatch is a line, as a comparison's is a dashed one. */
[data-terp="trend-chart"][data-mark="line"] [data-terp="chart-swatch"][data-series="main"] {
  block-size: 0;
  border-radius: 0;
  border-block-start: 2px solid var(--color-chart-1);
  background: none;
}
[data-terp="chart-swatch"][data-series="comparison"] {
  block-size: 0;
  border-radius: 0;
  border-block-start: 2px dashed var(--color-fg-subtle);
  background: none;
}
/* The chart ramp, for a part or a swatch with no tone of its own, in order. */
[data-terp="chart-swatch"][data-series="2"],
[data-terp="proportion-bar-part"][data-series="2"] { background: var(--color-chart-2); fill: var(--color-chart-2); }
[data-terp="chart-swatch"][data-series="3"],
[data-terp="proportion-bar-part"][data-series="3"] { background: var(--color-chart-3); fill: var(--color-chart-3); }
[data-terp="chart-swatch"][data-series="4"],
[data-terp="proportion-bar-part"][data-series="4"] { background: var(--color-chart-4); fill: var(--color-chart-4); }
[data-terp="chart-swatch"][data-series="5"],
[data-terp="proportion-bar-part"][data-series="5"] { background: var(--color-chart-5); fill: var(--color-chart-5); }
[data-terp="proportion-bar-part"] { fill: var(--color-chart-1); }
/* A part that is a state takes its state's tone, the status dots' colours, declared the same. */
[data-terp="chart-swatch"][data-tone="neutral"],
[data-terp="proportion-bar-part"][data-tone="neutral"],
[data-terp="status-history-cell"][data-tone="neutral"] { background: var(--color-fg-subtle); fill: var(--color-fg-subtle); }
[data-terp="chart-swatch"][data-tone="info"],
[data-terp="proportion-bar-part"][data-tone="info"],
[data-terp="status-history-cell"][data-tone="info"] { background: var(--color-status-info); fill: var(--color-status-info); }
[data-terp="chart-swatch"][data-tone="success"],
[data-terp="proportion-bar-part"][data-tone="success"],
[data-terp="status-history-cell"][data-tone="success"] { background: var(--color-status-success); fill: var(--color-status-success); }
[data-terp="chart-swatch"][data-tone="warning"],
[data-terp="proportion-bar-part"][data-tone="warning"],
[data-terp="status-history-cell"][data-tone="warning"] { background: var(--color-status-warning); fill: var(--color-status-warning); }
[data-terp="chart-swatch"][data-tone="danger"],
[data-terp="proportion-bar-part"][data-tone="danger"],
[data-terp="status-history-cell"][data-tone="danger"] { background: var(--color-status-danger); fill: var(--color-status-danger); }
/* The proportion bar: one bar the width of its tile, its parts parted by a hairline of the
   surface so two near colours still read as two. */
[data-terp="proportion-bar-track"] {
  display: block;
  inline-size: 100%;
  block-size: 0.75rem;
  border-radius: var(--radius-full);
  overflow: hidden;
}
[data-terp="proportion-bar-gap"] {
  stroke: var(--color-bg-surface);
  stroke-width: 2;
  vector-effect: non-scaling-stroke;
}
/* The bar chart is a table: a category's name, its bar and its value, one row each, the bars
   scaled to the largest. The name column takes what its longest name needs up to a third of
   the tile; the bar takes the rest. A table cell's max-inline-size is ignored in an automatic
   table layout, so the cap is on the name inside the cell, in units of the chart's own width:
   the chart is a container for exactly that. */
[data-terp="bar-chart"] {
  container-type: inline-size;
}
[data-terp="bar-chart-table"] {
  inline-size: 100%;
  border-collapse: collapse;
  font-size: var(--font-size-sm);
}
[data-terp="bar-chart-label"] {
  inline-size: 1%;
  padding: var(--space-1) var(--space-3) var(--space-1) 0;
  color: var(--color-fg-default);
  font-weight: var(--font-weight-normal);
  text-align: start;
}
[data-terp="bar-chart-name"] {
  display: block;
  max-inline-size: 33cqi;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
[data-terp="bar-chart-bar"] {
  padding: var(--space-1) 0;
}
[data-terp="bar-chart-bar"] > svg {
  display: block;
  inline-size: 100%;
  block-size: 0.875rem;
}
[data-terp="bar-chart-mark"] {
  fill: var(--color-chart-1);
}
[data-terp="bar-chart-value"] {
  inline-size: 1%;
  padding: var(--space-1) 0 var(--space-1) var(--space-3);
  color: var(--color-fg-default);
  text-align: end;
  white-space: nowrap;
  font-variant-numeric: tabular-nums;
}
/* A status history: one small cell per run, oldest first, and the latest run's ending in words
   beside them. Inline, so it sits in a sentence, a collection's cell or a summary band. */
[data-terp="status-history"] {
  display: inline-flex;
  align-items: center;
  gap: var(--space-2);
  max-inline-size: 100%;
}
[data-terp="status-history-cells"] {
  display: inline-flex;
  gap: 2px;
}
[data-terp="status-history-cell"] {
  inline-size: 0.5rem;
  block-size: 0.875rem;
  border-radius: 2px;
}
[data-terp="status-history-latest"] {
  color: var(--color-fg-muted);
  font-size: var(--font-size-xs);
  white-space: nowrap;
}

/* Timeline (ADR 0169 §5) ----------------------------------------------------- */
/* Events in order on a line that joins them: a marker per event, its words beside it, and the
   line drawn by each event but the last, from under its marker to its foot, so it ends at the
   last marker rather than running past it. Unframed, so it reads in a card or on the page. The
   marker takes the event's tone where it has one; the label is always its word. */
[data-terp="timeline"] {
  display: grid;
  margin: 0;
  padding: 0;
  list-style: none;
}
[data-terp="timeline-event"] {
  position: relative;
  display: grid;
  grid-template-columns: 1rem minmax(0, 1fr);
  column-gap: var(--space-3);
  row-gap: 2px;
  padding-block-end: var(--space-4);
}
[data-terp="timeline-event"]:last-child {
  padding-block-end: 0;
}
[data-terp="timeline-event"]:not(:last-child)::before {
  content: "";
  position: absolute;
  inset-block: 1.1rem 0;
  inset-inline-start: calc(0.5rem - 1px);
  border-inline-start: 2px solid var(--color-neutral-200);
}
[data-terp="timeline-marker"] {
  grid-row: 1 / span 3;
  justify-self: center;
  margin-block-start: 0.3rem;
  inline-size: 0.625rem;
  block-size: 0.625rem;
  border-radius: var(--radius-full);
  background: var(--color-fg-subtle);
}
[data-terp="timeline-event"][data-tone="info"] > [data-terp="timeline-marker"] { background: var(--color-status-info); }
[data-terp="timeline-event"][data-tone="success"] > [data-terp="timeline-marker"] { background: var(--color-status-success); }
[data-terp="timeline-event"][data-tone="warning"] > [data-terp="timeline-marker"] { background: var(--color-status-warning); }
[data-terp="timeline-event"][data-tone="danger"] > [data-terp="timeline-marker"] { background: var(--color-status-danger); }
[data-terp="timeline-label"] {
  grid-column: 2;
  color: var(--color-fg-default);
  font-size: var(--font-size-sm);
  font-weight: var(--font-weight-medium);
}
[data-terp="timeline-when"] {
  grid-column: 2;
  color: var(--color-fg-muted);
  font-size: var(--font-size-xs);
  font-variant-numeric: tabular-nums;
}
[data-terp="timeline-detail"] {
  grid-column: 2;
  color: var(--color-fg-muted);
  font-size: var(--font-size-sm);
}

/* The prominent collection (ADR 0169 §5) ------------------------------------- */
/* A collection's own heading, with its count as part of its name. The card title's step and
   weight, so a titled collection and a titled card are one level of the page; the count is a
   neutral pill -- muted ink on the neutral wash, a declared pairing -- in tabular figures so a
   count that changes does not move the title. */
[data-terp="dataview-title"] {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: var(--space-2);
  margin: 0;
  color: var(--color-fg-default);
  font-family: var(--font-family-heading);
  font-size: var(--font-size-lg);
  font-weight: var(--font-weight-heading);
  line-height: var(--font-line-height-snug);
}
[data-terp="dataview-count"] {
  padding: 0 var(--space-2);
  border-radius: var(--radius-full);
  background: var(--color-neutral-100);
  color: var(--color-fg-muted);
  font-size: var(--font-size-xs);
  font-weight: var(--font-weight-semibold);
  line-height: var(--font-line-height-base);
  font-variant-numeric: tabular-nums;
}
/* A status column's quiet form: a dot before the cell's text, which is the word the dot stands
   for. Each tone's dot holds 3:1 against the surface the rows are read on, declared in
   token-pairs.json; neutral is the subtle ink, whose text pairing on the surface already holds
   more than that. */
[data-terp="dataview-status"] {
  display: inline-flex;
  align-items: center;
  gap: var(--space-2);
}
[data-terp="dataview-status-dot"] {
  flex: none;
  width: 0.5rem;
  height: 0.5rem;
  border-radius: var(--radius-full);
  background: var(--color-fg-subtle);
}
[data-terp="dataview-status-dot"][data-tone="info"] {
  background: var(--color-status-info);
}
[data-terp="dataview-status-dot"][data-tone="success"] {
  background: var(--color-status-success);
}
[data-terp="dataview-status-dot"][data-tone="warning"] {
  background: var(--color-status-warning);
}
[data-terp="dataview-status-dot"][data-tone="danger"] {
  background: var(--color-status-danger);
}

/* Figures (ADR 0169) --------------------------------------------------------- */
/* A figure is a label and a value; the surrounding card or page owns the surface. */
[data-terp="stat"] {
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: var(--space-1);
  min-width: 0;
  color: var(--color-fg-default);
}
[data-terp="stat-icon"] {
  display: inline-flex;
  vertical-align: middle;
  margin-inline-end: var(--space-2);
}
[data-terp="stat-label"] {
  color: var(--color-fg-muted);
  font-size: var(--font-size-sm);
  font-weight: var(--font-weight-medium);
  line-height: var(--font-line-height-snug);
}
/* Tabular figures, so a value that ticks does not change width; anywhere-wrapping, so a long
   figure in a narrow track breaks rather than widening it. */
[data-terp="stat-value"] {
  max-inline-size: 100%;
  font-size: var(--font-size-lg);
  font-weight: var(--font-weight-semibold);
  line-height: var(--font-line-height-tight);
  letter-spacing: var(--font-letter-spacing-tight);
  font-variant-numeric: tabular-nums;
  overflow-wrap: anywhere;
}
/* A figure with nothing to show prints a dash, and the dash is an absence rather than a number:
   in the value's full ink and weight it read as a broken bar. A headline keeps its own ink, its
   accent on the summary surface. */
[data-terp="stat"]:not([data-headline]) [data-terp="stat-value"][data-empty] {
  color: var(--color-fg-subtle);
  font-weight: var(--font-weight-normal);
}
[data-terp="stat-delta"] {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: var(--space-1) var(--space-2);
  color: var(--color-fg-muted);
  font-size: var(--font-size-xs);
  line-height: var(--font-line-height-snug);
}
/* The change is a pill with its own soft fill, the badge's construction, and that is what
   makes its contrast its own: the success ink measures under AA directly on the summary band's
   tint in the midday theme, and on its soft fill it is the success badge, declared and gated
   wherever a band or a card puts it. Neutral is muted ink on the neutral wash, a declared
   pairing too. */
[data-terp="stat-change"] {
  display: inline-flex;
  align-items: center;
  gap: var(--space-1);
  padding: 1px var(--space-2);
  border: 1px solid;
  border-radius: var(--radius-full);
  font-weight: var(--font-weight-semibold);
  font-variant-numeric: tabular-nums;
  white-space: nowrap;
}
[data-terp="stat-change"][data-sentiment="positive"] {
  color: var(--color-status-success);
  background: var(--color-status-success-soft);
  border-color: var(--color-status-success-soft);
}
[data-terp="stat-change"][data-sentiment="negative"] {
  color: var(--color-status-danger);
  background: var(--color-status-danger-soft);
  border-color: var(--color-status-danger-soft);
}
[data-terp="stat-change"][data-sentiment="neutral"] {
  color: var(--color-fg-muted);
  background: var(--color-neutral-100);
  border-color: var(--color-neutral-100);
}
[data-terp="stat-arrow"] {
  flex: none;
  width: 0.625rem;
  height: 0.625rem;
  fill: currentColor;
}
/* The sparkline: the full width of its tile at a fixed height, so sparklines side by side
   share a scale of height. The SVG stretches to its box, and non-scaling-stroke keeps the
   line at its width through the stretch. The accent is a declared pairing on every ground a
   figure stands on -- text pairings on the surface, a container and the summary band, and the
   focus ring's non-text pairing on the canvas -- so the line clears the 3:1 a graphic needs
   everywhere. The wash under it is reinforcement only. */
[data-terp="stat-trend"] {
  display: block;
  align-self: stretch;
  margin-block-start: var(--space-1);
}
[data-terp="stat-trend-chart"] {
  display: block;
  width: 100%;
  height: 2rem;
  overflow: visible;
}
[data-terp="stat-trend-line"] {
  fill: none;
  stroke: var(--color-fg-accent);
  stroke-width: 1.5;
  stroke-linecap: round;
  stroke-linejoin: round;
  vector-effect: non-scaling-stroke;
}
[data-terp="stat-trend-area"] {
  fill: var(--color-fg-accent);
  fill-opacity: 0.12;
  stroke: none;
}
/* The target's meter prints its share at the tile's small step, beside the caption's, rather
   than at the body size it would inherit from a tile that sets none. */
[data-terp="stat"] > [data-terp="meter"] {
  margin-block-start: var(--space-1);
  font-size: var(--font-size-sm);
}
[data-terp="stat-caption"] {
  color: var(--color-fg-muted);
  font-size: var(--font-size-xs);
  line-height: var(--font-line-height-snug);
}
/* Emphasise the number itself. The label, trend and delta keep their own semantic colours. */
[data-terp="stat"][data-headline] [data-terp="stat-value"] {
  color: var(--color-fg-accent);
  font-weight: var(--font-weight-bold);
}
[data-terp="stat-group"] {
  display: flex;
  flex-wrap: wrap;
  align-items: flex-start;
  gap: var(--space-2) var(--space-6);
  min-width: 0;
}
[data-terp="stat-group"] > [data-terp="stat"] {
  max-width: 100%;
}
/* A simple count reads as one phrase. Figures with a chart, target or caption keep a column. */
[data-terp="stat-group"] > [data-terp="stat"]:has(> [data-terp="stat-value"]:last-child),
[data-terp="page-summary"] > [data-terp="stat"]:has(> [data-terp="stat-value"]:last-child) {
  flex-direction: row;
  align-items: baseline;
  gap: var(--space-2);
}
[data-terp="stat-group"] > [data-terp="stat"]:has(> [data-terp="stat-value"]:not(:last-child)) {
  flex: 1 1 10rem;
}
[data-terp="stat-group"] [data-terp="stat-label"] {
  overflow-wrap: anywhere;
}
/* Both layouts keep the label before its value and can wrap without clipping a long value. */
[data-terp="stat-group"][data-layout] {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(min(100%, 8rem), 1fr));
  gap: var(--space-3);
  align-items: stretch;
}
[data-terp="stat-group"][data-layout] > [data-terp="stat"]:has(> [data-terp="stat-value"]) {
  box-sizing: border-box;
  flex-direction: column;
  align-items: flex-start;
  gap: var(--space-1);
  padding-block: var(--space-2);
}
[data-terp="stat-group"][data-layout] > [data-terp="stat"] > [data-terp="stat-value"] {
  font-size: var(--font-size-xl);
}
[data-terp="stat-group"][data-layout="columns"] > [data-terp="stat"] {
  border-block-start: var(--border-width-thick) solid var(--color-border-strong);
}
[data-terp="stat-group"][data-layout="columns"] > [data-terp="stat"][data-headline] {
  border-block-start-color: var(--color-fg-accent);
}
[data-terp="stat-group"][data-layout="tiles"] > [data-terp="stat"] {
  background: var(--color-bg-surface);
  border: var(--card-border-width) solid var(--color-border-subtle);
  border-radius: var(--radius-container);
  padding: var(--space-4);
  box-shadow: var(--shadow-surface);
}
/* A layout choice changes placement and hierarchy. Colour, type and corner
   roles continue to come from the selected palette and the app's sheet. */
[data-terp="appshell"][data-composition] [data-terp="appshell-brand-title"] {
  font-size: var(--font-size-lg);
  letter-spacing: var(--font-letter-spacing-tight);
}
[data-terp="appshell"][data-composition="console"] [data-terp="appshell-brand-title"] {
  font-family: var(--font-family-mono);
  font-size: var(--font-size-sm);
  text-transform: uppercase;
}
[data-terp="appshell"][data-composition="index"] [data-terp="appshell-brand-title"],
[data-terp="appshell"][data-composition="report"] [data-terp="appshell-brand-title"] {
  font-size: var(--font-size-xl);
}
[data-terp="appshell"]:is([data-composition="dashboard"], [data-composition="report"],
  [data-composition="board"])[data-nav-placement="header"] [data-terp="appshell-nav"] {
  justify-content: flex-end;
}
[data-terp="appshell"][data-composition="monitor"][data-nav-placement="header"] [data-terp="appshell-nav"] {
  justify-content: center;
}
[data-terp="appshell"][data-composition="index"][data-nav-placement="header"] [data-terp="appshell-header"] {
  justify-content: space-between;
  flex-direction: column;
  align-items: center;
  padding-block: var(--space-4);
  gap: var(--space-3);
}
[data-terp="appshell"][data-composition="index"][data-nav-placement="header"] [data-terp="appshell-nav-list"] {
  justify-content: center;
}
[data-terp="appshell"][data-composition="index"] [data-terp="appshell-brand-title"] {
  font-size: var(--font-size-2xl);
}
[data-terp="appshell"][data-composition="gallery"] [data-terp="appshell-nav"] a {
  min-block-size: var(--space-12);
  gap: var(--space-3);
}
[data-terp="appshell"][data-composition="gallery"] [data-terp="appshell-brand-row"] {
  margin-block-end: var(--space-5);
}
[data-terp="page"][data-composition] [data-terp="dataview-card-title"] {
  min-width: 0;
}
[data-terp="page"][data-composition] :is([data-record-title], [data-terp="stat-label"]) [data-terp="icon"] {
  flex: none;
}
[data-terp="page"][data-composition] [data-record-title] [data-terp="icon"] > svg {
  width: 100%;
  height: 100%;
}
[data-terp="page"][data-composition] [data-terp="stat-icon"] {
  color: var(--color-fg-accent);
}
/* Dashboard. The lead measure gets the strongest surface. */
[data-terp="page"][data-composition="dashboard"] [data-terp="stat-group"][data-layout="tiles"] > [data-terp="stat"] {
  padding: var(--space-5);
  gap: var(--space-3);
}
[data-terp="page"][data-composition="dashboard"] [data-terp="stat-group"][data-layout="tiles"] > [data-headline]:has(> [data-terp="stat-value"]:last-child) {
  background: var(--color-brand-primary);
  border-color: var(--color-brand-primary);
}
[data-terp="page"][data-composition="dashboard"] [data-terp="stat-group"][data-layout="tiles"] > [data-headline]:has(> [data-terp="stat-value"]:last-child)
  > :is([data-terp="stat-value"], [data-terp="stat-label"]),
[data-terp="page"][data-composition="dashboard"] [data-terp="stat-group"][data-layout="tiles"] > [data-headline]:has(> [data-terp="stat-value"]:last-child) [data-terp="stat-icon"] {
  color: var(--color-brand-primary-contrast);
}
[data-terp="page"][data-composition="dashboard"] [data-terp="stat-group"][data-layout="tiles"] [data-terp="stat-value"] {
  font-size: var(--font-size-2xl);
}
/* Index. A numbered register with one rule between entries. */
[data-composition="index"] [data-terp="dataview-card-list"] {
  counter-reset: entry;
  gap: 0;
}
[data-composition="index"] [data-terp="dataview-card-list"]:not([data-layout="grid"]) [data-terp="dataview-card"] {
  counter-increment: entry;
  background: var(--color-bg-canvas);
  border: 0;
  border-block-end: var(--border-width-thin) solid var(--color-border-default);
  border-radius: 0;
  box-shadow: none;
  padding: var(--space-5) 0;
}
[data-composition="index"] [data-terp="dataview-card-list"]:not([data-layout="grid"]) [data-terp="dataview-card-main"]::before {
  content: counter(entry, decimal-leading-zero);
  font-family: var(--font-family-mono);
  font-size: var(--font-size-caption);
  color: var(--color-fg-muted);
  padding-block-start: var(--space-2);
  margin-inline-end: var(--space-3);
}
[data-composition="index"] [data-terp="dataview-card-title"] {
  font-family: var(--font-family-heading);
  font-size: var(--font-size-xl);
}
@container not ${NARROW_VIEWPORT} {
  [data-composition="index"] [data-terp="dataview-card-list"][data-layout="list"] [data-terp="dataview-card-fields"] {
    grid-template-columns: minmax(0, 2fr) minmax(0, 3fr);
  }
}
/* Console. Keep counts next to the heading on wide, dense screens. */
[data-composition="console"] [data-terp="dataview-table"] {
  font-variant-numeric: tabular-nums;
}
[data-composition="console"] [data-terp="dataview-row"]:nth-child(even):not([data-selected], [data-tone], :hover, :focus-within) td {
  background: var(--color-bg-canvas);
}
[data-composition="console"] [data-terp="stat-value"] {
  font-family: var(--font-family-mono);
}
[data-terp="appshell-main"]:has(> [data-terp="page"]:is([data-composition], [data-form-layout], [data-detail-layout]):not([data-fill])) {
  container-type: inline-size;
}
@container (min-width: 56rem) {
  [data-terp="appshell-main"] > [data-terp="page"][data-composition="console"]:has(> [data-terp="page-summary"] + [data-terp="dataview"]:last-child) {
    grid-template-columns: minmax(16rem, 1fr) minmax(0, 3fr);
    align-items: center;
  }
  [data-terp="appshell-main"] > [data-terp="page"][data-composition="console"]:has(> [data-terp="page-summary"] + [data-terp="dataview"]:last-child)
    > :is([data-terp="page-summary"], [data-terp="page-header"]) {
    margin: 0;
    padding: var(--space-2);
  }
  [data-composition="console"] > [data-terp="dataview"] { grid-column: 1 / -1; }
  [data-composition="console"] [data-terp="stat-group"] { justify-content: space-around; }
}
/* Gallery and monitor. Bring the source above the details. */
[data-composition="gallery"] [data-terp="dataview-card-list"][data-layout="grid"] [data-terp="dataview-card-title"] {
  font-size: var(--font-size-lg);
}
[data-composition="gallery"] [data-record-title] [data-terp="icon"] {
  padding: var(--space-3);
  box-sizing: content-box;
  background: var(--color-brand-primary-soft);
  color: var(--color-fg-accent);
  border-radius: var(--radius-full);
}
[data-composition="gallery"] [data-terp="dataview-card-list"][data-layout="grid"] [data-terp="dataview-card-fields"] {
  gap: var(--space-5);
}
[data-composition="gallery"] [data-terp="dataview-card-list"][data-layout="grid"] [data-terp="dataview-card-fields"] > dl {
  row-gap: var(--space-3);
}
[data-composition="gallery"] [data-terp="dataview-card-meta"] > dd {
  text-align: end;
}
[data-terp="page"][data-composition="monitor"] [data-terp="stat-group"][data-layout="tiles"] > [data-terp="stat"] {
  display: grid;
  grid-template-columns: minmax(0, 1fr);
  align-content: start;
  gap: var(--space-2);
  padding: var(--space-5);
}
[data-terp="page"][data-composition="monitor"] [data-terp="stat-group"][data-layout] [data-terp="stat-value"] {
  font-size: var(--font-size-2xl);
}
[data-composition="monitor"] [data-terp="dataview-card-list"][data-layout="grid"] [data-terp="dataview-card-fields"] {
  text-align: center;
  gap: var(--space-4);
}
[data-composition="monitor"] [data-terp="dataview-card-list"][data-layout="grid"] [data-terp="dataview-card-fields"] > dl {
  grid-template-columns: repeat(auto-fit, minmax(min(100%, 6rem), 1fr));
  border-block-start: var(--border-width-thin) solid var(--color-border-default);
  padding-block-start: var(--space-3);
}
[data-composition="monitor"] [data-terp="dataview-card-list"][data-layout="grid"] [data-terp="dataview-card-meta"] {
  grid-template-columns: minmax(0, 1fr);
  grid-column: auto;
  gap: var(--space-2);
}
/* A reading column beside the collection. Only the single-collection
   overview changes tracks. Other page children retain their full line. */
@container (min-width: 60rem) {
  [data-terp="appshell-main"] > [data-terp="page"][data-composition="report"]:has(> [data-terp="page-summary"] + [data-terp="dataview"]:last-child) {
    grid-template-columns: minmax(13rem, 1fr) minmax(0, 3fr);
    grid-template-rows: auto 1fr;
    column-gap: var(--space-10);
  }
  [data-terp="appshell-main"] > [data-terp="page"][data-composition="report"]:has(> [data-terp="page-summary"] + [data-terp="dataview"]:last-child)
    > :is([data-terp="page-header"], [data-terp="page-summary"]) {
    grid-column: 1;
    margin: 0;
    padding: 0;
    align-content: flex-start;
  }
  [data-terp="page"][data-composition="report"] > [data-terp="page-header"] {
    row-gap: var(--space-4);
  }
  [data-terp="page"][data-composition="report"] > [data-terp="page-summary"] + [data-terp="dataview"]:last-child {
    grid-column: 2;
    grid-row: 1 / 3;
  }
  [data-terp="page"][data-composition="report"] [data-terp="stat-group"]:not([data-layout]) {
    display: grid;
    gap: var(--space-4);
  }
  [data-terp="page"][data-composition="report"] [data-terp="stat-group"]:not([data-layout]) > [data-terp="stat"]:has(> [data-terp="stat-value"]) {
    flex-direction: column;
    padding-block-start: var(--space-4);
    border-block-start: var(--border-width-thin) solid var(--color-border-default);
  }
  [data-terp="page"][data-composition="report"] [data-terp="stat-group"]:not([data-layout]) [data-terp="stat-value"] {
    font-family: var(--font-family-heading);
    font-size: var(--font-size-2xl);
  }
}
[data-composition="report"] [data-terp="dataview-card-list"][data-layout="grid"] [data-terp="dataview-card-title"] {
  font-family: var(--font-family-heading);
  font-size: var(--font-size-xl);
}
/* Inspect a record without leaving the collection. */
[data-terp="dataview-inspector"] {
  display: grid;
  grid-template-columns: minmax(0, 3fr) minmax(17rem, 2fr);
  align-items: start;
  gap: var(--space-5);
}
[data-terp="dataview-inspector"] > * { min-width: 0; }
[data-terp="dataview-inspector"] [data-terp="dataview-card-list"][data-layout="list"] [data-terp="dataview-card"] {
  padding: var(--space-3) var(--space-4);
}
[data-terp="dataview-inspector"] [data-terp="dataview-card-main"] { align-items: center; }
[data-terp="dataview-inspector"] [data-terp="dataview-card-fields"] > dl {
  grid-template-columns: repeat(auto-fit, minmax(min(100%, 7rem), 1fr));
  gap: var(--space-2);
}
[data-terp="dataview-inspector"] [data-terp="dataview-card-fields"] [data-terp="dataview-card-meta"] {
  grid-column: auto;
  grid-template-columns: minmax(0, 1fr);
}
[data-terp="dataview"]:has([data-terp="dataview-inspector"]) { container-type: inline-size; }
@container (max-width: 44rem) {
  [data-terp="dataview-inspector"] { grid-template-columns: minmax(0, 1fr); }
}
/* Board lanes group only the current result page and wrap before they squeeze a card. */
[data-terp="dataview-board"] {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(min(100%, 17rem), 1fr));
  align-items: start;
  gap: var(--space-4);
}
[data-terp="dataview-board"] > section {
  min-width: 0;
  padding: var(--space-3);
  border-radius: var(--radius-container);
  background: var(--color-bg-subtle);
}
[data-terp="dataview-board"] h2 {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  font-size: var(--font-size-base);
  font-family: var(--font-family-heading);
  font-weight: var(--font-weight-heading);
  color: var(--color-fg-default);
  margin: var(--space-1) var(--space-1) var(--space-4);
  overflow-wrap: anywhere;
}
[data-terp="dataview-board"] h2 span {
  font-size: var(--font-size-caption);
  color: var(--color-fg-muted);
  background: var(--color-bg-surface);
  border-radius: var(--radius-full);
  padding: var(--space-1) var(--space-2);
}
[data-terp="dataview-board"] [data-terp="dataview-card"] {
  padding: var(--card-padding);
  border-width: var(--card-border-width);
  box-shadow: var(--shadow-surface);
}
[data-terp="dataview-board"] [data-terp="dataview-card-fields"] { gap: var(--space-3); }
/* A record trail above the title keeps the title independent of the number
   of parents. On phones the existing single back action already does this. */
@container not ${NARROW_VIEWPORT} {
  [data-terp="page"][data-composition]:not([data-composition="console"], [data-composition="board"])
    [data-terp="page-header"] [data-terp="breadcrumbs"] ol:has(li + li) {
    display: flex;
    flex-wrap: wrap;
    row-gap: var(--space-2);
  }
  [data-terp="page"][data-composition]:not([data-composition="console"], [data-composition="board"])
    [data-terp="page-header"] [data-terp="breadcrumbs"] li + li:last-child:has(h1) {
    flex-basis: 100%;
  }
  [data-terp="page"][data-composition]:not([data-composition="console"], [data-composition="board"])
    [data-terp="page-header"] [data-terp="breadcrumbs"] li:nth-last-child(2) [data-terp="breadcrumbs-separator"] {
    display: none;
  }
  [data-terp="page"][data-composition] [data-terp="page-header"]:has([data-terp="breadcrumbs"] li + li)
    > [data-terp="page-actions"] {
    align-self: flex-end;
  }
}
[data-terp="page"][data-composition="inspector"] [data-terp="stat-group"][data-layout="columns"] > [data-terp="stat"] {
  border-block-start: 0;
  padding-inline-start: var(--space-4);
  border-inline-start: var(--border-width-base) solid var(--color-border-default);
}
[data-terp="page"][data-composition="inspector"] [data-terp="stat-group"][data-layout="columns"] > [data-headline] {
  border-inline-start-color: var(--color-fg-accent);
}
[data-terp="page"][data-composition="index"] [data-terp="stat-group"][data-layout="columns"] > [data-terp="stat"] {
  border-block-start: 0;
  padding-block: var(--space-3);
}
[data-terp="page"][data-composition="index"] [data-terp="stat-group"][data-layout="columns"] [data-terp="stat-value"] {
  font-size: var(--font-size-2xl);
}
/* Each destination stays a single link, in reading order. Empty slots in
   compact layouts need no placeholder track. */
[data-hub-layout] [data-terp="hubcard-body"] {
  min-inline-size: 0;
  overflow-wrap: anywhere;
}
[data-hub-layout] [data-terp="hubcard-heading"] { min-width: 0; }
[data-hub-layout] [data-terp="hubcard-heading"]::after {
  content: "";
  margin-inline-start: auto;
  inline-size: .45rem;
  block-size: .45rem;
  border-block-start: 2px solid currentColor;
  border-inline-end: 2px solid currentColor;
  transform: rotate(45deg);
  flex: none;
}
[data-hub-layout] [data-terp="hubcard-heading"]:dir(rtl)::after { transform: rotate(-45deg); }
[data-hub-layout] [data-terp="hubcard"]:is(:hover, :focus-within) [data-terp="hubcard-title"] {
  color: var(--color-fg-accent);
}
[data-hub-layout]:is([data-hub-layout="register"],[data-hub-layout="rows"],[data-hub-layout="chapters"],
  [data-hub-layout="feature"]) {
  grid-template-columns: minmax(0, 1fr);
  grid-auto-rows: auto;
}
[data-hub-layout] [data-terp="hubcard-body"] {
  min-height: 0;
  grid-template-rows: auto;
}
[data-hub-layout] [data-empty="true"] { display: none; }
[data-hub-layout="feature"] [data-terp="hubcard-stat"],
[data-hub-layout="metrics"] [data-terp="hubcard-stat"] {
  color: var(--color-fg-accent);
  font-size: var(--font-size-xl);
}
[data-hub-layout="feature"] [data-terp="hubcard"]:first-child [data-terp="hubcard-body"] {
  background: var(--color-bg-subtle);
  padding: clamp(var(--space-4), 3vw, var(--space-8));
  align-content: space-between;
  gap: var(--space-4);
}
:is([data-hub-layout="feature"], [data-hub-layout="split"]) [data-terp="hubcard"]:first-child [data-terp="hubcard-title"] {
  font-size: var(--font-size-2xl);
}
[data-hub-layout="feature"] [data-terp="hubcard"]:first-child [data-terp="hubcard-heading"] {
  flex-wrap: wrap;
  row-gap: var(--space-6);
  align-items: center;
}
[data-hub-layout="feature"] [data-terp="hubcard"]:first-child [data-terp="hubcard-icon"] {
  background: none;
  width: 100%;
  justify-content: flex-start;
  font-size: var(--font-size-2xl);
}
[data-hub-layout="feature"] [data-terp="hubcard"]:first-child [data-terp="hubcard-stat"] {
  font-size: var(--font-size-2xl);
  margin-block-start: var(--space-3);
}
@container (min-width: 46rem) {
  [data-hub-layout="feature"]:has(> :nth-child(2)) {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
  [data-hub-layout="feature"]:has(> :nth-child(3)) > :first-child { grid-row: span 2; }
  [data-hub-layout="feature"]:has(> :nth-child(4)):has(> :last-child:nth-child(even)) > :last-child {
    grid-column: 1 / -1;
  }
}
[data-hub-layout="register"], [data-hub-layout="rows"] { gap: 0; counter-reset: destination; }
:is([data-hub-layout="register"], [data-hub-layout="rows"]) [data-terp="hubcard-body"] {
  box-shadow: none;
  border-width: 0 0 var(--border-width-thin);
  border-radius: 0;
}
[data-hub-layout="register"] [data-terp="hubcard-body"] {
  counter-increment: destination;
  padding: var(--space-6) var(--space-1);
  grid-template-columns: auto minmax(0, 1fr);
  background: var(--color-bg-canvas);
}
[data-hub-layout="register"] [data-terp="hubcard-body"]::before {
  content: counter(destination, decimal-leading-zero);
  font-size: var(--font-size-caption);
  font-family: var(--font-family-mono);
  color: var(--color-fg-muted);
  align-self: center;
}
[data-hub-layout="register"] :is([data-terp="hubcard-description"], [data-terp="hubcard-stat"]) {
  grid-column: 2;
}
[data-hub-layout="register"] [data-terp="hubcard-icon"] { background: none; width: auto; }
:is([data-hub-layout="register"], [data-hub-layout="chapters"]) [data-terp="hubcard-title"] {
  font-size: var(--font-size-xl);
}
[data-hub-layout="rows"] [data-terp="hubcard-body"] { padding: var(--space-2) var(--space-3); }
[data-hub-layout="rows"] > :nth-child(even) [data-terp="hubcard-body"] { background: var(--color-bg-subtle); }
[data-hub-layout="rows"] [data-terp="hubcard-stat"] {
  font-family: var(--font-family-mono);
  color: var(--color-fg-accent);
}
@container (min-width: 44rem) {
  [data-hub-layout="register"] [data-terp="hubcard-body"] {
    grid-template-columns: auto minmax(0, 2fr) minmax(0, 2fr) minmax(0, 1fr);
    gap: var(--space-5);
    align-items: center;
  }
  [data-hub-layout="register"] [data-terp="hubcard-body"] > :is([data-terp="hubcard-description"], [data-terp="hubcard-stat"]) {
    grid-column: auto;
  }
  [data-hub-layout="rows"] [data-terp="hubcard-body"] {
    grid-template-columns: minmax(0, 2fr) minmax(0, 3fr) minmax(0, 1fr);
    gap: var(--space-4);
    align-items: center;
  }
  :is([data-hub-layout="rows"], [data-hub-layout="register"]) [data-terp="hubcard-stat"] {
    grid-column-end: -1;
    justify-self: end;
    text-align: end;
  }
}
[data-hub-layout="launcher"] [data-terp="hubcard-body"] {
  text-align: center;
  justify-items: center;
  grid-template-rows: auto 1fr auto;
  padding: var(--space-6);
  gap: var(--space-4);
}
[data-hub-layout="launcher"] [data-terp="hubcard-heading"] { flex-direction: column; }
[data-hub-layout="launcher"] [data-terp="hubcard-heading"]::after { content: none; }
[data-hub-layout="launcher"] [data-terp="hubcard-icon"] {
  width: 4rem;
  height: 4rem;
  border-radius: 32%;
  font-size: var(--font-size-2xl);
  color: var(--color-brand-primary-contrast);
  background: var(--color-brand-primary);
}
[data-hub-layout="launcher"] [data-terp="hubcard-stat"]:not(:has(*)) {
  color: var(--color-fg-accent);
  background: var(--color-brand-primary-soft);
  padding: var(--space-1) var(--space-3);
  border-radius: var(--radius-full);
}
[data-hub-layout="split"] { grid-auto-rows: auto; }
[data-hub-layout="split"] [data-terp="hubcard-body"] { border-inline-start: var(--space-1) solid var(--color-fg-accent); }
[data-hub-layout="split"] > :first-child { grid-column: 1 / -1; }
[data-hub-layout="split"] > :first-child [data-terp="hubcard-body"] { padding: var(--space-6); }
@container (min-width: 44rem) {
  [data-hub-layout="split"]:has(> :nth-child(3)) { grid-template-columns: repeat(2, minmax(0, 1fr)); }
  [data-hub-layout="split"] > :first-child [data-terp="hubcard-body"] {
    grid-template-columns: minmax(0, 2fr) minmax(0, 1fr);
    align-items: center;
  }
  [data-hub-layout="split"] > :first-child [data-terp="hubcard-stat"] {
    grid-area: 1 / 2 / span 2;
    justify-self: end;
    font-size: var(--font-size-xl);
  }
  [data-terp="page"]:has(> [data-terp="page-header"] + [data-hub-layout="chapters"]:last-child) {
    grid-template-columns: minmax(0, 1fr) minmax(0, 2fr);
    align-items: start;
  }
}
[data-hub-layout="chapters"] [data-terp="hubcard-body"] {
  border: 0;
  padding: var(--space-6);
  background: var(--color-bg-surface);
  gap: var(--space-3);
}
[data-hub-layout="chapters"] [data-terp="hubcard-heading"] { flex-direction: row-reverse; }
[data-hub-layout="chapters"] [data-terp="hubcard-heading"]::after { content: none; }
[data-hub-layout="chapters"] [data-terp="hubcard-icon"] { margin-inline-start: auto; border-radius: var(--radius-full); }
[data-hub-layout="metrics"] [data-terp="hubcard-body"] { padding: var(--space-6); gap: var(--space-4); }
[data-hub-layout="metrics"] [data-terp="hubcard-stat"] {
  grid-row: 1;
  font-size: var(--font-size-2xl);
}
[data-hub-layout="metrics"] [data-terp="hubcard-icon"] { border-radius: var(--radius-full); }
[data-hub-layout="board"] [data-terp="hubcard-body"] { padding: 0; gap: 0; grid-template-rows: auto 1fr auto; }
[data-hub-layout="board"] [data-terp="hubcard-heading"] {
  padding: var(--space-3);
  background: var(--color-bg-subtle);
  border-block-start: var(--space-1) solid var(--color-fg-accent);
}
[data-hub-layout="board"] [data-terp="hubcard-description"] { padding: var(--space-4); }
[data-hub-layout="board"] [data-terp="hubcard-stat"] { padding: var(--space-4); }
/* FormPage owns these layouts. Only a narrow field stack can be rearranged.
   Every field keeps its real label, control and feedback together. */
[data-terp="field-label-text"] > [data-terp="icon"],
[data-terp="card-title"] > [data-terp="icon"] {
  margin-inline-end: var(--space-2);
  vertical-align: -.16em;
  color: var(--color-fg-accent);
}
[data-terp="page"][data-form-layout][data-measure="narrow"]:has(> form) {
  inline-size: 100%;
  max-inline-size: 38rem;
  margin-inline: auto;
  overflow-wrap: anywhere;
}
[data-form-layout] > [data-terp="page-header"] [data-terp="page-description"] {
  display: block;
  white-space: normal;
  overflow-wrap: anywhere;
  flex-basis: 100%;
  line-height: var(--font-line-height-base);
}
[data-form-layout] > [data-terp="page-header"] [data-terp="page-meta"] {
  display: flex;
  flex-wrap: wrap;
}
[data-form-layout] > ${fieldForm} > [data-terp="field"] :is([data-terp="field-body"], [data-terp="field-label"]) {
  min-inline-size: 0;
}
[data-form-layout] > ${fieldForm} > [data-terp="page-actions"] {
  border-block-start: 0;
  padding-block-start: var(--space-1);
}

/* Panel. Give the primary action its own end of the form. */
[data-form-layout="panel"] > ${fieldForm} {
  border-block-start: var(--border-width-thick) solid var(--color-fg-accent);
  gap: var(--space-5);
}
[data-form-layout="panel"] > ${fieldForm} > [data-terp="page-actions"] {
  justify-content: space-between;
}
[data-form-layout="panel"] > ${fieldForm} > [data-terp="page-actions"] > [data-terp="button"]:first-child:not(:only-child) {
  flex: none;
}

/* Numbered fields align with a register. The digits are decorative. */
[data-form-layout="numbered"] > ${fieldForm} {
  background: var(--color-bg-canvas);
  box-shadow: none;
  border: 0;
  padding: 0;
  gap: var(--space-5);
  counter-reset: form-field;
}
[data-form-layout="numbered"] > ${fieldForm} > [data-terp="field"] {
  grid-template-columns: minmax(1.7rem, auto) minmax(0, 1fr);
  column-gap: var(--space-2);
  counter-increment: form-field;
}
[data-form-layout="numbered"] > ${fieldForm} > [data-terp="field"]::before {
  content: counter(form-field, decimal-leading-zero) / "";
  font: var(--font-size-sm) var(--font-family-mono);
  color: var(--color-fg-accent);
  padding-block-start: .1em;
}
[data-form-layout="numbered"] > ${fieldForm} > [data-terp="field"] [data-terp="icon"] { display: none; }
[data-form-layout="numbered"] > ${fieldForm} > [data-terp="page-actions"] > [data-terp="button"]:not(:only-child) {
  flex: none;
}

/* Aligned rows preserve a compact, easily scanned label column. */
[data-terp="page"][data-form-layout="aligned"][data-measure="narrow"]:has(> form) {
  max-inline-size: 48rem;
  margin-inline: 0;
  gap: var(--space-3);
}
[data-form-layout="aligned"] > ${fieldForm} {
  padding: 0;
  gap: 0;
}
[data-form-layout="aligned"] > ${fieldForm} > [data-terp="field"] {
  padding: var(--space-3);
}
[data-form-layout="aligned"] > ${fieldForm} > [data-terp="field"]:nth-child(even) {
  background: var(--color-bg-subtle);
}
[data-form-layout="aligned"] > ${fieldForm} > [data-terp="page-actions"] {
  padding: var(--space-3);
}
@container (min-width: 32rem) {
  [data-form-layout="aligned"] > ${fieldForm} > [data-terp="field"] > [data-terp="field-label"] {
    grid-template-columns: minmax(0, 1fr) minmax(0, 2fr);
    gap: var(--space-4);
  }
  [data-form-layout="aligned"] > ${fieldForm} > [data-terp="field"] [data-terp="field-label-text"] {
    padding-block-start: var(--space-2);
  }
}

/* Focus. A single centred column with the main action easy to reach. */
[data-terp="page"][data-form-layout="focus"][data-measure="narrow"]:has(> form) {
  max-inline-size: 31rem;
}
[data-form-layout="focus"] > [data-terp="page-header"] [data-terp="breadcrumbs"] :is(ol, li) {
  justify-content: center;
  text-align: center;
}
[data-form-layout="focus"] > ${fieldForm} {
  gap: var(--space-4);
  padding: clamp(var(--space-4), 4cqi, var(--space-8));
}
[data-form-layout="focus"] > ${fieldForm} > [data-terp="field"] [data-terp="field-label"] {
  gap: var(--space-2);
}
[data-form-layout="focus"] > ${fieldForm} > [data-terp="page-actions"] > [data-terp="button"]:last-child {
  flex: 1 1 8rem;
}

/* Split. A separate introduction beside a plain set of controls. */
[data-form-layout="split"] > ${fieldForm} {
  border-inline-start: var(--border-width-thick) solid var(--color-fg-accent);
}
@container (min-width: 50rem) {
  [data-terp="page"][data-form-layout="split"][data-measure="narrow"]:has(> [data-terp="page-header"] + form:last-child) {
    grid-template-columns: minmax(0, 2fr) minmax(0, 3fr);
    align-items: start;
    column-gap: var(--space-10);
    max-inline-size: 64rem;
  }
}

/* Letter. Keep labels and inputs on the same reading surface as the title. */
[data-terp="page"][data-form-layout="letter"][data-measure="narrow"]:has(> form) {
  max-inline-size: 44rem;
}
[data-form-layout="letter"] > ${fieldForm} {
  border: 0;
  padding: 0;
  gap: var(--space-5);
  background: var(--color-bg-canvas);
  box-shadow: none;
}
[data-form-layout="letter"] > ${fieldForm} > [data-terp="field"] [data-terp="field-label-text"] {
  font-size: var(--font-size-base);
}
[data-form-layout="letter"] > ${fieldForm} > [data-terp="page-actions"] {
  justify-content: flex-start;
}
[data-form-layout="letter"] > ${fieldForm} > [data-terp="page-actions"] > [data-terp="button"]:not(:only-child) {
  flex: none;
}
@container (min-width: 42rem) {
  [data-form-layout="letter"] > ${fieldForm} > [data-terp="field"] [data-terp="field-label"] {
    grid-template-columns: minmax(0, 2fr) minmax(0, 3fr);
    align-items: baseline;
    gap: var(--space-6);
  }
}

/* Rail. Link each label to the next without implying a completion state. */
[data-form-layout="rail"] > ${fieldForm} {
  border: 0;
  box-shadow: none;
  padding: 0;
  background: var(--color-bg-canvas);
  gap: 0;
}
[data-form-layout="rail"] > ${fieldForm} > [data-terp="field"] {
  position: relative;
  padding-inline-start: 2.75rem;
  padding-block-end: var(--space-4);
}
[data-form-layout="rail"] > ${fieldForm} > [data-terp="field"]:has(+ [data-terp="field"])::before {
  content: "";
  position: absolute;
  inset-inline-start: 1rem;
  inset-block: 1rem -1rem;
  border-inline-start: var(--border-width-base) solid var(--color-border-default);
}
[data-form-layout="rail"] > ${fieldForm} > [data-terp="field"] [data-terp="field-label-text"]::before {
  content: "";
  position: absolute;
  box-sizing: border-box;
  inset-inline-start: 0;
  inset-block-start: 0;
  inline-size: 2rem;
  block-size: 2rem;
  border-radius: var(--radius-full);
  background: var(--color-bg-surface);
  border: var(--border-width-thin) solid var(--color-border-default);
}
[data-form-layout="rail"] > ${fieldForm} > [data-terp="field"] [data-terp="field-label-text"]:not(:has(> [data-terp="icon"]))::after {
  content: "";
  position: absolute;
  inset-inline-start: .75rem;
  inset-block-start: .75rem;
  inline-size: .5rem;
  block-size: .5rem;
  border-radius: var(--radius-full);
  background: var(--color-fg-accent);
}
[data-form-layout="rail"] > ${fieldForm} > [data-terp="field"]:focus-within [data-terp="field-label-text"]::before {
  border: var(--border-width-base) solid var(--color-fg-accent);
}
[data-form-layout="rail"] > ${fieldForm} > [data-terp="field"] [data-terp="icon"] {
  position: absolute;
  inset-block-start: 1rem;
  inset-inline-start: 1rem;
  transform: translate(-50%, -50%);
}
[data-form-layout="rail"] > ${fieldForm} > [data-terp="field"] [data-terp="icon"]:dir(rtl) {
  transform: translate(50%, -50%);
}
[data-form-layout="rail"] > ${fieldForm} > [data-terp="page-actions"] { padding-inline-start: 2.75rem; }

/* Columns. Only a stack of fields can be split. Alerts, custom grids and
   section cards never become a narrow cell beside a field. */
[data-terp="page"][data-form-layout="columns"][data-measure="narrow"]:has(> form) {
  max-inline-size: 54rem;
  margin-inline: 0;
}
[data-form-layout="columns"] > ${fieldForm} > [data-terp="field"] > [data-terp="field-label"] {
  gap: var(--space-2);
}
[data-form-layout="columns"] > ${fieldForm} > [data-terp="field"] [data-terp="field-label-text"] {
  padding-block: var(--space-1);
  font-weight: var(--font-weight-semibold);
}
[data-form-layout="columns"] > ${fieldForm} > [data-terp="page-actions"] > [data-terp="button"]:first-child:not(:only-child) {
  flex: none;
}
@container (min-width: 42rem) {
  [data-form-layout="columns"] > ${fieldForm}:not(:has(> :not([data-terp="field"], [data-terp="page-actions"]))) {
    display: grid;
    grid-template-columns: repeat(2, minmax(0, 1fr));
    align-items: start;
    gap: var(--space-5);
  }
  [data-form-layout="columns"] > ${fieldForm} > :is(:first-child, [data-terp="page-actions"]) {
    grid-column: 1 / -1;
  }
}

/* DetailPage. Work with the record's own panels and leave custom sections
   and nested controls alone. Keep the title, badges and actions in DOM order. */
[data-detail-layout] ${recordCard} {
  overflow-wrap: anywhere;
}
[data-detail-layout] ${recordCard} > [data-terp="timeline"] {
  min-inline-size: 0;
}
@container (max-width: 48rem) {
  [data-terp="page"]:is([data-detail-layout="register"], [data-detail-layout="ledger"],
    [data-detail-layout="sidebar"], [data-detail-layout="article"], [data-detail-layout="metrics"])
    > [data-terp="page-header"]:has(> [data-terp="page-actions"] > [data-terp="button"]:only-child)
    [data-terp="page-meta"] {
    flex: 1 1 auto;
  }
  [data-terp="page"][data-detail-layout] > [data-terp="page-header"]:has([data-terp="page-badges"])
    > [data-terp="page-actions"]:has(> [data-terp="button"]:only-child) {
    margin-block-start: 0;
    max-inline-size: 100%;
  }
  [data-terp="page"]:is([data-detail-layout="register"], [data-detail-layout="ledger"],
    [data-detail-layout="sidebar"], [data-detail-layout="article"], [data-detail-layout="metrics"])
    > [data-terp="page-header"] > [data-terp="page-actions"]:has(> [data-terp="button"]:only-child) {
    flex: 0 1 auto;
  }
}

/* Summary. Read successive events across a wide page and down a phone. */
[data-detail-layout="highlights"] ${recordCard} > [data-terp="timeline"] {
  grid-template-columns: repeat(auto-fit, minmax(min(100%, 16rem), 1fr));
  gap: var(--space-4);
}
[data-detail-layout="highlights"] ${recordCard} [data-terp="timeline-event"] {
  padding-block-end: 0;
}
[data-detail-layout="highlights"] ${recordCard} [data-terp="timeline-event"]::before {
  display: none;
}

/* Register. A numbered index at the side of each section on desktop. */
[data-detail-layout="register"] { counter-reset: record-section; }
[data-detail-layout="register"] ${recordCard} {
  counter-increment: record-section;
  border: none;
  border-radius: 0;
  box-shadow: none;
  padding: var(--space-4);
}
[data-detail-layout="register"] ${recordCard} [data-terp="card-title"] > [data-terp="icon"] {
  display: none;
}
[data-detail-layout="register"] ${recordCard} [data-terp="card-title"]::before {
  content: counter(record-section, decimal-leading-zero) / "";
  font: var(--font-size-sm) var(--font-family-mono);
  color: var(--color-fg-accent);
  margin-inline-end: var(--space-3);
}
@container (min-width: 46rem) {
  [data-detail-layout="register"] ${recordCard}:has(> [data-terp="card-header"]):not(:has([data-terp="card-actions"])) {
    display: grid;
    grid-template-columns: minmax(0, 1fr) minmax(0, 3fr);
    align-content: start;
  }
  [data-detail-layout="register"] ${recordCard} > [data-terp="card-header"] {
    grid-row: 1;
    align-items: flex-start;
  }
  [data-detail-layout="register"] ${recordCard} > :not([data-terp="card-header"]) {
    grid-column: 2;
  }
}

/* Ledger. A compact log for a wide, frequently consulted record. */
[data-detail-layout="ledger"] ${recordCard} {
  padding: var(--space-3);
  gap: var(--space-2);
}
[data-detail-layout="ledger"] ${recordCard} [data-terp="card-title"] {
  font-size: var(--font-size-sm);
  text-transform: uppercase;
  letter-spacing: var(--font-letter-spacing-wide);
}
[data-detail-layout="ledger"] ${recordCard} [data-terp="timeline-event"] {
  padding: var(--space-2);
}
[data-detail-layout="ledger"] ${recordCard} [data-terp="timeline-event"]:nth-child(odd) {
  background: var(--color-bg-subtle);
}
[data-detail-layout="ledger"] ${recordCard} [data-terp="timeline-event"]::before { display: none; }
@container (min-width: 42rem) {
  [data-detail-layout="ledger"] ${recordCard} [data-terp="timeline-event"] {
    grid-template-columns: 1rem repeat(3, minmax(0, 1fr));
    align-items: baseline;
  }
  [data-detail-layout="ledger"] ${recordCard} [data-terp="timeline-marker"] { grid-row: 1; }
  [data-detail-layout="ledger"] ${recordCard} [data-terp="timeline-when"] { grid-column: 3; }
  [data-detail-layout="ledger"] ${recordCard} [data-terp="timeline-detail"] {
    grid-column: 4;
    text-align: end;
  }
}

/* Tiles. Each section gets a prominent pictogram, matching the home launcher. */
[data-detail-layout="tiles"] ${recordCard} [data-terp="card-title"] {
  display: flex;
  align-items: center;
  gap: var(--space-3);
}
[data-detail-layout="tiles"] ${recordCard} [data-terp="card-title"] > [data-terp="icon"] {
  flex: none;
  box-sizing: content-box;
  padding: var(--space-2);
  margin: 0;
  border-radius: var(--radius-full);
  color: var(--color-brand-primary-contrast);
  background: var(--color-brand-primary);
}
[data-detail-layout="tiles"] ${recordCard} > [data-terp="timeline"] {
  grid-template-columns: repeat(auto-fit, minmax(min(100%, 14rem), 1fr));
  gap: var(--space-3);
}
[data-detail-layout="tiles"] [data-terp="card"] > [data-terp="timeline"] > [data-terp="timeline-event"] {
  padding: var(--space-3);
  background: var(--color-bg-subtle);
  border-radius: var(--radius-container);
}
[data-detail-layout="tiles"] ${recordCard} [data-terp="timeline-event"]::before { display: none; }

/* Sidebar. A quiet column of facts next to the activity panel. */
[data-detail-layout="sidebar"] ${recordCard}:has(> [data-terp="timeline"]) {
  border-inline-start: var(--border-width-thick) solid var(--color-fg-accent);
}
[data-detail-layout="sidebar"] ${recordCard} [data-terp="timeline-event"] {
  row-gap: var(--space-2);
}
[data-detail-layout="sidebar"] ${recordCard} > [data-terp="detail-list"] {
  font-variant-numeric: tabular-nums;
}

/* Article. A short reading measure, open sections and descriptive titles. */
[data-detail-layout="article"] ${recordCard} {
  border: 0;
  box-shadow: none;
  padding: var(--space-5);
}
[data-detail-layout="article"] ${recordCard} [data-terp="card-title"] {
  font-size: var(--font-size-xl);
  color: var(--color-fg-accent);
}
[data-detail-layout="article"] ${recordCard} [data-terp="card-title"] > [data-terp="icon"] {
  float: inline-end;
  margin-inline: var(--space-2) 0;
}
[data-detail-layout="article"] ${recordCard} [data-terp="timeline-detail"] {
  font-size: var(--font-size-base);
}

/* Metrics. Give activity values more weight than their timestamps. */
[data-detail-layout="metrics"] ${recordCard} [data-terp="timeline-detail"] {
  font-size: var(--font-size-lg);
  font-weight: var(--font-weight-semibold);
  font-variant-numeric: tabular-nums;
  color: var(--color-fg-accent);
}
[data-detail-layout="metrics"] ${recordCard} > [data-terp="timeline"] {
  grid-template-columns: repeat(auto-fit, minmax(min(100%, 13rem), 1fr));
  gap: var(--space-4);
}
[data-detail-layout="metrics"] ${recordCard} [data-terp="timeline-event"] { padding: 0; }
[data-detail-layout="metrics"] ${recordCard} [data-terp="timeline-event"]::before { display: none; }

/* Bands. Match the structure of the board and keep header actions visible. */
[data-detail-layout="bands"] ${recordCard} {
  border-block-start: var(--border-width-thick) solid var(--color-fg-accent);
}
[data-detail-layout="bands"] ${recordCard} > [data-terp="card-header"] {
  margin: calc(-1 * var(--card-padding)) calc(-1 * var(--card-padding)) 0;
  padding: var(--space-3) var(--card-padding);
  background: var(--color-bg-subtle);
}

/* A short, flat navigation can stay visible on a phone. Keep its menu for
   account and footer actions. The desktop sidebar tokens follow the links. */
[data-phone-links] [data-terp="appshell-column"] > [data-terp="appshell-nav"] {
  flex: none;
  padding: var(--space-2);
  background: var(--color-sidebar-bg);
}
[data-phone-links] [data-terp="appshell-column"] > [data-terp="appshell-nav"] [data-terp="appshell-nav-list"] {
  grid-auto-flow: column;
  grid-auto-columns: minmax(0, 1fr);
}
[data-phone-links] [data-terp="appshell-column"] > [data-terp="appshell-nav"] a {
  justify-content: center;
  height: 100%;
  gap: var(--space-1);
  padding: var(--space-2);
  min-height: 2.75rem;
  font-size: var(--font-size-caption);
  line-height: var(--font-line-height-snug);
  text-align: center;
}
[data-phone-links] [data-terp="appshell-column"] > [data-terp="appshell-nav"] [data-terp="appshell-nav-label"] {
  white-space: normal;
  overflow-wrap: anywhere;
  text-wrap: balance;
}
[data-phone-links="top"] [data-terp="appshell-column"] > [data-terp="appshell-nav"] {
  border-block-end: var(--border-width-thin) solid var(--color-border-subtle);
}
[data-phone-links="top"] [data-terp="appshell-column"] > [data-terp="appshell-nav"] [data-terp="nav-icon"] {
  display: none;
}
[data-phone-links="bottom"] [data-terp="appshell-column"] > [data-terp="appshell-nav"] {
  position: sticky;
  inset-block-end: 0;
  z-index: var(--z-index-sticky);
  border-block-start: var(--border-width-thin) solid var(--color-border-subtle);
  padding-block-end: max(var(--space-2), env(safe-area-inset-bottom));
  max-block-size: 24dvh;
}
[data-phone-links="bottom"] [data-terp="appshell-column"] > [data-terp="appshell-nav"] a {
  flex-direction: column;
}
/* The bottom navigation is already sticky. Keep neighboring records in
   normal flow above it so two bars cannot occupy the same viewport edge. */
[data-phone-links="bottom"] [data-terp="appshell-main"] > [data-terp="page-sequence"] {
  position: static;
}
[data-phone-links="bottom"] [data-terp="appshell-main"] :focus {
  scroll-margin-block-end: 26dvh;
}
@media (max-height: 32rem) {
  [data-phone-links="bottom"] [data-terp="appshell-column"] > [data-terp="appshell-nav"] {
    position: static;
    max-block-size: none;
  }
}

/* Generated modules use ResourceList for their short collections. Leave
   arbitrary renderItem content and permission-gated actions in source order. */
[data-terp="resource-list"][data-composition] [data-terp="resource-list-row"] {
  flex-wrap: wrap;
  min-width: 0;
}
[data-terp="resource-list"][data-composition] [data-terp="resource-list-row"] > div:first-of-type {
  min-width: 0;
  flex: 1 1 9rem;
}
[data-terp="resource-list"][data-composition] [data-terp="resource-list-create"] {
  max-width: 40rem;
}
[data-terp="resource-list"]:is([data-composition="gallery"], [data-composition="monitor"],
  [data-composition="board"], [data-composition="dashboard"], [data-composition="console"]) {
  max-width: none;
}
[data-terp="resource-list"]:is([data-composition="gallery"], [data-composition="monitor"],
  [data-composition="board"], [data-composition="dashboard"]) [data-terp="resource-list-items"] {
  grid-template-columns: repeat(auto-fill, minmax(min(100%, 17rem), 1fr));
  gap: var(--space-4);
}
[data-terp="resource-list"]:is([data-composition="gallery"], [data-composition="monitor"]) [data-terp="resource-list-row"] {
  flex-direction: column;
  align-items: flex-start;
  padding: var(--space-5);
  gap: var(--space-5);
}
[data-terp="resource-list"]:is([data-composition="gallery"], [data-composition="monitor"]) [data-terp="resource-list-row"] > div:first-of-type {
  flex: auto;
  max-width: 100%;
}
[data-terp="resource-list"][data-composition="monitor"] [data-terp="resource-list-row"] {
  align-items: center;
  text-align: center;
}
[data-terp="resource-list"]:is([data-composition="index"], [data-composition="console"]) [data-terp="resource-list-items"] {
  gap: 0;
}
[data-terp="resource-list"]:is([data-composition="index"], [data-composition="console"]) [data-terp="resource-list-row"] {
  border: 0;
  border-block-end: var(--border-width-thin) solid var(--color-border-default);
  border-radius: 0;
  box-shadow: none;
}
[data-terp="resource-list"][data-composition="index"] [data-terp="resource-list-row"] {
  padding: var(--space-4) 0;
  background: var(--color-bg-canvas);
}
[data-terp="resource-list-row"] > [data-part="monogram"] {
  display: inline-grid;
  place-items: center;
  flex: none;
  min-inline-size: 2.5rem;
  min-block-size: 2.5rem;
  padding: var(--space-1);
  border-radius: var(--radius-full);
  background: var(--color-brand-primary-soft);
  color: var(--color-fg-accent);
  font-weight: var(--font-weight-semibold);
  font-size: var(--font-size-sm);
}
[data-terp="resource-list"][data-composition="monitor"] [data-part="monogram"] {
  background: var(--color-brand-primary);
  color: var(--color-brand-primary-contrast);
}
[data-terp="resource-list-row"] > [data-part="row-number"] {
  color: var(--color-fg-muted);
  font-family: var(--font-family-mono);
  font-size: var(--font-size-caption);
}
[data-terp="resource-list"][data-composition="console"] [data-terp="resource-list-row"] {
  padding: var(--space-1) var(--space-3);
}
[data-terp="resource-list"][data-composition="console"] [data-terp="resource-list-row"]:nth-child(even) {
  background: var(--color-bg-canvas);
}
[data-terp="resource-list"][data-composition="report"] {
  margin-inline: auto;
  width: 100%;
}
[data-terp="resource-list"][data-composition="inspector"] [data-terp="resource-list-row"] {
  padding-inline-start: var(--space-5);
  border-inline-start: var(--border-width-thick) solid var(--color-fg-accent);
}
[data-terp="resource-list"][data-composition="board"] [data-terp="resource-list-row"] {
  align-items: start;
  border-block-start: var(--border-width-thick) solid var(--color-fg-accent);
}

/* Keep the first records within reach without hiding figures or captions. */
@container (max-width: 36rem) {
  [data-terp="page"][data-composition] > [data-terp="page-summary"] [data-terp="stat-group"][data-layout] {
    grid-template-columns: repeat(auto-fit, minmax(min(100%, 7.25rem), 1fr));
    gap: var(--space-2);
  }
  [data-terp="page"][data-composition] > [data-terp="page-summary"] [data-terp="stat-group"][data-layout] > [data-terp="stat"] {
    padding: var(--space-2) var(--space-3);
    gap: var(--space-1);
  }
  [data-terp="page"][data-composition] > [data-terp="page-summary"] [data-terp="stat-group"][data-layout] [data-terp="stat-value"] {
    font-size: var(--font-size-lg);
  }
  [data-terp="page"][data-composition] > [data-terp="page-summary"] [data-terp="stat-group"][data-layout] [data-terp="stat-label"] {
    font-size: var(--font-size-caption);
  }
  [data-terp="page"][data-composition] > [data-terp="page-summary"] [data-terp="stat-group"][data-layout] [data-terp="stat-icon"] {
    display: none;
  }
  [data-terp="page"][data-composition] > [data-terp="page-summary"] [data-terp="stat-group"][data-layout="columns"] > [data-terp="stat"] {
    padding-block: var(--space-1);
  }
  [data-terp="page"][data-composition] > [data-terp="page-summary"] [data-terp="stat-group"][data-layout="tiles"] > [data-terp="stat"]:last-child:nth-child(odd) {
    grid-column: 1 / -1;
  }
  [data-composition="monitor"] [data-terp="dataview-card-main"] [data-terp="dataview-card-fields"] > dl,
  [data-composition="console"] [data-terp="dataview-card-main"] [data-terp="dataview-card-fields"] > dl {
    grid-template-columns: repeat(auto-fit, minmax(min(100%, 6.5rem), 1fr));
    gap: var(--space-2);
  }
  :is([data-composition="monitor"], [data-composition="console"]) [data-terp="dataview-card-meta"] {
    grid-template-columns: minmax(0, 1fr);
    grid-column: auto;
  }
  :is([data-composition="monitor"], [data-composition="console"]) [data-terp="dataview-card-meta"]:last-child:nth-child(odd) {
    grid-column: 1 / -1;
  }
  [data-composition="gallery"] [data-terp="dataview-card-heading"] {
    margin-block-end: var(--space-2);
  }
  [data-composition="report"] [data-terp="dataview-card-title"] {
    font-size: var(--font-size-lg);
  }
}
[data-terp="dataview-card-list"] > li > [data-part="inline-preview"] {
  padding-block: var(--space-2);
}
[data-terp="dataview-card-list"] [data-terp="dataview-card"][data-previewed] {
  border-color: var(--color-fg-accent);
  box-shadow: inset var(--space-1) 0 var(--color-fg-accent);
}
[data-terp="dataview-card-main"] > [data-terp="button"][aria-expanded] {
  min-width: 2.75rem;
  min-height: 2.75rem;
}
/* Give the search field the remaining space beside the two view controls.
   Page-size, batch and custom filter controls can continue on a second row. */
@container (max-width: 30rem) {
  [data-terp="page"][data-composition] [data-terp="dataview-toolbar-search"] {
    flex: 1 1 8rem;
    min-width: 0;
  }
  [data-terp="page"][data-composition] [data-terp="dataview-toolbar-search"] > [data-terp="input"] {
    min-width: 0;
    width: 100%;
  }
  [data-terp="page"][data-composition] [data-terp="dataview-toolbar-spacer"] { display: none; }
  [data-terp="page"][data-composition] [data-terp="dataview-toolbar"] [data-part="view-options"] {
    width: 2.75rem;
    min-height: 2.75rem;
    padding: var(--space-2);
  }
  [data-terp="page"][data-composition] [data-part="view-options"] > span {
    position: absolute;
    inline-size: 1px;
    block-size: 1px;
    clip-path: inset(50%);
    overflow: hidden;
    white-space: nowrap;
  }
}
[data-terp="appshell"][data-variant="mobile"][data-composition] {
  --page-section-gap: var(--space-3);
}
[data-terp="appshell"][data-variant="mobile"][data-composition] [data-terp="appshell-header"] {
  min-height: clamp(2.75rem, var(--shell-header-height), 3.5rem);
}
[data-terp="appshell"][data-variant="mobile"] [data-terp="page"][data-composition]:not([data-measure="narrow"], [data-fill]) > [data-terp="page-header"] {
  padding-block: var(--space-2);
}

/* Tooltips ----------------------------------------------------------------- */
/* No display declaration here on purpose: the panel is hidden with the hidden
   attribute, and any author display would beat the UA's [hidden] rule and
   leave the tooltip permanently visible.

   The bubble is PORTALLED -- to the body, or into the dialog its trigger sits in, since a
   modal dialog is in the top layer and nothing outside it paints above it -- and placed with
   position: fixed, the way [data-terp="popover-panel"] already was. It used to be an
   absolutely positioned child of
   its anchor, and that failed three ways an app reported together:
   - An ancestor with overflow other than visible clipped it, whatever its z-index. A DataView
     cell is inside the table's horizontal scroller, so a tooltip there was cut off at the
     table's edge instead of drawing over it.
   - Its containing block was the anchor, so its available width was the TRIGGER's. A long
     message on a button wrapped to the button's width -- a column of words one button wide --
     and grew upward from there.
   - It always opened above and started at the trigger's left edge, so a trigger near the top
     or the right edge of the window put the message off screen.
   The component now measures the trigger and the bubble, opens above or flips below, and
   clamps the bubble inside the viewport; only those coordinates and the one-frame
   visibility before them are inline, the measured part ADR 0094 allows. inline-size:
   max-content is what makes the measured width the MESSAGE's rather than whatever room a
   containing block happens to leave, so where the bubble lands cannot change what it measures.

   The anchor keeps its inline-flex and loses its position: relative, which existed only to
   be the bubble's containing block. */
[data-terp="tooltip-anchor"] {
  display: inline-flex;
}
[data-terp="tooltip"] {
  position: fixed;
  z-index: var(--z-index-tooltip);
  inline-size: max-content;
  max-inline-size: min(18rem, calc(100vw - 2 * var(--space-4)));
  padding: var(--space-1) var(--space-2);
  border-radius: var(--radius-sm);
  color: var(--color-neutral-0);
  background: var(--color-neutral-900);
  /* Declared, not inherited, now that the bubble is portalled: its parent is the body, which
     no Terp rule gives a typeface, so it rendered in the browser's default serif. The
     popover panel declares its family for the same reason. */
  font-family: var(--font-family-sans);
  font-size: var(--font-size-xs);
  font-weight: var(--font-weight-medium);
  line-height: 1.4;
  box-shadow: var(--shadow-md);
  /* No pointer-events: none. It was here, and it makes WCAG 1.4.13's Hoverable clause
     impossible by construction: a bubble the pointer cannot reach is a bubble nobody
     tracking with a pointer, or reading under magnification, can finish reading. The
     component keeps it open across the gap with a short close delay instead. */
  white-space: normal;
}

/* Menus -------------------------------------------------------------------- */
/* The trigger. It wore the shared iconbutton marker and overrode every one of
   that marker's declarations inline, which made it indistinguishable in the sheet
   from a pagination arrow and a toast dismisser. Its own name now, so this look —
   an outlined control with control typography — is stated once and reachable. */
[data-terp="menu-trigger"] {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  min-height: 2rem;
  gap: var(--space-1);
  padding: var(--space-1) var(--space-2);
  background: transparent;
  color: var(--color-neutral-700);
  border: var(--border-width-thin) solid var(--color-border-subtle);
  border-radius: var(--radius-control);
  cursor: pointer;
  font-family: var(--font-family-sans);
  font-size: var(--font-size-sm);
  font-weight: var(--font-weight-normal);
  line-height: 1.25;
  transition:
    background-color var(--motion-duration-fast) var(--motion-easing-standard),
    color var(--motion-duration-fast) var(--motion-easing-standard),
    box-shadow var(--motion-duration-fast) var(--motion-easing-standard);
}
/* The panel's contents. This sits INSIDE popover-panel, which supplies the
   surface — so the menu owns only the stacking of its items. */
[data-terp="menu"] {
  display: grid;
  gap: var(--space-1);
}
[data-terp="menu-item"] {
  display: flex;
  align-items: center;
  justify-content: flex-start;
  gap: var(--space-2);
  width: 100%;
  padding: var(--space-2);
  background: transparent;
  border: none;
  border-radius: var(--radius-sm);
  text-align: left;
  cursor: pointer;
  color: var(--color-neutral-900);
  font-family: var(--font-family-sans);
  font-size: var(--font-size-sm);
  font-weight: var(--font-weight-normal);
  line-height: 1.25;
  transition:
    background-color var(--motion-duration-fast) var(--motion-easing-standard),
    color var(--motion-duration-fast) var(--motion-easing-standard);
}
/* Destructive is the one enumerable choice an item has, so it is an attribute.
   The disabled treatment is a state rule keyed on :disabled, because the element
   is a real button carrying the real attribute. */
[data-terp="menu-item"][data-destructive="true"] {
  color: var(--color-status-danger);
}
[data-terp="menu-item-icon"],
[data-terp="menu-item-check"] {
  display: inline-flex;
}
/* The check sits at the far end of the row rather than beside the label. */
[data-terp="menu-item-check"] {
  margin-inline-start: auto;
}

/* Theme and language menus -------------------------------------------------- */
/* Two variants, and only ONE of them is a popover: inline returns a bare Menu,
   so its root takes the wrapper geometry declared with Popover BELOW, while
   stacked renders
   a captioned grid with the menu inside it. So the stacked rule replaces the
   display rather than adding to it. The inherited position: relative is inert
   here — the stacked root has no positioned descendant of its own, because the
   menu inside carries its own wrapper. */
[data-terp="theme-toggle"][data-variant="stacked"],
[data-terp="language-switcher"][data-variant="stacked"] {
  display: grid;
  justify-items: start;
  gap: var(--space-1);
  font-size: var(--font-size-sm);
}
[data-terp="theme-toggle-label"],
[data-terp="language-switcher-label"] {
  color: var(--color-fg-muted);
}

@media ${NARROW_VIEWPORT} {
  [data-terp="profile-card"] :is([data-terp="menu-trigger"], [data-terp="button"]) {
    min-inline-size: 2.75rem;
    min-block-size: max(2.75rem, var(--density-control-min-height));
  }
}

/* Account menu -------------------------------------------------------------- */
/* UserMenu's root is the popover wrapper too, but unlike the two chrome toggles
   its trigger and its panel look nothing like the defaults — which is why it was
   the last consumer of Menu's triggerStyle and panelStyle props, and why both
   could be deleted once the root had a name. The trigger is reached by descending
   from that name; the PANEL cannot be, because it is portalled to document.body,
   so Popover stamps data-owner on it and the geometry hangs off that instead. */
/* A full-width identity row rather than the outlined control menu-trigger
   describes: two attributes against one, so it wins on specificity in the same
   layer without needing to be declared after it. */
[data-terp="user-menu"] [data-terp="menu-trigger"] {
  justify-content: flex-start;
  gap: var(--space-2);
  width: 100%;
  padding: var(--space-2);
  text-align: left;
  /* The sidebar family, not the neutral one. This row renders inside the sidebar (and inside the
     header group under navPlacement="header", which takes the sidebar surface), so its ink and
     that background are a pairing in play — and the contrast gate can only measure a pairing it
     can name. Provably zero-diff: --color-neutral-900 and --color-sidebar-fg are byte-equal in
     all five themes. */
  color: var(--color-sidebar-fg);
  border-color: transparent;
  min-height: 0;
}
/* Icon-rail mode: the avatar alone, centred, with nothing around it. */
[data-terp="user-menu"][data-variant="collapsed"] [data-terp="menu-trigger"] {
  justify-content: center;
  gap: 0;
  padding: 0;
}
[data-terp="user-menu-identity"] {
  display: grid;
  min-width: 0;
  font-size: var(--font-size-sm);
}
[data-terp="user-menu-email"] {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
/* Two surfaces, one marker. UserMenu renders this span in the trigger AND in the portalled
   panel, and only the first sits on the sidebar — the panel is in document.body, where the
   sidebar palette does not apply. So the sidebar copy is scoped (the portal puts the panel
   outside this selector by construction) and the panel keeps the neutral. The sheet already
   argues this exact split for the drawer close button. */
[data-terp="user-menu-role"] {
  color: var(--color-fg-muted);
}
[data-terp="user-menu"] [data-terp="user-menu-role"] {
  color: var(--color-sidebar-muted);
}
/* The panel's identity block, and the panel's own geometry — both keyed on the
   owner, because the portal put them outside every selector that could otherwise
   reach them. */
[data-terp="popover-panel"][data-owner="user-menu"] {
  min-width: 14rem;
  padding: var(--space-2);
}
[data-terp="user-menu-header"] {
  display: grid;
  gap: var(--space-1);
  padding: var(--space-2);
  margin-block-end: var(--space-1);
  border-block-end: var(--border-width-thin) solid var(--color-border-subtle);
  font-size: var(--font-size-sm);
  overflow-wrap: anywhere;
}
/* A name and nothing else: sign-out is found by it, and styled as the menu-item it wraps.
   No box, so the item stays a grid item of the menu and the menu's gap still spaces it --
   the markdown wrapper's reasoning, and the same one-declaration rule. */
[data-terp="user-menu-sign-out"] {
  display: contents;
}

/* Page actions ------------------------------------------------------------- */
[data-terp="page-actions"] {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: flex-end;
  gap: var(--space-2);
}
form > [data-terp="page-actions"] {
  padding-block-start: var(--space-4);
  border-block-start: var(--border-width-thin) solid var(--color-border-subtle);
}
@media ${NARROW_VIEWPORT} {
  form > [data-terp="page-actions"] > [data-terp="button"]:not([aria-label]:has(> [data-terp="button-icon"])) {
    flex: 1 1 0;
    min-width: fit-content;
    min-height: 2.75rem;
  }
}

/* Markdown ------------------------------------------------------------------ */
/* One declaration, and it is the whole design. Markdown emitted a fragment of
   bare block elements with no root, so it could not be found, styled or verified
   by anything. A wrapper fixes that but a wrapper is normally a new block box in
   every consumer's layout; display: contents generates NO box, so the blocks stay
   in-flow siblings exactly as the fragment left them, and inside a Stack or a Card
   or a Page article they become real flex and grid items so the parent's gap still
   falls between each one rather than once around the lot.

   Two things to know before adding a second declaration here. Every non-inherited
   property on a display: contents element is silently dropped — padding, margin,
   border, background, box-shadow — so prose rhythm has to be written as descendant
   rules ([data-terp="markdown"] p, ... ul), and a declaration added here would
   simply do nothing with nothing to say so. And display: contents does not change
   selector matching, only box generation: a parent's > * child selector now matches
   this wrapper rather than the blocks.

   That last sentence used to end "Nothing in this sheet uses one, which is why the
   wrapper is free today", and it stopped being true when the measured content width
   shipped: that rule is a child-star selector on the page's body children. It matched it,
   found no box to give a width to, and let prose run full-bleed in a measured shell.
   The reach-through beside that rule is the fix; this wrapper is free of everything
   else.

   Under SSR the sheet is not injected at all (the injector is document-guarded), so
   a server-rendered page has this element as a block box until hydration. That is
   true of every rule in this file, but here the failure mode is restructuring rather
   than degrading. */
[data-terp="markdown"] {
  display: contents;
}

/* Toasts -------------------------------------------------------------------- */
/* The viewport is fixed to the corner of the screen, which is what puts it —
   like a portalled panel and a top-layer dialog — outside the box any per-specimen
   element screenshot could see. It reads the stacking token published for it; the
   component hardcoded 100. */
[data-terp="toast-viewport"] {
  position: fixed;
  inset-block-end: var(--space-4);
  inset-inline-end: var(--space-4);
  display: grid;
  gap: var(--space-2);
  z-index: var(--z-index-toast);
  max-width: min(22.5rem, calc(100vw - 2 * var(--space-4)));
}
/* The font-family is declared here, and it is not decoration: this package sets the family
   per ROOT — on appshell and on login-view — and never on body, so a box outside both
   inherits the UA default and renders the platform's confirmations in a serif. The toast
   viewport is exactly that box. ToastProvider wraps the router rather than living inside a
   page, and a context provider emits no DOM, so the viewport is a SIBLING of appshell, not a
   descendant; position: fixed has nothing to do with it, since inheritance follows the tree
   and not the box. The portalled popover panel already carries this declaration for the same
   reason and says so; this is the one surface that escaped the shell without it. */
[data-terp="toast"] {
  display: grid;
  grid-template-columns: auto 1fr auto;
  align-items: start;
  gap: var(--space-2);
  padding: var(--space-3) var(--space-4);
  border-radius: var(--radius-md);
  border: var(--border-width-thin) solid transparent;
  border-inline-start-width: 3px;
  background: var(--color-neutral-0);
  color: var(--color-neutral-900);
  font-family: var(--font-family-sans);
  font-size: var(--font-size-sm);
  box-shadow: var(--shadow-md);
}
[data-terp="toast-icon"] {
  display: inline-flex;
  align-items: center;
  padding-block-start: 2px;
}
[data-terp="toast-body"] {
  display: grid;
  gap: var(--space-1);
}
[data-terp="toast-title"] {
  font-weight: var(--font-weight-semibold);
}
/* Tone is data-tone, the same attribute Badge and Alert use, so one tone means one
   thing across the package. Written flat, per tone, like theirs: a private custom
   property would read better but tokens.guard.test.ts holds every var() in this
   package to a property the contract actually publishes, and an internal plumbing
   variable is not a token a theme editor should be offered. */
[data-terp="toast"][data-tone="success"] {
  border-color: var(--color-status-success-soft);
  border-inline-start-color: var(--color-status-success);
}
[data-terp="toast"][data-tone="success"] [data-terp="toast-icon"],
[data-terp="toast"][data-tone="success"] [data-terp="toast-title"] {
  color: var(--color-status-success);
}
[data-terp="toast"][data-tone="warning"] {
  border-color: var(--color-status-warning-soft);
  border-inline-start-color: var(--color-status-warning);
}
[data-terp="toast"][data-tone="warning"] [data-terp="toast-icon"],
[data-terp="toast"][data-tone="warning"] [data-terp="toast-title"] {
  color: var(--color-status-warning);
}
[data-terp="toast"][data-tone="danger"] {
  border-color: var(--color-status-danger-soft);
  border-inline-start-color: var(--color-status-danger);
}
[data-terp="toast"][data-tone="danger"] [data-terp="toast-icon"],
[data-terp="toast"][data-tone="danger"] [data-terp="toast-title"] {
  color: var(--color-status-danger);
}
/* The dismisser, addressed structurally for the same reason the combobox's clear
   button and the calendar's month arrows are. */
[data-terp="toast"] > [data-terp="iconbutton"] {
  border: none;
  background: none;
  padding: var(--space-1);
  cursor: pointer;
  color: var(--color-fg-subtle);
  font-size: var(--font-size-base);
  line-height: 1;
  border-radius: var(--radius-sm);
}

/* Dialogs ------------------------------------------------------------------- */
/* A native dialog opened with showModal(). Note what is NOT declared: display.
   The UA sheet hides a closed dialog with dialog:not([open]) { display: none },
   and any author display here would beat it and leave the dialog permanently
   visible — the same trap the tooltip's comment records. Author rules beat the UA
   sheet whatever layer they sit in, so terp.base is enough to replace the UA
   dialog's border, padding, background and colour. */
[data-terp="dialog"] {
  /* On a phone it keeps the page's own gutter beside it, as the toasts do. */
  width: calc(100% - 2 * var(--space-4));
  max-width: 26rem;
  padding: 0;
  border: var(--border-width-thin) solid var(--color-border-default);
  border-radius: var(--radius-container);
  box-shadow: var(--shadow-lg);
  background: var(--color-neutral-0);
  color: var(--color-neutral-900);
}
[data-terp="dialog-body"] {
  display: grid;
  gap: var(--space-3);
  /* The second is the smaller one only for large text on a phone, which needs the room. */
  padding: min(var(--space-6), 7.5vw);
  /* A long name without a space would push the buttons out of the dialog. Not "anywhere": that
     also breaks the word of a button or a table cell that an app puts in here. */
  grid-template-columns: minmax(0, 1fr);
  overflow-wrap: break-word;
}
[data-terp="dialog-title"] {
  margin: 0;
  font-family: var(--font-family-heading);
  font-size: var(--font-size-lg);
  font-weight: var(--font-weight-heading);
  letter-spacing: 0;
  color: var(--color-neutral-900);
}
[data-terp="dialog-description"] {
  color: var(--color-fg-muted);
  font-size: var(--font-size-sm);
  line-height: 1.5;
}
[data-terp="dialog-actions"] {
  display: flex;
  flex-wrap: wrap;
  justify-content: flex-end;
  gap: var(--space-2);
  margin-block-start: var(--space-2);
}

/* Icon-only buttons. Seventeen elements wear this marker and not one declares a
   transition inline, so this belongs in terp.base — it sat in terp.state only
   because that is where the hover rules needing it live. Same correction 817f572
   made for Tabs and Breadcrumbs. */
[data-terp="iconbutton"] {
  transition:
    background-color var(--motion-duration-fast) var(--motion-easing-standard),
    color var(--motion-duration-fast) var(--motion-easing-standard),
    box-shadow var(--motion-duration-fast) var(--motion-easing-standard);
}

/* Popover ------------------------------------------------------------------ */
/* The wrapper the trigger sits in. Popover is the rendered root of Menu and of
   both date pickers, so this is the geometry of far more than one component —
   and of three components that ARE it. ThemeToggle, LanguageSwitcher and
   UserMenu each return a bare Menu, so this element is their rendered root and
   they name it themselves through Menu rather than wrapping it in a box nobody
   asked for. Every one of those names has to be in this selector list or the
   wrapper silently loses its geometry the moment a component claims its root:
   [data-terp="popover"] stops matching an element that now says theme-toggle,
   and nothing about the rule looks wrong. */
[data-terp="popover"],
[data-terp="theme-toggle"],
[data-terp="language-switcher"],
[data-terp="user-menu"] {
  position: relative;
  display: inline-flex;
}
/* The panel, which is portalled to document.body — so nothing about it can be
   reached by a descendant selector from the trigger's side of the tree.

   position: fixed belongs here rather than inline: it is structural, the same
   for every panel, and the fixed CONTAINING BLOCK is what makes the portal work
   (a panel positioned against the viewport is never clipped by an ancestor's
   overflow). What stays inline is only the measured part — the left/top the
   layout effect computes from the trigger's rect and clamps against the
   viewport, plus the visibility that hides the panel for the one frame before
   that measurement exists. Those are caller-measured lengths in ADR 0094's
   sense, and no rule could carry them.

   The stacking level is the token that was published for it. Every component in
   the package hardcoded its own number while a full --z-index-* family sat
   unread. That is finished: AppShell reads --z-index-drawer, --z-index-backdrop
   and --z-index-sticky, the skip link reads --z-index-skip-link, and the toast
   viewport reads --z-index-toast. (This paragraph said "AppShell still writes
   50/40/30 ... and comes right with its own migration" for a release after that
   migration landed, which is the shape of stale comment worth naming: it read as
   a known gap rather than as a finished one.) Tooltip's z-index WAS 1 on the
   reasoning that the tooltip is absolutely positioned inside its own anchor, so 1
   is a local lift within a stacking context rather than a place in the app-wide
   order. That is sound about the anchor and wrong about the page:
   [data-terp="tooltip-anchor"] is only position: relative, which does NOT create a
   stacking context, so the 1 competed in the ROOT context — against a sticky header
   at 30 and an open popover at 60 — and lost. Reported as a tooltip that renders
   below content "sometimes, not always", which is exactly what a level that depends
   on whatever ancestor happens to establish a context looks like. It reads
   --z-index-tooltip (70) now, the level published for it.

   That left one failure no level could fix: an ancestor with overflow other than visible
   clipped the absolutely positioned bubble whatever its z-index. It is fixed the way this
   panel was, by the component rather than the sheet -- the tooltip is portalled and placed
   with position: fixed from measured coordinates now (see its own rule). */
[data-terp="popover-panel"] {
  position: fixed;
  z-index: var(--z-index-popover);
  min-width: 12rem;
  padding: var(--space-1);
  font-family: var(--font-family-sans);
  color: var(--color-neutral-900);
  background: var(--color-bg-raised);
  border: var(--border-width-thin) solid var(--color-border-default);
  border-radius: var(--radius-container);
  box-shadow: var(--shadow-lg);
}
}

@layer terp.state {
  /* Disclosure's toggle is a text button, so its hover is a quiet wash rather than a
     fill -- the control sits inside reading content and a solid hover would read as a
     row selection. No focus rule: the [data-terp]:focus-visible rule below already covers every
     marked element, and restating it here would be a copy that can drift out of step. */
  [data-terp="disclosure-toggle"]:hover {
    background: var(--color-neutral-100);
    color: var(--color-neutral-900);
  }

/* Shared focus-visible ring: every interactive element that opts in via
   [data-terp] shows a soft outline ring. It must stay in terp.state. It ties
   with [data-terp="button"][data-variant="primary"] on specificity — both
   (0,2,0) — so in a single layer the later rule would win, and this one is
   declared first: the primary button's resting shadow would suppress the ring
   entirely. The layer is what makes the ring independent of where either rule
   happens to sit in this file. */
/* The ring had no opaque part. The outline was transparent — present only so
   forced-colors mode has an outline to force — which left a translucent
   box-shadow as the entire visible indicator, and a translucent shadow's real
   colour is its alpha blend over whatever sits behind it. Measured that way,
   against neutral-0 and neutral-50, it reaches 1.67 / 1.65 in light, 2.30 / 2.43
   in dark, 2.51 / 2.59 in twilight and 2.73 / 2.68 in midnight. WCAG 2.1 SC
   1.4.11 asks 3:1 of a focus indicator, so four of the five shipped themes failed
   it on every focusable component in the package — and on many of them the ring
   REPLACED a user-agent outline that did meet it, because this rule sets outline
   at all.

   The outline now carries the colour and the shadow stays as its halo.
   --color-fg-accent is 6.70 / 6.41 light, 5.75 / 7.02 dark, 7.49 / 8.13
   midnight, 5.87 / 6.53 twilight, 9.14 contrast — never below 5.75. The offset
   keeps a 1px gap of surface between the element's own edge and the outline, so
   the indicator's adjacent colour is the surface rather than the control's fill,
   which is what makes one accent value safe on a filled button and on a bare
   input alike.

   Which lane saw it is worth recording, because the first answer was wrong. axe
   does not evaluate focus indicators and the keyboard lane asserts where focus
   GOES rather than what it paints — but SEVEN baselines moved on this change, and
   they are the visual proof of it: every specimen that renders a control focused
   on mount (both date pickers, three open menus, and both confirm dialogs) paints
   the ring at rest. What no lane covers is the ring on a control focused by an
   actual keystroke, which is every other component in the package, so the text
   assertion below is still the general gate.

   One detail fell out of that, and it is the useful half: the view-options panel
   did NOT move. Popover focuses the panel container, which carries tabIndex -1,
   and a programmatically focused non-interactive container does not match
   :focus-visible — while a programmatically focused BUTTON does. So the
   often-repeated shorthand that programmatic focus never matches :focus-visible is
   too coarse to plan a specimen with.

   The arithmetic is no longer only recorded here. token-pairs.json now carries a
   nonTextPairs section, and the ring is measured in it at 3:1 in every theme, so it
   cannot silently return to what it was. One entry rather than two: focus-ring-on-canvas
   holds the accent against the canvas, while the ring on a card is the same pair of
   tokens as the TEXT pairing accent-on-surface, which already holds them to 4.5 and so
   would go red first. What stays prose is the halo: the box-shadow is reinforcement around the
   opaque outline rather than the indicator itself, and declaring a ratio WCAG does
   not ask for is how a data file teaches people to ignore it. */
[data-terp]:focus-visible {
  outline: 2px solid var(--color-fg-accent);
  outline-offset: 1px;
  box-shadow: 0 0 0 3px var(--color-focus-ring);
}

/* Buttons ------------------------------------------------------------------ */
/* Touch browsers can keep :hover matched until the next tap. The press and
   keyboard focus rules stay available regardless of the pointing device. */
@media (hover: hover) {
  [data-terp="button"][data-variant="primary"]:hover:not(:disabled) {
    background: var(--color-brand-primary-hover);
  }
  [data-terp="button"]:is([data-variant="outline"], [data-variant="raised"], [data-variant="tonal"],
    [data-button-face="outline"], [data-button-face="tonal"]):hover:not(:disabled) {
    background: var(--color-brand-primary-hover);
    color: var(--color-brand-primary-contrast);
    border-color: var(--color-brand-primary-hover);
  }
  [data-terp="button"][data-variant="secondary"]:hover:not(:disabled) {
    background: var(--color-neutral-100);
  }
  [data-terp="button"][data-variant="ghost"]:hover:not(:disabled) {
    background: var(--color-neutral-100);
    color: var(--color-neutral-900);
  }
  [data-terp="button"][data-variant="danger"]:hover:not(:disabled) {
    filter: brightness(0.94);
  }
}
[data-terp="button"]:is([data-variant="raised"], [data-button-face="raised"]):active:not(:disabled) {
  box-shadow: none;
}
[data-terp="button"]:active:not(:disabled) {
  transform: translateY(1px);
}
[data-terp="button"]:disabled {
  opacity: 0.55;
  cursor: not-allowed;
}
/* A loading button IS disabled — the component sets both — so this has to sit here rather
   than in terp.base beside the other attribute-keyed button rules. In terp.base it would
   lose to the :disabled rule above on layer order and the cursor would silently stay
   not-allowed, which reads as "you may not" where the truth is "not yet". Declared after
   it so source order settles the tie the equal (0,2,0) specificity leaves.

   Neither cursor is visible to any lane: Playwright's screenshots do not paint a pointer.
   The computed lane asserts both. */
[data-terp="button"][data-loading="true"] {
  cursor: progress;
}

/* Icon-only buttons: the shell's two header toggles, four pagination arrows, the
   toast dismisser, the combobox's clear button, the calendar's two month arrows,
   the DataView's expand toggle, the view-options panel's two reorder arrows, the
   DataView toolbar's clear-search button and two layout toggles, and the password
   field's reveal toggle.
   SEVENTEEN SITES sharing a transition and nothing else — no shared SURFACE, because
   each is styled by where it sits. Sites rather than elements: the reorder arrows
   render twice per column row, so the element count is a function of how many
   columns a view has, while the list of places to check is fixed.

   The list matters because the escalations here retired per consumer, and an
   incomplete list is the input a future reader uses to decide whether a new one is
   needed. It is also the thing most likely to go stale, and it did: this count sat
   at eleven, then thirteen, while the toolbar added three wearers in a commit that
   updated none of the five places the number is written down. Grep for the number
   word before trusting it: a comment-stripped scan for the marker attribute itself is
   the only authority.

   THE HOVER PAIR NO LONGER SHOUTS, and the component that was why is the one that
   just migrated: AppShell's toggleStyle declared background and colour inline on the
   shell's two toggles, the last two elements wearing this marker able to out-rank a
   layered rule. Their resting look is a scoped base rule now
   ([data-terp="appshell-header"] > [data-terp="iconbutton"] and the drawer's brand row),
   so this rule wins on LAYER instead — terp.state over terp.base — whatever its
   specificity. These were the last two escalations in the sheet.

   The :not([aria-pressed="true"]) on that pair is not defensive, and it is what
   makes shouting here safe. This marker is worn by toggles whose PRESSED look is
   byte-identical to these two values, so unguarded an !important hover paints an
   inactive toggle exactly like the active one — and because the declaration is
   both layered and important, nothing could restore it: not a higher-specificity
   author rule, not a later one, not an app's own unlayered stylesheet, which for
   important declarations sorts BELOW every layer. The guard makes the two rules
   mutually exclusive rather than merely equal-valued; without it they weigh
   (0,3,0) against (0,4,0) in one layer with the !important on the wrong one, and
   are benign only by coincidence of values. Same shape as
   [data-terp="tab"]:hover:not(:disabled):not([aria-selected="true"]).

   Safe by enumeration rather than by hope: aria-pressed appears at exactly two
   sites in the whole package, and both of them ARE these toggles — no header toggle,
   pager arrow, month arrow, reorder arrow, toast dismisser or combobox clear button
   carries it, so every other element wearing this marker keeps its hover unchanged.
   It was three until the search-scope control stopped claiming to be a toggle button
   when what it actually does is swap its label. That the enumeration got smaller
   rather than larger is the useful direction: this guard is safe for a reason that
   has to be re-derived whenever a component gains the attribute.

   The :disabled cursor no longer shouts, and re-deriving that is more useful than
   trusting it. The question is never "has anything migrated" but "can any element
   this selector matches still beat it" — so: which of the seventeen can carry the
   disabled attribute at all? The shell's toggles cannot (no disabled prop). The
   toast dismisser cannot. The combobox's clear button renders only while the
   field is enabled and takes no disabled of its own. The calendar's arrows page
   the month unconditionally. The expand toggle has no disabled state. That leaves
   the four pagination arrows, which were the ONLY consumer, and which set cursor
   in pagerButtonStyle until this commit. So the escalation retired with them, and
   the day a calendar arrow gains a min/max bound the answer changes back. */
@media (hover: hover) {
  [data-terp="iconbutton"]:hover:not(:disabled):not([aria-pressed="true"]) {
    background: var(--color-neutral-100);
    color: var(--color-neutral-900);
  }
}
[data-terp="iconbutton"]:disabled,
[data-terp="iconbutton"][aria-disabled="true"] {
  opacity: 0.4;
  cursor: not-allowed;
}

/* Inputs / selects / textareas -------------------------------------------- */
/* The escalation these carried is gone, and the condition for removing it was
   the marker's LAST consumer rather than its first. The input marker is shared
   by six elements — Input, Select, Textarea, the Combobox text box and both
   date-picker triggers — and while the latter three still styled themselves
   inline, these rules needed !important to reach them at all. Dropping it when
   only the text controls had migrated left a disabled Combobox painted exactly
   like an enabled one and deleted the aria-invalid border outright. All six
   now take their base from this sheet, so layer order is enough. */
/* The invalid exclusion is not tidying. This selector weighs (0,4,0) and the danger border below
   weighs (0,2,0), both unlayered against each other inside terp.state — so without the third
   :not() a pointer resting on a field that has just failed validation repaints its border from
   the danger token to a neutral grey, and the error state disappears for exactly as long as the
   user is pointing at the thing they need to fix. Narrowing the aggressor rather than adding a
   competing [aria-invalid="true"]:hover rule is this sheet's convention. */
[data-terp="input"]:hover:not(:disabled):not(:focus):not([aria-invalid="true"]) {
  border-color: var(--color-neutral-500);
}
/* The magnifier and search text identify this field. Use the surface for hover feedback. */
[data-terp="dataview-toolbar-search"] > [data-terp="input"]:hover:not(:disabled):not(:focus):not([aria-invalid="true"]) {
  border-color: var(--color-border-subtle);
  background-color: var(--color-bg-subtle);
}
[data-terp="input"]:focus {
  border-color: var(--color-fg-accent);
  box-shadow: 0 0 0 3px var(--color-focus-ring);
}
[data-terp="input"]::placeholder {
  color: var(--color-fg-subtle);
  opacity: 1;
}
[data-terp="input"] option {
  color: var(--color-fg-default);
  background: var(--color-bg-surface);
}
[data-terp="input"]:disabled {
  background-color: var(--color-neutral-100);
  color: var(--color-fg-subtle);
  cursor: not-allowed;
}
[data-terp="input"][aria-invalid="true"] {
  border-color: var(--color-status-danger);
}
/* Number steppers are browser chrome and cannot be token-themed consistently.
   Keep keyboard/wheel/manual numeric input while removing the mismatched arrows. */
[data-terp="input"][type="number"] {
  appearance: textfield;
  -moz-appearance: textfield;
}
[data-terp="input"][type="number"]::-webkit-inner-spin-button,
[data-terp="input"][type="number"]::-webkit-outer-spin-button {
  appearance: none;
  -webkit-appearance: none;
  margin: 0;
}

/* Checkboxes / radios / switches ------------------------------------------- */
[data-terp="checkbox"]:disabled,
[data-terp="radio"]:disabled,
[data-terp="switch"]:disabled {
  cursor: not-allowed;
}
/* :has() rather than an attribute on the label: the label has no idea whether
   its control is disabled, and threading that through would duplicate state
   the DOM already carries. */
[data-terp="control-label"]:has([data-terp="checkbox"]:disabled),
[data-terp="control-label"]:has([data-terp="radio"]:disabled),
[data-terp="control-label"]:has([data-terp="switch"]:disabled) {
  cursor: not-allowed;
  color: var(--color-fg-subtle);
}

/* Sidebar navigation links (from the shell or any app-provided <a>).

   THE LAST TWO NAV ESCALATIONS ARE GONE. Their consumer was NAV_LINK_STYLE, the
   CSSProperties object AppShell exported for every router's link renderer to spread onto
   its own link element — colour and background inline on the very elements this selector
   matches, so nothing but !important could reach them. The resting look is a base rule
   now and the exported constants no longer exist.

   The hover skips the active route (aria-current="page") so the active route's fill and
   rail (below) are not washed out on hover, and that same attribute is what carries the
   active look at all now that NAV_LINK_ACTIVE_STYLE is gone. It is not a shell attribute:
   every router sets it on the link it considers current, which is exactly the kind of
   reuse the breadcrumb case sanctions — the caller owns the element and the attribute, and
   the shell owns only where it sits.

   The rail's scrollbar suppression moved from an attribute on the nav to the sidebar's,
   because collapsed is one fact and it now has one owner. */
@media (hover: hover) {
  [data-terp="appshell-nav"] a:hover:not([aria-current="page"]) {
    background: color-mix(in srgb, var(--color-sidebar-accent) 50%, transparent);
    color: var(--color-sidebar-fg);
  }
}
/* The soft fill alone can be almost indistinguishable from the sidebar.
   The mark uses the same contrast-checked ink as the label, inside the fill.
   It takes up no space and leaves the focus outline independent. */
[data-terp="appshell-nav"] a[aria-current="page"] {
  position: relative;
  background: var(--color-nav-current-bg);
  color: var(--color-nav-current-fg);
  font-weight: var(--font-weight-semibold);
}
[data-terp="appshell-nav"] a[aria-current="page"]::before {
  content: "";
  position: absolute;
  inset-inline-start: var(--space-1);
  block-size: var(--space-4);
  inline-size: 3px;
  border-radius: var(--radius-sm);
  background: currentColor;
}
[data-terp="appshell"][data-nav-indicator="underline"] [data-terp="appshell-nav"] a[aria-current="page"]::before {
  inset-inline-start: 25%;
  inset-block-end: var(--space-1);
  inline-size: 50%;
  block-size: var(--border-width-base);
}
[data-terp="appshell"][data-nav-indicator="dot"] [data-terp="appshell-nav"] a[aria-current="page"]::before {
  inset-inline-start: var(--space-1);
  inline-size: 0.375rem;
  block-size: 0.375rem;
  border-radius: var(--radius-full);
}
/* The nav scroller can clip an outer outline. The current item leaves room
   for this ring between the edge and its marker. */
[data-terp="appshell-nav"] a:focus-visible {
  outline: 2px solid currentColor;
  outline-offset: -2px;
}
[data-terp="appshell-sidebar"][data-collapsed="true"] [data-terp="appshell-nav"] {
  overflow-x: hidden;
  scrollbar-width: none;
}
/* The rail's group separation. The label is visually hidden here (it joins the block above), so
   without this the groups are a single undifferentiated column of icons and the structure the
   expanded sidebar shows simply disappears at 4rem. A rule the LINE has to carry, because the
   label cannot: the divider is what is left of the label once the text is gone.

   It replaces rather than adds to the expanded margin — same specificity family, one attribute
   more — so the rail does not pay 1rem per group in a column that is already scrolling. */
[data-terp="appshell-sidebar"][data-collapsed="true"] [data-terp="appshell-nav-group"] + [data-terp="appshell-nav-group"] {
  margin-block-start: var(--space-2);
  padding-block-start: var(--space-2);
  border-block-start: var(--border-width-thin) solid var(--color-sidebar-border);
}
[data-terp="appshell-sidebar"][data-collapsed="true"] [data-terp="appshell-nav"]::-webkit-scrollbar {
  width: 0;
  height: 0;
}
@media (hover: hover) {
  [data-terp="appshell-brand"]:hover {
    background: var(--color-sidebar-accent);
  }
  [data-variant="mobile"] [data-terp="appshell-header"] > [data-terp="appshell-brand"]:hover {
    background: var(--color-bg-subtle);
  }
  [data-terp="appshell-brand-row"] > [data-terp="iconbutton"]:hover {
    background: var(--color-sidebar-accent);
    color: var(--color-sidebar-fg);
  }
}
/* The skip link, visible only while focused.
   In terp.state, and that is not filing: the resting half is the shared visually-hidden block
   in terp.base, which sets position, a 1px box and clip, and un-hiding has to beat all of it.
   On specificity it would not — a selector list takes the specificity of the member that
   MATCHES, and for this element that member is [data-terp="appshell-skip-link"] at (0,1,0),
   the same weight as this rule. (An earlier version of this comment cited the list's (0,3,0)
   member, which is the collapsed-rail selector and never matches a skip link; that reading
   would have made the rules a source-order coin flip rather than a layer decision.) Layer
   order settles it with nothing to reason about.
   :focus-visible rather than :focus, matching the sheet's shared ring: a skip link reached by
   pointer is a link nobody asked to see.
   Above the sticky header (30) and its backdrop (40) so it is not painted under the chrome it
   sits over; below the drawer (50) because nothing should paint over an open modal. Stacking
   order does NOT keep it out of the drawer's focus trap and this comment used to say it did —
   z-index has no bearing on tab order. The link is simply not RENDERED while the drawer is
   open; see AppShell. */
/* The skip link's target takes focus and must NOT paint the shared ring.
   The main element carries a data-terp marker and now a tabIndex of -1, which together put it
   in scope of the shared [data-terp]:focus-visible ring — so activating the skip link outlined
   the entire content column, header to footer, plus a 3px halo. Measured: it matches
   :focus-visible, with a 2px solid outline and rgba(37,99,235,0.35) 0 0 0 3px. The ring exists
   to say which CONTROL will take the next keystroke; a scroll target that was focused
   programmatically is not one, and the visible result of following a skip link should be the
   content rather than a box drawn around it.
   Scoped to this marker rather than to tabindex=-1 in general: other elements take -1 for other
   reasons and some of them are controls. */
[data-terp="appshell-main"]:focus-visible {
  outline: none;
  box-shadow: none;
}
[data-terp="appshell-skip-link"]:focus-visible {
  position: fixed;
  top: var(--space-2);
  inset-inline-start: var(--space-2);
  z-index: var(--z-index-skip-link);
  width: auto;
  height: auto;
  margin: 0;
  padding: var(--space-2) var(--space-3);
  clip: auto;
  overflow: visible;
  background: var(--color-neutral-0);
  color: var(--color-fg-accent);
  border: var(--border-width-thin) solid var(--color-fg-accent);
  border-radius: var(--radius-control);
  font-family: var(--font-family-sans);
  font-size: var(--font-size-sm);
  font-weight: var(--font-weight-medium);
  text-decoration: none;
}

/* Tabs -------------------------------------------------------------------- */
/* Weight and fill distinguish the selected tab from a pointer hover. */
[data-terp="tab"][aria-selected="true"] {
  font-weight: var(--font-weight-semibold);
  color: var(--color-tab-current-fg);
  background: var(--color-tab-current-bg);
}
@media (hover: hover) {
  [data-terp="tab"]:hover:not(:disabled):not([aria-selected="true"]) {
    color: var(--color-neutral-900);
    background: var(--color-neutral-100);
  }
}
[data-terp="tab"]:disabled {
  opacity: 0.5;
  cursor: not-allowed;
}

/* Module navigation ------------------------------------------------------- */
/* ModuleNav selects its link from the current path. */
[data-terp="module-nav-link"][data-active="true"] {
  color: var(--color-tab-current-fg);
  background: var(--color-tab-current-bg);
  font-weight: var(--font-weight-semibold);
}
/* Keep the indicator visible on pale fills and when two states share a colour. */
[data-terp="tab"][aria-selected="true"],
[data-terp="module-nav-link"][data-active="true"] {
  position: relative;
}
[data-terp="tab"][aria-selected="true"]::after,
[data-terp="module-nav-link"][data-active="true"]::after {
  content: "";
  position: absolute;
  inset-inline-start: var(--space-1);
  inset-block-start: 50%;
  transform: translateY(-50%);
  inline-size: 0.3125rem;
  block-size: 0.3125rem;
  border-radius: var(--radius-full);
  background: currentColor;
}

/* Hub cards --------------------------------------------------------------- */
/* The hover state is the accent edge, and nothing else.

   It was four declarations over three elements: the card lifted a pixel and took a shadow,
   the body's border went accent, the title's colour went with it. The lift is what people
   actually noticed, and not kindly. A hub is a grid of large targets, so a pointer on its way
   to one card sweeps across every card between here and there, and each one twitched as it
   passed — motion reporting the cursor's position, which the cursor already reports. Movement
   in an interface should say something the still frame cannot; this said nothing, on a surface
   that shows several of itself at once. The shadow went with it rather than separately: a
   1px rise and a 1px shadow are one effect, elevation, and half of an elevation reads as a
   rendering fault rather than as restraint.

   That leaves the edge to carry the whole state, and it is enough to: accent against
   neutral-200 is the same signal the rest of the sheet uses for is-this-one, it lands on the
   element the pointer is actually over, and it moves no layout. The title's accent came off
   with it — not because it was objectionable, but because two properties saying one thing is
   how a hover state grows back into four.

   The edge recolours hubcard-BODY, not the card, and that distinction is the reason this rule
   was dead for as long as it was. It used to set border-color on [data-terp="hubcard"], the
   outer <li>, which has no border at all: HubPage puts the visible edge on the inner
   hubcard-body span. Measured in a browser rather than reasoned about, because no baseline
   captures a hover — the li computed border 0px none at rest and 0px none in the accent colour
   on hover, while the shadow and the transform, being on the element that could take them, did
   apply. So through that whole period the hover was a lift with no edge, the exact inverse of
   what it is now.

   THE ESCALATION IS GONE, and this file was the condition for it. hubcard-body's border was
   declared inline in HubPage, on the very element this selector matches, so no layered rule
   could reach it at any specificity. That surface takes its base from terp.base now, so layer
   order alone is enough. The title's colour was the same story and retired the same way; its
   hover half is gone with the rest of the state, so one of the seven is now moot rather than
   merely retired. */
@media (hover: hover) {
  [data-terp="hubcard"]:hover:not(:has([aria-disabled="true"])) [data-terp="hubcard-body"] {
    border-color: var(--color-fg-accent);
  }
}

/* A collapsed sidebar can have the opposite polarity from the page. Invert
   the sidebar's own checked pair so the icon and the selected tile both show. */
[data-terp="appshell-sidebar"][data-collapsed="true"] [data-terp="appshell-nav"] a[aria-current="page"] {
  background: var(--color-sidebar-fg);
  color: var(--color-sidebar-bg);
}
[data-terp="appshell-sidebar"][data-collapsed="true"] [data-terp="appshell-nav"] a[aria-current="page"]::before {
  content: none;
}
[data-terp="dataview-toolbar-layout"] > [data-terp="iconbutton"][aria-pressed="true"] {
  background: var(--color-fg-muted);
  border-color: transparent;
  color: var(--color-bg-surface);
}

@media (forced-colors: active) {
  [data-terp="appshell-nav"] a[aria-current="page"],
  [data-terp="appshell-sidebar"][data-collapsed="true"] [data-terp="appshell-nav"] a[aria-current="page"],
  [data-terp="dataview-toolbar-layout"] > [data-terp="iconbutton"][aria-pressed="true"],
  [data-terp="tab"][aria-selected="true"],
  [data-terp="module-nav-link"][data-active="true"] {
    forced-color-adjust: none;
    background: Highlight;
    color: HighlightText;
  }
  :is([data-terp="appshell-nav"] a, [data-terp="iconbutton"], [data-terp="tab"], [data-terp="module-nav-link"]):focus-visible {
    outline: 2px solid CanvasText;
    outline-offset: 2px;
  }
}

/* Breadcrumb links -------------------------------------------------------- */
[data-terp="breadcrumbs"] a:focus-visible {
  outline: 2px solid var(--color-fg-accent);
  outline-offset: 1px;
}
@media (hover: hover) {
  [data-terp="breadcrumbs"] a:hover {
    color: var(--color-fg-default);
    background-color: var(--color-bg-subtle);
    border-radius: var(--radius-sm);
    box-shadow: 0 0 0 var(--space-1) var(--color-bg-subtle);
  }
}

/* Sequence links ----------------------------------------------------------- */
/* The ghost button's hover, for links that read as one (see the bar's rule in terp.base). */
[data-terp="page-sequence-previous"] > a:hover,
[data-terp="page-sequence-next"] > a:hover {
  background: var(--color-neutral-100);
  color: var(--color-neutral-900);
}
/* The shared ring, restated for an anchor that carries no marker of its own: the router renders
   it, so [data-terp]:focus-visible cannot reach it, and without this a keyboard user stepping
   through a series would get whatever ring the browser draws by default. */
[data-terp="page-sequence-previous"] > a:focus-visible,
[data-terp="page-sequence-next"] > a:focus-visible {
  outline: 2px solid var(--color-fg-accent);
  outline-offset: 1px;
  box-shadow: 0 0 0 3px var(--color-focus-ring);
}

/* The canvas's ring, drawn on its host (ADR 0179). A canvas that answers keys takes focus, and
   it fills the host's layer edge to edge, so any ring drawn around it lies outside the host's
   padding box and the host's clip cuts all of it away: a keyboard user on the canvas saw no
   indicator at all. The host's own outline and shadow sit outside the box it clips, so the ring
   moves there, the shared ring's declarations unchanged, while the canvas has keyboard focus. */
[data-terp="canvas-host"]:has(> [data-terp="canvas-host-layer"] > :focus-visible) {
  outline: 2px solid var(--color-fg-accent);
  outline-offset: 1px;
  box-shadow: 0 0 0 3px var(--color-focus-ring);
}

[data-terp="canvas-host"][data-edge-to-edge]:has(> [data-terp="canvas-host-layer"] > :focus-visible) {
  outline-offset: -3px;
  box-shadow: none;
}

/* Keep the keyboard indicator inside the panel, including where the host clips its edge. */
[data-terp="canvas-host-panel"]:focus-visible {
  outline: 2px solid var(--color-fg-accent);
  outline-offset: -2px;
}

/* The pager's disabled ink, scoped rather than added to the shared iconbutton
   rule above: of the seventeen sites wearing that marker only six can be disabled at
   all — these four and the view-options panel's two reorder arrows, which carry
   their own scoped ink below for the same reason — and giving the shared rule a
   colour would change how a disabled calendar arrow looks the day one becomes
   disableable. The shared rule supplies the opacity and the cursor; this supplies
   the ink the pager had inline. */
[data-terp="dataview-pager"] > [data-terp="iconbutton"]:disabled,
[data-terp="dataview-pager"] > [data-terp="iconbutton"][aria-disabled="true"] {
  color: var(--color-neutral-300);
}

/* A disabled inline action outranks a destructive one, which is the order the
   component's own ternary had: disabled first, destructive second. Here that
   ordering is the LAYER rather than the sequence of two equal-specificity rules
   — terp.state over terp.base — so it cannot be broken by moving a block. */
[data-terp="dataview-inline-action"]:disabled {
  color: var(--color-neutral-300);
  cursor: not-allowed;
}

/* A reorder arrow at the end of the list. The ink is scoped here for the same
   reason the pager's is: only a handful of the elements wearing the icon-button
   marker can be disabled, and putting a colour on the shared rule would change
   how a disabled month arrow looks the day one becomes disableable. */
[data-terp="dataview-column-option"] > [data-terp="iconbutton"]:disabled {
  color: var(--color-neutral-300);
}

/* DataView table ----------------------------------------------------------- */
/* Column resizing switches the table from auto to fixed layout, so the columns
   the user is not dragging stop reflowing mid-drag. A state, and an enumerable
   one, so it is an attribute rather than the inline table-layout it used to be
   — which also means the resting table declares no style attribute at all. */
[data-terp="dataview-table"][data-resizing="true"] {
  table-layout: fixed;
}
[data-terp="dataview-table"] tbody tr {
  transition: background-color var(--motion-duration-fast) var(--motion-easing-standard);
}
/* --color-interactive-hover, which is the semantic name for the value every control's
   hover in this sheet already spells, and the token's first reader. The row was one step
   lighter, on the canvas value, so once the table frame stopped painting a fill there was
   nothing for a hover to differ from.

   THE ROW'S OWN COLOUR WINS, and the two :not() clauses are the whole of that rather than
   defensive noise. A row's tone and its selection tint are painted on the tr; this wash is
   painted on the td, and a cell background paints ABOVE its row's. So without the guards,
   pointing at a selected row repaints it #f1f5f9 over #eff6ff and it reads as unselected,
   and pointing at a danger-toned row erases the tone entirely. Both are data; the wash is
   an affordance, and an affordance may not overwrite what the row is telling you.

   The selection half only became visible when --color-interactive-selected split away from
   --color-neutral-50: while both spelled the same value the collision painted identically
   and no baseline could have shown it. The tone half was live before that and equally
   unpicturable, because no specimen renders a hovered row at all.

   A guarded row therefore shows no wash change and the cursor is what says it is hoverable
   there — which is exactly what this comment already claimed for the neutral tone, whose
   --color-neutral-100 happens to equal this token in every theme. That was true by
   coincidence for one tone; it is true by construction for all of them now. */
@media (hover: hover) {
  [data-terp="dataview-table"] tbody tr:not([data-tone]):not([data-selected="true"]):hover td {
    background: var(--color-interactive-hover);
  }
  [data-terp="dataview-card"]:not([data-tone]):has(${recordAnchor}):hover {
    background: var(--color-interactive-hover);
  }
}
/* The row containing keyboard focus, highlighted because it is the one Enter would
   open. Guarded on data-clickable, and the guard is not decoration: the row marker
   became unconditional when the tone rules moved into this sheet, and without the
   guard this selector silently widened to any row with something focusable in it —
   a selection checkbox in a view with no onRowClick, painting a brand wash over a
   row nothing will open, and over its status tone. Widening it deliberately is a
   defensible change; arriving there as a side effect of marking the row is not.

   Neither lane can see this. The baselines capture the resting state, axe reads a
   static tree, and the keyboard lane is about where focus GOES rather than what it
   paints. So it is pinned from both ends instead: styles.test.ts asserts the guard
   is on this selector, and a unit test asserts a non-clickable row claims no
   data-clickable for it to match.

   The !important is GONE, and the condition was this rule's last inline consumer
   rather than its first. The two halves were never in the same state: the row half
   had nothing to out-shout — a body cell declares no background — while the card
   half faced DataViewCardList's inline background on the very element it matches.
   Both halves now take their surface from this sheet, so terp.state's layer order
   is enough, and the card's tone rules lose to it on layer rather than on
   specificity. Keeping the escalation past this point is the quiet failure: nothing
   would render differently, the declaration would simply become unthemeable. */
/* Both halves carry the data-clickable guard, and the card half did not. A card list stamps
   data-clickable only when onRowClick is set, but renders the selection checkbox on
   selectionEnabled alone — so in a selectable-but-not-clickable list, focusing a checkbox
   washed the whole card in brand-soft and buried its data-tone. Focus is not selection, and
   a card that does nothing when clicked has no "activate me" state to advertise. */
[data-terp="dataview-row"][data-clickable="true"]:focus-within td,
[data-terp="dataview-card"][data-clickable="true"]:focus-within {
  background: var(--color-brand-primary-soft);
}

${recordAnchor}:focus-visible {
  outline: var(--border-width-base) solid currentColor;
  outline-offset: var(--space-1);
}
/* Keep row selection and status colours visible. Focus follows the one native record link. */
[data-terp="dataview-row"]:not([data-tone], [data-selected]):has(${recordAnchor}:focus-visible) > td,
[data-terp="dataview-card"]:not([data-tone]):has(${recordAnchor}:focus-visible) {
  background: var(--color-interactive-hover);
}

/* Combobox options. data-active is the roving keyboard/pointer highlight, which
   is not selection — both can be true at once, and the selected rule is
   declared second so it wins on the option the user actually chose. */
[data-terp="combobox-option"][data-active="true"] {
  background: var(--color-neutral-100);
}
[data-terp="combobox-option"][aria-selected="true"] {
  color: var(--color-fg-accent);
  font-weight: var(--font-weight-semibold);
}
[data-terp="combobox-option"]:disabled {
  color: var(--color-neutral-400);
  cursor: not-allowed;
}

/* Calendar days. Selection is the filled accent surface, so its label is the
   one token allowed on it; a day inside a range gets the soft wash instead. */
[data-terp="calendar-day"][data-in-range="true"] {
  background: var(--color-brand-primary-soft);
}
[data-terp="calendar-day"][aria-selected="true"] {
  border-color: var(--color-brand-primary);
  background: var(--color-brand-primary);
  color: var(--color-brand-primary-contrast);
}
/* A day that is BOTH outside the visible month and inside the selected range: the two rules
   above set different properties, so both apply and the subtle ink lands on the accent wash
   rather than on the panel surface. That pairing fails WCAG AA in two of the five themes
   (measured: light 4.37:1, midnight 4.26:1). The muted ink is 5.19:1 at worst across the five,
   and muted-on-soft is now a declared pairing — which is what gates it, and not for the reason
   one would guess. A specimen was added that paints the state, and axe still will not report
   it: it returns color-contrast as INCOMPLETE for these cells, reasoning that "Element content
   is too short to determine if it is actual text content". A one- or two-digit day number is
   below its heuristic. So axe can never gate contrast on a day cell — nor on any other
   one-glyph surface here, the toast dismisser and the breadcrumb separator included — and the
   declared-pairings gate in @terpjs/contract is the only lane that covers them. Measured,
   because the obvious assumption was that painting the state would be enough.

   The :not() guard is load-bearing rather than defensive. Without it this selector weighs
   (0,3,0) against the aria-selected rule's (0,2,0) in the same layer and would strip the
   contrast ink off a selected range ENDPOINT — and the endpoints are in range, because
   isWithinRange uses >= and <=. */
[data-terp="calendar-day"][data-in-range="true"][data-outside-month="true"]:not([aria-selected="true"]) {
  color: var(--color-fg-muted);
}
[data-terp="calendar-day"]:disabled {
  color: var(--color-neutral-300);
  cursor: not-allowed;
}

/* Menu items and the menu trigger.

   The escalation on these two item rules is GONE, and the condition for removing
   it was the marker's LAST consumer rather than its first. MenuItem is the only
   thing in the package that renders data-terp="menu-item" — unlike input, which
   six elements wear — so once it stopped carrying inline base styles there was
   nothing left for the rules to out-shout, and layer order is enough. Keeping
   !important past that point is the quiet failure: nothing renders differently,
   the rule just silently outranks an app's own unlayered stylesheet, which this
   phase exists to empower. Both directions are pinned in styles.test.ts.

   The base declarations that used to sit up here — the item's transition and
   radius — have moved down to terp.base where they belong. They were here only
   because an inline style would have beaten them anywhere. */
[data-terp="menu-item"]:hover:not(:disabled) {
  background: var(--color-neutral-100);
  color: var(--color-neutral-900);
}
[data-terp="menu-item"][data-selected="true"] {
  background: var(--color-brand-primary-soft);
  color: var(--color-fg-accent);
}
[data-terp="menu-item"]:disabled {
  color: var(--color-neutral-300);
  cursor: not-allowed;
}
/* No :disabled rule for the trigger: Menu exposes no disabled prop, so the
   button can never carry the attribute. A selector matching nothing is dead
   styling that reads as live — the rule sits in the sheet looking like the state
   is handled. :not(:disabled) stays on the hover, because it costs nothing and
   the day the prop arrives the hover is already correct. */
@media (hover: hover) {
  [data-terp="menu-trigger"]:hover:not(:disabled) {
    background: var(--color-neutral-100);
    color: var(--color-neutral-900);
  }
}

/* Dialogs: ::backdrop cannot be set inline, so the dim layer lives here and
   matches the mobile drawer backdrop for one consistent overlay darkness. */
[data-terp="dialog"]::backdrop {
  background: rgb(0 0 0 / 0.4);
}

/* Spinner keyframes for the LoadingState ring. */
@keyframes terp-spin {
  from { transform: rotate(0deg); }
  to   { transform: rotate(360deg); }
}
[data-terp="spinner-ring"] {
  animation: terp-spin 0.8s linear infinite;
}

}

@layer terp.motion {
/* Respect the user's reduced-motion preference — kill transitions and the
   spinner animation everywhere the sheet applies them.

   The layer puts this above terp.base and terp.state, which is enough for
   every transition this sheet declares ON a marked element. It is NOT enough
   for the ones still declared inline: AppShell's nav links and HubPage's card
   title each set transition in a style object, and no layer beats the style
   attribute — without !important a reduced-motion user still got those
   animations, an accessibility preference silently ignored that no screenshot
   can see. Those come off when the two components migrate.

   Note the selector list is the real limit here, not the layer: a transition
   on an element carrying no data-terp is reached only if something below names
   it. Breadcrumb links are such a case and are listed, and so are the shell's
   nav links, whose element belongs to the caller's router.

   THE LAST ESCALATION IN THE SHEET IS GONE, and it was the widest. Its
   consumers were the three inline transitions left in the package: the shell's
   nav-link transition (NAV_LINK_STYLE), the hub card title's (titleTextStyle)
   and the sidebar's own transition: width. The first became a rule; the second
   became a rule and has since gone entirely, with the title's hover colour that
   was its only reason to exist; the third was the documented escape — the aside
   carried no marker, so nothing here matched it and a reduced-motion user
   watched the rail animate — and it is closed by the sidebar taking a marker and
   its width becoming a rule. With no style attribute left to out-shout, layer
   order alone wins: terp.motion sits above terp.base and terp.state, so
   transition: none needs nothing shouted. Measured, not assumed: under
   prefers-reduced-motion the sidebar, a nav link and a hub card BODY all compute
   transition-duration 0s. The body rather than the title, and the swap is the
   point rather than a tidy-up: the title has no transition to suppress any more,
   so asserting 0s on it would pass against a default and witness nothing. */
@media (prefers-reduced-motion: reduce) {
  [data-terp],
  [data-terp="appshell-nav"] a,
  [data-terp="breadcrumbs"] a,
  [data-terp="dataview-table"] tbody tr {
    transition: none;
  }
  [data-terp="spinner-ring"] { animation: none; }
}
}
`;

/**
 * The property stamped on the constructed sheet so a second call recognises it.
 *
 * On the sheet object rather than on an element or a `data-` attribute: the sheet
 * lives on the `document`, so the mark is document-scoped exactly like the old
 * element-id check was, and it cannot collide with the `data-terp*` selectors
 * this very stylesheet declares.
 */
const ADOPTED_MARKER = "__terpStylesId";

/** A constructed sheet plus the mark identifying it as ours. */
type MarkedSheet = CSSStyleSheet & { [ADOPTED_MARKER]?: string };

/**
 * `document.adoptedStyleSheets` is absent in jsdom, so the property is read
 * through a type that admits that. Cast via `unknown` rather than intersected
 * with `Document`, because the DOM lib declares the property as always present
 * and an intersection would keep that stricter declaration.
 */
type AdoptableDocument = { adoptedStyleSheets?: MarkedSheet[] };

/**
 * Inject the react-core interaction-state stylesheet once per document.
 *
 * Prefers a **constructable stylesheet** (`new CSSStyleSheet()` +
 * `document.adoptedStyleSheets`), because that is the only injection route a
 * Content-Security-Policy does not have to widen for. A `<style>` element's
 * rules are inline styles as far as CSP is concerned, so shipping them obliged
 * every generated app to serve `style-src 'unsafe-inline'` — a keyword that,
 * once present, also permits every *other* inline stylesheet on the page,
 * including one an injection managed to introduce. Measured in Chromium: an
 * adopted sheet applies cleanly under `style-src 'self'` while a `<style>`
 * element is reported as a `style-src-elem` violation and its rules dropped.
 *
 * The `<style>` element remains the fallback, because a browser without
 * constructable stylesheets would otherwise render the chrome unstyled. Under a
 * strict policy those browsers get no styling either way, so the fallback only
 * ever helps.
 *
 * SSR-safe: no-op when `document` is undefined. Idempotent by either route — the
 * adopted sheet carries {@link ADOPTED_MARKER}, the element is keyed by
 * {@link TERP_STYLES_ID} — so repeated calls from any component's module scope
 * attach the rules exactly once. Neither route touches an HTML sink: the element
 * path sets `textContent`, never `innerHTML`, and `replaceSync` parses CSS only.
 */
export function injectTerpStyles(): void {
  if (typeof document === "undefined") {
    return;
  }
  if (document.getElementById(TERP_STYLES_ID) !== null) {
    return;
  }

  const adopted = (document as unknown as AdoptableDocument).adoptedStyleSheets;
  if (adopted !== undefined && typeof CSSStyleSheet === "function") {
    if (adopted.some((sheet) => sheet[ADOPTED_MARKER] === TERP_STYLES_ID)) {
      return;
    }
    try {
      const sheet: MarkedSheet = new CSSStyleSheet();
      sheet.replaceSync(TERP_STYLES_CSS);
      sheet[ADOPTED_MARKER] = TERP_STYLES_ID;
      (document as unknown as AdoptableDocument).adoptedStyleSheets = [...adopted, sheet];
      return;
    } catch {
      // A browser that exposes the API but refuses this sheet still gets styling.
    }
  }

  const el = document.createElement("style");
  el.id = TERP_STYLES_ID;
  el.textContent = TERP_STYLES_CSS;
  document.head.appendChild(el);
}
