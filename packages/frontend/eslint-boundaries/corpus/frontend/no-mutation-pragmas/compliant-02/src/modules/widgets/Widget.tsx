export const note = "// Stryker disable all";

export function capped(value: number, ceiling: number): number {
  // Stryker restore all
  return Math.min(value, ceiling);
}
