Projects with independent suites on a dedicated four-CPU Linux worker can
opt into paired tests and, separately, paired mutation checks in `terp verify`.
See [ADR 0285](docs/decisions/0285-independent-test-suites-can-share-four-cpus.md)
for prerequisites and rollback. Existing projects keep their scheduling.
