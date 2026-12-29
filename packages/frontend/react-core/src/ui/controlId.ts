/**
 * Chromium checks the control itself for a nonempty id or name, even inside a label.
 * Supply only an id as a fallback. Adding a name would change native form submission.
 */
export function controlId(
  { id, name }: { id?: string; name?: string },
  fallback: string,
): string | undefined {
  return id || name ? id : fallback;
}
