# 0238 — A table says who sees and changes its rows

- **Status:** Accepted on 2026-12-07 and built in the same change, for 0.52.0. The owner asked
  for the change and delegated its open choices; each is named under *Decision* where it was
  made, so the record shows what was chosen and why.
- **Date:** 2026-12-07.
- **Amends:** [ADR 0029](0029-object-level-ownership-authorization.md) (`OwnedMixin` now also
  decides what a reader sees), [ADR 0061](0061-visibility-read-scope-second-divergent-consumer.md)
  (the owner read filter is no longer an app's exercise), [ADR 0212](0212-an-app-compares-the-routes-it-serves-with-its-record-before-it-serves.md)
  and [ADR 0209](0209-a-new-app-pins-who-can-reach-what-and-the-check-names-each-widening.md)
  (the authority record now holds row access and the personal data a route returns).
- **Relates:** [ADR 0017](0017-non-overridable-scope-predicate-and-registry.md) (row scope,
  which this composes into), [ADR 0109](0109-a-job-reaches-an-unowned-row-across-an-edge-not-a-directory.md)
  (a system actor is not an ownership bypass), [ADR 0118](0118-the-trail-records-a-disclosure-and-a-read-may-write-that-one-row.md)
  (why a read by a role that sees every row is not audited automatically),
  [ADR 0190](0190-a-field-declares-itself-personal.md) (the declaration the record reads for
  personal data), [ADR 0133](0133-a-reference-declares-what-a-delete-of-its-target-does.md)
  (the same shape: name the choice, refuse the unnamed form).

---

## Context

Terp's endpoint authority is complete. A module without a `Policy` does not start, a public
module states why, every allowance in the access graph is `decide`'s own answer, and the
authority record pins all of it so a widening is a reviewed change (ADR 0209, 0212). Row
authority, the question "may this caller see or change *this* row", was not held to the same
standard, in four ways.

1. **A table with owners returned every row to every reader.** `OwnedMixin` gates writes.
   The read filter, `register_owner_read_scope()`, was one app-wide line, opt-in, and called by
   no template, example, reference app or capability. So a model that composed `OwnedMixin`
   returned every row to every caller who cleared its module's read requirement. The files
   capability described itself as owner-scoped while its list, its detail route and its
   download returned any file to any caller who cleared `ADMIN`; the CHANGELOG entry that added
   the filter records it.
2. **A table without owners was never decided about.** With no ownership trait, every caller
   the policy admits reads and changes every row. That is often right, for reference data or a
   team's shared work, and it is wrong for a table of one person's expense claims. Nothing asked
   anyone which it was.
3. **The record did not see rows.** The authority record leaves model traits out on purpose, so
   that it does not change for reasons that are not authority. Ownership *is* authority. A table
   losing `OwnedMixin`, or a route starting to return an email address, changed who sees what
   with no line of the record moving, so no reviewer and no owner approval was asked.
4. **Nothing ran the app as different people.** The gate compares source with rules and the
   record with a baseline. Neither sends a request as one person and then as another.

The most common data exposure in AI-built applications is exactly this class: rows protected by
a per-table rule that was left out or written too broadly, so one signed-in user reads every
other user's records. Terp's architecture already keeps the browser away from the database and
the authorization check away from app code; what remained was the decision itself.

## Decision

### 1. Every table a module serves declares its row access

A table model carries `row_access: ClassVar[RowAccess]`, the same place `rules: ClassVar[Rules]`
lives, in one of three forms:

| Declaration | Who sees a row | Who changes a row | Trait |
|---|---|---|---|
| `RowAccess.owner()` | its owner | its owner | needs `OwnedMixin` |
| `RowAccess.owner(seen_by=Roles.ADMIN)` | its owner, and every caller whose role ranks at or above `seen_by` | its owner | needs `OwnedMixin` |
| `RowAccess.owner_writes(reason="...")` | every caller the module's policy admits | its owner | needs `OwnedMixin` |
| `RowAccess.shared(reason="...")` | every caller the module's policy admits | every caller the module's policy admits | refuses `OwnedMixin` |

The secure answer is the short one. Each wider form carries a sentence saying why, and the
constructor refuses an empty one, as `Policy.public(reason=...)` does. Tenancy and soft delete
still apply underneath: row access is decided among the rows they admit.

The declaration is checked when the class is mapped. An owner form on a model without
`OwnedMixin`, `shared` on one with it, `seen_by` that is not a role, or a `row_access` that is
not a `RowAccess` raises `TypeError` at import, the way a malformed `Rules` does.

*Delegated choice:* `seen_by` takes a role, not a named permission. The read filter runs while a
query is compiled, where a grant lookup would be a second query inside the first; a role is on
the principal already. A per-module role (ADR 0121) does not lift a caller either: both only
narrow what a caller sees, which is the fail-closed direction. A consumer that needs a permission
names itself first. The role must be one the app's permission model registers by that name and
rank (decision 4): `Roles.ADMIN` carries rank 30 whatever the app's ladder says, and a filter
opening rows at one rank while every view shows another is the discrepancy a shadowed policy
role is already refused for.

*Delegated choice:* `seen_by` owes no sentence. It names who reads every row, never who
changes one, and the record pins it per table (decision 6): adding or lowering it is a widening
the owner approves, which is where a reason would be read. A sentence would repeat the role.
`RowAccess.owner(seen_by=Roles.VIEWER)` under a policy that admits viewers reads as
`owner_writes` does and is reviewed the same way, as a `seen_by` change in the record.

### 2. The kernel filters an owner table's reads

The owner read filter is the kernel's own, part of `apply_row_scope` beside soft delete, so it
applies wherever row scope already applies: `base_query`, every ORM read the request session
sees (lazy, eager and joined loads included), the refusal of an unscoped Core read, the check
that a reference points at a row its writer can read (ADR 0178), and a statistic (ADR 0204).
The filter reads whose rows to show from a *reader* only the kernel binds, never from the audit
actor. The audit actor says who a write is stamped with, and `bind_audit_actor` is public; a read
filter keyed on it would show whoever's rows a module chose to name. The request binder binds the
caller, the job runtime binds the actor a job runs as, and the realtime capability binds the
principal a redeemed ticket names, for each message and for each recheck of the connection's
grants and audience. For a table declared `RowAccess.owner(...)`:

- **A request:** the rows its caller owns; for a caller ranking at or above `seen_by`, every row.
  A request with no caller (a public module) reads no row.
- **A job:** the rows its actor owns, its originator or the system actor, in a worker or run
  inline inside the request that enqueued it alike; `seen_by` never lifts a job. A job with no
  actor at all reads the rows nobody owns, which is what that absent actor owns. Production
  refuses to boot without a system actor where background work is declared, so that case is a
  development one, and it reads neither everything nor nothing.
- **A session the kernel opened to serve a caller, read where its reader is not bound:** no
  row. A binding is per context, and a thread, an executor or a fresh context does not inherit
  it, so the request's, a job's and a realtime message's sessions are marked as serving a
  caller, and a read through one off the bound context shows no owner row, as tenancy shows no
  tenant's row. The audit actor bound there decides nothing, because code may bind any.
- **Nothing bound** (a migration, a CLI command, a script): the rows of the actor it binds, or,
  with none, not narrowed. There is no one to narrow to, and work that quietly sees an empty
  database is worse than work that sees what it was written for.
- **A row with no owner** (`owner_id` is null, written outside any actor): only a caller who
  clears `seen_by`, a job with no actor, and a context nothing is bound for, see it. The removed
  opt-in filter showed such a row to everyone; that was the wider reading.

A model that composes `OwnedMixin` and declares nothing is filtered as `RowAccess.owner()`: the
trait says its rows have owners, and the secure reading of that is the default. A served model
is refused at composition anyway (decision 4); this covers a model no declared service binds.

A job runs as its originator or as the system actor, so it sees what that actor owns. That is
ADR 0109's position applied to reads: a system actor is not an ownership bypass, and cross-owner
maintenance still has no supported route. A job's envelope takes its actor from the audit actor,
which code may rebind, so where a reader is bound an enqueue naming any other actor is refused:
through `enqueue`, and through any queue an envelope is handed to directly. A job runs as the
caller that enqueues it; work that must run as another actor is scheduled, where nothing is
bound.

Another owner's row is not found rather than forbidden, for reading and for changing: the write
gate never sees a row the read filter hid. A row is forbidden only to a caller who can see it,
which is a `seen_by` caller or an `owner_writes` table.

One read goes past the filter: a read another decision already authorized, for one model, for the
length of one block. The files capability is its consumer. A file served through a declared
reference on a row its caller was allowed to load (ADR 0057), and the bytes an app-signed link
names (ADR 0201), were authorized before the file's row is read, and the reader is not the file's
owner in either. A declared reference is followed as the referencing row stores it, read under
that row's own scope: the stored value is one its writer was authorized to bind, while the object
a caller hands in may be built in memory, hidden from them, or changed and not saved, and each of
those is a 404. Tenancy, soft delete, every scope predicate and the write gate still apply inside
the block. The vouch covers that read and never a write: a flush inside the block, whose checks
judge a pending change (the reference checks of ADR 0057 and 0178), is judged without it. An
app-signed link is minted only for a file a read through the minting session finds now, under
the owner filter or inside such a block, since the public route serves what a live link names.

The binders and the vouched read live in `terp.core._internal`. `no_internal_imports` refuses an
app module that namespace however its source spells it: imported (`from terp.core import
_internal` too), imported by a string, read as an attribute of the framework, or named as one
part of a dotted or `module:attr` path in a string, as `pkgutil.resolve_name("terp.core:_internal.row_reader")`
names it. A string is read as literals put together (`+`, `%`, an f-string, `str.join`), and
text with whitespace in it is prose, never a path. It refuses the control names too, wherever a
module that imported them would hand them on (a module's own imports are attributes of it):
imported from that module, read as its attribute, or named in a string, as `getattr(kernel,
"bind_request_reader")` names one. The request binder factory, which binds whichever
principal it is handed, is one of those names and is no longer exported from `terp.core.app`.
The rule reads every file under an app root, `tests/` and `migrations/` included: both are
importable, so a reach placed there and re-exported is the same reach. That is a build-time
control and the only one: nothing at runtime tells the kernel's call of a binder from an app
module's. A name computed at run time, an object found through the interpreter's state, and a
framework module's private helper reached by its underscore name (the realtime router's message
runners, which serve the ticket they are handed; the files capability's link sealing domain)
are beyond what the rule holds, and its recorded residuals say so.

*Delegated choice:* the kernel and the checker may spell the control names. `terp.core` defines
them, and `terp.arch` keeps its own copy to refuse them by, since it does not depend on
`terp-core`. So the framework's own scan of those two packages is not held to the spelled forms.
That scan says so with a flag on the root it walks (`ScanRoot(..., defines_controls=True)`), never
with a package name: a root an app declares is named after its directory, so a package name would
let an app call a directory `terp.core` and take the exemption. `terp check`, which `terp verify`
runs in an app's CI, never sets the flag, and nothing an app declares can. An app's own test that
builds a root with the flag quiets that test only, not the gate.

*Delegated choice:* reads by a `seen_by` caller are not written to the audit trail. ADR 0118
keeps disclosure deliberate per endpoint, because emitting one on every list read would bury the
reportable events. The role that sees every row is in the record instead (decision 6), where a
reviewer approves it once.

### 3. `register_owner_read_scope()` is removed

It was a second way to the same thing, app-wide where the question is per table. Its reason for
being opt-in, that administrators expected to see each other's rows would find their screens
emptied, is answered per table by `seen_by` or by `owner_writes`.

### 4. Composition refuses a served table that has not decided

`create_app` raises `BootError` when a model bound by a mounted module's declared service has no
`row_access`, naming the model and the three forms, and when one's `seen_by` is not a role the
app's permission model registers by that name and rank. This is the runtime half the build-time
rule pairs with, in the shape of the background-job ownership check, which reads the same edge.

Every table a capability ships declares its row access. The framework's own scan of each
capability runs the build-time rule over it, and a framework test holds each declaration to
its trait:

- `File` is `RowAccess.owner()`: an uploader sees and changes their own files. The files policy
  admits only administrators, so `seen_by=Roles.ADMIN` would have changed nothing; administrators
  no longer list, open or download each other's uploads. The audit trail, which every
  administrator reads, still records each upload's file id and uploader, as it records every
  write. A file a job stores is its actor's, so one a scheduled job
  stores is reached through the row that references it, never through the files API.
- `WebhookSubscription` is `owner_writes`: an event is delivered to every subscription, whoever
  registered it, and administrators manage integrations together.
- The access, audit, groups, identity, leases, MFA, outbox, sync and webhook-delivery tables are
  `shared`, each with its reason.

*Delegated choice:* the capabilities do not declare their services in this change, so the
composition refusal does not reach their tables and the record shows no `rows` for them. Declaring
them is right, and it is a change of its own: a capability with jobs whose service bound a table
without owners would be refused by the background-job ownership check (ADR 0109), which has to be
answered for that capability first. The framework test stands in until then.

### 5. A rule refuses the undeclared form

`tables_declare_row_access` reads every table model in app source and refuses one that does not
declare `row_access` as a call to one of the three forms, a wider form whose `reason` is not a
non-empty literal, an owner form whose class graph does not reach `OwnedMixin`, and `shared` on
one that does. It reads `RowAccess` as the kernel's only where it plainly is: imported from
`terp.core` under that name with nothing else in the file bound to it, or spelled
`terp.core.RowAccess`. A `RowAccess` the file defines, binds again, imports from elsewhere or
reaches through another module is refused, because its `owner()` may return any form, and the
source would say owner-only while the table runs wider. It has no opt-out marker: its way out is its own subject, `shared(reason=...)`,
which is visible in the source and in the record. It joins `RULES_WITHOUT_AN_OPT_OUT`.

The rule reads every table model, served or not, where the boot refusal of decision 4 reads only
the served ones: a table that is defined is one a later module will serve. It follows a class
graph through the app's own classes only. A table whose `OwnedMixin` arrives through a base class
from another package reads as having no owners, and the refusal says so: the author names
`OwnedMixin` among the table's own bases, which also says it where a reader looks.

### 6. The record holds row access and the personal data a route returns

The authority record (`authz-surface.json`) gains, per module, `rows`: each table its declared
services bind, keyed by its database name, with its `access` (`owner`, `owner_writes` or
`shared`) and `seen_by`. Per endpoint it gains `personal`: the names of the fields its response
model declares personal (ADR 0190), read through lists, optionals, unions, mappings and envelopes
such as `Page[T]`, a nested model's field named by its path (`customer.email`).

The check names each change the way it names a policy change, under the subjects it already
has: a table's change under its `module`, a route's personal fields under its `endpoint`.

- **Widens:** an owner table becoming `owner_writes` or `shared`, `owner_writes` becoming
  `shared`, `seen_by` added or lowered, a newly served table that is not `owner`, a route that
  starts returning a personal field.
- **Narrows:** the reverse of each. A form or role the check cannot rank is never read as a
  narrowing, and neither is a table leaving the record: the record holds the tables a module's
  declared services bind, so a table a route still reads can leave it in the same change its
  declaration widens. Leaving is a change for the owner to approve.

**Amended on 2026-12-26: a table that no module lists.** A module can serve several tables and
leave one out of its manifest, and the first record then looks complete. So the start, and the
access report, compare the services with the tables that modules list. Looked at are the loaded
files of each mounted module's package, without its `tests` and `migrations` folders. A service
defined there, on a table that no mounted module lists, stops the start; the message names the
module, the table and the service to add to `ModuleSpec.services`. A second service on a listed
table adds no decision about rows, so it is not asked for.

- **Asked of one module.** A table that two modules list has no owning module, and its status
  moves need one. So the message names the mounted module whose package holds the model, also when
  only another module has a service on it. Where none of them holds it, the message names the
  modules that use it and asks one of them. Where its own module may not list it, no other module
  is asked to.
- **Refused only where listing is the answer.** Two checks refuse some services when they are
  listed: background jobs may only reach services whose rows have an owner (ADR 0109), and a
  module lists only tables that carry its own name. A table that one of them keeps out does not
  stop the start. `terp inspect access` names it as a warning of the module, with the reason.
  This is worked out from the modules that are mounted. A test that mounts one module, whose table
  a job of another module reaches, mounts that other module as well.
- **The same answer at a second start.** A worker, a schedule process and `terp openapi` start the
  app twice, and a file can be loaded in between that an API never loads. So the start looks at
  the files that were loaded when the app first started in that process. A process that loads a
  file of a module before its first start does look at that file. The report looks at everything
  that is loaded when it is made.
- **Found by identity, without importing.** The package comes from `ModuleOwnership` or, for an
  older app, from the file `modules/<name>/module.py` that holds the mounted manifest itself. A
  second app in the same process is not looked at. No file is imported to look into it, so a
  service in a file that nothing has loaded is not seen. Nor is one that a function in another
  file made, because its class belongs to that file. List both by hand. A model that is mapped on a
  select has no table of its own and is not looked at.

A table that is reached only through a relationship is still held by its declaration, the
build-time rule and the check at mapping, and its declaration's diff is in the source, not in the
record.

The reason sentence is not in the record. Its wording moves for honest reasons, and the record
would churn on it until nobody read the diff; the reviewer reads it in the source beside the
record's diff.

A record written before this decision has no `rows` and no `personal`. The check reads the
missing keys as empty and says first that the record predates row access; every served table
and every route returning a personal field then reads as a change nobody reviewed, so an app
upgrading the framework writes its record again, in a change its owner sees. Outside
`ENVIRONMENT=local` the app does not start until it has. The format number stays 1: the keys are
additive, and a reader that checks it keeps working.

*Delegated choice:* personal data is recorded per route, not withheld per reader. A route that
returns a person's email to every caller the policy admits is a decision; recording it makes it
a reviewed one. Withholding a field at serialisation for some readers is a second mechanism with
no consumer yet.

### 7. The running framework is checked against the declarations

A runtime security case, `rows.owner-private`, joins the cases the framework proves by running
them (`tests/runtime_security/`). Over HTTP and real persistence, through the routes `create_app`
composes, a reader sees and changes only their own rows of an owner table, through the list and
its total, the detail route and a relationship loaded lazily, in a batch and joined; a caller who
clears `seen_by` sees every row and changes only their own; an anonymous caller of a public module
sees none; and a `shared` table shows every row to every admitted caller, so a filter that refused
everything could not pass.

*Delegated choice:* no generic probe is shipped for an app to run against its own routes. The
kernel already refuses, at composition, a route a module serves outside its guard (ADR 0166). A
probe driving every route of an arbitrary app as each role would re-prove that through the app's
own sign-in, rate limits, CSRF and side effects, and would fail for reasons that are not
authority, which teaches its readers to ignore it. For rows it cannot work at all: see *Not done*.

### 8. What an author meets

- `terp new module --profile ...` writes the declaration each profile means: `owner-private` and
  `tenant-owner` write `RowAccess.owner()`; `shared`, `role-gated` and `tenant-private` write
  `RowAccess.shared(reason=...)` with a sentence that states the profile's choice, which the
  author sharpens. The default profile stays `shared`: the declaration makes that choice visible
  in the source and the record instead of leaving it implied.
- `terp guide ownership` explains the three forms, the read filter and `seen_by`, and is the
  recipe every refusal names.
- The example app and the reference app declare every table; the template ships none.

## Consequences

- **Upgrading is a change an owner reviews.** Every table declares its row access; an
  `OwnedMixin` table that declared nothing becomes owner-private on read; the record is written
  again. Tables defined in an app's tests are held to it too where a test serves them. The
  CHANGELOG's upgrade notes give the steps.
- The files capability stops returning other administrators' files. A file served through a
  declared reference or an app-signed link is served as before.
- A job sees what its actor owns. A job that read every owner's rows by accident of the old
  default stops seeing them, which is the point; one that must is a gap to raise, as ADR 0109
  already says.
- Row access joins the record, so a widening of a served table's rows reaches the same owner
  approval as a widening of routes.
- A request reads as its caller whatever audit actor code binds, a job enqueued under a rebound
  audit actor is refused, and a job run inline reads what it reads in a worker. Work handed to a
  thread through a served session reads no owner row; it is given the rows it needs instead.
- Three names change for a module that used them: `build_audit_actor_binder` is no longer
  exported (it is the kernel's alone), `seal_link` takes the session it checks the file through,
  and `as_ticket_principal` is gone (the realtime router binds a message's principal itself).

## Not done

- **A per-app probe of rows or routes** (decision 7). Rows need data, and making valid rows for
  an arbitrary app's tables is not something a generic probe can do reliably: required fields,
  references and business rules differ per table. A probe that skipped most tables would read as
  coverage it is not. Row filtering is proven once, in the framework's runtime case, and held per
  app by the declaration, the build-time rule, the composition refusal and the record.
- **Capabilities declaring their services** (decision 4).
- **`seen_by` by named permission or per-module role** (decision 1).
- **Holding a declaration changed after its class body.** `Model.row_access = ...` assigned
  later, or set by an app base's `__init_subclass__`, is seen by neither the build-time rule,
  which reads the class body, nor the check at mapping, which has run. The record still shows
  the form the app runs with, and the rule's residuals say so.
- **Personal fields in dataclass or `TypedDict` response models.** The record reads them from
  pydantic models only.
- **Withholding a personal field from some readers at runtime** (decision 6).
- **A runtime refusal of a reader bound outside the kernel** (decision 2). The binders and the
  vouched read are kept from app modules at build time only, so a name computed at run time
  gets past them; `no_internal_imports` records that among its residuals.
- **Holding an app to the framework's public names.** No rule refuses an app module an
  underscore-private name of a framework module, so the realtime router's message runners and
  the files link domain, which serve or seal for what they are handed, are kept from apps by
  convention only. Refusing framework private names in app source is a rule of its own.
- **An external security review** of these seams is still to be done.

## Alternatives considered

- **Make owner-private the default for `OwnedMixin` and stop there.** It fixes the files case
  and leaves every table without owners undecided, which is the larger half.
- **Declare row access on the `ModuleSpec`.** The rows are the table's, and the filter applies
  to the table wherever it is read: a job, another module across a declared edge, a statistic.
  A declaration on the module would have to be looked up from the table at every read.
- **Audit every read by a `seen_by` caller.** See decision 2: it buries the trail ADR 0118 keeps
  usable.
- **An opt-out marker for the rule.** A marker would be a second way to say `shared`, invisible
  to the running app and to the record.
