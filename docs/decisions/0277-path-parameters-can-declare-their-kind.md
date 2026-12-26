# 0277 — Path parameters can declare their kind

- **Status:** Proposed on 2026-12-24. Accepted when it is merged. Held by `routeParams.test.ts` and
  `routes-codegen.test.js` in `packages/frontend/contract`, and by `router.test.tsx`,
  `screens/openScreens.test.tsx` and `screens/buttons.test.tsx` in `packages/frontend/react-core`.
- **Date:** 2026-12-24.
- **Extends:** [ADR 0092](0092-typed-route-params.md), whose table knows the names of the parameters
  and takes any text for each.
- **Relates:** [ADR 0257](0257-verified-means-every-read-and-every-screen-was-opened-once.md) and
  [ADR 0272](0272-a-button-that-is-always-refused-is-found.md), whose check opens each screen with a
  value that has the declared kind.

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
on direct visits. An address with another kind of value shows a page that says the
item could not be found, or the view the route names as `invalidParamsView`. The
access restrictions of the route apply to both. A client
can resolve an old key against an immutable record and replace the old URL.
When the old key is ambiguous, ask the user to select the record again.

## Adoption and limits

The template's script is `terp-routes --require-params`. `copier update` writes that
line into every app, also one that has routes from before. So the flag asks for a
declaration on each route that the committed table does not already hold without one.
A new app's table holds only its start page, and there it asks for every route. An app
that exists keeps its routes and their string contract, and declares each new one. The
command names the routes it keeps. Somebody who edits the generated file by hand can get
past this, as past the table itself. A module that is imported declares all of its own.

An existing app can declare its older routes one at a time, each with the routes below it:
a screen below a declared route that reads that route's parameters stops with an error at
a wrong value, for only its own route can show the page for one. A recovery view without
declared kinds is refused, because no address would open it. Inspection suggests kinds
and flags possible positions for human review.
The framework can check a declared format. Only an application can establish that
the key stays with its record after edits. Cover that behavior in application tests.
The server remains responsible for authorization and validation.

## The check that opens every screen

`frontend-screens` opens a route that no link led to with the id of an example row. It
takes only an id of the declared kind. The id of a row is a UUID, which is a slug too. For
a route that takes an integer there is none, so the check names that route as not opened
until a link leads to it. That is no fault of the app, so it is not red. A link on a screen that gives a route another kind of value is red:
its screen opens for nobody. Where that value is the text of an example row, or a slug that
holds one, it is named and not judged: this check made up that text. Where two routes take
the address, the check asks the one that the router opens. A recovery view is opened where
a link leads to it. The link is then named, for an app should link to the record itself,
and the route does not count as opened.
