"""Internal authorization check endpoint for nginx auth_request.

Nginx delegates authorization for static documentation requests to
this endpoint via the ``auth_request`` directive.  The response
status code instructs nginx whether to serve the file (2xx) or
deny access (401 / 403).

The endpoint reads the request path that nginx matched from the
``X-Original-URI`` header, extracts the namespace, and validates
the caller's read permission against the namespace ACL.
"""

from typing import Annotated

from fastapi import APIRouter, Depends, Header, HTTPException
from fastapi.responses import Response

from app.acl import AclCache
from app.auth import AuthContext, get_optional_auth
from app.dependencies import get_acl, get_storage, require_read
from app.logging import get_logger
from app.storage import FilesystemStorage

router = APIRouter(tags=["auth"])
_log = get_logger(__name__)

_ENCODED_DOT_OR_SLASH = ("%2e", "%2f")

DOCS_CACHE_CONTROL_HEADER = "X-Docroot-Cache-Control"
PRIVATE_DOCS_CACHE_CONTROL = "private, no-cache"


def _extract_namespace(original_uri: str) -> str:
    """Extract the namespace segment from a static-doc URI.

    The URI is the normalised path that nginx matched, e.g.::

        /{namespace}/{project}/{version}/{locale}/...
        /{namespace}/{project}/ref/{ref}/{locale}/...

    A normalised path has no ``.`` or ``..`` segments and no
    percent-encoded dots or slashes.  A URI that still contains
    them is rejected: nginx would resolve them before serving, so
    its first segment may not be the namespace that is served.

    :param original_uri: Value of the ``X-Original-URI`` header.
    :returns: Namespace string, or empty string when the URI
        cannot be parsed or is not normalised.
    """
    lowered = original_uri.lower()
    if any(token in lowered for token in _ENCODED_DOT_OR_SLASH):
        return ""
    segments = original_uri.lstrip("/").split("/")
    if any(segment in (".", "..") for segment in segments):
        return ""
    return segments[0]


@router.get("/api/auth")
async def auth_check(
    x_original_uri: Annotated[str | None, Header(alias="X-Original-URI")] = None,
    auth: Annotated[AuthContext | None, Depends(get_optional_auth)] = None,
    storage: FilesystemStorage = Depends(get_storage),
    acl: AclCache = Depends(get_acl),
) -> Response:
    """Authorization gate for nginx ``auth_request``.

    nginx calls this endpoint before serving every static
    documentation file.  The response status code controls access:

    * **200** — caller is authorized; nginx serves the file.  For a
      namespace that is not publicly readable, the response carries
      ``X-Docroot-Cache-Control: private, no-cache``.  nginx sends
      it to the browser as ``Cache-Control``, so the browser asks
      again before it reuses a cached page, and a page seen before
      logging out is not shown from the cache afterwards.
    * **401** — no valid credentials; nginx returns 401.
    * **403** — credentials present but access denied; nginx
      returns 403.

    The ``X-Original-URI`` header must contain the normalised
    request path that nginx matched (``$uri``) so that the ACL of
    the namespace actually served is evaluated.  A path that
    still contains ``.``/``..`` segments or percent-encoded dots
    or slashes is rejected with **400**.

    ---

    :param x_original_uri: Original request URI forwarded by
        nginx (injected from header).
    :param auth: Optional authenticated principal (injected).
    :param storage: Storage instance (injected).
    :param acl: ACL cache instance (injected).
    :returns: Empty 200 response when access is granted, with the
        cache policy header for a private namespace.
    :raises HTTPException: 400 if the URI header is absent,
        cannot be parsed or is not normalised; 401 / 403 if access
        is denied.
    """
    if not x_original_uri:
        raise HTTPException(
            status_code=400,
            detail="X-Original-URI header is required",
        )

    namespace = _extract_namespace(x_original_uri)
    if not namespace:
        _log.warning("Auth gate rejected X-Original-URI %r", x_original_uri)
        raise HTTPException(
            status_code=400,
            detail="Cannot determine namespace from URI",
        )

    if not storage.namespace_exists(namespace):
        raise HTTPException(status_code=404, detail="Namespace not found")

    require_read(namespace, storage, acl, auth)
    response = Response(status_code=200)
    if not acl.is_public_read(acl.get(storage.namespace_dir(namespace))):
        response.headers[DOCS_CACHE_CONTROL_HEADER] = PRIVATE_DOCS_CACHE_CONTROL
    return response
