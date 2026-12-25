"""What `terp guide testing` says about the check `backend-calls`."""

PARAGRAPH = """\
A CALL THAT CANNOT WORK IS FOUND FOR YOU. `terp verify --only backend-calls` is red for a call
that leaves out an argument, passes one too many, names one the function does not have, or
gives one twice. Such a line raises a TypeError each time it runs. A folder `tests` is not
judged.
  IT DOES NOT FIND a wrong type of argument, a schema made without a required field, a
  wrong call to a function behind a decorator such as @contextmanager, or a call on a
  value of type Any. A green check is not "the types are right": test what the line does.
  A comment `# ty: ignore` that could hide such a call is red, and so is `no_type_check`.
  If the check is wrong about a call that works, write `cast(Any, function)(...)` with
  `from typing import Any, cast`: a reader sees it. ty is a dev dependency
  (`uv add --dev "ty>=1.5.0,<1.6"`), and your own [tool.ty] has no effect on the check.
"""
