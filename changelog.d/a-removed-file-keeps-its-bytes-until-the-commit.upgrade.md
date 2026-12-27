**In a unit of several writes, a storage that fails is reported at the end.** This is only about
code that calls `FileService.remove` inside a `write_transaction`, a route with `WriteSessionDep` or
a job. The error of the storage, such as `FileStorageError`, now comes when the unit commits, and it
undoes the whole unit. Code that put a savepoint around each removal, to go on with the next file
when one fails, does not see the error there any more. Let such code remove each file in a unit of
its own, for example with one job per file.
