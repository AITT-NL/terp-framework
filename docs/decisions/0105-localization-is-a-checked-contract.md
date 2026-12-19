# 0105 — Localization is a checked contract

- **Status:** Accepted
- **Date:** 2026-08-27
- **Renumbered from 0102 on 2026-08-27:** two branches claimed the number
  concurrently. This one moved because the other (route operations) is dated a day
  earlier, is cited from roughly twenty places, and already has ADR 0103 and ADR 0104
  built on top of it, while nothing yet cited this one.
- **Relates:** ADR 0080 (the Terp Standard catalog and corpus), ADR 0081
  (certified enforcement), and ADR 0096 (typed seams cover the common case).

---

## Context

`UiText` already let a component accept `{ id, message }`, and `LocaleProvider` already
translated react-core's own chrome. Neither property proved that application copy used that
seam or that every target locale contained the id. A plain JSX string was invisible to the
catalog; a descriptor missing from Dutch silently rendered its source message. The language
picker therefore promised more than the app delivered, and an agent could finish a feature
with a green gate while one language remained incomplete.

A mature application built on this platform makes both omissions build failures: static
user-interface literals are inventoried and every shipped catalog must be complete. Terp
needs the same guarantees without coupling its framework contract to Lingui or to one
frontend stack.

## Decision

1. `frontend/i18n.json` declares `sourceLocale` and every locale's `messages`. The generated
   app merges this app-copy declaration with react-core's framework catalogs through
   `defineAppLocales`.
2. Static module copy uses `{ id, message }` where a component accepts `UiText`, and `Trans`
   for JSX bodies. Plain strings remain valid for dynamic business data, identifiers,
   commands and product names.
3. `frontend/no-untranslated-ui` rejects bare JSX copy, literal UI attributes and literal
   UI-bearing object properties across app-authored `src/**`, not only module folders. It also
   walks rendered conditional, logical, template, array and fragment expressions, so moving two
   literal branches behind an expression does not erase them from the inventory. Its source check
   is portable and belongs in the Standard.
4. `frontend/locale-catalogs-complete` checks every inline descriptor and `Trans` id against
   every non-source locale. Empty entries fail. A target equal to the source fails unless the
   id is explicitly listed in that locale's `allowIdentical`; that list records proper nouns
   and acronyms rather than becoming an implicit fallback.
5. `LocaleProvider` is the runtime half. The source locale uses the descriptor's message;
   a target locale without a non-empty entry, or with an undocumented verbatim source copy,
   throws an actionable error. Invalid source/default locale configuration is refused too.
   Dynamic ids and a bypassed build therefore cannot turn silent fallback back on.
6. Navigation labels are `UiText` in the stack-neutral contract and are resolved by the
   shell, so localization does not stop at page content.
7. App messages do not translate react-core chrome. Both `defineAppLocales` and the public
   `LocaleProvider` therefore refuse every declared non-English locale whose `TerpStrings`
   catalog is incomplete; supplied labels and framework strings are shape-checked too. A new
   language supplies both halves in the same bootstrap change instead of presenting translated
   pages in an English shell.

## Consequences

- A feature that adds copy must add every target translation in the same change.
- Generated project instructions tell coding agents the exact authoring forms and gate
  command; the starter itself demonstrates them and ships a complete English target.
- The Standard gains two corpus-backed frontend rules, and adapters can implement the same
  source contract without importing React or Lingui.
- Framework-only strings still use `TerpStrings`; application copy and framework chrome meet
  at one active resolver but remain separately owned.

## Amendment (2026-12-19): the lint holds framework strings too

Decision 7 left framework strings to the runtime. When the app starts, `defineAppLocales` and
`LocaleProvider` refuse a non-English locale whose `TerpStrings` catalog is incomplete. A release
that adds a framework string therefore stopped every app with a catalog of its own, in a
language react-core does not ship, at startup and after a green gate. That is the omission this
record set out to make a build failure.

- **react-core publishes its framework strings.** `@terpjs/react-core/strings.manifest.json`
  lists every `TerpStrings` key with its kind, `text` or `plural`, and the plural categories.
  Its test holds it equal to `DEFAULT_STRINGS`, as the layout manifest is held equal to its code.
- **`frontend/locale-catalogs-complete` holds the app's `defineAppLocales` call to it.** The
  rule reads the manifest from the app's own `node_modules`, so it checks the release the app
  runs, and it requires three things:
  - every declared non-English locale has every key;
  - no locale has a key the release does not read;
  - each value has its kind's shape.

  The rule reads four sources of strings: the app's `i18n.json`, `LOCALE_NL`, a JSON catalog
  the calling file imports, and an object literal in that file. A catalog it cannot read is
  left to the runtime, and the rule's residuals record those forms.
- **A react-core that resolves without the manifest fails closed.** The rule reports that the
  strings went unchecked. A react-core that does not resolve is the bundler's to refuse.
- **A plural string's shape is checked as the runtime checks it, by structure only.** Which
  plural categories a language uses comes from the browser's ICU data, which differs between
  browsers, so neither check judges it.

Decision 7's runtime refusal stands. It catches what the lint cannot read, and any build that
bypasses the gate.
