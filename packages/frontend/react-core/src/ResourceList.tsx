import type { Action, TerpPermissionName } from "@terpjs/contract";
import type { FormEvent, ReactNode } from "react";

import { openRecordLink } from "./dataview/recordLink";
import { useAppearance } from "./appearance";
import { useCreateDraft } from "./useCreateDraft";
import { Authorized } from "./Authorized";
import { useErrorMessage } from "./errorMessages";
import { Form } from "./Form";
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
  /** The visible name, for a decorative monogram when the app asks for one. */
  itemLabel?: (item: T) => UiText;
  /** A leading internal Link names and opens the record, including from the blank space of its row. */
  recordLinks?: boolean;
  /** Placeholder for the single-field create input; omit to hide creating. */
  createPlaceholder?: UiText;
  /**
   * A custom (e.g. multi-field) create form, for creates that need more than one field. Supply a
   * component built from `Field` + the input primitives; ResourceList still applies the write-gate
   * around it. Use {@link useCreateDraft} inside the form to keep edits made during a save
   * and accept one submission at a time. Overrides `createPlaceholder`.
   */
  renderCreate?: () => ReactNode;
  /** Optional per-row actions (e.g. a delete button); rendered only for writers. */
  renderActions?: (item: T) => ReactNode;
  /**
   * The module these rows belong to, so a role somebody has in that module counts. This prop,
   * `action` and `permission` mean what they mean on {@link Authorized}, and together they decide
   * who gets the create form and the row actions.
   */
  module?: string;
  /** What the module's `Policy` asks for a write (default: `"write"`). */
  action?: Action;
  /** Also require this named permission grant. */
  permission?: TerpPermissionName;
  /** Message shown when there are no rows (default: the `emptyList` string). */
  emptyMessage?: UiText;
}

/**
 * The standard list screen every CRUD module needs, centralized: a titled section, a write-gated
 * single-field create form, loading / error / empty states, and a token-styled list. A module
 * composes it with its typed data hook and a row renderer, so every module lists and creates the
 * same way — and the {@link Authorized} write-gate (create form + row actions) is applied for you,
 * not re-implemented per module.
 * When a change was saved and the list could not be read after it, it says so and offers to read
 * the list again, so nobody saves the same thing twice.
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
  itemLabel,
  recordLinks,
  createPlaceholder,
  renderCreate,
  renderActions,
  module,
  action = "write",
  permission,
  emptyMessage,
}: ResourceListProps<T>) {
  const { composition, listMarker = "auto" } = useAppearance();
  const marker = listMarker !== "auto" ? listMarker : composition === "index" ? "number"
    : composition === "gallery" || composition === "dashboard" || composition === "monitor" ? "initials" : "plain";
  const gate = { module, action, permission };
  const strings = useStrings();
  const resolve = useUiText();
  const messageForCode = useErrorMessage();
  const { draft, setDraft, submitting, submit } = useCreateDraft("");

  async function onCreate(event: FormEvent) {
    event.preventDefault();
    if (!draft.trim()) return;
    try {
      await submit((value) => resource.create(value));
    } catch {
      // The resource exposes the error below and the form keeps the draft for retry.
    }
  }

  return (
    <section data-terp="resource-list" data-marker={marker === "plain" ? undefined : marker} data-composition={composition === "standard" ? undefined : composition}>
      {title !== undefined && <h1>{resolve(title)}</h1>}
      {renderCreate !== undefined ? (
        <Authorized {...gate}>{renderCreate()}</Authorized>
      ) : createPlaceholder !== undefined ? (
        <Authorized {...gate}>
          <Form onSubmit={onCreate} data-terp="resource-list-create">
            <Input
              placeholder={resolve(createPlaceholder ?? "")}
              value={draft}
              onChange={(event) => setDraft(event.target.value)}
            />
            <Button type="submit" loading={submitting}>
              {strings.add}
            </Button>
          </Form>
        </Authorized>
      ) : null}
      {resource.afterWrite === "refreshing" && (
        <p role="status" data-terp="resource-list-saved">{strings.saved}</p>
      )}
      {resource.error !== null && (
        <p role="alert" data-terp="resource-list-error">
          {resource.afterWrite === "refresh_failed"
            ? [strings.savedNotRefreshed, messageForCode(resource.cause)].filter(Boolean).join(" ")
            : messageForCode(resource.cause) ?? resource.error}
        </p>
      )}
      {resource.afterWrite === "refresh_failed" && (
        <div>
          <Button variant="secondary" onClick={() => void resource.reload()}>
            {strings.refreshList}
          </Button>
        </div>
      )}
      {resource.items.length === 0 ? (
        <p data-terp="resource-list-empty">
          {resource.loading ? strings.loading : resolve(emptyMessage ?? strings.emptyList)}
        </p>
      ) : (
        <ul data-terp="resource-list-items">
          {resource.items.map((item, index) => (
            <li key={item.id} data-terp="resource-list-row" onClick={recordLinks ? openRecordLink : undefined}>
              {marker === "number" && (
                <span aria-hidden="true" data-part="row-number">{String(index + 1).padStart(2, "0")}</span>
              )}
              {marker === "initials" && itemLabel && <Monogram name={resolve(itemLabel(item))} />}
              <div data-record-title={recordLinks || undefined}>{renderItem(item)}</div>
              {renderActions && <Authorized {...gate}>{renderActions(item)}</Authorized>}
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

function Monogram({ name }: { name: string }) {
  const words = name.trim().split(/\s+/u);
  const initials = (words.length < 2 ? words : [words[0], words[words.length - 1]])
    .map(word => Array.from(word)[0]?.toUpperCase()).join("");
  return initials ? <span data-part="monogram" aria-hidden="true">{initials}</span> : null;
}
