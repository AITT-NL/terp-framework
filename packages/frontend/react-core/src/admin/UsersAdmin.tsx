import { useNavigate } from "@tanstack/react-router";
import { useMemo } from "react";
import type { components } from "@terpjs/contract";

import { Icon } from "../icons";
import { OverviewPage } from "../OverviewPage";
import { PageActions } from "../PageActions";
import { useHasPermission } from "../Authorized";
import { useTerpClient } from "../TerpProvider";
import { DataView, HttpDataViewRepository, useServerDataView } from "../dataview";
import type { DataViewColumn } from "../dataview";
import { Button } from "../ui/Button";
import { useFormatDate } from "../format";
import { useStrings } from "../uiText";
import type { TerpStrings } from "../uiText";
import { unwrap } from "../unwrap";

import { adminCrumb, renderAdminCrumb } from "./crumbs";
import type { AdminRoleOption } from "./roles";
import { adminRoleLabel } from "./roles";
import { useAccessLadder } from "./useAccessLadder";

type UserRead = components["schemas"]["UserRead"];

function buildColumns(
  strings: TerpStrings,
  formatDate: (value: string) => string,
  rungs: readonly AdminRoleOption[],
): DataViewColumn<UserRead>[] {
  return [
    { id: "email", header: strings.email, accessor: (u) => u.email, meta: { mobileSlot: "title" } },
    {
      id: "role",
      header: strings.role,
      accessor: (u) => u.role,
      cell: (u) => adminRoleLabel(rungs, u.role),
      meta: { mobileSlot: "subtitle", width: "xs" },
    },
    {
      id: "is_active",
      header: strings.statusColumn,
      accessor: (u) => (u.is_active ? strings.statusActive : strings.statusDeactivated),
      // A dot rather than a pill: most accounts are active, and a pill on every row is noise
      // around the one that is not (ADR 0169 §5). The text stays the word.
      status: (u) => (u.is_active ? "success" : "neutral"),
      meta: { mobileSlot: "status", width: "sm" },
    },
    {
      id: "created_at",
      header: strings.createdColumn,
      accessor: (u) => u.created_at,
      cell: (u) => formatDate(u.created_at),
      meta: { mobileSlot: "date", width: "sm" },
    },
  ];
}

/**
 * The packaged users overview (`/admin/users`): a server-paged directory whose rows
 * open dedicated detail pages. Creation and lifecycle mutations live on routed pages,
 * keeping this screen focused on finding and comparing accounts.
 */
export function UsersAdmin() {
  const client = useTerpClient();
  const strings = useStrings();
  const navigate = useNavigate();
  const serverQuery = useServerDataView({ initialPageSize: 10 });

  const formatDate = useFormatDate();
  // The ladder the app declares, so a rank renders under the name its author gave it rather
  // than under whichever of three literals this file used to carry.
  const { rungs } = useAccessLadder(strings);
  const manages = useHasPermission("terp.users.manage");
  const columns = useMemo(
    () => buildColumns(strings, formatDate, rungs),
    [strings, formatDate, rungs],
  );
  const repository = useMemo(
    () =>
      new HttpDataViewRepository<UserRead>({
        getRowId: (u) => u.id,
        search: false,
        sort: false,
        request: async ({ skip, limit }, signal) => {
          const page = unwrap(
            await client.GET("/api/v1/users/", {
              params: { query: { skip, limit } },
              signal,
            }),
          );
          return { items: page.items, total: page.total };
        },
      }),
    [client],
  );

  return (
    <OverviewPage
      title={strings.adminUsers}
      parents={[{ ...adminCrumb(strings), to: "/admin" }]}
      renderLink={renderAdminCrumb}
      actions={
        <PageActions
          primary={manages && (
            <Button
              icon={<Icon name="plus" />}
              onClick={() => void navigate({ to: "/admin/users/new" })}
            >
              {strings.provisionUser}
            </Button>
          )}
        />
      }
    >
      <DataView<UserRead>
        viewId="terp.admin.users"
        repository={repository}
        columns={columns}
        serverQuery={serverQuery}
        pageSizeOptions={[10, 25, 50]}
        getRowLabel={(user) => user.email}
        onRowClick={(user) =>
          void navigate({
            to: "/admin/users/$userId",
            params: { userId: user.id },
          })
        }
      />
    </OverviewPage>
  );
}
