# 0287 — Terp is a name and not an acronym

- **Status:** Proposed on 2026-12-29. Accepted when it is merged.
- **Date:** 2026-12-29.
- **Amends:** [ADR 0001](0001-terp-namespace-and-kernel-scope.md), Decision 1, which also gave the
  name a long form with a word for each letter.

## Decision

1. **Terp is the name, and it stands for nothing else.** The long form is gone from the README, the
   NOTICE files, the package descriptions, the design documents and ADR 0001.
2. **It is written "Terp".** Not in capitals, which read as an abbreviation.
3. **The tagline stays:** "Build on high ground".
4. **No identifier changes.** The `terp.*` namespace, the distributions, the npm scope and the `terp`
   command are as they were.

## Why

A terp is a mound that people built to live on, so that their houses stayed dry when the water came.
That already says what the platform is for: safe ground first, then build on it. The logo and the
tagline say the same. The long form was made to fit the letters. It told a second story, and it said
nothing a reader could check.
