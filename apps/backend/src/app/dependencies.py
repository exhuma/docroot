"""Shared FastAPI dependency callables.

Centralises storage, ACL, and authorisation dependencies so that
route modules stay thin and avoid repeating the same logic.
"""

from functools import lru_cache
from typing import NoReturn

from fastapi import HTTPException

from app.acl import AclCache
from app.auth import AuthContext, unauthenticated_detail
from app.logging import get_logger
from app.settings import get_settings
from app.storage import FilesystemStorage

_log = get_logger(__name__)


@lru_cache(maxsize=1)
def get_storage(
    data_root: str = "",
) -> FilesystemStorage:
    """Return the singleton :class:`FilesystemStorage` instance.

    :param data_root: Override the data root path. When empty the
        value is taken from application settings.
    :returns: Shared storage instance.
    """
    if data_root:
        return FilesystemStorage(data_root=data_root)
    settings = get_settings()
    return FilesystemStorage(data_root=settings.data_root)


@lru_cache(maxsize=1)
def get_acl() -> AclCache:
    """Return the singleton :class:`AclCache` instance.

    :returns: Shared ACL cache instance.
    """
    return AclCache()


def require_read(
    namespace: str,
    storage: FilesystemStorage,
    acl: AclCache,
    auth: AuthContext | None,
) -> None:
    """Assert that the caller has read access to *namespace*.

    :param namespace: Namespace name.
    :param storage: Storage instance.
    :param acl: ACL cache instance.
    :param auth: Optional authenticated principal.
    :raises HTTPException: 401 if unauthenticated and access
        denied; 403 if authenticated but access denied.
    """
    ns_dir = storage.namespace_dir(namespace)
    acl_data = acl.get(ns_dir)
    roles = auth.roles if auth else []
    subject = auth.subject if auth else ""
    if not acl.can_read(acl_data, roles, subject):
        if auth is None:
            _log.warning(
                "Read denied on namespace '%s': unauthenticated",
                namespace,
            )
            raise HTTPException(
                status_code=401,
                detail=unauthenticated_detail(),
            )
        _log.warning(
            "Read denied on namespace '%s': sub=%s roles=%s",
            namespace,
            auth.subject,
            auth.roles,
        )
        raise HTTPException(
            status_code=403,
            detail="Access denied",
        )


def require_path_segment(value: str, field: str) -> None:
    """Assert that *value* names exactly one directory entry.

    Version, locale and ref names become path segments under
    ``/data``.  A separator or a dot segment would reach outside
    the parent directory, for example into another namespace.

    :param value: Client-supplied name.
    :param field: Field name used in the error message.
    :raises HTTPException: 400 if *value* is empty, ``.`` or
        ``..``, or contains ``/`` or a NUL byte.
    """
    if value in ("", ".", "..") or "/" in value or "\x00" in value:
        _log.warning("Rejected %s %r: not a single path segment", field, value)
        raise HTTPException(
            status_code=400,
            detail=f"Invalid {field}: must be a single path segment",
        )


def require_browse(
    namespace: str,
    storage: FilesystemStorage,
    acl: AclCache,
    auth: AuthContext | None,
) -> None:
    """Assert that the caller may browse (list) *namespace*.

    Passes when :func:`require_read` would pass, or when the
    namespace has ``browsable = true`` in its ACL.  Browsable
    access does **not** grant access to documentation files —
    the nginx auth-request gate still enforces read access for
    static file serving.

    :param namespace: Namespace name.
    :param storage: Storage instance.
    :param acl: ACL cache instance.
    :param auth: Optional authenticated principal.
    :raises HTTPException: 401 if unauthenticated and not
        browsable; 403 if authenticated but access denied.
    """
    ns_dir = storage.namespace_dir(namespace)
    acl_data = acl.get(ns_dir)
    roles = auth.roles if auth else []
    subject = auth.subject if auth else ""
    if not acl.can_browse(acl_data, roles, subject):
        if auth is None:
            _log.warning(
                "Browse denied on namespace '%s': unauthenticated",
                namespace,
            )
            raise HTTPException(
                status_code=401,
                detail=unauthenticated_detail(),
            )
        _log.warning(
            "Browse denied on namespace '%s': sub=%s roles=%s",
            namespace,
            auth.subject,
            auth.roles,
        )
        raise HTTPException(
            status_code=403,
            detail="Access denied",
        )


def _require_authenticated(
    namespace: str,
    auth: AuthContext | None,
    action: str,
) -> AuthContext:
    """Assert that the request is authenticated.

    :param namespace: Namespace name, for the log.
    :param auth: Optional authenticated principal.
    :param action: What was attempted, for the log.
    :returns: The authenticated principal.
    :raises HTTPException: 401 if unauthenticated.
    """
    if auth is None:
        _log.warning(
            "%s denied on namespace '%s': unauthenticated",
            action,
            namespace,
        )
        raise HTTPException(
            status_code=401,
            detail=unauthenticated_detail(),
        )
    return auth


def _forbid(namespace: str, auth: AuthContext, action: str) -> NoReturn:
    """Log a denied action and raise 403.

    :param namespace: Namespace name, for the log.
    :param auth: Authenticated principal.
    :param action: What was attempted, for the log.
    :raises HTTPException: Always 403.
    """
    _log.warning(
        "%s denied on namespace '%s': sub=%s roles=%s",
        action,
        namespace,
        auth.subject,
        auth.roles,
    )
    raise HTTPException(status_code=403, detail="Access denied")


def require_write(
    namespace: str,
    storage: FilesystemStorage,
    acl: AclCache,
    auth: AuthContext | None,
) -> None:
    """Assert that the caller has write access to *namespace*.

    :param namespace: Namespace name.
    :param storage: Storage instance.
    :param acl: ACL cache instance.
    :param auth: Optional authenticated principal.
    :raises HTTPException: 401 if unauthenticated;
        403 if authenticated but access denied.
    """
    auth = _require_authenticated(namespace, auth, "Write")
    acl_data = acl.get(storage.namespace_dir(namespace))
    if not acl.can_write(acl_data, auth.roles, auth.subject):
        _forbid(namespace, auth, "Write")


def require_admin(
    namespace: str,
    storage: FilesystemStorage,
    acl: AclCache,
    auth: AuthContext | None,
) -> None:
    """Assert that the caller may administer *namespace*.

    :param namespace: Namespace name.
    :param storage: Storage instance.
    :param acl: ACL cache instance.
    :param auth: Optional authenticated principal.
    :raises HTTPException: 401 if unauthenticated;
        403 if authenticated but not an administrator.
    """
    auth = _require_authenticated(namespace, auth, "Admin")
    acl_data = acl.get(storage.namespace_dir(namespace))
    if not acl.can_admin(acl_data, auth.roles, auth.subject):
        _forbid(namespace, auth, "Admin")
