import {
  Alert, Button, Field, Input, Stack, Trans, unwrap, useAuth, useTerpClient, useVersionedEditor,
} from "@terpjs/react-core";
import type { paths, components } from "../../api/schema";

type Note = components["schemas"]["NoteRead"];

export function NoteEditor({ note, reload }: { note: Note; reload: () => Promise<void> }) {
  const client = useTerpClient<paths>();
  const caller = useAuth().currentUser();
  const edit = useVersionedEditor(note, (row) => row.title, caller?.id);

  async function save() {
    const confirmed = await edit.save(async (title, version, id) =>
      unwrap(await client.PATCH("/api/v1/notes/{note_id}", {
        params: { path: { note_id: id } }, body: { title, version },
      })),
    );
    if (confirmed) await reload();
  }

  return (
    <Stack>
      <Field label={{ id: "notes.rename", message: "Edit title" }} icon="tag">
        <Input value={edit.draft} maxLength={200} onChange={(e) => edit.setDraft(e.target.value)} />
      </Field>
      {edit.issue ? (
        <Stack>
          <Alert title={edit.issue === "conflict"
            ? { id: "notes.conflict", message: "This note changed. Check the latest title before editing again." }
            : { id: "notes.interrupted", message: "Save unconfirmed. Check the latest title before editing again." }}>
            {edit.latest.title}
          </Alert>
          <Button onClick={async () => {
            try {
              const response = await client.GET("/api/v1/notes/{note_id}", {
                params: { path: { note_id: note.id } },
              });
              if (response.data) edit.resolve(response.data, "discard");
            } catch {
              // Keep the draft and the retry block until a read succeeds.
            }
            await reload();
          }}>
            <Trans id="notes.discard" message="Discard draft and reload" />
          </Button>
        </Stack>
      ) : (
        <Stack>
          {!!edit.error && <Alert><Trans id="notes.failed" message="Title could not be saved" /></Alert>}
          <Button loading={edit.saving} disabled={!edit.dirty || !edit.draft.trim()} onClick={save}>
            <Trans id="notes.save" message="Save title" />
          </Button>
        </Stack>
      )}
    </Stack>
  );
}
