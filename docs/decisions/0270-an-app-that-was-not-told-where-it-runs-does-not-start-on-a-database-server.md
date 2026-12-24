# 0270 — An app that was not told where it runs does not start on a database server

- **Status:** Proposed on 2026-12-24. Accepted when it is merged. Held by
  `tests/architecture/test_missing_settings.py`.
- **Date:** 2026-12-24.
- **Amends:** the guardrails of `terp.core.config` as
  [ADR 0062](0062-production-deployment-profile.md) and
  [ADR 0069](0069-verified-database-dialects-and-schema-direction.md) describe them. Everything
  production refused, it still refuses.
- **Relates:** [ADR 0222](0222-a-refused-start-names-every-refusal-at-once.md), whose list of refusals gets
  one more. [ADR 0184](0184-a-deployment-declares-its-units.md) leaves open what `staging`
  guarantees. Decision 4 here is a part of that answer. The rest stays open there.

## Context

`ENVIRONMENT` is `local` when nobody sets it. That is right for a fresh checkout, which has to
start without any setting. It is wrong for an app that has a real database and whose settings were
forgotten. That app started on the values meant for development and said nothing.

Tried with a freshly generated app:

| Given to the process | Before | Now |
|---|---|---|
| nothing | starts as `local`, database in memory | the same |
| `ENVIRONMENT` with an empty value | the same as nothing, also in an image that says `production` | refused, names `ENVIRONMENT` |
| the address of a database server, no `ENVIRONMENT` | starts as `local` on that database, with development defaults | refused, names `ENVIRONMENT` |
| `ENVIRONMENT=staging` alone | starts, database in memory, with development defaults | refused, names `SECRET_KEY` and `DATABASE_URL` |
| `ENVIRONMENT=production` alone | refused; says that SQLite is not allowed | refused; says that both are not set |
| `ENVIRONMENT=local`, or an SQLite `DATABASE_URL` alone | starts | the same |

An app that is deployed as Terp generates it was never in this table. The last stage of its image
says `ENVIRONMENT=production` (held by `test_prod_profile.py`), and so do the compose profile and
the resolved deployment. This is about an app that is hosted another way: a service on a server
that somebody starts by hand, an image of its own, a form in a hosting panel with an empty field.

## Decision

1. **`create_app` refuses when `ENVIRONMENT` was given nowhere and `DATABASE_URL` is not SQLite.**
   The sentence names both settings and says what to write: `ENVIRONMENT=production` where people
   use the app, `ENVIRONMENT=local` where it is developed. A line in `.env` counts as given.
2. **`create_app` refuses when the process has an empty `ENVIRONMENT`**, whatever the database. The
   settings skip an empty value, so it also hides the one an image sets. Where `.env` does give a
   value, the app was told, and it starts on that value. A value that enters the process after the
   settings were read, as a test's `conftest.py` gives it, is not read, and is not called empty.
3. **Both are ordinary boot refusals** (ADR 0222): a `BootError`, reported together with the
   others, before the database is looked at. They hold for every process that builds the app: the
   API, a worker, a scheduler, and a command such as `terp secrets reseal`.
4. **`staging` refuses a `SECRET_KEY` or a `DATABASE_URL` that was not given, and a `SECRET_KEY`
   that is empty or an example value.** A short key of its own, SQLite by name and `DEBUG` stay
   allowed there.
5. **`production` names what was not given first**, as "SECRET_KEY is not set" and "DATABASE_URL is
   not set", in the one sentence it already had. It no longer judges the value it fell back to,
   and does not compare the lists of previous keys with it.
6. **Only names are printed, never a value.**

The database is the sign, and not a new setting. A process on a database server is not a fresh
checkout: the README and `.env.example` name SQLite as the way to work without Docker, and the
Compose workbench says `ENVIRONMENT: local` itself, as every release of the template has.

The first two stand in `create_app`, and not in the settings. The settings are read when `terp.core`
is imported, so a refusal there would also stop `terp --version`, `terp guide` and `terp migrate`,
which serve nobody. `staging` stands in the settings, beside `production`: a process that says
`staging` has said that it is not a developer's.

## Consequences

- An app that is hosted another way without `ENVIRONMENT` does not start after the upgrade until the
  line is there. That is meant. The upgrade notes name the lines to add, and how to seal stored
  values again when the app gets a new key.
- A developer who works on a database server of their own, also one on the same machine, adds
  `ENVIRONMENT=local` to `.env` once.
- A test that starts an app with only `ENVIRONMENT=staging`, or with the address of a server and no
  `ENVIRONMENT`, gives the missing setting. Six of this repository's own test files did. Three of
  them put the address on the settings object, so they were red only where a PostgreSQL server is
  given. The suite now forgets before each test that an earlier one set `ENVIRONMENT`. Otherwise
  such a test passes or fails by its place in the run.
- An app's own tests, `terp dev`, `terp verify` and the other commands do not change in a checkout
  that follows the README.
- `terp migrate` still runs on a server without `ENVIRONMENT`. It builds no app.

There is no migration and no new setting.

## Alternatives considered

- **A setting such as `TERP_REQUIRE_SETTINGS=1` in the image.** The image already says `production`,
  which refuses. A second word for the same thing can disagree with the first, and does not help an
  app whose image is not ours.
- **`production` as the default.** Every checkout, test suite and command would need a setting first.
- **An exception for a database on the same machine.** An app that is hosted by hand often has its
  database there.
- **A warning instead of a refusal.** It goes to a log that nobody reads as long as the app works,
  and the app works.
- **A random key for each process when none is given.** Two processes of one app would not accept
  each other's sessions, and what one sealed the other could not open.
- **Reading the settings later than at import.** It changes when every app meets a refusal, and
  answers none of the cases above.
