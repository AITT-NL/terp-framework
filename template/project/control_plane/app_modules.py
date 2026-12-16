"""App-owned registration. Only these control-plane files supply authority."""

from terp.core import ModuleAuthority


authority = ModuleAuthority.from_modules(
)
