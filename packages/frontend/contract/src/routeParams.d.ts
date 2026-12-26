/** A checked path segment. Keep integers as decimal strings, including large external keys. */
export type RouteParamKind = "uuid" | "integer" | "slug" | "string";
declare const checked: unique symbol;
export type RouteParam<K extends RouteParamKind> = K extends "string"
  ? string
  : string & { readonly [checked]: K };
export type RouteParamKinds = Readonly<Record<string, RouteParamKind>>;
export function isRouteParam<K extends RouteParamKind>(kind: K, value: unknown): value is RouteParam<K>;
export function routeParam<K extends RouteParamKind>(kind: K, value: string): RouteParam<K>;
export function paramNamesOf(path: string): string[];
export function canonicalPath(path: string): string;
export function routeShape(path: string): string;
export function checkRouteParams(path: string, params?: RouteParamKinds): void;
export function checkRecovery(path: string, params?: RouteParamKinds): void;
export function indexRouteParams(
  routes: readonly { path: string; params?: RouteParamKinds; invalidParamsView?: string }[],
): ReadonlyMap<string, RouteParamKinds | undefined>;
