"""Tests for unique namespace and project names."""

from pathlib import Path

from fastapi.testclient import TestClient

from app.acl import AclCache
from app.auth import AuthContext, get_optional_auth
from app.dependencies import get_acl, get_storage
from app.main import create_app
from app.settings import Settings
from app.storage import FilesystemStorage


def _client(tmp_path: Path, subject: str) -> tuple[TestClient, FilesystemStorage]:
    """Build a client that authenticates every request as *subject*.

    :param tmp_path: Storage root.
    :param subject: Subject of the caller.
    :returns: Test client and its storage.
    """
    storage = FilesystemStorage(data_root=str(tmp_path))
    app = create_app(settings=Settings(data_root=str(tmp_path)))
    app.dependency_overrides[get_storage] = lambda: storage
    app.dependency_overrides[get_acl] = AclCache
    app.dependency_overrides[get_optional_auth] = lambda: AuthContext(subject=subject)
    return TestClient(app), storage


def test_namespace_name_cannot_be_claimed_twice(tmp_path: Path) -> None:
    """Ensure a second namespace with the same URL name is refused."""
    alice, storage = _client(tmp_path, "alice")
    carol, _ = _client(tmp_path, "carol")
    assert alice.post("/api/namespaces", json={"name": "Café Docs"}).status_code == 201
    before = (storage.namespace_dir("cafe-docs") / "namespace.toml").read_text()

    response = carol.post(
        "/api/namespaces", json={"name": "cafe docs!", "public_read": True}
    )

    assert response.status_code == 409
    after = (storage.namespace_dir("cafe-docs") / "namespace.toml").read_text()
    assert after == before


def test_project_name_cannot_be_claimed_twice(tmp_path: Path) -> None:
    """Ensure a second project with the same URL name is refused."""
    alice, storage = _client(tmp_path, "alice")
    alice.post("/api/namespaces", json={"name": "Docs"})
    url = "/api/namespaces/docs/projects"
    assert alice.post(url, json={"name": "Guide"}).status_code == 201

    response = alice.post(url, json={"name": "GUIDE", "versioning": "semver"})

    assert response.status_code == 409
    assert storage.get_project_meta("docs", "guide") == {"display_name": "Guide"}
