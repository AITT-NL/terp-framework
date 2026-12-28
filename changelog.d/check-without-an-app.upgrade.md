**A `terp check` that was green without checking an app can turn red.** Look at the scripts and CI
steps that run it outside the folder with your `app/`, also at the top of a repository that has its
app in `backend/app`. Run it in the folder that holds `app/`, or name that folder with `--root`. When
you check a second package beside the app, name the package as well: write `terp check --package engine`
where you had `terp check --root engine`. The same holds for a package with an app one folder down,
such as `example/app`. An `app/` folder without any Python in it is red too, and so is `--root tests`
or `--root migrations`, which most rules do not read. In a project without an `app/` of its own,
`terp verify` now reads `[tool.terp.arch]` from that project's `pyproject.toml`, as `terp check` does,
so it can report findings in the folders you list there.
