import { Alert, ApiError, Stack, useErrorMessage, useToast } from "@terpjs/react-core";
import type { ReactNode } from "react";
import { useEffect, useRef, useState } from "react";

/** Why something did not work, in the language of the app. *otherwise* is for a mistake in the page itself. */
export function useWhy(): (error: unknown, otherwise: string) => string {
  const messageForCode = useErrorMessage();
  // A code of your own app has no words here, so the server's sentence says why.
  return (error, otherwise) =>
    messageForCode(error) ?? (error instanceof ApiError ? error.message : otherwise);
}

/**
 * Why the server refused what a `ConfirmDialog` asked. The dialog stays open and says it (`Refused`),
 * because a message in the corner is behind the dialog and goes away by itself.
 */
export function useRefusal() {
  const toast = useToast();
  const whyOf = useWhy();
  const [why, setWhy] = useState<string | null>(null);
  const hasLeft = useRef(false);
  useEffect(() => {
    hasLeft.current = false;
    return () => {
      hasLeft.current = true;
    };
  }, []);

  /** Say why. `onOutdated` closes the question and reads the rows again: somebody else was first. */
  function refuse(error: unknown, otherwise: string, onOutdated: () => void) {
    const reason = whyOf(error, otherwise);
    const isOutdated =
      error instanceof ApiError && (error.code === "not_found" || error.code === "stale_data");
    // Without the dialog, a message in the corner is what is left.
    if (isOutdated || hasLeft.current) toast.warning(reason);
    else setWhy(reason);
    if (isOutdated) onOutdated();
  }

  return { why, refuse, forget: () => setWhy(null) };
}

/** What a dialog asks, with why it was refused under it. */
export function Refused({ why, children }: { why: string | null; children: ReactNode }) {
  return (
    <Stack gap={3}>
      {children}
      {why !== null && <Alert tone="danger">{why}</Alert>}
    </Stack>
  );
}
