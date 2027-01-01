import {
  Button,
  Field,
  Input,
  OverviewPage,
  ResourceList,
  Select,
  Stack,
  Trans,
  useCreateDraft,
} from "@terpjs/react-core";
import type { FormEvent } from "react";

import type { SelectOption } from "@terpjs/react-core";

import { useTasks } from "./useTasks";

/** The task lifecycle, as a closed set — the thing the Select is checked against. */
type TaskStatus = "open" | "doing" | "done";

/**
 * The status choices as data.
 *
 * Typed `SelectOption<TaskStatus>[]`, which is what makes the list and the state agree: a
 * fourth row spelled "dong" is a typecheck error here rather than an option the app can
 * select and the backend rejects. Before `Select` took an options list this was three
 * hand-written `<option>` elements plus `setStatus(event.target.value)` — the value arriving
 * as a bare `string`, so nothing connected the markup to the union at all.
 */
const TASK_STATUSES: SelectOption<TaskStatus>[] = [
  { value: "open", label: { id: "tasks.status.open", message: "Open" } },
  { value: "doing", label: { id: "tasks.status.doing", message: "Doing" } },
  { value: "done", label: { id: "tasks.status.done", message: "Done" } },
];

/** A multi-field create form (title + status), composed from the shared form primitives. */
function NewTaskForm({ onAdd }: { onAdd: (title: string, status: string) => Promise<void> }) {
  const { draft, setDraft, submitting, submit } = useCreateDraft<{ title: string; status: TaskStatus }>({ title: "", status: "open" });

  async function onSubmit(event: FormEvent) {
    event.preventDefault();
    if (!draft.title.trim()) return;
    try {
      await submit((value) => onAdd(value.title, value.status));
    } catch {
      // Surfaced via the resource error (rendered by ResourceList); keep the draft to retry.
    }
  }

  return (
    <Stack as="form" onSubmit={onSubmit}>
      <Field label={{ id: "tasks.field.title", message: "Title" }} icon="tag">
        <Input value={draft.title} onChange={(event) => setDraft({ ...draft, title: event.target.value })} />
      </Field>
      <Field label={{ id: "tasks.field.status", message: "Status" }} icon="check">
        <Select options={TASK_STATUSES} value={draft.status} onValueChange={(status) => setDraft({ ...draft, status })} />
      </Field>
      <Button type="submit" loading={submitting}>
        <Trans id="tasks.add" message="Add" />
      </Button>
    </Stack>
  );
}

/** The tasks overview page: list, create, and soft-delete — the soft-delete trait made visible. */
export function TasksList() {
  const tasks = useTasks();
  return (
    <OverviewPage title={{ id: "tasks.title", message: "Tasks" }}>
      <ResourceList
        module="tasks"
        resource={tasks}
        renderCreate={() => <NewTaskForm onAdd={tasks.add} />}
        itemLabel={(task) => task.title}
        renderItem={(task) => (
          <>
            <strong>{task.title}</strong> — {task.status}
          </>
        )}
        renderActions={(task) => (
          <Button
            variant="secondary"
            onClick={() => {
              void tasks.remove(task.id).catch(() => undefined);
            }}
          >
            <Trans id="tasks.delete" message="Delete" />
          </Button>
        )}
      />
    </OverviewPage>
  );
}
