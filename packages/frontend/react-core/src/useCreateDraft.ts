import { useRef, useState } from "react";

/** Manage an editable create form. Replace the draft on each edit (including object
 * drafts). submit saves one snapshot at a time, clears an untouched draft on success,
 * and rejects with the original error so the caller can display it or retry.
 *
 * @example
 * const { draft, setDraft, submitting, submit } = useCreateDraft({ name: "", note: "" });
 * // In the input change handler:
 * setDraft({ ...draft, note: nextNote });
 * // In the submit handler, after validation:
 * await submit((value) => resource.create(value));
 * // Pass submitting to the submit button's loading prop.
 */
export function useCreateDraft<T>(initialDraft: T) {
  const [draft, setValue] = useState(() => initialDraft);
  const [submitting, setSubmitting] = useState(false);
  const inFlight = useRef(false);
  const latest = useRef({ value: initialDraft });

  function setDraft(value: T) {
    latest.current = { value };
    setValue(() => value);
  }

  async function submit(save: (value: T) => Promise<void>): Promise<void> {
    if (inFlight.current) return;
    inFlight.current = true;
    setSubmitting(true);
    const submitted = latest.current;
    try {
      await save(submitted.value);
      if (latest.current === submitted) setDraft(initialDraft);
    } finally {
      inFlight.current = false;
      setSubmitting(false);
    }
  }

  return { draft, setDraft, submitting, submit };
}
