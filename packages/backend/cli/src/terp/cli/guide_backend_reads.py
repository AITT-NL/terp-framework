"""What `terp guide testing` says about the checks `backend-reads` and `frontend-screens`."""

PARAGRAPH = """\
EVERY READ IS OPENED ONCE FOR YOU. `terp verify --only backend-reads` starts the app on a
scratch SQLite database, asks each GET operation as an administrator, saves two example
rows through each of your POST operations (the required fields, then every field) and
asks again. An error nobody handled is red, with a line of your code. A field whose
limits do not say what it takes needs an example, or its table stays empty:
      region: str = Field(max_length=2, schema_extra={"examples": ["NL"]})
  A read of another system is named, not opened: test it with a stand-in. When that system
  is away, answer with a declared error; an unhandled one is a 500 in production too.
  The check asks if a read opens, never if it is right. That stays your test's work.

EVERY SCREEN IS OPENED ONCE FOR YOU. `terp verify --profile full --only frontend-screens`
starts your frontend in its own Vitest, on that same app with its example rows, and opens
every route, the first row of the first list on each screen and every tab. Red are a
screen that throws, stays loading or shows an error, a request the API refuses as wrong,
a link or menu entry to an address no route opens, and a link with a value that the route
does not take (`params` in module.tsx). A refusal that can be right for the
administrator who looks, such as a 404, is named. If a browser has what a screen misses
here, give it a stand-in in frontend/vitest.setup.ts.
  Then it opens the app as somebody with the lowest role and presses the buttons on your
  pages. A write that the module's guard refuses, and a page this person may not open, are
  red: `terp guide frontend`, "What a person may not do is not offered".
"""
