**Every release now sorts its notes under headings.** Some releases had one list without headings.
From this release on, each note stands under Security, Added, Changed, Deprecated, Removed, Fixed or
Upgrade notes, so `terp guide changelog --since <your version>` can always show Security and Upgrade
notes first. A contributor writes a note as a file in `changelog.d` and not in `CHANGELOG.md`
(ADR 0286).
