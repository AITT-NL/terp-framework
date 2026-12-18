"""The ``terp guide ownership`` topic: who sees and changes a table's rows (ADR 0029, 0238)."""

from __future__ import annotations

TOPIC = """\
Row access and row ownership (RowAccess, OwnedMixin; ADR 0238, 0029)

A Policy decides who reaches a module's routes. It cannot decide which ROWS each of those
callers then sees and changes, so every table says that itself, beside its columns (the
place `rules: ClassVar[Rules]` lives), in one of these forms:

      from typing import ClassVar
      from terp.core import BaseTable, OwnedMixin, Roles, RowAccess

      class Claim(BaseTable, OwnedMixin, table=True):
          row_access: ClassVar[RowAccess] = RowAccess.owner()

      class Receipt(BaseTable, OwnedMixin, table=True):
          row_access: ClassVar[RowAccess] = RowAccess.owner(seen_by=Roles.ADMIN)

      class Notice(BaseTable, OwnedMixin, table=True):
          row_access: ClassVar[RowAccess] = RowAccess.owner_writes(
              reason="a notice is posted for everyone the policy admits to read")

      class Category(BaseTable, table=True):
          row_access: ClassVar[RowAccess] = RowAccess.shared(
              reason="the catalogue every signed-in user works from")

  declaration                              sees a row                    changes a row
  RowAccess.owner()                        its owner                     its owner
  RowAccess.owner(seen_by=Roles.ADMIN)     its owner; ADMIN and above    its owner
  RowAccess.owner_writes(reason="...")     everyone the policy admits    its owner
  RowAccess.shared(reason="...")           everyone the policy admits    everyone the policy admits

- For relationship access declare UUID paths on a table without OwnedMixin.
  A direct column matches the caller. A link table connects a local key to its
  subject. A parent path inherits the parent's scoped rows. For example,

      from terp.core import Relation, RowAccess
      assignee = Relation("assignee_id")
      member = Relation("project_id", Membership, "project_id", "user_id")
      participant = Relation("id", Participant, "record_id", "user_id")
      parent = Relation("project_id", Project)
      row_access: ClassVar[RowAccess] = RowAccess.related(
          read=[assignee, member, participant, parent], write=[assignee], delete=[assignee])

  Each matching path grants that operation within the module and tenant policy.
  Omit write or delete to deny it. Protect link writes independently. Inherit
  only from a table whose visible rows really grant access to this child.

- The secure answer is the short one. Each wider answer carries a sentence saying why, as
  a string literal in the source: the authority record (authz-surface.json) records the
  form and seen_by, and a reviewer reads the sentence beside it. A table whose rows are one
  person's (claims, notes, uploads) is owner; reference data and a team's shared work are
  shared; owner_writes is for rows everyone reads and only their author changes.
- The two owner forms need OwnedMixin, and shared refuses it: OwnedMixin keeps every write
  to the owner, so a shared declaration on it would claim what the write gate contradicts.
- Declare it on the table class itself. An answer inherited from a base class is one
  nobody gave for this table, and the gate refuses it.
- Tenancy and soft delete still apply underneath: row access is decided among the rows
  they admit.

Three controls hold the declaration, and none of them takes an opt-out marker:
- `terp check` (`tables_declare_row_access`) refuses a table model in app source that
  declares no form, binds row_access to anything but a call to one of the three, gives a
  wider form a reason that is not a non-empty string literal (a name or an f-string is not
  a sentence a reviewer reads), declares an owner form on a class whose bases do not reach
  OwnedMixin, or declares shared on one that does. The way out is the rule's own subject:
  `RowAccess.shared(reason=...)`, which the source and the record both show. The trait is
  followed by name through the app's own classes, so an OwnedMixin that arrives through a
  base from another package is not seen: name OwnedMixin among the table's bases.
- Importing the model raises TypeError or ValueError for a declaration its traits
  contradict, an empty reason, or a seen_by that is not a role.
- create_app refuses to boot (BootError) while a table a mounted module's declared service
  binds has no declaration, naming each table and the three forms, or names in seen_by a
  role the app's permission model does not register by that name and rank: pass your own
  ladder's role object where it is not the built-in one.

What the kernel does with an owner table's reads
- The read filter is the kernel's own, part of row scope beside soft delete, so it holds
  wherever row scope holds: base_query, every ORM read the request session makes (lazy,
  eager and joined loads included), the refusal of an unscoped Core read, the check that a
  reference points at a row its writer can read, and a statistic. It reads whose rows to
  show from a reader only the kernel binds, never from the audit actor, so binding another
  actor with bind_audit_actor changes who a write is stamped with, not what is read, and a
  job enqueued under it is refused: a job runs as the caller that enqueues it.
  For RowAccess.owner(...):
  - a request: the rows its caller owns; a caller ranking at or above seen_by, every row;
    a request with no caller (a public module), no row. A realtime message reads as the
    principal its ticket names;
  - a job: the rows its actor (its originator, or the system actor) owns, in a worker or
    run inline alike; seen_by never lifts a job. A job with no actor at all reads the rows
    nobody owns;
  - the session a request, a job or a realtime message is served with, read from a thread,
    an executor or a fresh context the binding does not reach: no row. Read in the
    request and hand the rows to the work;
  - nothing bound (a migration, a CLI command, a script): the actor it binds, or, with
    none, not narrowed -- there is no one to narrow to;
  - a row with no owner (owner_id is null): only a seen_by caller, a job with no actor, or
    a context nothing is bound for, sees it.
- seen_by takes a role, not a named permission: the filter runs while a query is
  compiled, where the caller's role is already known. It lets that role, and every higher
  one, READ every row; the write gate still admits only the owner. A read by a seen_by
  caller is not audited for you: record one that hands guarded data to someone with
  emit_disclosure(...).
- A model that composes OwnedMixin and declares nothing is read as RowAccess.owner(); a
  served one is refused at boot anyway.
- A job runs as its originator or as the system actor, so it sees what that actor owns: a
  system actor is not an ownership bypass for reads either (ADR 0109). A file a scheduled
  job stores is the system actor's: serve it through the row that references it
  (FileService().load_for / link_for on the stored row), never through the files API.
- register_owner_read_scope() IS GONE. It was one app-wide switch for a per-table
  question. Delete the call and declare row_access on each owned table: RowAccess.owner()
  is what it did; owner(seen_by=Roles.ADMIN), or owner_writes(reason=...), is the answer
  for a screen where a role, or everyone, must still read every row.

Writes: OwnedMixin
- A Policy gates a whole route (every editor may edit every row). To restrict a write
  to the row's OWNER, compose OwnedMixin into the model -- never hand-roll an owner_id
  check (the no_manual_ownership_checks rule forbids it).
- BaseService stamps owner_id to the request actor on create, then authorizes every
  update / delete of that row at the audited chokepoint: a non-owner write fails closed
  with 403, with no code in your service. owner_id is stripped from inbound payloads, so
  a client can never seize ownership through the request body.
- For a richer policy than "owner only" (team membership, a shared-with ACL), register
  an object-authz predicate -- the write-side seam -- so a capability contributes per-row
  authority without the kernel importing it (predicates compose fail-closed, AND):
      from terp.core import register_object_authz_predicate
      register_object_authz_predicate(my_predicate)  # (model, entity, actor, action) -> bool
- For read visibility richer than the three forms (a per-row `visibility` column, a team
  share), declare owner_writes(reason=...) and narrow further with a scope predicate
  (register_scope_predicate, ADR 0017); a predicate only ever narrows. An owner-keyed one
  references the managed owner_id, so (like the tenancy capability's tenant filter) it
  carries a justified `# arch-allow-no-manual-ownership-checks: <reason>` -- HYPHENS, which
  is what the suppressor matches; an underscored marker is silently not a marker.
  Endpoint authority (Policy), row access (RowAccess), extra read narrowing
  (register_scope_predicate) and row-write authority (OwnedMixin) are the composable layers.
- BACKGROUND JOBS ARE HELD TO THE SAME OWNERSHIP, and this is the clause that surprises
  people, because it is not about `owner_id` at all. A module that declares
  `ModuleSpec(jobs=[...])` may not also declare a service binding a model without
  OwnedMixin: scheduled work runs as the system actor, and a system actor is not an
  ownership bypass. Two things to know about the shape of it:
  - The trigger is PER MODULE, not per job. One job anywhere in the module puts every
    service in that module under the clause, including an operational table no job goes
    near and no user owns. The fix is per SERVICE CLASS, so it is available, but nothing
    here is scoped to the job that actually needed the authority.
  - THE CLAUSE HAS TWO HALVES AND THEY ARE NOT EQUALLY ESCAPABLE. `terp check` runs the
    build half; `create_app` re-applies the same rule at composition and raises
    BootError. The build half honours a budgeted `# arch-allow-...` marker. The
    composition half CANNOT -- by the time a service class object exists, the comment
    is gone -- so a marker leaves you with a green gate and an app that will not start.
    Do not reach for the marker here.
  - The old refusal named a "reviewed maintenance-authority capability". NONE SHIPS, and
    none is coming as part of this clause; that sentence was not an instruction to go and
    install something.
  Two routes out, and for the third case there is currently nothing:
      1. The rows belong to users        -> compose OwnedMixin on the model.
      2. The work is lease-shaped        -> register_lease_reaper(kind, reaper), which
         (reclaiming what a dead              needs no job declaration. Caveat: it fires
          worker held)                        per LAPSED lease, so rows that were never
                                              in custody have nothing to lapse -- and it
                                              only keeps you clear of the clause while the
                                              module declares no `jobs=[...]` at all.
      3. Genuine cross-owner maintenance -> NO SUPPORTED ROUTE TODAY. Both halves refuse
         (a nightly purge, a reindex)         it and no capability grants the authority.
                                              The one structural answer that satisfies
                                              both halves is to separate them: declare
                                              the job on one module and the unowned
                                              service on another, since each half is
                                              keyed on the module/spec that declares
                                              both. That is a real change to your module
                                              layout, not a formality -- if it does not
                                              fit your design, this is a platform gap
                                              worth raising rather than working around.
  If you take a marker for the OTHER clause of this rule (the `owner_id` reference in a
  read-visibility predicate, which is a build-only finding and where the marker is the
  supported answer), two things make it fail in ways that look like something else:
  - HYPHENS. `# arch-allow-no_manual_ownership_checks` parses as the token
    `arch-allow-no`, which names no rule, so it suppresses nothing and carries no
    justification -- the refusal simply stays, with the marker sitting right there.
  - The reason is required, and so is the budget. A marker with no `: <reason>` is
    re-reported as `ungoverned_escape_hatch`; ANY marker without a checked-in
    escape-hatch budget stops the whole run with a governance error before a single
    rule is listed. Pass `--budget escape-hatch-budget.json` (the profile already
    does) and commit the file.
  What the WRITE BOUNDARY would do is a separate question from what composition allows:
  apply_object_authz does not restrict a row with no ownership trait, so the job body
  itself would run fine. The clause is a judgement about the DESIGN, enforced before the
  app serves anything -- not a description of what the write boundary would do.
"""
