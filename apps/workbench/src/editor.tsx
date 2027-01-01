import "@terpjs/contract/tokens.css";

import { createRoot } from "react-dom/client";
import { ThemeProvider, THEME_STORAGE_KEY } from "@terpjs/react-core";
import { ReferenceReview } from "./ReferenceReview";
import { BASE_THEME, THEMES } from "./themes";

// The portable editor contains only the review screens. A bare tab opens
// the gallery. Screen links, including the gallery previews, open directly.
const startInGallery = !location.search;
if (startInGallery) history.replaceState(null, "", "?review=form-page&look=harbor");
const params = new URLSearchParams(location.search);
const theme = THEMES.find(value => value === params.get("theme")) ?? BASE_THEME;
try {
  // As in the workbench, each frame follows its URL.
  window.localStorage.removeItem(THEME_STORAGE_KEY);
} catch { /* The gallery can also be viewed without browser storage. */ }
createRoot(document.getElementById("root")!).render(
  <ThemeProvider defaultTheme={theme}>
    <ReferenceReview id={params.get("review") ?? "overview-page"} startInGallery={startInGallery} />
  </ThemeProvider>,
);
