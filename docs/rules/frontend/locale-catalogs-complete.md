# `frontend/locale-catalogs-complete`

**Every declared target locale translates every authored message**

> Generated from the catalog by `tools/generate_rule_docs.py` — do not
> edit by hand; the parity test holds this page to
> `packages/frontend/eslint-boundaries/catalog/frontend/locale-catalogs-complete.json`.

## Why this rule exists

Every stable user-interface message identifier must have a non-empty translation in every declared target locale. A missing or malformed catalog, empty entries, and undocumented source-language copies fail the gate instead of silently rendering source-language text after a user switches locale. A descriptor is written where it is used, with its identifier and source message as literals: a function that builds one from its own parameters is refused, because every call through it carries its copy in the call's arguments, where the inventory never looks, so a missing translation would pass. A record built from data (from a member of the record, a destructured object, or a key into data) is not a descriptor factory and is not refused. A declared locale that is not English must also translate every framework string the installed framework release reads, and carry none that release does not read, each in the shape of its kind: a string that counts something takes one form per plural category. The app's locale definition is held to the list of framework strings the installed release publishes, so a release that adds a framework string fails this gate, naming the strings, instead of refusing the locale when the app starts.

## How Terp realises this

Declare sourceLocale and locale message maps in frontend/i18n.json; the boundary rule and defineAppLocales validate that declaration, while LocaleProvider refuses missing target entries at render time. Write { id: "...", message: "..." } or Trans where the text is used; a positional helper such as (id, message) => ({ id, message }) is reported. Framework strings are checked at the app's defineAppLocales call on frontend/i18n.json, against the strings.manifest.json of the @terpjs/react-core the app installs. For a language other than English and Dutch, translate every framework string under locales.<code>.strings in frontend/i18n.json, or pass a catalog for the code to defineAppLocales; give a regional Dutch locale such as nl-BE LOCALE_NL.

## If you really need an exception

Add a justified marker on (or immediately above) the line, and record it
in your app's escape-hatch budget:

```
// terp-allow-locale-catalogs-complete: <reason>
```

An unjustified marker is itself a violation, and marker counts must
exactly match the checked-in budget (which can only shrink).

## What the check is not required to catch

A check precise enough to have no false positives has limits. This
rule's limits are recorded as data (its corpus's `RESIDUALS.json`), so
where detection ends is a statement rather than a guess:

- a framework catalog defineAppLocales is given from another TypeScript module, through a spread of catalogs, or as a value built at run time is not read, and neither is a const that its file exports or reads more than once, so the framework strings of that locale are not checked for completeness: the rule reads frontend/i18n.json, LOCALE_NL, a JSON file the calling file imports, and an object literal written in that file; defineAppLocales still refuses an incomplete catalog when the app starts
- a defineAppLocales call whose declaration is not frontend/i18n.json imported by a relative path (an alias such as @/i18n.json, or a declaration built in code) is not checked for framework strings: the rule holds the call the app starts with, the one on its i18n.json
- locales given to LocaleProvider or renderTerpApp without defineAppLocales are not checked for framework strings: there is no call to hold, and LocaleProvider still refuses an incomplete catalog when the app starts

**These are not exemptions.** The rule governs those forms exactly as it
governs any other — a checker is simply not required to find them, so
review is the control there. The list only shrinks: closing one means
adding the corpus case that contracts it.

## Enforcement

- Checked while the app runs? Yes — the framework also enforces this while the app runs (fail closed).
- `build-time`: `@terpjs/eslint-boundaries` — `terp/locale-catalogs-complete`
- `runtime`: `@terpjs/react-core` — `LocaleProvider`
