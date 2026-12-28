# Release notes that wait for the next release

A pull request that changes something for a user of Terp adds its note here, as a file of its own.
Do not edit `CHANGELOG.md`: two pull requests that do so conflict, and two files do not.

Name the file `<short-name>.<type>.md`, for example `a-failed-screen-keeps-the-menu.fixed.md`. Use
lower-case letters, digits and hyphens in the short name. The type becomes the heading:

| Type | Use it for |
|---|---|
| `security` | a defect a deployment may have today |
| `added` | something new |
| `changed` | something that works in another way |
| `deprecated` | something that will go away |
| `removed` | something that is gone |
| `fixed` | something that now works as it should |
| `upgrade` | what an existing app must do, or may notice, when it upgrades |

The file holds one entry in Markdown. Start with a bold sentence that says what is different for the
reader, then say what they need to know. A list or a code block is fine. Leave out the "- " in front
and any heading: the release adds both. When a change needs two entries, write two files with the
same short name, for example `.changed.md` and `.upgrade.md`. Write a link as it must be in
`CHANGELOG.md`, so from the root of the repository.

This repository is public: never name an application built on Terp, its owner or its client.

`uv run pytest tests/architecture/test_release_notes.py` checks the files. At a release,
`uv run python tools/release_notes.py write <version>` puts them into `CHANGELOG.md` and removes
them ([docs/RELEASING.md](../docs/RELEASING.md)).
