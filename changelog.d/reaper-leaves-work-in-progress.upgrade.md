**The answer of the lease reaper has one number more, `skipped`.** The recoveries that you
registered need no change when they use the lease functions of `terp.core`, such as
`release_lease`, `forfeit_lease` and `hold_lease`, and enqueue their jobs on the default queue or
the outbox. Look at these points:

- The `leases` module answers `POST /reap` with the new number, so `terp verify` reports that your
  API document is out of date. Run `terp openapi` and make your client again.
- A test that compares the whole answer, or a whole `ReapResult`, has to expect `skipped` too.
- A recovery that ends its lease in another way, for example with a method of a store object, is
  now undone and counted as failed. The log says which functions to call instead. With
  `InMemoryLeaseStore`, which cannot undo anything, it is counted as skipped, and its lease is gone.
- Does a recovery enqueue a job on a queue that sends at once, such as `CeleryJobQueue` or one of
  your own? Use the outbox for it. Such a queue sends the job before the recovery is saved. A
  worker that is faster finds nothing to do, and because it had the lease for a moment, the
  recovery is undone. The row then stays as it is, and no later cycle finds it. The log says so, at
  the level INFO.
- Has your own lease store a `release` of its own? For the lease that is being recovered, the
  reaper calls `forfeit` of your store instead, without arguments of your own.
- `DatabaseLeaseStore(skip_locked=True)` still works, but the option does nothing any more. Leave
  it out. Reapers that run side by side now begin the same recoveries. Each one is still saved
  only once, but what it does outside the database, like sending a mail, can happen more often.
- The `leases.reap` job now saves after each lease. If a job of your own calls its handler after a
  write of its own, call `reap_expired_leases` there instead, or your write is saved with it.
