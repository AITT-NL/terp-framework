# 0252 — The general request limit is sized for an office behind one address

- **Status** Proposed
- **Date** 2026-12-22
- **Related decisions** 0115, 0138, 0140

## Problem

The general request limit counts requests per client address, and allowed 240 a minute. Everybody
in an office reaches an application from one address.

In a load test, 25 simulated people behind one address each opened a page about every six seconds.
In one minute the limit counted 658 requests and answered 418 of them with a 429. The people had
signed in one after the other during the first half of that minute. In the second half all of them
were at work, at a pace of about 830 requests a minute. The limit left each person fewer than ten a
minute, and that refuses ordinary work.

The person who meets it sees "too many requests" after doing nothing unusual, and it goes away
by itself. That makes it hard to recognise and easy to report as a slow application.

## Decision

The general limit is **1,200 requests a minute for one address**, twenty a second. The window
stays 60 seconds.

That is 44% above the pace of those 25 people. In the same kind of test on the new limit they made
790 and 795 requests in two consecutive minutes, and none was refused.

It does not hold every office. A page that is loaded afresh costs two requests more than a page
somebody goes to inside the application: the browser restores the session, and asks who the person
is. Two offices of 25 that loaded every page afresh, again every six seconds, made between 1,130 and
1,210 requests a minute. One was refused nothing, the other 20 requests of 2,607. A larger or busier
office needs a higher number, and the application sets it.

- **An application that gives its own number of requests keeps it.** One that sets no `rate_limit`
  gets the new number when it upgrades. So does `RateLimit()` without a number, or with only a
  window, wherever it is written. `SecurityConfig(rate_limit=RateLimit(requests=240))` is the old
  limit.
- **A route that checks a credential keeps its own thirty a minute.** `RateLimit.credentials()`
  does not follow the general limit, and nothing about it changes.
- **`RateLimit.general()` follows**, in a bucket of its own: the public link of the files
  capability, which a media player reads with many small requests.

## The routes nobody has to sign in for

The limit counts HTTP requests. The higher number was held against every HTTP route the framework
serves without a sign-in:

| Route | Limit | Why that is right |
|---|---|---|
| `/auth/login`, `/auth/native/login`, `/auth/token`, the OIDC mount, and for self-service accounts `/sign-up`, `/verify`, `/password-reset` and `/password-reset/confirm` | 30, their own | They check something a person can guess, or do work that is expensive on purpose |
| `/auth/refresh`, `/auth/logout` and their native twins | general | Each looks up a long random token. `/auth/refresh` runs on every page load, so an office needs the room there most |
| `/files/link/…` | general, own bucket | The link is sealed, and opening it is cheap |
| `/realtime/sse/…` | general | A ticket is random, works once and lives for 30 seconds |
| `/health/live`, `/health/ready` | general | The first asks nothing. The second asks the database and the shared stores one small question each |
| `/`, and where the application shows its documentation `/docs`, `/docs/oauth2-redirect`, `/redoc` and `/openapi.json` | general | Each gives everybody the same text |

None of these needs a lower number. The second factor is asked inside the two sign-in routes, so it
has their thirty and the back-off per account.

`/health/detail` stands apart. It is not there until an application switches it on, for an internal
network, and what a request costs depends on what the installed capabilities report. An application
that serves it gives it a limit of its own:
`SecurityConfig(rate_limit_overrides={"/health/detail": RateLimit(requests=60)})`.

An application's own public route follows the general limit too. If one request there costs more
than a query, declare a limit for it: `ModuleSpec(rate_limit={"/quote": RateLimit(requests=60)})`.
Name the route and not its mount, because a key covers every route below it (ADR 0140).

## Not done

- **A limit per signed-in person.** The limiter runs before anybody is identified, and ADR 0115
  decided to count per address. That stays.
- **A limit that grows with the number of people.** The application would have to be told how many
  people share an address, and nobody knows that when it is set up.
- **A larger window with the same average.** A page asks for several things at once, so a longer
  window would hold back a burst no better and refuse for longer.

## Consequences

One address can now make five times as many ordinary requests before it is refused. Several API
processes without a shared store each count for themselves, as before.
