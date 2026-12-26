"""Module, endpoint and row access guidance for ``terp guide access``."""

TOPIC = """\
The access model (three layers) — profiles + the access graph

- Design the application around its modules. A module is the first access-control
  boundary. Group operations that the same people should be able to enter together.
  For example, staff may maintain a shared inventory while only purchasing can enter
  procurement. Give those areas separate modules if access is granted independently.
  One module can span several screens and tables. Within it, use endpoint permissions
  for exceptions and row access to decide whose records an admitted caller can see.
  A new module uses the profile's role thresholds. For an assignable role in that
  module, opt in with ModuleAccess(assignable=True, label=...). Module roles can raise
  a caller's tier there. To reserve an operation for a particular group of otherwise
  equal-ranked people, declare a permission and require its grant (terp guide permissions).
- Effective access is exactly three composable layers, each an existing primitive:
      1. module access    ModuleSpec.policy — may this principal enter the module?
      2. endpoint access  the route's read/write requirement (mutating verb => write),
                          plus route-level require_permission(...) dependencies
      3. data visibility  model traits — which rows are readable / mutable?
                          OwnedMixin (write gate), TenantScopedMixin (read filter +
                          stamped writes), register_scope_predicate / object-authz
- After choosing the module audience, answer two row-access questions:
      Whose records can an admitted reader see?   --row-access owner | owner-writes | shared
      Where can they see them?                    --tenant-scope tenant | application
  owner keeps each row to its author; shared lets every admitted caller read and change
  every row. owner-writes is between them, for rows everyone reads and only their author
  changes (bookings, comments): RowAccess.owner_writes(reason=...) on an OwnedMixin
  table, with a generated test in which a peer reads the row but cannot change or delete it.
  Choose tenant scope independently of ownership. Tenant middleware selects the current
  tenant; it does not add a tenant column or filter to an application-scoped table.
  Use this mapping when choosing a profile:

      row access       tenant scope: tenant    tenant scope: application
      owner            tenant-owner            owner-private
      owner-writes     tenant-owner-writes     owner-writes
      shared           tenant-private          shared

  For rows everyone in a tenant reads and only their author changes or deletes:
      terp new module bookings --row-access owner-writes --tenant-scope tenant
  Equivalently, use --profile tenant-owner-writes. A peer in the same tenant can
  read the row; the same author in another tenant cannot read or change it.
  For private records inside each tenant, use both answers:
      terp new module journals --row-access owner --tenant-scope tenant
  This selects tenant-owner. A peer in the same tenant cannot see the author's record.
  The same author in another tenant cannot see it either. Shared rows within one tenant
  use --row-access shared --tenant-scope tenant.
- Alternatively pick a PERMISSION PROFILE instead of hand-assembling the layers:
      terp new module invoices --profile <name>
      shared          read VIEWER, write EDITOR (Policy.default())
      role-gated      read VIEWER, write ADMIN
      owner-private   the owner sees their own rows across tenants (RowAccess.owner() + OwnedMixin)
      owner-writes    application-wide: every admitted caller reads every row;
                      only its owner changes it, without tenant isolation
                      (RowAccess.owner_writes(reason=...) + OwnedMixin)
      tenant-private  readers share rows within the current tenant (TenantScopedMixin + TenantScopedService)
      tenant-owner    only the owner sees and changes a row within the current tenant
      tenant-owner-writes  within the current tenant, every admitted caller reads every row
                      and only its owner changes it
  A profile is a preset, never a mechanism: it only decides which primitives the
  scaffold composes, so the output is ordinary gate-checked Terp code you own.
- SEE the whole graph — who can reach which module, endpoint, and rows:
      uv run terp inspect access --app app.main:build --app-root . --format json
  The --app form reports the WHOLE composed surface — client modules AND every
  discovered capability router (users / groups / audit / files / …) plus the kernel
  health routes — reconciled against the composed route table so a served route can never hide
  (any that is not covered is listed under omitted_routes, fail-visible). Use
  --object/--module instead to inspect a focused, hand-passed subset.
  One document: roles, permissions, every endpoint's method/path/requirement, each
  declared service's model traits (owned / tenant-scoped / soft-delete), read scope,
  write authority, and warnings (e.g. OwnedMixin gates writes only). `--format json`
  is the stable Studio contract. Declare services=(InvoiceService,) on the ModuleSpec.
  Include a service for every table the module owns, even one used only by internal writes.
  One module lists a table: the one that holds its model. The app does not start while a
  loaded file of a module has a service on a table that no module lists; the message names
  what to add. A table the module may not list keeps the app starting and is a warning
  here: a table without owners that background jobs reach, or one that belongs to another
  module. The start does not see a service in a file that is not loaded yet, nor one that a
  function in another file made. List those too.
  Beside each service stands its `list`: the filters, sort orders and figures a caller may
  ask for, on which column, and the order without one (null: worked out in code).
- WHAT DO YOU WANT TO KNOW, and which command says it (each takes --format json):
      who reaches a route or a row, what a list offers    terp inspect access --app app.main:build
      tables, columns, defaults, declared rules           terp inspect schema
      modules, limits by path, headers, cookie, page size terp inspect control-plane --app app.main:build
      business decisions, and a module's own code         terp inspect decisions
- RECORDING that guarded data was read — the write trail does not cover this:
      from terp.core import emit_disclosure
      emit_disclosure(target_type="payroll_export", target_id=str(period.id))
      return build_export(period)          # AFTER the record, never before
  Mutations are audited for you from the BaseService chokepoint. A read is not, and
  cannot be: only the endpoint knows whether what it returns is guarded rather than
  ordinary, and auto-emitting on every read would bury the reportable events under
  list traffic. Call it where "who saw this" is the event worth answering for — an
  export, a document download, a screen that reveals sealed values behind a grant.
  It takes no session and commits its own row, so the trail survives a request that
  discloses and then fails; a sink that refuses aborts the endpoint, which is the
  point — data we cannot account for is not handed over.
- Narrowing authority below a role, and getting a permission to a subject:
  `terp guide permissions` (declare it, enforce it, `terp grant add`).
"""
