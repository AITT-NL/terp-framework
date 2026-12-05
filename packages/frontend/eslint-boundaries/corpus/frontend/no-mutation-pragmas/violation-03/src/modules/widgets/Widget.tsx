// A marker excuses one line; a disable without `next-line` holds to the end of the file, so no
// marker excuses it.
// terp-allow-no-mutation-pragmas: every comparison below is equivalent at its boundary
// Stryker disable EqualityOperator: equivalent at the boundary
export function capped(value: number, ceiling: number): number {
  return value > ceiling ? ceiling : value;
}
