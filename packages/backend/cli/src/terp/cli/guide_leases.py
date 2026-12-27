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
  already be doing this work, so stopping is the only safe answer:
      with hold_lease(session, resource, holder=me, ttl_seconds=60) as guard:
          for record in records:
              guard.heartbeat()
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
  hand-rolled lease has no fence, so a paused worker writes over its successor.
"""
