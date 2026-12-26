"""Roles, permissions and grants, for ``terp guide permissions``."""

TOPIC = """\
Permissions — when to add one, and how it reaches a subject

WHEN A PERMISSION IS THE RIGHT ANSWER
- The role ladder answers "how much of this app may you touch?" - VIEWER < EDITOR
  < ADMIN, coarse and comparable. A permission answers "may you do this ONE thing?"
  and is not comparable to anything.
- Add a permission when the authority is NARROWER than a role and does not belong
  on the ladder: an integration that may export invoices but must not edit them; a
  finance user who may approve but is not an app admin.
- Do NOT add a permission for something every EDITOR should be able to do - that is
  the role, and a permission held by everyone is a checkbox nobody reads.
- Do NOT model a role as three permissions. The ladder exists so authority stays
  comparable; a bag of permissions cannot answer "is this account privileged?".

DECLARE IT
      from terp.core import EDITOR, LabelCoverage, Permission, PermissionModel
      APPROVE = Permission(
          "invoices.approve",
          min_role=EDITOR,
          label="Approve an invoice for payment",
      )
  min_role is a FLOOR, not a shortcut: the caller must clear it AND hold the grant.
  Both checks are real - the floor stops a grant from smuggling authority to a
  subject the app never intended to trust that far.
- label says what HOLDING it buys, in one sentence, in the source language. It is the
  text a permission editor puts beside the row it asks an administrator to tick, and
  "invoices.approve" is an identifier that happens to be readable, not an explanation.
  Optional today; gated by LabelCoverage on the permission model, the same OFF / WARN /
  STRICT staging operation coverage uses (`terp guide operations`). STRICT is the
  destination - set it once your permissions carry labels:
      PermissionModel(permissions=(APPROVE,), label_coverage=LabelCoverage.STRICT)
- Enforce it on the module (Policy(write=APPROVE)) or on one route
  (dependencies=[Depends(require_permission(APPROVE))]) - the declared constant, never
  the name as a string: no_adhoc_permission_literals refuses that.
- Wire the enforcer once, or the app refuses to boot (fail closed - a Permission
  requirement with nothing to enforce it would silently pass):
      create_app(..., permission_enforcer=terp.capabilities.access.enforce_permission)

  With held_from a role holds it by itself, and only somebody below needs the grant:
      EXPORT = Permission("invoices.export", min_role=VIEWER, held_from=ADMIN)

YOUR OWN ROLES, AND WHO MAY USE THE FRAMEWORK'S OWN SCREENS
- Call your roles what your business calls them. Say which one runs the app; without it
  that is the role named `admin`, or else the highest:
      PermissionModel(roles=(GUEST, STAFF, OWNER), administrator=OWNER)
- The framework's packages ask for a named right, never for a role: terp.users.read,
  terp.users.manage, terp.groups.*, terp.access.*, terp.audit.read, terp.files.* and more.
  The role that runs the app holds each one until you say otherwise:
      from terp.capabilities.audit import AUDIT_READ
      from terp.capabilities.users import USERS_MANAGE
      PermissionModel(platform=(
          AUDIT_READ.assign(ADMIN, min_role=VIEWER),   # ADMIN holds it; others by a grant
          USERS_MANAGE.assign(STAFF),                  # everybody from STAFF up
      ))
  Managing includes seeing: with terp.users.manage somebody also has terp.users.read.
  `terp inspect access` lists them all and says who holds each one, and the change is in
  authz-surface.json, so the app's owner sees it before it is released.
- NOBODY HANDS OUT MORE THAN THEY HOLD. Somebody who may manage accounts can only open,
  change or reset one that holds no more than their own, and grants only what they hold.
  The role that runs the app decides about every right up to its own rank. A refusal is
  403 `exceeds_own_authority`. The `terp` commands are the operator's and are not asked.

GRANT IT
      terp grant add ops@acme.test invoices.approve
      terp grant add nightly-sync invoices.export     # a service account, by name
      terp grant list ops@acme.test                   # "why can it do that?"
      terp grant revoke ops@acme.test invoices.approve
  A subject is named the way you name it - a user email, a service-account name, or
  a subject UUID. POST /api/v1/access/grants makes the same check and returns the
  catalog in the error details, so both write paths agree about the same table.
  An unknown permission is refused WITH the app's catalog printed,
  because a grant of a string the app never checks is a silent no-op, not a lenient
  grant. Grants are stored per subject id with no foreign key, which is what lets a
  user, a service account and a group all be granted the same way; a group grant
  reaches every member (`terp guide access`).
- Mind the floor: granting a permission to a subject BELOW its min_role stores a row
  that the rank check will shadow. `terp grant add` warns when it sees this.

CHECK PROVISIONING
      terp grant check nightly-sync invoices.export
      terp grant check nightly-sync invoices.export invoices.read --exact
  Check compares names only and makes no grant changes. Pass the permissions
  required by a workflow to enforce a minimum. Add --exact to refuse extra
  grants too, including obsolete names and grants inherited through groups.
  With --exact alone the expected set is empty. A mismatch exits nonzero.
  This checks the grant inventory only. Roles, active credentials, row scope
  and route policies still determine access. Verify those through the routes.

A ROLE INSIDE ONE MODULE (a different question)
- A permission is "may you do this ONE thing". A module role is "which tier are you
  in HERE" - editor in one module, viewer everywhere else. Neither is expressible as
  the other, which is why both exist.
- Reach for it when the answer differs per module rather than per action. Raising
  someone's global rank to let them write in one place is the workaround this
  replaces.
- The module opts in, and must say what it is called:
      ModuleSpec(..., access=ModuleAccess(label="Invoices", assignable=True))
  A module that says nothing takes no part - that is the secure default. A module
  that administers the platform's own authority refuses outright:
      access=ModuleAccess.platform_only(reason="...")
  because per-module admin THERE is a way around the ladder, not a use of it.
- Wire the resolver once, or the app refuses to boot (the same fail-closed shape as
  permission_enforcer - a rung nobody can resolve would be assigned and do nothing):
      create_app(..., module_rank_resolver=terp.capabilities.access.resolve_module_rank)
- Assign it:
      terp module-role add ops@acme.test invoices editor
      terp module-role list ops@acme.test
      terp module-role revoke ops@acme.test invoices
  Same subject naming as `terp grant`. An unknown role is refused WITH the app's
  ladder; a module that has not opted in is refused with the ones that have.
- ADDITIVE ONLY. The effective rank in a module is the HIGHEST of the global role and
  every module role the subject holds (directly or through a group). There is no
  per-module deny, ever - assigning `viewer` in a module to an admin does not demote
  them. A system where authority can be subtracted somewhere is one where nobody can
  answer "why can this person do that?".
- See the whole declared catalog and every module's policy:
      terp inspect control-plane --app app.main:build

THE FAILURE MODE THIS EXISTS TO PREVENT
  An integration needs one narrow capability, granting looks like work, so someone
  makes it an admin "for now". Least privilege loses to a ten-second workaround. If
  you catch yourself widening a role to unblock one call, that call wants a
  permission - and the grant is one command (ADR 0089).

IN THE FRONTEND

  Show a button only to who may use it: "What a person may not do is not offered" in
  `terp guide frontend`.

LET THE FRONTEND'S COPIES STOP TYPE-CHECKING WHEN YOU RENAME ONE

  A client gates a route, a nav entry and a control on the same names you declared
  here. Spelled as bare strings they fail in one of two SILENT directions when you
  rename or re-floor a permission: over-gating, where a screen 403s for someone who
  may use it, or under-gating, where a link renders and every request behind it
  fails. Only a hand-written end-to-end test catches either.

  `terp openapi` emits your permission and role names into the contract as enums, so
  `npm run generate` turns them into string-literal unions. Six lines hand them to
  the manifest types:

      // frontend/src/access.d.ts
      import type { components } from "./api/schema";

      declare module "@terpjs/contract" {
        interface TerpAccessVocabulary {
          permission: components["schemas"]["TerpPermission"];
          role: components["schemas"]["TerpRole"];
        }
      }

  After that a misspelled or removed permission fails at `npm run typecheck`, at
  every manifest and every `useHasPermission` call that used it. The file names TYPES
  rather than values, so unlike the strings it replaces it cannot itself drift.

  ADOPT IT ONCE YOU HAVE A PERMISSION, not before. An app that declares none emits no
  `TerpPermission` schema -- an empty enum would generate `never` and break every
  client that touched the type -- so the scaffold does not ship this file. Without it
  both props stay plain `string`, exactly as before, which is why adopting is opt-in
  and skipping costs nothing.
"""
