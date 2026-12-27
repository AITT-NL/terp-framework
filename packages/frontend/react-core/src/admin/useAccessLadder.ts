import { useEffect, useState } from "react";

import { useHasPermission } from "../Authorized";
import { useAuth, useTerpClient } from "../TerpProvider";
import { unwrap } from "../unwrap";
import type { TerpStrings } from "../uiText";

import { buildModuleRows } from "./accessModel";
import type { ModuleRow } from "./accessModel";
import { useReason } from "./refusal";

/** One rung of the app's declared ladder, ready to render. */
export interface AdminRoleOption {
  rank: number;
  /** The name the app declared — `viewer`, `approver`, whatever it chose. */
  name: string;
  /** What to show a person: a framework translation where one exists, else the name. */
  label: string;
}

/**
 * The three rungs `terp-core` ships, by rank. Used only to *translate* a declared rung whose
 * name matches one of them — never to decide which rungs exist. That distinction is the whole
 * point of this file: `roles.ts` used to return these three ranks as literals, so an app with a
 * four-rung ladder got a three-rung admin UI while ADR 0022 promised the role model was the
 * app's. Now the ladder comes from `GET /api/v1/access/model` and this map only supplies copy.
 */
function packagedLabel(strings: TerpStrings, name: string): string | null {
  if (name === "viewer") return strings.roleViewer;
  if (name === "editor") return strings.roleEditor;
  if (name === "admin") return strings.roleAdmin;
  return null;
}

export interface AccessLadder {
  /** The declared rungs, rank-ascending. Empty until the first load resolves. */
  rungs: AdminRoleOption[];
  /**
   * Every module the app mounted, in ladder order, with what each rung adds.
   *
   * Carried by the same hook because it comes out of the same payload: the endpoint reports
   * the ladder and the modules together, and a second hook for the second half would fetch
   * `/model` twice to answer one question. The assignment panel filters this to the modules
   * that opted in; the access screen keeps the refusals too, so it can say why.
   */
  modules: ModuleRow[];
  /** True while the model is in flight. */
  loading: boolean;
  /** Why the model could not be read, or `null`. */
  error: string | null;
}

/**
 * The app's declared role ladder, read from the access model.
 *
 * The model is read by whoever holds `terp.access.read`. Without it the ladder is what `/me`
 * tells every caller, the app's roles up to their own, and `modules` is empty (ADR 0283): those
 * are the roles somebody who may only manage accounts can give. They are also there at once, so a
 * form can be used while the model is on its way, and when it does not come.
 *
 * A rung the framework has no translation for renders under its declared name rather than as
 * `rank 25`, which is what the old rank-only fallback produced. The name is the app author's
 * own word for it, so it is a better answer than a number even before anyone translates it.
 */
export function useAccessLadder(strings: TerpStrings): AccessLadder {
  const client = useTerpClient();
  const readsModel = useHasPermission("terp.access.read");
  const ownRoles = useAuth().currentUser()?.role_ranks;
  const [rungs, setRungs] = useState<AdminRoleOption[]>([]);
  const [modules, setModules] = useState<ModuleRow[]>([]);
  const [loading, setLoading] = useState(true);
  const [cause, setCause] = useState<unknown>(null);
  const reason = useReason();

  useEffect(() => {
    let live = true;
    const ladder = (roles: readonly { name: string; rank: number }[]): AdminRoleOption[] =>
      [...roles]
        .sort((a, b) => a.rank - b.rank)
        .map(({ name, rank }) => ({ rank, name, label: packagedLabel(strings, name) ?? name }));
    if (ownRoles !== undefined) {
      setRungs(ladder(Object.entries(ownRoles).map(([name, rank]) => ({ name, rank }))));
    }
    if (!readsModel) {
      setLoading(false);
      return;
    }
    setLoading(true);
    // `unwrap` is how every hook in here reads a typed response: it throws the `ApiError`
    // whose stable `code` the error-message machinery maps to copy, rather than leaving each
    // caller to branch on `data` versus `error`.
    void (async () => {
      try {
        const model = unwrap(await client.GET("/api/v1/access/model", {}));
        if (!live) return;
        setRungs(ladder(model.roles));
        setModules(buildModuleRows(model));
        setCause(null);
      } catch (error: unknown) {
        if (live) setCause(error);
      } finally {
        if (live) setLoading(false);
      }
    })();
    return () => {
      live = false;
    };
  }, [client, strings, readsModel, ownRoles]);

  return { rungs, modules, loading, error: cause === null ? null : reason(cause) };
}
