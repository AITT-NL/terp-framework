import { useNavigate } from "@tanstack/react-router";
import { useEffect, useId, useMemo, useState } from "react";
import type { FormEvent } from "react";
import type { components } from "@terpjs/contract";

import { ConfirmDialog } from "../ConfirmDialog";
import { DetailPage } from "../DetailPage";
import { useHasPermission } from "../Authorized";
import { canHandOut } from "../capabilities";
import { useAuth, useTerpClient } from "../TerpProvider";
import { Field } from "../Field";
import { Icon } from "../icons";
import { DataView, HttpDataViewRepository } from "../dataview";
import type { DataViewColumn } from "../dataview";
import { DetailList, Stack } from "../layout";
import { PageActions } from "../PageActions";
import { useDeclaredParam } from "../router";
import { useRecord } from "../useRecord";
import { useToast } from "../toast";
import { Button } from "../ui/Button";
import { Input } from "../ui/Input";
import { useFormatDate, useFormatDateTime } from "../format";
import { useStrings } from "../uiText";
import { ApiError, unwrap } from "../unwrap";

import { ModuleAccessPanel } from "./ModuleAccessPanel";
import { RecordHistory } from "./RecordHistory";
import { adminCrumb, renderAdminCrumb } from "./crumbs";
import { Question, isOutdated, useProblem, useReason } from "./refusal";

type GroupRead = components["schemas"]["GroupRead"];
type GroupMemberRead = components["schemas"]["GroupMemberRead"];
type GrantRead = components["schemas"]["GrantRead"];
type UserRead = components["schemas"]["UserRead"];

/** How long the member picker waits after a keystroke before searching accounts. */
const SEARCH_DEBOUNCE_MS = 250;

/**
 * The packaged group detail page (`/admin/groups/$groupId`): the group's members
 * (add / remove — idempotent on the backend) and the permissions granted to the
 * group (ordinary access grants whose subject is the group's id, effective for
 * every member through the subject-expansion seam, ADR 0074). Members are picked
 * by email through the directory's server-side `?email=` search — no client-side
 * user cache, so any directory size works — and member rows carry the email the
 * backend resolved for them.
 */
export function GroupDetail() {
  const groupId = useDeclaredParam("groupId");
  // Another group is another page, so an answer that comes late is not said about the wrong one.
  return <Detail key={groupId} groupId={groupId} />;
}

function Detail({ groupId }: { groupId: string }) {
  const client = useTerpClient();
  const navigate = useNavigate();
  const toast = useToast();
  const strings = useStrings();
  const reason = useReason();
  const suggestionsId = useId();
  const manages = useHasPermission("terp.groups.manage");
  // A member is picked by address, and the directory answers who may read accounts.
  const findsAccounts = useHasPermission("terp.users.read");
  const readsAccess = useHasPermission("terp.access.read");
  const managesAccess = useHasPermission("terp.access.manage");
  const me = useAuth().currentUser();
  const readsAudit = useHasPermission("terp.audit.read");

  const formatDate = useFormatDate();
  const formatDateTime = useFormatDateTime();
  const [membersVersion, setMembersVersion] = useState(0);
  const [grantsVersion, setGrantsVersion] = useState(0);
  const [memberQuery, setMemberQuery] = useState("");
  const [memberError, setMemberError] = useState<string | undefined>(undefined);
  const [suggestions, setSuggestions] = useState<UserRead[]>([]);
  const [adding, setAdding] = useState(false);
  const [permission, setPermission] = useState("");
  const [permissionError, setPermissionError] = useState<string | undefined>(undefined);
  const [granting, setGranting] = useState(false);
  const [deleteOpen, setDeleteOpen] = useState(false);
  const [deleting, setDeleting] = useState(false);
  const [pendingMember, setPendingMember] = useState<GroupMemberRead | null>(null);
  const [removingMember, setRemovingMember] = useState(false);
  const [pendingGrant, setPendingGrant] = useState<GrantRead | null>(null);
  const [revoking, setRevoking] = useState(false);
  const [problem, setProblem] = useProblem();

  // Each question starts without what was said of the one before it.
  useEffect(() => setProblem(undefined), [deleteOpen, pendingMember, pendingGrant]);

  const group = useRecord<GroupRead>(
    {
      clearOnReload: true,
      get: async () =>
        unwrap(
          await client.GET("/api/v1/groups/{group_id}", {
            params: { path: { group_id: groupId } },
          }),
        ),
    },
    [groupId],
  );

  // Debounced directory lookup feeding the picker's suggestions (best-effort).
  useEffect(() => {
    const needle = memberQuery.trim();
    if (needle === "") {
      setSuggestions([]);
      return;
    }
    const timer = setTimeout(() => {
      void (async () => {
        try {
          const page = unwrap(
            await client.GET("/api/v1/users/", {
              params: { query: { email: needle, limit: 20 } },
            }),
          );
          setSuggestions(page.items);
        } catch {
          // Suggestions are a convenience; submitting still resolves the email.
        }
      })();
    }, SEARCH_DEBOUNCE_MS);
    return () => clearTimeout(timer);
  }, [client, memberQuery]);

  const memberColumns: DataViewColumn<GroupMemberRead>[] = useMemo(
    () => [
      {
        id: "user",
        header: strings.userField,
        accessor: (m) => m.email ?? m.user_id,
        meta: { mobileSlot: "title" },
      },
      {
        id: "created_at",
        header: strings.createdColumn,
        accessor: (m) => m.created_at,
        cell: (m) => formatDate(m.created_at),
        meta: { mobileSlot: "date", width: "sm" },
      },
    ],
    [strings, formatDate],
  );

  const grantColumns: DataViewColumn<GrantRead>[] = useMemo(
    () => [
      {
        id: "permission",
        header: strings.permission,
        accessor: (g) => g.permission,
        meta: { mobileSlot: "title" },
      },
      {
        id: "created_at",
        header: strings.createdColumn,
        accessor: (g) => g.created_at,
        cell: (g) => formatDate(g.created_at),
        meta: { mobileSlot: "date", width: "sm" },
      },
    ],
    [strings, formatDate],
  );

  const membersRepository = useMemo(
    () =>
      new HttpDataViewRepository<GroupMemberRead>({
        getRowId: (m) => m.id,
        search: false,
        sort: false,
        request: async ({ skip, limit }, signal) => {
          const page = unwrap(
            await client.GET("/api/v1/groups/{group_id}/members", {
              params: { path: { group_id: groupId }, query: { skip, limit } },
              signal,
            }),
          );
          return { items: page.items, total: page.total };
        },
      }),
    [client, groupId, membersVersion],
  );

  const grantsRepository = useMemo(
    () =>
      new HttpDataViewRepository<GrantRead>({
        getRowId: (g) => g.id,
        search: false,
        sort: false,
        request: async ({ skip, limit }, signal) => {
          const page = unwrap(
            await client.GET("/api/v1/access/grants", {
              params: { query: { subject_id: groupId, skip, limit } },
              signal,
            }),
          );
          return { items: page.items, total: page.total };
        },
      }),
    [client, groupId, grantsVersion],
  );

  async function refused(error: unknown) {
    if (!isOutdated(error)) {
      setProblem(reason(error));
      return;
    }
    toast.warning(reason(error));
    setDeleteOpen(false);
    setPendingMember(null);
    setPendingGrant(null);
    setMembersVersion((v) => v + 1);
    setGrantsVersion((v) => v + 1);
    await group.reload();
  }

  /**
   * Route a failure to the input it is about, or to the toast when it is about anything else.
   *
   * The key is named rather than inferred from whichever reason came first, because neither of
   * these two forms submits only what the user typed: adding a member posts a `user_id` resolved
   * from the typed email, and granting posts the group's own `subject_id` beside the permission.
   * A reason about either of those is not something the one visible input can be edited to fix,
   * so it goes in a toast.
   */
  function failedField(
    error: unknown,
    key: string,
    set: (message: string | undefined) => void,
  ): void {
    if (error instanceof ApiError) {
      const message = error.fields[key];
      if (message !== undefined) {
        set(message);
        return;
      }
    }
    toast.warning(reason(error));
  }

  async function onAddMember(event: FormEvent) {
    event.preventDefault();
    const needle = memberQuery.trim();
    if (needle === "") return;
    setAdding(true);
    setMemberError(undefined);
    try {
      // Resolve the typed email to an account: exact match among the current
      // suggestions first, else one direct directory query.
      let match = suggestions.find((user) => user.email === needle);
      if (match === undefined) {
        const page = unwrap(
          await client.GET("/api/v1/users/", {
            params: { query: { email: needle, limit: 20 } },
          }),
        );
        match = page.items.find((user) => user.email === needle);
      }
      if (match === undefined) {
        // On the field for the same reason a 422 now is: "no account matches that email" is
        // about the email the user just typed, and it is the only input on this form. Leaving it
        // a toast would have this one form answer server reasons on the field and client reasons
        // above it, which is a distinction the user has no way to perceive.
        setMemberError(strings.userNotFound);
        return;
      }
      unwrap(
        await client.POST("/api/v1/groups/{group_id}/members", {
          params: { path: { group_id: groupId } },
          body: { user_id: match.id },
        }),
      );
      toast.success(strings.saved);
      setMemberQuery("");
      setSuggestions([]);
      setMembersVersion((v) => v + 1);
      void group.reload();
    } catch (error) {
      failedField(error, "user_id", setMemberError);
    } finally {
      setAdding(false);
    }
  }

  async function onConfirmRemoveMember() {
    if (pendingMember === null) return;
    setRemovingMember(true);
    setProblem(undefined);
    try {
      unwrap(
        await client.DELETE("/api/v1/groups/{group_id}/members/{user_id}", {
          params: { path: { group_id: groupId, user_id: pendingMember.user_id } },
        }),
      );
      toast.success(strings.saved);
      setPendingMember(null);
      setMembersVersion((v) => v + 1);
      void group.reload();
    } catch (error) {
      await refused(error);
    } finally {
      setRemovingMember(false);
    }
  }

  async function onGrant(event: FormEvent) {
    event.preventDefault();
    setGranting(true);
    setPermissionError(undefined);
    try {
      unwrap(
        await client.POST("/api/v1/access/grants", {
          body: { subject_id: groupId, permission },
        }),
      );
      toast.success(strings.saved);
      setPermission("");
      setGrantsVersion((v) => v + 1);
    } catch (error) {
      failedField(error, "permission", setPermissionError);
    } finally {
      setGranting(false);
    }
  }

  async function onConfirmRevoke() {
    if (pendingGrant === null) return;
    setRevoking(true);
    setProblem(undefined);
    try {
      unwrap(
        await client.DELETE("/api/v1/access/grants/{grant_id}", {
          params: { path: { grant_id: pendingGrant.id } },
        }),
      );
      toast.success(strings.saved);
      setPendingGrant(null);
      setGrantsVersion((v) => v + 1);
    } catch (error) {
      await refused(error);
    } finally {
      setRevoking(false);
    }
  }

  async function onConfirmDelete() {
    setDeleting(true);
    setProblem(undefined);
    try {
      unwrap(
        await client.DELETE("/api/v1/groups/{group_id}", {
          params: { path: { group_id: groupId } },
        }),
      );
      toast.success(strings.saved);
      await navigate({ to: "/admin/groups" });
    } catch (error) {
      await refused(error);
    } finally {
      setDeleting(false);
    }
  }

  const record = group.item;
  return (
    <DetailPage
      title={record?.name ?? null}
      parents={[
        { ...adminCrumb(strings), to: "/admin" },
        { label: strings.adminGroups, to: "/admin/groups" },
      ]}
      renderLink={renderAdminCrumb}
      isLoading={group.loading}
      error={group.cause ?? group.error ?? undefined}
      actions={record !== null && manages ? (
        <PageActions
          overflow={[
            {
              label: strings.deleteGroup,
              icon: <Icon name="trash" />,
              variant: "destructive",
              onSelect: () => setDeleteOpen(true),
            },
          ]}
        />
      ) : undefined}
    >
      <Stack gap={6}>
        {record !== null && (
          // The group's facts as a ruled sheet (ADR 0169 §5), above its access and collections.
          <DetailList
            layout="grid"
            items={[
              { label: strings.description, value: record.description || "-" },
              { label: strings.members, value: record.member_count },
              { label: strings.createdColumn, value: formatDateTime(record.created_at) },
            ]}
          />
        )}
        {record !== null && readsAccess && (
          // No `globalRank`: a group has no role of its own (ADR 0074 gives groups permissions,
          // not roles), so there is no floor under its strips. A rung assigned here reaches the
          // members through the same expansion that already carries the group's grants.
          <ModuleAccessPanel subjectId={record.id} />
        )}
        {/* The collection names itself and counts itself (ADR 0169 §5), and the way to add to it
            sits in its toolbar, between its name and its rows. */}
        <DataView<GroupMemberRead>
          title={strings.members}
          variant="embedded"
          repository={membersRepository}
          columns={memberColumns}
          rowActions={manages ? (member) => [
            {
              label: strings.removeMember,
              variant: "destructive",
              onClick: () => setPendingMember(member),
            },
          ] : undefined}
          toolbarContent={manages && findsAccounts && (
            <Stack as="form" direction="row" gap={2} align="end" wrap onSubmit={onAddMember}>
              <Field label={strings.userField} error={memberError}>
                <Input
                  type="email"
                  value={memberQuery}
                  list={suggestionsId}
                  placeholder={strings.email}
                  onChange={(event) => setMemberQuery(event.target.value)}
                  required
                />
              </Field>
              <datalist id={suggestionsId}>
                {suggestions.map((user) => (
                  <option key={user.id} value={user.email} />
                ))}
              </datalist>
              <Button type="submit" disabled={adding || memberQuery.trim() === ""}>
                {adding ? strings.working : strings.addMember}
              </Button>
            </Stack>
          )}
        />
        {readsAccess && <DataView<GrantRead>
          title={strings.permissions}
          variant="embedded"
          repository={grantsRepository}
          columns={grantColumns}
          rowActions={managesAccess ? (grant) => !canHandOut(me, grant.permission) ? [] : [
            {
              label: strings.revoke,
              variant: "destructive",
              onClick: () => setPendingGrant(grant),
            },
          ] : undefined}
          toolbarContent={managesAccess && (
            <Stack as="form" direction="row" gap={2} align="end" wrap onSubmit={onGrant}>
              <Field label={strings.permission} error={permissionError}>
                <Input
                  value={permission}
                  onChange={(event) => setPermission(event.target.value)}
                  required
                />
              </Field>
              <Button type="submit" disabled={granting}>
                {granting ? strings.working : strings.grantPermission}
              </Button>
            </Stack>
          )}
        />}
        {/* The group's own history from the audit trail, newest first (ADR 0169 §5). */}
        {record !== null && readsAudit && <RecordHistory targetType="Group" targetId={record.id} />}
      </Stack>
      <ConfirmDialog
        open={deleteOpen}
        onOpenChange={setDeleteOpen}
        onConfirm={() => void onConfirmDelete()}
        title={`${strings.deleteGroup}: ${record?.name ?? ""}`}
        description={<Question problem={problem}>{strings.deleteGroupConfirm}</Question>}
        confirmLabel={strings.deleteGroup}
        destructive
        isPending={deleting}
      />
      <ConfirmDialog
        open={pendingMember !== null}
        onOpenChange={(open) => {
          if (!open) setPendingMember(null);
        }}
        onConfirm={() => void onConfirmRemoveMember()}
        title={strings.removeMember}
        description={<Question problem={problem}>{strings.removeMemberConfirm}</Question>}
        confirmLabel={strings.removeMember}
        destructive
        isPending={removingMember}
      />
      <ConfirmDialog
        open={pendingGrant !== null}
        onOpenChange={(open) => {
          if (!open) setPendingGrant(null);
        }}
        onConfirm={() => void onConfirmRevoke()}
        title={strings.revoke}
        description={<Question problem={problem}>{strings.revokeConfirm}</Question>}
        confirmLabel={strings.revoke}
        destructive
        isPending={revoking}
      />
    </DetailPage>
  );
}
