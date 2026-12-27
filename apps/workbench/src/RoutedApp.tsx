import { StrictMode, useEffect, useState } from "react";
import type { ComponentType } from "react";
import { RouterProvider } from "@tanstack/react-router";
import {
  Alert, Button, Combobox, DetailPage, Field, FormPage, HubCard, HubPage, Input, Link, OverviewPage, Page, RadioGroup, RequireAuth, Stack, Tabs,
  TerpProvider, Text, Textarea, ToastProvider, buildAppRouter, useCreateDraft, useRouteParam, useTerpNavigate,
} from "@terpjs/react-core";

/**
 * A small app behind `?app`, with the router and the real addresses of the browser. The specimens have
 * neither, and where the focus goes when a person opens another page cannot be seen without them.
 * No address can be loaded again: open `/?app` anew.
 */
const orders = ["Order 1001", "Order 1002", "Order 1003"];
const parents = [{ label: "Orders", to: "/orders" }];
const step = (index: number) => orders[index] === undefined ? undefined : { label: orders[index], to: `/orders/${index}` };

/** The name of an order, which comes later than its page. Another *round* reads it again. */
function useOrder(index: number, round: number): string | null {
  const [loaded, setLoaded] = useState<{ index: number; round: number; name: string | null } | null>(null);
  useEffect(() => {
    const timer = setTimeout(() => setLoaded({ index, round, name: orders[index] ?? null }), 150);
    return () => clearTimeout(timer);
  }, [index, round]);
  // Never the name of the order before, which the page would show at the address of this one.
  return loaded?.index === index && loaded.round === round ? loaded.name : null;
}

const parts = ["Customer", "Reference", "Street", "Number", "Postcode", "City", "Country", "Telephone", "Packing", "Weight", "Remark"];
const ways = ["Pick up", "Bring"].map((label) => ({ value: label, label }));
const shelves = Array.from({ length: 40 }, (_, index) => ({ value: `${index}`, label: `Shelf ${index + 1}` }));

/**
 * A form that is longer than the screen, and so is each of its last two fields.
 * `window.answer("Street")` refuses what is saved because of that field, and any other reason
 * stands above the form.
 */
function NewOrder() {
  const { draft, setDraft, unsaved, submitting, submit } = useCreateDraft<Record<string, string>>({});
  const [problem, setProblem] = useState<string>();
  const errorOf = (name: string) => problem === name ? `${name} is not right.` : undefined;
  const save = () => new Promise<void>((saved, refuse) => {
    window.answer = (refusal) => refusal === undefined ? saved() : refuse(new Error(refusal));
  });
  return (
    <FormPage title="New order" parents={[]} unsaved={unsaved} saving={submitting} actions={<Button type="submit" form="new-order" loading={submitting}>Save</Button>}>
      <Stack as="form" id="new-order" gap={4} onSubmit={async (event) => {
        event.preventDefault();
        setProblem(undefined);
        await submit(save).catch((error: Error) => setProblem(error.message));
      }}>
        {problem === "It is Sunday." && <Alert tone="danger">{problem}</Alert>}
        {parts.map((name) => (
          <Field key={name} label={name} error={errorOf(name)}>
            <Input value={draft[name] ?? ""} onChange={(event) => setDraft({ ...draft, [name]: event.target.value })} />
          </Field>
        ))}
        <Field label="Shop" error={errorOf("Shop")}><Combobox options={ways} /></Field>
        <RadioGroup label="Delivery" options={ways} error={errorOf("Delivery")} />
        <RadioGroup label="Place" options={shelves} error={errorOf("Place")} />
        <Field label="Notes" error={errorOf("Notes")}><Textarea rows={50} /></Field>
      </Stack>
    </FormPage>
  );
}

const views: Record<string, ComponentType> = {
  Home: () => <HubPage title="Home"><HubCard to="/orders" title="All orders" description="Find an order." /></HubPage>,
  Orders: () => {
    const navigate = useTerpNavigate();
    return (
      <OverviewPage title="Orders" actions={<Button onClick={() => void navigate({ to: "/orders", search: { status: "open" } })}>Only open orders</Button>}>
        <Stack gap={8}>
          {Array.from({ length: 30 }, (_, row) => <Text key={row}>Row {row + 1}: <Link to={`/orders/${row % 3}`}>{orders[row % 3]}</Link></Text>)}
        </Stack>
      </OverviewPage>
    );
  },
  Order: () => {
    const index = Number(useRouteParam("order"));
    const [round, setRound] = useState(0);
    const name = useOrder(index, round);
    return (
      <DetailPage title={name} isLoading={name === null} parents={parents} sequence={{ label: "Orders", previous: step(index - 1), next: step(index + 1) }}>
        <Text>What was ordered.</Text>
        <Button onClick={() => setRound(round + 1)}>Confirm the order</Button>
      </DetailPage>
    );
  },
  Settings: () => {
    const navigate = useTerpNavigate();
    return (
      <Page title="Preferences">
        <Tabs label="Preferences" value={useRouteParam("part")} onChange={(part) => void navigate({ to: "/preferences/:part", params: { part } })}
          tabs={["mail", "print"].map((value) => ({ value, label: value === "mail" ? "Mail" : "Print", content: <Text>Choices.</Text> }))} />
      </Page>
    );
  },
  NewOrder,
  Find: () => <Page title="Find an order"><Input autoFocus aria-label="Order number" /></Page>,
};

const router = () => buildAppRouter([{
  name: "orders",
  routes: [
    { path: "/", view: "Home" },
    { path: "/orders", view: "Orders", search: ["status"] },
    { path: "/orders/:order", view: "Order", params: { order: "integer" } },
    { path: "/preferences/:part", view: "Settings", params: { part: "slug" } },
    { path: "/find", view: "Find" },
    { path: "/new", view: "NewOrder" },
  ],
  nav: [
    { label: "Home", to: "/", icon: "home" }, { label: "Orders", to: "/orders", icon: "list" },
    { label: "Preferences", to: "/preferences/mail", icon: "settings" }, { label: "Find", to: "/find", icon: "search" },
    { label: "New order", to: "/new", icon: "plus" },
  ],
}], { title: "Order desk", views });

export function RoutedApp() {
  const [app] = useState(router);
  // Strict, as `renderTerpApp` is: effects run twice there, and the focus must not notice.
  return (
    <StrictMode>
      <TerpProvider baseUrl="">
        <ToastProvider>
          <RequireAuth fallback={<Text>Signed out.</Text>}><RouterProvider router={app} /></RequireAuth>
        </ToastProvider>
      </TerpProvider>
    </StrictMode>
  );
}
