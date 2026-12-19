"""Pytest configuration and shared fixtures for backend tests."""

from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path

import jwt
import pytest
from cryptography.hazmat.primitives.serialization import load_pem_private_key

from app.storage import FilesystemStorage

DEV_AUTH_DIR = Path(__file__).resolve().parents[3] / "deploy" / "dev"


@pytest.fixture
def storage(tmp_path):
    """Provide a FilesystemStorage instance backed by a temp dir."""
    return FilesystemStorage(data_root=tmp_path)


@pytest.fixture
def dev_jwks_url() -> str:
    """Provide a ``file://`` URL to the committed development JWKS."""
    return f"file://{DEV_AUTH_DIR / 'jwks.json'}"


@pytest.fixture
def sign_dev_token() -> Callable[..., str]:
    """Provide a function that signs a token with the development key.

    The token carries ``sub="alice"``, expires in one hour and adds
    the keyword arguments as claims.
    """
    key = load_pem_private_key(
        (DEV_AUTH_DIR / "dev_key.pem").read_bytes(), password=None
    )

    def sign(**claims: object) -> str:
        """Return a signed JWT with *claims*."""
        payload = {
            "sub": "alice",
            "exp": datetime.now(UTC) + timedelta(hours=1),
            **claims,
        }
        return jwt.encode(payload, key, algorithm="RS256", headers={"kid": "dev-key-1"})

    return sign
