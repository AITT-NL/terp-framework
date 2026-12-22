# Inspect the five standard operations

Run `uv run python tools/operation_facts.py apps/example` from the repository root.
Pass a different trusted application directory and `--app package.main:app` to
inspect another checkout. The command imports and composes the application,
including its own import-time code. It prints a JSON report to standard output.
It does not start the application, call endpoints, query rows or write bindings.
This is a repository experiment with no published output contract.

## Reading the result

The report covers mounted HTTP endpoints from modules declaring services or
a CRUD factory router. The unit is an operation on a particular mount. The
classification concerns row and path keys, candidate ordinary inputs, the
client version, transition mapping and paging where applicable.

- `fullyDerived` means the applicable mechanical facts follow the recognized
  handler, response and service path. A stock DELETE takes the path key and
  no client version. The report distinguishes hard and soft deletion.
- `needsConfirmation` includes the candidate facts and the decisions left to
  the author. A request type only lists what the API accepts. Select ordinary
  create and edit inputs separately. A transition column is a state input,
  distinct from ordinary inputs. Review a custom projection even when it
  directly copies the standard transition hints. An update of a table with field
  locks lists each lock under `locks`: the inputs it protects, and the states in
  which they can change. A change to them and a move of its column cannot share a save.
- `unsupported` withholds the facts and gives the reason. Inspect that
  implementation directly. Never infer exact paging from the shape of a page.

For every operation the author still decides whether the identifier is a
suitable public key, which properties to display and which actions to offer.
The server owns authorization, validation and the result of each transition.
A row in the report cannot establish behavioral equivalence or authorize a call.

## What is checked

For the scaffold the tool parses the function body and compares it with the
current generator, allowing the path key and read type to vary. For the router
factory it checks the actual endpoint and reader code objects and the service
and types held by their closures. Both paths check relevant inherited methods,
the mapped primary key and the request and response fields. The tool joins
these to the mounted operation and the model's declared rules. An empty
`sort` means callers cannot select an ordering. `offsetExact` describes
the standard scoped count before slicing, with the mounted limit bounds.

Use a consistent checkout. This inspection assumes ordinary Python imports
and unmodified framework internals. It does not prove the absence of behavior
in arbitrary validators, dependencies, hooks, decorators or runtime changes.
It does not inspect application modules that expose neither a service nor a
factory endpoint. Keep a custom path under review until it has its own check.
