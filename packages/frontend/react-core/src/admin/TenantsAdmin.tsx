import { useNavigate } from "@tanstack/react-router";
import { useMemo } from "react";
import type { components } from "@terpjs/contract";

import { useHasPermission } from "../Authorized";
import { DataView, HttpDataViewRepository, useServerDataView } from "../dataview";
import type { DataViewColumn } from "../dataview";
import { useFormatDate } from "../format";
import { Icon } from "../icons";
import { NoTenantsHere } from "../NoTenantsHere";
import { OverviewPage } from "../OverviewPage";
import { PageActions } from "../PageActions";
import { useTenant, useTerpClient } from "../TerpProvider";
import { Button } from "../ui/Button";
import { useStrings } from "../uiText";
import type { TerpStrings } from "../uiText";
import { unwrap } from "../unwrap";

import { adminCrumb, renderAdminCrumb } from "./crumbs";

type TenantRead = components["schemas"]["TenantRead"];

function buildColumns(
  strings: TerpStrings,
  formatDate: (value: string) => string,
): DataViewColumn<TenantRead>[] {
  const columns: DataViewColumn<TenantRead>[] = [
    { id: "name", header: strings.groupName, accessor: (t) => t.name, meta: { mobileSlot: "title" } },
    {
      id: "is_active",
      header: strings.statusColumn,
      accessor: (t) => (t.is_active ? strings.tenantOpen : strings.tenantClosed),
      status: (t) => (t.is_active ? "success" : "neutral"),
      meta: { mobileSlot: "status", width: "sm" },
    },
    {
      id: "member_count",
      header: strings.members,
      accessor: (t) => t.member_count,
      meta: { mobileSlot: "subtitle", width: "sm" },
    },
    {
      id: "created_at",
      header: strings.createdColumn,
      accessor: (t) => t.created_at,
      cell: (t) => formatDate(t.created_at),
      meta: { mobileSlot: "date", width: "sm" },
    },
  ];
  // The server has one order for them.
  return columns.map((column) => ({ ...column, enableSorting: false }));
}

/** The packaged overview of the tenants of the app (`/admin/tenants`, ADR 0284). */
export function TenantsAdmin() {
  const client = useTerpClient();
  const strings = useStrings();
  const navigate = useNavigate();
  const { enabled } = useTenant();
  const manages = useHasPermission("terp.tenants.manage");
  const serverQuery = useServerDataView({ initialPageSize: 10 });
  const formatDate = useFormatDate();
  const columns = useMemo(() => buildColumns(strings, formatDate), [strings, formatDate]);
  const repository = useMemo(
    () =>
      new HttpDataViewRepository<TenantRead>({
        getRowId: (t) => t.id,
        request: async ({ skip, limit, search }, signal) => {
          const page = unwrap(
            await client.GET("/api/v1/tenancy/", {
              params: { query: { skip, limit, name: search?.slice(0, 200) || undefined } },
              signal,
            }),
          );
          return { items: page.items, total: page.total };
        },
      }),
    [client],
  );

  if (!enabled) return <NoTenantsHere />;
  return (
    <OverviewPage
      title={strings.adminTenants}
      parents={[{ ...adminCrumb(strings), to: "/admin" }]}
      renderLink={renderAdminCrumb}
      actions={
        <PageActions
          primary={manages && (
            <Button
              icon={<Icon name="plus" />}
              onClick={() => void navigate({ to: "/admin/tenants/new" })}
            >
              {strings.createTenant}
            </Button>
          )}
        />
      }
    >
      <DataView<TenantRead>
        viewId="terp.admin.tenants"
        repository={repository}
        columns={columns}
        serverQuery={serverQuery}
        pageSizeOptions={[10, 25, 50]}
        getRowLabel={(tenant) => tenant.name}
        onRowClick={(tenant) =>
          void navigate({ to: "/admin/tenants/$tenantId", params: { tenantId: tenant.id } })
        }
      />
    </OverviewPage>
  );
}
