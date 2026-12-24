# 0261 — A test run hashes each password once

- **Status:** Proposed on 2026-12-24. Accepted when it is merged. Held by
  `tests/architecture/test_passwords_hashed_once.py`.
- **Date:** 2026-12-24.
- **Relates:** [ADR 0163](0163-a-test-suite-signs-with-a-key-nobody-wrote-down.md), the same kind of
  fixture for the signing key;
  [ADR 0250](0250-password-checks-take-turns-and-wait-before-they-take-anything.md), which limits how
  many password hashes a process computes at once;
  [ADR 0091](0091-runtime-isolation-ships-with-the-platform.md), the pytest plugin both stand in.

## Context

Argon2 is slow on purpose, so that a stolen hash is expensive to guess. One hash or one check takes
0.1 to 0.2 second of processor time and 64 MiB. A test that makes an account with a password, or signs
in, pays that every time, and a suite uses the same two or three passwords in all its tests.

## Decision

1. **In a test session the real hasher is asked once for each question.** The hash of a password, and
   the check of a password against a stored hash, are remembered for as long as the session lasts,
   in each test process. The check that is made for an unknown account is one of them.
2. **Every answer is the real hasher's own.** Same function, same parameters. A hash that a test
   stores is one that a deployment makes and accepts. **The platform never makes a hash that is
   weaker than production's**, in a test or anywhere else.
3. **Only the pytest plugin does it.** `terp.core.testing` has the fixture
   `terp_passwords_hashed_once`, for every session, without a line in `conftest.py`. The auth
   capability supplies what it opens, `asked_once_for_tests` in `hashing.py`, as an entry point in the
   group `terp.testing`. So core names no capability, and a project without the auth capability
   notices nothing. There is no setting and no environment variable. An app that is served makes a
   new hash every time, also on a developer's machine.
4. **In a production process it does nothing, also when it is called.** While it is open, plain
   passwords stay in the memory of the process. That is acceptable for the passwords of tests: they
   are written in the test files, and the process ends with the run. It is acceptable nowhere else.
5. **When the session ends, the real hasher is back.**
6. **A suite turns it off** with a session fixture of the same name, in a `conftest.py` at the root
   of the project. A new project has two test folders, `tests` and `app/tests`, and a `conftest.py`
   in one of them does not reach the other.
7. **A checksum of everything stored makes the session forget the hashes.** `terp guide testing` tells
   an app to prove that a second seed run writes nothing: `seed_checksum(engine, generated=True)` is
   equal before and after it. A seed that hashes a password again on every run must fail that test.
   With the hash of the first run it would store the same row again, and the test would be green over
   a seed that writes on every boot. So the block hands the fixture what forgets the hashes, and
   `seed_checksum` calls it when it is asked for `generated=True`. The checks stay remembered.

## Consequences

- The Framework's own 29 test files that hash a password or sign in took 110 CPU-seconds in one
  process, and take 49 now (median of three rounds, SQLite). An app gains 0.1 to 0.2 second for each
  hash or check that is not repeated.
- Most small apps gain nothing, because their tests make an account without a password.
- Two hashes of one password are equal within a run. A test that expects two different ones fails, and
  its suite turns the fixture off.
- For the same reason a second write of one password leaves its row as it is, and SQLAlchemy sends
  nothing. `seed_checksum(generated=True)` sees such a write, by point 7. A test that compares the
  stored hash itself, or waits for the refusal of a write that was not declared, does not see it
  while the hash is kept. It takes that checksum in between, or its suite turns the fixture off.
- A hash that is made while the test files are collected is made before the session starts. It is
  a normal hash, and its first check in the session costs what it did.
- Two threads that ask the same thing at the same moment may both run the hasher. Both answers are
  right, and one is kept.
- The start of a session takes a few milliseconds more, to look for the entry point. In a suite that
  does not use the auth capability but has it installed, importing it takes less than 0.1 second.

## Alternatives considered

- **A cheap hash for test accounts**, Argon2 with its least memory. It would save little more than
  this does, because here each different password costs one real hash and one real check in a run.
  Against that:
  - production would have to recognise such a hash and refuse it, for ever, also in a database that
    was copied or seeded;
  - an app that runs in another process would refuse the accounts a test made;
  - `seed_checksum` compares the parameters inside a hash, so it would give another answer in a test
    than outside one.
- **A setting for the hasher's cost.** A setting can be wrong in production.
- **A `pytest11` entry point in the auth package.** Pytest would import the package before coverage
  starts, and its lines would read as missed.
- **A fixture that a suite asks for.** The suites that need it are written by people and agents who do
  not know that it exists. ADR 0163 chose the same for the same reason.
- **A cheaper `create_app`.** `terp_app` already builds the app once in a worker. `terp guide testing`
  now says what an existing suite changes to use it.
