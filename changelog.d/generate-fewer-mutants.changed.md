**Python mutation checks spend less time preparing small edits in large files.**
`diff-mutation` now builds copies of a function only for expressions that could
reach an edited line. It still checks multiline expressions that start above
the edit and reports mutations that no test covers. Mutation numbers within
a function can change.
