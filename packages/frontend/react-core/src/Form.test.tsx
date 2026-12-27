// @vitest-environment jsdom
/** Where the focus goes after a save that was refused, in every form that an app writes with `Stack as="form"`. */
import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { createPortal } from "react-dom";
import { useEffect, useState, useSyncExternalStore, type FormEvent, type ReactNode } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { Field } from "./Field";
import { FileUpload } from "./files";
import { Stack } from "./layout";
import { TerpProvider } from "./TerpProvider";
import { Button } from "./ui/Button";
import { Checkbox } from "./ui/Checkbox";
import { Combobox } from "./ui/Combobox";
import { DatePicker } from "./ui/DatePicker";
import { Input } from "./ui/Input";
import { RadioGroup } from "./ui/Radio";
import { Select } from "./ui/Select";
import { Switch } from "./ui/Switch";
import { Textarea } from "./ui/Textarea";

type Errors = Partial<Record<"name" | "email" | "password", string>>;

/** How an app tells that it is saving. Each of these is a form somebody has written. */
interface Habits {
  /** `onSubmit={onSubmit}` of an `async` function, or `onSubmit={() => void save()}`. */
  returnsItsPromise?: boolean;
  switchesItsButtonOff?: boolean;
  keepsOldErrors?: boolean;
  /** Its own idea of where the focus goes. */
  onRefused?: () => void;
}

/** Answer the save that is running. No errors means that it was saved, or refused without naming a field. */
let answer: (errors?: Errors) => Promise<void>;
/** Show other errors without a save, as a check while somebody types does. */
let show: (errors: Errors) => void;

function Account({ returnsItsPromise, switchesItsButtonOff, keepsOldErrors, onRefused }: Habits) {
  const [errors, setErrors] = useState<Errors>({});
  const [saving, setSaving] = useState(false);
  show = (others) => act(() => setErrors(others));
  async function save() {
    setSaving(true);
    if (!keepsOldErrors) setErrors({});
    let reply!: (errors: Errors) => void;
    const request = new Promise<Errors>((resolve) => { reply = resolve; });
    answer = (said = {}) => act(async () => reply(said));
    setErrors(await request);
    setSaving(false);
    onRefused?.();
  }
  return (
    <>
      <Stack as="form" id="account" onSubmit={(event: FormEvent) => {
        event.preventDefault();
        const saved = save();
        return returnsItsPromise ? saved : undefined;
      }}>
        {(["name", "email", "password"] as const).map((name) => (
          <Field key={name} label={name} error={errors[name]}><Input /></Field>
        ))}
      </Stack>
      <Button type="submit" form="account" disabled={saving && switchesItsButtonOff}>Save</Button>
      <Input aria-label="search" />
    </>
  );
}

const field = (name: string) => screen.getByLabelText(name);
const save = () => screen.getByRole("button", { name: "Save" });

/** Press a button as a browser does it: it has the focus first, and loses it when it is switched off. */
function press(button = save()) {
  button.focus();
  fireEvent.click(button);
  if ((button as HTMLButtonElement).disabled) button.blur();
}

/** Press Enter in *input*: the browser submits the form with its button and leaves the focus where it is. */
function pressEnterIn(input: HTMLElement) {
  act(() => input.focus());
  fireEvent.click(save());
}

afterEach(cleanup);

describe.each<[string, Habits]>([
  ["an app that does all of it", { returnsItsPromise: true, switchesItsButtonOff: true }],
  ["an app that only switches its button off", { switchesItsButtonOff: true }],
  ["an app that switches its button off and keeps the old errors while it saves", { switchesItsButtonOff: true, keepsOldErrors: true }],
  ["an app that never switches its button off and keeps the old errors", { returnsItsPromise: true, keepsOldErrors: true }],
  ["an app that says nothing at all while it saves", {}],
])("a refused save in %s", (_, habits) => {
  it("gives the focus to the first field with an error, once", async () => {
    render(<Account {...habits} />);
    press();
    await answer({ password: "too short", email: "already used" });
    expect(field("email")).toHaveFocus();

    // Again, and now another field is wrong. While it saves, an old error is no answer.
    press();
    expect(field("email")).not.toHaveFocus();
    await answer({ password: "too short" });
    expect(field("password")).toHaveFocus();
  });

  it("does so again when the same is still wrong", async () => {
    render(<Account {...habits} />);
    for (let time = 0; time < 2; time += 1) {
      press();
      await answer({ email: "already used" });
      expect(field("email")).toHaveFocus();
    }
  });

  it("does so after Enter in a field, and from the button outside the form", async () => {
    render(<Account {...habits} />);
    pressEnterIn(field("password"));
    await answer({ email: "already used" });
    expect(field("email")).toHaveFocus();
  });

  it.each(["name", "search"])("leaves somebody alone who went to %s in the meantime", async (name) => {
    render(<Account {...habits} />);
    press();
    field(name).focus();
    await answer({ email: "already used" });
    expect(field(name)).toHaveFocus();
  });

  it("leaves somebody alone who goes on typing where they pressed Enter", async () => {
    render(<Account {...habits} />);
    pressEnterIn(field("password"));
    fireEvent.input(field("password"), { target: { value: "longer" } });
    await answer({ email: "already used" });
    expect(field("password")).toHaveFocus();
  });

  it("gives the focus back to the button when no field is named", async () => {
    render(<Account {...habits} />);
    press();
    await answer();
    expect(save()).toHaveFocus();
  });

  it("does not call somebody back who left the field after Enter, also not later", async () => {
    render(<Account {...habits} />);
    pressEnterIn(field("password"));
    field("password").blur();
    await answer();
    expect(document.body).toHaveFocus();
    show({});
    expect(document.body).toHaveFocus();
  });
});

describe("an error that comes without a submit", () => {
  it("moves nothing when it comes after a good save, also when the person is still where they were", async () => {
    function Quick() {
      const [errors, setErrors] = useState<Errors>({});
      show = (others) => act(() => setErrors(others));
      return (
        <Stack as="form" onSubmit={async (event) => event.preventDefault()}>
          <Field label="name" error={errors.name}><Input /></Field>
          <Field label="email"><Input /></Field>
          <Button type="submit">Save</Button>
        </Stack>
      );
    }
    render(<Quick />);
    await act(async () => pressEnterIn(field("email")));
    show({ name: "used by somebody else now" });
    expect(field("email")).toHaveFocus();
  });

  // The next two in an app that shows nothing of its save, so the form cannot see that it has ended.
  it("does not move the focus a second time", async () => {
    render(<Account />);
    pressEnterIn(field("email"));
    await answer({ email: "already used" });
    expect(field("email")).toHaveFocus();
    show({ email: "already used", name: "missing" });
    expect(field("email")).toHaveFocus();
  });

  it("does not take somebody away who came back to the button", async () => {
    render(<Account />);
    press();
    await answer();
    field("name").focus();
    save().focus();
    show({ name: "missing" });
    expect(save()).toHaveFocus();
  });
});

describe("an app that goes on with something after it showed the answer", () => {
  let finish: () => Promise<void>;
  function Slow({ told }: { told: Errors }) {
    const [errors, setErrors] = useState<Errors>({ email: "already used" });
    return (
      <Stack as="form" onSubmit={async (event) => {
        event.preventDefault();
        setErrors(told);
        await new Promise<void>((resolve) => { finish = () => act(async () => resolve()); });
      }}>
        {(["email", "password"] as const).map((name) => <Field key={name} label={name} error={errors[name]}><Input /></Field>)}
        <Button type="submit">Save</Button>
      </Stack>
    );
  }

  it("does not wait for it when another field is wrong", async () => {
    render(<Slow told={{ password: "too short" }} />);
    press();
    expect(field("password")).toHaveFocus();
    await finish();
  });

  it("knows only then that the same is still wrong", async () => {
    render(<Slow told={{ email: "already used" }} />);
    press();
    expect(save()).toHaveFocus();
    await finish();
    expect(field("email")).toHaveFocus();
  });
});

it("finds the error that an app takes over in an effect, after its button is on again", async () => {
  let refuse!: () => void;
  function Late() {
    const [{ saving, reason }, setState] = useState<{ saving: boolean; reason?: string }>({ saving: false });
    const [error, setError] = useState<string>();
    useEffect(() => setError(reason), [reason]);
    return (
      <Stack as="form" onSubmit={(event) => {
        event.preventDefault();
        setState({ saving: true });
        refuse = () => setState({ saving: false, reason: "already used" });
      }}>
        <Field label="email" error={error}><Input /></Field>
        <Button type="submit" disabled={saving}>Save</Button>
      </Stack>
    );
  }
  render(<Late />);
  press();
  await act(async () => refuse());
  expect(field("email")).toHaveFocus();
});

it("still finds the answer when an app shows its old errors and nothing of its save", async () => {
  render(<Account keepsOldErrors />);
  press();
  await answer({ email: "already used" });
  press();
  await answer({ password: "too short" });
  expect(field("password")).toHaveFocus();
});

it.each(["in front", "in the background"])("leaves the focus where the app puts it, with the window %s", async (window) => {
  // A browser sends no event of a focus that moves in a window that somebody is not in.
  const silence = (event: Event) => event.stopImmediatePropagation();
  if (window === "in the background") document.addEventListener("focusin", silence, { capture: true });
  render(<Account switchesItsButtonOff returnsItsPromise onRefused={() => field("password").focus()} />);
  press();
  await answer({ email: "already used", password: "too short" });
  document.removeEventListener("focusin", silence, { capture: true });
  expect(field("password")).toHaveFocus();
});

describe("a form that is checked in the browser", () => {
  function Checked({ whileTyping = false }) {
    const [name, setName] = useState("");
    const [error, setError] = useState<string>();
    return (
      <Stack as="form" onSubmit={(event) => { event.preventDefault(); setError(name === "" ? "Enter a name" : undefined); }}>
        <Input aria-label="note" onChange={() => { if (whileTyping) setError("Enter a name"); }} />
        <Field label="name" error={error}><Input value={name} onChange={(event) => setName(event.target.value)} /></Field>
        <Button type="submit">Save</Button>
      </Stack>
    );
  }

  it("gives the focus to the error at once, each time", () => {
    render(<Checked />);
    press();
    expect(field("name")).toHaveFocus();
    press();
    expect(field("name")).toHaveFocus();
  });

  it("does nothing for an error that comes while somebody types, also after a submit", () => {
    render(<Checked whileTyping />);
    fireEvent.change(field("name"), { target: { value: "Ann" } });
    press();
    field("note").focus();
    fireEvent.change(field("note"), { target: { value: "x" } });
    expect(screen.getByText("Enter a name")).toBeInTheDocument();
    expect(field("note")).toHaveFocus();
  });
});

it("finds the error of a field that renders itself, without the form around it", () => {
  let error: string | undefined;
  let tell = () => {};
  const subscribe = (listener: () => void) => { tell = listener; return () => {}; };
  function Own() {
    return <Field label="email" error={useSyncExternalStore(subscribe, () => error)}><Input /></Field>;
  }
  render(<Stack as="form" onSubmit={(event) => event.preventDefault()}><Own /><Button type="submit">Save</Button></Stack>);
  press();
  act(() => { error = "already used"; tell(); });
  return vi.waitFor(() => expect(field("email")).toHaveFocus());
});

const twoOptions = [{ value: "a", label: "A" }, { value: "b", label: "B" }];
const kinds: [string, (error?: string) => ReactNode, () => HTMLElement][] = [
  ["Textarea", (error) => <Field label="it" error={error}><Textarea /></Field>, () => field("it")],
  ["Select", (error) => <Field label="it" error={error}><Select options={twoOptions} /></Field>, () => field("it")],
  ["Combobox", (error) => <Field label="it" error={error}><Combobox options={twoOptions} /></Field>, () => screen.getByRole("combobox")],
  ["DatePicker", (error) => <Field label="it" error={error}><DatePicker /></Field>, () => screen.getByRole("button", { name: /^it/ })],
  ["Checkbox", (error) => <Checkbox label="it" error={error} />, () => field("it")],
  ["Switch", (error) => <Switch label="it" error={error} />, () => field("it")],
  ["RadioGroup without a choice", (error) => <RadioGroup label="it" options={twoOptions} error={error} />, () => field("A")],
  ["RadioGroup with a choice", (error) => <RadioGroup label="it" options={twoOptions} defaultValue="b" error={error} />, () => field("B")],
  ["FileUpload", (error) => <Field label="it" error={error}><FileUpload /></Field>, () => screen.getByRole("button", { name: "Upload file" })],
];

it.each(kinds)("gives the focus to a %s", (_, control, target) => {
  function Any() {
    const [error, setError] = useState<string>();
    return (
      <Stack as="form" onSubmit={(event) => { event.preventDefault(); setError("not this one"); }}>
        {control(error)}
        <Button type="submit">Save</Button>
      </Stack>
    );
  }
  render(<TerpProvider baseUrl="https://api.test"><Any /></TerpProvider>);
  press();
  expect(target()).toHaveFocus();
});

describe("a Combobox", () => {
  const isAt = (name: string) => {
    expect(screen.getByRole("combobox")).toHaveAttribute("aria-activedescendant", screen.getByRole("option", { name }).id);
  };

  it("does not open its list over its error, but does so for a click or a key, at what was chosen", () => {
    const options = [...twoOptions, { value: "c", label: "C" }];
    render(<Stack as="form" onSubmit={(event) => event.preventDefault()}>
      <Field label="it" error="not this one"><Combobox options={options} defaultValue="b" /></Field><Button type="submit">Save</Button>
    </Stack>);
    fireEvent.click(save());
    const box = screen.getByRole("combobox");
    expect(box).toHaveFocus();
    expect(screen.queryByRole("listbox")).toBeNull();
    fireEvent.click(box);
    isAt("B");
    fireEvent.keyDown(box, { key: "Escape" });
    fireEvent.keyDown(box, { key: "ArrowDown" });
    isAt("C");
  });

  function Two({ children }: { children: ReactNode }) {
    const [error, setError] = useState<string>();
    show = (others) => act(() => setError(others.name));
    return (
      <Stack as="form" onSubmit={(event) => event.preventDefault()}>
        <Field label="name" error={error}><Input /></Field>
        {children}
        <Button type="submit">Save</Button>
      </Stack>
    );
  }

  it("keeps the focus of somebody who opened its list while it saves, also after the choice", async () => {
    render(<Two><Combobox aria-label="it" options={twoOptions} /></Two>);
    const box = screen.getByRole("combobox");
    box.focus();
    fireEvent.keyDown(box, { key: "Escape" });
    fireEvent.click(save());
    await act(async () => fireEvent.click(box));
    fireEvent.click(screen.getByRole("option", { name: "B" }));
    show({ name: "already used" });
    expect(box).toHaveFocus();
  });

  it("loses it when its list was open before Enter, because nothing was found", () => {
    render(<Two><Combobox aria-label="it" options={[]} /></Two>);
    pressEnterIn(screen.getByRole("combobox"));
    show({ name: "already used" });
    expect(field("name")).toHaveFocus();
  });
});

it("leaves the form alone when another form in a popover of it is sent", () => {
  render(<Stack as="form"><Input aria-label="it" aria-invalid />
    {createPortal(<form onSubmit={(event) => event.preventDefault()}><Button type="submit">Save</Button></form>, document.body)}
  </Stack>);
  press();
  expect(save()).toHaveFocus();
});

it("does nothing for a Stack that is no form", () => {
  render(<Stack onSubmit={(event) => event.preventDefault()}><form><Input aria-label="it" aria-invalid /><Button type="submit">Save</Button></form></Stack>);
  press();
  expect(save()).toHaveFocus();
});
