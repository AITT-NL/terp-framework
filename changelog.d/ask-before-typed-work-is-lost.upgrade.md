**Turn the question on for each form page, and add four texts to a language of your own.** No page of
your app asks until you say what is not saved:

- with `useCreateDraft`: `const { draft, setDraft, unsaved, submitting, submit } = useCreateDraft(...)`
  and `<FormPage unsaved={unsaved} saving={submitting} ...>`;
- with `useVersionedEditor`: `<FormPage unsaved={editor.dirty} saving={editor.saving} ...>`;
- with state of your own: two booleans, for example `unsaved={name !== ""} saving={saving}`. Always
  give both, and go to the next page while `saving` is still true or in the step that ends it, also
  from an effect on that step. With `unsaved` alone the question also comes after a good save.

An app with a language other than English and Dutch adds these keys to its catalog of framework
texts. Until then `frontend-boundaries` is red and the app does not start: `unsavedTitle` ("Leave
without saving?"), `unsavedDescription` ("What you entered on this page will be lost."),
`unsavedLeave` ("Leave") and `unsavedStay` ("Stay on this page"). A test that types on one of the
four administration pages and then leaves has to press "Leave".
