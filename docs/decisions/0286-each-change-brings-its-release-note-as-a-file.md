# 0286 — Each change brings its release note as a file

- **Status:** Proposed on 2026-12-27. Accepted when it is merged. Held by
  `tests/architecture/test_release_notes.py`, `test_release_workflow.py` and
  `test_release_versions.py`.
- **Date:** 2026-12-27.
- **Relates:** [ADR 0063](0063-lockstep-release-and-publish-pipeline.md), whose one changelog and
  one release stay as they are; [ADR 0235](0235-the-contracts-are-published-from-this-repository.md),
  whose contracts keep a changelog of their own that moves with their version.

## Context

Every pull request wrote its release note at the same place, under the newest heading of
`CHANGELOG.md`, and in the two copies that ship with `terp-core`. So two open pull requests nearly
always conflicted there. The history of `main` holds 560 merges from 8 November to 26 December 2026,
in both directions. Doing each one again gave a conflict in 120 of them. The changelog was in 106 of
those, and in 90 it was the only file. Each conflict took a repair by hand and a new run of CI, about
15 minutes.

A repair can also go wrong without anybody seeing it. A pull request wrote its notes while 0.50.0 was
not released yet and was merged after the tag. Its notes ended up under 0.50.0, which does not hold
the change. `terp guide changelog` would have told an app about something it did not have (#366).

## Decision

1. **A pull request adds its note as a file:** `changelog.d/<short-name>.<type>.md`. The type is one of
   `security`, `added`, `changed`, `deprecated`, `removed`, `fixed` and `upgrade`, and becomes the
   heading the changelog already had for it. `CHANGELOG.md` has no `## Unreleased` section any more.
2. **towncrier writes the section at a release.** One command,
   `uv run python tools/release_notes.py write <version>`, lets it turn the files into the section
   of `CHANGELOG.md` and remove them, and then refreshes the two copies. It refuses a version that is
   already in the changelog, a release without notes, and any note the gate refuses. It refuses before
   it writes anything.
3. **The gate refuses what would spoil that section,** in the pull request that brings it: a name
   without a known type, an empty note, a note that begins with a list marker or holds a heading, and
   text in `CHANGELOG.md` that stands outside a dated release, other than the title and the two
   paragraphs of introduction.
4. **A tag is refused while a note still waits.** `verify` looks before anything is published and
   names the files. Between releases waiting notes are normal, so the gate does not refuse them, and
   neither does the manual publish of one package.

## Why not something else

- **`merge=union` in `.gitattributes`.** GitHub does not use it when it decides whether a pull request
  can be merged, so the conflict stays. And it makes the silent mistake more likely. In a trial, a
  branch from before a release was merged after it. Git reported no conflict and put the branch's new
  entry under the version that was already out.
- **A tool of our own.** towncrier does this work for many projects. With a short template it
  writes the shape the changelog has, with the lists and code blocks inside a note. The script around
  it holds only what towncrier leaves out. towncrier writes an empty section for a release without
  notes, writes above the title when its marker line is missing, and knows nothing of the copies. Its
  version is pinned exactly, because another one could write another shape.
- **Notes taken from commit subjects or pull request titles.** They say what was done to the code. The
  changelog says what is different for the person who upgrades.

## Consequences

- Two pull requests that each add a note merge without a conflict.
- A release always sorts its notes under headings, so `terp guide changelog --since` can always put
  Security and Upgrade notes first. Some earlier releases had no headings at all.
- `terp-core` built from `main` between two releases holds no notes of what is coming. The files in
  `changelog.d` ship in no package.
- An open pull request that still writes in `CHANGELOG.md` gets one more conflict, or a refusal of the
  gate, and moves its entry to a file.
- The gate does not see an entry that is added by hand to a release that is already out. Repairing an
  old note there is allowed. It does not see a sentence added to the introduction either.
