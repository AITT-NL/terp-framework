import { useEffect, useState } from "react";
import type { ReactNode } from "react";
import type { components } from "@terpjs/contract";

import { useHasPermission } from "../Authorized";
import { ConfirmDialog } from "../ConfirmDialog";
import { DetailPage } from "../DetailPage";
import { useErrorMessage } from "../errorMessages";
import { Field } from "../Field";
import { useFormatDateTime } from "../format";
import { Icon } from "../icons";
import { DetailList, Stack } from "../layout";
import { NoTenantsHere } from "../NoTenantsHere";
import { PageActions } from "../PageActions";
import { useDeclaredParam } from "../router";
import { useAuth, useTenant, useTerpClient } from "../TerpProvider";
import { useToast } from "../toast";
import { Alert } from "../ui/Alert";
import { Button } from "../ui/Button";
import { Input } from "../ui/Input";
import { useStrings } from "../uiText";
import type { TerpStrings } from "../uiText";
import { ApiError, unwrap } from "../unwrap";
import { useRecord } from "../useRecord";

import { adminCrumb, renderAdminCrumb } from "./crumbs";
import { RecordHistory } from "./RecordHistory";
import { appointsAdministrators } from "./roles";

type TenantRead = components["schemas"]["TenantRead"];

/** What can be done to a tenant here. Each is asked in a dialog, two of them with a field. */
type Asked = "rename" | "administrator" | "close" | "reopen" | "leave";

function wording(strings: TerpStrings, asked: Asked): { action: string; explained?: string } {
  switch (asked) {
    case "rename":
      return { action: strings.renameTenant };
    case "administrator":
      return { action: strings.addTenantAdministrator };
    case "close":
      return { action: strings.closeTenant, explained: strings.closeTenantConfirm };
    case "reopen":
      return { action: strings.reopenTenant, explained: strings.reopenTenantConfirm };
    case "leave":
      return { action: strings.leaveTenant, explained: strings.leaveTenantConfirm };
  }
}

/** One tenant (`/admin/tenants/$tenantId`): its name, whether it is open, and who runs it. */
export function TenantDetail() {
  const tenantId = useDeclaredParam("tenantId");
  if (!useTenant().enabled) return <NoTenantsHere />;
  return <Detail key={tenantId} tenantId={tenantId} />;
}

function Detail({ tenantId }: { tenantId: string }) {
  const client = useTerpClient();
  const strings = useStrings();
  const messageForCode = useErrorMessage();
  const formatDateTime = useFormatDateTime();
  const toast = useToast();
  const appoints = appointsAdministrators(useAuth().currentUser());
  const { current, refresh } = useTenant();
  const manages = useHasPermission("terp.tenants.manage");
  const readsAudit = useHasPermission("terp.audit.read");
  const [asked, setAsked] = useState<Asked | null>(null);
  const [typed, setTyped] = useState("");
  const [problem, setProblem] = useState<string | undefined>(undefined);
  const [working, setWorking] = useState(false);

  const tenant = useRecord<TenantRead>(
    {
      clearOnReload: true,
      get: async () =>
        unwrap(
          await client.GET("/api/v1/tenancy/{tenant_id}", {
            params: { path: { tenant_id: tenantId } },
          }),
        ),
    },
    [tenantId],
  );
  const record = tenant.item;

  useEffect(() => {
    setTyped(asked === "rename" ? (record?.name ?? "") : "");
    setProblem(undefined);
    // The name as it was when the dialog opened; a reload behind it must not undo what is typed.
  }, [asked]);

  async function doIt(what: Asked, row: TenantRead): Promise<void> {
    const path = { tenant_id: row.id };
    if (what === "administrator") {
      unwrap(
        await client.POST("/api/v1/tenancy/{tenant_id}/administrators", {
          params: { path },
          body: { email: typed.trim() },
        }),
      );
    } else if (what === "leave") {
      unwrap(
        await client.DELETE("/api/v1/tenancy/{tenant_id}/administrators/me", { params: { path } }),
      );
    } else {
      const change = what === "rename" ? { name: typed } : { is_active: what === "reopen" };
      unwrap(
        await client.PATCH("/api/v1/tenancy/{tenant_id}", {
          params: { path },
          body: { version: row.version, ...change },
        }),
      );
    }
  }

  const withField = asked === "rename" || asked === "administrator";

  async function onConfirm() {
    if (asked === null || record === null) return;
    setWorking(true);
    setProblem(undefined);
    try {
      await doIt(asked, record);
      if (record.id === current?.id) {
        // The one they work in themselves: its name is on every page, and closed or left there is
        // nothing to work in. So this page starts again, as it does after a switch.
        window.location.reload();
        return;
      }
      // It may be one they belong to, so there can be another number of them to choose from.
      await refresh().catch(() => undefined);
      toast.success(strings.saved);
      setAsked(null);
      await tenant.reload();
    } catch (error) {
      const said = messageForCode(error) ?? (error instanceof Error ? error.message : strings.requestFailed);
      const { code, fields } = error instanceof ApiError ? error : { code: undefined, fields: {} };
      if (code === "stale_data") {
        // Somebody else changed it, so the question was about the old one. A new name stays typed.
        if (withField) setProblem(said);
        else {
          toast.warning(said);
          setAsked(null);
        }
        await tenant.reload();
      } else if (code === "no_such_account") {
        setProblem(strings.userNotFound);
      } else if (code === "conflict" && asked === "rename") {
        setProblem(strings.tenantNameTaken);
      } else {
        setProblem(Object.values(fields)[0] ?? said);
      }
    } finally {
      setWorking(false);
    }
  }

  const words = asked === null ? null : wording(strings, asked);
  const field: ReactNode = (
    <Field
      label={asked === "rename" ? strings.groupName : strings.tenantAdministrator}
      error={problem}
    >
      <Input
        type={asked === "rename" ? "text" : "email"}
        value={typed}
        maxLength={asked === "rename" ? 200 : 320}
        onChange={(event) => setTyped(event.target.value)}
        required
      />
    </Field>
  );

  return (
    <DetailPage
      title={record?.name ?? null}
      parents={[
        { ...adminCrumb(strings), to: "/admin" },
        { label: strings.adminTenants, to: "/admin/tenants" },
      ]}
      renderLink={renderAdminCrumb}
      isLoading={tenant.loading}
      error={tenant.cause ?? tenant.error ?? undefined}
      actions={record !== null && manages ? (
        <PageActions
          secondary={appoints && (
            <Button
              variant="secondary"
              icon={<Icon name="user" />}
              onClick={() => setAsked("administrator")}
            >
              {strings.addTenantAdministrator}
            </Button>
          )}
          overflow={[
            {
              label: strings.renameTenant,
              icon: <Icon name="edit" />,
              onSelect: () => setAsked("rename"),
            },
            ...(record.is_own
              ? [
                  {
                    label: strings.leaveTenant,
                    icon: <Icon name="logout" />,
                    onSelect: () => setAsked("leave"),
                  },
                ]
              : []),
            record.is_active
              ? {
                  label: strings.closeTenant,
                  icon: <Icon name="lock" />,
                  variant: "destructive" as const,
                  onSelect: () => setAsked("close"),
                }
              : {
                  label: strings.reopenTenant,
                  icon: <Icon name="refresh" />,
                  onSelect: () => setAsked("reopen"),
                },
          ]}
        />
      ) : undefined}
    >
      {record !== null && (
        <Stack gap={6}>
          <DetailList
            layout="grid"
            items={[
              {
                label: strings.statusColumn,
                value: record.is_active ? strings.tenantOpen : strings.tenantClosed,
              },
              { label: strings.members, value: record.member_count },
              { label: strings.createdColumn, value: formatDateTime(record.created_at) },
            ]}
          />
          {readsAudit && <RecordHistory targetType="Tenant" targetId={record.id} />}
        </Stack>
      )}
      <ConfirmDialog
        open={asked !== null}
        onOpenChange={(open) => {
          if (!open) setAsked(null);
        }}
        onConfirm={() => void onConfirm()}
        title={`${words?.action ?? ""}: ${record?.name ?? ""}`}
        description={withField ? field : (
          <Stack gap={3}>
            {words?.explained}
            {problem !== undefined && <Alert tone="danger">{problem}</Alert>}
          </Stack>
        )}
        confirmLabel={words?.action}
        confirmDisabled={withField && typed.trim() === ""}
        destructive={asked === "close"}
        isPending={working}
      />
    </DetailPage>
  );
}
