import { LOCALE_EN, LOCALE_NL, defineAppLocales } from "@terpjs/react-core";
import i18n from "../i18n.json";

// A regional locale is looked up by its own code, so Belgian Dutch is given LOCALE_NL, which
// translates every framework string. English needs none: it is the framework's own language.
export const locales = defineAppLocales(i18n, { en: LOCALE_EN, nl: LOCALE_NL, "nl-BE": LOCALE_NL });
