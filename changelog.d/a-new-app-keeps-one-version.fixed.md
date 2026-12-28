**A new app keeps one Terp version when a patch release follows.** The template pinned
the backend exactly but let npm take any later patch of the `@terpjs/*` packages. An app
created from 0.55.0 after 0.55.1 came out started with a 0.55.1 frontend, and
`platform-install` was red from its first check. The template now pins both halves
exactly. An existing app with that red check: remove the `^` before each `@terpjs/*`
version in `frontend/package.json` and `conformance/package.json`, then run
`npm install` for both; the check now says so.
