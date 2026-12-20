import { LOCALE_NL, type LocaleCatalog } from "@terpjs/react-core";

// A locale catalog holds translations, not copy. This one is typed LocaleCatalog and built
// on LOCALE_NL, so the rule reads it as a catalog. Its label is not reported, and neither are
// the framework strings named like a component's text property (clearSelection, loading,
// moreActions, errorTitle, description). The same names in a DataView strings override are
// still copy.
export const LOCALE_NL_BE: LocaleCatalog = {
  ...LOCALE_NL,
  label: "Nederlands (België)",
  strings: {
    ...LOCALE_NL.strings,
    clearSelection: "Selectie wissen",
    loading: "Bezig met laden",
    moreActions: "Meer acties",
    errorTitle: "Er liep iets mis",
    description: "Omschrijving",
  },
};
