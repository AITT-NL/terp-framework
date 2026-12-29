// @vitest-environment jsdom
import { cleanup, render, screen } from "@testing-library/react";
import { cloneElement } from "react";
import { afterEach, describe, expect, it } from "vitest";

import { Field } from "../Field";
import { Combobox } from "./Combobox";
import { Input } from "./Input";
import { Select } from "./Select";
import { Textarea } from "./Textarea";

afterEach(cleanup);

const controls = [
  ["Input", <Input />],
  ["password input", <Input type="password" />],
  ["Select", <Select options={[{ value: "open", label: "Open" }]} />],
  ["Textarea", <Textarea />],
  ["Combobox", <Combobox options={[]} />],
] as const;

describe("Form control identifiers", () => {
  it.each(controls)("%s gives each unnamed control its own stable id", (_, control) => {
    const form = () => (
      <form>
        <Field label="First">{control}</Field>
        {cloneElement(control, { "aria-label": "Second", id: "", name: "" })}
      </form>
    );
    const { rerender } = render(form());
    const first = screen.getByLabelText("First");
    const second = screen.getByLabelText("Second");
    const id = first.id;
    expect(id).not.toBe("");
    expect(second.id).not.toBe("");
    expect(second.id).not.toBe(id);
    expect(document.getElementById(id)).toBe(first);
    expect(first).not.toHaveAttribute("name");
    expect(second).toHaveAttribute("name", "");

    rerender(form());
    expect(screen.getByLabelText("First").id).toBe(id);
  });

  it.each(controls)("%s respects caller identifiers as they change", (_, control) => {
    const { rerender } = render(cloneElement(control, { "aria-label": "Item", id: "item" }));
    expect(screen.getByLabelText("Item")).toHaveAttribute("id", "item");

    rerender(cloneElement(control, { "aria-label": "Item", name: "item" }));
    expect(screen.getByLabelText("Item")).toHaveAttribute("name", "item");
    expect(screen.getByLabelText("Item")).not.toHaveAttribute("id");

    rerender(cloneElement(control, { "aria-label": "Item", id: undefined }));
    expect(screen.getByLabelText("Item").id).not.toBe("");
  });
});
