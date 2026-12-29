**Tests with a database of their own no longer wait for the disk.**
`terp_module_db`, `terp_db_engine` and `terp_test_db_url` give each test an SQLite file that goes away
with it. SQLite waited on every commit until the disk confirmed the write; for these files it no longer
does. Six route tests that took 12 seconds on a cloud disk take 3, and `diff-mutation` gains most, because
it runs the tests once for each mutant. The database an app keeps its data in is written as before.
