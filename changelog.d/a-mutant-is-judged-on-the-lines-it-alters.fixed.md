**`diff-mutation` no longer blames an app for lines it did not write.** One argument added
to a call of several lines made the check ask about every argument in it. An app that
adds `permission_enforcer=enforce_permission` to `create_app(...)` in `app/main.py` got ten
findings on the template's own lines. The check now asks only about mutants that alter a line
the change wrote, and names that line in the report. Nothing to do in an app; tests written
only to answer such a finding may stay or go.
