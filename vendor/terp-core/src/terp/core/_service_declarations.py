"""Which class-level service declarations some base reads, and which no base does."""

# Every class-level declaration name any service base has claimed to consume (see
# ``BaseService.consumes_declarations``). A declaration is only meaningful because
# some base *reads* it; this set is what lets the kernel tell a live declaration
# from an inert one without knowing what any capability's declaration means.
_CONSUMED_DECLARATIONS: set[str] = set()


def inert_declarations(service: type) -> list[str]:
    """Declaration names *service* sets that no base in its MRO reads.

    ``__init_subclass__`` refuses this at class definition, but only against the bases
    imported so far — and the failure it guards is precisely "never imported the base",
    so a module that skips the capability entirely can define its class before anything
    claims the name. ``create_app`` re-runs the same question once every capability is
    loaded, which is the first moment the answer is complete.
    """
    consumed = {
        name
        for klass in service.__mro__
        for name in getattr(klass, "consumes_declarations", ())
    }
    declared = {name for klass in service.__mro__ for name in vars(klass)}
    return sorted(declared & _CONSUMED_DECLARATIONS - consumed)
