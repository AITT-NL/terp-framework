"""A module with no tables and no decision set: it takes the project's level."""

from terp.core import ModuleSpec, Policy

module = ModuleSpec(name="pricing", policy=Policy.default())
