**A page that reads its record again no longer loses the focus.** After a change was saved, the page
of a user, a group or a tenant shows only that it is loading, and the button that was pressed goes
away with the rest. When the page is back and nobody has the focus, its heading has it. This holds
for every page with `isLoading`, but never for the first load.
