**Look for lists whose sort buttons do nothing.** Search your frontend for
`new HttpDataViewRepository` and read each `request`. When it does not use `sort`, write
`sort: false` next to `search`. When the endpoint sorts some columns, pass `sort` on and name them:
`sort: ["name", "created_at"]`. You can then drop `enableSorting: false` from columns that had it
only for this. A list that does not say anything keeps a button on every header, as before.
A list on the client can open in another order. It no longer follows a sort from its view state,
saved or given by a `ViewStateRepository` of your own, on a column with `enableSorting: false`. Put
the rows in that order yourself, or leave the header on.
