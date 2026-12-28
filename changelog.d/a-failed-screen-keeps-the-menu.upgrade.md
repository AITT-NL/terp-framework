**An app with a language of its own adds three texts.** The page that stands in the place of a failed
screen has the keys `pageFailedTitle` ("This page could not be shown."), `pageFailedDescription`
("Reload the page to try again. If this keeps happening, ask an administrator for help.") and
`reloadPage` ("Reload the page"). English and Dutch are there. Any other catalog of `TerpStrings` must
have them: the lint names what is missing, and the app does not start without it.
