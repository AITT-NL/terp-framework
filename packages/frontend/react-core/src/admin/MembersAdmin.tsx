import { useNavigate } from "@tanstack/react-router";
import { useMemo, useState } from "react";
import type { components } from "@terpjs/contract";

import { useHasPermission } from "../Authorized";
import { rankIn } from "../capabilities";
import { ConfirmDialog } from "../ConfirmDialog";
import { DataView, HttpDataViewRepository, useServerDataView } from "../dataview";
import type { DataViewColumn } from "../dataview";
import { useErrorMessage } from "../errorMessages";
import { useFormatDate } from "../format";
import { Icon } from "../icons";
import { NoTenantsHere } from "../NoTenantsHere";
import { Stack } from "../layout";
import { OverviewPage } from "../OverviewPage";
import { PageActions } from "../PageActions";
import { useAuth, useTenant, useTerpClient } from "../TerpProvider";
import { useToast } from "../toast";
import { Alert } from "../ui/Alert";
import { Button } from "../ui/Button";
import { fillPlaceholders, useStrings } from "../uiText";
import type { TerpStrings } from "../uiText";
import { ApiError, unwrap } from "../unwrap";

import { adminCrumb, renderAdminCrumb } from "./crumbs";
import { adminRoleLabel, rungsToGive } from "./roles";
import type { AdminRoleOption } from "./roles";
import { useAccessLadder } from "./useAccessLadder";

type MemberRead = components["schemas"]["MemberRead"];

/** What is about to happen to somebody: another role (its rank), or out of the tenant (`null`). */
interface Pending {
  member: MemberRead;
  rank: number | null;
}

/** The module on the server that keeps the people of a tenant; the caller's rank there decides. */
export const MEMBERS_MODULE = "tenancy_members";

/** "People in North". */
export function peopleOf(strings: TerpStrings, name: string | undefined): string {
  return fillPlaceholders(strings.adminMembers, { name: name ?? "" });
}

const nameOf = (member: MemberRead): string => member.name ?? member.subject_id;

function buildColumns(
  strings: TerpStrings,
  formatDate: (value: string) => string,
  rungs: readonly AdminRoleOption[],
): DataViewColumn<MemberRead>[] {
  const columns: DataViewColumn<MemberRead>[] = [
    { id: "name", header: strings.userField, accessor: nameOf, meta: { mobileSlot: "title" } },
    {
      id: "role",
      header: strings.role,
      accessor: (m) => m.role,
      cell: (m) => adminRoleLabel(rungs, m.role),
      meta: { mobileSlot: "subtitle", width: "xs" },
    },
    {
      id: "created_at",
      header: strings.createdColumn,
      accessor: (m) => m.created_at,
      cell: (m) => formatDate(m.created_at),
      meta: { mobileSlot: "date", width: "sm" },
    },
  ];
  // The server has one order for them.
  return columns.map((column) => ({ ...column, enableSorting: false }));
}

/**
 * The people of the tenant the caller works in (`/admin/members`, ADR 0284). A role is changed and
 * somebody is taken out from their row. Nobody does either to themselves, or to somebody with a
 * higher role there, and the server says so too.
 */
export function MembersAdmin() {
  const { current } = useTenant();
  // Nothing of one tenant stays when it becomes another: not a row, and not a question.
  return current === null ? <NoTenantsHere /> : <Members key={current.id} tenant={current.name} />;
}

function Members({ tenant }: { tenant: string }) {
  const client = useTerpClient();
  const strings = useStrings();
  const navigate = useNavigate();
  const toast = useToast();
  const messageForCode = useErrorMessage();
  const me = useAuth().currentUser();
  const manages = useHasPermission("terp.members.manage");
  const serverQuery = useServerDataView({ initialPageSize: 10 });
  const formatDate = useFormatDate();
  const { rungs } = useAccessLadder(strings);
  const [version, setVersion] = useState(0);
  const [pending, setPending] = useState<Pending | null>(null);
  const [working, setWorking] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const ownRank = me === null ? 0 : rankIn(me, MEMBERS_MODULE);
  const columns = useMemo(
    () => buildColumns(strings, formatDate, rungs),
    [strings, formatDate, rungs],
  );
  const repository = useMemo(
    () =>
      new HttpDataViewRepository<MemberRead>({
        getRowId: (m) => m.id,
        search: false,
        request: async ({ skip, limit }, signal) => {
          const page = unwrap(
            await client.GET("/api/v1/tenancy_members/", {
              params: { query: { skip, limit } },
              signal,
            }),
          );
          return { items: page.items, total: page.total };
        },
      }),
    [client, version],
  );

  async function onConfirm() {
    if (pending === null) return;
    const { member, rank } = pending;
    const params = { path: { member_id: member.id } };
    setWorking(true);
    setProblem(null);
    try {
      unwrap(
        rank === null
          ? await client.DELETE("/api/v1/tenancy_members/{member_id}", { params })
          : await client.PATCH("/api/v1/tenancy_members/{member_id}", {
              params,
              body: { version: member.version, role: rank },
            }),
      );
      toast.success(strings.saved);
      setPending(null);
      setVersion((v) => v + 1);
    } catch (error) {
      const said = messageForCode(error) ?? (error instanceof Error ? error.message : strings.requestFailed);
      if (error instanceof ApiError && error.code === "stale_data") {
        // Somebody else gave them another role. The question was about the old one.
        toast.warning(said);
        setPending(null);
        setVersion((v) => v + 1);
      } else {
        setProblem(said);
      }
    } finally {
      setWorking(false);
    }
  }

  const newRole = pending?.rank == null ? null : adminRoleLabel(rungs, pending.rank);
  const action =
    newRole === null
      ? strings.removeMember
      : strings.makeRole.replace("{role}", newRole.toLowerCase());
  return (
    <OverviewPage
      title={peopleOf(strings, tenant)}
      parents={[{ ...adminCrumb(strings), to: "/admin" }]}
      renderLink={renderAdminCrumb}
      actions={
        <PageActions
          primary={manages && (
            <Button
              icon={<Icon name="plus" />}
              onClick={() => void navigate({ to: "/admin/members/new" })}
            >
              {strings.addTenantMember}
            </Button>
          )}
        />
      }
    >
      <DataView<MemberRead>
        viewId="terp.admin.members"
        repository={repository}
        columns={columns}
        serverQuery={serverQuery}
        pageSizeOptions={[10, 25, 50]}
        rowActions={manages ? (member) =>
          member.subject_id === me?.id || member.role > ownRank
            ? []
            : [
                ...rungsToGive(rungs, ownRank)
                  .filter((option) => option.rank !== member.role)
                  .map((option) => ({
                    label: strings.makeRole.replace("{role}", option.label.toLowerCase()),
                    onClick: () => setPending({ member, rank: option.rank }),
                  })),
                {
                  label: strings.removeMember,
                  variant: "destructive" as const,
                  onClick: () => setPending({ member, rank: null }),
                },
              ]
          : undefined}
      />
      <ConfirmDialog
        open={pending !== null}
        onOpenChange={(open) => {
          if (!open) {
            setPending(null);
            setProblem(null);
          }
        }}
        onConfirm={() => void onConfirm()}
        title={action}
        description={pending !== null && (
          <Stack gap={3}>
            {fillPlaceholders(
              newRole === null ? strings.removeTenantMemberConfirm : strings.changeTenantRoleConfirm,
              { name: nameOf(pending.member), role: newRole ?? "" },
            )}
            {problem !== null && <Alert tone="danger">{problem}</Alert>}
          </Stack>
        )}
        confirmLabel={newRole === null ? action : strings.confirm}
        destructive={newRole === null}
        isPending={working}
      />
    </OverviewPage>
  );
}
