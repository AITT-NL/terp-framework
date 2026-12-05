# 0231 — A deployed app declares the business rules its record holds, or it does not start

- **Status:** Accepted on 2026-12-05, with framework 0.50.0, where it is built. *What is built*
  names the tests that hold each part. *Not done* names what this decision leaves for later.
- **Date:** 2026-12-05.
- **Relates:** [ADR 0230](0230-a-declared-business-rule-holds-every-write-that-touches-it-and-its-owner-accepts-each-revision.md),
  whose decision 5 gives the rules their reviewed record and whose *Not done* list this builds
  the first item of; [ADR 0212](0212-an-app-compares-the-routes-it-serves-with-its-record-before-it-serves.md),
  the same comparison for the routes, whose shape this follows; and [ADR 0187](0187-in-the-generated-state-the-framework-renders-the-build-files.md) decision 6, under
  which `terp release sign` holds the image to the tree. Supersedes nothing.

## Decision

1. **`create_app` compares the business rules its process declares with `rules-surface.json`
   before it serves.** The reduction is the inspection's: `declared_rules` over every table
   mapped on the shared registry, each record passed through JSON as it is on its way into the
   file. The record is the file in the working directory: the project root where an app is
   developed, and `/srv` in the image the deployment generator renders. The comparison runs
   after the routes' (ADR 0212) and before the image's boot checks (ADR 0218), once every
   model the app imports when it starts is mapped. A worker and a scheduler compose the app the
   same way, so they compare as well.
2. **Outside `ENVIRONMENT=local` any difference refuses the start.** There are three kinds,
   named in this order, the first five named and the rest counted:
   - a rule in the record that the process does not declare: dropped under a condition, or on a
     model the process does not import when it starts;
   - a rule declared differently from the record, with the parts of its record that moved
     (`says`, `body`, `columns` and so on), or `contentHash` when only the hash differs;
   - a rule declared and not in the record.

   A record that cannot be read refuses too, and the refusal says to restore the file rather
   than write it again, because writing it again would accept whatever the app declares now.
   A refusal over a difference names both ways out: the rules' owner reviews the change and
   the record is written again in a change a reviewer sees, or the code that declares
   differently here is found.

   In local development each of these is a warning, and the app starts. An empty record is
   passed over there, as one the shell has just emptied to write it.
3. **An app with no record is not compared.** Outside local, an app that declares rules says
   so in a warning, because declaring a rule adopts its record (ADR 0230 decision 5) and the
   release checks hold the app to it. An app that declares no rules says nothing.
4. **The image carries the record, and `sign` holds it to the tree's.** The rendered
   `Dockerfile.prod` and the template's copy `rules-surface.jso[n]` to `/srv`, the pattern
   ADR 0212 uses, so an app that declares no rules copies nothing. `terp release sign` holds
   `/srv/rules-surface.json` to the tree's bytes, refuses one the tree does not hold, and
   refuses an image without it when the tree holds it and the image's own Dockerfile copies
   it, so one line in `.dockerignore` cannot turn the comparison off. The example app copies
   its record by name, and the production smoke lane holds its start to the line the api logs
   when the record matches.

## Context

The `rules-surface` and `rules-approvals` checks judge an app's rules by importing its models
in a process of their own. A rule's declaration is Python, so it can differ between that
process and the one that serves: a limit read from an environment variable, a `Rules(...)`
built under a condition, or a model imported only on a path the inspection never takes. The
checks then see the rule its owner accepted, and the deployed app enforces another. ADR 0230
listed that as not done, and ADR 0212 had closed the same gap for the routes.

The reduction is the inspection's own, the registry's every mapped table, for the reason ADR
0212 gives: a second reduction would be a second answer to "which rules does this app enforce",
one a reviewer approved and one the app held itself to. A deployed process maps the app's
tables, so the registry is the app.

A missing record warns rather than refuses. ADR 0212 settled that an app with no record is not
compared, so an image built by an app's own Dockerfile, or rendered before this release, starts
as it did. ADR 0230 decision 5 makes the record expected wherever rules are declared, so the
start says it was not compared as a warning, where the routes' comparison logs it as
information. The release check is what refuses an app that declares rules and has no record.

The comparison costs 0.24 ms on the example app (four rules).

## What is built

- **The comparison.** `terp.core.rules_surface`: `declared_rule_records`, `read_rules_record`,
  `rule_differences` and `startup_rules_refusal`, called by `create_app`. Held by
  `tests/architecture/test_startup_rules.py`. Its first test,
  `test_a_rule_declared_differently_where_it_runs_passes_the_check_and_then_refuses_to_start`,
  runs the inspection, the `rules-surface` check and each start in a process of its own: an
  app whose ceiling is looser wherever it is not inspected passes the check, starts while it
  declares what it showed the check, and refuses to start once it does not.
- **The image.** The generator's `Dockerfile.prod`, the template's and the example's copy the
  record; `terp.cli.release._compare` holds it, in the rules-record tests of
  `tests/architecture/test_release_compare.py`. The smoke lane's step and both Dockerfiles are
  held by `test_both_prod_images_carry_the_rules_record_and_the_smoke_holds_the_comparison` in
  `tests/architecture/test_prod_profile.py`.
- **The guide.** `terp guide business-rules` says what the start compares, what each line of a
  refusal means, and what an app with a Dockerfile of its own adds.

## Not done

- **Production does not yet refuse a rule revision its owner has not accepted.** The start
  compares the rules with their reviewed record, not with `rules-approvals.json`. The release
  check holds the owner's acceptance (ADR 0230 decision 5), so an app released through it
  carries only accepted revisions; an environment deployed below the release gate does not.
  Making production refuse that at start is the next step. It waits on an owner's decision:
  the example app declares four rules, has no `rules-approvals.json`, and starts as
  `production` in the smoke lane, and only the owner of its rules may record their acceptance.
- **What this does not stop is code that sets out to defeat the comparison from inside the
  app's own process:** changing the working directory before it composes, removing the
  record, replacing the comparison. Each is visible in the diff, and `no_framework_patching`
  refuses the last.

## Alternatives

- **Compare only the tables the process maps.** A worker-only model would then not need to be
  imported when the api starts. It would also let a deployed app drop a rule by not importing
  its model, and in Terp a worker and a scheduler compose the whole app anyway.
- **Import every declared migration tree's models at start, as the inspection does.** The start
  would import modules the app itself never imports, with their side effects. Refusing a
  recorded rule whose model the app does not import names the cause instead.
- **Refuse a missing record outside local.** An image built before the record was shipped, or
  by an app's own Dockerfile, would stop on upgrade. ADR 0212 chose the same for routes, and
  the release check already refuses an app that declares rules and has no record.
- **Compare content hashes only.** Comparing the whole record lets a refusal name what moved.
  For a record the release check accepted, the two answers agree.
