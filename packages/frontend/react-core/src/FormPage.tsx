import type { BreadcrumbItem } from "./Breadcrumbs";
import { LayoutSlotContext } from "./layoutContract";
import { Page } from "./Page";
import type { PageProps } from "./Page";
import { UnsavedQuestion } from "./UnsavedQuestion";

export interface FormPageProps extends Omit<PageProps, "breadcrumbs"> {
  /**
   * The layers this form sits under, outermost first — the list it was reached from, and
   * anything above that.
   *
   * Required, and for the reason `DetailPage`'s is: a create or edit screen is always reached
   * from somewhere, and a form with no way back is a dead end with unsaved work in it.
   */
  parents: readonly (BreadcrumbItem & { to: string })[];
  /**
   * Whether the form holds something that is not saved. Give it, and the page asks before the
   * person leaves it: a menu entry, a crumb, Cancel, Back, or closing the tab. A change of only the
   * search part of the address is not leaving.
   *
   * `useCreateDraft` and `useVersionedEditor` know the answer: `unsaved={unsaved}` and
   * `unsaved={editor.dirty}`. Needs the app's router; leave it out and nothing is asked.
   */
  unsaved?: boolean;
  /**
   * Whether a save is running (`submitting`, `editor.saving`). The page does not ask then, so the
   * app can move on after a good save. Give it with `unsaved`, and end it after the page has moved
   * on or in the same step, also when an effect on that step moves on: without it the question also
   * comes after a good save.
   */
  saving?: boolean;
}

/**
 * The form archetype: one create-or-edit screen, reached from the collection it writes into.
 *
 * It is a `Page` with two things fixed. The frame is `measure="narrow"` by default — header
 * included — because a form is a single column of controls and a Save button a screen-width
 * from its last field is worse than one sitting over it. And the body slot admits the shape a
 * form actually has rather than the shape a record screen has.
 *
 * **The body is a container, so `Field` is deliberately not admitted directly.** The slot takes
 * the form container, plus `Grid` for a two-column arrangement inside a wide form, `Card` for a
 * grouped section, `Divider` and `Text` between them, and the framework states.
 *
 * What that refusal does and does not buy is worth stating exactly, because the obvious claim is
 * too strong. It keeps fields out of the top level, so a form body is always a container — which
 * is the shape the archetype is for. It does **not** guarantee the form can be submitted: both
 * halves of the contract match on `data-terp` markers, and `Stack` renders the same marker
 * whether or not it was given `as="form"`. So `<Stack><Field/></Stack>` passes and is still
 * unsubmittable by Enter. Closing that would mean a second marker for the form case, which is
 * six more names describing the same DOM — the `Section` trade 4b already declined.
 *
 * Around the body it renders no element of its own — the slot context and `Page`, nothing between them, because
 * a wrapper around the body would become the sole entry in `article.children` and fail every
 * governed page closed (ADR 0079).
 */
export function FormPage({ parents, measure = "narrow", unsaved, saving = false, ...page }: FormPageProps) {
  return (
    <LayoutSlotContext.Provider value="FormPage">
      {/* Spread FIRST, then the archetype's own props — `HubPage`'s order, not
          `DetailPage`'s. `Omit<PageProps, "breadcrumbs">` removes the key from the type but not
          from a runtime object, and a JSX spread gets no excess-property check: a wrapper
          forwarding `{...props}` with a present-but-undefined `breadcrumbs` would otherwise
          overwrite `parents` and silently drop the trail this archetype requires.
          (`DetailPage` and `OverviewPage` still spread last. Same latent shape, pre-existing,
          and left for a change that can re-record their baselines rather than this one.) */}
      <Page {...page} breadcrumbs={parents} measure={measure} />
      {/* Beside the page and not in its body, where the slot check would refuse it. */}
      {unsaved !== undefined && <UnsavedQuestion unsaved={unsaved} saving={saving} />}
    </LayoutSlotContext.Provider>
  );
}
