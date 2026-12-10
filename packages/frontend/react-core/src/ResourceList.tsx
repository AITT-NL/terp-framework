import { useRef, useState } from "react";
import type { FormEvent, ReactNode } from "react";

import { Authorized } from "./Authorized";
import { useErrorMessage } from "./errorMessages";
import { useStrings, useUiText } from "./uiText";
import type { UiText } from "./uiText";
import { Button } from "./ui/Button";
import { Input } from "./ui/Input";
import type { Resource } from "./useResource";

export interface ResourceListProps<T extends { id: string }> {
  /** Section heading; omit when composed under a `Page` (whose title is the `h1`). */
  title?: UiText;
  /** The module's data hook result (items / loading / error / create — see {@link useResource}). */
  resource: Resource<T, string>;
  /** Render the content of one row. */
  renderItem: (item: T) => ReactNode;
  /** Placeholder for the single-field create input; omit to hide creating. */
  createPlaceholder?: UiText;
  /**
   * A custom (e.g. multi-field) create form, for creates that need more than one field. Supply a
   * component built from `Field` + the input primitives; ResourceList still applies the write-gate
   * around it. Overrides `createPlaceholder`.
   */
  renderCreate?: () => ReactNode;
  /** Optional per-row actions (e.g. a delete button); rendered only for writers. */
  renderActions?: (item: T) => ReactNode;
  /** Message shown when there are no rows (default: the `emptyList` string). */
  emptyMessage?: UiText;
}

/**
 * The standard list screen every CRUD module needs, centralized: a titled section, a write-gated
 * single-field create form, loading / error / empty states, and a token-styled list. A module
 * composes it with its typed data hook and a row renderer, so every module lists and creates the
 * same way — and the {@link Authorized} write-gate (create form + row actions) is applied for you,
 * not re-implemented per module.
 * The built-in create form accepts one submission at a time and preserves edits made while
 * saving. A custom form supplied through `renderCreate` owns its own submission state.
 *
 * It is a composable component, not a hidden CRUD DSL: a screen that needs more just renders its own
 * React and ignores this.
 *
 * It renders no inline styles: the section, the create row, both messages, the list and the
 * rows take their geometry and ink from the injected react-core sheet, matched on the
 * `data-terp` markers stamped below (ADR 0094).
 */
export function ResourceList<T extends { id: string }>({
  title,
  resource,
  renderItem,
  createPlaceholder,
  renderCreate,
  renderActions,
  emptyMessage,
}: ResourceListProps<T>) {
  const strings = useStrings();
  const resolve = useUiText();
  const messageForCode = useErrorMessage();
  const [draft, setDraft] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const createInFlight = useRef(false);
  const draftRevision = useRef(0);

  async function onCreate(event: FormEvent) {
    event.preventDefault();
    if (createInFlight.current || !draft.trim()) {
      return;
    }
    // Guard the handler synchronously: another submit can arrive before React renders
    // the busy button. Server-side idempotency still owns deduplication across requests.
    createInFlight.current = true;
    setSubmitting(true);
    const submittedRevision = draftRevision.current;
    try {
      await resource.create(draft);
      // The input stays editable while saving. A later draft belongs to the user even
      // when they have edited it back to the same text as the submitted one.
      if (draftRevision.current === submittedRevision) setDraft("");
    } catch {
      // The failure is already surfaced via resource.error (rendered below); keep the draft to retry.
    } finally {
      createInFlight.current = false;
      setSubmitting(false);
    }
  }

  return (
    <section data-terp="resource-list">
      {title !== undefined && <h1>{resolve(title)}</h1>}
      {renderCreate !== undefined ? (
        <Authorized action="write">{renderCreate()}</Authorized>
      ) : createPlaceholder !== undefined ? (
        <Authorized action="write">
          <form onSubmit={onCreate} data-terp="resource-list-create">
            <Input
              placeholder={resolve(createPlaceholder ?? "")}
              value={draft}
              onChange={(event) => {
                draftRevision.current += 1;
                setDraft(event.target.value);
              }}
            />
            <Button type="submit" loading={submitting}>
              {strings.add}
            </Button>
          </form>
        </Authorized>
      ) : null}
      {resource.error !== null && (
        <p role="alert" data-terp="resource-list-error">
          {messageForCode(resource.cause) ?? resource.error}
        </p>
      )}
      {resource.items.length === 0 ? (
        <p data-terp="resource-list-empty">
          {resource.loading ? strings.loading : resolve(emptyMessage ?? strings.emptyList)}
        </p>
      ) : (
        <ul data-terp="resource-list-items">
          {resource.items.map((item) => (
            <li key={item.id} data-terp="resource-list-row">
              <div>{renderItem(item)}</div>
              {renderActions && <Authorized action="write">{renderActions(item)}</Authorized>}
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
