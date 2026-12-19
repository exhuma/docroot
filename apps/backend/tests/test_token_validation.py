"""Tests for JWT validation against the configured issuer.

Tokens are signed with the committed development key, so the
signature always verifies and only the claims under test differ.
"""

from collections.abc import Callable

import pytest
from fastapi import HTTPException

from app.auth import validate_token
from app.settings import Settings


@pytest.mark.parametrize(
    ("configured", "claims"),
    [
        pytest.param("https://idp/realm", {"iss": "https://idp/realm"}, id="match"),
        pytest.param("", {"iss": "https://any"}, id="unconfigured"),
    ],
)
def test_token_accepted_for_issuer(
    dev_jwks_url: str,
    sign_dev_token: Callable[..., str],
    configured: str,
    claims: dict[str, str],
) -> None:
    """Ensure a token is accepted when its issuer matches or none is set."""
    settings = Settings(oauth_jwks_url=dev_jwks_url, oauth_issuer=configured)

    context = validate_token(sign_dev_token(**claims), settings)

    assert context.subject == "alice"


@pytest.mark.parametrize(
    "claims",
    [
        pytest.param({"iss": "https://other/realm"}, id="other-issuer"),
        pytest.param({}, id="missing-iss"),
    ],
)
def test_token_rejected_for_wrong_issuer(
    dev_jwks_url: str,
    sign_dev_token: Callable[..., str],
    claims: dict[str, str],
) -> None:
    """Ensure a token from another or no issuer gets 401 when one is set."""
    settings = Settings(oauth_jwks_url=dev_jwks_url, oauth_issuer="https://idp/realm")

    with pytest.raises(HTTPException) as caught:
        validate_token(sign_dev_token(**claims), settings)

    assert caught.value.status_code == 401
