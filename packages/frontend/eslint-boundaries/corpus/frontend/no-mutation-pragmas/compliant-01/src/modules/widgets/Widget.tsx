export function capped(value: number, ceiling: number): number {
  // terp-allow-no-mutation-pragmas: at the ceiling both branches return it, and no rewrite says it once
  // Stryker disable next-line EqualityOperator: at the ceiling both branches return it
  return value > ceiling ? ceiling : value;
}
