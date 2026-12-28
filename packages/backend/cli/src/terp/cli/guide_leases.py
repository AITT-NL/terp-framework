"""The ``terp guide leases`` topic: custody of work that expires, and the reaper behind it."""

from __future__ import annotations

TOPIC = """\
Leases: expiring, fenced custody of work (leases capability)

- The problem: a worker flips a row to `claimed` (or opens a `running` run) and is then
  killed. The row stays taken forever, and nothing distinguishes "still working" from
  "died an hour ago" - the only recovery is a hand-written UPDATE. The mirror-image need,
  "at most one active run per pipeline", is the same missing primitive.
- A lease is a named resource + an opaque holder + an expiry + a monotonic epoch fence:
      from terp.core import LeaseResource, hold_lease
      resource = LeaseResource.for_row(run)              # ("sync_run", "<uuid>")
      resource = LeaseResource("pipeline", str(pk))      # a domain mutex, not a row
- Wire the durable store, or nothing is taken. There is deliberately NO in-process
  default: a per-process lease would let two replicas hold one resource.
      from terp.capabilities.leases import DatabaseLeaseStore, module as leases_module
      create_app([..., leases_module], lease_store=DatabaseLeaseStore(),
                 require_durable_leases=settings.is_production)
- Take the lease inside the service's own write, so claim-the-row and take-the-lease
  commit together - and a refusal leaves the row untouched instead of stuck in `claimed`:
      class RequestService(BaseService[RunRequest, ...]):
          def _after_write(self, session, entity, action):
              if entity.status == CLAIMED:
                  hold_lease(session, LeaseResource.for_row(entity),
                             holder=self.worker_id, ttl_seconds=60)
  hold_lease raises LeaseHeldError (409) when it is taken; acquire_lease returns None
  instead, for a worker that would rather try the next candidate.
- Heartbeat from inside the work loop. The guard writes only past the lease's half-life,
  and RAISES LeaseLostError if it was taken over - losing a lease means a successor may
  already be doing this work, so stopping is the only safe answer.
- THE FENCE PROTECTS THE LEASE, NOT YOUR ROWS. A worker that lost its lease cannot renew
  or release it, but the lease does not stop its save. It stalls after its last heartbeat, a
  successor takes over and saves, and then the first worker wakes up and saves too. So
  renew the lease in the transaction that saves:

```python
from terp.core import LeaseLostError, LeaseResource, hold_lease, renew_lease, write_transaction

def run_nightly(session, service, records, *, worker_id):
    resource = LeaseResource("pipeline", "nightly")
    with hold_lease(session, resource, holder=worker_id, ttl_seconds=60) as guard:
        results = []
        for record in records:
            guard.heartbeat()
            results.append(service.calculate(record))
        with write_transaction(session):
            if renew_lease(session, guard.lease, ttl_seconds=60) is None:
                raise LeaseLostError()
            service.create_many(session, results)
```

  renew_lease returns None once the lease has expired, and the error leaves nothing of the
  transaction behind. After a renewal nobody else can take the lease until the commit.
  guard.heartbeat() cannot replace it there: in the first half of the lease it does not
  look at the database. Do the slow work before this transaction, not inside it.
- A JOB IS SAFE WITHOUT THIS STEP when its handler takes the lease and saves, both on
  ctx.session: a handler is one transaction, so nobody else can take the lease before its
  rows are committed.
- A lease that was taken earlier, by a request, another job or a worker that calls over
  HTTP, needs the step as well. Pass the epoch along with the work, and renew by it in the
  transaction that saves. heartbeat returns None when the lease is gone; it does not raise:

```python
from terp.capabilities.leases import heartbeat
from terp.core import LeaseLostError, write_transaction

def save_result(session, service, result, *, resource, worker_id, epoch):
    with write_transaction(session):
        if heartbeat(session, resource, holder=worker_id, epoch=epoch, ttl_seconds=60) is None:
            raise LeaseLostError()
        service.create(session, result)
```

- A call to another system is outside every transaction, so no lease can hold it back or
  undo it. Send it through the outbox (`terp guide outbox`), and let the other side
  recognise a repeat.
- Expiry frees the RESOURCE; only your domain can put the ROW back. Register the recovery
  once, per resource kind, and make it idempotent (reaping is at-least-once):
      from terp.core import register_lease_reaper
      register_lease_reaper("run_request", requeue_stale_request)
  A kind with no reaper is simply released - the right answer for a pure mutex.
- Then actually run the reaper, or nothing is recovered. Put the declared job on a cron
  (several times per shortest TTL) and/or run it by hand:
      lease_reap_schedule(cron="*/5 * * * *", purge_idle_seconds=86400)
      terp leases reap --purge-idle-seconds 86400
      terp leases list --expired          # what is stuck, and who was holding it
- Never hand-roll lease columns on your own table (locked_by / locked_until /
  heartbeat_at / lease_expires_at). The no_manual_lease_columns rule refuses them: a
  hand-rolled lease has no fence, so there is nothing to check a paused worker's save
  against.
"""
