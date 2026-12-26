"""One strict catalog for the modules and capabilities the app mounts."""

from __future__ import annotations

from terp.core import OperationCatalog, OperationCoverage

from terp.capabilities.access import ACCESS_OPERATIONS
from terp.capabilities.audit import AUDIT_OPERATIONS
from terp.capabilities.auth import AUTH_OPERATIONS
from terp.capabilities.files import FILES_OPERATIONS
from terp.capabilities.groups import GROUPS_OPERATIONS
from terp.capabilities.oidc import OIDC_OPERATIONS
from terp.capabilities.realtime import REALTIME_OPERATIONS
from terp.capabilities.tenancy import TENANCY_OPERATIONS
from terp.capabilities.users import USERS_OPERATIONS
from terp.capabilities.webhooks import WEBHOOKS_OPERATIONS

from control_plane.app_modules import authority

operation_catalog = OperationCatalog(
    operations=(
        *authority.operations,
        *ACCESS_OPERATIONS,
        *AUDIT_OPERATIONS,
        *AUTH_OPERATIONS,
        *FILES_OPERATIONS,
        *GROUPS_OPERATIONS,
        *OIDC_OPERATIONS,
        *REALTIME_OPERATIONS,
        *TENANCY_OPERATIONS,
        *USERS_OPERATIONS,
        *WEBHOOKS_OPERATIONS,
    ),
    # Phase 6.4 (ADR 0102): the worked reference for the destination default. Every
    # route this app mounts declares an operation (phase 5), so strict coverage
    # refuses nothing here -- the boot succeeding under it IS the proof phase 5 was
    # actually complete, not merely believed to be.
    coverage=OperationCoverage.STRICT,
)

__all__ = ["operation_catalog"]

# `leases` and `sync` are deliberately absent. Their operations used to be folded
# in on the reasoning that a superset costs nothing under OFF coverage — true of
# the CATALOG, and false of the IMPORT that fills it. Neither capability is
# installed in the production image, so the import raised ModuleNotFoundError
# before the app could serve a single request, and the container never became
# healthy. It ran fine in the workspace, where every package is installed.
#
# So this file lists what this app MOUNTS, and nothing else. Wiring one of them in
# means adding it here too, which is the moment you would be looking anyway.
