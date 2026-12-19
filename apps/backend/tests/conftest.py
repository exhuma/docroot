"""Pytest configuration and shared fixtures for backend tests."""

from pathlib import Path

import pytest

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
