from terp.core import SIGNED_IN, ModuleSpec, Policy

spec = ModuleSpec(
    name="notes",
    router=router,
    policy=Policy(write=SIGNED_IN),
)
