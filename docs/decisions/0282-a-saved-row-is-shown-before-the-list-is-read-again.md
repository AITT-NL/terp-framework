# 0282 — A saved row is shown before the list is read again

- **Status:** Proposed on 2026-12-26. Accepted when it is merged. Held by
  `packages/frontend/react-core/src/useResource.created.test.tsx` (what is shown, and when nothing
  is), `ResourceList.test.tsx` (what the reader is told) and
  `apps/example/frontend/e2e/notes.spec.ts` (the running example app).
- **Date:** 2026-12-26.
- **Relates:** [issue #452](https://github.com/AITT-NL/terp-framework/issues/452). Adds two framework
  strings, which [ADR 0105](0105-localization-is-a-checked-contract.md) asks of every catalog.

## Context

A list made with `useResource` waited for two requests before it showed a new row: the save, and then
a read of the whole list. `create` ended after the read, so the form was busy that long too. On a slow
connection the reader paid for both, although the server had already answered with the saved row.

The read has a reason. The server decides the order, the filters, what this person may see, and which
page a row is on. So the framework cannot add the row by itself.

There was a second fault. When the save succeeded and the read failed, the list showed the error of
the read, in the place where it shows the error of a save. That reads like "not saved", and a person
who tries again saves the same thing twice.

## Decision

1. **A source may say where a saved row belongs.** `create` returns the saved row, and
   `placeCreated(saved, page)` returns the rows to show. It gets the page on screen, with its `total`
   and its `limit`. It returns `undefined` when the row may belong somewhere else.
2. **Only a row the server confirmed is shown.** Nothing is shown before the save is answered, so a
   refused save never looks saved.
3. **The list is still read again, and that answer replaces everything.** The placed row is not
   merged with it. So no row can stay that the server does not give, and none is there twice.
4. **`placeCreated` is not asked when the page on screen may be the wrong one.** That is: another read
   answered during the save, so the page may hold the row already; the list was not read yet; its
   dependencies changed; or the source sets `clearOnReload`, which says that an old row could mislead.
5. **A row that is not placed is confirmed in words.** `afterWrite` is `"refreshing"`, and
   `ResourceList` says "Saved" until the read answers.
6. **A read that fails after a save says that the change was saved.** `afterWrite` is
   `"refresh_failed"`, for every write of every source. `ResourceList` says so and offers to read the
   list again, which writes nothing.
7. **`create` ends at the save for a source with `placeCreated`**, and at the read for every other
   source, as before.

## What we did not choose

- **Showing the row before the server answers.** It is faster by one more request, but a refused save
  would show and then vanish. The issue asks that this never happens.
- **Adding the row at the end or the start by ourselves.** It is right for some lists and wrong for
  any list with a filter, another order or a next page. The framework cannot tell which it has.
- **Finding a double row by its `id`.** `useResource` does not ask that a row has one. Decisions 3 and
  4 need no `id`.
- **The same for `mutate`.** A change or a removal can move other rows too. It keeps the read, and
  decision 6 helps it as well.

## Consequences

- Nothing changes for a source without `placeCreated`, except that a failed read after a save is told
  as what it is.
- The person who writes `placeCreated` has to know the order of the list. A wrong answer shows for as
  long as the read takes.
- `ResourceSource.create` may now return a row. A source that returns nothing still fits.
- An app with a language of its own adds two strings: `savedNotRefreshed` and `refreshList`.
