"""What `terp guide testing` says about the check `backend-reads`."""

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
"""
