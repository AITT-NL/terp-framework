**A refusal on the packaged screens is in the language of the app.** A Dutch administration showed the
server's English sentence when somebody chose a weak password, gave a new user an address that another
account has, took the last administrator away, or deactivated their own account. So did the sign-in of an
account with a role that the app does not have, and an app that shows why the server refused an upload or a
download. All of these have words now, in English and Dutch. A weak password is explained with the
numbers of the app's own `PasswordPolicy`: "Use at least 12 characters." For that, the answer
`weak_password` lists each reason in `details`, and a reason can carry its number in the new field `limit`,
which `ErrorDetail` in `terp.core` has too. `ApiError` keeps them in `reasons`. An older server without
them still has its sentence shown, and so has a check of your own that raises `WeakPasswordError` without
`details` or a `PasswordPolicy` that adds a rule of its own. Words that an app gives to a code with `ErrorMessagesProvider` still win.

**The same goes for a request that the app did not answer.** While a server restarted, or without a
connection, a page said "Request failed (HTTP 502)" or "Failed to fetch". It now says that the application
cannot reach its server, also when the connection breaks halfway a download. The sign-in says so too, where
it asked to check the credentials. This works for each request of `useTerpClient`, on every screen that uses
`ErrorState`, `ResourceList` or `useErrorMessage`.
