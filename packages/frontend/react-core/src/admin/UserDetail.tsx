import { useEffect, useState } from "react";
import type { components } from "@terpjs/contract";

import { ConfirmDialog } from "../ConfirmDialog";
import { DetailPage } from "../DetailPage";
import { Field } from "../Field";
import { Icon } from "../icons";
import { DetailList, Stack } from "../layout";
import { PageActions } from "../PageActions";
import { useDeclaredParam } from "../router";
import { useHasPermission } from "../Authorized";
import { useAuth, useTerpClient } from "../TerpProvider";
import { useRecord } from "../useRecord";
import { useToast } from "../toast";
import { Button } from "../ui/Button";
import { Input } from "../ui/Input";
import { useFormatDateTime } from "../format";
import { useStrings } from "../uiText";
import { unwrap } from "../unwrap";

import { adminCrumb, renderAdminCrumb } from "./crumbs";
import { ModuleAccessPanel } from "./ModuleAccessPanel";
import { Question, isOutdated, useProblem, useReason } from "./refusal";
import { RecordHistory } from "./RecordHistory";
import { adminRoleLabel, rungsToGive } from "./roles";
import { useAccessLadder } from "./useAccessLadder";

type UserRead = components["schemas"]["UserRead"];

type PendingLifecycle =
  | { kind: "role"; rank: number }
  | { kind: "active"; active: boolean };

/** Dedicated account detail and lifecycle page (`/admin/users/$userId`). */
export function UserDetail() {
  const userId = useDeclaredParam("userId");
  // Another user is another page, so an answer that comes late is not said about the wrong one.
  return <Detail key={userId} userId={userId} />;
}

function Detail({ userId }: { userId: string }) {
  const client = useTerpClient();
  const strings = useStrings();
  const reason = useReason();
  const formatDateTime = useFormatDateTime();
  const toast = useToast();
  const [pendingLifecycle, setPendingLifecycle] = useState<PendingLifecycle | null>(null);
  const [mutating, setMutating] = useState(false);
  const [resetOpen, setResetOpen] = useState(false);
  const [resetPassword, setResetPassword] = useState("");
  const [resetting, setResetting] = useState(false);
  const [problem, setProblem] = useProblem();
  const { rungs } = useAccessLadder(strings);
  const ownRank = useAuth().currentUser()?.role_rank ?? 0;
  const manages = useHasPermission("terp.users.manage");
  const readsAccess = useHasPermission("terp.access.read");
  const readsAudit = useHasPermission("terp.audit.read");

  // Each question starts without what was said of the one before it.
  useEffect(() => setProblem(undefined), [pendingLifecycle, resetOpen]);

  const user = useRecord<UserRead>(
    {
      // Do not offer the previous role or active state after a lifecycle change.
      clearOnReload: true,
      get: async () =>
        unwrap(
          await client.GET("/api/v1/users/{user_id}", {
            params: { path: { user_id: userId } },
          }),
        ),
    },
    [userId],
  );
  const record = user.item;

  function closeReset() {
    setResetOpen(false);
    setResetPassword("");
  }

  async function refused(error: unknown, field: string) {
    if (!isOutdated(error)) {
      setProblem(reason(error, field));
      return;
    }
    toast.warning(reason(error));
    setPendingLifecycle(null);
    closeReset();
    await user.reload();
  }

  async function onConfirmLifecycle() {
    if (record === null || pendingLifecycle === null) return;
    setMutating(true);
    setProblem(undefined);
    try {
      if (pendingLifecycle.kind === "role") {
        unwrap(
          await client.PATCH("/api/v1/users/{user_id}", {
            params: { path: { user_id: record.id } },
            body: { role: pendingLifecycle.rank, version: record.version },
          }),
        );
      } else {
        const path = pendingLifecycle.active
          ? "/api/v1/users/{user_id}/reactivate"
          : "/api/v1/users/{user_id}/deactivate";
        unwrap(await client.POST(path, { params: { path: { user_id: record.id } } }));
      }
      toast.success(strings.saved);
      setPendingLifecycle(null);
      await user.reload();
    } catch (error) {
      await refused(error, "role");
    } finally {
      setMutating(false);
    }
  }

  async function onConfirmReset() {
    if (record === null || resetPassword.trim() === "") return;
    setResetting(true);
    setProblem(undefined);
    try {
      unwrap(
        await client.POST("/api/v1/users/{user_id}/reset-password", {
          params: { path: { user_id: record.id } },
          body: { password: resetPassword },
        }),
      );
      toast.success(strings.saved);
      closeReset();
      await user.reload();
    } catch (error) {
      await refused(error, "password");
    } finally {
      setResetting(false);
    }
  }

  const pendingRole = pendingLifecycle?.kind === "role"
    ? adminRoleLabel(rungs, pendingLifecycle.rank)
    : "";
  const lifecycleDescription = pendingLifecycle?.kind === "role"
    ? strings.changeRoleConfirm.replace("{role}", pendingRole)
    : pendingLifecycle?.active
      ? strings.reactivateUserConfirm
      : strings.deactivateUserConfirm;

  return (
    <DetailPage
      title={record?.email ?? null}
      parents={[
        { ...adminCrumb(strings), to: "/admin" },
        { label: strings.adminUsers, to: "/admin/users" },
      ]}
      renderLink={renderAdminCrumb}
      isLoading={user.loading}
      error={user.cause ?? user.error ?? undefined}
      // An account with a higher role is not this caller's to change, and the server says so too.
      actions={record !== null && manages && record.role <= ownRank ? (
        <PageActions
          secondary={
            <Button
              variant="secondary"
              icon={<Icon name="key" />}
              onClick={() => setResetOpen(true)}
            >
              {strings.resetPassword}
            </Button>
          }
          overflow={[
            ...rungsToGive(rungs, ownRank)
              .filter((option) => option.rank !== record.role)
              .map((option) => ({
                label: strings.makeRole.replace("{role}", option.label.toLowerCase()),
                onSelect: () => setPendingLifecycle({ kind: "role", rank: option.rank }),
              })),
            record.is_active
              ? {
                  label: strings.deactivate,
                  icon: <Icon name="lock" />,
                  variant: "destructive" as const,
                  onSelect: () => setPendingLifecycle({ kind: "active", active: false }),
                }
              : {
                  label: strings.reactivate,
                  icon: <Icon name="refresh" />,
                  onSelect: () => setPendingLifecycle({ kind: "active", active: true }),
                },
          ]}
        />
      ) : undefined}
    >
      {record !== null && (
        <Stack gap={6}>
          {/* The account's facts as a ruled sheet (ADR 0169 §5): short, several, read across. */}
          <DetailList
            layout="grid"
            items={[
              { label: strings.email, value: record.email },
              { label: strings.role, value: adminRoleLabel(rungs, record.role) },
              {
                label: strings.statusColumn,
                value: record.is_active ? strings.statusActive : strings.statusDeactivated,
              },
              { label: strings.createdColumn, value: formatDateTime(record.created_at) },
            ]}
          />
          {/* The rung is chosen where the person is: this is the only screen that has a
              subject, and the global role above it is the floor every module strip sits on. */}
          {readsAccess && <ModuleAccessPanel subjectId={record.id} globalRank={record.role} />}
          {/* The account's own history from the audit trail, newest first (ADR 0169 §5). */}
          {readsAudit && <RecordHistory targetType="User" targetId={record.id} />}
        </Stack>
      )}
      <ConfirmDialog
        open={pendingLifecycle !== null}
        onOpenChange={(open) => {
          if (!open) setPendingLifecycle(null);
        }}
        onConfirm={() => void onConfirmLifecycle()}
        title={pendingLifecycle?.kind === "role"
          ? strings.makeRole.replace("{role}", pendingRole.toLowerCase())
          : pendingLifecycle?.active
            ? strings.reactivate
            : strings.deactivate}
        description={<Question problem={problem}>{lifecycleDescription}</Question>}
        confirmLabel={pendingLifecycle?.kind === "role"
          ? strings.confirm
          : pendingLifecycle?.active
            ? strings.reactivate
            : strings.deactivate}
        destructive={pendingLifecycle?.kind === "active" && !pendingLifecycle.active}
        isPending={mutating}
      />
      <ConfirmDialog
        open={resetOpen}
        onOpenChange={(open) => {
          if (!open) closeReset();
        }}
        onConfirm={() => void onConfirmReset()}
        title={`${strings.resetPassword}: ${record?.email ?? ""}`}
        description={
          <Field label={strings.newPassword} error={problem}>
            <Input
              type="password"
              autoComplete="new-password"
              value={resetPassword}
              onChange={(event) => setResetPassword(event.target.value)}
              required
            />
          </Field>
        }
        confirmLabel={strings.resetPassword}
        confirmDisabled={resetPassword.trim() === ""}
        isPending={resetting}
      />
    </DetailPage>
  );
}
