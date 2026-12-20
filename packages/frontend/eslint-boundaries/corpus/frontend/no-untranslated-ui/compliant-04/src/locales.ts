import { LOCALE_EN, LOCALE_NL, defineAppLocales } from "@terpjs/react-core";
import i18n from "../i18n.json";
import { LOCALE_NL_BE } from "./belgianDutch";

export const locales = defineAppLocales(i18n, { nl: LOCALE_NL, "nl-BE": LOCALE_NL_BE, en: LOCALE_EN });
