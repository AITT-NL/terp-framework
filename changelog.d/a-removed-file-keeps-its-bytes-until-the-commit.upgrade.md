**Removing many files in one unit: give each file a unit of its own.** The storage is now asked at the
end, just before the commit. A single `FileService.remove` works as before, and still raises the error
of the storage itself. Look at your code in these cases:

- It removes several files in one `write_transaction`, one route with `WriteSessionDep` or one job.
  When the storage refuses one file, the error, such as `FileStorageError`, comes when the unit
  commits, and it undoes the whole unit. The files before it have then lost their bytes, and they are
  back in the list. A savepoint around each removal, to skip a file that fails, does not help any more.
  Remove each file in a unit of its own, for example with one job per file.
- It has a `StorageBackend` of its own that keeps the bytes in the same SQLite file as the app. The
  transaction now holds the lock of that file when `delete` is called, so `delete` waits for it and
  fails. Give the bytes a database file of their own. PostgreSQL has no problem with this.
