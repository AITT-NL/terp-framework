# A unit manifest

Each JSON document describes one unit. The [schema](../unit-manifest.schema.json)
checks the shape. The [fixtures](../unit-manifest.fixtures.json) include one of
each kind and examples a reader must reject. This format carries data only.
A manifest cannot choose a command to execute.

A unit has a unique lowercase `name`, a `kind` and `schemaVersion` 1. Omitted
collections are empty. `requires` names concrete units. An optional `requiredKinds` map narrows those names to the required kinds.
For example, a consumer of the files capability declares `"requires": ["files"]`
and `"requiredKinds": {"files": "capability"}`. A module called files cannot
supply that capability. Each key must also appear in `requires`.
`needs` names versioned
interfaces such as `assistant@1`. Every dependency must be satisfied by the set
the caller supplies. No unit is fetched by resolving its name.

| Kind | Meaning |
| --- | --- |
| capability | A mechanism the app can install |
| interface | A versioned `contract` and the identifier of its conformance `suite` |
| provider | The contracts this implementation `provides` |
| module | A business unit with its app-owned declarations |
| extension | The named points it `fills` and whether it is `optional` |
| preset | A map of `members` from unit name to settings object |

## Composition rules

An interface owns its contract and suite. For example, `assistant` can declare
`assistant@1` and `assistant.events`. Supply the interface alongside its provider.
Exactly one implementation may provide a contract in a composition. Swapping
requires both implementations to pass the same trusted suite for each interface.
A manifest's claim of support alone gives no evidence of conformance.

A unit may publish `points` prefixed with its name and a dot. An extension depends
on every point it fills. Omit an optional extension with a missing requirement and
report its name and the reason. A preset can select such an extension. A hard
dependency on an omitted unit still fails. Conflicting settings for a member,
ambiguous providers, cycles, duplicate unit names and unresolved required edges
are errors. Report edges from consumer to dependency. A cut includes every edge
with exactly one end in the selection.

A unit lists all its `tables`, including the subset `legacyTables` recorded on
upgrade. For other tables the part before the last double underscore is the
owner and the suffix must be nonempty. Compare each table against every other
owner before a merge, including when only one side lists the table as legacy.
