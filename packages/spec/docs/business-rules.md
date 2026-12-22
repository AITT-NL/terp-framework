# Business-rule declarations, examples and approvals

An application can attach several rules to one table. Its framework exports the bound
declarations for inspection. A workbench can show the owner what a rule reads, what it
decides, which examples have been confirmed and who approved the current revision.

| Application file | Schema | Contents |
| --- | --- | --- |
| `rules-surface.json` | `rules-declaration.schema.json` | The rules that the application composed, and each module's decision set |
| `rules-examples.json` | `rules-examples.schema.json` | Independent inputs and expected outcomes, for a rule or a decision made in code |
| `rules-approvals.json` | `rules-approvals.schema.json` | Decisions about specific rule, custom decision and example revisions |

All three files carry integer `schemaVersion` 1. Each schema has a companion
`*.fixtures.json` with valid documents and invalid documents naming the expected
field. The quote data and reviewer identities in those fixtures are synthetic.

## What the owner sees

| Prior discount | Requested change | Expected outcome |
| --- | --- | --- |
| New quote | Set discount to 25.00% | Accept |
| New quote | Set discount to 25.01% | Refuse |
| 30.00% | Change the description | Accept |
| 30.00% | Set discount to 25.00% | Accept |
| 30.00% | Set discount to 29.00% | Refuse |

The invariant reads `discount_pct` and says “A discount above 25% is refused.”
A create checks it. An update checks it when that input changes. Thus a historical
quote retains its 30% discount on an unrelated edit. A refused operation preserves
the complete stored row. The same fixtures describe a derived margin and an order
transition requiring a named permission.

## Reading a declaration

Rule IDs are stable and unique within the application. Write the surface in ascending
rule ID order when pinning it. Each rule names its table,
owner sentence, optional source and evaluator semantics version. Its `columns`
map describes exactly the columns it reads or writes, including their nullability
and personal-data classification. Decimal precision is at most 15 significant
digits and scale must fit precision. A custom Python helper exports the same
bound expression as writing it directly on the model.

- An `invariant` has a boolean `condition`. Its `reads` are the referenced columns and its `writes` are empty.
- A `derived` rule has a `formula` and writes its single `target`. Its `reads` are the formula's inputs. A directly referenced derived input also identifies its rule and revision in `dependencies`. Each dependency hash in turn covers its own dependencies.
- A `transitions` rule reads its state column. Its body names the initial state and each allowed pair of states. A move can name a required permission. Creation checks the initial state. An unchanged state permits an unrelated edit. An undeclared move yields a conflict, and a declared move without its required grant yields permission denial.
- A `locked_fields` rule says in which states of a row some fields can change. Its body names the `state` column, the `editableIn` states and the protected `fields`. Its `reads` are the state column and the fields, and its `writes` are empty. Its one dependency is the `transitions` rule of the state column, so a changed graph gives the lock a new revision. [A lock on fields](#a-lock-on-fields) defines what it accepts.

The expression grammar uses tagged nodes. A column node names its bound column.
Arithmetic, comparison, boolean conjunction/disjunction and binary `min`/`max`
have left and right operands. The null test and boolean negation take one argument.
Rounding names its argument, number of places and decimal rounding mode. Literals
carry their type in the operator. Decimal literals are plain base-ten strings with
no redundant leading or fractional trailing zeros. Zero is `"0"`. Dates use
calendar dates and datetimes use UTC instants.

A schema validator checks the document structure. The composing framework checks
the actual model and grants, operand and result types, dependency hashes and
cycles, decimal bounds, and agreement between the expression, bindings and column
metadata. It rejects duplicate IDs, competing derived writers and duplicate
transition pairs.

A reader supports pairs of a kind and a semantics version. A reader that enforces,
approves or compares rules refuses the whole surface when it does not support a
pair, and names the rule. A read-only inspector can show the other rules only if
it names the unsupported one in the same place, because a list without it reads as
complete.

## A lock on fields

`locked-fields.fixtures.json` holds cases for all three parts of this section. A reader
runs the ones it needs. Changing the outcome of a `decisions` case is a new
semantics version.

**What a lock accepts.** This is semantics version 1.

1. A save changes a protected field when the value it saves differs from the value
   the row held before. Numbers compare by value, so 900 equals 900.00. Text
   compares character by character: another case, a space or another Unicode form of
   a letter is a change. Dates and booleans compare by value. Null equals only null.
   What counts is the value that is saved. An application can change its input first,
   for example by removing outer spaces. A field that a save leaves out keeps its value.
   A value that a protected or calculated column cannot hold, such as 900.001 with two
   decimals or a whole number beyond ±9007199254740991, is refused as invalid and never
   rounded. A lock on that column does not judge such a save.
2. A change to an existing row is accepted only while the row is in a state listed
   in `editableIn`. Every other state is locked, also one added to the graph later
   and a stored one that the graph does not have. The row counts as it is stored when
   the save is written. If another transaction changed it after this one read it, any
   save of it is refused as out of date.
3. Within one transaction, the protected fields of a row and its state column
   cannot both change. That holds in one save or several, in either order, and also
   when a later save puts one of them back. A move in another state column does not
   count.
4. Creating a row sets its protected fields, also those left empty or at a default,
   in the graph's initial state, whether or not that state is editable. It counts as
   a change under point 3. A later save that changes them is a change to an existing
   row under point 2, also in the same transaction.
5. Work inside a savepoint that is rolled back does not count, and a refusal there is
   discarded with it. Work and refusals in a released savepoint count.
6. When a lock refuses a save, the answer is a conflict that names one of the locks
   that refused. When a graph of the table, or the permission of a move, refuses the
   same save, that graph's rule answers before any lock. When the save is also invalid,
   or out of date under point 2, that can be the answer instead. Each of these refusals,
   also on its own, refuses the whole transaction, even if the program goes on, unless
   point 5 discards it.
7. Each lock holds on its own, against its own state column. A field that several
   locks protect can change only when each of them accepts the save.
8. A lock does not restrict deleting a row, or changing a column that it does not
   name, such as the date on which a row is archived. A row created again under the
   same id is a new row.
9. A lock decides when fields can change, never who can change them, and no
   permission lifts it. It covers every write through the application's services.
   A statement that can write many rows at once is refused on the table, whatever it
   writes. Migrations and direct access to the database are outside it.

A stored row can neither satisfy nor break a lock, so no check of stored data proves
one. A reader that explains a lock names the state column, the editable states, the
fields, and points 3 and 8. A list of what changed can leave out points 3 and 8.

**Which locks a reader refuses.** The schema cannot compare one part of a surface
with another. A reader refuses a surface with a lock unless:

- `dependencies` names exactly one rule, at its revision in the surface. It is the
  only `transitions` rule of the same table on the lock's state column.
- Every state in `editableIn` belongs to that graph, and the graph has at least one
  other state.
- `state` is not one of the `fields`. No rule of the table calculates a protected
  field or moves it.
- `reads` holds exactly `state` and the `fields`, and `columns` describes exactly those.
- `reads`, `editableIn` and `fields` are sorted by Unicode scalar value, so `Draft`
  comes before `approved`.
- The state column is text that cannot be null, and no protected column is a
  datetime.

A reader can set a limit on how much it compares. It then refuses a surface above that
limit, and never leaves anything out.

**What changed between two surfaces.** Two revisions of one lock do not show
everything. A new move can open a locked state, another lock can still cover a
dropped field, and a calculation can gain an input that nothing locks. So a reader
compares when each field can change, over the whole surface. For one state column, a
field has one access in each state:

| Access | Meaning |
| --- | --- |
| `{"when": "now"}` | The field can change in this state. |
| `{"when": "after_move", "permissions": [["quotes.approve"]]}` | It can change after the row has moved to an editable state. Each inner list holds the permissions that one way there needs, and is empty when it needs none. Ways that need the same share one list, and a way that needs more than another way is left out. |
| `{"when": "never"}` | No moves lead to an editable state. |

The editable states of a field are those that every lock that protects it on that state
column allows. A field that no lock protects can change in every state, and so can a
state column that a calculation reads. A calculated column can change wherever one of
its inputs can, and never when it has none.

The comparison covers every state column that had a graph before. If a column has more
than one graph, the one whose rule ID sorts last by Unicode scalar value counts. A state
column that had none before gives no entries, so a reader shows a lock on it as new.
After a state column is renamed, the entries of the old column read as looser, although
a new lock can protect the same fields.

Each entry names a table, its `stateColumn`, one `state`, the `fields` that changed
alike there, the access `before` and `after`, and an `effect`:

- `looser`: somebody can change the fields who could not before, and nobody lost
  that. Changing them now is looser than changing them after a move.
- `stricter`: the opposite.
- `other`: both, for example when the way to an editable state needs another permission.
- `new_state`: the graph gained this state, and `before` is null.

A state that the graph lost has no entry. When the graph itself is gone, its old
states are compared. A field that could change in every state of its graph, both before
and after, is left out. Entries are in order of table, state column, state and fields.
`fields` and each list of permissions are sorted, and those lists are ordered item by
item, so `["a", "c"]` comes before `["b"]`.

## Reading a decision set

A module can name the business decisions its owner reviews. `modules` lists each
module that declares a set, in ascending name order, with its level:

- `declaration-first`: the module names each decision, and every rule its tables
  declare is among them.
- `selective`: declared rules and code, with no claim that the rules are the module's
  whole logic.
- `code-only`: the module declares no rule; its logic is reviewed in its code.

`decisions` lists, in ascending id order, each decision a declaration-first module
names, with its `module`. A `rule` entry names a rule in `rules` by its id, and its
revision is that rule's. A `custom` entry describes a decision made in code: the
owner's sentence `says`, the `operation` of the route that makes it, and the
`implementation` that does, as `module:qualname`. It has a revision of its own. A
workbench shows a rule entry as enforced and a custom entry as described: the
sentence is its author's account of code the surface does not contain.

An id names one decision, in one module. The composing framework refuses a set that
names an id twice or one another module names, names a rule its module's tables do
not declare, or leaves out one they do. A selective or code-only module names none.

## Reading an example or approval

A rule example identifies its rule and operation. `before` supplies relevant prior
column values for updates and archives. `changes` supplies the input patch,
preserving the distinction between an omitted field and an explicit null.
Decimal inputs and expected decimal outputs use strings and can retain column
scale. Grants name the permissions available for the operation. Accepted examples
may name expected output values. A refusal names its category.

An example of a lock is one save. Its `before` gives the state and the old value of
each protected field in `changes`, because a reader cannot judge it without them. A
lock refuses with `conflict`. So does the graph, for a move it does not have, and it
is judged first. An example cannot show two saves in one transaction.

A decision example names a decision made in code by `decisionId`, and no rule. It
describes a call through the operation that makes the decision, never around it:
`request` holds the call's `path` parameters, `query` and JSON `body`, each where the
call has one. `given` lists the calls that run first, each through the operation it
names; each must be accepted. A path parameter can name a field of an earlier given
step's answer as `{"given": <position>, "field": <name>}`. `grants` name the
permissions of the caller for every call. An accepted outcome answers with a success
status, and the answer's JSON object holds each of `values`; a refused one answers
with the error envelope whose `code` is `reason`. The call cannot reach state no
operation of the application writes, so a decision whose case needs such a state is
shown without an example.

A decision made in code is *described*: its sentence is its author's account. It is
*verified* for the revision under review only where a run of the application at that
revision found each of its confirmed examples answered as expected, and it has at
least one. That is a property of a run, never of the record: no file holds it.

A new example is proposed. A matching example approval with outcome `confirmed`
establishes its confirmed status. A rule approval records `accepted` for the
current revision or `retired` for the last active revision of a removed rule. A
decision approval does the same for a custom decision: `accepted` for its current
revision, `retired` for the last revision of one that left review or moved to a
declared rule under the same id. A decision that moves from a declared rule to code
under the same id retires the rule's revision and accepts the decision's.
Each decision names its approver and a UTC instant. Approval history persists
after a rule is removed. Consumers match subject, ID, outcome and digest. The
application's review process establishes who may approve the file.

## Reproducing a revision

1. Build the bound rule, custom decision or example record. Omit optional fields that are absent.
   Sort and deduplicate `reads`, `writes`, a lock's `editableIn` and `fields`, and
   example `grants`. Sort moves by `from` then `to`. String ordering uses Unicode scalar values. Keep expression
   operands in their declared order. Keep bound rule dependencies by ID.
2. Remove only the record's own `contentHash`. Wrap the resulting record in an
   object with `schemaVersion` equal to 1, `subject` equal to `rule`, `decision` or `example`,
   and `record` equal to that record.
3. Encode compact UTF-8 JSON with object keys sorted recursively by Unicode scalar
   value. Preserve Unicode without normalization. Escape quotes, backslashes and
   the control characters U+0000 to U+001F, using the JSON short escapes where available
   and lowercase four-digit Unicode escapes for the rest of them. Emit other Unicode
   scalar values directly. Encode each mathematical integer in base ten without a fraction, exponent or
   negative zero. Use decimal strings for quantities outside the interoperable
   integer range.
4. Prefix the lowercase SHA-256 hex digest of those bytes with `sha256:`.
   Duplicate object keys and lone surrogate code points have no canonical encoding
   in this contract. A reader does not repeat the sorting of step 1 for a rule. It
   keeps each list in the order that the surface holds. Readers verify computed hashes
   before consulting approvals, and refuse a surface with a hash that does not match.

Changing an owner's sentence, decimal scale, permission or bound dependency changes
the rule revision. Changing a custom decision's sentence, module, operation or
implementation changes its revision; a change inside the code it names does not.
Changing an example changes its own revision. The valid quote
fixtures include complete documents and reproducible digests for all three subjects.
