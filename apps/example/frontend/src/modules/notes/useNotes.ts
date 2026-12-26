import { unwrap, useResource, useTerpClient } from "@terpjs/react-core";
import type { Resource } from "@terpjs/react-core";
import type { paths, components } from "../../api/schema";

type NoteRead = components["schemas"]["NoteRead"];

/**
 * The notes data hook: lists notes and creates one from a title, over the app's own typed contract
 * client. A view calls `useNotes()` and renders `items` / calls `create` — the fetching, loading and
 * error state live here (via `useResource`), not in the view.
 *
 * A saved note is shown at once. The API gives the oldest note first, so a new one is last, when
 * this page holds every note and has room for one more. Otherwise the next read shows where it is.
 */
export function useNotes(): Resource<NoteRead, string> {
  const client = useTerpClient<paths>();
  return useResource<NoteRead, string>({
    list: async () => unwrap(await client.GET("/api/v1/notes/", {})),
    create: async (title) =>
      unwrap(await client.POST("/api/v1/notes/", { body: { title, body: "" } })),
    placeCreated: (saved, { items, total, limit = 0 }) =>
      items.length === total && total < limit ? [...items, saved] : undefined,
  });
}
