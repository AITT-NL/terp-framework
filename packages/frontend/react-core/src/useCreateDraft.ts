import { useRef, useState } from "react";

type Fields = Record<string, unknown>;
const isFields = (value: unknown): value is Fields =>
  typeof value === "object" && value !== null && Object.getPrototypeOf(value) === Object.prototype;

/** Whether two drafts say the same: one value, or an object whose fields have the same values. */
function isSame(one: unknown, other: unknown): boolean {
  if (Object.is(one, other)) return true;
  if (!isFields(one) || !isFields(other)) return false;
  return Object.keys({ ...one, ...other }).every((name) => Object.is(one[name], other[name]));
}

/** Manage an editable create form. Replace the draft on each edit (including object
 * drafts). submit saves one snapshot at a time, clears an untouched draft on success,
 * and rejects with the original error so the caller can display it or retry.
 * unsaved says whether the draft differs from the one the form started with, for a
 * FormPage, which then asks before the person leaves it.
 *
 * @example
 * const { draft, setDraft, unsaved, submitting, submit } = useCreateDraft({ name: "", note: "" });
 * // In the input change handler:
 * setDraft({ ...draft, note: nextNote });
 * // In the submit handler, after validation:
 * await submit((value) => resource.create(value));
 * // Pass submitting to the submit button's loading prop.
 * // On a page of its own: <FormPage unsaved={unsaved} saving={submitting} ...>
 */
export function useCreateDraft<T>(initialDraft: T) {
  const [draft, setValue] = useState(() => initialDraft);
  // The one this form started with. An app may write another one, or the same one anew, on each render.
  const [start, setStart] = useState(() => initialDraft);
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
      if (latest.current === submitted) {
        setDraft(initialDraft);
        setStart(() => initialDraft);
      }
    } finally {
      inFlight.current = false;
      setSubmitting(false);
    }
  }

  return { draft, setDraft, unsaved: !isSame(draft, start), submitting, submit };
}
