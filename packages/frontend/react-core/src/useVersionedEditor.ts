import { useLayoutEffect, useMemo, useSyncExternalStore } from "react";

import { ApiError } from "./unwrap";

type RecordVersion = { id: string | number; version: number };
type Issue = "conflict" | "interrupted" | null;

interface State<R, D> {
  base: R;
  latest: R;
  draft: D;
  dirty: boolean;
  saving: boolean;
  issue: Issue;
  error: unknown;
}

function editor<R extends RecordVersion, D>(record: R, project: (row: R) => D) {
  function clean(row: R): State<R, D> {
    return { base: row, latest: row, draft: project(row), dirty: false,
      saving: false, issue: null, error: null };
  }

  let state = clean(record);
  let active = false;
  let revision = 0;
  const listeners = new Set<() => void>();

  function update(patch: Partial<State<R, D>>) {
    state = { ...state, ...patch };
    listeners.forEach((notify) => notify());
  }

  function valid(row: R, minimum: number) {
    return row.id === record.id && Number.isSafeInteger(row.version) && row.version >= minimum;
  }

  return {
    snapshot: () => state,
    subscribe(notify: () => void) {
      listeners.add(notify);
      return () => listeners.delete(notify);
    },
    mount() {
      active = true;
      return () => { active = false; };
    },
    refresh(row: R) {
      if (!valid(row, state.latest.version + 1)) return;
      if (!state.dirty && !state.saving && !state.issue) update(clean(row));
      else update({ latest: row, issue: state.saving ? null : state.issue ?? "conflict" });
    },
    setDraft(draft: D) {
      if (!active) return;
      revision++;
      const dirty = state.saving || state.issue !== null || !Object.is(draft, project(state.base));
      update({ draft, dirty, error: null });
    },
    resolve(fresh: R, decision: "discard" | "keep") {
      if (!active || state.saving || !valid(fresh, state.latest.version)) return false;
      const next = clean(fresh);
      if (decision === "keep") {
        next.draft = state.draft;
        next.dirty = true;
      }
      update(next);
      return true;
    },
    async save(write: (draft: D, version: number, id: R["id"]) => Promise<R>) {
      if (!active || state.saving || !state.dirty || state.issue) return false;
      const { base, draft } = state;
      const submitted = revision;
      update({ saving: true, error: null });
      try {
        const saved = await write(draft, base.version, base.id);
        if (!active) return false;
        if (!valid(saved, base.version + 1)) throw new Error("Unconfirmed record version");
        const latest = state.latest.version > saved.version ? state.latest : saved;
        if (revision === submitted) update(clean(latest));
        else update({ base: saved, latest, saving: false, issue: latest === saved ? null : "conflict" });
        return true;
      } catch (error) {
        if (!active) return false;
        const refused = error instanceof ApiError && error.status >= 400 && error.status < 500
          && error.status !== 408;
        // Only a newer version makes a draft stale. A business rule or a duplicate name also
        // answers 409, under its own code, and refuses the same draft on a fresh copy too.
        const stale = refused && (error.status === 412 || state.latest.version > base.version
          || (error.status === 409 && (error.code ?? "stale_data") === "stale_data"));
        update({ saving: false, error, issue: !refused ? "interrupted" : stale ? "conflict" : null });
        return false;
      }
    },
  };
}

/**
 * Mount with a loaded record. Include the account and tenant in scope when a
 * component survives switching either. Project only editable fields and replace
 * drafts immutably. A draft stays dirty while a save runs and until an issue is
 * resolved. A save returns true on confirmation. After a conflict or an
 * interrupted response, fetch a fresh row and let the user explicitly resolve it.
 * Any other refusal leaves issue null: show the reason in error and let the user
 * change the draft and save again.
 */
export function useVersionedEditor<R extends RecordVersion, D>(
  record: R, project: (row: R) => D, scope?: string,
) {
  // Project is the initial draft recipe for this editing session. A new inline
  // function on each render must never reset a dirty draft.
  const store = useMemo(() => editor(record, project), [scope, record.id]);
  useLayoutEffect(store.mount, [store]);
  useLayoutEffect(() => store.refresh(record), [store, record]);
  const state = useSyncExternalStore(store.subscribe, store.snapshot, store.snapshot);
  function resolve(fresh: R, decision: "discard" | "keep") {
    // A user may have edited again while a reconciliation read was in flight.
    return state === store.snapshot() && store.resolve(fresh, decision);
  }
  return { ...state, setDraft: store.setDraft, save: store.save, resolve };
}
