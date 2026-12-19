"""Tests for the admin permission, separate from write.

Write covers a namespace's content; admin covers who may access it.
A publisher with write must not be able to widen its own reach.
"""

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.acl import AclCache
from app.auth import AuthContext, get_optional_auth
from app.dependencies import get_acl, get_storage
from app.main import create_app
from app.settings import Settings
from app.storage import FilesystemStorage

ROLES = [
    {"role": "reader", "read": True, "write": False, "admin": False},
    {"role": "publisher", "read": True, "write": True, "admin": False},
    {"role": "keeper", "read": False, "write": False, "admin": True},
]


def _client(
    tmp_path: Path, auth: AuthContext | None
) -> tuple[TestClient, FilesystemStorage]:
    """Build a client acting as *auth* on namespace ``team``.

    :param tmp_path: Storage root.
    :param auth: The caller, or None for anonymous requests.
    :returns: Test client and its storage.
    """
    storage = FilesystemStorage(data_root=str(tmp_path))
    if not storage.namespace_exists("team"):
        storage.create_namespace("team", creator="owner", roles=ROLES)
    app = create_app(settings=Settings(data_root=str(tmp_path)))
    app.dependency_overrides[get_storage] = lambda: storage
    app.dependency_overrides[get_acl] = AclCache
    app.dependency_overrides[get_optional_auth] = lambda: auth
    return TestClient(app), storage


ADMIN_REQUESTS = [
    ("PUT", "/acl/roles/publisher", {"role": "publisher", "admin": True}),
    ("DELETE", "/acl/roles/reader", None),
    ("PATCH", "/acl", {"public_read": True, "browsable": True}),
    ("PATCH", "/owner", None),
    ("GET", "/acl", None),
]


@pytest.mark.parametrize(("method", "path", "body"), ADMIN_REQUESTS)
def test_writer_cannot_administer(
    tmp_path: Path, method: str, path: str, body: dict | None
) -> None:
    """Ensure write permission alone cannot change or read access rules."""
    client, storage = _client(tmp_path, AuthContext(subject="ci", roles=["publisher"]))
    toml = storage.namespace_dir("team") / "namespace.toml"
    before = toml.read_text()

    response = client.request(method, f"/api/namespaces/team{path}", json=body)

    assert response.status_code == 403
    assert toml.read_text() == before


def test_admin_role_manages_access_and_content(tmp_path: Path) -> None:
    """Ensure an admin role may grant roles and, by implication, write."""
    client, storage = _client(tmp_path, AuthContext(subject="k", roles=["keeper"]))

    grant = client.put(
        "/api/namespaces/team/acl/roles/auditor",
        json={"role": "auditor", "read": True},
    )
    project = client.post("/api/namespaces/team/projects", json={"name": "p"})

    assert (grant.status_code, project.status_code) == (204, 201)
    roles = client.get("/api/namespaces/team/acl").json()["roles"]
    assert {"role": "auditor", "read": True, "write": False, "admin": False} in roles


@pytest.mark.parametrize(
    ("auth", "expected"),
    [
        (None, {"read": False, "write": False, "admin": False}),
        (AuthContext("r", ["reader"]), {"read": True, "write": False, "admin": False}),
        (
            AuthContext("c", ["publisher"]),
            {"read": True, "write": True, "admin": False},
        ),
        (AuthContext("k", ["keeper"]), {"read": True, "write": True, "admin": True}),
        (AuthContext("owner"), {"read": True, "write": True, "admin": True}),
    ],
    ids=["anonymous", "reader", "publisher", "admin-role", "creator"],
)
def test_permissions_tell_the_caller_what_it_may_do(
    tmp_path: Path, auth: AuthContext | None, expected: dict[str, bool]
) -> None:
    """Ensure the permissions endpoint and listing match the ACL."""
    client, _ = _client(tmp_path, auth)

    response = client.get("/api/namespaces/team/permissions")
    listed = client.get("/api/namespaces").json()

    assert response.json() == expected
    assert listed[0]["permissions"] == expected
