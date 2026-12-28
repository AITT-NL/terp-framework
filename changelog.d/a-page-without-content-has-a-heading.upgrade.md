**A test that finds these pages by their text may find more now.** The page without access has an `h1`, and
its sentence is in an alert. `RequireAuth` shows an `h1` and the button "Reload the page" when the server
does not answer. A `Page` with an `error` and `title={null}` has the heading "Something went wrong" instead
of "Loading...", where it never had a name. A browser test that takes any first heading as the sign that its
page is there should ask for that heading by name. `loginHeading()` of `@terpjs/conformance` finds only the
heading above the sign-in form, so no longer the page that asks in which tenant somebody works. No new texts: `TerpStrings` already had all of these.
