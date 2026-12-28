import {
  DataView,
  HttpDataViewRepository,
  ModuleNav,
  OverviewPage,
  unwrap,
  useServerDataView,
  useTerpClient,
  useFormatDateTime,
} from "@terpjs/react-core";
import type { DataViewColumn } from "@terpjs/react-core";
import { useMemo } from "react";

import type { components, paths } from "../../api/schema";
import { ADMIN_PARENTS, renderAdminCrumb } from "./crumbs";
import { WEBHOOKS_TABS } from "./WebhooksAdmin";

type DeliveryRead = components["schemas"]["WebhookDeliveryRead"];

function buildColumns(
  formatDateTime: (value: string) => string,
): DataViewColumn<DeliveryRead>[] {
  return [
    {
      id: "event",
      header: { id: "admin.deliveries.column.event", message: "Event" },
      accessor: (d) => d.event,
      meta: { mobileSlot: "title" },
    },
    {
      id: "outcome",
      header: { id: "admin.deliveries.column.outcome", message: "Outcome" },
      accessor: (d) => d.outcome,
      meta: { mobileSlot: "status", width: "sm" },
    },
    {
      id: "response_code",
      header: { id: "admin.deliveries.column.response", message: "Response" },
      accessor: (d) => d.response_code ?? "",
      meta: { width: "xs" },
    },
    {
      id: "attempt",
      header: { id: "admin.deliveries.column.attempt", message: "Attempt" },
      accessor: (d) => d.attempt,
      meta: { width: "xs" },
    },
    {
      id: "last_error",
      header: { id: "admin.deliveries.column.lastError", message: "Last error" },
      accessor: (d) => d.last_error ?? "",
      meta: { mobileSlot: "subtitle" },
    },
    {
      id: "created_at",
      header: { id: "admin.deliveries.column.when", message: "When" },
      accessor: (d) => d.created_at,
      cell: (d) => formatDateTime(d.created_at),
      meta: { mobileSlot: "date", width: "md" },
    },
  ];
}

/**
 * The webhook delivery log: a read-only, server-paged DataView over the deliveries the
 * dispatcher recorded (outcome, response code, attempt and last error per row).
 */
export function WebhookDeliveriesAdmin() {
  const formatDateTime = useFormatDateTime();
  const columns = useMemo(() => buildColumns(formatDateTime), [formatDateTime]);
  const client = useTerpClient<paths>();
  const serverQuery = useServerDataView({ initialPageSize: 10 });

  const repository = useMemo(
    () =>
      new HttpDataViewRepository<DeliveryRead>({
        getRowId: (d) => d.id,
        search: false,
        sort: false,
        request: async ({ skip, limit }, signal) => {
          const page = unwrap(
            await client.GET("/api/v1/webhooks/deliveries", {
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
      title={{ id: "admin.deliveries.title", message: "Webhook deliveries" }}
      parents={ADMIN_PARENTS}
      renderLink={renderAdminCrumb}
    >
      <ModuleNav items={WEBHOOKS_TABS} />
      <DataView<DeliveryRead>
        viewId="admin.webhooks.deliveries"
        repository={repository}
        columns={columns}
        serverQuery={serverQuery}
        pageSizeOptions={[10, 25, 50]}
      />
    </OverviewPage>
  );
}
