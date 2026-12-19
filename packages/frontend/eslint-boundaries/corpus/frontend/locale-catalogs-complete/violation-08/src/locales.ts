import { LOCALE_EN, LOCALE_NL, defineAppLocales } from "@terpjs/react-core";
import i18n from "../i18n.json";

// dataViewResultsRange counts something, so it takes a form per plural category, as in
// { "one": "…", "other": "…" }; one string, as written before it counted, is refused.
export const locales = defineAppLocales(i18n, { en: LOCALE_EN, nl: LOCALE_NL });
