**Remove code of your own that moves the focus to a field after a refused save.** Look for
`.focus()` in a submit handler, or in an effect that follows the errors. Such code keeps working,
with one exception: a submit handler that puts the focus on the field in which somebody pressed
Enter. The focus is there already, so the form does not notice, and moves it to the first field with
an error. To keep it on that field, give it the focus in an effect that follows the errors: that
comes later and wins. An app without such code changes nothing, as long as the field gets its
`error` (or `aria-invalid`). The form knows best that a save has ended when `onSubmit` is an `async`
function that waits for it, and when the button is switched off meanwhile (`loading` or `disabled`).
An `async` function that does not wait for the save tells the form that it has ended at once: an
answer that comes later may then move nothing, also when the button is switched off.
A test that expects the focus on the button, or on nothing, after a refused save now finds it on the
field. A button of your own that saves in its `onClick`, without the form, gets none of this: make
it `type="submit"`.
