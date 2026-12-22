# 0244 — Record writes and editor drafts

- **Status** Proposed
- **Date** 2026-12-17
- **Related decisions** 0029, 0038, 0230, 0238

## Problem

The default CRUD path committed before it built its response. A rejected projection
could leave a changed row behind. A caller could also lose an assignment between
admission and commit. A retry in either situation can do real damage.

## Decision

Use `WriteSessionDep` on HTTP handlers that write and return a DTO. The transaction
closes after serialization and before sending the response. Group service calls
outside HTTP with `write_transaction(session)`.
A service called alone still owns its commit. Nested calls share a guarded session,
flush for constraint and version checks, and leave the outer unit to commit. A
failed projection rolls back the rows, database audit records and outbox together.
Uploads keep the projection inside their blob compensation block.

Check the protected route at admission and again after flush. Preserve separate checks
for named grants, the ownership of a transition, relationship keys and revocable
credentials. Released savepoints contribute their checks to the parent. Checks run
with writes disabled on guarded sessions. A custom identity provider can register a
live check with `retain_write_check`. Read current values from the authoritative store.

Declare UUID paths with `RowAccess.related`. Within the existing scope any matching
path for that operation suffices. For example, an assignee can edit while project
members can read. A participant link can confer read access to a single record.
Write and delete default to empty. Both the persisted and proposed keys must qualify.
A parent path inherits row visibility. Keep policy, tenant predicates, business
filters and any stronger action requirements explicit. Protect the membership
table itself against self-enrolment.

For ordinary updates, project `available_transitions(session, row)` from the
existing rules and module policy. Call it for visible rows only. A custom action
may narrow the choices further. On submission check the version, grants and
invariants again. A draft belongs to a caller, workspace and record. A background
read cannot silently rebase a dirty draft. After an interrupted response the user
can fetch the persisted row and explicitly discard or reconcile changes.

A refusal asks for a fresh row only when the record has a newer version. A business rule
answers 409 as well, and refuses the same draft on a fresh row, so sending the user back to
the latest copy never ends. The editor keeps such a draft, reports the reason and lets the
user change it.

## Boundaries and verification

These checks see changes visible to the database transaction at its last check.
Stronger ordering with a concurrent revocation requires a shared locking protocol
or equivalent isolation in the authority store. A network failure after commit
can still lose a reply. External effects need an outbox or explicit compensation.

Run `tests/architecture/test_record_adoption.py` for the starter and shipped
routers. The CRUD regression uses a durable audit sink and outbox. The relationship
and transition suites run on SQLite and PostgreSQL. The quote example compares
live responses with its own operation matrix. The notes editor and the generated
module exercise the React hook.
