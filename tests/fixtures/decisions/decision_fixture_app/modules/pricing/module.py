"""A module with no tables and no decision set: it takes the project's level.

Its name is not its directory's, as a hand-written module's need not be.
"""

from terp.core import ModuleSpec, Policy

module = ModuleSpec(name="price_list", policy=Policy.default())
