import { StrictMode, useEffect, useState } from "react";
import type { ComponentType } from "react";
import { RouterProvider } from "@tanstack/react-router";
import {
  Button, DetailPage, HubCard, HubPage, Input, Link, OverviewPage, Page, RequireAuth, Stack, Tabs, TerpProvider, Text, ToastProvider,
  buildAppRouter, useRouteParam, useTerpNavigate,
} from "@terpjs/react-core";

/**
 * A small app behind `?app`, with the router and the real addresses of the browser. The specimens have
 * neither, and where the focus goes when a person opens another page cannot be seen without them.
 * No address can be loaded again: open `/?app` anew.
 */
const orders = ["Order 1001", "Order 1002", "Order 1003"];
const parents = [{ label: "Orders", to: "/orders" }];
const step = (index: number) => orders[index] === undefined ? undefined : { label: orders[index], to: `/orders/${index}` };

/** The name of an order, which comes later than its page. */
function useOrder(index: number): string | null {
  const [loaded, setLoaded] = useState<{ index: number; name: string | null } | null>(null);
  useEffect(() => {
    const timer = setTimeout(() => setLoaded({ index, name: orders[index] ?? null }), 150);
    return () => clearTimeout(timer);
  }, [index]);
  // Never the name of the order before, which the page would show at the address of this one.
  return loaded?.index === index ? loaded.name : null;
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
    return (
      <DetailPage title={useOrder(index)} parents={parents} sequence={{ label: "Orders", previous: step(index - 1), next: step(index + 1) }}>
        <Text>What was ordered.</Text>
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
  ],
  nav: [
    { label: "Home", to: "/", icon: "home" }, { label: "Orders", to: "/orders", icon: "list" },
    { label: "Preferences", to: "/preferences/mail", icon: "settings" }, { label: "Find", to: "/find", icon: "search" },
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
