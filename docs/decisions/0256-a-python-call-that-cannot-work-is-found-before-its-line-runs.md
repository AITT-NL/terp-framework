# 0256 — A Python call that cannot work is found before its line runs

- **Status:** Proposed. Built, and held by `tests/architecture/test_backend_calls.py`.
- **Date:** 2026-12-24
- **Relates:** [ADR 0085](0085-appsec-scope-and-delegated-baseline.md) (a solved analysis is
  delegated to a tool, not written again),
  [ADR 0232](0232-a-change-adds-no-mutant-its-tests-miss-on-the-lines-it-writes.md) (how a check
  asks for a tool of the app's own environment),
  [ADR 0257](0257-verified-means-every-read-and-every-screen-was-opened-once.md) (every read is
  opened once; this check also sees the changes and actions that nobody opens). Supersedes nothing.

## Problem

`self._save(session, invoice)` leaves out the audit action. The line raises a `TypeError` each time
it runs, so the approve button answers 500 on every press. `terp verify` was green for it. The rules
read shapes of code and not signatures, the reads are opened but no action is, and the app's own
tests ask for what somebody thought of. The TypeScript half of an app has `frontend-typecheck`. The
Python half had nothing.

## Decision

**The check `backend-calls` is red for a Python call that raises a `TypeError` whenever its line
runs.** It runs in `quick`, `full` and `release`, directly after `package-boundaries`.

1. **ty does the reading.** The check runs ty on the roots the architecture gate scans, with five
   of its rules on: `missing-argument`, `too-many-positional-arguments`, `unknown-argument`,
   `parameter-already-assigned` and `positional-only-parameter-as-kwarg`. A file that is not valid
   Python is red as well.
2. **A report counts when ty names the function that is called.** Without a name it may speak of a
   constructor that SQLModel, pydantic or a dataclass writes, and a row made without a column that
   the database fills is correct code. ty leaves the name out for other calls too (see Limits). The
   check cannot tell which it is, so it lets them all pass. A method of `object`, such as
   `object.__init__`, does not count: there a mixin hands on an argument that the class beside it
   takes.
3. **The check has settings of its own.** The app's `[tool.ty]` and `ty.toml` have no effect on it,
   and `# type: ignore` hides nothing. `# ty: ignore` without a rule, or with one of the five, is red
   itself, also as the second one of a comment, and so is `no_type_check`. A
   `# ty: ignore[<another rule>]` for an editor is left alone.
4. **What the check cannot judge is red.** That is a missing ty or one outside `>=1.5.0,<1.6`, with
   the command that adds it; an answer it cannot read; a rule it does not know; and a module of
   `terp` that ty does not find, because a call to it is then not judged.
5. **Tests are not judged.** A test may make a wrong call on purpose. A folder `tests` below a
   scanned root is left out.
6. **ty is a development dependency of the app.** `terp-cli` and `terp-arch` are installed in the
   production image, and ty is a program of about 39 MB that has no work there.

A false alarm costs more than a missed mistake here. The check runs after every turn of an agent,
and an agent that is told about a fault that is not there changes working code. If the check is
wrong about a call, `cast(Any, function)(...)` takes that call out of it, where a reader sees it. The
report says so.

## What was considered

- **More rules of ty.** `invalid-assignment` is red for code that works: `amount: Decimal = 0`, or
  `row.total = 0`. `invalid-argument-type` depends on the database: a text for an id fails on SQLite
  and works on PostgreSQL. A rule about missing attributes is red for `Invoice.status.in_(...)`.
- **mypy or pyright.** They take seconds for an app where ty takes a fraction of one, and pyright
  needs Node.
- **A rule of our own.** It would have to know every signature, through base classes and imports. That
  is what a type checker does.
- **A note where ty is missing.** The check would then be silent for exactly the apps nobody looks at.
- **A list of known findings to leave alone.** A call that cannot work is repaired, not recorded.

ty is young. Its makers say that a minor release may change what it finds and a patch release does
not. So the range ends at the next minor release, and moving it is a change of the framework that
runs the tests of this check again.

## Consequences

- An app that exists is red in this check until its development group has ty: `uv add --dev
  "ty>=1.5.0,<1.6"`. The template has it.
- Nothing changes in a running app or in its image.
- A `try` around the import of a module of `terp` that is not installed is red. An app names the
  capabilities it uses in its dependencies.

## Limits

A green check does not mean that the types are right. It does not find:

- a wrong type of argument, such as a text where a number is asked;
- a schema, a table row or a dataclass made without a required field;
- an argument for a class that takes none, which ty reports as a call to `object.__init__`;
- a wrong call to a function or a method behind a decorator that returns another callable, such as
  `@contextmanager` or `@lru_cache`;
- a wrong call to a lambda, a `NamedTuple`, a `functools.partial`, or a value declared as `Callable`;
- a wrong call to a function with several signatures (`@overload`), such as `int(1, 2, 3)`;
- a wrong call to a module with a `.pyi` file beside it, where that file says something else;
- a call on a value whose type ty does not know, or that is `Any`;
- a call in code that ty takes for unreachable, such as a block under `if not TYPE_CHECKING:`.

A business module with the name `tests` is not judged at all, because its folder is a folder `tests`.

The check judges a call by what is declared, so it can be red for a call that works. Known cases:

- a value that is declared as one of two types, or a function taken out of a table by its key: the
  call is red when it fails for one of them;
- a value declared as its base class, where a subclass takes an argument more;
- a function behind a decorator that passes in an argument, and is declared to return the function
  unchanged;
- a mixin whose `super().__init__(name)` reaches the class beside it, while its own base takes no
  argument;
- a call inside a `try` that catches the `TypeError`.
