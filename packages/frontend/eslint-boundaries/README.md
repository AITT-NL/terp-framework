# Migrating translation keys

The `locale-catalogs-complete` rule expects a translation in `src/modules/notes/` to
start with `notes.`. From the application's frontend directory, preview the changes.

```sh
npx terp-migrate-locale-keys
```

Review the file names, lines and proposed keys. The command recognizes literal
`{ id, message }` objects and `<Trans id="…" message="…" />` elements in authored
source. It preserves the message and inserts the module prefix at the start of
the id. For example, `title` in the notes module becomes `notes.title`.

Apply the changes and check the result.

```sh
npx terp-migrate-locale-keys --apply
npm run lint
```

The command moves existing translations and `allowIdentical` entries in `i18n.json`.
A key used in more than one module gets one copy per module. A static descriptor
outside the modules keeps the old key in use. Conflicting translations, duplicate
catalog keys and spreads that can override a literal stop the plan before any files
change. So does a text without a translation whose new key already has one in the
catalog, because that entry belongs to an older text. Resolve those entries and rerun
the preview.

The command stages replacements beside each file and checks for concurrent edits.
If a write fails it tries to restore each file already changed. If that fails too,
the error gives the location of each saved original for manual recovery.

Review dynamic lookups, test assertions, snapshots and code outside `src/` separately.
For example, a test expecting `[title] Title` may now need `[notes.title] Title`.
Run the frontend tests and supply any missing translations. The command leaves the
generated client in `src/api/` alone.
