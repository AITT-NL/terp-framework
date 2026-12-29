**`frontend-screens` keeps the correct HTTP status when requests overlap.** If a second
request finished before the first one was refused, the check could report an HTTP 500
in place of the refusal. Each request now keeps its own record until it finishes.
