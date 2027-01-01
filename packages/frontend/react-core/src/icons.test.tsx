// @vitest-environment jsdom
import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";

import { marks } from "@terpjs/contract/marks";
import { AppearanceProvider } from "./appearance";
import { BrandMark } from "./BrandMark";
import { symbols } from "./symbols";
import { Icon, ICON_GLYPHS, NavIcon, TerpMark } from "./icons";

afterEach(cleanup);

describe("NavIcon", () => {
  it("renders the named glyph as decorative svg", () => {
    const { container } = render(<NavIcon name="users" label="Users" />);
    const slot = container.querySelector('[data-terp="nav-icon"]');
    const svg = container.querySelector("svg");
    // The rail slot's fixed 1.25rem box is a sheet rule now (ADR 0094); what this test
    // owns is that the named glyph resolved and stayed decorative.
    expect(slot).not.toBeNull();
    expect(slot?.getAttribute("style")).toBeNull();
    expect(svg).not.toBeNull();
    expect(svg).toHaveAttribute("aria-hidden", "true");
  });

  it("falls back to the label's initial for an unknown or missing name", () => {
    const { container } = render(<NavIcon name="no-such-glyph" label="widgets" />);
    expect(screen.getByText("W")).toBeInTheDocument();
    // The fallback tile is its own marker, so the rail can style "an initial in a tile"
    // separately from "a glyph" — which is the distinction a theme cares about.
    expect(
      container.querySelector('[data-terp="nav-icon-fallback"]'),
      "the initial renders in the fallback tile",
    ).not.toBeNull();
    render(<NavIcon label="records" />);
    expect(screen.getByText("R")).toBeInTheDocument();
  });

  it("ships a stable set of named glyphs", () => {
    for (const name of ["home", "list", "users", "shield", "settings", "audit", "hub"]) {
      expect(ICON_GLYPHS[name], name).toBeDefined();
    }
  });
});

describe("TerpMark", () => {
  it("is a decorative, token-coloured placeholder mark", () => {
    const { container } = render(<TerpMark />);
    const svg = container.querySelector("svg");
    expect(svg).not.toBeNull();
    expect(svg).toHaveAttribute("aria-hidden", "true");
    expect(container.innerHTML).toContain("var(--color-brand-primary)");
  });
});

it("lets an app replace a single drawing in the rail and in content", () => {
  const path = "M1 1L11 1L11 11Z";
  const { container } = render(
    <AppearanceProvider appearance={{ symbols: "nautical", iconDrawings: { layers: { path, filled: true } } }}>
      <NavIcon name="layers" label="Layers" />
      <Icon name="layers" />
      <Icon name="cart" />
      <NavIcon name="users" label="Users" />
    </AppearanceProvider>,
  );
  expect(container.querySelectorAll("svg")).toHaveLength(4);
  expect(container.querySelectorAll(`path[d="${path}"][stroke="none"]`)).toHaveLength(2);
  expect(container.querySelectorAll("svg")[2]?.querySelector("path")?.getAttribute("d")).toBeTruthy();
});

it("keeps supplied brand artwork ahead of the appearance mark", () => {
  const { container } = render(
    <AppearanceProvider appearance={{ mark: "sails" }}>
      <BrandMark />
      <BrandMark logo={<img src="/brand.svg" alt="" />} />
    </AppearanceProvider>,
  );
  expect(container.querySelectorAll("svg")).toHaveLength(1);
  expect(container.querySelector("path")).toHaveAttribute("d", marks.sails);
  expect(container.querySelector("img")).toHaveAttribute("src", "/brand.svg");
});

it("has a distinct drawing in each family for the twenty most used names", () => {
  const { standard: _base, ...families } = symbols;
  const alphabet = Object.keys(families.nautical) as (keyof typeof families.nautical)[];
  expect(alphabet.length).toBeGreaterThanOrEqual(20);
  for (const name of alphabet) {
    const paths = Object.values(families).map(family => family[name]?.path);
    expect(paths, name).not.toContain(undefined);
    expect(new Set(paths).size, name).toEqual(paths.length);
  }
});
