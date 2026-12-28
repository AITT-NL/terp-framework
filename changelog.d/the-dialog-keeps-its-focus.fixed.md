**A `ConfirmDialog` no longer loses the focus of somebody who uses the keyboard or a screen reader.**
After a refused request the focus is on the button that was pressed, or on the field with the error
when the dialog has one. It was nowhere, because the button is switched off while the request runs.
When the dialog closes, the focus is back on the button of the row's menu that led to it, and that
also holds for a dialog that an app shows only while it asks. Somebody who moved the focus in the
meantime keeps it. The other menus of a `DataView`, such as the number of rows, now give the focus
back to their button too. An app changes nothing for this.
