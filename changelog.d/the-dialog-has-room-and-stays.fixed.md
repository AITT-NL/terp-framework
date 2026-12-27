**On a phone a `ConfirmDialog` has room beside it, and it stays open while its request runs.** It
touched both edges of the screen; it now keeps the same distance as the page. A long name without a
space and two long buttons stay inside it, also with large text. While the request ran, pressing
Escape a few times made the dialog vanish: the page behind it could not scroll any more, and a
refusal was shown in a dialog that nobody saw. A dialog with a field for a file also closed when
somebody left the file picker without a choice. Now it stays.
