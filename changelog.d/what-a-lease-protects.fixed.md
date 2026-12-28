**`terp guide leases` says what a lease protects, and shows a last save that is safe.** The guide,
`AGENTS.md` and the docstrings said that a worker which lost its lease cannot write over its
successor. That is true for the lease itself, not for your own rows: a worker that stalls after
its last heartbeat could still save. The guide now prints a run that calls `renew_lease` in the
`write_transaction` that saves, and stops with `LeaseLostError` when the lease is gone. A second
example does the same by epoch, for a lease that was taken earlier. A job whose handler takes
the lease itself and saves on `ctx.session` was safe and stays so. Nothing about a lease works
differently. If your app saves leased work outside such a job, for example in a script, a worker
of its own or a route that stores a worker's result, look at that code: without this step a
worker that was replaced can still save.
