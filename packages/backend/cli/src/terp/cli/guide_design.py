"""The ``terp guide design`` topic: the brief a frontend starts from, the screens it names,
the direction the app takes, the voice it speaks in, the habits to leave out, and the review
against it.

Its own module, as the security, testing and theming topics are: ``terp/cli/__init__.py`` is
over the size cap and recorded in ``packages/backend/OVERSIZED.json``, a shrink-only ratchet.
"""

from __future__ import annotations

TOPIC = """\
Designing an app's screens (the brief, the direction, the voice, the review)

- THE BRIEF COMES FIRST. Before the first screen exists, write frontend/DESIGN.md. The
  template ships it with its sections and the line "Status: not written yet", and every
  screen after that is built against it:

      Who uses it    the people, and the two or three tasks they open the app for
      Screens        one line per screen: its route, its archetype, its one primary
                     action, its headline figure if it has one, what its body shows
      Direction      the look, stated as tokens: the house style the app inherits, and
                     what it sets itself in frontend/src/theme.css and
                     frontend/layout-contract.json (the heading face and weight, the
                     corners of controls and containers, the palette it opens on,
                     density, where the navigation sits, the content width)
      Voice          how the app speaks to its people: formally or not (u or je, Sie or
                     du), the words of their work it uses, and how a button, an empty
                     list and an error say what happens next
      Not this       what the app must not look like, in a sentence or two

  The brief is prose for a person and an agent. It names tokens and keys and never copies
  their values: a YAML or JSON token block in DESIGN.md is a second copy of the look that
  nothing applies and nothing keeps in step with what sets it, which is the token sheets
  (the framework's tokens.css, the house style's house-style.css, the app's theme.css) and
  layout-contract.json. A brief written before it had a Voice section gains one the next
  time the brief changes.

  If the person already chose a direction (a tool that created the app may name it in your
  first task), record that one. Otherwise offer the person a short choice between two or
  three directions that suit the work (a
  console people work in all day is dense, square and quiet; a portal visited once a month
  is roomy, rounded and calm) and record the one they pick, with the reason, in the brief.
  An app that already has screens of its own (the template's start page at / does not
  count) has a direction already: write down the one its screens have, and ask the person
  before changing it. Replace the status line with the date when the brief is written. When the design changes, change the brief in the same change as the screens:
  it is reviewed in the diff like the code.

- FROM TASK TO SCREEN. A screen's archetype follows its job:
      OverviewPage   many of one thing, to find and act on (a DataView)
      DetailPage     one record and its parts
      FormPage       creating or editing one thing
      HubPage        the areas of the app, a HubCard each
      DashboardPage  how the whole is doing, in figures and charts
      SplitPage      a list beside the record it opens
      WorkspacePage  work done on a surface: a diagram, a plan, a board
      SettingsPage   preferences, in sections
      Page           a composition of the app's own, from a CSS Module
  Then compose the body from the shape of its data (terp guide layouts): the figures it is
  about in the summary band, a collection as a DataView, a record's facts as a DetailList.

- HIERARCHY IS RATIONED, so spend it on the task: one primary action per screen, at most one
  headline figure, sections spaced wider than the blocks inside them, and type and space
  before boxes (not every group of things needs a Card). Never a colour of your own to make
  something stand out: emphasis is a ranking the framework owns.

- THE DIRECTION IS APP-WIDE. It is set once, in tokens (terp guide theming): a heading face
  and weight, page-title size and section gap, control and container corners, the palette and
  its brand colour, density, where the navigation sits, the content width. Never a variant
  per block: a Card looks the same on every screen of an app, and the app as a whole looks like its own.

  Say how someone will recognise the app in a list and a form. Specify what the
  current destination looks like, how buttons differ from fields, and how a card
  or column heading separates its content. Compare starting points with
  npx terp-look --help in frontend/. Keep a house style by taking only the
  declarations that should differ.

- THE WORDS ARE PART OF THE DESIGN. Every heading, label and message speaks in the voice the
  brief names, in the words of the people's work rather than the app's: a heading says what
  the screen holds ("Open invoices"), not what the software is ("Invoice management"); a
  button says what pressing it does ("Send invoice"), not "Submit" or "OK"; an empty list and
  a failed load say what happened and what to do next. Labels and column headings are written
  in sentence case ("Due date", not "Due Date" or "DUE DATE"); where the framework shows a
  label in capitals, its stylesheet does that. Leave out words about the app instead of the
  work: a welcome line, a slogan under a heading, adjectives such as seamless, powerful or
  smart.

- LEAVE OUT THE HABITS AGENTS ADD BY DEFAULT. Generated screens share them, they make every
  app look alike, and none serves a task. No check refuses them, so look for them yourself:
      - a small label set above a heading, or a Badge that is not a status (a Badge says
        what state something is in; the page band's badges are a record's state)
      - numbers before headings (01, 02) where the sections are not steps in an order
      - a second, quieter button beside every primary action
      - a welcome banner or a hero above the work on a screen people use daily: the
        screen opens on its content
      - a boxed Card inside a boxed Card, or a boxed Card around every group (a titled
        section that needs no frame is a Card with variant="plain")
      - decoration that looks like state: a pulsing dot, a "Live" tag, a figure nothing
        updates

- REVIEW THE SCREENS AGAINST THE BRIEF before you call them done. It is advice, not a gate:
  no check can tell a good layout from a poor one, so this is a look, written down. For each
  screen the brief names, look at it 1280 and 390 pixels wide, in the palette the app opens
  on and in a dark one, and check that
      - the primary action is the first thing the eye finds, and Tab reaches it
      - the headline, if the screen has one, is the one figure that stands out
      - every block starts on the content's left edge, and nothing clips at 390 wide
        (hold the task's controls to expectControlFitsHorizontally from @terpjs/conformance)
      - an empty list and a failed load each say what happened and what to do next
      - the direction shows: the heading face, the corners, the density the brief names
      - the words speak in the brief's voice, and none of the habits above shows
  Say what you found, and fix what is the app's own.
"""
