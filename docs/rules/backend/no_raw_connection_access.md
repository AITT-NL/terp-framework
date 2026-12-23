# `backend/no_raw_connection_access`

**Modules never reach the raw DB connection / engine behind the session**

> Generated from the catalog by `tools/generate_rule_docs.py` — do not
> edit by hand; the parity test holds this page to
> `packages/backend/arch/src/terp/arch/catalog/backend/no_raw_connection_access.json`.

## Why this rule exists

The runtime write guard covers the request session's own persistence methods, but the engine behind it, and the connection the session exposes, can issue data-modification statements directly, bypassing the audited chokepoint. A module must never reach for the session's underlying bind or connection, nor for the framework's own functions that hand out or replace the engine; persist through the model's service so every write is audited. The escape is caught at the reach itself, and raw session / engine construction is separately banned by no_raw_session_construction — so an unrelated connect call on a domain object (a websocket / cache / search client), the bind of an object that is not named as a session is (a logger, a socket), or an app's own function of the same name, is deliberately not flagged.

## How Terp realises this

session.get_bind() / session.connection() calls are refused (ADR 0015, F3), and so are a read of session.bind and a reach for an engine function of the framework, whichever of its modules it is taken from (terp.core.db.get_engine, maintenance_engine); BaseService is the audited write path, and WriteGuardedSession gates session.connection() at runtime.

## If you really need an exception

Add a justified marker on (or immediately above) the line, and record it
in your app's escape-hatch budget:

```
# arch-allow-no-raw-connection-access: <reason>
```

An unjustified marker is itself a violation, and marker counts must
exactly match the checked-in budget (which can only shrink).

## What the check is not required to catch

A check precise enough to have no false positives has limits. This
rule's limits are recorded as data (its corpus's `RESIDUALS.json`), so
where detection ends is a statement rather than a guess:

- a name bound in another file (`from app.wiring import kernel_db`, where `kernel_db` is `terp.core.db`) or by a star import is not required to be followed to an engine function: the rule reads one file at a time, and follows a name only through plain assignments
- an engine function is not required to be seen when it is named by a string that is no path into the framework (`operator.attrgetter('get_engine')(db)`), when its module is imported by a relative name (`import_module('.db', 'terp.core')`), or when the source does not spell it out
- a session's `bind`, or its `get_bind` through `getattr`, is not required to be seen on a name the source does not show to be a session (`s = session`, then `s.bind`), because other objects have a `bind` of their own: it counts on a parameter annotated as a session, unless that annotation is in quotes, and on the usual names (`session`, `db`, `sess`, `db_session`), also as an attribute such as `ctx.session`
- `session.connection` is not required to be seen when it is named without a call (`c = session.connection`) or spelled through `getattr`: the request session refuses it outside the write scope when it runs
- a file under a `tests` or `migrations` directory is not read, so an engine taken there and imported by app code is not required to be seen

**These are not exemptions.** The rule governs those forms exactly as it
governs any other — a checker is simply not required to find them, so
review is the control there. The list only shrinks: closing one means
adding the corpus case that contracts it.

## Enforcement

- Checked while the app runs? Yes — the framework also enforces this while the app runs (fail closed).
- `build-time`: `terp.arch` — `check_no_raw_connection_access`
- `runtime`: `terp.core` — `WriteGuardedSession`
