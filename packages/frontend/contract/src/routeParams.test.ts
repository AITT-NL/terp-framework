import { expect, expectTypeOf, it } from "vitest";
import { isRouteParam, routeParam, type RouteParam } from "./routeParams.js";

it("preserves external identifiers, integers beyond JS precision, and domain strings", () => {
  const identifier = routeParam("uuid", "ABCDEF00-0000-5000-8000-0123456789ab");
  expectTypeOf(identifier).toEqualTypeOf<RouteParam<"uuid">>();
  expectTypeOf<string>().not.toExtend<RouteParam<"uuid">>();
  expectTypeOf<RouteParam<"integer">>().not.toExtend<RouteParam<"uuid">>();
  expect(routeParam("integer", "-9007199254740993")).toBe("-9007199254740993");
  expect(routeParam("integer", "0")).toBe("0");
  expect(routeParam("slug", "item_7-a")).toBe("item_7-a");
  expect(routeParam("string", "Å & B/2")).toBe("Å & B/2");
});

it("validates the whole segment and never coerces values", () => {
  for (const value of ["8junk", "1.5", "1e2", "07", "-0", " 3", "+5", 8, null]) {
    expect(isRouteParam("integer", value)).toBe(false);
  }
  for (const value of ["", ".", ".."]) expect(isRouteParam("string", value)).toBe(false);
  expect(isRouteParam("slug", "a b")).toBe(false);
  expect(() => routeParam("uuid", "8")).toThrow("uuid");
});
