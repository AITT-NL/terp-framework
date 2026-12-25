# 0272 — A button that is always refused is found

- **Status:** Proposed on 2026-12-25. Accepted when it is merged. *What is built* names the tests that
  hold each part.
- **Date:** 2026-12-25.
- **Amends:** [ADR 0257](0257-verified-means-every-read-and-every-screen-was-opened-once.md). It said of
  the check `frontend-screens` that no button is pressed and that no second role is tried. Both are done
  now, for one question only.
- **Relates:** [ADR 0121](0121-per-module-role-grants.md) (`Authorized` asks for the right of a module),
  [ADR 0260](0260-terp-verify-runs-its-static-checks-side-by-side.md) (this check still runs alone).

## Problem

Somebody who may only read opens an app. A page offers "New order". They fill in the form, press "Save",
and hear that they may not. The server refuses that, as it should. The screen should not have offered it.

The guide for the front end says so: the route of a form names its role, and a button that writes stands
in `Authorized`. No check looked. The type check and the lint cannot know what the server asks for. An
app's own tests show a component to somebody who may do everything. `frontend-screens` opens every
screen, as an administrator, whom nothing is refused.

## Decision

**`terp verify --only frontend-screens` opens the app a second time, as somebody with its lowest role, and
presses the buttons on its pages. What they are always refused is red.** There is no new check and no
option. The check runs in `full` and `release` as before, and not in `quick`.

### Who presses, and what

1. The process that serves the app makes a second person: the lowest declared role, no permission, and the
   tenant of the administrator, so both see the same example rows.
2. Each page of the app's own that this person can open is opened, and each button on it pressed. A form is
   filled in first, with a plain value in each empty field. So is a page without a form whose button waits
   for that. In a menu that opens, each choice is pressed. A dialog that opens is filled in and answered
   with its last button, and if nothing was sent, with the one before it.
3. Not pressed are the menu of the app, tabs, the trail above a page, what sorts or turns the pages of a
   list, what is hidden or disabled, and the screens of the framework. One page has at most 40 presses.

### What is red

- **A press sends a write that the guard of a module refuses.** The guard decides by role and permission,
  before the app's own code runs, so its answer does not depend on the row or on what was filled in. The
  process that serves the app marks such a refusal with the header `x-terp-guard`: what was asked for, and
  the module.
- **A press, or a link on the page, leads to a page that this person may not open**, because the route names
  a role or a permission.

Two buttons in one row of a list are two findings, also when they send the same request. The same button in the
next row is not a second one. What the row or the API says is left out of its name for that, and so is a word
with a digit: "Remove" stays of "Remove Big order".

Each is said once, with the screens it is on, the right that is needed, a line of the app's code where there
is one, and the lines that repair it:

```
- the button "Save" sends POST /api/v1/orders/, which needs the role editor
    on /orders/new (OrderForm)
    frontend/src/modules/orders/OrderForm.tsx:34
    put <Authorized action="write" module="orders"> around it
    or, if /orders/new is only for that, put role: "editor" on its route in module.tsx, and
    <Authorized action="write" module="orders"> around what leads there: "New order" on /orders (OrderList)
```

It is red and not a note. The person is one the app itself declares, and the server's answer is the same
each time.

### What is not red

| What happened | Why it says nothing about the button |
|---|---|
| Any other refusal: a 403 of the app's own code or of one row, a 404, a 409, a 422, a 500 | It can be right for this row or these values. Whether a press works is for the app's own tests |
| A disabled button, or a sentence in the place of the button | The screen says that it may not be done. That is a good way too |
| An address somebody types themselves, or an entry of the menu | The page says that they may not open it. The menu hides what names a role |
| The page sends the same write by itself, as when it says that somebody is there or saves a draft | It was not the button |
| The button did it once and not when it was pressed again | Named as a note. What cannot be shown twice is not judged |
| A page that nobody may open | The first round has said it |
| What the first round finds wrong with a screen | It has said it |

**Every finding is shown twice.** Before something is red, the page is opened again and left alone for as long
as it was open when the button was pressed. What it sends by itself in that time is not held against the
button. Then the button is pressed once more.

### After the first round, in a run of its own

The two rounds do not run at the same time, and they are two runs of Vitest.

- A press can remove a row that the first round still has to open.
- A press can end Vitest or never give the machine back, and Vitest writes its report at its very end. What the
  first round found must not go with it.
- Next to each other they need some 150 MB more memory at the same moment. A small machine that builds an app
  does not have that to spare.

The second round is left out where the first did not open the app. It has five minutes at most, within the ten
of the check. Whatever keeps it from its end is a note:

- **A screen did not open for this person**, and the first round did not say that already. The note has how many,
  and names three. A page that asks for a role or a permission they do not have is what an app should have, so it is
  not in the note, unless no page of the app's own opens for them.
- **Not every button was pressed, or not every link followed**, because the time was over or five screens did not
  come to rest. The note has how many screens or links, with the ones that were not opened at all.
- **A page did not open again**, before its first press or after one.

An app with one role has no lowest one, and nothing is pressed. An app that does not use
`terp.capabilities.auth` cannot tell its people apart here. That is a note.

### A press leaves the next screen as it was

The page is opened anew after each press that changed something. A request to sign out is never answered, so the
app keeps its person. The questions of the browser itself are answered with yes, and nothing opens or prints. A
button that puts itself away for good does not hide the next one. A page that does not open again, because its
row is gone, is named. When the app no longer knows its person, the round ends and says after which button.

As in the first round, nothing leaves this machine, and everything is written in the scratch database.

## What ADR 0257 said

It had tried the screens once more as the lowest role, and that found nothing new. That was true of
**opening** them: a screen that opens for one person opens for the other. What somebody may not do shows only
when they press.

## What was considered

- **A rule for the lint: a component that writes asks `Authorized`.** The source does not say what the server
  asks for: a module may let everybody write. The gate may stand in another component, or on the route.
- **Pressing as the administrator as well.** It would ask whether the app does its work. That is for its own
  tests.
- **Every role.** Each costs a round. The lowest one meets every button that has no gate.
- **Every 403.** One about a row can be right.
- **A list of buttons to leave out.** It would grow in place of a repair. A button that is there on purpose can
  be disabled, or say why.
- **A second test file in the same run.** See above.

## What is built

- `terp.cli.served_app`: the second person and the header. Held by `tests/architecture/test_served_app.py`.
- `packages/frontend/react-core/src/screens/buttons.ts`: the round. Held by `buttons.test.tsx` beside it, and in an
  app of its own by `vitest.screens.run.test.ts`.
- `terp.cli.frontend_screens`: both rounds and one report. Held by `tests/architecture/test_frontend_screens.py`.
- The CI job `template-acceptance`: a rendered app is green, and with one button without a gate it is red.

## Consequences

- An app that offers what its lowest role may not do turns red in `full` and `release` until it is repaired.
- The check takes longer. Measured on four processors, the median of five: a fresh render from 7.0 to 10.5
  seconds, and an app with 17 screens of its own and 18 such buttons from 9.1 to 17.7. On one processor from 9
  to 13 and from 12 to 24. The largest process stays as large in the first and grows from 404 to 440 MiB in the
  second.

## Limits

- A button that needs a permission, and is shown to an editor without it, is not found when it is hidden from the
  lowest role.
- Only what a page shows when it opens is pressed, and one step further: a menu or a dialog. A button in a tab
  other than the first, or in a part of the page that another button unfolds, is not.
- A write that the app does not wait for (`void client.POST(...)`) is told without its line: what called it is gone.
- A control that is no `<button>`, or that listens to the pointer and not to a click, is not pressed.
- A write that comes a while after the press is not seen. When the app sends a refused write once more by itself, and
  only after the page was opened again, that write counts as one the page sends by itself. Then nothing is said of the button.
- What is hidden is known by an attribute (`hidden`, `inert`, `aria-hidden`), or by `display` or `visibility` in the
  element's own `style`. A style sheet is not asked.
- A name with a value that neither the row nor the API says, such as the name of a month, differs from row to
  row. That button is told for each row.
- A form that refuses the plain values does not send anything, and nothing is said of its button.
- A page about a row that this person cannot see does not open for them, so its buttons are not pressed. The note says so.
- A language, a look or a setting that a press changes stays for the next screens.
