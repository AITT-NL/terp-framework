import { useEffect, useState } from "react";
import type { components } from "@terpjs/contract";

import { Alert } from "../ui/Alert";
import { Button } from "../ui/Button";
import { ConfirmDialog } from "../ConfirmDialog";
import { LoadingState } from "../LoadingState";
import { Stack } from "../layout";
import { TileGroup } from "../ui/TileGroup";
import { useHasPermission } from "../Authorized";
import { useAuth, useTerpClient } from "../TerpProvider";
import { useStrings } from "../uiText";
import { useToast } from "../toast";
import { ApiError, unwrap } from "../unwrap";

import { NO_ACCESS } from "./accessModel";
import type { ModuleRow } from "./accessModel";
import { tilesFor, topRung } from "./accessTiles";
import { Question, useProblem, useReason } from "./refusal";
import { useAccessLadder } from "./useAccessLadder";
import type { AdminRoleOption } from "./useAccessLadder";

type HeldModuleRole = components["schemas"]["HeldModuleRoleRead"];

/** What the panel is about to do, held while the confirmation is open. */
type Pending =
  | { kind: "assign"; module: string; label: string; role: string; rank: number }
  | { kind: "revoke"; module: string; label: string };

export interface ModuleAccessPanelProps {
  /** The subject the rungs are being set for — a user id or a group id. */
  subjectId: string;
  /**
   * The subject's rank everywhere, when it has one.
   *
   * A user does; a group does not, because ADR 0074 gives groups permissions rather than
   * roles. It is display-only: a rung at or below it changes nothing, since the guard resolves
   * a module rank as the *higher* of the two, and the strip says so instead of letting someone
   * assign `viewer` to an editor and wonder why nothing happened.
   */
  globalRank?: number | null;
}

/** Why the rungs could not be read: the failure's own message where it has one. */
function failure(cause: unknown, fallback: string): string {
  return cause instanceof Error ? cause.message : fallback;
}

/**
 * The rung this subject holds in *this* module by its own name, or `null`.
 *
 * One reader, because the strip and the commit handler both need it and both got it subtly
 * wrong when they each derived it: collapsing "no row" and "a row whose rank the app no longer
 * declares" into the same value made the stale row unclearable, since committing `no access`
 * then looked like committing what was already selected.
 *
 * A rung arriving through a group is excluded — that is a fact about the group, and the strip
 * can only change what this subject was given directly.
 */
function directRung(held: readonly HeldModuleRole[], module: string): HeldModuleRole | null {
  return held.find((entry) => entry.module === module && entry.via.kind === "self") ?? null;
}

/** The declared rung a rank sits at, for the floor marker: the highest rung the rank clears. */
function rungAtOrBelow(rungs: readonly AdminRoleOption[], rank: number | null): string | null {
  if (rank === null) return null;
  const cleared = rungs.filter((rung) => rung.rank <= rank);
  return cleared.length === 0 ? null : cleared[cleared.length - 1].name;
}

function ModuleStrip({
  row,
  held,
  floor,
  busy,
  rungs,
  mine,
  onPick,
}: {
  row: ModuleRow;
  held: HeldModuleRole[];
  floor: string | null;
  busy: boolean;
  rungs: readonly AdminRoleOption[];
  /** The caller's own rank in this module: above it is not theirs to give or to take (ADR 0283). */
  mine: number;
  onPick: (row: ModuleRow, value: string) => void;
}) {
  const strings = useStrings();
  const direct = directRung(held, row.name);
  const inherited = held.filter(
    (entry) => entry.module === row.name && entry.via.kind !== "self",
  );

  return (
    <Stack gap={2}>
      <Stack direction="row" gap={2} align="center">
        <strong>{row.label}</strong>
        <code>{row.name}</code>
      </Stack>
      <TileGroup
        label={row.label}
        // A rung the caller may not give is not offered. One the subject holds stays in view.
        tiles={tilesFor(row, strings).filter(
          ({ value }) =>
            value === direct?.role || !rungs.some((rung) => rung.name === value && rung.rank > mine),
        )}
        // Three states, not two. No row selects the real `no access` tile; a live rung selects
        // its own; and a rung whose rank the app no longer declares reports `role: null`, which
        // selects *nothing* — with the stale note below saying why. Collapsing that third state
        // into `no access` would claim the subject holds nothing while a row sits there doing
        // nothing, which is the one case where saying so is the whole point.
        value={direct === null ? NO_ACCESS : direct.role}
        floor={floor}
        disabled={busy || (direct !== null && direct.role_rank > mine)}
        onCommit={(value) => onPick(row, value)}
      />
      {floor !== null && (
        <span data-terp="tile-note">
          {strings.moduleAccessFloor.replace("{role}", floor)}
        </span>
      )}
      {direct !== null && direct.stale.length > 0 && (
        <Alert tone="warning">
          {strings.moduleAccessStale.replace("{reason}", direct.stale.join("; "))}
        </Alert>
      )}
      {inherited.map((entry) => (
        <span key={`${entry.via.id}:${entry.role_rank}`} data-terp="tile-note">
          {/* Provenance, because "why can this person do that?" is the question an
              administrator has to be able to answer, and a strip that showed only the direct
              row would answer it wrongly on exactly the accounts where it matters. */}
          {strings.moduleAccessVia
            .replace("{role}", entry.role ?? String(entry.role_rank))
            .replace("{name}", entry.via.name ?? entry.via.id)}
        </span>
      ))}
    </Stack>
  );
}

/**
 * Set a subject's role inside one module — the write half of the permission surface.
 *
 * It lives on the subject's own detail screen rather than on `/admin/access`, because that is
 * the only place the choice has a subject (ADR 0121). The access screen explains what a rung
 * *means*; this decides who holds one, and the tiles it offers are built from the same
 * projection, so the explanation a reader saw there is the explanation they act on here.
 *
 * Only modules that opted in are listed. A module that refuses is not a gap the panel should
 * explain — `/admin/access` lists it with its reason — and offering a control the server would
 * refuse is worse than not offering one.
 *
 * Assigning the top rung is behind a confirmation, which is what makes the strip's manual
 * activation load-bearing: arrowing across the tiles must not fire it.
 */
export function ModuleAccessPanel({ subjectId, globalRank = null }: ModuleAccessPanelProps) {
  const client = useTerpClient();
  const strings = useStrings();
  const reason = useReason();
  const toast = useToast();
  const { rungs, modules, loading, error } = useAccessLadder(strings);
  const manages = useHasPermission("terp.access.manage");
  const me = useAuth().currentUser();
  const [held, setHeld] = useState<HeldModuleRole[]>([]);
  const [pending, setPending] = useState<Pending | null>(null);
  const [problem, setProblem] = useProblem();
  const [busy, setBusy] = useState(false);
  const [version, setVersion] = useState(0);
  // The version whose read has actually landed. `-1` until the first one does, which is a
  // state the rows alone cannot express: an empty `held` means "holds nothing" and "not yet
  // asked" identically, and the strips would offer a choice against the wrong answer.
  const [settled, setSettled] = useState(-1);
  // Why the rungs could not be read, when they could not. Kept beside `settled` rather than
  // folded into it: a read that failed is not a read that landed, and the strip must not
  // become a control again on the strength of rows nobody could confirm.
  //
  // Terminal for the panel's lifetime, and there is deliberately no code to clear it. Nothing
  // re-reads without a version bump, and only a write bumps one — which a panel showing no
  // strips cannot produce. A reset here would be a line no test could reach, so the honest
  // shape is not to have one: the operator leaves the screen and comes back, which remounts.
  const [heldError, setHeldError] = useState<string | null>(null);

  // Each question starts without what was said of the one before it.
  useEffect(() => setProblem(undefined), [pending]);

  useEffect(() => {
    let live = true;
    void (async () => {
      try {
        const subject = unwrap(
          await client.GET("/api/v1/access/subjects/{subject_id}", {
            params: { path: { subject_id: subjectId } },
          }),
        );
        if (live) {
          setHeld(subject.module_roles);
          setSettled(version);
        }
      } catch (cause: unknown) {
        if (live) setHeldError(failure(cause, strings.requestFailed));
      }
    })();
    return () => {
      live = false;
    };
    // A version counter rather than a callback the writer invokes, which is the idiom the group
    // screen already uses for the same job. The point is that *every* read happens inside this
    // effect, so every read is covered by the `live` guard — a writer that set the rows itself
    // could resolve after the screen was gone, or after a newer read had already landed.
    //
    // `toast` and `strings` are deliberately not dependencies: showing a message must not
    // re-fetch, and neither must a language change.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [client, subjectId, version]);

  // Between a write resolving and its re-read landing, the rows on screen are the *pre-write*
  // answer — so the strip must not accept another choice against them. It used to: `busy`
  // cleared when the request settled, one round trip before `held` caught up, and in that
  // window a second commit was compared against the stale selection and silently dropped as
  // "already selected".
  const settling = settled !== version;
  const assignable = modules.filter((row) => row.assignable);
  // A rung held in a module that does not accept them — because it never did, or because a
  // later release stopped — has nowhere to appear among the strips, and this panel is the only
  // place it could ever be cleared. Dropping it silently is how a row nobody can explain
  // outlives the release that made it meaningless; ADR 0121 says such a row is reported
  // rather than filtered, and the strips alone cannot keep that promise.
  const orphaned = held.filter(
    (entry) =>
      entry.via.kind === "self" &&
      !assignable.some((row) => row.name === entry.module),
  );
  const floor = rungAtOrBelow(rungs, globalRank);
  // What the caller may give and take in a module: up to their own role there. A rank the app no
  // longer declares gives them nothing, as on the server.
  const mineIn = (module: string): number => {
    const own = me?.role_rank ?? 0;
    // Nothing is above the highest role, a rank from before the app changed its roles neither.
    if (rungs.length > 0 && rungs.every((rung) => rung.rank <= own)) return Infinity;
    const inside = me?.module_ranks?.[module] ?? 0;
    return Math.max(own, rungs.some((rung) => rung.rank === inside) ? inside : 0);
  };

  function onPick(row: ModuleRow, value: string) {
    const entry = directRung(held, row.name);
    const current = entry === null ? NO_ACCESS : entry.role;
    // Committing the tile that is already selected is not a change, and a request that stores
    // what is already stored would still write an audit row saying someone changed something.
    // A stale row's `current` is `null`, which is not any tile's value — so `no access` is a
    // real change there, which is what makes such a row clearable at all.
    if (value === current) return;
    if (value === NO_ACCESS) {
      setPending({ kind: "revoke", module: row.name, label: row.label });
      return;
    }
    const rung = rungs.find((option) => option.name === value);
    if (rung === undefined) return;
    if (value === topRung(row)) {
      setPending({
        kind: "assign",
        module: row.name,
        label: row.label,
        role: value,
        rank: rung.rank,
      });
      return;
    }
    void write(row.name, rung.rank);
  }

  async function write(module: string, rank: number | null) {
    setBusy(true);
    setProblem(undefined);
    try {
      if (rank === null) {
        unwrap(
          await client.DELETE("/api/v1/access/subjects/{subject_id}/module-roles/{module}", {
            params: { path: { subject_id: subjectId, module } },
          }),
        );
      } else {
        unwrap(
          await client.PUT("/api/v1/access/subjects/{subject_id}/module-roles/{module}", {
            params: { path: { subject_id: subjectId, module } },
            body: { role_rank: rank },
          }),
        );
      }
      setVersion((current) => current + 1);
      setPending(null);
      toast.success(strings.saved);
    } catch (cause: unknown) {
      // There is no form here to check, so for this code the server's own words are the reason:
      // they name the module or the rank that the app does not declare.
      const why =
        cause instanceof ApiError && cause.code === "validation_failed" ? cause.message : reason(cause);
      // A role that is given without a question has no dialog to say it in.
      if (pending === null) toast.warning(why);
      else setProblem(why);
    } finally {
      setBusy(false);
    }
  }

  // An application that declares no assignable module has nothing on this surface anyone
  // can ever act on, and the notice saying so is addressed to whoever writes the
  // `ModuleSpec` — who is not the person reading a subject's detail screen. It is this
  // panel's own rule applied to itself: a module that refuses is not listed, and a section
  // with no modules at all is not drawn either.
  //
  // An orphaned rung is the exception that keeps it alive, and the reason this is not
  // simply `assignable.length === 0`: a row held in a module that stopped accepting one can
  // only ever be cleared here (ADR 0121), so hiding the section on the count of *assignable*
  // modules alone would strand exactly the rows that ADR insists are reported rather than
  // filtered. Both failure legs are excluded too — a panel that could not read its rows has
  // something to say even when it has nothing to offer.
  const nothingToOffer =
    !loading &&
    error === null &&
    heldError === null &&
    settled >= 0 &&
    assignable.length === 0 &&
    orphaned.length === 0;
  if (nothingToOffer) return null;

  return (
    <Stack gap={3}>
      <h3 data-terp="admin-section-title">{strings.moduleAccessTitle}</h3>
      <span data-terp="tile-note">{strings.moduleAccessDescription}</span>
      {(loading || (settled < 0 && heldError === null)) && <LoadingState />}
      {!loading && error !== null && <Alert tone="danger">{error}</Alert>}
      {heldError !== null && (
        // Shown *and* the strips stay inert. Offering a choice against rungs nobody could
        // read is how someone changes the wrong tier believing it was the right one; on a
        // permission surface, refusing to guess is the whole posture.
        <Alert tone="danger">{heldError}</Alert>
      )}
      {orphaned.map((entry) => (
        <Alert
          key={`orphan:${entry.module}`}
          tone="warning"
          actions={manages && entry.role_rank <= mineIn(entry.module) && (
            // The only action the declarations still permit here, so it is the only one
            // offered — a strip would hold rungs the server would refuse to store.
            <Button
              variant="danger"
              disabled={busy || settling}
              onClick={() =>
                setPending({ kind: "revoke", module: entry.module, label: entry.module })
              }
            >
              {strings.revoke}
            </Button>
          )}
        >
          {strings.moduleAccessOrphaned
            .replace("{role}", entry.role ?? String(entry.role_rank))
            .replace("{module}", entry.module)}
        </Alert>
      ))}
      {!loading && settled >= 0 && error === null && assignable.length === 0 && (
        <Alert tone="info">{strings.moduleAccessNoneAssignable}</Alert>
      )}
      {/* Only once the rungs are known. A strip built on rows that were never read shows
          `no access` selected for a module where a rung is in fact held, which is a wrong
          statement rather than merely an inert control — and it is the statement someone acts
          on. During a *re*-read the strips stay put and go inert instead: those rows are the
          previous answer, which is very nearly right, and flickering them away is worse. */}
      {settled >= 0 && heldError === null && assignable.map((row) => (
        <ModuleStrip
          key={row.name}
          row={row}
          held={held}
          floor={floor}
          busy={busy || settling || !manages}
          rungs={rungs}
          mine={mineIn(row.name)}
          onPick={onPick}
        />
      ))}
      <ConfirmDialog
        open={pending !== null}
        onOpenChange={(open) => {
          if (!open) setPending(null);
        }}
        onConfirm={() => {
          if (pending === null) return;
          void write(pending.module, pending.kind === "assign" ? pending.rank : null);
        }}
        title={
          pending?.kind === "assign"
            ? strings.moduleAccessConfirmTitle
                .replace("{role}", pending.role)
                .replace("{module}", pending.label)
            : strings.moduleAccessRevokeTitle.replace("{module}", pending?.label ?? "")
        }
        description={
          <Question problem={problem}>
            {pending?.kind === "assign" ? strings.moduleAccessConfirm : strings.moduleAccessRevoke}
          </Question>
        }
        confirmLabel={strings.confirm}
        destructive={pending?.kind === "assign"}
        isPending={busy}
      />
    </Stack>
  );
}
