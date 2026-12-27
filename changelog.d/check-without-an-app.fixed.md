**`terp check` no longer says "app is clean" where there is no app.**
In `frontend/` or `tests/`, or one folder above the app, it found nothing wrong and ended green, so
you could believe the app was checked. It now ends red, names the folder it looked in, and says where
the app is when it finds one close by. A `--package` that is not there beside an app is red too.
`terp verify` does the same in its `architecture` check. The `json` and `check-report` formats answer
`"ok": false`, no evaluated rules, and the reason in `error`. A package without an app is checked as
before, and the answer now says that it looked at the folder itself. With `--package engine` the
answer says "engine is clean".
