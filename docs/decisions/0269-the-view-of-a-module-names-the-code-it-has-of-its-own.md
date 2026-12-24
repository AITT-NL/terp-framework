# 0269 — The view of a module names the code it has of its own

- **Status:** Proposed on 2026-12-24. Accepted when it is merged. Held by
  `tests/architecture/test_own_code.py` and `test_inspect_decisions.py`.
- **Date:** 2026-12-24.
- **Extends:** [ADR 0233](0233-a-module-names-the-business-decisions-its-owner-reviews.md),
  decision 6: `terp inspect decisions` shows more. The three levels and how they are found stay as
  they are there.
- **Relates:** [ADR 0234](0234-a-modules-decision-set-is-in-the-reviewed-record-and-its-owner-accepts-each-decision-made-in-code.md),
  whose record does not change.

## Context

`terp new module` writes `decisions=Decisions()` into each new module (ADR 0233, decision 9). That
is a claim of the author: this module makes no business decision yet. Take a bookings module whose
service later refuses a booking shorter than two days, in its own `create` and `update`. If nobody
changes the claim, the view repeated it as a fact:

    bookings: declaration-first (declared by the module)
      no business decision

A person or an agent who reads that believes there is nothing more to read.

## Decision

1. **The view names the code in each of the app's own modules.** `terp inspect decisions` reads the
   source of the module's folder. It gives each function, method and lambda with its file and line,
   and the ids of the `Custom` entries whose `implementation` it is:

       bookings: declaration-first, with code of its own (declared by the module)
         names no business decision
         in code, which the declarations do not show:
           BookingService.create  app/modules/bookings/service.py:26
           BookingService.update  app/modules/bookings/service.py:30

   What a function defines inside itself is part of it. The files in `migrations` and `tests` are
   not read, and a lambda that returns a constant is left out.
2. **A plain route is left out.** That is a route whose body hands its request to one standard
   method of a service (`list`, `list_by_cursor`, `get`, `create`, `update`, `delete`,
   `aggregate_page`) and writes the result as a response. It may pass on its parameters, the page
   the caller asks for and a filter whose values are its own parameters. A fixed value, a value of
   the module, a field of the caller, a condition or another call in the body puts it on the list.
   This is a list of what is allowed, so a body of a form that nobody thought of is shown. The price
   is that a route which builds its filter in steps is shown too. Only the body is compared. Another
   decorator on the route, the default of a parameter (`status: str = "open"`) and a dependency can
   decide something too, and do not put the route on the list. A lambda written there has an entry
   of its own. A module that `terp new module` has just written has no code of its own, in every
   profile.
3. **The view names what a module imports from the rest of the app**, as `uses`. A base class, a
   helper or a dependency there can hold code as well. `control_plane` is a package beside the
   app's, meant for declarations. It is not named, so a function that a module takes from there is
   not seen here. A file that cannot be read as Python is named, as `unread`. It is not a problem in
   the sense of ADR 0233, so the check stays green.
4. **The view says what a module names, not what there is.** "no business decision" becomes "names
   no business decision".
5. **The `decisions` check says it in its green text.** One sentence names the modules with code
   that no decision names, whatever their level, also in an app where no module states a level. The
   exit code does not change.
6. **A level stays the author's word.** The levels, `rules-surface.json` and the check at the start
   of the app do not change.

## Consequences

- The disagreement between a claim and the code can be seen. Whether a function holds a business
  rule stays a reader's judgement.
- A module that names every decision it makes in code can still have other functions on the list,
  such as the route that calls the described function. The sentence in the check then stays.
- The list is source, read without running it. Code that a module makes while it runs, or gets from
  a package outside the app, is not on it.
- The JSON gains three keys on each of the app's own modules. A module of a capability has none of
  them.

## Alternatives

- **Be red when a declaration-first module has code that no entry names.** The framework cannot
  tell a business rule from a helper. An app that is in order today would turn red at its upgrade,
  and the short way to green would be a `Custom` entry for each function, each of which its owner
  then has to accept (ADR 0234). The list and the sentence are true without a judgement.
- **A fourth level, or a level that is computed.** The three words are in the published contract, in
  the record of each app and in what an owner accepted. A level says what the author claims and the
  list says what is there. Seeing that they differ takes both.
- **Read the live objects.** Each kind of code (a service method, a validator, an event handler, a
  job) would need its own way of being found, and the next kind would be missed.
- **Compare a route with the text the generator writes today.** A small change of the generator
  would then put the routes of every older app on the list.
- **Count `raise` statements.** A rule can also be a filter or a changed value.
- **Put the places in `rules-surface.json`.** Each moved line would be a difference that stops the
  app from starting.
