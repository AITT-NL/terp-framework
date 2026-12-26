"""What each route of the tenancy modules does, in plain words (ADR 0102)."""

from __future__ import annotations

from terp.core import OperationDefinition

TENANTS_LIST = OperationDefinition(id="tenancy.list_tenants", label="List the tenants")
TENANTS_CREATE = OperationDefinition(id="tenancy.create_tenant", label="Open a new tenant")
TENANTS_MINE = OperationDefinition(id="tenancy.list_own_tenants", label="List the tenants you belong to")
TENANTS_GET = OperationDefinition(id="tenancy.get_tenant", label="View a tenant's details")
TENANTS_UPDATE = OperationDefinition(id="tenancy.update_tenant", label="Rename, close or open a tenant")
TENANTS_ADD_ADMINISTRATOR = OperationDefinition(
    id="tenancy.add_administrator", label="Make somebody the administrator of a tenant"
)
TENANTS_LEAVE = OperationDefinition(
    id="tenancy.leave_tenant", label="Stop being an administrator of a tenant yourself"
)
MEMBERS_LIST = OperationDefinition(id="tenancy_members.list_members", label="List who belongs to the tenant")
MEMBERS_ADD = OperationDefinition(id="tenancy_members.add_member", label="Add somebody to the tenant")
MEMBERS_UPDATE = OperationDefinition(
    id="tenancy_members.update_member", label="Change somebody's role in the tenant"
)
MEMBERS_REMOVE = OperationDefinition(id="tenancy_members.remove_member", label="Take somebody out of the tenant")

#: Every operation the two modules declare, in declaration order, for ``*TENANCY_OPERATIONS``
#: in an app's catalog (ADR 0126).
TENANCY_OPERATIONS: tuple[OperationDefinition, ...] = (
    TENANTS_LIST,
    TENANTS_CREATE,
    TENANTS_MINE,
    TENANTS_GET,
    TENANTS_UPDATE,
    TENANTS_ADD_ADMINISTRATOR,
    TENANTS_LEAVE,
    MEMBERS_LIST,
    MEMBERS_ADD,
    MEMBERS_UPDATE,
    MEMBERS_REMOVE,
)

__all__ = [
    "MEMBERS_ADD",
    "MEMBERS_LIST",
    "MEMBERS_REMOVE",
    "MEMBERS_UPDATE",
    "TENANCY_OPERATIONS",
    "TENANTS_ADD_ADMINISTRATOR",
    "TENANTS_CREATE",
    "TENANTS_GET",
    "TENANTS_LEAVE",
    "TENANTS_LIST",
    "TENANTS_MINE",
    "TENANTS_UPDATE",
]
