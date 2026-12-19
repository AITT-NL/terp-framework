import { LOCALE_EN, LOCALE_NL, defineAppLocales } from "@terpjs/react-core";
import i18n from "../i18n.json";

// German is declared, but its framework strings stop at one: no catalog is passed for "de",
// and i18n.json translates only clearSelection. defineAppLocales would refuse the locale when
// the app starts, so the lint reports it at this call.
export const locales = defineAppLocales(i18n, { en: LOCALE_EN, nl: LOCALE_NL });
