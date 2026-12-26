import { useNavigate } from "@tanstack/react-router";
import { useState } from "react";
import type { FormEvent } from "react";

import { useErrorMessage } from "../errorMessages";
import { Field } from "../Field";
import { routeFieldErrors } from "../fieldErrors";
import { Icon } from "../icons";
import { Stack } from "../layout";
import { NoTenantsHere } from "../NoTenantsHere";
import { Page } from "../Page";
import { PageActions } from "../PageActions";
import { useAuth, useTenant, useTerpClient } from "../TerpProvider";
import { useToast } from "../toast";
import { Button } from "../ui/Button";
import { Input } from "../ui/Input";
import { useStrings } from "../uiText";
import { ApiError, unwrap } from "../unwrap";

import { adminCrumb, renderAdminCrumb } from "./crumbs";
import { appointsAdministrators } from "./roles";

const FORM_ID = "terp-admin-tenant-create";
const RENDERED_FIELDS = ["name", "administrator"] as const;

/** The page that opens a new tenant, with somebody who runs it or without (`/admin/tenants/new`). */
export function TenantCreate() {
  const client = useTerpClient();
  const navigate = useNavigate();
  const strings = useStrings();
  const messageForCode = useErrorMessage();
  const toast = useToast();
  const appoints = appointsAdministrators(useAuth().currentUser());
  const { enabled, refresh } = useTenant();
  const [name, setName] = useState("");
  const [administrator, setAdministrator] = useState("");
  const [creating, setCreating] = useState(false);
  const [fieldErrors, setFieldErrors] = useState<Readonly<Record<string, string>>>({});

  async function onSubmit(event: FormEvent) {
    event.preventDefault();
    setCreating(true);
    setFieldErrors({});
    try {
      const tenant = unwrap(
        await client.POST("/api/v1/tenancy/", {
          body: { name, administrator: administrator.trim() || null },
        }),
      );
      // It may be their own first one, or one more to choose from.
      await refresh().catch(() => undefined);
      toast.success(strings.saved);
      await navigate({ to: "/admin/tenants/$tenantId", params: { tenantId: tenant.id } });
    } catch (error) {
      if (error instanceof ApiError && error.code === "no_such_account") {
        setFieldErrors({ administrator: strings.userNotFound });
        return;
      }
      if (error instanceof ApiError && error.code === "conflict") {
        setFieldErrors({ name: strings.tenantNameTaken });
        return;
      }
      const { shown, leftover } = routeFieldErrors(error, RENDERED_FIELDS);
      setFieldErrors(shown);
      if (Object.keys(shown).length === 0 || leftover) {
        toast.warning(messageForCode(error) ?? (error instanceof Error ? error.message : strings.requestFailed));
      }
    } finally {
      setCreating(false);
    }
  }

  if (!enabled) return <NoTenantsHere />;
  return (
    <Page
      title={strings.createTenant}
      breadcrumbs={[
        { ...adminCrumb(strings), to: "/admin" },
        { label: strings.adminTenants, to: "/admin/tenants" },
      ]}
      renderLink={renderAdminCrumb}
      actions={
        <PageActions
          secondary={
            <Button variant="secondary" onClick={() => void navigate({ to: "/admin/tenants" })}>
              {strings.cancel}
            </Button>
          }
          primary={
            <Button type="submit" form={FORM_ID} icon={<Icon name="plus" />} disabled={creating}>
              {creating ? strings.working : strings.createTenant}
            </Button>
          }
        />
      }
    >
      <div data-terp="admin-form">
        <Stack id={FORM_ID} as="form" gap={4} onSubmit={onSubmit}>
          <Field label={strings.groupName} error={fieldErrors.name}>
            <Input
              value={name}
              maxLength={200}
              onChange={(event) => setName(event.target.value)}
              required
            />
          </Field>
          {appoints && (
            <Field
              label={strings.tenantAdministrator}
              hint={strings.tenantAdministratorHint}
              error={fieldErrors.administrator}
            >
              <Input
                type="email"
                value={administrator}
                onChange={(event) => setAdministrator(event.target.value)}
              />
            </Field>
          )}
        </Stack>
      </div>
    </Page>
  );
}
