**The lease reaper no longer puts back work that is still being done.** A worker could renew its
lease, or finish, just after the reaper had looked. The reaper put its row back in the queue
anyway, so the work was done twice. It now looks at the lease again, and undoes a recovery when
the lease turns out to be in use. Such a lease is counted as `skipped`, a new number in
`terp leases reap`, in the answer of `POST /reap` and in `ReapResult`. The reaper also no longer
waits for a worker that is saving its row and giving its lease back. On PostgreSQL such a worker
could lose its work, because the database ended one of the two. That can still happen beside a
recovery that ends the lease first and saves its row after that, so save the row first. And in the
`leases.reap` job, a recovery that failed also undid the ones before it in the same run. The job
now saves each recovery by itself, as the command does (ADR 0095).
