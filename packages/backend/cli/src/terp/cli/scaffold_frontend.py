"""Frontend files emitted by ``terp new module`` for a project with a web app."""

from terp.cli.scaffold_create_form import CREATE_FORM_TEST_TSX, CREATE_FORM_TSX
from terp.cli.scaffold_rules import RuleComments

_MODULE_TSX = """\
import { defineModuleManifest } from "@terpjs/contract";

import { __PASCAL__List } from "./__PASCAL__List";
import { moduleTitle } from "./title";

// Dropped in and auto-discovered by renderTerpApp's import.meta.glob — no registration.
export const manifest = defineModuleManifest({
  name: "__NAME__",
  routes: [{ path: "/__NAME__", view: "__PASCAL__List" }],
  nav: [{ label: moduleTitle, to: "/__NAME__" }],
});

export const views = { __PASCAL__List };
"""

_MODULE_TEST_TSX = """\
// What the rest of the app sees of this module: its address, its navigation entry, the view that
// opens there and its title. A route or an entry you add to ./module belongs here too.
import { expect, it } from "vitest";

import { __PASCAL__List } from "./__PASCAL__List";
import { manifest, views } from "./module";
import { moduleTitle } from "./title";

it("opens its list at /__NAME__, from an entry in the navigation", () => {
  expect(manifest).toMatchObject({
    name: "__NAME__",
    routes: [{ path: "/__NAME__", view: "__PASCAL__List" }],
    nav: [{ label: moduleTitle, to: "/__NAME__" }],
  });
  expect(views).toMatchObject({ __PASCAL__List });
});

it("has a title, under the key its translations use", () => {
  expect(moduleTitle.id).toBe("__NAME__.title");
  expect(moduleTitle.message).toMatch(/\\S/);
});
"""

_VIEW_TSX = """\
// The `__NAME__` module view — a starting point you own (real React, no hidden DSL). It composes
// the shared <ResourceList> so every module lists + creates the same way, with the write-gate
// applied for you. Wire it to YOUR endpoint once you've generated the typed client:
//
//   uv run terp openapi && npm --prefix frontend run generate   // -> src/api/schema.d.ts
//
//   import { unwrap, useResource, useTerpClient } from "@terpjs/react-core";
//   import type { paths, components } from "../../api/schema";
//   type __MODEL__Read = components["schemas"]["__MODEL__Read"];
//   const client = useTerpClient<paths>();
//   // Add clearOnReload: true to a useResource or useRecord source when a
//   // previous result should disappear until the next successful read.
//   const resource = useResource<__MODEL__Read, string>({
//     list: async () => unwrap(await client.GET("/api/v1/__NAME__/", {})),
//     create: async (name) => { unwrap(await client.POST("/api/v1/__NAME__/", { body: { name } })); },
//   });
//   // For one field, give <ResourceList> a localized createPlaceholder.
//   // For a custom form, import { __PASCAL__CreateForm } from "./__PASCAL__CreateForm"
//   // and pass this prop to <ResourceList>. Its write gate covers the form.
//   // The custom form uses mutate below, so its resource only needs list.
//   renderCreate={() => (
//     <__PASCAL__CreateForm
//       nameLabel={{ id: "__NAME__.field.name", message: "Name" }}
//       onCreate={(draft) => resource.mutate(async () => {
//         unwrap(await client.POST("/api/v1/__NAME__/", { body: draft }));
//       })}
//     />
//   )}
//
import { OverviewPage, ResourceList, useResource } from "@terpjs/react-core";

import { moduleTitle } from "./title";

export function __PASCAL__List() {
  // Placeholder until you wire the typed client above: an empty, read-only list (compiles pre-codegen).
  const resource = useResource<{ id: string; name: string }, string>({ list: async () => [] });
  return (
    <OverviewPage title={moduleTitle}>
      <ResourceList__GATE__
        resource={resource}__ITEM_LABEL__
        renderItem={(item) => <strong>{item.name}</strong>}
      />
    </OverviewPage>
  );
}
"""


_EDITOR_TS = """\
import { useVersionedEditor } from "@terpjs/react-core";

// Mount from renderActions for a loaded row. Pass the caller/tenant scope if it
// can change. Send the callback's pinned version in the typed PATCH body.
// On conflict or interruption, fetch the row and ask before discarding or
// rebasing. Offer only actions in the server's available_transitions field.
export function use__PASCAL__Editor<R extends {
  id: string; version: number; name: string; available_transitions?: readonly string[];
}>(
  row: R, scope: string,
) {
  const editor = useVersionedEditor(row, (value) => value.name, scope);
  // A draft stays dirty while a save runs and until an issue is resolved. After a save the row is
  // older than the editor's base until it is fetched again, and so are its transitions.
  const actions = editor.dirty || row.version !== editor.base.version
    ? [] : row.available_transitions ?? [];
  return { ...editor, actions };
}
"""


# The reviewed list commands replace the list test and keep this one (terp rules).
EDITOR_TEST_TSX = """\
it("keeps a dirty draft pinned during refresh", () => {
  const { result, rerender } = renderHook(
    (version) => use__PASCAL__Editor({
      id: "one", version, name: "Original", available_transitions: ["reviewed"],
    }, "scope"),
    { initialProps: 1 },
  );
  expect(result.current.actions).toEqual(["reviewed"]);
  act(() => result.current.setDraft("Edit"));
  rerender(2);
  expect(result.current.draft).toBe("Edit");
  expect(result.current.issue).toBe("conflict");
  expect(result.current.actions).toEqual([]);
});

it("offers the transitions of a saved, current row only", async () => {
  type Loaded = { id: string; version: number; name: string; available_transitions?: string[] };
  const row: Loaded = { id: "one", version: 1, name: "Original", available_transitions: ["reviewed"] };
  const { result, rerender } = renderHook(
    (current: Loaded) => use__PASCAL__Editor(current, "scope"), { initialProps: row },
  );
  expect(result.current.draft).toBe("Original");
  act(() => result.current.setDraft("Edit"));
  expect(result.current.actions).toEqual([]);
  const saved: Loaded = { id: "one", version: 2, name: "Edit", available_transitions: ["sent"] };
  await act(async () => { await result.current.save(async () => saved); });
  // The page still holds the row from before the save.
  expect(result.current.actions).toEqual([]);
  rerender(saved);
  expect(result.current.actions).toEqual(["sent"]);
  rerender({ id: "one", version: 3, name: "Edit" });
  expect(result.current.actions).toEqual([]);
});
"""

_VIEW_TEST_TSX = (
    """// The `__NAME__` module's first frontend test, written in the same breath as the view for
// the same reason the backend test package is (ADR 0119): a module whose default shape has
// no test owes a debt nobody mentioned, and until the vitest seam existed the frontend had
// nowhere to pay it. Run it with `npm --prefix frontend test`; `terp verify` runs it too.
//
// What belongs here is the logic between a type check and a browser -- branches, empty and
// error states, formatters, plural rules, a column definition. The Playwright suite in
// conformance/ still owns "does the whole app work against a real backend".
import { DEFAULT_STRINGS } from "@terpjs/react-core";
import { act, render, renderHook, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { __PASCAL__List } from "./__PASCAL__List";
import { use__PASCAL__Editor } from "./use__PASCAL__Editor";
import { moduleTitle } from "./title";

type Row = { id: string; name: string };

// The starter list has no data yet, so a test adds rows to what it returns. Once the typed
// client is wired, mock useTerpClient here instead and let it answer with the rows.
const added = vi.hoisted(() => ({ rows: [] as Row[] }));
vi.mock("@terpjs/react-core", async (load) => {
  const core = await load<typeof import("@terpjs/react-core")>();
  return {
    ...core,
    useResource: (source: { list: () => Promise<Row[]> }) =>
      core.useResource<Row>({ list: async () => [...(await source.list()), ...added.rows] }),
  };
});

"""
    + EDITOR_TEST_TSX
    + """
describe("__PASCAL__List", () => {
  beforeEach(() => {
    added.rows = [];
  });

  it("renders its page title", () => {
    const { container } = render(<__PASCAL__List />);
    expect(within(container).getByRole("heading", { name: moduleTitle.message })).toBeInTheDocument();
  });

  it("shows the empty state, and no rows, until the typed client is wired", async () => {
    const { container } = render(<__PASCAL__List />);
    const view = within(container);
    // Loading and an empty result share a container. Wait for the settled message.
    expect(await view.findByText(DEFAULT_STRINGS.emptyList)).toBeInTheDocument();
    expect(view.queryByRole("alert")).not.toBeInTheDocument();
    expect(container.querySelector('[data-terp="resource-list-items"]')).toBeNull();
  });

  it("shows each row by its name", async () => {
    added.rows = [{ id: "1", name: "First" }, { id: "2", name: "Second" }];
    const view = within(render(<__PASCAL__List />).container);
    expect(await view.findByText("First")).toBeInTheDocument();
    expect(view.getByText("Second")).toBeInTheDocument();
  });
});
"""
)


def list_gate(name: str, action: str, comments: RuleComments) -> str:
    """What a list says about who may write: its module, and the action where that is not the default."""
    if comments is RuleComments.RELEASE_054:
        return ""
    return f' module="{name}"' + (f' action="{action}"' if action != "write" else "")


def list_label(comments: RuleComments, existing: str | None = None) -> str:
    """Choose the spelling to render. Proposals still match the whole file exactly.

    Releases through 0.57 did not pass a name for initials. A list operation
    must keep their shape, including on a second invocation after the edit.
    """
    prop = " itemLabel={(item) => item.name}"
    if comments is RuleComments.RELEASE_054 or (existing is not None and prop not in existing):
        return ""
    return prop


def frontend_files(
    name: str, pascal: str, model: str, action: str = "write",
    comments: RuleComments = RuleComments.TODAY,
    *, existing_list: str | None = None,
) -> dict[str, str]:
    """Render the manifest, title, list view, editable create form and their tests.

    *action* is what the module's policy asks for a write.
    """
    # Field icons and list initials arrived together. When editing an older
    # scaffold, keep the exact create form its list was generated with.
    item_label = list_label(comments, existing_list)
    title = " ".join(word for word in name.split("_") if word).capitalize() or name
    return {
        "title.ts": f'export const moduleTitle = {{ id: "{name}.title", message: "{title}" }};\n',
        "module.tsx": _MODULE_TSX.replace("__PASCAL__", pascal).replace("__NAME__", name),
        "module.test.tsx": _MODULE_TEST_TSX.replace("__PASCAL__", pascal).replace(
            "__NAME__", name
        ),
        f"{pascal}CreateForm.tsx": CREATE_FORM_TSX.replace("__PASCAL__", pascal)
        .replace("__NAME_ICON__", ' icon="tag"' if item_label else ""),
        f"{pascal}CreateForm.test.tsx": CREATE_FORM_TEST_TSX.replace("__PASCAL__", pascal),
        f"use{pascal}Editor.ts": _EDITOR_TS.replace("__PASCAL__", pascal),
        f"{pascal}List.tsx": _VIEW_TSX.replace("__PASCAL__", pascal)
        .replace("__MODEL__", model)
        .replace("__GATE__", list_gate(name, action, comments))
        .replace("__ITEM_LABEL__", item_label)
        .replace("__NAME__", name),
        f"{pascal}List.test.tsx": _VIEW_TEST_TSX.replace("__PASCAL__", pascal).replace(
            "__NAME__", name
        ),
    }
