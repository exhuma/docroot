"""Namespace management routes.

Provides CRUD operations for namespaces, ACL management, and
namespace listing. Only the namespace creator may delete a namespace.
"""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException

from app.acl import AclCache
from app.auth import AuthContext, get_auth, get_optional_auth
from app.dependencies import (
    get_acl,
    get_storage,
    require_admin,
    require_browse,
)
from app.schemas import (
    AclFlagsIn,
    AclOut,
    AclRoleIn,
    AclRoleOut,
    NamespaceIn,
    NamespaceOut,
    PermissionsOut,
)
from app.slugify import slugify
from app.storage import FilesystemStorage, NamespaceExists, NamespaceNotFound

router = APIRouter(prefix="/api/namespaces", tags=["namespaces"])


def _permissions(
    acl: AclCache,
    acl_data: dict[str, object],
    auth: AuthContext | None,
) -> PermissionsOut:
    """Return what *auth* may do in the namespace with *acl_data*.

    :param acl: ACL cache instance.
    :param acl_data: Parsed namespace ACL.
    :param auth: Optional authenticated principal.
    :returns: The caller's permissions.
    """
    roles = auth.roles if auth else []
    subject = auth.subject if auth else ""
    return PermissionsOut(
        read=acl.can_read(acl_data, roles, subject),
        write=auth is not None and acl.can_write(acl_data, roles, subject),
        admin=auth is not None and acl.can_admin(acl_data, roles, subject),
    )


@router.get("", response_model=list[NamespaceOut])
async def list_namespaces(
    auth: Annotated[AuthContext | None, Depends(get_optional_auth)] = None,
    storage: FilesystemStorage = Depends(get_storage),
    acl: AclCache = Depends(get_acl),
) -> list[NamespaceOut]:
    """List all namespaces visible to the caller.

    Returns only namespaces that are either publicly readable or
    readable by the caller's roles.  Unauthenticated callers
    receive only publicly readable namespaces.

    ---

    :param auth: Optional authenticated principal (injected).
    :param storage: Storage instance (injected).
    :param acl: ACL cache instance (injected).
    :returns: List of namespace objects.
    """
    roles = auth.roles if auth else []
    subject = auth.subject if auth else ""
    result: list[NamespaceOut] = []
    for name in storage.list_namespaces():
        ns_dir = storage.namespace_dir(name)
        acl_data = acl.get(ns_dir)
        if acl.can_browse(acl_data, roles, subject):
            meta = storage.get_namespace_meta(name)
            access = meta.get("access", {})
            public_read = (
                bool(access.get("public_read", False))
                if isinstance(access, dict)
                else False
            )
            browsable = (
                bool(access.get("browsable", True))
                if isinstance(access, dict)
                else True
            )
            versioning = str(meta.get("versioning", ""))
            creator = str(meta.get("creator", ""))
            creator_display_name = str(meta.get("creator_display_name", ""))
            display_name = str(meta.get("display_name", ""))
            result.append(
                NamespaceOut(
                    name=name,
                    display_name=display_name,
                    public_read=public_read,
                    browsable=browsable,
                    versioning=versioning,
                    creator=creator,
                    creator_display_name=creator_display_name,
                    permissions=_permissions(acl, acl_data, auth),
                )
            )
    return result


@router.post("", status_code=201, response_model=NamespaceOut)
async def create_namespace(
    body: NamespaceIn,
    auth: AuthContext = Depends(get_auth),
    storage: FilesystemStorage = Depends(get_storage),
) -> NamespaceOut:
    """Create a new namespace.

    The authenticated caller becomes the namespace creator and is
    automatically granted read, write and admin regardless of
    the supplied ``roles`` list.

    ---

    :param body: Namespace creation request.
    :param auth: Authenticated principal (required, injected).
    :param storage: Storage instance (injected).
    :returns: Created namespace object.
    :raises 409: If a namespace with the same slug exists.
    """
    roles = [
        {"role": r.role, "read": r.read, "write": r.write, "admin": r.admin}
        for r in body.roles
    ]
    slug = slugify(body.name)
    if not slug:
        raise HTTPException(
            status_code=400,
            detail=(
                "Name must contain at least one alphanumeric character "
                "so that a valid slug can be derived."
            ),
        )
    try:
        storage.create_namespace(
            slug,
            creator=auth.subject,
            public_read=body.public_read,
            roles=roles,
            versioning=body.versioning,
            browsable=body.browsable,
            creator_display_name=auth.display_name,
            display_name=body.name,
        )
    except NamespaceExists:
        raise HTTPException(
            status_code=409,
            detail=f"A namespace named '{slug}' already exists",
        )
    return NamespaceOut(
        name=slug,
        display_name=body.name,
        public_read=body.public_read,
        browsable=body.browsable,
        versioning=body.versioning,
        creator=auth.subject,
        creator_display_name=auth.display_name,
        permissions=PermissionsOut(read=True, write=True, admin=True),
    )


@router.get("/{namespace}/permissions", response_model=PermissionsOut)
async def get_namespace_permissions(
    namespace: str,
    auth: Annotated[AuthContext | None, Depends(get_optional_auth)] = None,
    storage: FilesystemStorage = Depends(get_storage),
    acl: AclCache = Depends(get_acl),
) -> PermissionsOut:
    """Return what the caller may do in a namespace.

    The UI uses this to offer only the actions that will succeed.
    Visible to anyone who may list the namespace.

    ---

    :param namespace: Namespace name (path parameter).
    :param auth: Optional authenticated principal (injected).
    :param storage: Storage instance (injected).
    :param acl: ACL cache instance (injected).
    :returns: The caller's read, write and admin permissions.
    :raises 404: If the namespace does not exist.
    :raises 401: If anonymous and the namespace is not listable.
    :raises 403: If the caller may not list the namespace.
    """
    if not storage.namespace_exists(namespace):
        raise HTTPException(status_code=404, detail="Namespace not found")
    require_browse(namespace, storage, acl, auth)
    return _permissions(acl, acl.get(storage.namespace_dir(namespace)), auth)


@router.delete("/{namespace}", status_code=204)
async def delete_namespace(
    namespace: str,
    auth: AuthContext = Depends(get_auth),
    storage: FilesystemStorage = Depends(get_storage),
    acl: AclCache = Depends(get_acl),
) -> None:
    """Delete a namespace and all its contents.

    Only the namespace creator may delete a namespace.

    ---

    :param namespace: Namespace name (path parameter).
    :param auth: Authenticated principal (required, injected).
    :param storage: Storage instance (injected).
    :param acl: ACL cache instance (injected).
    :raises 404: If the namespace does not exist.
    :raises 403: If the caller is not the namespace creator.
    """
    if not storage.namespace_exists(namespace):
        raise HTTPException(status_code=404, detail="Namespace not found")
    ns_dir = storage.namespace_dir(namespace)
    creator = acl.get_creator(ns_dir)
    if creator and auth.subject != creator:
        raise HTTPException(
            status_code=403,
            detail="Only the namespace creator may delete it",
        )
    try:
        storage.delete_namespace(namespace)
    except NamespaceNotFound:
        raise HTTPException(status_code=404, detail="Namespace not found")


@router.put("/{namespace}/acl/roles/{role}", status_code=204)
async def upsert_namespace_role(
    namespace: str,
    role: str,
    body: AclRoleIn,
    auth: AuthContext = Depends(get_auth),
    storage: FilesystemStorage = Depends(get_storage),
    acl: AclCache = Depends(get_acl),
) -> None:
    """Add or update a role in the namespace ACL.

    Requires admin permission on the namespace.

    ---

    :param namespace: Namespace name (path parameter).
    :param role: Role name to add or update (path parameter).
    :param body: Read, write and admin permission flags.
    :param auth: Authenticated principal (required, injected).
    :param storage: Storage instance (injected).
    :param acl: ACL cache instance (injected).
    :raises 404: If the namespace does not exist.
    :raises 403: If the caller lacks admin permission.
    """
    if not storage.namespace_exists(namespace):
        raise HTTPException(status_code=404, detail="Namespace not found")
    require_admin(namespace, storage, acl, auth)
    try:
        storage.update_namespace_acl(namespace, role, body.read, body.write, body.admin)
    except NamespaceNotFound:
        raise HTTPException(status_code=404, detail="Namespace not found")


@router.delete("/{namespace}/acl/roles/{role}", status_code=204)
async def remove_namespace_role(
    namespace: str,
    role: str,
    auth: AuthContext = Depends(get_auth),
    storage: FilesystemStorage = Depends(get_storage),
    acl: AclCache = Depends(get_acl),
) -> None:
    """Remove a role from the namespace ACL.

    Requires admin permission on the namespace.

    ---

    :param namespace: Namespace name (path parameter).
    :param role: Role name to remove (path parameter).
    :param auth: Authenticated principal (required, injected).
    :param storage: Storage instance (injected).
    :param acl: ACL cache instance (injected).
    :raises 404: If the namespace does not exist.
    :raises 403: If the caller lacks admin permission.
    """
    if not storage.namespace_exists(namespace):
        raise HTTPException(status_code=404, detail="Namespace not found")
    require_admin(namespace, storage, acl, auth)
    try:
        storage.remove_namespace_role(namespace, role)
    except NamespaceNotFound:
        raise HTTPException(status_code=404, detail="Namespace not found")


@router.get("/{namespace}/acl", response_model=AclOut)
async def get_namespace_acl(
    namespace: str,
    auth: AuthContext = Depends(get_auth),
    storage: FilesystemStorage = Depends(get_storage),
    acl: AclCache = Depends(get_acl),
) -> AclOut:
    """Return the ACL for a namespace.

    Requires admin permission on the namespace.  Only principals
    that can already modify the ACL may read it, preventing
    role enumeration by other users.

    ---

    :param namespace: Namespace name (path parameter).
    :param auth: Authenticated principal (required, injected).
    :param storage: Storage instance (injected).
    :param acl: ACL cache instance (injected).
    :returns: Current ACL data including all role entries.
    :raises 404: If the namespace does not exist.
    :raises 401: If the caller is not authenticated.
    :raises 403: If the caller lacks admin permission.
    """
    if not storage.namespace_exists(namespace):
        raise HTTPException(status_code=404, detail="Namespace not found")
    require_admin(namespace, storage, acl, auth)
    meta = storage.get_namespace_meta(namespace)
    access = meta.get("access", {})
    if not isinstance(access, dict):
        access = {}
    public_read = bool(access.get("public_read", False))
    browsable = bool(access.get("browsable", True))
    roles = [
        AclRoleOut(
            role=str(e.get("role", "")),
            read=bool(e.get("read", False)),
            write=bool(e.get("write", False)),
            admin=bool(e.get("admin", False)),
        )
        for e in access.get("roles", [])
        if isinstance(e, dict)
    ]
    return AclOut(
        public_read=public_read,
        browsable=browsable,
        roles=roles,
    )


@router.patch("/{namespace}/acl", status_code=204)
async def update_namespace_acl_flags(
    namespace: str,
    body: AclFlagsIn,
    auth: AuthContext = Depends(get_auth),
    storage: FilesystemStorage = Depends(get_storage),
    acl: AclCache = Depends(get_acl),
) -> None:
    """Update the public_read and browsable flags for a namespace.

    Requires admin permission on the namespace.

    ---

    :param namespace: Namespace name (path parameter).
    :param body: New flag values.
    :param auth: Authenticated principal (required, injected).
    :param storage: Storage instance (injected).
    :param acl: ACL cache instance (injected).
    :raises 404: If the namespace does not exist.
    :raises 403: If the caller lacks admin permission.
    """
    if not storage.namespace_exists(namespace):
        raise HTTPException(status_code=404, detail="Namespace not found")
    require_admin(namespace, storage, acl, auth)
    try:
        storage.update_namespace_flags(namespace, body.public_read, body.browsable)
    except NamespaceNotFound:
        raise HTTPException(status_code=404, detail="Namespace not found")


@router.patch("/{namespace}/owner", status_code=204)
async def transfer_namespace_owner(
    namespace: str,
    auth: AuthContext = Depends(get_auth),
    storage: FilesystemStorage = Depends(get_storage),
    acl: AclCache = Depends(get_acl),
) -> None:
    """Transfer namespace ownership to the authenticated caller.

    Any principal with admin permission on the namespace (including
    the current creator) may take ownership.  After this call, the caller
    becomes the new creator and inherits all creator privileges.

    ---

    :param namespace: Namespace name (path parameter).
    :param auth: Authenticated principal (required, injected).
    :param storage: Storage instance (injected).
    :param acl: ACL cache instance (injected).
    :raises 404: If the namespace does not exist.
    :raises 403: If the caller lacks admin permission.
    """
    if not storage.namespace_exists(namespace):
        raise HTTPException(status_code=404, detail="Namespace not found")
    require_admin(namespace, storage, acl, auth)
    try:
        storage.transfer_ownership(
            namespace,
            auth.subject,
            new_owner_display_name=auth.display_name,
        )
    except NamespaceNotFound:
        raise HTTPException(status_code=404, detail="Namespace not found")
