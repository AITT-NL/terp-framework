**Large frontend changes can run their mutation check across CI jobs.**
Use `terp frontend-mutation --part` for each job and `--collect` to check the complete
set of results. Each changed file stays in one job. Require every job to pass and
use receipts from the same CI attempt. See `terp guide testing` for the setup.
