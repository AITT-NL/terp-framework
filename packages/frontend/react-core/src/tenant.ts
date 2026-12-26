/**
 * Which tenant this tab works in (ADR 0284).
 *
 * A tab keeps its own choice, so two tabs can work in two tenants. A new tab starts where the last
 * choice was. Only the id is kept, and it gives nothing: the server looks up on each request whether
 * the caller belongs to it, and one that is not theirs is forgotten.
 */
const STORAGE_KEY = "terp.tenant";
/** Kept in place of an id by a tab that has to ask. */
const ASK = "";

/** The two stores, this tab's own first. A browser may refuse either of them. */
function stores(): Storage[] {
  if (typeof window === "undefined") return [];
  return (["sessionStorage", "localStorage"] as const).flatMap((name) => {
    try {
      return [window[name]];
    } catch {
      return [];
    }
  });
}

/** The tenant this tab chose, else the last one that was chosen in this browser. */
export function rememberedTenant(): string | null {
  for (const store of stores()) {
    try {
      const kept = store.getItem(STORAGE_KEY);
      if (kept !== null) return kept || null;
    } catch {
      // Then this tab simply asks again.
    }
  }
  return null;
}

/** Keep *id* as the choice of this tab, and as the last one. Answers whether this tab still has it later. */
export function rememberTenant(id: string): boolean {
  each((store) => store.setItem(STORAGE_KEY, id));
  return rememberedTenant() === id;
}

/** Keep *id*, in which this tab works without a choice of its own: another tab cannot move it then. */
export function stayInTenant(id: string): void {
  each((store, own) => {
    if (own || store.getItem(STORAGE_KEY) === null) store.setItem(STORAGE_KEY, id);
  });
}

/**
 * Forget *id*, which is not the caller's any more, or with `null` whatever was kept. A tab that worked
 * in it asks where to go on: what was chosen last in another tab is no answer to that.
 */
export function forgetTenant(id: string | null): void {
  each((store, own) => {
    const kept = store.getItem(STORAGE_KEY);
    if (id === null) store.removeItem(STORAGE_KEY);
    else if (own && (kept === null || kept === id)) store.setItem(STORAGE_KEY, ASK);
    else if (kept === id) store.removeItem(STORAGE_KEY);
  });
}

/** Do *what* with each store, this tab's own first. One that is full or refuses is left out. */
function each(what: (store: Storage, own: boolean) => void): void {
  stores().forEach((store, index) => {
    try {
      what(store, index === 0);
    } catch {
      // The choice holds until this page is loaded again.
    }
  });
}
