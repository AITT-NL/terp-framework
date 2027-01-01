import { createContext, useContext } from "react";
import type { ReactNode } from "react";
import type { LookAppearance } from "@terpjs/contract/looks";

import type { IconDrawings } from "./symbols";

/** App-wide choices that require component markup or behaviour. Colours stay in the palette. */
export type AppAppearance = Partial<LookAppearance> & {
  /** App-owned vector drawings take precedence over the bundled symbol sets. */
  iconDrawings?: IconDrawings;
};

const AppearanceContext = createContext<AppAppearance>({});
export function useAppearance(): AppAppearance {
  return useContext(AppearanceContext);
}

/** Scope the same presentation settings used by renderTerpApp to a standalone shell. */
export function AppearanceProvider({ appearance, children }: {
  appearance?: AppAppearance;
  children: ReactNode;
}) {
  return <AppearanceContext.Provider value={appearance ?? {}}>{children}</AppearanceContext.Provider>;
}
