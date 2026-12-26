# 0257 — "Verified" means that every read and every screen was opened once

- **Status:** Proposed. The half for the reads is built and held by
  `tests/architecture/test_backend_reads*.py` and `tests/architecture/test_example_bodies.py`. The
  half for the screens is built and held by `tests/architecture/test_frontend_screens.py`,
  `tests/architecture/test_served_app.py`, the tests in `packages/frontend/react-core/src/screens/`
  and a step of the CI job `template-acceptance`.
- **Date:** 2026-12-23
- **Amended by:** [ADR 0260](0260-terp-verify-runs-its-static-checks-side-by-side.md) (2026-12-25): an
  app that was not ready to be asked within the two minutes was not judged. Both checks are red with
  exit code 124 then, and not with 1.
  [ADR 0272](0272-a-button-that-is-always-refused-is-found.md) (2026-12-25): the screens are opened once
  more as somebody with the lowest role, and the buttons on them are pressed. A write that the guard of a
  module refuses, and a page that this person may not open, are red.
- **Relates:** [ADR 0069](0069-verified-database-dialects-and-schema-direction.md)
  (an app's migrations also run on SQLite),
  [ADR 0247](0247-the-gate-runs-on-every-cpu-and-measures-every-process.md) (coverage is measured in
  every process, so the check's process ends normally),
  [ADR 0253](0253-an-empty-required-value-is-refused-at-its-field-and-a-refusal-names-its-rule.md)
  (a refusal names its field, and the check's note repeats it).

## Problem

`terp verify` could be green for an app whose main list does not open. Its checks read the source,
and the app's own tests ask for what somebody thought of. Nothing composed the app and asked it for
its lists. Two ordinary mistakes got through:

- A route asks its service for an order that the service does not declare. The list answers 400 to
  every plain request. An order that the service itself names in `default_sort` is refused earlier,
  when the app starts, and this check then shows that refusal.
- A read schema requires a field that the table does not have. The list answers 200 while the table
  is empty, and 500 from the first row on. The types, the rules and the app's own tests are green.

The front end had the same gap. An app's own tests show single components, with answers the tests
make up. In a new app one of them opens the page to sign in, and no other screen. Three ordinary
mistakes got through the type check, the lint and such tests:

- The start page asks for 1,000 rows where the API allows 200. The answer is 422, and the page shows
  that it is loading, for ever.
- A detail screen hands its id over in the wrong place, with a cast that hides it from the type
  check. The request goes out with `{item_id}` in its address, so the screen never opens.
- A setting has a value the framework refuses when the app starts. The browser shows nothing at all.
  The template's test of the first page sees this one too. An app has that test only from the update
  of its template on.

An agent that builds an app reads "verified" as "it works". So does the person who asked for it.

## Decision

**"Verified" means that every read of the app and every screen was opened once, with nothing saved
and with example rows.** Two checks of `terp verify` do it: one opens the reads, one the screens. The
screens are opened with the example rows only: a list without rows shows nothing to open.

### The reads: the check `backend-reads`

It runs in `quick`, `full` and `release`. In `quick` as well, because an agent should hear in the
same turn that a list does not open.

1. **It asks the app itself.** A process of its own composes the app at the project root, on an empty
   SQLite database in a scratch folder, made by the app's own migrations. One administrator signs
   in: the highest declared role, every declared permission, a tenant. That is a real account where
   the app has accounts, and every request carries the token the app's sign-in would give.
2. **It asks every GET operation of the API description once**, with nothing saved.
3. **It saves example rows through the app's own POST operations**, and asks every GET again, now
   also those with the id of a row in the path. It sends two examples to each POST of an app module
   that has no value in its path: first the required fields, then every field. A value comes from
   the API description: the field's own examples, its default, its choices, its format, pattern and
   limits. A field that points at another table gets the id of a row that is already there. The
   rounds go on until nothing new can be saved.
4. **Red is what is wrong whoever asks:** an error nobody handled or a 500, on a read or on a POST
   with an example that fits its description; a page, also one below a row, that refuses a plain
   request over its own sort, filter or paging; no answer within 20 seconds; an app that cannot be
   composed, or whose migrations fail on an empty database. The text names the operation, whether
   rows were there, the error, and a line of the app's own code: the last one the error came
   through, or else the one where the function of the operation starts.
5. **What was not opened is named, and is not red.** Text output shows such a green check with one
   line for each operation of the app's own modules. A read of the framework's capabilities is asked
   too, and named only when it is red.

**A false alarm costs more than a missed mistake here.** The check runs after every turn of an agent
in every app. An agent that is told about a fault that is not there "repairs" working code. So these
are named and not red:

| What happened | Why it says nothing about the app |
|---|---|
| The app calls another host | No connection leaves the process. The note names the host |
| A function, a type, a lock or a statement SQLite does not have; a table or a column that a migration makes only on PostgreSQL; a table with a schema in its name; a moment without its zone, or one that is still text | The app runs on PostgreSQL |
| A variable, a program or a library is missing, or the disk is full | This machine lacks it, and the server may have it |
| A value the caller must choose: a query value, a header, a value in the path that is no id | No value is right for every app |
| Any other refusal, such as a 403, a 404, a 409 or a declared 503 | It can be right for these examples |
| A POST refuses the example, or takes a value of any shape | The note asks for an example of the field: `Field(schema_extra={"examples": [...]})` |
| The check cannot make an example of what a POST takes, such as a schema that must hold itself | It is a limit of the check |
| An app that knows no account the check can make | Every read answers 401 |
| The app's accounts refuse the administrator this check makes | The app may ask more of an account than the check can know |

A table or a column that no migration makes stays red. PostgreSQL misses it as well. What the
database itself said decides that, also where an error of the app's own repeats its words.

**SQL functions have the type PostgreSQL gives them.** SQLite has no date and no exact number:
`func.date` gives a text there and `func.avg` a float. Ordinary lines of a dashboard would fail over
it, such as an average times an amount. So the check tells SQLAlchemy, in its own process, that
`func.date` is a date, that `func.avg` is an exact number unless it is over a float, and that `abs`,
`ceil`, `floor`, `round`, `nullif`, `lag`, `lead`, `first_value` and `last_value` give what they are
given. Such a read is opened, wherever in the app the query stands. The first design excused errors
by their words and by a function's name in the file. It missed a query in another file, and it hid
an amount that the app itself multiplies by a float.

**No connection leaves the process.** An audit hook of Python refuses every connection and every
name that is looked up, and records the host. The engine refuses each database but SQLite, because
the PostgreSQL driver opens its connections in C. The app declares nothing for this.

**The check leaves nothing behind.** The scratch folder holds the database, the report and the files
that the file capability stores on disk. It is removed at the end, also when the app's process was
killed, its time was over, or somebody interrupts `terp verify`. The caller's `DATABASE_URL` is not
read.

**The process always ends.** A read has 20 seconds and the whole round 120. What the round found so
far is written before each request. So a read that never answers does not hide the others. An event
stream or an endless export has opened when its answer has begun, and the check hangs up. The app's
process has a session of its own. What the app started and left running ends with it. It also has a
clock of its own from its first line, so it ends within the time of the round when `terp verify`
itself was killed.

### The screens: the check `frontend-screens`

It runs in `full` and `release`, after `frontend-tests` and before the mutation checks, and alone: it
runs the app's own code and listens on a port (ADR 0260). Not in `quick`: that runs after every turn of
an agent, often with a screen half finished.

1. **The app serves itself.** A process of its own makes the app ready as `backend-reads` does, with the
   same administrator and the same example rows. Then it serves the app on a free port of this
   machine. An address without its last slash is sent on there, as in a browser. The process still
   refuses every connection to the outside. An answer that failed over such a refusal, or over
   something SQLite cannot do, carries the reason in the header `x-terp-excuse`. A screen asks several
   things at once, so the reason goes to the request that has it and to no other. The header
   `x-terp-no-operation` marks a 404 on an address that no operation has, and a 405.
2. **The app starts once, as its `index.html` starts it**, in the frontend's own Vitest with jsdom. The
   test that does it ships in `@terpjs/react-core`. So it finds the React and the router the app
   uses, and it is of the release of the screens it opens. The scripts of the page that a browser runs
   before the entry run here too, also one from the `public` folder. The build's settings come from
   the app's `vite.config.ts`. A `VITE_` value that nothing sets for the tests is the one of
   `.env.production`, or else of `.env.development`. From the configuration of the tests comes what
   lets the app's code load there: `setupFiles`, `globals`, `alias`, `env`, `deps` and `server.deps`.
3. **The app's own router is taken to every route.** A route without a value in its path opens by its
   address. A route with one opens by a link or a row on another screen, or else with the ids of the
   example rows, those of the table it names first. A route has opened when the router stays there. On
   each screen also the first row of the first list and every tab are pressed. An address with a value
   that no answer of the API held stands in the source. It is opened as well, up to ten for one route:
   `/orders/lat` would pass for `/orders/:id`.
4. **Red is what is wrong whoever opens the screen, and only what this check had no hand in.** That is a
   request the server refuses as wrong or fails over, an app that does not start, an address that
   nobody opens, or a screen that fails though the menu, a link or its own fixed address leads there.
   Where the check had a hand in it, by an id it guessed, a stand-in that does nothing or a wait it cut
   short, it is named and not red.

   So these are red. The app does not start, or nothing opens `/`. A screen throws, also into a
   boundary of the app's own, shows an error, shows no page, shows nothing but that it is loading, or
   never stops asking. A request answers 400, 422 or 500, still has a `{name}` in its address, or asks
   for an address or a method that the API does not have, also where the screen hides that. Nobody may
   open the screen, because its role or its permission does not exist. A menu, a link, a row or a tab
   leads to an address no route opens, or two tabs of one strip have one address. A promise fails and
   nothing else explains it. Each thing is said once, with the screens it is on. A request and an error
   also have a line of the app's own, where the error's trace holds one.

   A failure that nobody handled can be heard late, when another screen is open. It is said by itself,
   with the screen on which it was heard, and that screen is judged by what it shows itself.
5. **What was not opened is named, and is not red**, one line for each. The line also says what went
   wrong on the screen. The reason holds for the whole screen: a fault of the app's own beside it is
   in that line and is not red.

| What happened | Why it says nothing about the app |
|---|---|
| A screen shows an error over a refusal such as a 403, a 404 or a 409 | It can be right for this administrator: a page "my hours" of somebody who is no employee. As for the reads |
| No example row fits a route, or no link leads to a route with two values | The check found no address for it |
| An id was tried without a link, and the API refuses it, or the screen fails with it | It is the id of something else. The next kind of row is tried. Where the route names the table of the row, as `/orders/:id` and `/desk/:orderId` do, a screen that fails is red |
| A route leads on to another one | The app may send everybody to one page first. The note says from which screens, and they do not count as opened |
| A request stays open for ten seconds beside the content of the screen | It may wait for news. The next screens do not wait for the same request |
| A screen shows that it is loading beside its content, or alone while it gets the same good answer again and again | A job is being done, and no worker runs here. A list that still waits for its rows is red |
| The screen needs another host, or another database | The check opens no connection to it |
| The app asks its own web server for a file, such as `/config.json` | Only the API is served here. A stand-in for `fetch` in the setup file does not help: `fetch` is always the check's own |
| A request answers 501 to 504 | A declared error of a system that is not there, as for the reads |
| The screen uses what a browser has and jsdom lacks: a name such as `Worker`, a function of `document`, `navigator` or `window`, the place, the camera or the clipboard, a measure of a drawing (`baseVal`), or something jsdom says it cannot do | The note says where a stand-in goes |
| Node cannot load a package that a build can, such as one that imports a style sheet | The note names the package and the setting that loads it: `test.server.deps.inline` in `vitest.config.ts` |
| The error is thrown in a package that has another build for browsers, or a browser would import a module from an address there | Node loads its other build here. The package's own `package.json` says that it has one. The note says to put a stand-in for it in the setup file, with `vi.mock` |
| `index.html` has a script of another host, or one that is not in the `public` folder, and a value is missing on a screen | This check does not run that script. The note names it |
| The screen stays loading after it opened a socket or an event stream | Nothing arrives there in this check |
| A route that declares `search` values fails without them | The app may only link to it with them |
| The app has no `index.html`, or one without a module script with a `src`, or does without the framework's router | Its screens are not known here |
| Five screens did not come to rest, or the time for all of them is over | The other screens were not opened, and the note says so |

**Waiting is counted in turns of the event loop, not on the clock.** A screen is at rest when no request
is open and nothing changed for ten turns. It is stuck when nothing at all happened for 1,500 turns.
That is at least three seconds, and longer on a busy machine. So a busy machine makes the check
slower. Two limits are on the clock. A request that is open for ten seconds beside content is named. A
screen that has no content and still waits after 60 seconds is red, also when its answer is only slow.

**A feature that jsdom lacks is known by its error.** The check fills in the common ones itself:
`matchMedia`, `ResizeObserver`, `IntersectionObserver`, scrolling, dialogs, popovers, `innerText`,
`document.fonts`, `visualViewport`, `animate`, `checkVisibility`, `getBBox` and the lengths in a drawing,
`getClientRects`, `requestIdleCallback`, `sendBeacon` and the address of a file that a screen makes. The
two observers tell once, as in a browser: the element has the size of the page and is in view. For
another feature the error names what is missing, as in `Worker is not defined`. Where a part of
`navigator` is missing, the error only holds what was asked of it: `getCurrentPosition`, or `writeText`.
The check knows those of `geolocation`, `mediaDevices` and `clipboard`. Of any other part the error says
that something is undefined, as for a mistake of the app. That is red until it has a stand-in, and the
report says to put one in `frontend/vitest.setup.ts`.

**The screens open no connection to another host.** `fetch` goes to the served app only. A web socket and
an event stream open, and nothing arrives. `XMLHttpRequest` is taken away. A library that connects
with Node's own sockets, because it finds itself in Node, is refused by a wrapper around them. The host
is named as for `fetch`.

**An app that has no Vitest gets a note.** The check runs only where the `test` script of
`frontend/package.json` runs vitest. An upgrade must not turn red for a tool the app never took. Where
the script does run it and `vitest` or `jsdom` is not installed, the check is red with the command
that installs them.

**This check, and not mutation, answers whether a tab leads somewhere.** `frontend-diff-mutation` asks
whether a test notices a changed line. No test needs to name a wrong address in a menu to have it found
here.

**Nothing of it goes on.** The served app and Vitest both end when the check lets go of their standard
input, also when it is killed. When one of them ends in the middle, the check says that, with the exit
code or the signal, and not that each screen got no answer. The whole check has ten minutes. Vite's
cache and the report go to the scratch folder, which the check removes. Only a check that is killed
leaves that folder.

## What was considered

- **Only an empty database.** It is simpler, and misses the read schema that fails from the first row.
- **The database the app is deployed on.** `quick` runs where no server is. An app's own tests run on
  SQLite as well (ADR 0069).
- **An answer made from `openapi.json`.** It cannot fail where the app fails.
- **A test file in the template.** It does not reach an app that exists.
- **More in `terp smoke` or the conformance suite.** Both need a running stack, and neither is part of
  what an agent runs after each turn.
- **Every sort order, filter and documented value of a parameter.** Tried, and it found nothing that
  the plain request had not found.
- **FastAPI's `TestClient`.** It waits for ever on an event stream, and has no limit on time.
- **A list of operations or screens to leave out.** An app would grow it instead of being repaired.
  What cannot be opened here is already named and not red.
- **A browser for the screens.** It takes minutes, and `full` runs where none is installed.
- **An API for the screens that is made up from `openapi.json`.** It does not refuse 1,000 rows, and its
  rows do not belong together.
- **A new start of the app for each screen.** It costs a sign-in and a start each time, and found
  nothing more.
- **The whole test configuration of the app for the screens.** Its coverage limits, projects and
  reporters come along, and they judge the app's tests. The address it gives the page would move the
  start of the app.
- **Every package loaded by Vite**, with `server.deps.inline: true`. It took longer, and a package in
  CommonJS that another one asks for with `require` is then there twice.
- **The screens once more as the lowest role.** Tried, and it found nothing new. (Amended by
  [ADR 0272](0272-a-button-that-is-always-refused-is-found.md): that holds for opening them, and not for
  pressing their buttons.)

## Consequences

- An app with a read that fails turns red in `quick`, `full` and `release` until it is repaired.
- An app with a screen that does not open turns red in `full` and `release` until it is repaired.
- An app that only composes with certain variables set is red in `quick` as well. It already was in
  `full`, where `decisions` composes it.
- A read that needs another system answers with a declared error when that system is away, not with
  an unhandled one. In production that is a 503 with a sentence in place of a 500.

## Limits

- The check asks whether a read opens, never whether the answer is right. That stays the work of the
  app's tests.
- A library in C that opens its own connection, or a program the app starts, is not held back.
- A POST or a read that writes a file outside the file capability writes it where it always does,
  also in the project.
- When `terp verify` itself is killed, the scratch folder stays in the temporary folder. On Windows a
  program that the app starts and leaves running is not ended. Elsewhere one that starts a session of
  its own is not.
- Some mistakes pass. An error over a date or an id that is still text is always put down to SQLite,
  also where the app itself made the text. So is a missing table or column that a migration names
  which asks for the dialect. An app's own error that names SQLite or PostgreSQL is believed, unless
  the database refused something.
- An average written as text inside a statement, with `literal_column`, carries no type. It is a float
  here, and an amount times that float is red.
- A field that takes any text gets a plain example text. A create that accepts it and then fails on
  it is red: any client can send the same.
- An id in a field that nothing explains, neither a foreign key nor its name, is the
  administrator's. A read that fails because no such row exists is red. A foreign key on the column
  settles it.
- An app that keeps the failure of an earlier call, such as a client that is made once, can fail
  in a later read. That is red: the same happens when the other system is away for a moment.
- One read that waits longer than 20 seconds for news on purpose is red.

- The screens are opened in jsdom, which has no layout. What only shows in a browser, such as a button
  outside the window, is not seen.
- A wrong address behind a button, in a menu that opens or after a form is not seen: only links are read,
  and rows and tabs pressed.
- A link with the id of something else, such as `row.id` where `row.customer_id` belongs, opens a screen
  that finds nothing. It is named and not red. The same 404 comes from an example row that holds an id
  the check had to choose, and in the apps this was tried on no link was wrong in this way.
- A link to a route without a value in its path is not opened with its search values.
- A screen is left when it is at rest. What it asks after a pause of its own is not seen, such as a search
  that waits until nobody has typed for a moment. A failure that comes late is said of the screen that is
  open by then, and one that comes after the last screen is not heard.
- A package that asks at run time whether it runs in Node, and does something else there, is not known by
  its `package.json`. What it throws is red until the app gives it a stand-in in the setup file.
- The connections of a program that the app's own `vite.config.ts` runs are not refused, as in a build.
- A screen that never gives the machine back, as an endless loop does, holds Vitest too. The check then
  ends after its ten minutes and cannot name the screen.
- What a thread that the app started itself calls is held against every request open at that moment. A
  failure of one of them is then named and not red.
- A screen that waits for the first message of a connection that another part of the app opened is red.
  A stand-in for the connection in the setup file of the tests answers it.
- When the check is killed while the app is still composed, the app's process ends once that is done. Where
  the app's own code holds the process in an endless loop, its own clock ends it, about ten minutes after
  it began.
- While Vitest reads the configuration files, Vite writes a copy in `node_modules/.vite-temp` and
  removes it.

## Not done

- Changes, deletes and actions are not pressed, no form is filled in, and no other role or language is
  tried. (Amended by [ADR 0272](0272-a-button-that-is-always-refused-is-found.md): somebody with the
  lowest role does press them, to find what they are always refused.)
