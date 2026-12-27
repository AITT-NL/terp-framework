**A file that a job stored goes away when the job fails.** `FileService.store` in a background job
wrote the bytes to the storage at once. When the job then failed, its row was undone but the bytes
stayed, and each retry left another copy that nobody could see or delete in the app. The bytes are
now removed with the row, as in a request. This also holds for a savepoint that is rolled back while
the job goes on, and for a lease recovery that fails. Your own code gets the same from
`on_write_rollback` in `terp.core.db`: in a job it did nothing until now. You could notice this if a
job of yours stores files and sometimes fails. Copies from before the upgrade stay: they are the
objects in your storage whose key is in no `storage_key` of the `file_object` table.
