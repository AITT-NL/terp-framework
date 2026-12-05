/* Stryker disable all */
export function capped(value: number, ceiling: number): number {
  return value > ceiling ? ceiling : value;
}
