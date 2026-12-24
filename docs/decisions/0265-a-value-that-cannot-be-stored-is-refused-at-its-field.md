# 0265 — A value that cannot be stored is refused at its field, and a late refusal is a conflict

- **Status:** Proposed on 2026-12-24. Accepted when it is merged. Held by
  `tests/architecture/test_request_values.py`, `test_storable_values.py`, `test_late_refusals.py`,
  `test_undeclared_roles.py` and `test_cli_grants.py`, on SQLite and, where the databases differ, on
  PostgreSQL.
- **Date:** 2026-12-24.
- **Amends:**
  [ADR 0152](0152-a-json-body-carries-only-finite-numbers.md): its layer is now called
  `RequestValuesMiddleware`, and it looks at texts as well.
  [ADR 0253](0253-an-empty-required-value-is-refused-at-its-field-and-a-refusal-names-its-rule.md):
  a deferred constraint that refuses the commit of `write_transaction` was not covered there. It is
  now a 409.
  [ADR 0022](0022-role-model-agnostic-and-tenant-aware-login.md): a rank the app does not declare is
  refused where it is given, and has an answer of its own at sign-in.
- **Relates:** [ADR 0188](0188-every-log-line-is-a-record-of-one-versioned-schema.md) (the record an
  error is written in), [ADR 0190](0190-a-field-declares-itself-personal.md) (values stay out of
  the log), [ADR 0196](0196-a-person-can-open-prove-recover-and-close-their-own-account.md)
  (accounts people open themselves),
  [ADR 0222](0222-a-refused-start-names-every-refusal-at-once.md) (a refused start names every refusal).

## Context

Some requests ended in "An unexpected error occurred." although nothing in the app was broken. The
person who sent them could have put them right, had the answer said what to change.

- A text copied from another program can carry a character that is not visible and that PostgreSQL
  does not keep. A number can have a digit too many for its column. The database refused the
  statement, and its answer names no field.
- Two people change the same row. A service that saves notices that and answers with a 409. When the
  ORM noticed it first, while it wrote the change ahead of a query, nobody turned it into one. The
  same held for a constraint that the database checks only at the commit.
- An app stops declaring a role that some accounts still have, or an administrator types a rank that
  no role has. That was accepted, and the person could not sign in.

## Decision

### Values

1. **A text that cannot be stored does not reach a route.** The layer of ADR 0152 already reads every
   JSON body once. It now also refuses a text that holds a zero character or half of a character
   pair, in a JSON body, a URL-encoded form, the query or the path. The answer is a 422 with the
   code `value_not_storable`, and it names the place:

   ```json
   {"code": "value_not_storable",
    "detail": "rows.0.note: This text holds a character that cannot be stored. Remove it, or type the text again.",
    "request_id": "...",
    "details": [{"code": "value_not_storable", "loc": "rows.0.note",
                 "msg": "This text holds a character that cannot be stored. Remove it, or type the text again."}]}
   ```

   A module that sets `ModuleSpec.large_body_after_guard` reads its bodies itself, after the guard
   (ADR 0251). A body typed as a URL-encoded form is therefore not read before the guard there: a
   client can give that type to a file it sends as it is. A text in it is judged when its row is
   written.

   The rule is one rule for every text. It also holds for a free JSON field, and on SQLite, which
   would keep the character: an app gets the same answer where it is developed and where it runs.
2. **A row is judged before it is sent.** Where ADR 0253 looks for an empty required field, the
   ORM's own write now also looks at texts, whole numbers and decimals with a precision. This holds
   for every way in: a multipart form, a job, a command. The answer is the same 422, with a sentence
   such as "count is a number outside -2147483648 to 2147483647."
   - Only what the database in use refuses is refused. SQLite keeps a number over 32 bits, so it is
     still accepted there.
   - A decimal is refused when it has a digit too many after the database has rounded it to its
     scale.
   - An update is judged on the fields it changes. A row that is stored keeps its other values.
   - A column type of the app's own is not judged. It changes the value on its way to the database.
   - A class that an app maps to a query, an alias or a join is judged on the columns the ORM writes
     for it. A value of another table that it only shows is not judged.
3. **A declared filter on a column of whole numbers never refuses a whole number for its size.** No
   row holds that number, and that is the answer: "equal to" finds nothing and "smaller than" finds
   every row. An ordinary number keeps its statement.
4. **No refusal repeats the value**, in the answer or in the log.

### Late refusals and unexpected errors

5. **What the database refuses at the commit is a conflict.** `write_transaction` and
   `WriteSessionDep` raise a `ConflictError`, with the database's error as its cause. The log names
   the constraint and the table. The database's own words are left out there, because a trigger can
   write a row's values in them and the commit does not know which values are personal.
6. **A row that somebody else changed is a 409 `stale_data`**, whoever notices it.
7. **The sentence of a 409 says which kind of rule refused.** A check rule of the database gets "This
   write breaks a rule the database holds for its values." The sentence for a unique or referential
   constraint is unchanged, word for word.
8. **An unexpected error is still a 500, and its answer passes the same layers as every other
   answer.** A browser app on another address can therefore read it, with its request id. Starlette's
   own `ServerErrorMiddleware` stands a second time in the stack for this, inside the CORS layer. The
   error itself goes on to the server as before, and there is still one record of it in the log.

### Roles

9. **An account whose rank no role of the app has is refused with `undeclared_role`**, a 403: "This
   account has a role that this app does not have. Ask an administrator to give it another role." It
   is the answer to a sign-in, a refresh, a single sign-on and a service account, after the
   credential was checked. The log names the account, its rank and the declared ranks.
10. **Such a rank is refused where it is given.** The users API answers with a 400 `validation_failed`
    and lists the declared roles in `details`, as the access API does for a permission. `terp user
    create` and `terp service-account create` name them in their message. `terp grant add` stores a
    grant for an account that has such a rank already, and warns that it has no effect yet. An app
    that was put together without `create_app` has declared no roles to ask, and is not checked.
11. **An app that opens accounts by itself declares the role they get.** An account a visitor opens
    gets the viewer's rank, 10. If the app declares no role with that rank and admits new accounts
    without approval, `create_app` refuses to start and says what to declare. With
    `SelfService(requires_approval=True)` it starts, because an administrator gives each account its
    role. An app whose own `UsersService` has its own `create_verified` starts as well: it can give
    another role there, which only that service knows. If it gives none, decision 9 answers.

## Consequences

- A client gets a refusal it can show at the field, where it got an unexpected error.
- A JSON field that takes any content refuses a zero character inside it. In some columns it was
  stored.
- A route that reads the bytes of its body itself refuses a zero byte when the client typed the body
  as a URL-encoded form, unless its module sets `large_body_after_guard`. A type that is
  neither a form nor JSON is not read.
- Code around `write_transaction` that catches `IntegrityError` for a deferred constraint catches
  `ConflictError` instead.
- A clean JSON body costs one search through its bytes. Only a body that may hold such a character
  is walked to find the place.
- An ordinary request costs the same. A create over HTTP takes 10.5 ms of processor time against
  10.7 ms before, and a list with one filter 12.5 ms against 12.4 ms. That is the median of five
  processes before and after by turns, against PostgreSQL. The turns of one kind differ by up to
  1.2 ms.
- There is no setting to turn it off, and no migration.

## Alternatives considered

- **One handler that turns the database's data errors into a 422.** The same class of errors holds a
  division by zero in an app's own query. It would blame the caller for the app's mistake, and it
  cannot name the field.
- **A handler for every `IntegrityError`.** ADR 0253 decided against it for the same reason. One that
  reaches the top is a write that went around the service, and stays a 500.
- **Limits for numbers in the API contract.** A new limit changes the contract of every list of every
  app.
- **Only the check on the row.** A search and a sign-in read before anything is written.
- **Removing the character.** The client would get another text back than it sent.
- **Giving a visitor's account the lowest role the app declares.** In an app that declares one role,
  that is the role that may do everything.
- **A layer of our own for the unexpected error.** Starlette's does what is needed: it calls the
  handler, sends the answer when none has begun, and raises the error again.

## Not covered

- Dates and the types inside a JSON column are not judged, and neither is the length of a text. The
  texts in an array column and a Python `float` for a decimal column are not judged either.
- A bulk write or a Core statement does not pass the check on the row, as in ADR 0253. A refusal of
  the database there is an unexpected error.
- An app that lets single sign-on create accounts names their rank itself. That rank is not compared
  with the declared roles at the start. The sign-in is refused with the sentence of decision 9.
- Stored rows are not repaired.
