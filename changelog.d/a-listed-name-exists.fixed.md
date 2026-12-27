**`CurrentUserResolver` can be imported from `terp.capabilities.auth` again.** The package went on
listing the name, but since 0.55.0 importing it gave an `ImportError`. CI now refuses a package
that lists a name it does not have.
