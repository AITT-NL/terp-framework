# 0277 — The API contract says what an error looks like

- **Status:** Proposed on 2026-12-24. Accepted when it is merged. Held by
  `tests/architecture/test_error_contract.py`.
- **Date:** 2026-12-24.
- **Amends:** [ADR 0041](0041-frontend-contract-openapi-export-seam.md). `terp openapi` still
  writes the document of the app that `create_app` returns. That document is no longer only what
  FastAPI writes: it names the error answers as well.
- **Relates:** [ADR 0194](0194-an-apps-api-contract-is-committed-and-its-breaking-changes-are-named.md)
  (a changed error answer is a line, never a breaking one),
  [ADR 0253](0253-an-empty-required-value-is-refused-at-its-field-and-a-refusal-names-its-rule.md)
  (one of the 422 answers with the platform's form).

## Context

An error of a Terp app has one form: `code`, `detail` and `request_id`, and `details` when it has
reasons of its own (`build_error_envelope`). `openapi.json` did not say so.

1. **Most errors were not in the document.** The example app's document has 76 operations. 69 of
   them named a 422, and none named any other error. In a study outside this repository about a third of the
   recorded answers had a status the document did not name for that operation. Whoever builds a
   client from the document alone had to guess them.
2. **What it said of a 422 was wrong for a part of them.** It named FastAPI's own form, whose
   `detail` is a list of fields. A 422 the platform or a service gives has a sentence there.
3. **So the typed client gave `error` the type of that list.** `error.detail.map(...)` compiled,
   and failed at run time on a 401 or a 409.

## Decision

1. **Every operation under `/api/v1/` has a `default` answer** with the schema `TerpErrorAnswer`.
   Its `details` is optional and lists `TerpErrorReason`. The two describe exactly what
   `build_error_envelope` and `ErrorDetail.as_dict` write, and a test holds them equal.
2. **FastAPI's 422 becomes "either the list of fields or `TerpErrorAnswer`".** Both are sent.
3. **What a route declares itself stays as it wrote it**, whether that is a `default`, a 422 or
   another status. FastAPI's own 422 is known by being exactly what FastAPI writes.
   **So a route that answers with another success status, a redirect or an empty error says so in
   `responses=`.** The document cannot see such an answer, and would describe it as an error of
   the platform's form. The two download routes of the files module now name their 206, a part of
   the file, and their 416, which has no body.
4. **What is served outside `/api/v1/` is left as it is.** The health answers have a form of
   their own.
5. **The app makes the document.** `create_app` makes a small subclass of `FastAPI` whose
   `openapi()` changes the document once, when FastAPI has made it. `/openapi.json`,
   `terp openapi` and the check at start all ask that method, so they read one document.

### Why `default` and not each status

Three forms were compared on the example app. For the last one a script added the usual statuses
to each operation. Each of the three has the four lines for the download routes.

| Form | Size of the document | Lines in `api-contract` | Breaking |
|---|---|---|---|
| before | 166 KB | | |
| `default` only | 190 KB | 80 | 0 |
| **`default`, and the 422 made right** | **205 KB** | **149** | **0** |
| each status by name | 295 KB | 475 | 0 |

Naming each status makes the document 78% larger, against 23%, and people and agents read it. The list would
still not be sure: a service may raise any of them, and the platform cannot know which. A promise
that is sometimes wrong is worse than none. A client decides by `code`, not by the status.

## Rejected

- **`include_router(responses=...)`.** FastAPI leaves out its own 422 as soon as a `default` is
  declared, so the list of fields would no longer be in the document.
- **One form for the 422 as well.** It changes an answer that every client reads today, to get a
  tidier document.
- **An option to switch it on.** There would be two kinds of contract, and whoever needs this
  would not find it.
- **Replacing `app.openapi` on the instance.** The type checker refuses it without a marker.

## Consequences

- The example app's document grows from 165,630 to 204,534 bytes. Making it takes about 1 ms more
  processor time, on about 104, once per process.
- A committed `openapi.json` is out of date after the upgrade, until somebody runs `terp openapi`.
  The same release asks for that already (ADR 0253).
- Code that reads `error.detail` of a typed error as a list stops compiling. It has to ask
  `Array.isArray(error.detail)` first, or use `unwrap`, which reads both forms.
- `create_app` no longer calls `FastAPI(...)` by that name, so the rule `no_app_instantiation` finds
  nothing in the kernel. Its one entry leaves `packages/backend/UNSCANNED.json`. A call that somebody
  adds to the kernel later is then a new finding. What the rule asks of an app is the same.
- The two names belong to the platform. An app that has a schema of its own called
  `TerpErrorAnswer` keeps it, as with `TerpPermission`, and the error answers then point to that
  one.

## What it does not say

- **Which codes an operation can answer with.** That is not known when the document is made.
- **A body that FastAPI refuses while it reads it**: text that is not UTF-8, a broken file upload,
  or an upload with more files or fields than the route takes. The answer is a 400 with only a
  `detail`, without a `code`. This decision changes no answer, so `default` is not exact for that
  one.
- **What something in front of the app answers**, such as a proxy that cannot reach it.
