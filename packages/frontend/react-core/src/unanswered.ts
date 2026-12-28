/**
 * The failures in which the app's own server said nothing, or did not finish: no connection, or a page
 * of something in between, such as a proxy while the server restarts. Their message is the browser's or
 * our own English, so `useErrorMessage` words them. The error itself stays what it is for whoever
 * catches it.
 */
const unanswered = new WeakSet<object>();

/** Remember that *error* came without an answer of the app, and give it back. */
export function markUnanswered(error: unknown): unknown {
  // A page that called its own request off says nothing about the server.
  if (typeof error === "object" && error !== null && (error as Error).name !== "AbortError") {
    unanswered.add(error);
  }
  return error;
}

export function isUnanswered(error: object): boolean {
  return unanswered.has(error);
}
