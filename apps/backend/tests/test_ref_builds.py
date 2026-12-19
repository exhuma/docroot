"""Tests for builds: uploads under a build key, and their cleanup.

An upload naming a build key and a ref installs that locale of the
build and moves the ref to it.  A build no ref points to any more
is deleted; named versions never are.  Content is checked through
the ref's symlink, the path nginx serves.  The version list's build
times are tested here too, since builds are ordered by them.
"""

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

NS = "ns"
PROJ = "proj"


@pytest.fixture
def storage(tmp_path: Path) -> FilesystemStorage:
    """Provide storage with a namespace the test client may write to."""
    storage = FilesystemStorage(data_root=str(tmp_path))
    storage.create_namespace(NS, owner="writer", public_read=True)
    return storage


@pytest.fixture
def client(tmp_path: Path, storage: FilesystemStorage) -> TestClient:
    """Provide a test client authenticated as the namespace owner."""
    app = create_app(settings=Settings(data_root=str(tmp_path)))
    acl = AclCache()
    app.dependency_overrides[get_storage] = lambda: storage
    app.dependency_overrides[get_acl] = lambda: acl
    app.dependency_overrides[get_optional_auth] = lambda: AuthContext(subject="writer")
    return TestClient(app)


def upload(client: TestClient, files: dict[str, str], **form: str) -> int:
    """Upload a ZIP of *files* with the given form fields.

    :returns: Response status code.
    """
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for name, content in files.items():
            zf.writestr(name, content)
    response = client.post(
        f"/api/namespaces/{NS}/projects/{PROJ}/upload",
        files={"file": ("docs.zip", buf.getvalue(), "application/zip")},
        data={"locale": "en", **form},
    )
    return response.status_code


def served(storage: FilesystemStorage, ref: str, path: str) -> str | None:
    """Return the file served under ``/ns/proj/ref/<ref>/<path>``, or None."""
    file = storage.data_root / "namespaces" / NS / "projects" / PROJ
    file = file / "refs" / ref / path
    return file.read_text() if file.is_file() else None


def builds(storage: FilesystemStorage) -> list[str]:
    """Return the builds on disk."""
    return storage.list_builds(NS, PROJ)


def test_upload_of_new_build_replaces_previous_build(
    client: TestClient, storage: FilesystemStorage
) -> None:
    """Ensure a new build key moves the ref and deletes the old build."""
    upload(client, {"index.html": "first"}, build="c1", ref="main")

    status = upload(client, {"index.html": "second"}, build="c2", ref="main")

    assert status == 201
    assert served(storage, "main", "en/index.html") == "second"
    assert builds(storage) == ["@c2"]


def test_page_removed_from_upload_is_not_served(
    client: TestClient, storage: FilesystemStorage
) -> None:
    """Ensure a page missing from the next build is no longer served."""
    upload(client, {"index.html": "a", "old.html": "old"}, build="c1", ref="main")

    upload(client, {"index.html": "b"}, build="c2", ref="main")

    assert served(storage, "main", "en/old.html") is None


def test_locales_uploaded_under_one_key_form_one_build(
    client: TestClient, storage: FilesystemStorage
) -> None:
    """Ensure English and German uploaded under one key are both served."""
    upload(client, {"index.html": "english"}, build="c1", ref="main")

    upload(client, {"index.html": "deutsch"}, build="c1", ref="main", locale="de")

    assert served(storage, "main", "en/index.html") == "english"
    assert served(storage, "main", "de/index.html") == "deutsch"


def test_new_build_does_not_carry_other_locales_over(
    client: TestClient, storage: FilesystemStorage
) -> None:
    """Ensure a new build serves only its own locales, not the previous build's."""
    upload(client, {"index.html": "english"}, build="c1", ref="main")
    upload(client, {"index.html": "deutsch"}, build="c1", ref="main", locale="de")

    upload(client, {"index.html": "english 2"}, build="c2", ref="main")

    assert served(storage, "main", "de/index.html") is None


def test_build_locale_is_never_replaced(
    client: TestClient, storage: FilesystemStorage
) -> None:
    """Ensure a second upload of a build's locale gets 409 and changes nothing."""
    upload(client, {"index.html": "first"}, build="c1", ref="main")

    status = upload(client, {"index.html": "second"}, build="c1", ref="main")

    assert status == 409
    assert served(storage, "main", "en/index.html") == "first"


def test_build_shared_by_two_refs_survives_one_moving(
    client: TestClient, storage: FilesystemStorage
) -> None:
    """Ensure a build another ref still points to is kept when one ref moves on."""
    upload(client, {"index.html": "promoted"}, build="c1", ref="main")
    client.put(
        f"/api/namespaces/{NS}/projects/{PROJ}/refs/beta",
        json={"version": "@c1"},
    )

    upload(client, {"index.html": "newer"}, build="c2", ref="main")

    assert served(storage, "beta", "en/index.html") == "promoted"
    assert served(storage, "main", "en/index.html") == "newer"


@pytest.mark.parametrize("change", ["move", "delete"])
def test_named_version_survives_ref_change(
    client: TestClient, storage: FilesystemStorage, change: str
) -> None:
    """Ensure moving or deleting a ref never deletes a named version."""
    upload(client, {"index.html": "release"}, version="1.0.0", ref="latest")

    if change == "move":
        upload(client, {"index.html": "next"}, build="c1", ref="latest")
    else:
        client.delete(f"/api/namespaces/{NS}/projects/{PROJ}/refs/latest")

    assert storage.list_versions(NS, PROJ) == ["1.0.0"]


def test_deleting_ref_deletes_its_build(
    client: TestClient, storage: FilesystemStorage
) -> None:
    """Ensure deleting the only ref to a build deletes the build."""
    upload(client, {"index.html": "x"}, build="c1", ref="main")

    response = client.delete(f"/api/namespaces/{NS}/projects/{PROJ}/refs/main")

    assert response.status_code == 204
    assert builds(storage) == []


@pytest.mark.parametrize(
    "form",
    [
        pytest.param({}, id="neither-version-nor-build"),
        pytest.param({"ref": "main"}, id="ref-alone"),
        pytest.param({"version": "1.0", "build": "c1", "ref": "m"}, id="both"),
        pytest.param({"build": "c1"}, id="build-without-ref"),
        pytest.param({"build": "a/b", "ref": "main"}, id="build-with-slash"),
        pytest.param({"version": "@mine"}, id="reserved-prefix"),
    ],
)
def test_upload_with_invalid_target_returns_400(
    client: TestClient, storage: FilesystemStorage, form: dict[str, str]
) -> None:
    """Ensure an upload without exactly one valid target gets 400 and stores nothing."""
    status = upload(client, {"index.html": "x"}, **form)

    assert status == 400
    assert storage.list_versions(NS, PROJ) + builds(storage) == []


def test_version_list_shows_builds_first_newest_upload_first(
    client: TestClient, storage: FilesystemStorage
) -> None:
    """Ensure builds come first, ordered by upload time, not by key."""
    upload(client, {"index.html": "r"}, version="1.0.0")
    upload(
        client,
        {"index.html": "old"},
        build="a",
        ref="beta",
        upload_timestamp="2026-12-19T14:00:00Z",
    )
    upload(
        client,
        {"index.html": "new"},
        build="b",
        ref="main",
        upload_timestamp="2026-12-19T15:00:00Z",
    )

    body = client.get(f"/api/namespaces/{NS}/projects/{PROJ}/versions").json()

    assert [(v["name"], v["build"], v["refs"]) for v in body] == [
        ("@b", True, ["main"]),
        ("@a", True, ["beta"]),
        ("1.0.0", False, []),
    ]


def test_version_list_shows_build_time_or_upload_time_in_utc(
    client: TestClient, storage: FilesystemStorage
) -> None:
    """Ensure each entry shows its build time in UTC, else its upload time."""
    upload(
        client,
        {"index.html": "r"},
        version="1.0.0",
        built_at="2026-12-19T16:00:00+02:00",
        upload_timestamp="2026-12-19T15:30:00Z",
    )
    upload(
        client,
        {"index.html": "m"},
        build="c1",
        ref="main",
        upload_timestamp="2026-12-19T15:00:00Z",
    )

    body = client.get(f"/api/namespaces/{NS}/projects/{PROJ}/versions").json()

    assert [(v["name"], v["built_at"]) for v in body] == [
        ("@c1", "2026-12-19T15:00:00+00:00"),
        ("1.0.0", "2026-12-19T14:00:00+00:00"),
    ]


@pytest.mark.parametrize(
    "form",
    [
        pytest.param({"built_at": "yesterday"}, id="built-at-not-a-time"),
        pytest.param({"built_at": "2026-12-19T14:00:00"}, id="built-at-no-zone"),
        pytest.param({"upload_timestamp": "2026-12-19"}, id="upload-no-zone"),
    ],
)
def test_upload_with_invalid_timestamp_returns_400(
    client: TestClient, storage: FilesystemStorage, form: dict[str, str]
) -> None:
    """Ensure a timestamp without a time zone gets 400 and stores nothing."""
    status = upload(client, {"index.html": "x"}, version="1.0.0", **form)

    assert status == 400
    assert storage.list_versions(NS, PROJ) == []
