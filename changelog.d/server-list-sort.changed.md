**A list from the server can say what the server sorts, and only those headers are sort buttons.**
Each header was a button unless its column turned it off. Where the request dropped the sort,
pressing it turned the arrow, and a screen reader said "ascending", but no row moved.
`HttpDataViewRepository` now takes `sort`, next to `search`: `false`, or the ids of the columns the
endpoint sorts. Any other header is plain text, and a sort on it in a link is neither shown nor
sent. A repository of your own says the same with `capabilities.sort`. Users, Groups, the two lists
of a group and the Audit log no longer offer a sort, because the server has one order for them.
A list also forgets a sort it had saved on a column that now has `enableSorting: false`.
A table with no control in it takes the keyboard focus itself, so that a wide one can still be
scrolled sideways.
