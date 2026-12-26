// Public surface of @terpjs/contract — the generated, drift-checked API contract.
export { createTerpClient } from "./client";
export type { TerpClient, TerpClientFor } from "./client";
export type { components, operations, paths } from "./schema";

// Stack-agnostic UI contract: the module/route/nav manifest and the auth/session shape.
export { defineModuleManifest } from "./manifest";
export { indexRouteParams, isRouteParam, routeParam } from "./routeParams.js";
export type { RouteParam, RouteParamKind, RouteParamKinds } from "./routeParams.js";
export { ICON_NAMES } from "./icons";
export type { IconName } from "./icons";
export type {
  AccessName,
  FrameworkText,
  ModuleManifest,
  ModuleRoute,
  NavGroup,
  NavItem,
  TerpPermissionName,
  RoleName,
  TerpAccessVocabulary,
  TerpFrameworkStrings,
  UiText,
} from "./manifest";
export type { AccessToken, Action, AuthSession, Credentials, CurrentUser } from "./auth";
