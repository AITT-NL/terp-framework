import { useCallback, useEffect, useRef, useState } from "react";
import type { ReactNode } from "react";

import { useErrorMessage } from "../errorMessages";
import { Stack } from "../layout";
import { useToast } from "../toast";
import { Alert } from "../ui/Alert";
import { useStrings } from "../uiText";
import { ApiError } from "../unwrap";

/** Why a request failed: what the server says of *field*, else the wording of its code, else its own. */
export function useReason(): (error: unknown, field?: string) => string {
  const strings = useStrings();
  const messageForCode = useErrorMessage();
  return (error, field) =>
    (field !== undefined && error instanceof ApiError ? error.fields[field] : undefined) ??
    messageForCode(error) ??
    (error instanceof Error ? error.message : strings.requestFailed);
}

/**
 * What the open dialog says went wrong, and how to set it. An answer that comes after the person
 * left the page has no dialog any more, so it is a toast: silence would read as "it was done".
 */
export function useProblem(): [string | undefined, (problem: string | undefined) => void] {
  const toast = useToast();
  const [problem, setProblem] = useState<string | undefined>(undefined);
  const left = useRef(false);
  useEffect(() => {
    left.current = false;
    return () => {
      left.current = true;
    };
  }, []);
  const say = useCallback(
    (next: string | undefined) => {
      if (left.current && next !== undefined) toast.warning(next);
      else setProblem(next);
    },
    [toast],
  );
  return [problem, say];
}

/** Whether somebody else changed or removed the record, so a question about it is about the old one. */
export function isOutdated(error: unknown): boolean {
  return error instanceof ApiError && (error.code === "stale_data" || error.code === "not_found");
}

/** What a dialog asks, and why the server refused it. A toast would be behind the dialog. */
export function Question({ children, problem }: { children: ReactNode; problem: string | undefined }) {
  return (
    <Stack gap={3}>
      {children}
      {problem !== undefined && <Alert tone="danger">{problem}</Alert>}
    </Stack>
  );
}
