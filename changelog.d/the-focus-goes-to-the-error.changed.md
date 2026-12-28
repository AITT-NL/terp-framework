**After a refused save the focus is on the first field with an error.** The error stood at the
field, but the focus was nowhere, because the button is switched off while it saves, or it stayed in
the field where somebody pressed Enter. Now the field that has to be corrected has it, and the page
scrolls there when its label or its error is out of sight or under a bar that stays in place. When
no field is named, the button that was pressed has the focus again, and the page stays where it is.
Somebody who types, opens a list or goes elsewhere while it saves is left alone. It holds for each
form in a `Stack as="form"`, for the sign-in page and for the short form of `ResourceList`, with
every kind of field: in a group of choices the chosen one, or the first, gets the focus, also in a
`ConfirmDialog`, and the list of a `Combobox` stays closed then, so that it does not lie over the
error. A `FileUpload` in a `Field` now tells a screen reader about its hint and its error.
