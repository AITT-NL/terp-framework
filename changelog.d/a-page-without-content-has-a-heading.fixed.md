**A page that has nothing to show has a heading, and says what is wrong.** Three places were left bare:

- An address that you have no access to showed one loose line beside the menu. It is a page now, with the
  heading "Something went wrong", a title in the tab and the focus on its heading. It says the same
  whatever is at that address. An app's own `unauthorized` view is still used.
- A record that could not be read kept a heading that was loading for ever, so a screen reader said
  "Loading..." above the error. The heading and the tab now have the name that the trail knows, and else
  "Something went wrong". An ancestor in the trail without a name is left out. When the record is read after all,
  its own name is back. When the error takes away the button that was pressed, the heading has the focus.
- An app that could not reach its server showed a box across the whole window, without a heading or anything to
  press. It now has the frame of the sign-in page, a heading, a title in the tab and a button that loads the page
  again. An app's own `unreachable` content is still used.
