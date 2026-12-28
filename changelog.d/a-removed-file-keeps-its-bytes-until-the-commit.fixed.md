**Removing a file no longer loses its bytes when the removal is undone.** `FileService.remove`
deleted the bytes in the storage before the database had accepted the removal. When it was undone
after that, the file came back in the list and could not be opened any more. This happened when
something else in the same `write_transaction` or job failed, when a savepoint was rolled back, and
also in a single removal, when somebody renamed the same file at that moment. The bytes now go as
the last step before the commit. Files that already lost their bytes do not come back: opening one
answers `404`, "The file's content is no longer available." Your own code can do the same with
`before_write_commit` in `terp.core.db`. It is for something outside the database that cannot be
taken back, such as an object in a store of your own that goes with its row.
