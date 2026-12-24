# 0277 — Path parameters can declare their kind

Proposed 2026-12-24. Extends [ADR 0092](0092-typed-route-params.md).

## Context

A bookmarked item can change when a list loses an earlier entry. A generated path
that accepts any string for the item's key will accept the old position too. The
route can still resolve successfully and show the wrong record.

Different clients have different keys. A catalogue can use an external integer
or a slug. An edition number can be a meaningful part of an address. The name
of a path segment cannot settle which of these cases it represents.

## Decision

Use the stable resource key in links to individual records. Use the record's UUID
for a Terp table. A route may declare a complete literal `params` map alongside
`path` and `view`. The client chooses `uuid`, `integer`, `slug` or `string` for
each parameter. Values remain URL text. The contract package supplies the same
checks to the generator and to adapters.

The generated types distinguish checked values from raw strings. React checks
declared parameters before navigation and before mounting a destination, including
on direct visits. Access restrictions apply to recovery views as well. A client
can resolve an old key against an immutable record and replace the old URL.
When the old key is ambiguous, ask the user to select the record again.

## Adoption and limits

The new project template uses `terp-routes --require-params`. Existing projects
can inspect and adopt one route at a time. Undeclared routes keep their string
contract. Inspection suggests kinds and flags possible positions for human review.
The framework can check a declared format. Only an application can establish that
the key stays with its record after edits. Cover that behavior in application tests.
The server remains responsible for authorization and validation.
