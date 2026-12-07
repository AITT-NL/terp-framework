# `backend/tables_declare_row_access`

**Every table says who sees and changes its rows**

> Generated from the catalog by `tools/generate_rule_docs.py` — do not
> edit by hand; the parity test holds this page to
> `packages/backend/arch/src/terp/arch/catalog/backend/tables_declare_row_access.json`.

## Why this rule exists

Endpoint authority decides whether a caller reaches a route; it cannot decide whether that caller may see or change a particular row. Left undecided, a table whose rows have owners returns every row to every reader the route admits, and a table without owners is never decided about at all, so one signed-in user reads every other user's records: the most common data exposure in AI-built applications. Every table therefore declares its row access in one of three forms: owner-private (only a row's owner sees or changes it, optionally with one role whose holders also read every row), owner-writes (every caller the module admits reads every row, and only its owner changes one) or shared (every caller the module admits reads and changes every row). The secure answer is the short one, and each wider form carries a sentence saying why, written in the source beside the table, where a reviewer reads it next to the authority record. The two owner forms need the ownership trait that stamps a row's owner and gates its writes, and shared refuses that trait, so a declaration cannot claim what the write gate contradicts. The answer is the table's own: one inherited from a shared base is an answer nobody gave for this table. There is no opt-out, because the way to say that everyone may see the rows is the shared declaration itself, which shows in the source and in the authority record, where a suppression marker would show in neither.

## How Terp realises this

A table model declares row_access: ClassVar[RowAccess] (terp.core) on the class itself, as RowAccess.owner(), RowAccess.owner(seen_by=Roles.ADMIN), RowAccess.owner_writes(reason="...") or RowAccess.shared(reason="..."). The owner forms need OwnedMixin and shared refuses it. The kernel narrows every read of an owner table in apply_row_scope, beside soft delete: a bound caller sees the rows it owns, a caller ranked at or above seen_by sees every row, an anonymous request sees none, a session the kernel opened for a caller sees none where its reader is not bound, and a context with neither a request nor an actor is not narrowed. The check reads each class(..., table=True) body for a row_access binding whose value is a RowAccess.<form>(...) call through terp.core's RowAccess (imported from terp.core under that name with nothing else in the file bound to it, or spelled terp.core.RowAccess), a wider form's reason as a non-empty string literal (adjacent literals are one), and whether the class's bases reach OwnedMixin by name through the scanned tree. create_app refuses a table a mounted module's declared service binds that has no declaration (row_access_refusal), and mapping the table refuses a declaration its traits contradict or an empty reason. Recipe: terp guide ownership (ADR 0238).

## If you really need an exception

There is none, and no marker suppresses a finding: the way out is the
other answer the rule itself allows, which the intent above states.

## What the check is not required to catch

A check precise enough to have no false positives has limits. This
rule's limits are recorded as data (its corpus's `RESIDUALS.json`), so
where detection ends is a statement rather than a guess:

- an ownership trait reached through a base class defined outside the scanned tree (a base another package defines, which itself composes the trait) is not followed, so a shared declaration on such a table is not required to be refused: the declaration itself refuses it as the table is mapped
- a role that reads every row of an owner table (seen_by) is not required to be checked to be a role: the declaration refuses anything else as it is built, when the model is imported
- a declaration changed after its class body (`Model.row_access = ...` assigned later, or set by an app base's `__init_subclass__`) is not required to be seen: the rule reads the class body, the check at mapping has already run, and the authority record shows the form the app runs with

**These are not exemptions.** The rule governs those forms exactly as it
governs any other — a checker is simply not required to find them, so
review is the control there. The list only shrinks: closing one means
adding the corpus case that contracts it.

## Enforcement

- Checked while the app runs? Yes — the framework also enforces this while the app runs (fail closed).
- `build-time`: `terp.arch` — `check_tables_declare_row_access`
- `runtime`: `terp.core` — `row_access_refusal`
- `runtime`: `terp.core` — `RowAccess`
