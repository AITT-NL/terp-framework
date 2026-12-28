**A sync run no longer says `running` for good after its worker died.** When a worker was killed in
the middle of a sync outside a job, the lease reaper closed its run. But when the next sync of that
source started before the reaper came by, the reaper never saw the run, and it stayed `running`. The
next sync now closes it as `failed`, with the same message as the reaper, and with an audit record.
Runs that are stuck from before the upgrade are closed the same way, by the first sync of their
source. In a job this is saved together with the job, so when that job fails, the sync after it
closes the run. A worker that comes back late does not change the result, and still gets
`LeaseLostError`. You could notice this if you call `SyncService.pull` or `push` outside a job and
use a lease store. Without a lease store nothing changes.
