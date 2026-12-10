import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";

import {
  MEDIUM_VIEWPORT,
  NARROW_VIEWPORT,
  ROOMY_VIEWPORT_QUERY,
  WIDE_VIEWPORT_QUERY,
} from "./breakpoints";
import { TERP_STYLES_CSS } from "./styles";

// Vitest stubs .css imports to empty modules, so the sheet is read from disk.
const tokensCss = readFileSync(
  new URL("../../contract/src/tokens.css", import.meta.url),
  "utf-8",
);

// The package keeps its deliberate `"types": []` isolation: react-core source must never
// see ambient Node globals. The source scan uses Vite's raw glob and the sheet needs fs;
// both are declared minimally in raw.d.ts, shared with the other scanning tests.
const sources = import.meta.glob("./**/*.{ts,tsx}", {
  query: "?raw",
  import: "default",
  eager: true,
});

/** Every custom property the token sheet declares (any palette block). */
const declared = new Set(
  [...tokensCss.matchAll(/(--[a-z0-9-]+)\s*:/g)].map((match) => match[1]!),
);

/** The framework sheet with its comments removed — prose naming a token is not a reader. */
const sheet = TERP_STYLES_CSS.replace(/\/\*[\s\S]*?\*\//g, "");

/**
 * Published motion tokens no rule in the sheet reads, as an exact list.
 *
 * The other three are wired: every `transition` in the sheet names
 * `--motion-duration-fast` / `--motion-duration-instant` with
 * `--motion-easing-standard`, which was inert by construction because those tokens'
 * values ARE the `150ms` / `100ms` / `ease` literals they replaced.
 *
 * These four are not, and leaving them that way is a position rather than an omission.
 * They map onto no literal this sheet contains, so there is nothing to convert. The two
 * ways out are both worse than naming them here: deleting them is a **contract change**,
 * since `tokens.manifest.json` publishes them and a consumer may already read one; and
 * giving them readers means inventing overlay entrance/exit animations, which is a
 * behaviour change wearing a token wiring's clothes — and one the screenshot lane cannot
 * see either way, because it runs with `animations: "disabled"`.
 *
 * Exact equality in both directions, which is what makes it a decision instead of drift:
 * wiring one has to shrink this list, and publishing an eighth motion token has to
 * either name a reader or land here with a reason.
 */
const UNREAD_TOKENS: Record<string, string[]> = {
  "--motion-": [
    "--motion-duration-base",
    "--motion-duration-slow",
    "--motion-easing-entrance",
    "--motion-easing-exit",
  ],
  // The published type scale, wired in 4b by the prose components — and the reason it took a
  // new component rather than a conversion is the interesting part. Every motion literal
  // mapped exactly onto a token, so wiring those was inert. Here the sheet writes line heights
  // of 1.2, 1.25, 1.3, 1.4 and 1.5 while the scale offers 1.2, 1.35, 1.5 and 1.7: only 8 of 32
  // literals map. Converting those eight and leaving thirteen is a half-migration, and
  // converting the rest CHANGES rendered line heights across a dozen components — a typography
  // pass with its own baselines, not a token wiring done in passing. New components have
  // nothing depending on their metrics, so they take the scale as published.
  "--font-line-height-": [],
  // EMPTY, and `wide` is what emptied it. It sat here reading "for the uppercase-label
  // treatment nothing in the package uses" — a token waiting for a component. The navigation
  // group label is that treatment, and it takes 0.08em from the scale rather than adding a
  // third bare literal beside the sheet's 0.04em and 0.06em. Which is the whole point of
  // keeping this list: it named the reader before the reader existed, so the new rule had one
  // obvious right answer instead of a plausible wrong one.
  "--font-letter-spacing-": [],
  // The shell's published geometry, tracked from the day it shipped rather than after
  // something rots. All four have readers — two sidebar widths, the header's floor and the
  // content measure — so the list is empty, and empty is the assertion: a fifth shell token
  // added without a rule to read it lands here and has to justify itself. That is the exact
  // offence `--color-fg-on-brand` was deleted for, and the reason it went unnoticed for a
  // release is that only three families were tracked at all. (Still only four: `--color-`,
  // `--space-`, `--radius-` and the rest publish unread tokens with nothing to say so. The
  // sidebar colour family WAS in that state for four releases — five tokens declared in every
  // theme and read by nothing — which is the offence `--color-fg-on-brand` was deleted for. The
  // difference there is that the vocabulary was wrong; here it was right and the readers were
  // missing, so the fix was to wire them. Tracked from now on.)
  "--shell-": [],
  "--page-": [],
  "--color-sidebar-": [],
  // The corners, tracked from the day ADR 0223 gave them roles: a theme's corner setting is
  // only worth offering if something reads it. `xl` is the one step nothing has ever read --
  // nothing said so until this family was tracked. It stays published, because deleting a
  // token the manifest publishes is a contract change, and it stays here, so giving it a
  // reader or deleting it is a recorded decision rather than drift.
  "--radius-": ["--radius-xl"],
  // The faces and the weights, read in full: the heading roles joined both families with their
  // readers in the same change.
  "--font-family-": [],
  "--font-weight-": [],
  // The whole semantic colour layer, which the comment above admitted was untracked and then
  // left untracked. Booked at seventeen of the forty-eight published `--color-` tokens with no
  // `var()` reader anywhere in the sheet — the exact `--color-fg-on-brand` shape that comment
  // describes, seventeen times over. Fifteen now: the flat-card change wired
  // `--color-interactive-hover` (the table row's hover, which had been spelling that value as a
  // ramp step) and `--color-interactive-selected` (the selected row and the selection band,
  // which had no colour of their own at all).
  //
  // Booked as one family rather than four narrower ones on purpose. `--color-bg-`,
  // `--color-border-` and `--color-chart-` are each STILL read by nothing, and the assertion
  // below requires a tracked family to publish more than it books — a deliberate "is the prefix
  // right?" check that a wholly-unread family would trip. The broader prefix subsumes them and
  // still catches the next one. `--color-sidebar-` stays above because it makes a narrower
  // claim worth keeping: that family is read in full.
  //
  // None of these is a defect on its own. They are a published vocabulary that shipped ahead of
  // its consumers — a surface token, borders, an interactive state, the chart ramp and two
  // neutrals — and the point of booking them is that the list can only shrink from here, so
  // wiring one is visible and adding one has to argue.
  //
  // --color-bg-surface came off it when the surface model went back to filling its in-flow
  // blocks. --color-bg-canvas came off it when ADR 0169's surface ladder gave the page ground a
  // reader: the body, the AppShell and the login view name it now. --color-bg-subtle, the
  // ladder's new rung, shipped with its readers in the same change and so never joined. The
  // chart ramp came off it with the charts of ADR 0169's fourth phase, which read all five.
  // --color-border-strong came off it when every control's outline moved onto it from the raw
  // neutral-300 step (ADR 0170), and --color-neutral-500 with it, as the hovered field's border
  // one step past that outline: a theme now retunes the boundary of every control without
  // repainting the disabled ink and the scrollbar that still read the ramp step.
  "--color-": [
    "--color-bg-raised",
    "--color-border-default",
    "--color-border-subtle",
    "--color-interactive-active",
    "--color-neutral-800",
  ],
};

/**
 * Bare `line-height` / `letter-spacing` values still in the sheet, as an exact multiset.
 *
 * The reconciliation debt, made a number so it cannot grow quietly. The scale above is now
 * read, but these 32 declarations predate it and most map onto nothing in it — so a new rule
 * that adds a 27th bare line height has to either use a token or come here and say why, and
 * whoever does the typography pass has a target rather than a grep.
 *
 * Two entries are permanent rather than pending: `line-height: 0` and `line-height: 1` are
 * icon and avatar boxes, where the line box is being removed rather than set to a step on a
 * prose scale.
 */
const BARE_TYPE_LITERALS: Record<string, Record<string, number>> = {
  "line-height": { "0": 2, "1": 5, "1.2": 4, "1.25": 7, "1.3": 1, "1.4": 3, "1.5": 4 },
  // `inherit` is recorded rather than tokenised, and it is the one value here that is not
  // debt: the sort button in a table header must render the tracking its own `th` sets, and
  // naming a token would pin it to whatever that header uses TODAY. The UA stylesheet resets
  // letter-spacing on form controls, so inheritance has to be asked for explicitly — the
  // header and its button were rendering two different treatments side by side until it was.
  //
  // Four `0`s again: the page-title role defaults to sm, where the tight step is worth nothing, and it
  // takes the trail's plain tracking as it did before 0.28.0 set it at xl.
  "letter-spacing": { "0": 4, "0.04em": 1, "0.06em": 1, inherit: 1 },
};

describe("design tokens", () => {
  it("only references custom properties the contract token sheet declares", () => {
    // A fallback-less var() against an undeclared token silently computes to the
    // inherited/initial value — the exact class of bug this guard pins down
    // (e.g. a font-weight token typo reintroducing parent-font inheritance).
    expect(declared.size).toBeGreaterThan(0);
    expect(Object.keys(sources).length).toBeGreaterThan(0);
    const offenders: string[] = [];
    for (const [file, text] of Object.entries(sources)) {
      for (const match of text.matchAll(/var\((--[a-z0-9-]+)\)/g)) {
        const token = match[1]!;
        if (!declared.has(token)) {
          offenders.push(`${file}: ${token}`);
        }
      }
    }
    expect(offenders).toEqual([]);
  });

  it("opts native chrome into the palette via color-scheme (light + dark)", () => {
    // Without `color-scheme`, native chrome the framework cannot restyle — the
    // <select> option popup, and any scrollbar a browser draws natively — stays
    // in OS-light rendering even under the dark theme. The light root declares
    // it and both dark blocks (explicit [data-theme='dark'] and the
    // prefers-color-scheme media query) flip it.
    expect(tokensCss).toContain("color-scheme: light");
    expect(tokensCss.match(/color-scheme: dark/g)?.length ?? 0).toBeGreaterThanOrEqual(2);
  });

  it("spells the one viewport cutover from the published token, in one place", () => {
    // The breakpoint is the other token family nothing can `var()`: CSS forbids a custom
    // property in a media-query condition, and `matchMedia` takes a string, so neither
    // consumer can read `--breakpoint-md` the way a colour is read. The literal is therefore
    // unavoidable — and unguarded it was already written twice, verbatim, in `AppShell` and
    // `DataView`, which is the duplication the diagnosis named.
    //
    // So this holds three things together that CANNOT agree by construction: the token the
    // contract publishes, the string the components hand to `matchMedia`, and the query the
    // stylesheet uses. The third one at least is the complement of the second by construction
    // rather than by a second literal.
    const declaredMd = /--breakpoint-md:\s*([^;]+);/.exec(tokensCss)?.[1]?.trim();
    expect(declaredMd, "the contract should publish --breakpoint-md").toBe("768px");
    expect(NARROW_VIEWPORT).toBe(`(max-width: ${declaredMd})`);
    expect(WIDE_VIEWPORT_QUERY).toBe(`not all and ${NARROW_VIEWPORT}`);
    expect(sheet).toContain(`@media ${WIDE_VIEWPORT_QUERY}`);

    // The second cutover, held the same way. It buys a third region without a third query
    // (see breakpoints.ts): the regions are two cutovers in cascade order, so this pair has
    // to satisfy exactly the invariants the pair above does, and the middle region is
    // whatever the first correction leaves standing when this one does not apply.
    const declaredLg = /--breakpoint-lg:\s*([^;]+);/.exec(tokensCss)?.[1]?.trim();
    expect(declaredLg, "the contract should publish --breakpoint-lg").toBe("1024px");
    expect(MEDIUM_VIEWPORT).toBe(`(max-width: ${declaredLg})`);
    expect(ROOMY_VIEWPORT_QUERY).toBe(`not all and ${MEDIUM_VIEWPORT}`);
    expect(sheet).toContain(`@media ${ROOMY_VIEWPORT_QUERY}`);

    // And nobody re-spells it. The two components import the constant now; a third copy is
    // exactly how the first two came to disagree with nothing noticing.
    const offenders = Object.entries(sources)
      .filter(([file]) => !file.includes(".test.") && file !== "./breakpoints.ts")
      .filter(([, text]) => text.includes("max-width: 768px") || text.includes("max-width: 1024px"))
      .map(([file]) => file);
    expect(offenders, "the breakpoint belongs in ./breakpoints.ts and nowhere else").toEqual([]);
  });

  it("names every published token in a tracked family that the sheet does not read", () => {
    // The other direction of this file's join. The test above catches a `var()` naming a
    // token the contract never declared; this one catches a token the contract publishes
    // that nothing consumes — the `--color-fg-on-brand` shape, which was deleted for
    // being declared in five themes and read by none. A Studio editor built from the
    // manifest offers a control per published token, so an unread one is a knob that
    // does nothing.
    for (const [family, unread] of Object.entries(UNREAD_TOKENS)) {
      const published = [
        ...new Set(
          // `[a-z0-9-]`, not `[a-z-]`. The narrower class could not match a token name with a
          // DIGIT in it, which is every step of every scale the contract publishes — all nine
          // neutrals, the five chart colours, every `--space-N` and `--font-size-N`. So a family
          // containing them reported only its wordy members as published, and an unread numbered
          // token was invisible to a test whose entire job is to name unread tokens. Found when
          // the semantic colour layer was booked and the guard could see ten of its seventeen.
          [...tokensCss.matchAll(new RegExp(`(${family}[a-z0-9-]+)\\s*:`, "g"))].map(
            (match) => match[1]!,
          ),
        ),
      ];
      expect(published.length, `${family} publishes nothing — is the prefix right?`).toBeGreaterThan(
        unread.length,
      );
      expect(
        published.filter((token) => !sheet.includes(`var(${token})`)).sort(),
        `a published ${family} token gained or lost a reader — wire it, or record it with a reason`,
      ).toEqual(unread);
    }
  });

  it("tightens the shell gutter for a phone rather than remapping it to itself", () => {
    // --shell-gutter is published once and remapped once, on the shell root under
    // data-variant="mobile". Existence is not the property worth holding: a remap that
    // resolved back to the published value would leave every structural check green while
    // the phone silently kept the desktop measure, and the whole reason the token exists is
    // that the header, main, the footer and the page band all read it.
    //
    // Here rather than in styles.test.ts because the control is the PUBLISHED value, which
    // means reading tokens.css — this file's subject, and this file runs in node where
    // that read works.
    const published = /--shell-gutter:\s*([^;]+);/.exec(tokensCss);
    expect(published, "tokens.css must publish --shell-gutter").not.toBeNull();
    const remap = /\[data-terp="appshell"\]\[data-variant="mobile"\] \{([^}]*)\}/.exec(sheet);
    expect(remap, "the sheet must remap the gutter for a phone").not.toBeNull();
    const remapped = /--shell-gutter:\s*([^;]+);/.exec(remap![1]!);
    expect(remapped, "the remap must move --shell-gutter, not something else").not.toBeNull();
    // It must stay on the spacing scale rather than becoming a literal, which is one way a
    // shared measure rots.
    expect(remapped![1]!.trim(), "the phone gutter must name a spacing token").toMatch(
      /^var\(--space-\d+\)$/,
    );
    // RESOLVED, not spelled. Comparing the two strings was the first version of this and it
    // could not fail the way that matters: `var(--space-4)` and `1rem` are different text and
    // the same length, so publishing the gutter at the phone's own value passed while the
    // remap became a no-op. Both sides resolve through tokens.css before they are compared.
    const resolve = (value: string): string => {
      const reference = /^var\((--[a-z0-9-]+)\)$/.exec(value.trim());
      if (reference === null) return value.trim();
      const declared = new RegExp(`${reference[1]!}:\\s*([^;]+);`).exec(tokensCss);
      expect(declared, `${reference[1]!} must be declared in tokens.css`).not.toBeNull();
      return declared![1]!.trim();
    };
    expect(
      resolve(remapped![1]!),
      "a remap that resolves to the published gutter is dead weight, and the phone silently "
        + "keeps the desktop measure",
    ).not.toBe(resolve(published![1]!));
  });

  it("holds the bare type literals at their recorded count", () => {
    // The debt the type scale's arrival did not clear, as a ratchet. See BARE_TYPE_LITERALS:
    // most of these map onto no step in the published scale, so converting them changes
    // rendered line heights and belongs in a typography pass. What this stops is the count
    // growing in the meantime.
    for (const [property, expected] of Object.entries(BARE_TYPE_LITERALS)) {
      const counts: Record<string, number> = {};
      for (const match of sheet.matchAll(new RegExp(`\\b${property}:\\s*([^;]+);`, "g"))) {
        const value = match[1]!.trim();
        if (value.includes("var(")) continue;
        counts[value] = (counts[value] ?? 0) + 1;
      }
      expect(
        counts,
        `${property}: use the published scale, or record the new literal here`,
      ).toEqual(expected);
    }
  });
});

/**
 * Bare `z-index` values the sheet is allowed to write, and why each one is not the app-wide
 * order. This is a whitelist rather than a count, because unlike the type scale there is no
 * migration debt here: a full `--z-index-*` family is published and read by seven rules, so
 * any NEW bare value is a component opting out of the order rather than waiting for a pass.
 *
 * It exists because the absence of it cost a real defect. Tooltip wrote `z-index: 1` with a
 * comment arguing it was "a local lift within a stacking context rather than a place in the
 * app-wide order" — sound about its anchor and wrong about the page, since
 * `[data-terp="tooltip-anchor"]` is only `position: relative` and so establishes no stacking
 * context. The 1 competed in the root context against a sticky header at 30 and an open
 * popover at 60, and lost: a tooltip that rendered below content "sometimes, not always".
 * Nothing caught it, because a published scale with no guard against skipping it is a
 * convention, not a contract.
 */
const LOCAL_STACKING_LIFTS: Record<string, string> = {
  'dataview-column-resizer': "a lift inside the cell's own stacking context, above the cell's content and nothing else",
};

describe("stacking order", () => {
  it("every z-index reads the published scale, or is a recorded local lift", () => {
    const bare = [...sheet.matchAll(/([^{}]+)\{([^}]*)\}/g)].flatMap(([, selector, body]) => {
      const match = /\bz-index:\s*([^;]+);/.exec(body ?? "");
      if (match === null || match[1]!.includes("var(")) {
        return [];
      }
      const marker = /data-terp="([^"]+)"/.exec(selector ?? "");
      return [{ marker: marker?.[1] ?? (selector ?? "").trim(), value: match[1]!.trim() }];
    });

    const unrecorded = bare.filter(({ marker }) => !(marker in LOCAL_STACKING_LIFTS));
    expect(
      unrecorded,
      "a bare z-index is a component opting out of the app-wide --z-index-* order. Read the " +
        "token published for its level, or record it in LOCAL_STACKING_LIFTS with the reason " +
        "its stacking context is genuinely local — and be sure it IS local: an anchor that is " +
        "only position: relative establishes no stacking context, which is how the tooltip's " +
        "own lift ended up competing with the page and losing.",
    ).toEqual([]);
  });
});
