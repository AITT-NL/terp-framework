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
generated client change when you make them again. A test that looks for the server's sentence on the screen,
or for "Request failed (HTTP 502)", finds these words instead. `useErrorMessage` now also gives words for a
request of `useTerpClient` that got no answer, where it gave `null`.
