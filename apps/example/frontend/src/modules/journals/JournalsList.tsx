import {
  Button,
  Field,
  Input,
  OverviewPage,
  ResourceList,
  Stack,
  Textarea,
  Trans,
  useCreateDraft,
} from "@terpjs/react-core";
import type { FormEvent } from "react";

import { useJournals } from "./useJournals";

/** A multi-field create form (title + a multi-line entry), composed from the shared form primitives. */
function NewJournalForm({ onAdd }: { onAdd: (title: string, entry: string) => Promise<void> }) {
  const { draft, setDraft, submitting, submit } = useCreateDraft({ title: "", entry: "" });

  async function onSubmit(event: FormEvent) {
    event.preventDefault();
    if (!draft.title.trim()) return;
    try {
      await submit((value) => onAdd(value.title, value.entry));
    } catch {
      // Surfaced via the resource error (rendered by ResourceList); keep the draft to retry.
    }
  }

  return (
    <Stack as="form" onSubmit={onSubmit}>
      <Field label={{ id: "journals.field.title", message: "Title" }} icon="tag">
        <Input value={draft.title} onChange={(event) => setDraft({ ...draft, title: event.target.value })} />
      </Field>
      <Field label={{ id: "journals.field.entry", message: "Entry" }} icon="document">
        <Textarea value={draft.entry} onChange={(event) => setDraft({ ...draft, entry: event.target.value })} rows={3} />
      </Field>
      <Button type="submit" loading={submitting}>
        <Trans id="journals.add" message="Add" />
      </Button>
    </Stack>
  );
}

/** The journals overview page (each entry is owned by its creator on the backend). */
export function JournalsList() {
  const journals = useJournals();
  return (
    <OverviewPage title={{ id: "journals.title", message: "Journals" }}>
      <ResourceList
        module="journals"
        resource={journals}
        renderCreate={() => <NewJournalForm onAdd={journals.add} />}
        itemLabel={(journal) => journal.title}
        renderItem={(journal) => <strong>{journal.title}</strong>}
      />
    </OverviewPage>
  );
}
