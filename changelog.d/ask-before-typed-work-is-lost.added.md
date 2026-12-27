**A form page can ask before typed work is lost.** Give `FormPage` two new props: `unsaved`, whether
something is not saved, and `saving`, whether a save is running. When somebody then presses a menu
entry, a crumb or Cancel, or goes back in the browser, the page asks: "Leave without saving?"
Staying is the first choice, and keeps what was typed. Closing or reloading the tab gets the
browser's own question. Nothing is asked after a good save, when only the search part of the address
changes, on signing out, or when the framework starts the app again in another tenant.
`useCreateDraft` now returns `unsaved` for it. The pages that create a user, a group, a tenant and a
member ask as well. They are a `FormPage` now, so their title and buttons are as wide as the fields,
and the fields stand on a card.
