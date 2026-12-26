"""The ``terp guide tenancy`` topic: tenants, who belongs to them, and rows that stay apart."""

from __future__ import annotations

TOPIC = """\
Tenants: parts of the app with people and rows of their own (ADR 0284)

A tenant is a customer, a branch, a school. Somebody can belong to several, with another role in
each. Whoever runs one tenant runs nothing outside it.

Switch it on
1. uv add terp-cap-tenancy, then uv run terp migrate upgrade: two tables, both empty.
2. from terp.capabilities.tenancy import TENANCY_OPERATIONS, Memberships
   Put *TENANCY_OPERATIONS in APP_OPERATIONS (control_plane/app_operations.py).
3. Where the app is composed, beside everything that is there already:
      create_app(modules, tenancy=Memberships(identity), ...)
   identity is the IdentityService that also signs people in (app/auth.py).
  That mounts two modules:
      /tenancy          the tenants of the app      terp.tenants.read / terp.tenants.manage
      /tenancy_members  the people of one tenant    terp.members.read / terp.members.manage
  An app that says nothing gives these to its administrator role; for the members the
  administrator of that tenant is enough. An app without tenancy= is asked none of this.

Say for each module of your own whose rows it has. The app does not start before every one does
      ModuleSpec(name="invoices", tenancy=PER_TENANT, ...)
      ModuleSpec(name="countries", tenancy=app_wide(reason="every tenant uses the same list"), ...)
- PER_TENANT: somebody's role in the tenant counts, beside their role in the app and in the
  module. The highest of the three decides. Whoever does not belong to the tenant is refused,
  whatever their role in the app is.
- app_wide: their role in the app counts, and one inside the module. A role in a tenant gives
  nothing here.

Keep the rows apart
- Mix TenantScopedMixin into the model and give it a TenantScopedService:
      class Invoice(BaseTable, TenantScopedMixin, table=True): ...  # row_access as on any table
      class InvoiceService(TenantScopedService[Invoice, InvoiceCreate, InvoiceUpdate]): model = Invoice
  Every read is filtered to the current tenant and create stamps tenant_id. Without a tenant
  reads are empty and writes raise. Never filter tenant_id by hand (the gate forbids it).
- A table in a PER_TENANT module that all tenants share says so itself:
      tenancy: ClassVar = app_wide(reason="the same kinds of invoice for every tenant")
- A reference stays inside its tenant: a Ref to another tenant's row fails like a missing one.
- RowAccess.owner(seen_by=ADMIN) on a table of a tenant lets the administrator of that tenant see
  every row of it, and nobody else's.

Which tenant a request is about
- The caller names it in the Terp-Tenant header (its id), with every request. Nothing about it is
  in the sign-in, so switching needs no new sign-in and leaving a tenant counts at once.
- Whoever belongs to one tenant need not name it. In a PER_TENANT module, whoever belongs to
  several and names none gets 403 tenant_required, never a guess. 403 no_tenant: they belong to
  none. 403 not_a_member: the one they name is not theirs, or closed. A public route asks nothing.
- GET /me says which tenant it is, what the caller is there and whether there are several. It is
  null while there is none to say. GET /tenancy/mine lists them.
- A job runs in the tenant of the request that enqueued it. In tests: tenant_context(tenant_id).

In the browser
- @terpjs/react-core does all of this. Whoever belongs to several is asked where they want to work
  the first time they sign in, and can go to another one from the user menu. Each tab keeps its own
  choice, and a new tab starts with the last one.
- The administration gets "Organisations", with every tenant, and "People in ...", for who runs
  one. Leave them out with adminArea: { tenants: false, members: false }.
- A word of your own, such as "Schools", replaces the text in the locales of the app
  (adminTenants, createTenant). const { current, refresh } = useTenant() says where somebody works,
  and looks it up again after a screen of your own changed who belongs where.
- useCan("write", "invoices"), a route and a menu item with a role count the role in the tenant.

The first tenant
      terp user create boss@example.com --role viewer ; terp user create ann@example.com --role viewer
      terp tenant create "North" --admin boss@example.com
      terp tenant member add "North" ann@example.com editor
      terp tenant list ; terp tenant member list "North"
      terp tenant rename "North" "North-East" ; terp tenant close "North-East"
  A tenant opens no accounts, so the account comes first. Its role in the app counts in every
  tenant too: give the lowest one that is enough outside them. A closed tenant lets nobody in and
  keeps everything. There is no delete.
- A service account joins a tenant by command only.

An app whose rows have a tenant_id already
1. Make the change above in the code, and write the record of who reaches what again (below): the
   commands load the app, which compares the two outside local development. Do not serve it yet:
   from then on nobody works in a tenant they do not belong to.
2. With that code and the database of the app, while the old version still serves:
      terp migrate upgrade
      terp tenant create "South" --id <the tenant_id its rows have>
      terp tenant member add "South" <e-mail or service account> <role>   for everybody who works there
3. Let every client of your own that works in more than one tenant send Terp-Tenant; the browser app
   does so with this version of @terpjs/react-core. Then serve the new version, and take
   TenantMiddleware and the tenant in the token out.

What a review looks at
- terp inspect access --app app.main:build says for each module whether tenants share it, and why.
- The same with --format surface > authz-surface.json writes the record of who reaches what. It
  changes when the app gets tenants, and an app with an old record does not start outside local
  development. Changing whether a module is per tenant is marked as a widening either way.

What stays one for the whole app
- Accounts, groups, permission grants and roles inside one module. A grant to somebody counts in
  every tenant they belong to; give a role in the tenant where it should not.
- Realtime channels ask for the role in the app.

An app that finds the tenant itself
- TenantMiddleware and tenant_from_bearer keep working for an app that signs the tenant into its
  own token, without tenancy=. The rows are kept apart the same way; there are no roles per tenant:
      create_app(specs, principal_provider=get_principal,
                 middleware=[Middleware(TenantMiddleware, resolve_tenant=tenant_from_bearer)])
  Use one or the other. With both, the guard's tenant is the one that counts.
"""

__all__ = ["TOPIC"]
