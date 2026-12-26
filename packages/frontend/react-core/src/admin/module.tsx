import { defineModuleManifest } from "@terpjs/contract";

import type { TerpModule } from "../bootstrap";

import { AccessAdmin } from "./AccessAdmin";
import { AdminHub } from "./AdminHub";
import { AuditLogAdmin } from "./AuditLogAdmin";
import { GroupDetail } from "./GroupDetail";
import { GroupCreate } from "./GroupCreate";
import { GroupsAdmin } from "./GroupsAdmin";
import { MemberAdd } from "./MemberAdd";
import { MembersAdmin } from "./MembersAdmin";
import { TenantCreate } from "./TenantCreate";
import { TenantDetail } from "./TenantDetail";
import { TenantsAdmin } from "./TenantsAdmin";
import { UserCreate } from "./UserCreate";
import { UserDetail } from "./UserDetail";
import { UsersAdmin } from "./UsersAdmin";

/**
 * The packaged administration area every Terp app ships: one sidebar entry
 * opening a hub (`/admin`) whose cards lead to the users, groups and audit-log overviews —
 * the UI over the base-profile capabilities the backend mounts in every app (users,
 * groups + access, audit; ADR 0074), and over the tenants of an app that has them and the people of
 * the one the caller works in (ADR 0284). Each screen asks for the right its routes ask for, which
 * the app gives to a role or grants to a person (ADR 0283), and the hub is there for whoever has
 * one of them. The backend re-checks every call regardless.
 *
 * The entry's label names the `admin` framework string rather than spelling it out, so it
 * reads "Beheer" under `LOCALE_NL` whatever the app's own source locale is (ADR 0153).
 *
 * `renderTerpApp` injects it by default (`adminArea: false` opts out; an app
 * manifest claiming one of its paths overrides that screen). An L2 composition
 * (`buildAppRouter`) spreads it in explicitly: append `adminModule.manifest` to the
 * manifests and merge `adminModule.views` into the views map.
 */
export const adminModule: TerpModule = {
  manifest: defineModuleManifest({
    name: "terp-admin",
    routes: [
      { path: "/admin", view: "TerpAdminHub", hub: true },
      { path: "/admin/users", view: "TerpAdminUsers", permission: "terp.users.read" },
      { path: "/admin/users/new", view: "TerpAdminUserCreate", permission: "terp.users.manage" },
      { path: "/admin/users/$userId", view: "TerpAdminUserDetail", permission: "terp.users.read" },
      { path: "/admin/groups", view: "TerpAdminGroups", permission: "terp.groups.read" },
      { path: "/admin/groups/new", view: "TerpAdminGroupCreate", permission: "terp.groups.manage" },
      { path: "/admin/groups/$groupId", view: "TerpAdminGroupDetail", permission: "terp.groups.read" },
      { path: "/admin/audit", view: "TerpAdminAudit", permission: "terp.audit.read" },
      { path: "/admin/access", view: "TerpAdminAccess", permission: "terp.access.read" },
      { path: "/admin/tenants", view: "TerpAdminTenants", permission: "terp.tenants.read" },
      { path: "/admin/tenants/new", view: "TerpAdminTenantCreate", permission: "terp.tenants.manage" },
      { path: "/admin/tenants/$tenantId", view: "TerpAdminTenantDetail", permission: "terp.tenants.read" },
      { path: "/admin/members", view: "TerpAdminMembers", permission: "terp.members.read" },
      { path: "/admin/members/new", view: "TerpAdminMemberAdd", permission: "terp.members.manage" },
    ],
    nav: [{ label: { framework: "admin" }, to: "/admin", icon: "shield", hub: true }],
  }),
  views: {
    TerpAdminHub: AdminHub,
    TerpAdminUsers: UsersAdmin,
    TerpAdminUserCreate: UserCreate,
    TerpAdminUserDetail: UserDetail,
    TerpAdminGroups: GroupsAdmin,
    TerpAdminGroupCreate: GroupCreate,
    TerpAdminGroupDetail: GroupDetail,
    TerpAdminAudit: AuditLogAdmin,
    TerpAdminAccess: AccessAdmin,
    TerpAdminTenants: TenantsAdmin,
    TerpAdminTenantCreate: TenantCreate,
    TerpAdminTenantDetail: TenantDetail,
    TerpAdminMembers: MembersAdmin,
    TerpAdminMemberAdd: MemberAdd,
  },
};
