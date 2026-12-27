**An app with a language of its own adds ten texts.** English and Dutch are there. Any other catalog of
`TerpStrings` must have these keys: the lint names what is missing, and the app does not start without it.

- `errorCodeLastAdminProtected`: "This is the last active administrator. Make somebody else an administrator first."
- `errorCodeOwnAccount`: "You cannot do this to your own account. Ask another administrator."
- `errorCodeAddressTaken`: "Another account already has this email address. Use a different one."
- `errorCodeUndeclaredRole`: "This account has a role that this app does not have. Ask an administrator to give it another role."
- `errorCodeFileTypeNotAllowed`: "This kind of file is not allowed here. Choose another file."
- `errorCodeFileContentMismatch`: "The content of this file does not match its type. Choose another file."
- `errorCodeFileQuarantined`: "The malware scan rejected this file, so it cannot be downloaded."
- `passwordTooShort`: "Use at least {limit} characters."
- `passwordTooSimple`: "Use at least {limit} of these kinds of characters: lowercase letters, uppercase letters, digits and symbols."
- `passwordTooCommon`: "Choose a password that is harder to guess, without common words."

The API document has one optional field more, `limit` in `TerpErrorReason`, so `openapi.json` and the
generated client change when you make them again. A test finds these words instead when it looks for the
server's sentence on the screen, for "Request failed (HTTP 502)" or "Failed to fetch", or for "Check your
credentials" after a sign-in that failed because of the server.

`useErrorMessage` gave `null` for a failed request without the `detail` or `code` of the platform. It now
gives words there. That is right for a proxy or a lost connection, but it is also so for a route of your own
that answers 409 with nothing in it, or with a body of its own. Does a screen of yours have words of its own
for that, as in `messageForCode(error) ?? "This order is already paid"`? They are no longer reached. Look at
`error.status` first, or let the route raise an `AppError` with a `code`.
