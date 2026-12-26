import { useNavigate } from "@tanstack/react-router";
import { useEffect, useMemo, useState } from "react";
import type { FormEvent } from "react";

import { rankIn } from "../capabilities";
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
import { Select } from "../ui/Select";
import { useStrings } from "../uiText";
import { ApiError, unwrap } from "../unwrap";

import { adminCrumb, renderAdminCrumb } from "./crumbs";
import { MEMBERS_MODULE, peopleOf } from "./MembersAdmin";
import { lowestRank, rungsToGive } from "./roles";
import { useAccessLadder } from "./useAccessLadder";

const FORM_ID = "terp-admin-member-add";
const RENDERED_FIELDS = ["email", "role"] as const;

/** The page that lets an account that exists work in this tenant (`/admin/members/new`). */
export function MemberAdd() {
  const { current } = useTenant();
  return current === null ? <NoTenantsHere /> : <Form key={current.id} tenant={current.name} />;
}

function Form({ tenant }: { tenant: string }) {
  const client = useTerpClient();
  const navigate = useNavigate();
  const strings = useStrings();
  const messageForCode = useErrorMessage();
  const toast = useToast();
  const me = useAuth().currentUser();
  const { rungs: ladder } = useAccessLadder(strings);
  const ownRank = me === null ? 0 : rankIn(me, MEMBERS_MODULE);
  const rungs = useMemo(() => rungsToGive(ladder, ownRank), [ladder, ownRank]);
  const [email, setEmail] = useState("");
  const [role, setRole] = useState("");
  const [adding, setAdding] = useState(false);
  const [fieldErrors, setFieldErrors] = useState<Readonly<Record<string, string>>>({});

  useEffect(() => {
    const lowest = lowestRank(rungs);
    if (role === "" && lowest !== null) setRole(String(lowest));
  }, [rungs, role]);

  async function onSubmit(event: FormEvent) {
    event.preventDefault();
    setAdding(true);
    setFieldErrors({});
    try {
      unwrap(
        await client.POST("/api/v1/tenancy_members/", { body: { email, role: Number(role) } }),
      );
      toast.success(strings.saved);
      await navigate({ to: "/admin/members" });
    } catch (error) {
      if (error instanceof ApiError && error.code === "no_such_account") {
        setFieldErrors({ email: strings.userNotFound });
        return;
      }
      if (error instanceof ApiError && error.code === "conflict") {
        setFieldErrors({ email: strings.tenantMemberAlready });
        return;
      }
      const { shown, leftover } = routeFieldErrors(error, RENDERED_FIELDS);
      setFieldErrors(shown);
      if (Object.keys(shown).length === 0 || leftover) {
        toast.warning(messageForCode(error) ?? (error instanceof Error ? error.message : strings.requestFailed));
      }
    } finally {
      setAdding(false);
    }
  }

  return (
    <Page
      title={strings.addTenantMember}
      breadcrumbs={[
        { ...adminCrumb(strings), to: "/admin" },
        { label: peopleOf(strings, tenant), to: "/admin/members" },
      ]}
      renderLink={renderAdminCrumb}
      actions={
        <PageActions
          secondary={
            <Button variant="secondary" onClick={() => void navigate({ to: "/admin/members" })}>
              {strings.cancel}
            </Button>
          }
          primary={
            <Button
              type="submit"
              form={FORM_ID}
              icon={<Icon name="plus" />}
              disabled={adding || role === ""}
            >
              {adding ? strings.working : strings.addTenantMember}
            </Button>
          }
        />
      }
    >
      <div data-terp="admin-form">
        <Stack id={FORM_ID} as="form" gap={4} onSubmit={onSubmit}>
          <Field label={strings.email} error={fieldErrors.email}>
            <Input
              type="email"
              value={email}
              onChange={(event) => setEmail(event.target.value)}
              required
            />
          </Field>
          <Field label={strings.role} error={fieldErrors.role}>
            <Select
              options={rungs.map((option) => ({ value: String(option.rank), label: option.label }))}
              value={role}
              onValueChange={setRole}
            />
          </Field>
        </Stack>
      </div>
    </Page>
  );
}
