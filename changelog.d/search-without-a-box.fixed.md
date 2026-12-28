**A list without a search box no longer keeps a search it had saved.**
A list on the client saves its search with the rest of the view. When the app later turned the
search box off, a repository that searches by itself still got the saved text: rows were missing,
and nothing on the page showed the search. A list whose repository says `search: false` now forgets it.
A search that comes through `serverQuery` is passed on as before, because the page may have a search
field of its own.
