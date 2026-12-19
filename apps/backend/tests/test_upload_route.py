"""Tests for the upload route endpoint behaviour."""

import io
import zipfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.acl import AclCache
from app.auth import AuthContext, get_optional_auth
from app.dependencies import get_acl, get_storage
from app.main import create_app
from app.settings import Settings
from app.storage import FilesystemStorage

_WRITER_SUBJECT = "test-writer"


def _make_client(
    tmp_path: Path,
    *,
    authenticated: bool = True,
) -> tuple[TestClient, FilesystemStorage]:
    """Build a test client with a fresh temporary storage root.

    :param tmp_path: Pytest temporary directory fixture.
    :param authenticated: When True, injects an AuthContext whose
        subject matches the namespace creator so that write access
        is granted.
    :returns: Tuple of test client and storage instance.
    """
    settings = Settings(
        data_root=str(tmp_path),
        oauth_jwks_url="",
        oauth_audience="",
    )
    storage = FilesystemStorage(data_root=str(tmp_path))
    acl = AclCache()
    app = create_app(settings=settings)
    app.dependency_overrides[get_storage] = lambda: storage
    app.dependency_overrides[get_acl] = lambda: acl
    if authenticated:
        auth_ctx = AuthContext(subject=_WRITER_SUBJECT)
        app.dependency_overrides[get_optional_auth] = lambda: auth_ctx
    return TestClient(app, raise_server_exceptions=True), storage


def _make_zip_bytes(files: dict) -> bytes:
    """Build an in-memory ZIP archive from a dict of filename→content.

    :param files: Mapping of filename to content string.
    :returns: Raw ZIP bytes.
    """
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for name, content in files.items():
            zf.writestr(name, content)
    return buf.getvalue()


def test_upload_auto_creates_missing_project(tmp_path: Path) -> None:
    """Ensure uploading to a missing project auto-creates it."""
    client, storage = _make_client(tmp_path)
    storage.create_namespace(
        "myns",
        creator=_WRITER_SUBJECT,
        public_read=True,
    )

    zip_bytes = _make_zip_bytes({"index.html": "<h1>Hello</h1>"})
    response = client.post(
        "/api/namespaces/myns/projects/newproj/upload",
        files={"file": ("docs.zip", zip_bytes, "application/zip")},
        data={"version": "1.0.0", "locale": "en"},
    )

    assert response.status_code == 201
    assert storage.project_exists("myns", "newproj")


def test_upload_missing_namespace_returns_404(tmp_path: Path) -> None:
    """Ensure uploading to a missing namespace still returns 404."""
    client, _ = _make_client(tmp_path, authenticated=False)

    zip_bytes = _make_zip_bytes({"index.html": "<h1>Hello</h1>"})
    response = client.post(
        "/api/namespaces/noexist/projects/proj/upload",
        files={"file": ("docs.zip", zip_bytes, "application/zip")},
        data={"version": "1.0.0", "locale": "en"},
    )

    assert response.status_code == 404


def test_upload_with_versioning_sets_project_scheme(tmp_path: Path) -> None:
    """Upload with versioning creates project with that scheme."""
    client, storage = _make_client(tmp_path)
    storage.create_namespace(
        "myns",
        creator=_WRITER_SUBJECT,
        public_read=True,
    )

    zip_bytes = _make_zip_bytes({"index.html": "<h1>v1</h1>"})
    response = client.post(
        "/api/namespaces/myns/projects/semproj/upload",
        files={"file": ("docs.zip", zip_bytes, "application/zip")},
        data={"version": "1.0.0", "locale": "en", "versioning": "semver"},
    )

    assert response.status_code == 201
    meta = storage.get_project_meta("myns", "semproj")
    assert meta.get("versioning") == "semver"


def test_upload_versioning_conflict_returns_409(tmp_path: Path) -> None:
    """Upload with a different versioning scheme returns 409."""
    client, storage = _make_client(tmp_path)
    storage.create_namespace(
        "myns",
        creator=_WRITER_SUBJECT,
        public_read=True,
    )
    storage.create_project("myns", "proj", versioning="semver")

    zip_bytes = _make_zip_bytes({"index.html": "<h1>v1</h1>"})
    response = client.post(
        "/api/namespaces/myns/projects/proj/upload",
        files={"file": ("docs.zip", zip_bytes, "application/zip")},
        data={"version": "1.0.0", "locale": "en", "versioning": "calver"},
    )

    assert response.status_code == 409
    assert "calver" in response.json()["detail"]


def test_upload_versioning_conflict_with_force_succeeds(tmp_path: Path) -> None:
    """Upload with force=true bypasses versioning-scheme mismatch."""
    client, storage = _make_client(tmp_path)
    storage.create_namespace(
        "myns",
        creator=_WRITER_SUBJECT,
        public_read=True,
    )
    storage.create_project("myns", "proj", versioning="semver")

    zip_bytes = _make_zip_bytes({"index.html": "<h1>v1</h1>"})
    response = client.post(
        "/api/namespaces/myns/projects/proj/upload",
        files={"file": ("docs.zip", zip_bytes, "application/zip")},
        data={
            "version": "1.0.0",
            "locale": "en",
            "versioning": "calver",
            "force": "true",
        },
    )

    assert response.status_code == 201


def test_upload_matching_versioning_scheme_succeeds(tmp_path: Path) -> None:
    """Upload with matching versioning scheme passes without conflict."""
    client, storage = _make_client(tmp_path)
    storage.create_namespace(
        "myns",
        creator=_WRITER_SUBJECT,
        public_read=True,
    )
    storage.create_project("myns", "proj", versioning="semver")

    zip_bytes = _make_zip_bytes({"index.html": "<h1>v1</h1>"})
    response = client.post(
        "/api/namespaces/myns/projects/proj/upload",
        files={"file": ("docs.zip", zip_bytes, "application/zip")},
        data={"version": "1.0.0", "locale": "en", "versioning": "semver"},
    )

    assert response.status_code == 201


def test_upload_no_versioning_skips_conflict_check(tmp_path: Path) -> None:
    """Upload without versioning never triggers the scheme check."""
    client, storage = _make_client(tmp_path)
    storage.create_namespace(
        "myns",
        creator=_WRITER_SUBJECT,
        public_read=True,
    )
    storage.create_project("myns", "proj", versioning="semver")

    zip_bytes = _make_zip_bytes({"index.html": "<h1>v1</h1>"})
    response = client.post(
        "/api/namespaces/myns/projects/proj/upload",
        files={"file": ("docs.zip", zip_bytes, "application/zip")},
        data={"version": "1.0.0", "locale": "en"},
    )

    assert response.status_code == 201


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("version", "../../../../other/projects/proj/versions/1.0"),
        ("version", ".."),
        ("locale", "../../../../../other/projects/proj"),
        ("locale", "."),
        ("ref", "../../../../other/projects/proj/refs/latest"),
        ("ref", ".."),
    ],
)
def test_upload_rejects_name_that_is_not_one_segment(
    tmp_path: Path,
    field: str,
    value: str,
) -> None:
    """Ensure upload names that would leave their directory get 400."""
    client, storage = _make_client(tmp_path)
    storage.create_namespace(
        "myns",
        creator=_WRITER_SUBJECT,
        public_read=True,
    )

    zip_bytes = _make_zip_bytes({"index.html": "<h1>Hello</h1>"})
    response = client.post(
        "/api/namespaces/myns/projects/proj/upload",
        files={"file": ("docs.zip", zip_bytes, "application/zip")},
        data={"version": "1.0.0", "locale": "en", field: value},
    )

    assert response.status_code == 400


def test_upload_cannot_plant_ref_into_other_namespace(
    tmp_path: Path,
) -> None:
    """Ensure an upload cannot point a ref into another namespace.

    A writer of the public ``myns`` must not create a ref whose
    target resolves to a version of the private ``victim``
    namespace: nginx would serve it under the ``myns`` ACL.
    """
    client, storage = _make_client(tmp_path)
    storage.create_namespace(
        "myns",
        creator=_WRITER_SUBJECT,
        public_read=True,
    )
    storage.create_namespace("victim", creator="someone-else")
    victim_version = storage.namespace_dir("victim") / "projects/p/versions/1.0"
    (victim_version / "en").mkdir(parents=True)

    zip_bytes = _make_zip_bytes({"index.html": "<h1>Hello</h1>"})
    response = client.post(
        "/api/namespaces/myns/projects/p/upload",
        files={"file": ("docs.zip", zip_bytes, "application/zip")},
        data={
            "version": "../../../../victim/projects/p/versions/1.0",
            "locale": "zz",
            "ref": "planted",
        },
    )

    assert response.status_code == 400
    assert storage.list_refs("myns", "p") == {}
    assert [entry.name for entry in victim_version.iterdir()] == ["en"]


@pytest.mark.parametrize(
    "payload",
    [
        b"this is plain text, not an archive",
        _make_zip_bytes({"index.html": "<h1>" + "x" * 200 + "</h1>"})[:-60],
        _make_zip_bytes({"index.html": "<h1>intact</h1>"}).replace(
            b"intact", b"broken"
        ),
    ],
    ids=["not-a-zip", "truncated-zip", "corrupt-entry"],
)
def test_upload_of_unreadable_archive_returns_422(
    tmp_path: Path, payload: bytes
) -> None:
    """Ensure a file that cannot be read as a ZIP is a client error."""
    client, storage = _make_client(tmp_path)
    storage.create_namespace("myns", creator=_WRITER_SUBJECT)

    response = client.post(
        "/api/namespaces/myns/projects/demo/upload",
        files={"file": ("docs.zip", payload, "application/zip")},
        data={"version": "1.0.0", "locale": "en"},
    )

    assert response.status_code == 422
    assert storage.list_versions("myns", "demo") == []
