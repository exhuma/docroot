"""Tests for requests that carry a token the server rejects.

Such a token (another identity provider's, an expired one) must not
lock its holder out of public documentation: the request counts as
anonymous.  Where a login is required the 401 names the reason.
"""

from collections.abc import Callable
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.acl import AclCache
from app.dependencies import get_acl, get_storage
from app.main import create_app
from app.settings import Settings, get_settings
from app.storage import FilesystemStorage


@pytest.fixture
def client(tmp_path: Path, dev_jwks_url: str) -> TestClient:
    """Provide a client with one public and one private namespace."""
    settings = Settings(
        data_root=str(tmp_path),
        oauth_jwks_url=dev_jwks_url,
        oauth_issuer="https://idp/realm",
    )
    storage = FilesystemStorage(data_root=str(tmp_path))
    storage.create_namespace("pub", creator="alice", public_read=True)
    storage.create_namespace("priv", creator="alice")
    for ns in ("pub", "priv"):
        storage.create_project(ns, "demo")
    app = create_app(settings=settings)
    app.dependency_overrides[get_settings] = lambda: settings
    app.dependency_overrides[get_storage] = lambda: storage
    app.dependency_overrides[get_acl] = AclCache
    return TestClient(app)


@pytest.fixture
def foreign_token(sign_dev_token: Callable[..., str]) -> str:
    """Provide alice's token as issued by another identity provider."""
    return sign_dev_token(iss="https://other-idp/realm")


@pytest.mark.parametrize("token", ["foreign", "garbage"])
def test_rejected_token_reads_public_docs(
    client: TestClient, foreign_token: str, token: str
) -> None:
    """Ensure a rejected token still reads public docs, API and files."""
    value = foreign_token if token == "foreign" else "not-a-jwt"

    api = client.get(
        "/api/namespaces/pub/projects/demo/versions",
        headers={"Authorization": f"Bearer {value}"},
    )
    gate = client.get(
        "/api/auth",
        headers={"X-Original-URI": "/pub/demo/1.0/en/"},
        cookies={"session": value},
    )

    assert (api.status_code, gate.status_code) == (200, 200)


def test_rejected_token_gets_no_private_docs(
    client: TestClient, foreign_token: str
) -> None:
    """Ensure a rejected token counts as anonymous for private docs."""
    response = client.get(
        "/api/auth",
        headers={"X-Original-URI": "/priv/demo/1.0/en/"},
        cookies={"session": foreign_token},
    )

    assert response.status_code == 401


def test_rejected_token_cannot_write_and_learns_why(
    client: TestClient, foreign_token: str
) -> None:
    """Ensure a write with a rejected token gets 401 with the reason."""
    response = client.post(
        "/api/namespaces/pub/projects",
        json={"name": "new"},
        headers={"Authorization": f"Bearer {foreign_token}"},
    )

    assert response.status_code == 401
    assert response.json()["detail"] != "Authentication required"
