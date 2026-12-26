import type { Action, CurrentUser } from "@terpjs/contract";

/**
 * The minimum backend role rank that may perform each coarse UI {@link Action}.
 * The default is the bundled viewer/editor/admin ladder (ADR 0004 / 0022); an app
 * overrides the thresholds for a different role model.
 */
export type RankThresholds = Record<Action, number>;

export const DEFAULT_RANK_THRESHOLDS: RankThresholds = {
  read: 10,
  write: 20,
  admin: 30,
};

/**
 * The ranks the caller's own app gives each action (ADR 0283).
 *
 * `/me` names the app's roles up to the caller's own and the rank of the role that runs the app,
 * so an app with its own ranks for `viewer` and `editor`, or another role in charge than `admin`,
 * needs no `thresholds`. What the answer does not name keeps the bundled ladder's rank.
 */
export function rankThresholds(user: CurrentUser): RankThresholds {
  return {
    read: user.role_ranks?.viewer ?? DEFAULT_RANK_THRESHOLDS.read,
    write: user.role_ranks?.editor ?? DEFAULT_RANK_THRESHOLDS.write,
    admin: user.administrator_rank ?? DEFAULT_RANK_THRESHOLDS.admin,
  };
}

/**
 * The rank *user* has in *module*: the highest of their role in the app, the one they were given
 * inside that module (ADR 0121), and the one in the tenant they work in, which `/me` names for each
 * module that is per tenant (ADR 0284). Before there is a tenant nothing counts in those, whatever
 * somebody's role is. It is what the server's guard computes.
 */
export function rankIn(user: CurrentUser, module?: string): number {
  if (module === undefined) return user.role_rank;
  const there = user.tenancy?.module_ranks?.[module];
  if (there !== undefined && !user.tenancy?.current) return -1; // Below every role an app can have.
  return Math.max(user.role_rank, user.module_ranks?.[module] ?? 0, there ?? 0);
}

/**
 * Whether a caller may perform `action`, at `roleRank` globally and optionally at
 * `moduleRank` inside the module in question.
 *
 * The effective rank is the **higher** of the two, which is what the server's guard computes
 * (ADR 0121): a per-module rung raises authority inside one module and never lowers it. Passing
 * the rung is what stops the UI disagreeing with the guard — without it a caller who may reach
 * a module *only* through a rung had the button hidden, so the interface refused what the server
 * would have allowed, and the control existed on one side of the wire only.
 *
 * This is the UI gate only; the backend independently enforces authorization on every request.
 */
export function canPerform(
  roleRank: number,
  action: Action,
  thresholds: RankThresholds = DEFAULT_RANK_THRESHOLDS,
  moduleRank?: number,
): boolean {
  const effective = moduleRank === undefined ? roleRank : Math.max(roleRank, moduleRank);
  return effective >= thresholds[action];
}

/**
 * Whether `user` may give and take this permission (ADR 0283): somebody of the role that runs the
 * app may, and otherwise who holds it. For a "Revoke" beside each grant, for example. The server
 * decides on every request.
 */
export function canHandOut(user: CurrentUser | null, permission: string): boolean {
  if (user === null) return false;
  const runsTheApp = user.role_rank >= (user.administrator_rank ?? DEFAULT_RANK_THRESHOLDS.admin);
  return runsTheApp || (user.permissions ?? []).includes(permission);
}
