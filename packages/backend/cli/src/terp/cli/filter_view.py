"""Typed list and component test for the stock name field."""

import json
import re

from terp.cli.proposal import _need
from terp.cli.scaffold_frontend import EDITOR_TEST_TSX

_COPY = {
    "en": (
        "Exact name",
        "Case and spaces must match.",
        "Use at most 200 characters.",
        "Matches",
    ),
    "nl": (
        "Exacte naam",
        "Hoofdletters en spaties moeten overeenkomen.",
        "Gebruik maximaal 200 tekens.",
        "Resultaten",
    ),
}
_KEYS = ("label", "hint", "length", "total")


def _messages(name, language):
    return {
        f"{name}.exactName.{key}": text
        for key, text in zip(_KEYS, _COPY[language], strict=True)
    }


def _unique_pairs(pairs):
    result = dict(pairs)
    _need(len(pairs) == len(result), "locale")
    return result


def catalog(name, source, *, messages_for=_messages):
    """Preserve existing translation formatting. Only seed an unambiguous target."""
    if source is None:
        return "en", None
    data = json.loads(source, object_pairs_hook=_unique_pairs)
    _need(isinstance(data, dict), "locale")
    language = data.get("sourceLocale")
    locales = data.get("locales")
    _need(
        isinstance(locales, dict)
        and isinstance(language, str)
        and language in locales
        and set(locales) <= _COPY.keys(),
        "locale",
    )
    if len(locales) == 1:
        return language, source
    (target,) = set(locales) - {language}
    entry = locales[target]
    _need(isinstance(entry, dict) and isinstance(entry.get("messages"), dict), "locale")
    texts = messages_for(name, target)
    messages = entry["messages"]
    # new module leaves the business-specific title for its owner to translate.
    # Don't promise a valid multilingual list if the title is still missing.
    title = messages.get(f"{name}.title")
    _need(isinstance(title, str) and title.strip(), "title")
    _need(
        all(
            isinstance(messages[key], str) and messages[key].strip()
            for key in messages.keys() & texts.keys()
        ),
        "locale",
    )
    new = {key: value for key, value in texts.items() if key not in messages}
    if not new:
        return language, source
    positions = list(re.finditer(r'"messages"\s*:\s*\{', source))
    _need(len(positions) == 1, "locale")
    offset = positions[0].end()
    block = (
        json.dumps(new, ensure_ascii=False, indent=2)[1:-1]
        .rstrip()
        .replace("\n", "\n      ")
    )
    result = source[:offset] + block + "," + source[offset:]
    messages.update(new)
    _need(json.loads(result) == data, "locale")
    return language, result


_VIEW = """\
import { useState } from "react";
import {
  Button, Field, Input, OverviewPage, ResourceList, Stack, Text,
  unwrap, useResource, useStrings, useTerpClient, useUiText,
} from "@terpjs/react-core";

import type { components, paths } from "../../api/schema";
import { moduleTitle } from "./title";

const limit = 20;
type Row = components["schemas"]["__MODEL__Read"];

export function __VIEW__() {
  const strings = useStrings();
  const t = useUiText();
  const [name, setName] = useState("");
  const [skip, setSkip] = useState(0);
  const tooLong = Array.from(name).length > 200;

  function filter(value: string) {
    setSkip(0);
    setName(value);
  }

  return (
    <OverviewPage title={moduleTitle}>
      <Stack gap={4}>
        <Stack direction="row" align="start" wrap>
          <Field label={__LABEL__} hint={__HINT__}
            error={tooLong ? t(__LENGTH__) : null}>
            <Input value={name} onChange={(event) => filter(event.target.value)} />
          </Field>
          <Button variant="secondary" disabled={!name} onClick={() => filter("")}>
            {strings.dataViewClearFilters}
          </Button>
        </Stack>
        {!tooLong && <Results name={name} skip={skip} setSkip={setSkip} />}
      </Stack>
    </OverviewPage>
  );
}

type PageProps = { name: string; skip: number; setSkip: (value: number) => void };

function Results({ name, skip, setSkip }: PageProps) {
  const client = useTerpClient<paths>();
  const strings = useStrings();
  const t = useUiText();
  const resource = useResource<Row, string>({
    list: async () => {
      const query = name === "" ? { skip, limit } : { skip, limit, name };
      return unwrap(await client.GET("/api/v1/__NAME__/", { params: { query } }));
    },
  }, [client, name, skip]);

  return (
    <>
      <ResourceList__GATE__ resource={resource}__ITEM_LABEL__ renderItem={(item) => <strong>{item.name}</strong>} />
      <Stack direction="row" align="center" wrap>
        <Button variant="secondary" disabled={skip === 0}
          onClick={() => setSkip(skip - limit)}>{strings.dataViewPreviousPage}</Button>
        <Text role="status">{resource.total !== undefined && <>{t(__TOTAL__)} {resource.total}</>}</Text>
        <Button variant="secondary" disabled={skip + limit >= (resource.total ?? 0)}
          onClick={() => setSkip(skip + limit)}>{strings.dataViewNextPage}</Button>
      </Stack>
    </>
  );
}
"""

_TEST = """\
import { DEFAULT_STRINGS, UiTextProvider } from "@terpjs/react-core";
import { act, fireEvent, render, renderHook, within } from "@testing-library/react";
import { expect, it, vi } from "vitest";

import { __VIEW__ } from "./__VIEW__";
import { use__PASCAL__Editor } from "./use__PASCAL__Editor";
import { moduleTitle } from "./title";

const client = vi.hoisted(() => ({ GET: vi.fn() }));
vi.mock("@terpjs/react-core", async (load) => ({
  ...await load<typeof import("@terpjs/react-core")>(), useTerpClient: () => client,
}));

function reply(total: number) {
  return { response: new Response(), data: { items: [{ id: "1", name: "Kit" }], total } };
}

it("sends the literal name, pages over the match count and clears the query", async () => {
  client.GET.mockResolvedValue(reply(40));
  const view = within(render(<__VIEW__ />).container);
  expect(view.getByRole("heading", { name: moduleTitle.message })).toBeInTheDocument();
  const previous = view.getByRole("button", { name: DEFAULT_STRINGS.dataViewPreviousPage });
  const next = view.getByRole("button", { name: DEFAULT_STRINGS.dataViewNextPage });
  const clear = view.getByRole("button", { name: DEFAULT_STRINGS.dataViewClearFilters });
  const field = view.getByRole("textbox", { name: "__LABEL_TEXT__" });
  expect(field).toHaveAccessibleDescription("__HINT_TEXT__");
  expect(view.getByRole("status")).toBeEmptyDOMElement();
  expect(next).toBeDisabled();
  expect(clear).toBeDisabled();

  const page = async (skip: number, name?: string) => {
    const query = name === undefined ? { skip, limit: 20 } : { name, skip, limit: 20 };
    expect(client.GET).toHaveBeenLastCalledWith("/api/v1/__NAME__/", { params: { query } });
    expect(await view.findByText("Kit")).toBeInTheDocument();
    expect(view.getByRole("status")).toHaveTextContent("__TOTAL_TEXT__ 40");
  };
  await page(0);
  expect(previous).toBeDisabled();
  expect(next).toBeEnabled();
  fireEvent.click(next);
  await page(20);
  expect(next).toBeDisabled();
  expect(previous).toBeEnabled();
  fireEvent.click(previous);
  await page(0);
  fireEvent.change(field, { target: { value: " Kit_% " } });
  await page(0, " Kit_% ");
  expect(clear).toBeEnabled();
  fireEvent.click(next);
  await page(20, " Kit_% ");
  fireEvent.click(clear);
  await page(0);
  expect(field).toHaveValue("");
  fireEvent.change(field, { target: { value: "x".repeat(200) } });
  await page(0, "x".repeat(200));
  const sent = client.GET.mock.calls.length;
  fireEvent.change(field, { target: { value: "x".repeat(201) } });
  expect(view.getByRole("alert")).toHaveTextContent("__LENGTH_TEXT__");
  expect(view.queryByText("Kit")).toBeNull();
  expect(client.GET).toHaveBeenCalledTimes(sent);
});

it("resolves all four labels by their catalog identifiers", async () => {
  client.GET.mockResolvedValue(reply(1));
  const view = within(render(
    <UiTextProvider resolveText={(text) => typeof text === "string" ? text : text.id}>
      <__VIEW__ />
    </UiTextProvider>,
  ).container);
  const field = view.getByRole("textbox", { name: "__NAME__.exactName.label" });
  expect(field).toHaveAccessibleDescription("__NAME__.exactName.hint");
  expect(await view.findByText("__NAME__.exactName.total 1")).toBeInTheDocument();
  fireEvent.change(field, { target: { value: "x".repeat(201) } });
  expect(view.getByRole("alert")).toHaveTextContent("__NAME__.exactName.length");
});
"""


def render(name, view, model, language, gate, item_label):
    def fill(source):
        return (
            source.replace("__NAME__", name)
            .replace("__VIEW__", view)
            .replace("__MODEL__", model)
            .replace("__GATE__", gate)
            .replace("__ITEM_LABEL__", item_label)
            .replace("__PASCAL__", view.removesuffix("List"))
        )

    result = fill(_VIEW)
    # Keep the scaffold's test of its editor hook, which this file used to hold.
    test = fill(_TEST + "\n" + EDITOR_TEST_TSX)
    for key, (identifier, text) in zip(
        _KEYS, _messages(name, language).items(), strict=True
    ):
        result = result.replace(
            f"__{key.upper()}__", f'{{ id: "{identifier}", message: "{text}" }}'
        )
        test = test.replace(f"__{key.upper()}_TEXT__", text)
    return result, test
