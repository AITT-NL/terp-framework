# Changelog — terp-spec

The change history of the contracts, keyed to `VERSION`. Pre-1.0, a **changed
contract** bumps the minor; purely additive fields also bump the minor; prose bumps
the patch (see "Changing a contract" in the README). The top entry's version must
equal the checked-in `VERSION` — held by `tests/test_changelog.py`. A reader pinned
to an earlier version reads this file to see exactly what changed since. Up to
0.43.0 this package also carried the rule catalog, and the entries below record it.

## 0.57.0

The page that defines a field lock is corrected and says more, and the cases hold every reader
to more of it. No schema changes, the framework gives every record the same digest as before,
and every case of 0.56.0 keeps its outcome. A reader can still need a change: the contract's
own reader of 0.56.0 fails 13 of the new cases. Cases are added and a few example records
change, so this bumps the minor.

Both packages now carry the pages in `docs/`, which say what the schemas and the cases cannot.
The wheel and the npm package of 0.56.0 hold the cases of a lock without the page that defines
it, so write a new reader from this release.

If you have a reader, compare it with what is new in
[A lock on fields](https://github.com/AITT-NL/terp-framework/blob/spec-v0.57.0/packages/spec/docs/business-rules.md#a-lock-on-fields):

- **Point 1.** A value that a protected or calculated column cannot hold, such as a whole number
  beyond ±9007199254740991, is refused as invalid and never rounded. A lock on that column does
  not judge such a save.
- **Point 2.** If another transaction changed the row after this one read it, any save of it is
  refused as out of date.
- **Point 4.** Creating a row sets its protected fields, also those left empty. A later save that
  changes them is a change under point 2; the page said that every later save is.
- **Points 5 and 6.** Each refusal that point 6 names refuses the whole transaction, even if the
  program goes on, unless it is inside a savepoint that is rolled back. When a lock refuses a
  save that is also invalid, or out of date under point 2, that can be the answer instead of
  the conflict.
- **Point 8.** Archiving a row is free only while it changes no column that the lock names.
- **Point 9.** A statement that can write many rows at once is refused on the table, whatever it
  writes.
- **The comparison.** The editable states of a field are those that every lock that protects it
  on that state column allows. Ways that need the same permissions share one list, and those
  lists are ordered item by item. If a column has more than one graph, the one whose rule ID
  sorts last by Unicode scalar value counts. A state column that had no graph before gives no
  entries, so a reader shows a lock on it as new.

And in [Reproducing a revision](https://github.com/AITT-NL/terp-framework/blob/spec-v0.57.0/packages/spec/docs/business-rules.md#reproducing-a-revision):

- A reader does not repeat the sorting of step 1 for a rule. It keeps each list in the order
  that the surface holds.
- Of the control characters, only U+0000 to U+001F are escaped.
- A reader refuses a surface with a hash that does not match.

A reader can pass every case and still be wrong. Among other things, no case shows:

- points 2, 8 and 9 as quoted here;
- point 1 for a calculated column;
- points 5 and 6 when the program goes on after a refusal for a missing permission or an
  invalid value;
- the digest of a text with a control character;
- a surface refused only because a record does not match its `contentHash`;
- how a reader shows a lock.

`locked-fields.fixtures.json` gains 22 decisions, five impossible locks and 15 comparisons. A
step can carry `refusedBy`, for a refusal that the program catches, and an outcome can be
`invalid`. Five example locks have a sentence that fits them, and the impossible lock whose
state column can be empty no longer has a second fault.

## 0.56.0

A rule can say in which states of a row some fields can change: kind `locked_fields`. Its
body names the state column, the editable states and the fields, and it depends on the
`transitions` rule of that column. The page defines what a lock accepts within one
transaction, which locks a reader refuses beyond the schema, and how a reader compares when
each field can change between two surfaces. `locked-fields.fixtures.json` holds the cases for
all three, in both packages. A surface without a lock is unchanged, and a reader that refused
the kind reads it from this release. A reader that approves, enforces or compares rules
refuses the whole surface when it does not support one rule's kind and semantics version.
[A lock on fields](docs/business-rules.md#a-lock-on-fields)

## 0.55.0

The [unit manifest](docs/unit-manifest.md) describes capabilities, interfaces, providers,
modules, extensions and presets in one document format. Both distributions include the
schema and the same valid and invalid examples.

## 0.54.0

The proxy names are reserved in both spellings: `refusedEnvironmentNames` adds `https_proxy`,
`http_proxy`, `no_proxy` and `all_proxy` beside the uppercase four. Many programs read the
lowercase spelling, and on Windows a name ignores case. The name pattern already keeps a
lowercase name out of a document, so no valid document changes; an executor that takes a
variable name from anywhere else, such as an app's environment schema, refuses all eight. A new
page states `NO_PROXY`'s grammar, one for the executor that writes the value and the app that
reads it. The accepted, refused and matching examples every reader's tests run ship beside the
schemas as `proxy-variables.fixtures.json`, in both packages.
[The executor's proxy variables](docs/proxy-variables.md)

## 0.53.0

An example can name a decision made in code. A decision example carries `decisionId` where a
rule example carries `ruleId`, and describes a call of the operation that makes the decision:
the `request`'s path parameters, query and JSON body, and the `given` steps that run first,
each through an operation of its own. A path parameter can name a field of an earlier step's
answer by the step's position. `expected` is `accepted`, with `values` the answer's JSON
object holds, or `refused`, with `reason` the error envelope's code. It is hashed and
confirmed with the subject `example`, like a rule example. A file with rule examples only is
unchanged; a reader that refused an example without `ruleId` reads decision examples from
this release. [Business-rule contracts](docs/business-rules.md)

## 0.52.0

The rules surface can carry each module's decision set. `modules` names the modules that
declare one and their level (`declaration-first`, `selective` or `code-only`);
`decisions` lists each decision a declaration-first module names: a declared rule by its
id, or a decision made in code with its owner sentence, the operation of the route that
makes it, its implementation as `module:qualname`, and a revision of its own. Approvals
gain the subject `decision`, accepted or retired like a rule. Both fields are optional,
so a surface with no decision set is unchanged; a reader that refused unknown fields
reads them from this release. [Business-rule contracts](docs/business-rules.md)

## 0.51.0

Publish the bound business-rule declaration, example and approval contracts. The
shared quote fixtures cover discount limits, historical updates, a derived margin
and permission-dependent transitions. Each rule and example has an independently
reproducible revision digest. [Business-rule contracts](docs/business-rules.md)

## 0.50.0

The assurance profile schema now enforces the documented seven lanes, the evidence
required for each verdict, and agreement between required lane verdicts and the
release claim. Readers validating an assurance document can apply these checks in
one schema validation.

Dependency risk acceptances require a nonblank approver, rationale, evidence and
scope, plus at least one lock digest. Both dependency contracts require the whole
digest string to match. The shared fixture validator now checks each digest in a
lock map and counts string length as JSON Schema specifies.

## 0.49.0

- Add dependency audit evidence and human risk acceptance contracts. Acceptance never changes the raw assurance verdict.

## 0.48.0

A new contract: the resolved deployment, the closed document a release tool writes into the
signed release manifest and a deploy executor runs. Nothing that validated under 0.47.0
changes. An added contract bumps the minor.

### Added

- **`resolved-deployment.schema.json`, with `resolved-deployment.fixtures.json`.** What one
  release runs, resolved and closed: its services, each image by repository and sha256
  digest, each command as an argv, the source of each variable (a literal, the environment's
  configuration or secrets, or the runtime role's database connection), mounts, probes,
  start order, and the one-shot service the migration step runs in. An executor that reads
  an app's Compose files instead has to reproduce readers it does not own: a YAML loader,
  Compose's model and the engine's container configuration. Every difference between its
  reading and theirs is a hole. A closed document leaves nothing to reproduce.
- **What it leaves out belongs to the executor or the environment.** There is no field for
  the restart policy, networks, published ports, labels, logging, container hardening,
  resources or instance counts, and a reader refuses an unknown field at any depth. Version
  1 also carries no bind mount, and no field that nothing writes yet: no entrypoint, working
  directory, user, stop grace period or tmpfs mount.
- **Shapes the validator subset can hold.** The subset has no `null`, no `maxProperties` and
  no `oneOf`. So a field that does not apply is absent, collections are capped arrays with
  ids, and each variant (a variable's `source`, a mount's `type`, a probe's `form`) is chosen
  by a discriminator with `if`/`then`.
- **The fixtures read each document against the release that carries it**: the units its
  deployment declaration declares, the images it built and its datastore table. They name
  each refusal's field and the values it allows. A `beyondSchema` refusal is one the keyword
  subset cannot state: uniqueness and order, references that must resolve, agreement with
  the release, and the variable names an executor owns (`refusedEnvironmentNames`,
  `refusedEnvironmentPrefixes` in `$defs`). A tool that writes the document refuses before it
  signs, and an executor that runs it refuses again when it reads; both run these cases.

No program writes or reads the document yet. Readers move their pins first, and a release
tool writes it only once the readers it serves read it.

## 0.47.0

The deployment fixtures name one more refusal: a file nested too deeply. No schema changes,
and a declaration that validated under 0.46.0 validates. Fixtures are additive, so this
bumps the minor.

### Added

- **A file nested deeper than 64 is refused whole, in the same words.** What a parser does
  with a deeply nested file is where its own stack ends: an error in one language, a crash
  in another, and a different answer in the next release of the same one. One reader's
  refusal for such a file held on one interpreter release and not on the next, and was
  taken out. The depth is now a number of the contract: a reader refuses, at `$`, a file whose
  objects and arrays nest more than 64 deep, the document itself being the first, and allows
  `one JSON object, nested at most 64 deep` (`deployment_declaration_is_readable`,
  violation-56). It counts the depth in the bytes before it parses them, so the refusal
  never depends on a parser. The number and the way of counting are the ones an event of
  the conversation stream is already held to (`maxEventDepth`). A valid declaration nests a
  handful deep.

The case this refusal names lives in terp-framework, as every corpus case has since 0.44.0,
and joins its corpus with the pin to this release. Each reader then counts before it
parses: the framework, Studio and the runner.

## 0.46.0

The deployment fixtures name five more refusals, so every reader is held to them. No schema
changes: a declaration that validated under 0.45.0 validates, and every refusal named here
is one a reader of 0.45.0 already gave or should have. Fixtures are additive, so this bumps
the minor.

### Added

- **A file that is not strict JSON is refused whole, in the same words.** A key written
  twice in one object is read by a lenient parser as its last value, and `NaN` and the
  infinities as numbers, so two readers could read one file differently, or one could pass
  a file the deploy then refuses. A reader refuses both at `$`, naming what the file may
  be: `one JSON object, each key once` (`deployment_declaration_is_readable`, violation-53)
  and `one JSON object, each number finite` (violation-54). Such a case holds a file that
  is deliberately not strict JSON, so a reader's test hands the reader its bytes.
- **A recipe key that is no unit id names the web units.** `generator.recipes` has no fixed
  keys, only a key form, so a key outside that form (`-web`, `public site`) was refused with
  a message that listed no key at all. A reader names the web units the file declares, as
  it does for a key that names no web unit (violation-51 and violation-52). The second case
  also states how a key that is no plain name is written in a field: as JSON in brackets.
- **A static site's health path is the one its image answers.** A web unit built from the
  `static-site` recipe answers its health at `/healthz` alone, so a `healthPath` that names
  another path is one a deploy tool would wait on for ever. A reader refuses it and allows
  `/healthz, or no healthPath` (violation-55).

The cases these refusals name live in terp-framework, as every corpus case has since 0.44.0,
and join its corpus with the pin to this release.

## 0.45.0

The deployment declaration gains one word, so this bumps the minor: `generator.recipes`
names the recipe a web unit's image is built from (framework ADR 0198). Nothing that
validated under 0.44.0 is refused: a declaration without the word means what it meant.

### Added

- **`generator.recipes`**, a map from a web unit's id to a recipe, in the `generator`
  block, so only beside `"build": "generated"`. `static-site` is the one recipe: a static
  site the unit serves, built from its own source with nothing from the app's
  environment, with no route to the app and under a policy its image build enforces. A
  recipe is a name and nothing else, so two apps that name it get one build, and what the
  build takes is the stack's to fix. A key is a unit id, in the form and length the schema
  gives one, and a recipe outside the set is refused by the schema.
- **Its refusals, in the fixtures.** A reader refuses a key that names no declared unit, or
  a unit whose role is not `web`, and names the web units the file declares
  (`deployment_declaration_is_readable`, violation-48 and violation-49), and a recipe
  outside the set (violation-50). A stack's generator refuses two web units without a
  recipe, two `static-site` units, and a `static-site` unit whose site has no lock file,
  each naming `own` as the way out (`deployment_generated_files_match_their_render`,
  violation-08 to violation-10). The cases those refusals name live in terp-framework, as
  every corpus case has since 0.44.0.

## 0.44.0

This package now holds only the contracts more than one Terp program reads. The rules
moved to terp-framework in its 0.38.0 (framework ADR 0203), where they ship with the
checkers that enforce them: the backend catalog with `terp-arch`, the frontend catalog
and the refused surface with `@terpjs/eslint-boundaries`. Removing artifacts changes
what the package carries, so this bumps the minor.

No contract changes shape. The deployment, workbench, layout and conversation-event
schemas, their fixtures, the finding format and the assurance profile are byte for byte
those of 0.43.0, so a reader that mirrors one moves its pin without touching anything
else. The check-report schema changes three descriptions and nothing else. Its
`checker` field no longer cites the removed scorecard. Its `spec_version` and its own
description now say what has been true since the rules moved: `spec_version` names
the check-report format a report follows, and the rule ids resolve against the catalog
of the checker named in `checker`.
The package keeps its name: `terp-spec` on PyPI and `@terpjs/spec` on npm. ADR 0203
proposed `terp-contracts`, which sits one letter from the framework's `@terpjs/contract`
design-token package, so the owner kept the existing name.

### Removed

- The rule catalog (`catalog/`, with its schema), the violation corpus (`corpus/`, with
  `PENDING.json` and `RESIDUALS.json`), the refused surface (`restricted-surface.json`),
  the generated rule pages (`docs/rules/`) and their generator. All of them live in
  terp-framework.
- The runtime security scenarios (`runtime-security.schema.json` and
  `runtime-security.fixtures.json`). They live beside the framework's tests that run them.
- The scorecard format (`scorecard.schema.json`) and the README's scorecard and
  conformance-level sections. ADR 0203 withdrew both: a scorecard certified a checker
  against the corpus, not an app.
- The `certify-against-reference` jobs in CI and in the release workflow, the scheduled
  `reference-drift` workflow, and `REFERENCE_SHA`. No CI job checks out another
  repository, and a GitHub Release no longer names a reference commit.

### Changed

- `terp_spec.spec_dir()` recognises the data directory by `VERSION` and
  `findings.schema.json` instead of `catalog/`, and both packaging manifests ship
  exactly the remaining artifacts.
- The README, AGENTS.md and CONTRIBUTING.md describe the package as it now is. The
  circular coupling between the two repositories' CIs, and the push order it needed, are
  gone.
- The secret scan still steps aside for the credential rule's violation samples, which
  remain in this repository's history, and for nothing else.
  `tests/test_supply_chain.py` refuses a `corpus/` tree that would bring them back.

### Corrected

- 0.43.0's runtime rationale for `backend/reads_use_base_query` said the build-time check
  was the only control for a read that reaches a scoped table through its Core table. That
  stopped being true in terp-framework 0.37.0, which refuses such a statement when it
  executes (framework ADR 0204, decision 6). The rule now lives in terp-framework's
  catalog. At this release, that entry still carries the 0.43.0 sentence, and its
  correction belongs there.

## 0.43.0

### Added

- Ten runtime security scenarios for three capabilities. `refresh-sessions` gains
  `sessions.rotation`: outside any grace period the implementation documents, a refresh
  credential works once, and presenting a spent one revokes every refresh credential
  descended from the same sign-in, while another sign-in's keep working. `native-clients`
  gains `native.browser-refused`: a route that returns a refresh credential in its response
  body refuses any request that carries browser provenance before it reads the credential,
  alike for a valid, an invalid and a malformed one. `self-service-accounts` gains eight. A
  request about an address answers alike, and sends that address exactly one message,
  whether or not it has an account. An account exists only once a mailed token is redeemed,
  and opens with the password given at redemption, so whoever asked cannot choose it. Tokens
  work once, cannot be altered or read without the implementation's secret, travel only in a
  link's fragment, and expire within a day for a reset and a week for a verification.
  Repeated requests back off per caller and never lock out. A self-registered account starts
  with the least authority, and closing an account needs the password and ends every
  session.

The scenario format, the catalog ids and the assurance lane vocabulary are unchanged. The
new scenarios are new requirements for an implementation that offers those capabilities, so
this bumps the minor.

### Changed

- **The prose stops calling the rules stack-neutral.** No rule, schema shape, corpus case or
  fixture changes. The rules are written against Terp's architecture, the reference
  implementation is their only one, and the corpus is written against its API, so "what any
  other stack would implement" described a standard that does not exist. Changed:
  - the README's introduction, catalog format, enforcement layers, escape-hatch and
    finding-format wording, the refused surface's entry and the runtime security section;
  - the README's scorecard and conformance-level sections, and its "New stack" route for a
    new checker, which stay until the rules move and are marked as withdrawn by framework
    ADR 0203, accepted on 2026-11-06;
  - the descriptions in `catalog/schema.json`, `restricted-surface.json` and
    `findings.schema.json`, `AGENTS.md`, `CONTRIBUTING.md` and both package descriptions.

  The declaration contracts keep their wording: more than one program reads them, which is
  where neutrality is real. The generated rule pages still end their reference text with
  "another stack ships its own realisation" until they are regenerated where the rules land.
- **`backend/reads_use_base_query` describes its runtime backstop as it now is.** Its intent
  and its runtime rationale said the request session re-applies the scope to single-entity
  reads. Since terp-framework 0.36.0 the session applies it to every ORM read, as loader
  criteria on each mapped entity a statement reaches, aggregates included. A read that
  reaches a scoped table only through its Core table names no mapped entity, so the
  build-time check is its only control, and only where the source names the model. The
  classification stays `required`, and the rule page is regenerated.

## 0.42.0

### Added

- Normative runtime security scenarios and their schema, shipped in both distributions.
  Runtime claims now require observable outcomes and valid controls for every applicable
  scenario, including cross-tenant relationship reads, denied writes followed by another
  commit, authority changes during token issuance and stale worker finalization. Evidence
  identifies the implementation, environment, runnable tests and actual verdicts; source
  corpus conformance or line coverage alone cannot substantiate a runtime claim.
- Dependency-audit evidence distinguishes the installed or resolved tree from the supported
  minimum versions and records the ownership and expiry of unresolved applicable advisories.

The catalog ids and assurance lane vocabulary are unchanged. Implementations already
certified for source detection retain that claim; the new scenarios govern their separate
runtime security claims. This changes the behavioral contract and therefore bumps the minor.

## 0.41.0

### Added

- **`conversation-events.schema.json`** — the normative, stack-neutral vocabulary of the
  events one run of a conversation streams to the people following it, with
  **`conversation-events.fixtures.json`**, which every producer and reader runs. An app that
  lets a person talk to an assistant has two programs with an opinion about those events: the
  one that runs the assistant and the one that shows it. Each wrote its own once, and the
  shape that recurs is the one a second app has to reverse-engineer: which frame carries text,
  which a tool call, whether a question travels in the stream or only in the record written
  after it, whether "stopped" and "redirected" can be told apart.

  It is a **profile of AG-UI 1.0**, not a protocol of its own, so an AG-UI client reads a Terp
  stream unchanged and an AG-UI agent can sit behind a Terp producer. Twelve of AG-UI's event
  types, closed: `RUN_STARTED`, the text message start/content/end, the tool call
  start/args/end/result, `ACTIVITY_SNAPSHOT`, `CUSTOM`, `RUN_FINISHED`, `RUN_ERROR`. Raw
  provider events are refused outright, because a provider's native event can carry anything
  to every reader; so are the convenience chunks, state snapshots, reasoning and subagents,
  which version 1 does not need.

  Where AG-UI leaves a name open, Terp adds a closed namespace: `terp.compaction` (an activity
  type), `terp.context` and `terp.handoff` (custom events), `terp.question` (an interrupt
  reason, answered by buttons, a choice, several choices or a text), and `metadata.terp` on
  the events that need it. A name outside `terp.` is the producer's own and a reader passes
  it by. There is no secret input: an answer is stored as the next message of the
  conversation, and a secret does not belong in a transcript.

  What is refused, and why. **Every object is closed but three, and every string capped.**
  The three are carried opaquely, as AG-UI carries them: an interrupt's `responseSchema`, a
  producer's own activity `content` and a `CUSTOM` event's `value`; the event rules below
  reach inside them. Control characters are refused except a prose string's tabs and line
  breaks, and a one-line string refuses the line and paragraph separators U+2028 and U+2029
  too. Every pattern means the same in Python and in ECMA-262, the engine the npm package is
  read with: it spells its classes out rather than use `\s`, `\d` or `\w`, whose sets differ
  between the two (U+FEFF is white space to one and not the other), and it ends in an
  explicit end of the input both read alike. **An outcome is always stated**, although AG-UI
  reads an absent one as success, and an interrupt outcome carries exactly one interrupt,
  because a conversation has at most one open question. **A run error is a sentence**, one
  line, so a stack trace never reaches a person. **Usage is counts**: a provider, a model and
  token figures, never content, and every count and timestamp is bounded to the largest
  integer a JSON number survives a round trip in, as AG-UI bounds them. An event is at most
  64 KiB of compact UTF-8 JSON, which a schema cannot count and every reader applies.

  A schema validates one event, and what one event keeps that a schema cannot state is four
  named **event rules** in `$defs.eventRules`: an interrupt's expiry names a day that exists,
  which a reader checks itself because date parsers disagree (one rolls 31 February over into
  March); an event nests at most `maxEventDepth` (64) levels of objects and arrays, which a
  reader measures without recursion before anything walks the event, so no event under the
  byte cap can exhaust a reader's stack; no two options of a question carry one value; and no
  string anywhere in the event, its object keys and the open objects included, holds a
  control character.
  A run keeps an order a schema cannot state either. That order is ten named **stream rules**
  in `$defs.streamRules` (opened once, closed once, everything used after it is opened and
  closed before the run finishes, every reference known, a message id and a tool call id one
  id space as they are to an AG-UI client, an activity keeping its type), and a reader that
  meets a broken one stops interpreting the run there rather than guessing past it. Where one
  event breaks several, a reader reports the first of them in the list's order, so two readers
  always name the same rule; an event that is not valid is not read, and breaks that rule
  alone.
  `RUN_STARTED` carries `metadata.terp.schemaVersion`; a reader that does not know it reads
  nothing from the run, as the declarations' readers refuse a version they do not know.

  A vocabulary with readers and no catalog rule, so `REFERENCE_SHA` did not have to move. The
  fixtures hold 28 valid and 91 refused events (twelve of them refused by an event rule the
  schema alone passes) and 45 recorded runs, each valid run with what a reader resolves
  from it and each invalid one with the one rule it breaks and where, and the spec suite reads
  every one with a reference reader. The list of vocabularies no rule
  realises, by name, now holds it beside the development-loop declaration.

## 0.40.0

### Added

- **`deployment-declaration.schema.json`** — the normative, stack-neutral schema for the
  `deployment.json` an app checks in at its project root to declare its deployable units. A
  tool that deploys an app has to know which units exist, which one serves the API, how to
  tell each is healthy, which migration histories each owns, what holds state and how it is
  backed up, and what a rollback is. Until now it could only assume one template's service
  names, and that assumption fails silently the first day an app adds a worker, a shared
  store or a second deployable.

  A file sits in exactly one of four states: absent (undeclared, which passes), `build: own`,
  `build: generated`, or `{"unmanaged": true, "reason": "..."}`. `build` is a field of its
  own, so `unmanaged` keeps the one meaning it already has in the development declaration —
  a tool cannot drive this — and is never stretched to mean "builds from its own build
  files". Units without `build`, or `build` beside `unmanaged`, are refused rather than
  guessed into a state. `generated` is in the vocabulary from this first release, so the four
  states are fixed once; a toolchain with no generator refuses it by name.

  The vocabulary is the one the units need and no more: `id`, `role`, a datastore's `kind`
  and `version`, `command` as an argument list, `healthPath` and `livenessPath`,
  `migrations`, `env`, `dependsOn`, `instances` (`one` or `many`), `size` into the file's own
  `sizes` table, and `stateful` with a `backup` policy (how often and how long kept, as ISO
  8601 durations). A named volume no declared stateful unit owns — a files volume — gets its
  own policy in `volumes`; a database the deployment does not run is `externalDatabase` with
  `{"backup": "client"}`, and `client` is valid nowhere else. `rollback.strategy` is closed,
  and `redeploy-previous-release` is the one value this version knows. Whether a particular
  rollback needs a restore is never declared: it is decided from the target release's own
  images. Defaults are stated where an absent field has one meaning (`instances: one`,
  `stateful: false`, empty `env`, `migrations`, `volumes`, `sizes` and `compose.overrides`)
  and deliberately absent where it does not: an absent `command` or `dependsOn` is not
  restated, which is not the same as one that is empty.

  What is refused at the schema level, and why. **No deploy policy**: who may publish, how
  many approvals a deploy needs, who may reach a deployed app and which gate policy applies
  are decisions about an environment, and anyone who can commit to the app could lower a
  policy kept in it. The schema names those keys in `$defs.deployPolicyKeys` with the one
  message every reader gives, and the opted-out state can never carry one. **No free image**:
  there is no `image` key, so the file cannot name a registry; a unit is built from the
  checkout or named by kind and version from the stack's datastore table, one digest per
  entry. **No hostile text**: every string has a length cap and refuses control characters,
  and a command is an argument list, never a shell string. **No unknown key** at any level,
  because a misspelt `stateful` would otherwise be a backup policy that silently does
  nothing; a `$`-prefixed annotation is exempt. Every pattern ends in `(?![\s\S])`, not `$`:
  in Python's regular expressions `$` also matches before a final newline, so a `$`-anchored
  pattern accepts `"api\n"` — including a pattern that exists to refuse control characters —
  in the language most readers of the file are written in. `(?![\s\S])` is the end of the
  input in Python and in ECMA-262 alike, and the spec suite probes every pattern for it.

  The role vocabulary is open: `$defs.knownRoles` lists the words it knows, and a role
  outside it is information. `$defs.roleResolvedFields` (`healthPath`, `livenessPath`) are the
  fields a reader resolves by role — the file carries a path and never an address, so where
  the path is reached is the role's to say — and declaring one under an unknown role is
  refused, because nothing will ever read it.

- **`deployment-declaration.fixtures.json`** — the fixtures every reader of the declaration
  runs. For each violation case of the two rules below it names the field the refusal is
  about and the values that field allows, so "rejected with the field and the allowed values"
  is something a reader's test can assert rather than a habit. It also describes, as trees a
  reader's own test builds on disk, the path escapes a corpus case cannot carry: a symbolic
  link out of the checkout (a wheel or a tarball carries no link), and a build context that
  leaves the project root but stays inside a version-control work tree — legal there, and an
  escape when the same tree lies in no work tree.

- **`backend/deployment_declaration_is_readable`** — every reader reads the declaration the
  same way, or refuses it: the schema, exactly one state, the deploy-policy message, a schema
  version, closed-vocabulary value or datastore kind and version the reader's stack cannot
  honour refused by name, every path the file leads a reader to resolved against the checkout
  with links followed, never the development profile, and a file that agrees with itself (no
  two units or volumes with one id, a size that names an entry of `sizes`, a backup policy only
  on a unit declared stateful). `static-portable`.

- **`backend/deployment_declaration_tells_the_truth`** — what the declaration says is true of
  the profile it names, read with its overrides as one resolved profile, and of the app: units
  and volumes exist, variables reach the unit (directly, or through the environment file the
  variable manifest routes them to), restated commands and start order are the profile's, a
  datastore unit runs exactly the table's digest — not a tag, not another registry, not
  another digest — every other unit runs an image the profile builds from the checkout, and a
  database left to its owner never stands beside a profile that still runs one. Migration
  labels and health paths are checked against the composed app, and skipped with a named note
  where none can be loaded. It is never a gate on topology: three APIs, no frontend, an
  unknown role, a schedule with no scheduler and a stateful unit with no backup are all never
  red here. `static-bespoke`.

  Both rules are `runtime.applicability: not-applicable`: the running app never reads the
  file, and the deploy-time checks belong to the tools that drive a deploy.

  Both ship with corpus, rooted at the project root. `deployment_declaration_is_readable` has
  40 violations — among them invalid JSON, a free `image`, a misspelt `stateful`, an unknown
  schema version, units without `build`, `unmanaged` beside `build` or without a reason, a
  shell-string command, an ANSI escape in an argument, a bell in a reason, a reason past its
  cap, a size that points nowhere, `client` on a unit, a datastore version the table does not
  carry, a duplicate id, an absolute path, a path that climbs out of the checkout, the
  development profile named as the deployment one, five deploy-policy keys at the top, in a
  unit and beside `unmanaged`, and a build context that climbs out — and 10 compliant cases:
  the seed a fresh app is rendered with, the full sketch, the opted-out state with a reason,
  an absent file, an argument list full of shell metacharacters (data, never a shell), a role
  nobody has heard of, an external database, a profile of any name, and the deploy-policy
  words used as values. `deployment_declaration_tells_the_truth` has 15 violations and 10
  compliant cases, among them a resolved profile that contradicts its base file, the table's
  own digest pulled from a foreign registry (which a checker that compares only digests
  passes), and the never-red shapes: an undeclared service with a free image and writable
  mounts, three APIs with no frontend, and claimed migrations and health paths with no
  loadable app, which must be skipped and not reported. A case that names a datastore kind
  ships the table it resolves against as `datastore-table.json`, so the corpus means the same
  on every stack.

- **The generator's words**, in `deployment-declaration.schema.json`. `build: generated` is
  in the vocabulary from this release, and a generator needs two facts no other state does.
  `generator` holds what only a generator reads and is valid only beside `generated`: beside
  `own` nothing renders, so a block there would be a request nothing honours, and it is
  refused (the schema states it as a conditional on `build`; every reader names the block).
  Its one word, `generator.systemPackages`, names operating-system packages for the
  generated backend image from a closed system-package table the stack publishes, one pinned
  source per entry, so two builds of one commit install the same thing. A reader refuses a
  name its table does not carry, naming the ones it does; a stack whose table is empty — the
  reference stack's, in this release — refuses every name, so the word exists with its
  refusal until a measured need fills the table. The pattern refuses a name that begins
  with anything but a letter or a digit, so a name can never be read as an option of the
  package manager it reaches. `volumes[].mount` (`{"path": "var/files", "units": [...]}`)
  says where a volume is mounted and on which declared units: always a path inside the
  app's `var/` directory, relative to where the image runs the app, with no segment that
  begins with a dot. Under `own` it restates the profile; under `generated` it is what the
  generator renders and it is required, because a generator has nowhere else to learn where
  a volume goes. Which paths a stack's generator can render is that stack's to say.

- **`backend/deployment_generated_files_match_their_render`** — where the declaration says
  `generated`, the build files are the generator's: changed by changing the declaration,
  the project's name or the framework release, and rendering again. Every file the stack's
  generator owns must be byte for byte its render, a path it owns that the declaration
  renders nothing for must be absent, the environment files a generated unit loads stay out
  of version control and the build context, the project's name is one the container tooling
  accepts, and the build the app's template recorded agrees with the declaration's. A
  declaration the generator cannot render is red here, naming the refusal and `own` as the
  way out, because the app chose the one state that promises a render. Silent for an
  undeclared app, `own`, the opted-out state and an unreadable declaration (the readable
  rule's). The check never writes: rendering is a command whose output is reviewed and
  committed. `static-bespoke`, `runtime.applicability: not-applicable` — the app never
  reads its build files, and the deploy-boundary controls (the release tooling's own
  render, the executor's escape audit) are the release tooling's. Its escape is the
  declaration's own state, `build: own`, and it is listed beside the other two rules
  escaped by their declaration: a marker in a file a generator rewrites would be erased by
  the next render.

  It ships with corpus, 7 violations and 4 compliant cases. A case cannot carry the expected
  render — a generator's bytes are its stack's, and move with every framework release's
  base-image digests — so the violations are red whatever the render is: a build file that
  is not a render, a build file the declaration renders nothing for, an ignore file that
  lets an environment file into the build context, a project name the container tooling
  refuses, a template answer that disagrees, a start-order cycle, and a unit of an unknown
  role with no command. The compliant cases are the four states the rule is silent in.

- **Corpus for the two words.** `deployment_declaration_is_readable` gains 7 violations (a
  `generator` block beside `own`, a system package its table does not carry, a package
  named like an option, a mount outside `var/`, a mount that climbs out, a mount naming an
  undeclared unit, a generated volume without a mount) and 2 compliant cases (a restated
  mount under `own`; a generated declaration with its mount and an empty package list), and
  `deployment_declaration_tells_the_truth` 2 violations (a mount restating units the profile
  does not mount it on, and a path it is not mounted at) and a compliant case. A case that
  names a system package ships the table it resolves against as `system-package-table.json`,
  as a case naming a datastore kind ships `datastore-table.json`.

- **`backend/expand_revisions_only_expand`** — a migration revision that declares itself
  expand-only holds only expand operations. The declaration is the promise that the previous
  release keeps working on the schema the revision leaves, which is what lets a release be
  rolled back by starting the previous release again on the same database instead of
  restoring a backup and losing every write since. The list is closed: a new table with what
  is its own (a foreign key from it only with a cascading or nulling delete action, never onto
  a soft-deleted table) and its seed rows; a column added to an existing table that is
  nullable, defaulted or generated, with no uniqueness, no check and at most a nulling key on
  that nullable column; an index that is not unique. Everything else is refused, any raw
  statement and any data write to an existing table included, and so is a merge revision and
  a declaration the checker cannot read. `static-portable`, `runtime.applicability:
  required`: the reference stack's migration run refuses the same operations as they
  execute, before their DDL.

  It is the first rule with no way out at all, neither a marker nor an `escape`: a revision
  that needs an operation off the list declares that it is not expand-only, which is the
  rule's other answer and costs only its own release's restore-free rollback. The spec suite
  lists such rules by name, as it lists the governance rules, and the generated rule page
  says where the way out is instead of calling the rule a governance rule. Corpus: 10
  violations, each with its expected finding, and 3 compliant cases (a new table with its own
  unique index, cascading key and seed rows beside nullable, defaulted and generated columns;
  the batch-block shape a SQLite-backed generator writes, with a nulling key over the column
  it adds; and an undeclared revision full of drops, which the rule does not read). Two
  detector residuals are recorded: an operation made in a helper function, and the order of
  operations inside one revision.

- **The catalog's `escape` field.** A rule over a declaration that cannot carry an inline
  marker — a JSON document has no comments — had nowhere honest to state its way out: the
  marker spelling `opt_out` records is one nobody could write, and the generated rule page
  would have told a reader to add it. `escape` states the declared state that is the rule's
  one governed way out, in place of `opt_out` and never beside it. The rules that may use it
  are listed by name in the spec suite, as the escape-hatch governance rules are, so no entry
  can grant itself one; it is normative prose and is held to the same stack-neutral check as
  `title` and `intent`.

- **`workbench-declaration.schema.json`** — the stack-neutral vocabulary of the
  `workbench.json` an app checks in to say which parts of its development loop a tool that
  drives it relies on: the compose file, which service plays which role, the variable each
  host port arrives through, where the API says it is ready, the variables through which the
  source root and the framing grant reach the containers, and the commands of an app whose
  loop is not the compose shape a tool assumes. Two readers had each written their own copy
  of these words, with their own defaults, and they disagreed: a tool read and ran two
  command slots (`containerLogs`, `recreate`) the gate's checker did not know, and the
  checker held an `env` block of seam names that the tool never read, so an app that renamed
  a seam passed its gate and then got the old name set. The words now have one owner.

  It describes schemaVersion 1 as both readers read it: three states (absent, declared,
  `{"unmanaged": true, "reason": "..."}`), open objects (a service it does not name, a role
  nobody has heard of and a key it lacks are never refused), and nine command slots, any of
  which means a `start` is declared. What changes for a file both readers accepted is a value
  they used to coerce or skip in silence: a field of the wrong type, a blank command, a
  control character, a string past its cap, a lower-case variable name. And one refusal is
  new, because a reader puts every declared variable name into the environment of the
  commands it runs: a `hostPortEnv` or seam named in the container toolchain's or the
  dynamic loader's namespace (`$defs.reservedEnvironmentPrefixes`) or one the process
  environment reads for itself, such as `PATH` or `HOME` (`$defs.reservedEnvironmentNames`),
  is refused. The other refusals the keyword subset cannot state are named the same way: a
  field resolved by role under a role no reader looks up (`roleResolvedFields`,
  `knownRoles`), and a compose file named as a deployment profile
  (`deploymentProfileMarkers`). A reader refuses a `schemaVersion` it does not know, and an
  unreadable declaration is never read as an absent one.

- **`workbench-declaration.fixtures.json`** — what every reader of the development-loop
  declaration runs: 16 valid documents with what a reader resolves from each (the state, the
  compose file, per known role the first entry's service and the first value of each field,
  the seams and the command slots a reader knows), 46 invalid ones naming the field the
  refusal is about and the values it allows, 8 of them marked as beyond the schema, and 2
  texts that are not one JSON document.

  A vocabulary, not a rule: no catalog entry realises it. Holding a file to the compose file
  it names is the reference stack's check of its own development loop, which another stack
  need not have in this shape; what every reader must agree on is how the file reads, and the
  fixtures fix that. The spec suite reads every fixture with a reference reader of the `$defs`
  lists, and lists by name the declaration vocabularies no rule realises, each of which must
  ship its fixtures.

- **`backend/personal_fields_are_declared`** — a model field named like personal data says
  whether it holds personal data. Personal data has no shape a redactor can find, so a log, an
  audit trail or an outbound payload can withhold an address only where the model holding it
  declares the field personal, and the declaration is per field and per model: a schema that
  redeclares a field without it has declared the field not personal. A field whose name is in a
  short vocabulary (an email address, a phone number, a date of birth, a national identifier, a
  person's name, a home address, matched against the name's last words, so `contact_email` is
  in and `email_verified` is not) is declared personal on every model that declares it, or
  carries a justified opt-out saying why it holds no person's data. The vocabulary is a
  floor, not a definition: a postcode, a bare address or a bare name belongs to an
  organisation as often as to a person. `static-portable`, `runtime.applicability:
  not-applicable`: the running app can see a declared field, but not that a justified opt-out
  was a decision rather than an oversight. 4 violations (a table, a schema that redeclares a
  declared field plainly, the noun as the name's last words in an update schema, a model
  through an app-owned base and a plain one) and 2 compliant cases (declared on the table and
  the schema beside names outside the vocabulary; a dataclass, a plain class and function
  parameters, none of them models). Two detector residuals are recorded: a model whose base
  comes from another package under an unknown name, and a model built at runtime.

- **Corpus for the declaration in two existing rules.** A field declared personal still caps
  its length and still may not be a plain unique column on a soft-deletable table:
  `input_str_fields_have_max_length` gains a violation and a compliant case, and
  `no_unique_columns_on_soft_delete_models` a violation, so a declaration helper that forwards
  the field's keywords is no way around either.

### Changed

- **`backend/no_adhoc_logging_config` no longer claims more than the redaction does.** Its
  intent said the central filter redacts "secret/PII". It recognises secrets by name and by
  shape, and personal data only where a model declares the field personal; the intent now says
  so. Prose, no change to what the rule refuses.

- **The spec suite's validator applies a keyword by the type of the instance**, as JSON Schema
  specifies, rather than only when the schema also says `type`. Before, `{"required":
  ["unmanaged"]}` constrained nothing, so an `if` written the ordinary way held for every
  instance. It also compares by JSON value — `true` is not `1` — and gains the keywords the
  declaration uses (`const`, `maxLength`, `maxItems`, `uniqueItems`, `patternProperties`,
  `dependentRequired`, `if`/`then`/`else`, `number`, `exclusiveMinimum`, with `$defs` and
  `default` as annotations), each with its negative case. No existing artifact changed verdict.

- **`backend/no_destructive_migrations` reports renames, NOT NULL tightening and constraints
  the existing rows may break.** The rule named drops and type changes and nothing else, so a
  conformant checker passed two steps that break a deploy the same way. A rename of a table or
  a column breaks the release still running, which reads the old name. Tightening an existing
  column to NOT NULL fails on the first row that holds NULL. Neither shows on the empty
  database a migration test upgrades. The intent now names five kinds of step: a drop, a
  rename, a type change, a NOT NULL tightening, and a constraint added to an existing table
  (unique, check, foreign key, primary key, a unique index, or the validation of one first
  added without checking the existing rows). It also says what each finding tells the author
  to do instead: expand, backfill the rows outside the upgrade, and contract in a later
  release, where the contract step is the one the governed marker justifies. Two shapes are
  not findings, because no existing row can break them. One is a step on a table the same upgrade creates. The other is a unique,
  foreign-key or unique-index constraint on columns the same upgrade adds nullable with no
  default, which is how a new reference column is usually written. Not being a finding does
  not make either an expand step: whether the previous release keeps working after an
  upgrade is a separate question, which this rule does not answer.

  A changed contract: a conformant checker now reports steps it passed before, and one
  published sample changes verdict. `compliant-01` tightened an existing column, so it now
  restates a constraint the column already has, which is still compliant. Five violations are
  new, each with its exact findings: renames, including an f-string and a statement run
  through the driver (`violation-06`); NOT NULL tightening, including a column added,
  back-filled and tightened in one release (`violation-07`); constraints, including a unique
  constraint marked `NOT VALID`, which the qualifier does not apply to, and one on a new column
  that carries a server default (`violation-08`); every kind on a batch block
  (`violation-09`); and raw type changes, including a column named `type` (`violation-10`).
  Three compliant cases are new: the expand halves and the statements that share a spelling
  with a destructive one (`compliant-03`), a table the same upgrade creates (`compliant-04`),
  and the batch spelling of a new reference column (`compliant-05`). `compliant-03` also
  contracts a precision fix: `DROP NOT NULL` relaxes a column and is no drop. A checker that
  knows only drops and type changes misses every finding in `violation-06`, `-07`, `-08` and
  `-10` and four of six in `-09`, and it reports `compliant-03`. Three residuals are recorded
  for the rule: a statement the source does not spell out, a constraint on a new nullable
  column that the same upgrade fills first, and a constraint written inline in a raw column
  addition.

  The rule also reads what a migration runs beyond what its upgrade spells: a function of the
  same revision that the upgrade calls, transitively and each once; an operation imported under
  its own name or another, or looked up by a literal name; the function a top-level alias names
  as the upgrade; a schema drop in a raw statement; each statement of a raw text that holds
  several, split only where a statement ends; and every revision file the migration tool loads,
  a name that begins with an underscore included. Seven violations hold those, each with its
  exact findings: two helpers that call each other (`violation-11`), operations imported by name
  (`violation-12`), the upgrade named through an alias (`violation-13`), operations looked up by
  a literal name, on a batch block too (`violation-14`), schema drops (`violation-15`), two
  statements in one text beside a quoted semicolon (`violation-16`), and a revision file whose
  name begins with an underscore (`violation-17`). A checker that reads only what the upgrade
  spells, in files whose names do not begin with an underscore, reports none of `-11` to `-15`
  or `-17`, and one finding fewer in `-16`. `compliant-06` holds the boundary: a helper only the
  downgrade calls, a dollar-quoted body whose semicolons end no statement, and a package marker
  in the versions directory, which the migration tool never loads. Five residuals join the
  three: an operation whose name is computed, a step reached other than by calling a top-level
  function of the revision by name, an upgrade bound to anything else, rows deleted through an
  object-relational session, and a revision file in a subdirectory the tool searches only when
  configured to. The first residual now names a query-builder construct as well.

- **`backend/not_null_columns_are_backfilled` says "tighten it in a later release"**, where it
  said "a later revision": a later revision in the same release ships the contract step with
  the expand step, and that release can no longer roll back without a restore. Prose only.

- **`backend/migration_history_is_intact`'s runtime rationale describes the narrowed check.**
  The reference stack's orphan check no longer refuses every revision the code does not
  define: it admits one the migration record proves inside the schema window (one migration
  run ahead, every revision of it expand-only, on the same framework version, walking back to
  exactly the code head). A rewritten or deleted revision is still never inside it. Prose only.

A changed contract, hence the minor: a new catalog field (`escape`), two new vocabularies
(the deployment declaration and the workbench declaration), five new rules
(`deployment_declaration_is_readable`, `deployment_declaration_tells_the_truth`,
`deployment_generated_files_match_their_render`, `personal_fields_are_declared` and
`expand_revisions_only_expand`), and a rule that reports more (`no_destructive_migrations`).
`REFERENCE_SHA` names a reference commit that carries every one of them, so
`certify-against-reference` holds this release whole.

105 rules: 87 backend, 18 frontend.

## 0.39.0

### Changed

- **`backend/no_raw_outbound_http` refuses `httpx2`.** `httpx2` is `httpx` continued under a
  new name, API for API, and the reference realisation listed `httpx` without it. A module
  could import it and reach the network with none of the controls the rule exists for, and a
  conformant checker would report nothing. The reference now names it beside `httpx`.

  A changed contract, hence the minor: a conformant checker now reports the import. Ships with
  corpus. The violation imports `httpx2` both ways (`import httpx2`, `from httpx2 import
  Client`), which a checker that knows only `httpx` passes.

## 0.38.0

### Changed

- **`frontend/locale-catalogs-complete` refuses a descriptor factory.** The rule inventories
  descriptors where they are written, and a helper such as `(id, message) => ({ id, message })`
  hid every call through it. The copy sat in the call's arguments, so a target locale could be
  missing the entry and a conformant checker reported nothing. The intent now says a descriptor
  is written where it is used, and that a function building one from its own parameters is
  refused. A record built from data is named as outside the refusal: from a member of the
  record, from a destructured object, or keyed into data. The reference realisation names the
  pattern to write instead.

  A changed contract, hence the minor: a conformant checker now reports the factory. Ships with
  corpus. The violation is a factory whose English entry is missing, which a checker without the
  refusal passes. The compliant case holds the three record shapes, which must not be reported.

- **`frontend/no-untranslated-ui` states that a property that is not text is out of scope.**
  `columns="auto"` on a layout component is a keyword, not copy, even though `columns` is text
  where a component takes it as text. Ships with a compliant case (`Grid` and `DetailList` with
  `columns="auto"`) that a checker reading every such attribute as copy fails.

### Added

- **`frontend/no-framework-markers`** — app-authored source never writes the stack's component
  markers. A conformant stack marks the element each of its components renders, and two of its
  own controls trust that mark: the stylesheet selects on it, and the runtime half of
  `layout-contract` identifies a slot's children by it. Nothing refused an app writing one. A
  hand-written marker borrows a component's styling without composing the component, which is a
  way around `no-inline-styling` that no attribute refusal sees, and it passes the runtime slot
  check as the component it names. The markers are the stack's inventory, and only the stack
  writes them.

  It came up where a test locates one of the stack's own screens by its markers, which raised
  the question of whether an app that replaces that screen should render them too. It should
  not. The app owns the screen it replaced, so its tests locate that screen by the roles and
  accessible names it renders, and the entry says so rather than leaving a forged marker as the
  obvious way to keep a shared test passing.

  `runtime.applicability` is `not-applicable`: a marker in the rendered page is the same
  attribute whoever wrote it, which is exactly why a forged one passes the controls that read
  it.

  Ships with corpus. The violations are the attribute in markup, the name as the key of a
  properties object spread into a replaced sign-in screen outside any module, an
  attribute-setting call, and an assignment to the element's data-attribute map. The compliant
  cases are the component composed with a test identifier on it, and DOM code writing other data
  attributes, which a checker that matched any data-attribute write would fail. Two residuals
  are recorded: an attribute name that is not a literal, and any route the violations do not
  name.

- **`frontend/token-styled-elements` refuses a raw `<meter>`.** The stack now ships a
  token-styled meter (`Meter` in the reference realisation), and a raw element beside it is a
  second way to show one bounded value, without the stack's theming, contrast pairings or
  accessible name. `meter` joins `restrictedElements`, and the rule's prose and reference name
  it. A changed contract: a conformant checker now reports the element. Ships with a
  violation case.

## 0.37.0

### Changed

- **`backend/no_raw_outbound_http` refuses the standard library's mail client.** The rule
  already covered the lower-level routes to the network — `socket`, `http.client` — and
  not `smtplib`, so a mail sent from an application module passed with every decision
  the rule exists to centralise left at the call site: whether the session is
  encrypted, whether the relay's certificate and name are checked, whether a password
  crosses the network in the clear, and how long a silent server may hold the caller.
  The intent now names encryption and certificate checks among those decisions, and the
  reference realisation names the capability outbound mail goes through.

  A changed contract, hence the minor: a conformant checker now reports an `smtplib`
  import. Ships with corpus: a violation (the module import and a `from` import of its
  implicit-TLS client) and a compliant near-miss — the `email` package, which formats
  and parses messages and opens no connection, and must not be reported.

## 0.36.0

### Added

- **`backend/no_dynamic_sql` records the DB-API cursor shape as a residual.** The check
  matches the reference stack's `text(...)` construct, and a package that does not model
  the schema it talks to never writes one — it drives a raw cursor, where
  `cursor.execute(f"...")` is invisible to this rule however the statement was built. The
  shape is not ungoverned: the reference stack delegates it to a stock analyzer's
  SQL-string-construction rule, blocking in the platform repository and in every generated
  project. But that lane sits outside the catalog, so the limit belongs in the place this
  standard records limits rather than being implied by a rule title.

- **`backend/permission_gated_reads_disclose`** — a read gated by a **named permission**
  must record that the data was disclosed.

  An audit trail emitted from the write chokepoint is unbypassable and, for exactly that
  reason, mutation-only: it answers *who changed what* and never *who looked*. For the
  data an application guards most closely — a credential reference, a salary, a case
  file, a customer list — reading is the whole of the harm, and a principal holding the
  grant can enumerate every row and leave nothing behind.

  Not every read warrants a record: one per read of everything buries the entry somebody
  will eventually need. The discriminator is already written in the source by the author.
  A route carrying a named-permission requirement is one where a role tier was judged
  unable to express the decision — *any editor may read here* was not good enough — which
  is the application saying this data is sensitive. That marker is the one the rule reads,
  so it needs no new field on a permission or a policy.

  Scoped to **safe methods**: a mutating route behind the same grant is already recorded
  by the write chokepoint, and a second record would blur what a disclosure means. The
  record must be written **before** the data is returned, so it is the precondition of the
  disclosure rather than a report on it, and a failing trail fails the request instead of
  quietly losing the entry.

  `runtime.applicability` is **deferred**, with its rationale and tracking recorded. A
  running system can observe the invariant and refuse fail-closed at response time, but it
  cannot write the record the rule asks for: the authorization layer knows the principal,
  the module and the requirement, and not *what* was disclosed. A control that emitted
  automatically would satisfy the rule while recording "somebody read this endpoint" in
  place of "somebody read this row".

  Ships with corpus: two violations (the requirement on the route registration, and the
  same requirement declared in the endpoint signature — the form a checker reading only
  registration keywords reports as gated by its tier alone) and two compliant cases (a
  read that discloses, and a write behind the same grant that correctly reports nothing).

### Changed

- **Five rules' compliant sets now contract PRECISION, not only detection.** The corpus
  contract asserts that a rule has a violation case and a compliant case — never what is
  in either. So a rule whose compliant set was one minimal pair contracted detection and
  said nothing about false positives: a checker that matched the bare token certified.
  Measured across the catalog, 61 of 98 rules shipped exactly one compliant case, running
  1 to 31 lines with a median of 6.

  Where an entry states an exclusion in its own prose, the compliant set is the only thing
  that can hold a second implementation to it. These five stated one and nothing exercised
  it:

  - `no_todo_fixme` — "matching ignores identical text inside strings or docstrings". The
    new case puts all four markers in string constants and docstrings.
  - `no_oversized_python_files` — "generated/vendored caches, the migration history and the
    test tree are excluded from the scan". Three over-cap files, one in each excluded
    location.
  - `no_print` — the subject is one builtin, so `printer.print(...)`, `report.print(...)`
    and the word in prose must not fire.
  - `no_star_imports` — the subject is one import *form*, so the form quoted in a string
    and in a comment must not fire.
  - `no_eval_or_exec` — the subject is two builtins, so `interpreter.eval(...)`, a function
    named `evaluate`, and an `executor=` keyword must not fire.

  Each is one file packing several near-misses, the shape
  `not_null_columns_are_backfilled/compliant-02` already used. Verified against the
  reference implementation's own checker rather than asserted: the framework's corpus
  suite goes from 286 to 291 cases with all five green, so they contract real precision
  instead of describing it.

  `README.md`'s general claim that "the compliant cases pin the near-misses that must not
  fire" is qualified to the families its own parenthetical enumerates, and says what the
  contract actually asserts.

- **The generated rule pages stop publishing a matcher description as advice.**
  `tools/generate_rule_docs.py` rendered `reference` under **"What to do instead"**, and
  across the 89 entries that carry the field roughly half say what the compliant code looks
  like while roughly half say what the check flags and what it deliberately ignores —
  several say both. Under a remediation heading, every entry of the second kind read as
  instruction: `no_todo_fixme`'s page told the reader to "instead" do what is in fact a
  description of the matcher.

  The heading is now **"How the reference stack realises this"**, which is true of both
  kinds, and the schema's own one-liner says so. Deliberately one field rather than a split
  into `remediation` and `detection`: no consumer distinguishes them — the finding
  envelope's `fix_hint` is sourced from the reference stack's guide topic, not from here —
  so a split would be 89 judgement calls in service of a distinction nothing reads.

- **`alembic_downgrades_not_empty` stops claiming reversibility is unprovable.** Its
  `runtime.rationale` ended "the reversibility guarantee exists only in source", which is
  false: it is provable at build time on a scratch database by rehearsing the rollback. The
  classification is unchanged and still correct — a forward deploy never executes
  `downgrade`, so there is no fail-closed control a running system could carry — but the
  reason is now about the runtime rather than about the guarantee, and the rationale says
  what the earlier sentence got wrong.

  A second build-time enforcement entry records the executed rehearsal the reference stack
  now ships beside the source check.

- **A `runtime` enforcement ref may no longer name a private symbol**, and the sixteen
  that did are renamed. `_freeze_app_route_registration`,
  `_validate_declared_operations`, `_validate_policy_write_tiers` and ten more now cite
  the public spelling the reference implementation has adopted; the two that are methods
  on a public class (`_save`, `_without_managed_columns`) cite `BaseService`, which is
  the nameable, stable seam — the method is not, and renaming it would be a real API
  decision rather than a spelling fix.

  Two things were wrong at once while those names stood. Outwards, a private name is
  unusable by any second implementation: it is the reference implementation saying "this
  may be renamed without notice" about the very symbol this catalog cites as the control,
  and stack-neutrality is the property this repository exists to make checkable. Inwards,
  it made a refactor the reference implementation's own design explicitly permits —
  renaming a private validator — a breaking change to a released standard, repairable
  only by cutting a spec release. The two repositories were holding each other still and
  neither had said so.

  `test_no_runtime_ref_names_a_private_symbol` makes the class of drift impossible rather
  than merely fixed. A class name stays legal, because it is sometimes the honest answer.

- **`backend/no_hardcoded_credentials` decides on the value, not only on the name.**
  The rule matched a credential-shaped identifier assigned to a non-empty string
  literal, with no view of what the string held. Three shapes therefore read as leaks
  and are not:

  - `TOKEN_ENV = "SOME_API_TOKEN"` — the NAME of a credential, not one;
  - `TOKEN_PATH = "/api/v1/auth/token"` — a URL path;
  - `AUTH_TOKEN_FORMAT = "Bearer {token}"` — a wire format, whose secret part is
    precisely the part that is not there.

  The cost is not noise. An app's escape-hatch budget is the only friction metric this
  standard defines and its only ratchet, and a rule whose markers are usually nothing
  teaches a reviewer to give the one that is something the same glance. That is how a
  fail-closed control becomes decoration — the failure this rule exists to prevent, one
  level up.

  So four shapes are now exempt, and every one of them is a statement about the VALUE.
  The name list is untouched: narrowing it would lose real findings.

  1. An enum member whose literal is its own name (unchanged; it was already exempt).
  2. A name the module itself uses as an environment key — `os.environ[TOKEN_ENV]`,
     `os.getenv(...)`, `os.environ.get(...)`. This is the strongest evidence available
     without leaving the file, because it is the module saying in code what the string
     is.
  3. A `_ENV` / `_PATH` / `_HEADER` name whose value matches the grammar that suffix
     implies. Each grammar has to **refuse a password** to qualify, which is a sharper
     bar than "looks plausible": `hunter2` is a valid identifier, a valid header name
     and a valid environment variable name once upper-cased. So the conventions do the
     discriminating — an environment variable's name is multi-word, a header's name is
     hyphenated, a path starts at a root — and each pattern requires that separator.
     `TOKEN_ENV = "HUNTER2"` is still a finding.
  4. A `_FIELD` / `_COLUMN` / `_PARAM` / `_REFERENCE` name whose value spells the name
     itself (`CLIENT_SECRET_FIELD = "client_secret"`). No grammar can serve here,
     because a field name and a password are the same shape; only the equality is
     evidence. This is the enum exemption generalised.

  None of them weakens the literal-format scan, which reads every string in the tree
  whatever name it is bound to — so a real key pasted inside any of these shapes is
  still caught, by the other half of the rule.

  The fifth and last exemption is the one that has to be stated most carefully, because
  it was first written wrong. A literal carrying a substitution slot is a wire format —
  but only under a `_FORMAT` / `_TEMPLATE` / `_PATTERN` name. Deciding it on the VALUE
  alone exempts any secret that happens to contain a brace pair or a %-slot, and
  generated passwords and pasted service-account JSON contain one as readily as a
  template does: `DB_PASSWORD = "aB3{xY9}qZ"` went silently clean, and the
  literal-format scan does not cover it either, because that only knows AKIA, ghp_,
  github_pat_ and PEM headers.

  The header grammar likewise admits the registered single words (`Authorization`,
  `Authentication`, `Cookie`, `Origin`, `Referer`) beside the hyphenated form.
  Hyphen-only refused `Authorization` — the header an app wiring a client actually
  names — so most of the markers this change invites apps to retire could not be
  retired, which is the whole cost it addresses. A password does not happen to equal a
  registered header name.

  `corpus/backend/no_hardcoded_credentials/compliant-04` contracts the exempt shapes,
  `violation-06` the near misses — each line wears an exempt shape and holds a
  credential anyway — and `violation-07` the value-only trap specifically, so no
  implementation can repeat it.

## 0.35.0

### Added

- **`secret-scanning`** joins the assurance-profile lane vocabulary, as a **required**
  lane. It asks whether the repository was scanned for committed credentials, *including
  its history*.

  The standard already required an `appsec-baseline`, and a conformant toolchain's
  realisation of it — a static analyser over the source — reads like it covers this. It
  does not, and the gap is not a detail of which analyser: a source rule can only see
  the working tree. A credential that was committed and then removed is gone from the
  tree and still in the history, still fetched by every clone, still valid until someone
  rotates it. That is the common shape of the incident, and no lane of the vocabulary
  answered for it.

  The catalog's own `backend/no_hardcoded_credentials` is the tree-level half and stays
  exactly as it is. This lane is the half a rule cannot be, which is why it is a lane:
  the evidence comes from a tool that reads the object graph rather than the source, and
  no `enforcement` entry in a catalog schema can describe that.

  Required rather than recommended, on the same footing as `dependency-audit`. A
  recommended lane informs the reader; a leaked credential is not a thing a release
  should be able to inform its way past.

  Toolchains that do not yet realise it report it `not-run`, as the schema has always
  required of an unrealised lane — never dropped, and never counted as passed. The
  claim (`ok`) is then false until the lane is implemented, which is the intended
  pressure and the reason this is a minor bump rather than a patch.

- **`backend/not_null_columns_are_backfilled`** — a `NOT NULL` column added to an
  existing table must back-fill the rows it meets.

  Autogenerate writes `add_column(sa.Column('rank', sa.Integer(), nullable=False))` for
  a new non-nullable field, and it is the one line of a generated revision whose
  correctness the generator cannot judge. The statement succeeds against an empty
  database and fails against one that holds rows, because every row already there needs
  a value the statement never supplies.

  What makes it a rule rather than a paragraph is where the failure lands. A migration
  test upgrades a *fresh* scratch database, which is exactly the database the statement
  is correct against, so the revision passes the suite, passes review, and then fails on
  the first environment that has data. Nothing between the author and production is
  positioned to notice, and the generated header's "please adjust!" is the one
  instruction in the file no gate can read.

  The rule reads `upgrade()` and only `add_column`. `create_table` is out of scope — a
  table created there holds no rows — and so is a column added to a table the same
  `upgrade()` creates; both stay clean without a marker. Every spelling of the statement
  is covered — the direct call, a `batch_alter_table` block, and the keyword forms
  (`column=`, `table_name=`) — because a rule a keyword can switch off is not a control.
  A table name that is not a string literal is read as one that may hold rows, since the
  populated table is the case the rule exists for. The remedy is a `server_default`, or
  expand/contract across two releases where no literal default is right.

## 0.34.0

### Added

- **`backend/references_declare_delete_behaviour`** — a stored reference declares what
  a delete of its target does, and the standard does not say which action that should
  be.

  A foreign key has a referential action whether or not anyone chose one: SQL supplies
  `NO ACTION` when nobody does, so the action you get by not choosing is
  indistinguishable in the source from the action you chose. Neither a reader nor a
  reviewer can tell a deliberate "the database takes no action here, the owning service
  handles this" from an oversight. That is the whole gap, and it is a legibility gap
  rather than a behavioural one, which is why the fix is a declaration.

  The evidence for admitting the rule at all (the catalog's breadth is otherwise frozen)
  is in the reference implementation itself: the generated application template ships a
  model-versus-database drift check that runs against SQLite, and a foreign key's
  referential options are compared only when the backend reflects them — which SQLite
  does not. Every generated application has therefore been running a green drift check
  that proves nothing about referential behaviour. The reference stack's own single
  foreign key was also undeclared.

  That no *default* would be correct is a separate claim, and it is the one place this
  entry rests on an outside observation: across a large application on the same ORM and
  migration tooling (not built on the reference stack), the three actions appear in
  comparable volume — roughly 40% delete-with-parent, 30% refuse-the-delete, 28%
  blank-the-pointer over some four hundred declarations.

  So the rule enforces that an action was **named**, never which one. Every SQL action
  is accepted, the explicit form of the default included — and the reference
  implementation makes that form emit no clause, so adopting the declaration on an
  existing schema costs no migration.

  The entry carries a second condition, and it is the one worth reading twice: an action
  that **cannot fire** is not a declaration but a belief. Where the platform turns a
  delete into a lifecycle stamp rather than a row removal (a soft-delete trait), no
  `DELETE` statement ever reaches the constraint, so delete-with-parent,
  blank-the-pointer and point-at-the-default are all dead code against such a target —
  blank-the-pointer worst, because the referencing rows keep a live, non-null pointer to
  a row that row-scoping now hides from every read, and the reference reads as broken
  rather than absent. The dividing line is deliberately not "passive versus active":
  refuse-the-delete and explicit-no-action are accepted because they only ever described
  the hard-delete path nothing in-band can reach, so they promise nothing that fails to
  happen. Against such a target, declare one of those as the backstop and perform the
  lifecycle cascade in the owning service.

  `runtime.applicability` is **`deferred`**, with the reason recorded rather than
  implied. A running system can observe an undeclared action from its own mapper
  metadata, and the reference implementation ships that audit as a callable helper; what
  it does not do is run it unconditionally at boot, because the shared model registry is
  process-global and accumulates every table any test declares, so one ad-hoc fixture
  with a bare foreign key would fail an unrelated later test. The named seam is a boot
  check scoped to the application's own declared packages. Note also that the build-time
  half is strictly more capable in one respect no runtime check can match: only the
  source distinguishes a deliberately declared no-action from an undeclared one, because
  both compile to the same schema.

  Ten corpus cases: six violations (the ORM's shorthand with no action, a hand-built
  column, a table-level constraint, and all three unreachable actions against a
  soft-deletable target) and four compliant (an action that can fire, the full action vocabulary
  including the explicit default, the two non-helper spellings that also made the
  decision, and the two honest actions against a soft-deletable target).
- **`frontend/no-raw-random-uuid`** — minting a UUID goes through the stack's seam, for
  the same reason `no-raw-clipboard` exists and with the same shape of defect.

  `crypto.randomUUID` is declared unconditionally by the DOM lib and exists only in a
  secure context, so on a plain-http origin that is not localhost the call is a call on
  `undefined` and throws synchronously. Nothing in the type system reports it. Neither
  does a test run, and that is the part worth stating: localhost *is* a secure context, so
  the class is invisible to the type checker, to review and to CI simultaneously, and
  appears for the first time in a deployment.

  It is a rule rather than a lesson because a conformant stack routes applications into
  it. An idempotency contract keyed on a **client-generated** request key means an app
  adding retry-safety reaches for exactly this method, and a stack whose default
  deployment topology publishes plain http puts that app in an insecure context by
  default. Those two defaults compose into a defect neither one looks like on its own.

  The entry is about the defect, not about identifiers. A conformant seam feature-detects
  and falls back to a source of cryptographic randomness that is **not**
  secure-context-gated — never to a weaker one. A value standing in for an idempotency key
  or a record id is one a collision corrupts, so silently reducing its entropy to keep a
  call site quiet is a worse outcome than the throw, and the entry says so. For the same
  reason the refusal stops at `randomUUID`: `getRandomValues` is not gated, is not this
  defect, and is what a compliant seam is built on.

  Five corpus cases: three violations (the direct call, the destructured binding, the
  `globalThis`-prefixed spelling) and two compliant (the seam, and `getRandomValues`,
  which must stay legal or the rule is a word filter).

## 0.33.0

### Changed

- **`frontend/no-untranslated-ui` does not reach a comparison operand.** The rule's
  subject is text that is rendered, and an operand of a comparison is not: the expression
  evaluates to a boolean, so the literal in `status === "paused"` is a state token being
  tested and reaches no screen in any locale. The reference implementation walked both
  sides of every binary and logical expression, so the ordinary React status guard could
  not be written without hoisting the comparison into a variable above the JSX - done
  eighteen times in one feature slice before anyone asked whether the rule meant it. It
  did not: this is the entry stating a boundary the intent already implied, and a
  `compliant-02` case contracting it. The left operand of `&&` is the test and is likewise
  out of scope; `||`, `??` and string concatenation can render either side and stay in
  scope on both. **A checker that reports a comparison operand no longer conforms.**

### Added

- **`frontend/no-raw-clipboard` — the browser API whose type says it is always there, and
  is not.** The DOM lib types `navigator.clipboard` as always present; it is absent outside
  a secure context, so on a plain-http origin that is not localhost
  `navigator.clipboard.writeText(...)` is a property access on `undefined`. It throws a
  **synchronous** `TypeError` before any promise exists, so a `.catch` on the call never
  runs and neither does a `try` around an `await` that was never reached — and the type
  checker reports nothing, because as far as the type is concerned the property is there.
  The whole class is therefore invisible to review, to a type check and to a test that
  runs on localhost; the observable outcome is a control that does nothing and says
  nothing, found by a person clicking it in a deployment served over http.

  That is what makes it a rule rather than a lesson: every app reaching for the API
  directly rediscovers it, and a seam that feature-detects and reports a refusal is a
  thing a stack can ship once. The rule refuses any *access*, not merely a call —
  `const c = navigator.clipboard` is the same throw one line earlier — along with the
  `window.`/`globalThis.` prefixed, computed (`navigator["clipboard"]`) and destructuring
  (`const { clipboard } = navigator`) spellings, each of which binds the same `undefined`
  under a different name. `runtime.applicability` is `not-applicable` and the rationale is
  the sharp part: a runtime control would have to observe the very `TypeError` it exists
  to prevent, and could not tell an app calling the API directly from a seam's own feature
  detection, which reads the identical property.

- **The rule pages publish each rule's detector residuals, and the exception-text rule
  records the channel it never sees.** `corpus/RESIDUALS.json` has always held the forms a
  precise, low-false-positive checker is not required to catch, so two implementations
  agree on where detection ends instead of each guessing — but it held them for *checker
  authors*. Someone reading `docs/rules/<surface>/<rule>.md` saw what the rule requires
  and nothing about where it stops, which left the one artifact stating a boundary in the
  one place a non-technical reader never goes. Every page for a rule with residuals now
  carries a **"What the check is not required to catch"** section generated from that same
  data, and says outright that a residual is a limit of the *check* rather than permission
  to write the form: the rule still governs it, and review is the control there.

- **`backend/no_exception_text_in_responses` gains the residual for text that is persisted
  rather than raised.** Its two recorded limits were both raise-site dataflow — an error
  bound to a local and raised on a later statement, and a helper that takes the caught
  exception and returns a message string — and both stay inside one request. The form
  neither covers is exception text a handler *stores*: `row.failure_reason = str(exc)` on
  a column a read DTO later exposes, reaching a client through an ordinary successful read,
  separated from the raise site by a database write and a subsequent request. Nothing
  static connects those two, so the Standard was silent about a channel carrying precisely
  what the rule exists to keep out of a response — a driver's text naming a host, a table
  or a path. Recorded rather than claimed, which is the ratchet's whole discipline: closing
  it means adding the corpus case that contracts it, not a quiet widening.

- **`backend/no_manual_actor_stamping` names the fourth shape, which is uniqueness.** The
  entry classified three - assignment forges the trail, comparison against a principal is
  inline object-level authorization, a read is neither - and an author who wants "one
  decision per reviewer per record" has none of them. That is uniqueness keyed on the
  actor: it forges nothing and decides nothing about who may act on a row, it asks whether
  a SECOND row may exist, and the ownership seam the entry redirects to has nothing to say
  about that. Reaching for the query form and being refused reads as the requirement being
  unavailable, and one was removed from a governance table on exactly that reading.

  It is available. The entry now names the shape that expresses it - a
  `UniqueConstraint("record_id", "created_by_id")` in `__table_args__`, contracted by a
  new `compliant-05` case - and says why the query form stays refused: no static check can
  tell a uniqueness probe from an inline authorization filter, because they are the same
  expression. So the refusal pushes an author toward the constraint, which is also the
  race-free implementation where a check-then-insert is not, since two concurrent requests
  both pass the probe. Nothing about the rule changes; what changes is that its scope is
  discoverable without trying both.

  Neither entry adds a rule. Both are the legibility half ADR 0122 redirects effort to:
  the catalog's breadth is frozen and explaining an existing refusal is the work that
  remains.

## 0.32.0

### Added

- **`test-adequacy` joins the assurance lane vocabulary (RECOMMENDED) — the five existing
  lanes can all pass over a suite that asserts nothing.** Every one of them runs checks and
  reports verdicts; not one asks whether the suite *could have failed*. The catalog reaches
  the syntactic form of that gap and, by construction, cannot reach the rest:
  `no_empty_tests` refuses an empty body, a bare `pass`, a constant assertion, and is blind
  to a test whose assertion is trivially satisfied by the path it exercises. A boundary test
  goes vacuous the moment the boundary it was named for moves, and stays green while it does.

  Only a deliberate change to the code under test settles it, and that is a different *kind*
  of enforcement from the build-time/runtime pair every catalog rule declares — hence a lane
  rather than a rule. **Coverage does not evidence this lane**: it reports which lines ran,
  not whether anything would have noticed them changing.

  RECOMMENDED, following `a11y`: a lane no toolchain realises yet is emitted `not-run` with
  no composing checks, never dropped and never counted as passed. Making it required would
  turn every existing `ok` false overnight and say nothing true about those releases. As with
  every vocabulary addition, an emitter must now report the lane — omitting one hides it —
  so a toolchain pinned to this version emits `test-adequacy: not-run` until it realises it.

- **`backend/modules_ship_tests` — the canonical module shape was five production files,
  and a module could satisfy every structural rule in this Standard while shipping no
  tests at all.** That is not a corner an application cuts by accident. A scaffolder that
  emits the canonical shape emits an *untested* module by default, so untested was the
  shape the platform handed out, and the gate agreed with it. `no_empty_tests` sharpens
  the point rather than covering it: the Standard had an opinion about whether a test that
  exists can fail, and none about whether one exists.

  The rule requires every wired module — the same "ships a manifest or a mounted router"
  signal `canonical_module_shape` uses — to have at least one test the project attributes
  to it. **Two layouts satisfy it, and the asymmetry is deliberate.** A per-module
  `tests/<module>/` package is the canonical form and what a scaffolder should emit,
  because a module accumulates test files and a directory holds them without anyone
  inventing a naming convention. A flat `tests/test_<module>_*.py` is *recognised* rather
  than prescribed: refusing it would fail applications whose modules are in fact tested,
  whose only way through would be an opt-out marker claiming they are not — and a rule
  satisfiable only by a false statement is worse than one that accepts the same true claim
  written two ways. The separator is required, so a module named as a prefix of another is
  not credited with its sibling's tests.

  Tests belong to the project's `tests/` tree rather than the module directory, because a
  test that drives the composed application has to live where the application fixtures
  are. A reference checker resolves that tree beside the scanned root, and accepts one
  inside it so a corpus case can express the rule at all — a case is copied *into* the
  root and cannot create a true sibling of it.

  Additive: an application that already tests its modules in either shape passes
  unchanged. One that does not gets a finding naming both shapes, and a governed opt-out
  if the answer is genuinely "not yet". The rule asks only that tests exist and are
  attributable; whether they are any good remains `no_empty_tests` and the application's
  own coverage gate. Six corpus cases contract the boundary, including the two that a
  looser check would get wrong: a `tests/<module>/` directory holding no test, and one
  module credited with another's file.

  The frontend surface has no test rule and does not gain one here. Its rules are lint
  rules, and a linter cannot assert that a file is *absent*; that needs a project-level
  check the surface does not yet have.

- **Three rules for a per-module role, which is a tier a person holds inside one module and
  nowhere else.** The Standard already required every module to declare a coarse access
  policy. A module may now additionally accept a *role of its own*, so an administrator can
  raise one person's tier inside it without raising it everywhere — and that opt-in brings
  three failure modes the existing rules do not reach.

  **`backend/grantable_modules_are_named`** — a module that accepts a role of its own says
  what to call it. The screen offering the choice renders one strip per such module, headed
  by the declared name, and that name is the only text about the module a reader ever sees
  there; headed by an identifier instead, the strip asks someone to hand out authority over
  something the interface has not named. Required, and the platform enforces the same
  pairing when the declaration is constructed — the build-time half adds a file and a line
  before the application is imported, which is the difference between a fixable message and
  a traceback out of composition.

  **`backend/platform_modules_refuse_module_roles`** — a module that can hand authority out
  never accepts a role of its own. This is the escalation guard, and the reason it exists is
  that the failure looks small: whoever holds an administrator tier *inside* the module that
  administers grants can grant themselves anything, everywhere, while the tier that allowed
  it reads as narrowly scoped. Such a module declares outright that it is never per-module
  assignable, and declares why, so the refusal is legible to whoever reads the access
  surface rather than an absence they have to notice. Deliberately syntactic: holding the
  service is the trigger, with no attempt to decide whether a call site only reads, because
  a read is the first half of a write and nothing static can tell a module that lists grants
  from one about to create one. Build-time only, and the rationale is recorded: the running
  system does refuse to *assign* a tier in a module declared platform-only, but nothing at
  runtime can know that a module administers authority in the first place — that is a
  judgement about what the source does.

  **`backend/module_role_writes_go_through_the_capability`** — the assignment table is
  reached through its service, never directly. The service is where the audit entry is
  emitted and where an assignment is refused when the declarations cannot support it: a
  module that administers authority, a module that never opted in, a tier the application's
  ladder does not declare. A row written around it is not a more permissive assignment; it
  is one that can never take effect, and whoever wrote it will believe the person is
  authorized until the moment they are not. A plain *read* is refused too, on the same
  footing as hand-rolled row ownership and for the same reason — a read is the first half of
  a per-module gate written by hand — and what a subject holds already has an answer that
  carries its provenance with it.

  All three are `static-bespoke`: they name platform types, so they are not portable to a
  second stack the way a shape rule is. Six corpus cases contract them, and the pair for the
  escalation guard puts the service and the declaration in *different files of the same
  module*, which is the shape a real one has — a check that looked only at the manifest
  would be blind to every application that keeps its service where it belongs.

## 0.31.0

### Added

- **`backend/errors_use_the_typed_envelope` and `backend/no_exception_text_in_responses`
  — the error path is the one place an application improvises a message for a client,
  and it was the one place nothing looked.** Two rules, added together because each
  covers a hole the other leaves open: one is about which exception is raised, the other
  about what is put inside it.

  `errors_use_the_typed_envelope` refuses the web framework's own HTTP error type in an
  application module. A platform that promises one error envelope has to be the only
  thing that builds it, and a module that names a status code and a message directly is
  a second, undocumented error contract for that one response. Each instance is
  defensible; the set of them is a shape no schema describes and no client can dispatch
  on. Two compliant cases pin the other side of the boundary, so the rule cannot be
  satisfied by over-flagging: naming the framework's error is not raising it (an adapter
  that catches one and re-raises it stays silent), and raising a non-HTTP exception of
  the language's own is not this rule's business.

  `no_exception_text_in_responses` refuses a caught exception's own text in the message
  the client receives. A driver names the table and the statement, a filesystem error
  names an absolute path and therefore the deployment layout, a connection error names
  an internal host. None of it is chosen, reviewed or versioned — it is a diagnostic
  string written for an operator reading a log, forwarded verbatim to whoever made the
  request. The rule that keeps declared fields out of a serialized response
  (`schemas_exclude_sensitive_fields`) cannot see this, because an error path builds its
  message on the spot rather than from a declared schema.

  **The compliant path is a split, not a prohibition, and the corpus says so.** The
  exception belongs in the log half of the envelope and the written message in the body
  half, so a case pins the log-context spelling as compliant: a detector that refused
  every mention of the caught exception would take the diagnosis away from the operator
  to protect the client, which is not the trade the rule is making. A second compliant
  case pins interpolation of a value the *caller* submitted, which is ordinary message
  writing and would be refused by any detector that matched f-strings inside a handler.

  Both are `static-portable` and `not-applicable` at runtime for the same reason, stated
  per rule: by the time a request is being served, the distinction each rule turns on
  — which type the author raised, and where a string came from — has been erased.
  Two detector residuals are recorded rather than claimed.

  This raises the bar: an application that passed 0.30.x can fail 0.31.0. No rule was
  changed or removed.

- **`backend/no_manual_actor_stamping` narrows to writes and gates; reading a stamp is no
  longer refused.** The rule's own prose said "only attribute access (set / compare) is
  policed", which is a sentence that contradicts itself — attribute access is the broad
  thing and set-or-compare is the narrow one — and the detector did the broad thing. So
  `if row.created_by_id is None` was refused by a rule whose stated justification is
  forgery, and a careful reader concluded from that they could not read provenance at all.

  The scope is now stated instead of implied, and it follows the harm. **Assigning** or
  deleting a stamp forges the trail. **Comparing** it against a principal is object-level
  authorization written inline, which belongs to the ownership seam. **Reading** it does
  neither, and the ordinary uses — a read DTO, a rendered "created by", a log line, a
  presence test — are exactly what a provenance trail is kept for. A comparison against a
  literal is a presence test and is not a decision; a comparison against anything else is.

  Three corpus cases contract the new boundary in both directions: a violation for the
  inline gate, and two compliant cases for the plain read and the presence test. The two
  existing violations were already assignments, so nothing that failed for the right
  reason starts passing.

  **The two sibling rules keep the broad reading, and that asymmetry is the decision.**
  For the managed scope and ownership columns a read is the first half of a hand-rolled
  scope filter or a hand-rolled per-row gate, and no static check can tell it from a
  display read. An actor stamp has no corresponding harm on the read side. Both sibling
  entries now say so in one sentence, so the breadth is recorded rather than inferred from
  a detector. Two residuals are recorded for the narrowed rule.

  This is a contract change in the permissive direction: an application that failed 0.30.x
  on a stamp read passes 0.31.0.

## 0.30.0

### Changed

- **`backend/no_manual_ownership_checks` requires reach, not co-location.** Two of the
  three residuals recorded for this rule in 0.29.1 stop being permitted limits and become
  required behaviour, each contracted by a corpus case. The reference implementation closed
  them in terp-framework 0.14.0; this raises the bar for every implementation, so a checker
  certified against 0.29.x can pass an app that 0.30.0 refuses.

  A **jobs declaration bound to a name** (`ModuleSpec(jobs=MODULE_JOBS)`) must now be seen
  as declaring background work. `spec.jobs` is a sequence by the time the composition-time
  twin reads it, so a detector that matches only a list-or-tuple LITERAL passes an app that
  then cannot start — the cheap check green and the expensive one refusing, which is the
  worst of the two orderings.

  **Reach follows a declared edge.** Modules are independent by default, so splitting a job
  away from an unowned service severs the reach, and `requires` restores it in one line. A
  detector keyed on the module a service is *declared in* never sees that, which made the
  advice both refusals give — put them in different modules — also the way through the
  gate.

  Two compliant cases pin the other side of the boundary, so the raised bar cannot be met
  by over-flagging: the same two modules with **no** declared edge must stay silent, and
  `OwnedMixin` reached through an intermediate base is ownership, so a detector matching a
  direct base name must not fire on an owned model.

  The rule's third residual — a `ModuleSpec` that omits `services=` — is untouched and
  stays recorded. No rule was added or removed.

## 0.29.1

### Changed

- **Two rules record their detector residuals** (`corpus/RESIDUALS.json`), which is data
  rather than a contract change: no rule requires more or less than it did.
  `backend/no_manual_lease_columns` matches a fixed set of lease column spellings on a
  table model, not the custody shape, so a holder/heartbeat pair under other names passes
  clean. `backend/no_manual_ownership_checks` carries three: its build-time background-work
  clause matches a `jobs=` list or tuple LITERAL (a declaration bound to a name is not
  seen), it matches `OwnedMixin` as a direct base name within the same module directory
  (an indirectly inherited or externally declared trait is not seen), and its
  composition-time twin iterates a ModuleSpec's declared services (a spec that omits
  `services=` is not reached).

  Both were recorded because a careful reader concluded from each that the rule refused a
  design it does not actually look at. That is what the ratchet is for: a known limit of
  precise detection belongs in data, so a second implementation neither over-fits nor
  over-claims, and so the limit is not rediscovered as folklore.

## 0.29.0

### Added

- **`backend/operations_reference_catalog`** — a route's declared operation (what it
  does for the person calling it, ADR 0102 in the reference framework) is a typed
  catalog constant, never a bare string or a value built inline at the call site.
  Mirrors the event bus's own no-drift rule (`backend/events_reference_catalog`):
  the guarantee is that an operation's stated id and wording can never drift from
  what the catalog documents.
- **`backend/routes_declare_operation`** — every route declares the operation it
  performs, once an app's operations catalog opts into strict coverage. The
  coverage choice is the app's own — an app that has not opted in is unaffected —
  but a route mounted under strict coverage with no declared operation fails the
  gate. Both rules share one runtime enforcement seam: the same boot check resolves
  every declared operation against the catalog by value (the no-drift half,
  unconditional) and, only under strict coverage, refuses a route that declares
  none (the coverage half).

88 rules: 73 backend, 15 frontend.

## 0.28.0

### Added

- **`frontend/no-untranslated-ui`** — static user-facing copy anywhere in app-authored
  frontend source must use `UiText` descriptors or `Trans`; bare JSX copy, rendered
  expression branches, accessibility text, literal UI labels and standard toast feedback
  are rejected.
- **`frontend/locale-catalogs-complete`** — every authored message must be translated in
  every declared target locale. Missing/malformed catalogs, empty or silently copied
  translations fail the gate, and the runtime resolver refuses incomplete target-locale
  entries as a second line of defence.

86 rules: 71 backend, 15 frontend.

## 0.27.0

### Added

- **`backend/declared_read_controls_are_forwarded`** — a declared filter or sort must be
  reachable from an endpoint that forwards it. The catalogue already refused a forwarded
  name that matches no declaration; this is the other direction, and it is the one that
  fails quietly. A declaration no endpoint forwards is inert: the capability is described in
  the source, absent from the API, and silent about the difference. It presents as an
  implemented feature — a client generated from the contract offers no way to sort, a screen
  built against it ships with every column's sorting disabled, and nothing in the read layer
  is wrong.

  **Judged by PRESENCE, per module and per control kind, never by name**, and that is the
  design rather than a shortcut. A per-name comparison cannot be sound here: the counterpart
  rule reads literal mapping keys and says so, because a filters mapping built elsewhere
  hides its names — and in this direction that blind spot flips from a missed detection to a
  FALSE one, rejecting a filter that is forwarded through a computed mapping. The keyword is
  visible in the source even when its value is not, so requiring a module that declares a
  filter to forward *a* filters mapping is decidable where requiring a specific name is not.
  The module is the unit because pairing one declaration to one endpoint is not statically
  knowable either.

  This is a **build-time-only** rule, and the runtime entry records why rather than
  deferring: the defect is the absence of a call. A request carrying that filter never
  arrives, because the endpoint exposes no parameter for it, so no code path runs and no
  fail-closed control can fire. Its counterpart is enforced at runtime precisely because
  there a request does reach the read layer.

- **`backend/frozen_values_hold_no_mutable_collection`** — a frozen value object must not
  hold a list, dict or set. Freezing binds the attributes, not what they point at, so a
  frozen object holding a mutable collection is immutable exactly one level deep — the level
  nobody checks. Callers rely on the declaration: they share the value between requests,
  cache it, use it as a registry key and skip defensive copies because the type says none
  are needed. `plan.columns.append(...)` succeeds on a frozen dataclass, and the mutation
  arrives somewhere else entirely as state that changed with no assignment near it.

  Recognised by declaration rather than convention — a dataclass frozen at the decorator, a
  NamedTuple, a model configured immutable — and the message names the immutable counterpart
  (a tuple, a Mapping, a frozenset) rather than only refusing. A NamedTuple is the sharper
  case in practice: it is the shape people reach for *because* it is safe to share, so the
  false guarantee travels further.

  Also build-time-only by nature. A runtime control would have to intercept mutation of an
  object the frozen value merely references — the list belongs to whoever else holds it, its
  mutating methods are not the frozen object's to override, and deep-freezing on
  construction would change the value's semantics rather than check them.

84 rules: 71 backend, 13 frontend.

## 0.26.1

No change to the standard's content. 0.26.0 announced
`layout-declaration.schema.json` and shipped it in neither artifact: the file was
added to the repository and to no packaging manifest, so the wheel's
`force-include` table and `package.json`'s `files` list both omitted it. The
consequence is the one that matters for a standard consumed as a distribution
(ADR 0086) — the schema described as normative and stack-neutral was unreadable
by every consumer, and the reference implementation's parity test for it skipped
rather than failed, because a schema that is absent and a schema that is
satisfied are the same silence. **Pin `0.26.1`, not `0.26.0`** — the catalog
content of the two is identical.

Also adds the gate that would have caught it:
`test_every_shipped_artifact_is_in_both_packaging_manifests` holds every
root-level data artifact to both manifests in both directions, so a schema added
without a manifest entry now fails here rather than in a consumer's skip.

## 0.26.0

### Added

- **`layout-declaration.schema.json`** — the normative, stack-neutral schema for the
  document an app checks in to declare its layout. It promotes into the standard what
  was previously only a convention in one stack's template, and it exists because that
  convention was carrying a defect: the document declared which page contract the app
  opted into, the running app was told the same thing a second time in its own code,
  and the template instructed the reader to "keep the two in sync". An unenforced
  invariant with a human assigned to it. Delete either side and the app keeps a
  build-time rule with no runtime check, or a runtime check no checker agrees with,
  and nothing anywhere says which.

  So the schema states the document as the single source, and widens it past the
  contract to the shell's own shape — `contentWidth`, `density`, `navPlacement`. Those
  three were reachable only by editing code, which put them out of reach of anything
  that edits files. Declaring them here is what lets a tool read and rewrite how an
  app's shell is shaped without writing that app's TypeScript.

  The portable/per-stack split follows `restricted-surface.json`'s precedent exactly.
  `contract` is a plain string: which contracts exist, and which components each of
  their page slots admits, is per-stack configuration and stays in the catalog entry's
  non-normative `reference` field. The shell's vocabulary is fixed here, because a
  density or a navigation placement means the same thing on any stack.

  **`defaultTheme` joins them, and is the clearest case of the same reason.** Which
  palette an app opens on is among the most visible choices its operator makes, and it too
  was reachable only by editing the app's own code. It sits at the top level rather than
  under `shell` because a palette paints the frame and the page alike, while `shell` is
  where the frame's *geometry* is declared — and because the two halves of the split fall
  differently: shell vocabulary is fixed normatively, palette names are a stack's own to
  publish. So it follows `contract`'s half rather than the shell's — a plain string, with
  the values recorded non-normatively in the catalog entry's `reference` field. The one
  reserved portable name is `system`: the app opens on whatever light or dark preference
  the viewer's own platform reports. A consumer must refuse a name its stack does not ship
  rather than fall back to one it does, because falling back is precisely how a declaration
  ends up doing nothing while looking like it works.

  **`shell.navGroups` joins it too, and it is the first nested shape in the document.** A
  navigation group spans modules, so no module can own one — which left the app's own code
  as the only place a group could be declared, and therefore left the order of an app's
  navigation out of reach of anything that edits files. This one goes UNDER `shell`, unlike
  the palette, and the split is the same test applied honestly: what a group's entries are
  called and what their fields mean is fixed here for every stack, so it belongs with the
  keys whose vocabulary this schema fixes. Only the values are the app's.

  An entry is `id`, `label` and an optional integer `order`. Three of those carry a decision.
  `id` is non-empty, because a consumer may reasonably treat the empty string as a usable key
  at render time — where being total matters more than being strict — while declaring one is
  an authoring error with no legitimate transient form. `label` is REQUIRED and the empty
  string is its declared way to say "render no label at all", so a positioning-only group is
  something the document states rather than a key someone forgot. And `order` is an integer
  with absent meaning zero over a stable sort, so an app that only wants a sequence writes the
  groups in that sequence and sets it on none of them.

  Six mutations, all red: a group entry that accepts an unknown field, `label` no longer
  required, an empty id made legal, a sort key that is not an ordinal, an empty label refused
  (which would remove the only way to declare a positioning-only group), and `navGroups`
  stopped being a list.

  **`shell.brand` is the third thing an app could only say in code.** A mark is among the
  most visible things about an app, and declaring one meant editing that app's source — so
  a tool that puts a logo in front of an operator had nowhere to put the answer. It is two
  optional paths, `logo` and `logoDark`, and the second is declared rather than derived
  because a mark with fixed colours cannot survive a dark background and no consumer can
  tell whether this one can. An app with one mark declares one; requiring the counterpart
  would force every app to claim a second asset it may not have.

  A consumer holding both must choose by the appearance of the palette actually in force,
  not by the viewer's platform preference. The distinction is not pedantry now that an app
  can pin a palette: an app that opens on a dark palette on a light platform would otherwise
  be handed the light mark on a dark background.

  The well-formedness gate stopped being about one key while this landed. It held the
  navigation group's entry to refusing unknown fields, describing every field and declaring
  a type for each, and it did that by naming `navGroups` — so `brand` arrived unchecked. It
  now runs over every shell key that is a shape rather than a choice, which is how the third
  one will be checked without anyone remembering to. Six mutations, all red.

  Three properties of the schema are load-bearing rather than stylistic.
  `additionalProperties: false` at both levels, so a consumer refuses a key it does not
  recognise instead of ignoring it — a declaration that does nothing must not look like
  one that works. Every key is optional, and an absent key is not a default: it is the
  app declining to declare, and a consumer leaves whatever was already in force alone.
  And the schema stays inside the minimal validator subset this spec ships, because the
  smallest consumer available is that validator, and a schema reaching for a keyword it
  cannot honour is unusable by exactly the audience it was written for.

### Changed

- **`frontend/layout-contract`** now states that the declaration is the single source
  for both halves of the rule, and cites the schema. The rule itself is unchanged — an
  opted-in app's archetype body slots still admit only the contract's components. What
  changed is that where the opt-in is declared is now normative, and that a key declared
  both in the document and in the app's own code is refused rather than resolved by an
  invisible precedence.

## 0.25.0

### Added

- **`backend/no_manual_lease_columns`** — an application table may no longer
  declare its own lease bookkeeping: a holder column paired with an expiry, a
  heartbeat stamp, or an equivalent claim deadline. The pattern shows up wherever
  a table is used as a queue, and it is refused because the hand-rolled version
  reliably omits the half that makes a lease safe.

  Expiry is the easy half. It establishes that a holder *may* have died, and a
  reader can act on that. What it cannot do is stop a holder that merely
  **paused** — a stalled process, a long GC, a suspended container — from waking
  after its own deadline, finding its name still written on the row, and
  completing work a successor has already taken over. Two writers then believe
  they own one unit of work, which is precisely the condition the columns were
  added to prevent. Preventing it needs a *fence*: a monotonic grant token that
  every subsequent write is matched against, so a superseded holder is refused
  rather than trusted. Nothing about a holder-plus-deadline pair provides one, and
  the omission is invisible until the day it matters.

  The rule therefore names four properties a conformant platform must supply
  rather than leave to each table: the grant is **fenced**; it is taken
  **atomically** with the state change it guards (a claim that commits while the
  row change rolls back strands the resource just as badly as the reverse); it is
  renewable by a **heartbeat that fails closed**, so a holder that has lost its
  grant is told to stop instead of receiving a flag it can forget to check; and it
  is **recoverable** — an expired grant triggers the owning domain's declared
  recovery, so work a crashed holder abandoned returns to a retryable state
  instead of needing a hand-written `UPDATE` from someone with database access.
  That last property is the one no table-local pattern can express, because only
  the domain knows whether the right answer is "queue it again", "close it failed"
  or "leave it for a human".

  The related need reads from the other side: "at most one active run per
  pipeline" is the same primitive expressed as a mutex, on a resource that is not
  a row at all — which is why the rule's reference implementation keys custody on
  an opaque `(kind, key)` pair rather than on a table.

  Platform-owned delivery infrastructure is a reviewed exception, not an
  application pattern: a durable outbox claims *batches* of its own rows for
  throughput and needs no domain recovery, since a lapsed claim is simply
  reclaimed and re-delivered. `layer` is `static-portable` (the violating shape is
  a column declaration any checker can see) and `runtime.applicability` is
  `not-applicable`, with the rationale recording why: column presence is
  observable at runtime but not *attributable*, because one shared model registry
  holds both the application's tables and the platform's own delivery table, which
  legitimately declares exactly these columns.

## 0.24.0

### Changed

- **`backend/schemas_avoid_positional_tuples` is scoped to the positional shape
  only: a variadic `tuple[X, ...]` is now compliant.** The 0.23.0 intent named
  `tuple[str, ...]` among the violating spellings, but the rule's own rationale
  is the *positional* array shape (`prefixItems`, or the list form of `items`)
  that client generators disagree on — and a variadic tuple never produces it:
  `tuple[X, ...]` serialises byte-identically to `list[X]`. Refusing it forced
  apps into source rewrites with provably zero wire effect while the violation
  message asserted something false, and it penalised the natural annotation for
  a frozen value object (an immutable, hashable homogeneous sequence). The
  fixed-length form stays refused wherever it sits, including nested inside a
  variadic one (`tuple[tuple[str, int], ...]`, corpus `violation-03`); the
  variadic form is pinned compliant by corpus `compliant-02`.

  The runtime rationale now also records what the reference implementation
  learned enforcing it: the check validates the generated OpenAPI document
  itself rather than the annotations that produced it (a discriminated-union
  member can hide a positional shape from any annotation walk, but not from the
  document), and it reports every offending location in one pass instead of
  raising on the first.

## 0.23.0

### Added

- **`backend/schemas_avoid_positional_tuples`** — a schema field may no longer cross
  the wire as a positional tuple. A fixed-length tuple annotation serialises into the
  contract as an array whose element types are positional (`prefixItems`, or the list
  form of `items`), and client generators do not agree on that shape: one emits the
  positional form, another the widened element array. The two descriptions of the same
  field then come out structurally unrelated, and an app that exposes a tuple anywhere
  in its API cannot type its own calls against it. What makes this worth a rule rather
  than a note is the failure mode, not the frequency: the error lands at the *call
  site* as an opaque generic-instantiation mismatch, nowhere near the field that caused
  it, and the two types it names are printed identically unless error truncation is
  disabled. The fix is one line per field once you know; finding it is an afternoon.
  A tuple is a weak contract regardless — the positions carry meaning that no name
  records — so the compliant shapes are a nested model with named fields, or a
  homogeneous sequence.

  Enforced in both layers, and deliberately so: the build-time half reads the
  annotation, while the runtime half walks the generated OpenAPI document and so also
  catches a tuple that reaches the contract through a type alias, a generic parameter,
  or a custom `__get_pydantic_core_schema__` — the vectors a source scan cannot see.

  A checker certified against 0.22.x remains correct for every rule it already
  implements; this is additive, and a checker that does not implement it simply
  reports one fewer rule.

## 0.22.0

### Added

- **`backend/declared_read_only_routes_do_not_write`** — a route may now declare
  that it computes and never persists, and be held to it. Write authority is
  derived from the HTTP method, which is right for almost every route and blind to
  one: the handler that uses an unsafe method because its *input* is a body, not
  because it writes — validating a candidate document, previewing an import,
  costing a plan. Undeclared, such a route is pure only by the absence of a write,
  a guarantee made of missing code that holds until an edit adds a line. The rule
  is enforced in both layers (build-time against the declaration, runtime at the
  write chokepoint) and does **not** change authorization: a declared route is
  still authorized at the write tier, because declaring purity narrows what the
  handler may do, never what the caller must hold.

  A checker certified against 0.21.x remains correct for every rule it already
  implements; this is additive, and a checker that does not implement it simply
  reports one fewer rule.

## 0.21.1

No change to the standard. 0.21.0 reached npm but never reached PyPI: the
release job built the wheel with an unpinned build backend that had moved on to
`Metadata-Version: 2.5`, which the digest-pinned publisher's twine refused as
invalid. Two pins that were each defensible on their own drifted apart, and the
result was a version consumers could only half-install. **Pin `0.21.1`, not
`0.21.0`** — the catalog content of the two is identical.

## 0.21.0

One backend rule is added; nothing else changes.

- **`backend/forwarded_filters_are_declared`** — new. Every filter name a
  read endpoint forwards must be a declared filter. An endpoint forwards its
  optional query parameters unchanged, so a name that matches no declaration
  carries no value on any request that omits that parameter: the narrowing
  appears applied while the read stays unnarrowed, and no test that omits the
  parameter can observe the difference. Classified `required` — the read layer
  resolves each name against the declarations while serving the request and
  rejects an undeclared one before the read is built, so the invariant is
  observable and enforced fail-closed. Names that are not statically knowable
  (a filter mapping built elsewhere, a computed name) are not judged.

## 0.20.0

One backend rule is added; nothing else changes.

- **`backend/emitted_events_are_declared`** — new. A module emits only the
  events its manifest declares. The emits list is the module's published
  contract — what the control plane validates, what an operator reads to know
  what a module produces, what another team subscribes against — and an
  undeclared emit makes that contract quietly untrue: the event really does go
  out, so nothing fails, while the document everyone reasons from says it
  cannot happen. This is the same defect class as 0.19.0's owning-package
  rule, seen from the other side: there a declaration had no reality behind
  it, here a reality has no declaration in front of it.

  Build-time only, by recorded decision. An emit call carries no module
  identity, so the running system cannot attribute an emit to the manifest
  that should have declared it; the association exists only in the source
  layout. Passing a module handle to the emit call to make it checkable at
  runtime would put the answer in the caller's hands, which is exactly what
  the rule is verifying.

## 0.19.0

Modules gain a declared way to depend on each other, and a table gains one
owning package. Three backend rules are added and one is restated; nothing
else changes.

Until now the standard said only that a module never imports a sibling. That
is the right default, but it left a real dependency with nowhere to go: the
observed consequence is that apps hand-roll dependency inversion — a protocol,
a module-global registry and a composition-root adapter — which is the same
coupling, unchecked, spread across three files and carrying mutable global
state. The standard now names the sanctioned form instead.

- **`backend/no_cross_module_imports`** — restated. A sibling import is
  refused unless the depending module **declares** the edge in its own
  manifest. What is forbidden is undeclared coupling, not coupling.
- **`backend/cross_module_imports_use_public_surface`** — new. A declared
  edge grants the dependency's `models` / `schemas` / `service` / `events`
  only. Never its router (that couples the two through HTTP shapes and lets
  an in-process call walk past the policy guarding those routes), never an
  underscore-prefixed internal, and never the bare package.
- **`backend/module_dependency_graph_is_acyclic`** — new, and the one rule of
  the three with a runtime half: the composition root sees every manifest, so
  it refuses to boot on a cycle. A cycle means two "independent" modules have
  become one.

Separately, a table now has exactly one owning package. Per-package migration
histories are independent, so splitting a table's model from the history that
creates it emits no schema change at all: the losing package no longer owns
the table and cannot propose dropping it, and the gaining package sees a
database where it already exists and cannot propose creating it. Every
existing database keeps upgrading and the build stays green. The next
ordinary change to that model is then authored into the gaining package's
history, which - ordered only by foreign keys - a fresh install may run
before the history that creates the table. Only fresh installs break, months
later, blamed on an unrelated change.

- **`backend/table_ownership_is_not_split`** - new. The package whose models
  declare a table must be the package whose history creates it. Move a table
  between packages by expand/contract, never by moving the declaration alone.

## 0.18.0

One existing backend rule is strengthened. Everything else is byte-identical
to 0.17.0.

- **`backend/migration_history_is_intact`** — a non-empty history must now have
  exactly one first revision, and every revision must be reachable from it.
  The 0.17.0 wording required every parent to exist and allowed at most one
  first revision; a closed cycle can satisfy both conditions while still
  providing no valid baseline, and a disconnected cycle can hide next to one.
  The corpus now carries the zero-root cycle explicitly.

Migration for a checker: reject a history with no first revision and reject
revisions not reachable from its sole first revision.

## 0.17.0

One new backend rule. Everything else is byte-identical to 0.16.0, so a checker
certified against 0.16.0 stays certified on the invariants it already covers.

- **`backend/migration_history_is_intact`** — each migration history must be one
  unbroken chain from a single first revision. A revision whose declared parent
  names no revision in the same history, or a second revision declaring no
  parent at all, means an existing chain was edited rather than extended: every
  database that applied the removed revision becomes unupgradable, while the
  build stays green, because a database rebuilt from the rewritten history is
  perfectly consistent with the models. Classified `not-applicable` for the
  runtime half — chain integrity is a property of the authored files. The
  complementary live-database invariant (an applied revision the code no longer
  defines) is a different check on a different input and is not claimed here.

Migration for a checker: implement the new rule, or report it unimplemented.

## 0.16.0

Reference metadata only — every rule's title, intent and normative prose is
byte-identical to 0.15.0, so a checker certified against 0.15.0 stays certified
on the invariants. What changes is the name each rule's enforcing tool is
recorded under.

- **The catalog's `enforcement[].tool` ids move to the published scope.** The
  17 entries naming `@terp/eslint-boundaries`, `@terp/conformance` and
  `@terp/react-core` now name `@terpjs/*` — the scope the reference
  implementation's packages actually publish under (0.15.0 moved the spec's own
  npm package there). The same rename lands in the non-normative `reference`
  fields, the frontend corpus fixtures' import specifiers, and the generated
  rule pages.

Migration for a checker that attributes findings by tool id: read the new ids.
A checker that only matches catalog rule ids needs no change.

## 0.15.0

A distribution change only — the catalog, corpus, schemas and refused surface
are byte-identical to 0.14.0, so a checker certified against 0.14.0 stays
certified. What changes is how the standard is obtained.

- **The standard is published** (ADR 0086). `terp-spec` goes to PyPI and the npm
  package to the registry, both from the tag workflow via Trusted Publishing
  (OIDC), gated on certification against the reference implementation and bound
  to the verified commit. Consumers pin a **version** instead of a git tag; the
  tag pin keeps working for anyone who prefers it.
- **The npm package is renamed `@terp/spec` → `@terpjs/spec`.** The `@terp`
  scope is not ours; the reference implementation's packages already publish
  under `@terpjs/*` and the spec joins them. Only the manifest name changes —
  the data, the layout and the resolution idiom are untouched
  (`require.resolve("@terpjs/spec/package.json")`).

Migration for a JavaScript consumer: replace the `@terp/spec` dependency with
`@terpjs/spec` at this version and update the resolve specifier. Python
consumers replace the git pin with `terp-spec>=0.15`; the import path
(`terp_spec.spec_dir()`) is unchanged.

## 0.14.0

One additive backend rule closing the storage half of an invariant the standard
already covered in memory — no existing contract changes, so a checker certified
against 0.13.0 stays valid and simply gains coverage.

- `backend/datetime_columns_are_timezone_aware` — a stored timestamp column must
  keep its timezone. `backend/no_naive_datetime` keeps the zone on the value
  while it is in memory, but a column declared without an explicit timezone maps
  to a naive database type and discards that zone on the way in, leaving the
  stored moment ambiguous and any ordering or comparison across zones silently
  wrong. Columns a table inherits from a mixin count as the table's own.

This is the standard's first `deferred` runtime classification (ADR 0084). The
in-memory rule is honestly `not-applicable` — the zone is already gone by the
time a value reaches any runtime seam. This one is not: the mapped column type
is inspectable on the ORM metadata a framework collects at boot, so a
fail-closed boot check would add independent fidelity, and the entry's
`runtime.tracking` names the seam that would close it.

## 0.13.0

The portable backend surface grows with a batch of additive, source-observable
rules — no existing contract changes, so a checker certified against 0.12.0
stays valid and simply gains coverage.

Optimistic concurrency and time:

- `backend/no_naive_datetime` — timestamps must be timezone-aware; a naive
  `datetime` is refused.
- `backend/update_schemas_inherit_base_update_schema` — an update request
  contract must carry the optimistic-concurrency token.
- `backend/no_manual_version_assignment` — that token is never assigned by
  hand; the persistence layer owns it.

Source hygiene:

- `backend/no_eval_or_exec` — a string is never executed as code.
- `backend/no_star_imports` — names are imported explicitly, never by wildcard.
- `backend/no_blocking_sleep` — the thread is never blocked by a synchronous
  sleep.
- `backend/no_print` — diagnostics go through the logger, never a bare print.
- `backend/no_todo_fixme` — no placeholder comments stand in for deferred work.
- `backend/no_mutable_default_args` — no mutable value is used as a default
  argument.
- `backend/no_empty_tests` — every test asserts a real outcome.

Size, query and migration correctness:

- `backend/no_oversized_python_files` — no source file grows past the
  line-count cap.
- `backend/path_id_params_are_uuid` — a route path parameter naming a resource
  id is typed as a UUID.
- `backend/offset_queries_declare_ordering` — an offset-paginated query must
  declare an explicit ordering.
- `backend/alembic_downgrades_not_empty` — a migration's downgrade reverses the
  change rather than being an empty stub.

## 0.12.0

Row ownership now remains structural across background workflows. A worker
identity is not blanket authority over every user's rows, and application code
cannot remove ownership merely to make unattended cross-owner maintenance pass.

- `backend/no_manual_ownership_checks` now also covers a job-bearing module
  whose declared service model omits the ownership trait.
- The reference runtime rejects the same declared module shape at composition,
  while the existing write chokepoint continues to enforce owned rows.
- New `violation-03` freezes the unsafe nightly-maintenance trade as a portable
  corpus case.

## 0.11.0

The generated-client-only reference now has a sanctioned realtime path: raw
`WebSocket` / `EventSource` remain refused in app modules, while the reference
realisation points at `useRealtimeChannel()` for typed subscriptions. The hook
mints a short-lived, one-use connection ticket through the generated,
authenticated client before opening the native transport inside react-core —
the bearer token never enters a URL and app code stays on one governed egress
surface.

- `frontend/generated-client-only.reference` now distinguishes request/response
  (`useTerpClient()` + `unwrap`) from typed SSE/WebSocket subscriptions
  (`useRealtimeChannel()`). Normative title/intent are unchanged and remain
  stack-neutral; raw transports are still in the refused surface.
- New `frontend/generated-client-only/compliant-04` exercises the sanctioned
  hook with a runtime type guard. It raises the corpus certification bar: a
  conforming checker must keep the replacement clean while continuing to flag
  the existing raw transport cases.

## 0.10.0

The **assurance profile**: release readiness as a checkable artifact.

- New `assurance-profile.schema.json` — the machine-readable release-assurance
  claim a toolchain emits from its release verification profile, composing the
  Terp-specific evidence (the standard's own enforcement surfaces) with the
  generic lanes a release also stands on. The lane vocabulary and each lane's
  requirement level are normative and fixed by the spec (README, "Assurance
  profile"): `terp-standard`, `appsec-baseline` and `dependency-audit` are
  **required** — the claim (`ok`) is true only when all three passed — while
  `a11y` and `blackbox-conformance` are **recommended**. Requirement levels
  are deliberately not a document field (an emitter cannot demote a required
  lane); every lane appears exactly once, an unrealised lane is reported
  `not-run` (never dropped, never passed), and each realised lane names the
  verification-check ids composing its verdict so the claim traces into the
  toolchain's own verification envelope.
- The schema ships in both distributions (`terp-spec` / `@terp/spec`), and the
  spec suite pins the schema's lane enum to the README's normative table so
  the two statements of the vocabulary cannot drift.

## 0.9.0

Corpus depth for the authz, migration, egress and sensitive-field rule
families: adversarial cases for the evasion shapes the rules must see
through, and exact `expected-findings.json` manifests — the per-case contract
hardens from "flags something" to "flags the right line" wherever a manifest
now exists. No catalog entry changes; the corpus IS the interoperability
contract, so the certification bar rises (minor bump).

- **New violation cases** (each with an exact manifest):
  `backend/no_adhoc_permission_literals` violation-03 (`read=` /
  `write_role=` literals — the other authority keywords);
  `backend/safe_methods_are_read_only` violation-02 (imperative
  `add_api_route(..., methods=["GET"])` calling a mutating service method)
  and violation-03 (mixed-method `api_route(["GET", "POST"])` calling a
  `_remove` helper); `backend/mutations_require_write_role` violation-03
  (explicit static rank inversion, `read=ADMIN`/`write=EDITOR`, behind a
  PATCH route); `backend/public_modules_are_read_only` violation-02
  (`Policy.public` with an imperative DELETE registration);
  `backend/no_destructive_migrations` violation-04 (`drop_column` +
  `alter_column(type_=...)`) and violation-05 (`DELETE FROM` / `TRUNCATE
  TABLE` through `op.execute` literals); `backend/tables_have_migrations`
  violation-02 (two table models, one module — one deduplicated finding at
  the first table's line); `backend/no_unique_columns_on_soft_delete_models`
  violation-02 (transitively soft-delete-capable model with a
  `UniqueConstraint`) and violation-03 (partial unique `Index` missing one of
  the two verified dialect predicates); `backend/no_raw_outbound_http`
  violation-06 (`requests` and an `aiohttp` submodule);
  `backend/schemas_exclude_sensitive_fields` violation-02 (a DTO exposed via
  `response_model` without a schema base class) and violation-03
  (`client_secret` / `private_key` / `refresh_token` in one read schema);
  `backend/no_hardcoded_credentials` violation-05 (destructured parallel
  literals — `user, password = "svc", "hunter2"` — plus a `ghp_` token
  literal); `backend/input_schemas_exclude_managed_columns` violation-02 (an
  off-convention request-body DTO declaring `owner_id`/`tenant_id`);
  `frontend/generated-client-only` violation-04 (bare `XMLHttpRequest` /
  `EventSource` global references without a call or `new`).
- **New compliant (near-miss) cases**:
  `backend/no_adhoc_permission_literals` compliant-02 (`require_permission`
  with a typed constant); `backend/safe_methods_are_read_only` compliant-02
  (`merged.update(...)` on a plain dict inside a GET route — not a service
  mutation); `backend/no_destructive_migrations` compliant-02 (destructive
  DDL in `downgrade` only, an `UPDATE …` DML literal, `DROP INDEX`, and an
  `alter_column` without `type_`); `backend/tables_have_migrations`
  compliant-02 (a table model under `capabilities/` — outside the rule's
  module scope); `backend/schemas_exclude_sensitive_fields` compliant-02
  (`passwordless`/`tokens_issued`/`secretive_mode` near-miss names and a
  credential column on a `table=True` model).
- **Backfilled `expected-findings.json` manifests** for the existing
  violation cases of those same families (`no_adhoc_permission_literals`,
  `safe_methods_are_read_only`, `mutations_require_write_role`,
  `public_modules_are_read_only`, `no_destructive_migrations`,
  `tables_have_migrations`, `no_unique_columns_on_soft_delete_models`,
  `no_raw_outbound_http`, `schemas_exclude_sensitive_fields`,
  `no_hardcoded_credentials`, `input_schemas_exclude_managed_columns`) —
  every manifest generated from and verified against the reference checker,
  bringing the corpus from 6 to 32 exact-findings manifests.

## 0.8.0

The two-layer discipline closes its last declared gaps: **zero rules remain
`deferred`** — every rule is now either `required` with a shipped fail-closed
runtime control or `not-applicable` by recorded decision.

- **Runtime applicability**: `backend/no_adhoc_middleware`,
  `backend/no_dependency_overrides` and `backend/tables_have_migrations` flip
  `deferred` → `required`, each declaring its reference control as a `runtime`
  enforcement entry — the composition freeze now refuses post-composition
  middleware registration (both spellings) and rebinding of the composed
  dependency-override map (outside the local environment: overrides remain the
  sanctioned test-only seam, recorded in the rationale), and the migration
  boot guard refuses a declared package whose table models ship no migration
  history at all (the standalone missing-history case the rule exists for).
  A Level 3 stack now reproduces 27 runtime controls (was 24).
- **Corpus**: a new `frontend/escape-hatch` violation case pins that a marker
  spelled with a retired tool-internal rule id waives nothing — the violation
  underneath still fires and the stale marker is itself reported (previously
  proven only in the reference adapter's own suite).

## 0.7.0

Additive: the application check report joins the interoperability contract.

- **Check-report format**: new `app-check-report.schema.json` — the complete,
  self-describing result of one checker invocation over one application tree:
  a format marker (`terp_check_report: 1`), the spec version the rule ids
  resolve against, the checker's identity (the same identity the scorecard
  carries), the run verdict (`ok`, plus an explicit `error` for runs that
  failed to complete), the evaluated-rule inventory, the opt-in rules
  published as `not_applicable`, findings in exactly the finding format's
  shape (`fix_hint` / `fingerprint` included; the spec suite holds the
  embedded item shape identical to `findings.schema.json`), and
  `unattributed` messages surfaced rather than dropped. A consumer joins
  per-rule verdicts to the catalog exclusively through the report's own
  inventory — fail closed: a rule the run did not publish as evaluated can
  never render as passing.

## 0.6.0

One changed contract (the escape-hatch marker naming), otherwise additive
growth:

- **Escape-hatch contract**: a marker names the **catalog rule name** (the
  `<rule>` half of the id — never a tool-internal rule id, mirroring findings
  attribution), so a marker can never waive a sibling rule that shares a
  checker-internal id; the `opt_out` spelling is derived from the rule id and
  held by the spec suite. The escape-hatch **governance rules themselves**
  (`backend/escape_hatch_budget`, `backend/ungoverned_escape_hatch`,
  `frontend/escape-hatch`) now declare **no `opt_out`**: governance cannot be
  waived by the mechanism it governs. The uncatalogued
  `escape_hatch_requires_justification` finding id is retired — an unjustified
  marker reports as `backend/ungoverned_escape_hatch`.
- **Normative prose is stack-neutral, enforced**: `title` + `intent` are held
  free of reference-implementation vocabulary (framework symbols, docstring
  markup, marker spellings, repo-internal pointers) by the spec suite;
  reference realisation lives in `enforcement` / `reference` / `opt_out` /
  `guide_topic`.
- **Catalog**: new optional `restricted_surface` field — the structural half
  of a frontend prohibition rule's refused-surface citation (the spec suite
  now resolves the linkage through this field instead of parsing `intent`
  prose); new optional `runtime.tracking` field, **mandatory for
  `deferred`** — a deferral must name where it is tracked, so an explicit
  gap has a lifecycle.
- **Finding format**: new optional `fix_hint` (the compliant construct, for
  agent consumers) and `fingerprint` (a stable per-instance identifier)
  fields.
- **Expected-findings manifests**: a corpus case may ship an
  `expected-findings.json` at its root (shaped by `findings.schema.json`),
  hardening the per-case contract from "flags something" to "flags the right
  line" for harnesses that opt in; the loose contract remains the floor.
- **Residual ratchet**: the detector residuals deliberately outside the
  corpus contract moved from README prose into `corpus/RESIDUALS.json` —
  machine-readable, per rule, and shrink-only like `corpus/PENDING.json`.
- **Scorecard format**: new `scorecard.schema.json` — the machine-readable
  certification summary a conformant checker emits (spec version, per-rule
  verdicts, residuals claimed), making a certification claim verifiable.
- **Escape-hatch metadata convention**: a marker's reason may carry optional
  `owner:` / `ticket:` / `review-by:` tokens (see README) so long-lived
  exceptions stay visible and auditable; semantics of the marker are
  unchanged.
- **Corpus**: evasion-shape and near-miss coverage extended for the
  tenancy / authority rules (`no_manual_scope_filtering`,
  `no_manual_ownership_checks`, `no_manual_actor_stamping`,
  `mutations_require_write_role`, `reads_use_base_query`,
  `tenant_scoped_models_use_scoped_service`, `base_query_not_overridden`).
- **Docs**: generated plain-language rule pages under `docs/rules/`, held to
  the catalog by a parity test.
- **Deferral closures**: `routes_declare_response_model`,
  `schemas_exclude_sensitive_fields`, and `list_routes_paginate` move from
  `runtime.applicability: deferred` to `required` — the reference
  implementation ships fail-closed boot-time route-scan controls for all
  three on the composition seam (terp-framework commit `c19a01e`, ADR 0084:
  `_validate_routes_declare_response_model`,
  `_validate_schemas_exclude_sensitive_fields`,
  `_validate_list_routes_paginate`). No rule's meaning or corpus coverage
  changed, only its runtime classification.

## 0.5.0

- Mandatory `runtime` block on every catalog entry: the per-rule
  runtime-applicability classification (`required` / `not-applicable` /
  `deferred`) with rationale, held coherent by the spec suite.

## 0.4.x and earlier

- Initial extraction of the standard from the framework (ADRs 0080–0082):
  the rule catalog, the violation corpus with its `PENDING.json` ratchet,
  the finding format, the refused surface, and the two thin package
  manifests (`terp-spec` / `@terp/spec`) over one data set.
