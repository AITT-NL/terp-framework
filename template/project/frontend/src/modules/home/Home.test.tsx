import { UiTextProvider } from "@terpjs/react-core";
import { render, screen } from "@testing-library/react";
import { expect, it, vi } from "vitest";

import { Home } from "./Home";
import { manifest } from "./module";

// The start page the template brings: a card for each area its visitor may open. Make the page
// your own, and this file changes with it or goes.
const menu = vi.hoisted(() => ({ items: [] as unknown[] }));
vi.mock("@terpjs/react-core", async (load) => ({
  ...(await load<typeof import("@terpjs/react-core")>()),
  useVisibleNav: () => menu.items,
}));

const TITLE = "home.directory=Werkruimte";
const BOOKINGS = "Boekingen";
const ADMIN = "Beheer";

// Every text shows as "key=words", so a wrong key is seen as well as wrong words.
function show(...areas: unknown[]) {
  menu.items = [...manifest.nav!, ...areas];
  render(
    <UiTextProvider resolveText={(text) => (typeof text === "string" ? text : `${text.id}=${text.message}`)}>
      <Home />
    </UiTextProvider>,
  );
}

it("has one name, in the menu and on the page", () => {
  expect(manifest.nav!.map(({ label, to }) => [label, to])).toEqual([
    [{ id: "home.directory", message: "Werkruimte" }, "/"],
  ]);
  show();
  expect(screen.getByRole("heading").textContent).toBe(TITLE);
});

it("says so while there is no other area to open", () => {
  show();
  expect(screen.getByText("home.empty=Nog geen onderdelen")).toBeInTheDocument();
  expect(
    screen.getByText("home.empty.detail=Hier verschijnen de onderdelen die voor jou beschikbaar zijn."),
  ).toBeInTheDocument();
  expect(screen.queryAllByRole("link")).toEqual([]);
});

it("leads to every other area, and says what the admin area is for", () => {
  show({ label: BOOKINGS, to: "/bookings", icon: "calendar" }, { label: ADMIN, to: "/admin" });
  expect(screen.getByRole("heading").textContent).toBe(TITLE);
  const [bookings, admin, ...more] = screen.getAllByRole("link");
  expect([bookings, admin].map((card) => card.getAttribute("href"))).toEqual(["/bookings", "/admin"]);
  expect(more).toEqual([]);
  expect(bookings.textContent!.trim()).toBe(BOOKINGS);
  expect(admin.textContent!.trim()).toBe(
    `${ADMIN}home.admin.detail=Beheer gebruikersaccounts, groepen en toegang.`,
  );
  // The icon an area has in the menu is on its card too.
  expect([bookings, admin].map((card) => card.querySelector("svg") !== null)).toEqual([true, false]);
});
