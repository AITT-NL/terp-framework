export function capped(value: number, ceiling: number): number {
  // Stryker disable next-line EqualityOperator: at the ceiling both branches return it
  return value > ceiling ? ceiling : value;
}
