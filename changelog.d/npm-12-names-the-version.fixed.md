**`terp maintenance` compares the `@terpjs/*` packages again under npm 12.** npm 12 answers
`npm view <package> version --json` with a list of one version, where older versions of npm answer
the version itself. The report took that for no answer. It listed the npm registry as a source that
could not be read, and never said that a newer set of front-end packages is there.
