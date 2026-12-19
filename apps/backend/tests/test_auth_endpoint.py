"""Tests for the /api/auth endpoint (nginx auth_request gate).

Verifies that the endpoint correctly enforces namespace ACL rules
when nginx delegates static-file authorization to FastAPI.
"""

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.acl import AclCache
from app.dependencies import get_acl, get_storage
from app.main import create_app
from app.settings import Settings
from app.storage import FilesystemStorage


def _write_ns_toml(ns_dir: Path, content: str) -> None:
    """Write a namespace.toml file to *ns_dir*.

    :param ns_dir: Namespace directory path.
    :param content: TOML content to write.
    """
    (ns_dir / "namespace.toml").write_text(content, encoding="utf-8")


def _make_client(
    tmp_path: Path,
) -> tuple[TestClient, FilesystemStorage]:
    """Build a test client with a fresh temporary storage root.

    :param tmp_path: Pytest temporary directory fixture.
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
    return TestClient(app, raise_server_exceptions=True), storage


def test_public_namespace_allows_unauthenticated(
    tmp_path: Path,
) -> None:
    """Ensure public namespaces return 200 without credentials."""
    client, storage = _make_client(tmp_path)
    storage.create_namespace("pubns", public_read=True)
    ns_dir = storage.namespace_dir("pubns")
    _write_ns_toml(
        ns_dir,
        "[access]\npublic_read = true\n",
    )

    response = client.get(
        "/api/auth",
        headers={"X-Original-URI": "/pubns/proj/1.0/en/"},
    )
    assert response.status_code == 200


def test_private_namespace_unauthenticated_returns_401(
    tmp_path: Path,
) -> None:
    """Ensure private namespaces return 401 without credentials."""
    client, storage = _make_client(tmp_path)
    storage.create_namespace("privns", public_read=False)
    ns_dir = storage.namespace_dir("privns")
    _write_ns_toml(
        ns_dir,
        "[access]\npublic_read = false\n",
    )

    response = client.get(
        "/api/auth",
        headers={"X-Original-URI": "/privns/proj/1.0/en/"},
    )
    assert response.status_code == 401


def test_missing_header_returns_400(tmp_path: Path) -> None:
    """Ensure missing X-Original-URI header returns 400."""
    client, _ = _make_client(tmp_path)

    response = client.get("/api/auth")
    assert response.status_code == 400


def test_empty_path_returns_400(tmp_path: Path) -> None:
    """Ensure an empty X-Original-URI returns 400."""
    client, _ = _make_client(tmp_path)

    response = client.get(
        "/api/auth",
        headers={"X-Original-URI": "/"},
    )
    assert response.status_code == 400


def test_spa_docs_path_extracts_correct_namespace(
    tmp_path: Path,
) -> None:
    """Ensure auth check works for the SPA docs-wrapper URL.

    The SPA wrapper URL has the form
    /{namespace}/{project}/docs/{version}/{locale}.  The 'docs'
    segment is a UI prefix, not a version.  The endpoint must
    extract the namespace from the first segment and evaluate the
    correct ACL.
    """
    client, storage = _make_client(tmp_path)
    storage.create_namespace("myns", public_read=True)
    ns_dir = storage.namespace_dir("myns")
    _write_ns_toml(
        ns_dir,
        "[access]\npublic_read = true\n",
    )

    response = client.get(
        "/api/auth",
        headers={"X-Original-URI": "/myns/proj/docs/1.0/en"},
    )
    assert response.status_code == 200


def _make_public_and_private(storage: FilesystemStorage) -> None:
    """Create a public ``pubns`` and a private ``privns`` namespace.

    :param storage: Storage instance to create the namespaces in.
    """
    storage.create_namespace("pubns", public_read=True)
    _write_ns_toml(
        storage.namespace_dir("pubns"),
        "[access]\npublic_read = true\n",
    )
    storage.create_namespace("privns", public_read=False)
    _write_ns_toml(
        storage.namespace_dir("privns"),
        "[access]\npublic_read = false\n",
    )


def test_ref_docs_path_extracts_correct_namespace(
    tmp_path: Path,
) -> None:
    """Ensure auth check works for ref-tagged documentation URLs."""
    client, storage = _make_client(tmp_path)
    _make_public_and_private(storage)

    response = client.get(
        "/api/auth",
        headers={"X-Original-URI": "/pubns/proj/ref/latest/en/"},
    )
    assert response.status_code == 200


def test_private_ref_path_unauthenticated_returns_401(
    tmp_path: Path,
) -> None:
    """Ensure ref URLs of a private namespace require credentials."""
    client, storage = _make_client(tmp_path)
    _make_public_and_private(storage)

    response = client.get(
        "/api/auth",
        headers={"X-Original-URI": "/privns/proj/ref/latest/en/"},
    )
    assert response.status_code == 401


@pytest.mark.parametrize(
    "original_uri",
    [
        "/pubns/../privns/proj/ref/latest/en/",
        "/pubns/%2e%2e/privns/proj/ref/latest/en/",
        "/pubns/%2E%2E/privns/proj/1.0/en/",
        "/pubns/.%2e/privns/proj/ref/latest/en/",
        "/pubns/..%2Fprivns/proj/ref/latest/en/",
        "/pubns%2F..%2Fprivns/proj/ref/latest/en/",
        "/./privns/proj/1.0/en/",
        "/pubns/proj/ref/latest/en/../index.html",
    ],
)
def test_non_normalised_uri_returns_400(
    tmp_path: Path,
    original_uri: str,
) -> None:
    """Ensure URIs nginx would still rewrite are rejected.

    A raw path such as ``/pubns/../privns/...`` names the public
    namespace in its first segment, but nginx serves it from the
    private one.  The gate must not authorize such a path.
    """
    client, storage = _make_client(tmp_path)
    _make_public_and_private(storage)

    response = client.get(
        "/api/auth",
        headers={"X-Original-URI": original_uri},
    )
    assert response.status_code == 400


def test_literal_percent_in_normalised_uri_is_accepted(
    tmp_path: Path,
) -> None:
    """Ensure a decoded path with a literal percent sign passes.

    nginx forwards the decoded path, so a file named ``100%.html``
    arrives with a bare ``%`` that is not an encoded separator.
    """
    client, storage = _make_client(tmp_path)
    _make_public_and_private(storage)

    response = client.get(
        "/api/auth",
        headers={"X-Original-URI": "/pubns/proj/1.0/en/100%.html"},
    )
    assert response.status_code == 200


def test_unknown_namespace_returns_404(tmp_path: Path) -> None:
    """Ensure a request for an unknown namespace returns 404."""
    client, _ = _make_client(tmp_path)

    response = client.get(
        "/api/auth",
        headers={"X-Original-URI": "/nosuchns/proj/1.0/en/"},
    )
    assert response.status_code == 404


def test_private_namespace_session_cookie_returns_200(
    tmp_path: Path,
) -> None:
    """Ensure a valid session cookie grants access to a private namespace.

    The iframe cannot attach Authorization headers; the backend must
    fall back to the ``session`` cookie set by ``POST /api/auth/session``.
    """
    from app import auth as auth_mod

    client, storage = _make_client(tmp_path)
    storage.create_namespace("privns", public_read=False)
    ns_dir = storage.namespace_dir("privns")
    _write_ns_toml(
        ns_dir,
        ('creator = "user@example.com"\n[access]\npublic_read = false\n'),
    )

    from app.auth import AuthContext

    fixed_ctx = AuthContext(
        subject="user@example.com",
        roles=[],
        raw_token="valid.jwt",
    )
    original_validate = auth_mod.validate_token

    def fake_validate(token, settings):
        """Return a fixed AuthContext for the test token."""
        assert token == "valid.jwt"
        return fixed_ctx

    auth_mod.validate_token = fake_validate
    try:
        response = client.get(
            "/api/auth",
            headers={"X-Original-URI": "/privns/proj/1.0/en/"},
            cookies={"session": "valid.jwt"},
        )
    finally:
        auth_mod.validate_token = original_validate

    assert response.status_code == 200


def test_private_namespace_invalid_session_cookie_returns_401(
    tmp_path: Path,
) -> None:
    """Ensure a malformed session cookie is rejected with 401."""
    client, storage = _make_client(tmp_path)
    storage.create_namespace("privns", public_read=False)
    ns_dir = storage.namespace_dir("privns")
    _write_ns_toml(
        ns_dir,
        "[access]\npublic_read = false\n",
    )

    response = client.get(
        "/api/auth",
        headers={"X-Original-URI": "/privns/proj/1.0/en/"},
        cookies={"session": "not.a.valid.jwt"},
    )
    assert response.status_code == 401


def test_authorization_header_takes_priority_over_session_cookie(
    tmp_path: Path,
) -> None:
    """Ensure Authorization header is checked before the session cookie.

    When both are present the header is used; if the header is malformed
    the request is rejected even if the cookie would be valid.
    """
    client, storage = _make_client(tmp_path)
    storage.create_namespace("privns", public_read=False)
    ns_dir = storage.namespace_dir("privns")
    _write_ns_toml(
        ns_dir,
        "[access]\npublic_read = false\n",
    )

    # Malformed header should cause a 401 despite a session cookie
    # being present — the header takes precedence.
    response = client.get(
        "/api/auth",
        headers={
            "X-Original-URI": "/privns/proj/1.0/en/",
            "Authorization": "NotBearer token",
        },
        cookies={"session": "some.cookie.value"},
    )
    assert response.status_code == 401


def test_public_namespace_sends_no_cache_policy(tmp_path: Path) -> None:
    """Ensure a public namespace leaves caching to the browser default.

    nginx forwards ``X-Docroot-Cache-Control`` as ``Cache-Control``;
    without it, public docs keep their normal caching.
    """
    client, storage = _make_client(tmp_path)
    storage.create_namespace("pubns", public_read=True)
    _write_ns_toml(
        storage.namespace_dir("pubns"),
        "[access]\npublic_read = true\n",
    )

    response = client.get(
        "/api/auth",
        headers={"X-Original-URI": "/pubns/proj/ref/latest/en/"},
    )

    assert response.status_code == 200
    assert "X-Docroot-Cache-Control" not in response.headers


def test_private_namespace_sends_private_no_cache(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Ensure a granted private read asks nginx to forbid cache reuse.

    With ``private, no-cache`` the browser revalidates every page,
    so after logout the gate answers 401 instead of the browser
    showing a cached copy.
    """
    from app import auth as auth_mod
    from app.auth import AuthContext

    client, storage = _make_client(tmp_path)
    storage.create_namespace("privns", public_read=False)
    _write_ns_toml(
        storage.namespace_dir("privns"),
        'creator = "user@example.com"\n[access]\npublic_read = false\n',
    )
    context = AuthContext(subject="user@example.com", roles=[], raw_token="valid.jwt")
    monkeypatch.setattr(auth_mod, "validate_token", lambda token, settings: context)

    response = client.get(
        "/api/auth",
        headers={"X-Original-URI": "/privns/proj/ref/latest/en/"},
        cookies={"session": "valid.jwt"},
    )

    assert response.status_code == 200
    assert response.headers["X-Docroot-Cache-Control"] == ("private, no-cache")
