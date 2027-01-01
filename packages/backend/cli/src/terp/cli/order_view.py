"""Generate typed, permission-aware create, list and update surfaces."""

import json

from terp.cli.scaffold_frontend import EDITOR_TEST_TSX

_COPY = {
    "en": ("Name", "Order number", "Save", "At most 64 characters."),
    "nl": ("Naam", "Ordernummer", "Opslaan", "Maximaal 64 tekens."),
}
_KEYS = ("name", "number", "save", "limit")


def messages(name, language):
    return {
        f"{name}.order.{key}": text
        for key, text in zip(_KEYS, _COPY[language], strict=True)
    }


_LIST = """\
import { useState } from "react";
import {
  Button, Field, Input, OverviewPage, ResourceList, Stack, Text, unwrap, useCan,
  useResource, useStrings, useTerpClient, useUiText,
} from "@terpjs/react-core";

import type { components, paths } from "../../api/schema";
import { __VIEW__CreateForm } from "./__VIEW__CreateForm";
import { moduleTitle } from "./title";

type Row = components["schemas"]["__MODEL__Read"];
const limit = 20;

function Editor({ row, save }: { row: Row; save: (number: string | null) => Promise<void> }) {
  const t = useUiText();
  const [value, setValue] = useState(row.order_number ?? "");
  const [busy, setBusy] = useState(false);
  const invalid = Array.from(value).length > 64;
  async function submit() {
    setBusy(true);
    try {
      await save(value || null);
    } catch {
      // The list reports the failure and the draft remains available for retry.
    } finally {
      setBusy(false);
    }
  }
  return (
    <Stack direction="row" align="start">
      <Field label={__NUMBER__} error={invalid ? t(__LIMIT__) : null}>
        <Input disabled={busy} value={value} onChange={(e) => setValue(e.target.value)} />
      </Field>
      <Button disabled={invalid || value === (row.order_number ?? "")}
        loading={busy} onClick={submit}>{t(__SAVE__)}</Button>
    </Stack>
  );
}

export function __VIEW__List() {
  const client = useTerpClient<paths>();
  const write = useCan("write", "__MODULE__");
  const strings = useStrings();
  const [skip, setSkip] = useState(0);
  const resource = useResource<Row, string>({
    list: async () => unwrap(await client.GET("/api/v1/__MODULE__/", { params: { query: { skip, limit } } })),
  }, [client, skip]);

  return (
    <OverviewPage title={moduleTitle}>
      <Stack gap={4}>
        {write && <__VIEW__CreateForm nameLabel={__NAME__} onCreate={(draft) =>
          resource.mutate(async () => {
            unwrap(await client.POST("/api/v1/__MODULE__/", {
              body: { name: draft.name, order_number: draft.order_number || null },
            }));
          })}
        />}
        <ResourceList__GATE__ resource={resource}__ITEM_LABEL__ renderItem={(item) => (
          <Stack>
            <strong>{item.name}</strong>
            {write ? <Editor key={item.version} row={item} save={(number) =>
              resource.mutate(async () => {
                unwrap(await client.PATCH("/api/v1/__MODULE__/{item_id}", {
                  params: { path: { item_id: item.id } },
                  body: { order_number: number, version: item.version },
                }));
              })}
            /> : <Text>{item.order_number}</Text>}
          </Stack>
        )} />
        <Stack direction="row" wrap>
          <Button disabled={skip === 0} onClick={() => setSkip(skip - limit)}>
            {strings.dataViewPreviousPage}
          </Button>
          <Button disabled={skip + limit >= (resource.total ?? 0)} onClick={() => setSkip(skip + limit)}>
            {strings.dataViewNextPage}
          </Button>
        </Stack>
      </Stack>
    </OverviewPage>
  );
}
"""

_TEST = """\
import { DEFAULT_STRINGS, UiTextProvider } from "@terpjs/react-core";
import { act, fireEvent, render, renderHook, waitFor, within } from "@testing-library/react";
import { expect, it, vi } from "vitest";

import { __VIEW__List } from "./__VIEW__List";
import { use__VIEW__Editor } from "./use__VIEW__Editor";

const client = vi.hoisted(() => ({ GET: vi.fn(), POST: vi.fn(), PATCH: vi.fn(), can: vi.fn() }));
vi.mock("@terpjs/react-core", async (load) => ({
  ...await load<typeof import("@terpjs/react-core")>(), useTerpClient: () => client, useCan: client.can,
}));

function reply(number: string | null, version: number, total = 20) {
  const row = { id: "123", name: "Kit", version, order_number: number };
  return { response: new Response(), data: { items: [row], total } };
}

it("sends a versioned edit, clears explicitly, and keeps a failed draft", async () => {
  client.can.mockReturnValue(true);
  client.GET.mockResolvedValue(reply(null, 3));
  client.PATCH.mockRejectedValueOnce(new Error("Busy")).mockResolvedValue(reply("0009", 4));
  const view = within(render(<__VIEW__List />).container);
  const row = within((await view.findByText("Kit")).closest("li")!);
  expect(row.getByText("Kit")).toBeInTheDocument();
  const field = row.getByRole("textbox", { name: "__NUMBER_TEXT__" });
  const button = row.getByRole("button", { name: "__SAVE_TEXT__" });
  expect(button).toBeDisabled();
  expect(field).toHaveValue("");
  fireEvent.change(field, { target: { value: "x".repeat(65) } });
  expect(button).toBeDisabled();
  expect(row.getByText("__LIMIT_TEXT__")).toBeInTheDocument();
  fireEvent.change(field, { target: { value: "x".repeat(64) } });
  expect(button).toBeEnabled();
  expect(row.queryByText("__LIMIT_TEXT__")).toBeNull();
  fireEvent.change(field, { target: { value: "0009" } });
  fireEvent.click(button);
  expect(field).toBeDisabled();
  await view.findByRole("alert");
  expect(field).toHaveValue("0009");
  expect(field).toBeEnabled();
  client.GET.mockResolvedValue(reply("0009", 4));
  fireEvent.click(button);
  await waitFor(() => expect(field).not.toBeInTheDocument());
  expect(client.PATCH).toHaveBeenLastCalledWith("/api/v1/__MODULE__/{item_id}", {
    params: { path: { item_id: "123" } }, body: { order_number: "0009", version: 3 },
  });
  const refreshed = row.getByRole("textbox");
  expect(refreshed).toHaveValue("0009");
  expect(row.getByRole("button")).toBeDisabled();
  fireEvent.change(refreshed, { target: { value: "" } });
  client.GET.mockResolvedValue(reply(null, 5));
  fireEvent.click(row.getByRole("button"));
  await waitFor(() => expect(refreshed).not.toBeInTheDocument());
  expect(client.PATCH).toHaveBeenLastCalledWith("/api/v1/__MODULE__/{item_id}", {
    params: { path: { item_id: "123" } }, body: { order_number: null, version: 4 },
  });
  expect(row.getByRole("textbox")).toHaveValue("");
});

it("creates with or without a number and pages the list", async () => {
  client.can.mockReturnValue(true);
  client.GET.mockResolvedValue(reply("0008", 2, 21));
  client.POST.mockResolvedValue(reply("0008", 2));
  const view = within(render(<__VIEW__List />).container);
  await view.findByText("Kit");
  expect(client.can).toHaveBeenCalledWith("write", "__MODULE__");
  const name = view.getByRole("textbox", { name: "__NAME_TEXT__" });
  const number = view.getAllByRole("textbox", { name: "__NUMBER_TEXT__" })[0];
  const add = view.getByRole("button", { name: DEFAULT_STRINGS.add });
  fireEvent.change(name, { target: { value: "  " } });
  fireEvent.submit(name.closest("form")!);
  expect(client.POST).not.toHaveBeenCalled();
  fireEvent.change(number, { target: { value: "a".repeat(65) } });
  expect(view.getByText("__LIMIT_TEXT__")).toBeInTheDocument();
  fireEvent.change(name, { target: { value: "Kit" } });
  fireEvent.submit(name.closest("form")!);
  expect(client.POST).not.toHaveBeenCalled();
  fireEvent.change(number, { target: { value: "a".repeat(64) } });
  expect(view.queryByText("__LIMIT_TEXT__")).toBeNull();
  for (const value of ["0008", ""]) {
    fireEvent.change(name, { target: { value: "Kit" } });
    fireEvent.change(number, { target: { value } });
    fireEvent.click(add);
    await waitFor(() => expect(name).toHaveValue(""));
    expect(client.POST).toHaveBeenLastCalledWith("/api/v1/__MODULE__/", {
      body: { name: "Kit", order_number: value || null },
    });
  }
  const next = view.getByRole("button", { name: DEFAULT_STRINGS.dataViewNextPage });
  const prev = view.getByRole("button", { name: DEFAULT_STRINGS.dataViewPreviousPage });
  expect(prev).toBeDisabled();
  expect(next).toBeEnabled();
  fireEvent.click(next);
  await waitFor(() => expect(client.GET).toHaveBeenLastCalledWith("/api/v1/__MODULE__/",
    { params: { query: { skip: 20, limit: 20 } } }));
  expect(next).toBeDisabled();
  fireEvent.click(prev);
  await waitFor(() => expect(client.GET).toHaveBeenLastCalledWith("/api/v1/__MODULE__/",
    { params: { query: { skip: 0, limit: 20 } } }));
});

it("resolves the create and edit labels and errors through the catalog", async () => {
  client.can.mockReturnValue(true);
  client.GET.mockResolvedValue(reply("0009", 1));
  const view = within(render(
    <UiTextProvider resolveText={(text) => typeof text === "string" ? text : text.id}>
      <__VIEW__List />
    </UiTextProvider>,
  ).container);
  await view.findByText("Kit");
  expect(view.getByRole("textbox", { name: "__MODULE__.order.name" })).toBeEnabled();
  expect(view.getByRole("button", { name: "__MODULE__.order.save" })).toBeDisabled();
  const fields = view.getAllByRole("textbox", { name: "__MODULE__.order.number" });
  expect(fields).toHaveLength(2);
  for (const field of fields) fireEvent.change(field, { target: { value: "x".repeat(65) } });
  expect(view.getAllByText("__MODULE__.order.limit")).toHaveLength(2);
});

it("shows the number without write controls for a viewer", async () => {
  client.can.mockReturnValue(false);
  client.GET.mockResolvedValue(reply("0007", 1));
  const view = within(render(<__VIEW__List />).container);
  await view.findByText("0007");
  expect(view.queryByRole("textbox")).toBeNull();
  expect(view.getByRole("button", { name: DEFAULT_STRINGS.dataViewNextPage })).toBeDisabled();
});
"""


def render(name, model, pascal, language, stock, gate, item_label):
    form = (
        stock[pascal + "CreateForm.tsx"]
        .replace("useCreateDraft, useStrings", "useCreateDraft, useStrings, useUiText")
        .replace(
            "type Draft = { name: string };",
            "type Draft = { name: string; order_number: string };",
        )
        .replace('{ name: "" }', '{ name: "", order_number: "" }')
        .replace(
            "  const strings = useStrings();",
            """  const strings = useStrings();
  const t = useUiText();
  const invalid = Array.from(draft.order_number).length > 64;""",
        )
        .replace("if (!draft.name.trim())", "if (invalid || !draft.name.trim())")
        .replace(
            '      <Button type="submit"',
            """      <Field label={__NUMBER__} error={invalid ? t(__LIMIT__) : null}>
        <Input
          value={draft.order_number}
          onChange={(e) => setDraft({ ...draft, order_number: e.target.value })}
        />
      </Field>
      <Button disabled={invalid} type=\"submit\"""",
        )
    )
    tests = stock[pascal + "CreateForm.test.tsx"]
    for value in ("First", "Retry me"):
        tests = tests.replace(
            '{ name: "' + value + '" }', '{ name: "' + value + '", order_number: "" }'
        )

    def fill(source):
        source = (
            source.replace("__VIEW__", pascal)
            .replace("__MODEL__", model)
            .replace("__GATE__", gate)
            .replace("__ITEM_LABEL__", item_label)
            .replace("__MODULE__", name)
        )
        for key, (identifier, text) in zip(
            _KEYS, messages(name, language).items(), strict=True
        ):
            ui = f'{{ id: "{identifier}", message: "{text}" }}'
            source = source.replace(f"__{key.upper()}__", ui)
            source = source.replace(
                f"__{key.upper()}_TEXT__", json.dumps(text, ensure_ascii=False)[1:-1]
            )
        return source

    # Keep the scaffold's test of its editor hook, which the list test used to hold.
    editor = EDITOR_TEST_TSX.replace("__PASCAL__", "__VIEW__")
    return fill(form), tests, fill(_LIST), fill(_TEST + "\n" + editor)
