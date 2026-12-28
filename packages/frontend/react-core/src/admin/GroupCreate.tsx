import { useNavigate } from "@tanstack/react-router";
import { useState } from "react";
import type { FormEvent } from "react";

import { Field } from "../Field";
import { FormPage } from "../FormPage";
import { Icon } from "../icons";
import { Stack } from "../layout";
import { PageActions } from "../PageActions";
import { useTerpClient } from "../TerpProvider";
import { useToast } from "../toast";
import { Button } from "../ui/Button";
import { Input } from "../ui/Input";
import { useErrorMessage } from "../errorMessages";
import { useStrings } from "../uiText";
import { unwrap } from "../unwrap";

import { adminCrumb, renderAdminCrumb } from "./crumbs";
import { routeFieldErrors } from "../fieldErrors";

const FORM_ID = "terp-admin-group-create";

/** The inputs this form renders, and so the only reasons it can put anywhere the user will see. */
const RENDERED_FIELDS = ["name", "description"] as const;

/** Dedicated group-creation page (`/admin/groups/new`). */
export function GroupCreate() {
  const client = useTerpClient();
  const navigate = useNavigate();
  const strings = useStrings();
  const messageForCode = useErrorMessage();
  const toast = useToast();
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [creating, setCreating] = useState(false);
  const [fieldErrors, setFieldErrors] = useState<Readonly<Record<string, string>>>({});

  async function onSubmit(event: FormEvent) {
    event.preventDefault();
    setCreating(true);
    // Cleared on every attempt: the server re-validates the whole body, so its answer is the
    // complete set of what is wrong, and a stale key would sit under a field already fixed.
    setFieldErrors({});
    try {
      const group = unwrap(
        await client.POST("/api/v1/groups/", { body: { name, description } }),
      );
      toast.success(strings.saved);
      await navigate({
        to: "/admin/groups/$groupId",
        params: { groupId: group.id },
      });
    } catch (error) {
      // A reason that names a field belongs on that field; anything unattributed, or attributed
      // to a field this form does not render, stays a toast.
      const { shown, leftover } = routeFieldErrors(error, RENDERED_FIELDS);
      setFieldErrors(shown);
      if (Object.keys(shown).length === 0 || leftover) {
        toast.warning(messageForCode(error) ?? (error instanceof Error ? error.message : strings.requestFailed));
      }
    } finally {
      setCreating(false);
    }
  }

  return (
    <FormPage
      title={strings.createGroup}
      parents={[
        { ...adminCrumb(strings), to: "/admin" },
        { label: strings.adminGroups, to: "/admin/groups" },
      ]}
      renderLink={renderAdminCrumb}
      unsaved={name !== "" || description !== ""}
      saving={creating}
      actions={
        <PageActions
          secondary={
            <Button variant="secondary" onClick={() => void navigate({ to: "/admin/groups" })}>
              {strings.cancel}
            </Button>
          }
          primary={
            <Button
              type="submit"
              form={FORM_ID}
              icon={<Icon name="plus" />}
              disabled={creating}
            >
              {creating ? strings.working : strings.createGroup}
            </Button>
          }
        />
      }
    >
      <Stack id={FORM_ID} as="form" gap={4} onSubmit={onSubmit}>
        <Field label={strings.groupName} error={fieldErrors.name}>
          <Input value={name} onChange={(event) => setName(event.target.value)} required />
        </Field>
        <Field label={strings.description} error={fieldErrors.description}>
          <Input value={description} onChange={(event) => setDescription(event.target.value)} />
        </Field>
      </Stack>
    </FormPage>
  );
}