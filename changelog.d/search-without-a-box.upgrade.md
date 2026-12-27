**Look at lists that say `search: false` and still pass `search` on.** Search your frontend for
`search: false`, and read the `request` next to it. If it sends `search` and the page has no
search field of its own, leave it out: a link with `?q=...` in it searches that list, and nobody can
see or clear it. A list on the client that says `search: false` also no longer follows a search
from a `ViewStateRepository` of your own. Bind your field through `serverQuery` instead.
