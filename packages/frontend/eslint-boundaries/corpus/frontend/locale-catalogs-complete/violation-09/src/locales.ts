import { LOCALE_EN, LOCALE_NL, defineAppLocales } from "@terpjs/react-core";
import i18n from "../i18n.json";

// dataViewRefresh is no framework string of the installed react-core: a key a release
// removed or renamed, or a misspelt one, makes defineAppLocales refuse the locale.
export const locales = defineAppLocales(i18n, { en: LOCALE_EN, nl: LOCALE_NL });
