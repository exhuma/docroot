"""JWT authentication helpers.

Validates Bearer tokens from the Authorization header using JWKS.
Supports HTTP and file:// JWKS endpoints for local development.

Provides :func:`get_optional_auth` (FastAPI dependency) and
:func:`get_auth` (FastAPI dependency that requires authentication).
"""

from __future__ import annotations

import json
from contextvars import ContextVar
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any

import httpx
import jwt
from fastapi import Depends, HTTPException, Request
from jwt import PyJWK, PyJWKClient

from app.logging import get_logger
from app.settings import Settings, get_settings

_log = get_logger(__name__)


@dataclass
class AuthContext:
    """Authenticated principal attached to a request.

    :param subject: JWT ``sub`` claim (unique user identifier).
    :param roles: Roles extracted by the configured role extractor.
    :param raw_token: The original encoded JWT string.
    :param display_name: Human-readable name extracted from JWT
        claims.  Claim priority: ``name`` → ``preferred_username``
        → ``email`` → ``sub``.
    """

    subject: str
    roles: list[str] = field(default_factory=list)
    raw_token: str = ""
    display_name: str = ""


@lru_cache(maxsize=1)
def _get_jwks_client(
    jwks_url: str,
    ca_bundle: str = "",
    verify_ssl: bool = True,
) -> PyJWKClient | _FileJWKSClient:
    """Return a cached JWKS client for the given URL.

    :param jwks_url: JWKS endpoint URL. ``file://`` prefix is
        supported for local development.
    :param ca_bundle: Path to a PEM CA certificate or bundle to use
        for TLS verification.  When empty the system default trust
        store is used.  Has no effect for ``file://`` URLs.
    :param verify_ssl: Set to ``False`` to disable TLS certificate
        verification entirely.  Takes precedence over *ca_bundle*:
        when ``False``, verification is off regardless of whether
        *ca_bundle* is set.  A warning is logged when disabled.
    :returns: A JWKS client with ``get_signing_key_from_jwt``
        method.
    """
    if jwks_url.startswith("file://"):
        return _FileJWKSClient(Path(jwks_url[len("file://") :]))
    if not verify_ssl:
        _log.warning(
            "DOCROOT_API_OAUTH_VERIFY_SSL=false — TLS certificate "
            "verification is DISABLED for JWKS endpoint %s. "
            "Do not use in production.",
            jwks_url,
        )
        return _HttpsJWKSClient(jwks_url, ssl_verify=False, cache_keys=True)
    if ca_bundle:
        return _HttpsJWKSClient(jwks_url, ssl_verify=ca_bundle, cache_keys=True)
    return PyJWKClient(jwks_url, cache_keys=True)


class _HttpsJWKSClient(PyJWKClient):
    """PyJWKClient variant that fetches JWKS via httpx.

    Supports custom CA bundles and disabling TLS verification for
    environments where the default urllib-based client is insufficient.

    :param uri: JWKS endpoint URL.
    :param ssl_verify: Passed directly to
        :func:`httpx.Client` ``verify`` parameter.  Accepts
        ``True`` (system default), ``False`` (disable verification),
        or a path string to a PEM CA certificate bundle.
    """

    def __init__(
        self,
        uri: str,
        ssl_verify: bool | str,
        **kwargs: Any,
    ) -> None:
        """Initialise with the given SSL verification setting.

        :param uri: JWKS endpoint URL.
        :param ssl_verify: httpx-compatible ``verify`` value:
            ``True``, ``False``, or a CA bundle path.
        :param kwargs: Forwarded to :class:`jwt.PyJWKClient`.
        """
        super().__init__(uri, **kwargs)
        self._ssl_verify = ssl_verify

    def fetch_data(self) -> Any:
        """Fetch the JWKS JSON using httpx.

        :returns: Parsed JWKS JSON dict.
        :raises jwt.PyJWKClientConnectionError: On any HTTP error.
        """
        try:
            with httpx.Client(verify=self._ssl_verify) as client:
                response = client.get(
                    self.uri,
                    timeout=self.timeout,
                )
                response.raise_for_status()
                return response.json()
        except httpx.HTTPError as exc:
            raise jwt.PyJWKClientConnectionError(
                f"Failed to fetch JWKS from {self.uri}: {exc}"
            ) from exc


class _FileJWKSClient:
    """JWKS client that reads keys from a local JSON file.

    :param path: Filesystem path to the JWKS JSON file.
    """

    def __init__(self, path: Path) -> None:
        """Initialise and load keys from *path*.

        :param path: Path to the JWKS JSON file.
        """
        with path.absolute().open() as fh:
            data: dict[str, object] = json.load(fh)
        keys_raw = data.get("keys", [])
        if not isinstance(keys_raw, list):
            keys_raw = []
        self._keys: dict[str, PyJWK] = {}
        for key_data in keys_raw:
            if not isinstance(key_data, dict):
                continue
            pyjwk = PyJWK(key_data)
            kid = key_data.get("kid")
            self._keys[str(kid) if kid else ""] = pyjwk

    def get_signing_key_from_jwt(self, token: str) -> PyJWK:
        """Return the signing key matching the JWT's ``kid``.

        :param token: Encoded JWT string.
        :returns: Matching :class:`jwt.PyJWK` instance.
        :raises HTTPException: 401 if no matching key is found.
        """
        header = jwt.get_unverified_header(token)
        kid = header.get("kid", "")
        if kid and kid in self._keys:
            return self._keys[kid]
        if not kid and self._keys:
            return next(iter(self._keys.values()))
        raise HTTPException(
            status_code=401,
            detail="Signing key not found",
        )


def _get_extractor(settings: Settings):
    """Return the configured role extractor callable.

    :param settings: Application settings.
    :returns: Role extractor function.
    :raises ValueError: If the configured extractor is unknown.
    """
    name = settings.oauth_role_extractor
    if name == "keycloak":
        from app.extractors.keycloak import extract_roles

        return extract_roles
    raise ValueError(f"Unknown role extractor: {name}")


def validate_token(
    token: str,
    settings: Settings,
) -> AuthContext:
    """Validate a JWT and return an :class:`AuthContext`.

    Verifies signature, expiration, and (if configured) audience
    and issuer.
    Extracts roles using the configured role extractor.

    :param token: Encoded JWT string.
    :param settings: Application settings.
    :returns: Validated :class:`AuthContext`.
    :raises HTTPException: 401 on any validation failure.
    """
    client = _get_jwks_client(
        settings.oauth_jwks_url,
        settings.oauth_ca_bundle,
        settings.oauth_verify_ssl,
    )
    try:
        signing_key = client.get_signing_key_from_jwt(token)
    except jwt.exceptions.PyJWKClientError as exc:
        _log.error(
            "Signing key not found (JWKS: %s): %s",
            settings.oauth_jwks_url,
            exc,
        )
        raise HTTPException(
            status_code=401,
            detail="Signing key not found",
        ) from exc
    except HTTPException:
        raise
    except Exception as exc:
        _log.error(
            "Token key resolution failed (JWKS: %s): %s",
            settings.oauth_jwks_url,
            exc,
        )
        raise HTTPException(
            status_code=401,
            detail="Token key resolution failed",
        ) from exc

    header = jwt.get_unverified_header(token)
    alg = header.get("alg", "RS256")

    decode_options: dict[str, object] = {}
    audience: str | None = settings.oauth_audience or None
    if not audience:
        decode_options["verify_aud"] = False

    try:
        payload: dict[str, object] = jwt.decode(
            token,
            signing_key.key,
            algorithms=[alg],
            audience=audience,
            issuer=settings.oauth_issuer or None,
            options=decode_options,
        )
    except jwt.ExpiredSignatureError as exc:
        _log.warning("Token rejected: expired")
        raise HTTPException(
            status_code=401,
            detail="Token has expired",
        ) from exc
    except jwt.InvalidTokenError as exc:
        _log.warning("Token rejected: %s", exc)
        raise HTTPException(
            status_code=401,
            detail="Token validation failed",
        ) from exc

    subject = str(payload.get("sub", ""))
    issuer = str(payload.get("iss", ""))
    extractor = _get_extractor(settings)
    roles = extractor(
        payload,
        {
            "issuer": issuer,
            "audience": settings.oauth_audience,
            "client_allowlist": settings.keycloak_client_allowlist,
            "client_denylist": settings.keycloak_client_denylist,
        },
    )
    _display_name_claims = ("name", "preferred_username", "email")
    display_name = ""
    for claim in _display_name_claims:
        val = payload.get(claim)
        if isinstance(val, str) and val:
            display_name = val
            break
    if not display_name:
        display_name = subject
    _log.debug("Token validated: sub=%s roles=%s", subject, roles)
    return AuthContext(
        subject=subject,
        roles=roles,
        raw_token=token,
        display_name=display_name,
    )


_rejection: ContextVar[str] = ContextVar("token_rejection", default="")


def unauthenticated_detail() -> str:
    """Return the detail for a 401 on the current request.

    Names why the request's token was rejected, if it sent one.

    :returns: The rejection reason, or "Authentication required".
    """
    return _rejection.get() or "Authentication required"


def _validate_or_anonymous(
    token: str,
    settings: Settings,
) -> AuthContext | None:
    """Validate *token*, treating a rejected token as no token.

    The reason is kept for :func:`unauthenticated_detail`, so that
    a 401 where a login is required can name it.

    :param token: Raw bearer token.
    :param settings: Application settings.
    :returns: :class:`AuthContext`, or ``None`` if rejected.
    """
    try:
        return validate_token(token, settings)
    except HTTPException as exc:
        if exc.status_code != 401:
            raise
        _rejection.set(str(exc.detail))
        return None


async def get_optional_auth(
    request: Request,
    settings: Settings = Depends(get_settings),
) -> AuthContext | None:
    """FastAPI dependency: optionally authenticate the request.

    Checks the ``Authorization`` header first.  When absent, falls
    back to the ``session`` cookie so that iframe navigation
    (which cannot attach custom headers) is also authenticated.

    A token that is malformed, expired, signed by an unknown key or
    meant for another audience or issuer makes the request
    anonymous: public content stays readable, and anything else
    answers as it would without a token.

    :param request: Incoming HTTP request.
    :param settings: Application settings (injected).
    :returns: :class:`AuthContext` or ``None``.
    """
    auth_header = request.headers.get("Authorization")
    if auth_header:
        parts = auth_header.split(" ", 1)
        if len(parts) != 2 or parts[0].lower() != "bearer":
            _log.warning(
                "Malformed Authorization header from %s",
                request.client.host if request.client else "unknown",
            )
            _rejection.set("Invalid Authorization header format")
            return None
        return _validate_or_anonymous(parts[1], settings)

    session_token = request.cookies.get("session")
    if session_token:
        _log.debug(
            "Using session cookie for auth_request from %s",
            request.client.host if request.client else "unknown",
        )
        return _validate_or_anonymous(session_token, settings)

    return None


async def get_auth(
    auth: AuthContext | None = Depends(get_optional_auth),
) -> AuthContext:
    """FastAPI dependency: require authentication.

    Raises 401 if no valid token is present.  When a token was
    sent but rejected, the detail names the reason.

    :param auth: Optional auth context from
        :func:`get_optional_auth`.
    :returns: Validated :class:`AuthContext`.
    :raises HTTPException: 401 if not authenticated.
    """
    if auth is None:
        _log.warning("Request rejected: authentication required")
        raise HTTPException(
            status_code=401,
            detail=unauthenticated_detail(),
        )
    return auth
