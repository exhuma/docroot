#!/usr/bin/env python3
"""Probe the static documentation auth gate of a running stack.

Seeds a public and a private namespace through the API, then
requests documentation URLs through nginx, anonymously and with a
``session`` cookie, and compares each status code with the expected
one.  The traversal rows check that nginx authorizes the namespace
it serves, not the first segment of the raw request path.  The last
row uploads to the public namespace with a version name that climbs
into the private one; the API must reject it, or the new ref would
serve private docs under the public ACL.  The cache rows check that
private docs are sent with ``Cache-Control: private, no-cache``, so
a browser asks again after logout instead of showing a cached page,
and that public docs are sent without it.

Usage::

    python scripts/probe_docs_auth.py --token TOKEN \\
        [--base-url http://localhost] [--prefix probe]

``TOKEN`` is any JWT the API accepts.  Its subject becomes the
creator of the probe namespaces and may therefore read the private
one.  With the development JWKS, ``scripts/gen_dev_token.py`` mints
one.  Run the probe against a disposable stack only.

Exit status is 1 when any row differs from its expectation.
"""

import argparse
import http.client
import io
import json
import sys
import uuid
import zipfile
from urllib.parse import urlsplit

PROJECT = "proj"
PRIVATE_CACHE_CONTROL = "private, no-cache"


def _request(
    base_url: str,
    method: str,
    path: str,
    headers: dict[str, str] | None = None,
    body: bytes | None = None,
) -> tuple[int, str]:
    """Send one request with *path* verbatim.

    :param base_url: Stack origin, e.g. ``http://localhost``.
    :param method: HTTP method.
    :param path: Raw request target, sent without normalisation.
    :param headers: Extra request headers.
    :param body: Request body.
    :returns: HTTP status code and ``Cache-Control`` header value,
        empty when the header is absent.
    """
    parts = urlsplit(base_url)
    connection_class = (
        http.client.HTTPSConnection
        if parts.scheme == "https"
        else http.client.HTTPConnection
    )
    connection = connection_class(parts.hostname, parts.port, timeout=10)
    try:
        connection.request(method, path, body=body, headers=headers or {})
        response = connection.getresponse()
        response.read()
        return response.status, response.getheader("Cache-Control", "")
    finally:
        connection.close()


def _upload_body(version: str, locale: str, ref: str) -> tuple[bytes, str]:
    """Build a multipart upload body with a minimal docs archive.

    :param version: Value of the ``version`` form field.
    :param locale: Value of the ``locale`` form field.
    :param ref: Value of the ``ref`` form field.
    :returns: Tuple of body bytes and ``Content-Type`` header value.
    """
    archive = io.BytesIO()
    with zipfile.ZipFile(archive, "w") as zf:
        zf.writestr("index.html", "<h1>probe</h1>")
        zf.writestr("asset.txt", "probe asset")
    boundary = uuid.uuid4().hex
    chunks = []
    for name, value in (("version", version), ("locale", locale), ("ref", ref)):
        chunks.append(
            f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"'
            f"\r\n\r\n{value}\r\n".encode()
        )
    chunks.append(
        f"--{boundary}\r\nContent-Disposition: form-data; name="
        '"file"; filename="docs.zip"\r\nContent-Type: application/zip'
        "\r\n\r\n".encode()
        + archive.getvalue()
        + f"\r\n--{boundary}--\r\n".encode()
    )
    return b"".join(chunks), f"multipart/form-data; boundary={boundary}"


def _seed(base_url: str, token: str, namespace: str, public: bool) -> None:
    """Create *namespace* with one version and a ``latest`` ref.

    Re-running is harmless: an existing upload answers 409.

    :param base_url: Stack origin.
    :param token: JWT used as bearer token.
    :param namespace: Namespace slug to create.
    :param public: Value for ``public_read`` and ``browsable``.
    :raises SystemExit: If the API rejects a seeding request.
    """
    auth = {"Authorization": f"Bearer {token}"}
    flags = {"public_read": public, "browsable": public}
    json_headers = {**auth, "Content-Type": "application/json"}
    body, content_type = _upload_body("1.0", "en", "latest")
    steps = [
        ("POST", "/api/namespaces", json.dumps({"name": namespace, **flags})),
        ("PATCH", f"/api/namespaces/{namespace}/acl", json.dumps(flags)),
    ]
    for method, path, payload in steps:
        data = payload.encode()
        status, _ = _request(base_url, method, path, json_headers, data)
        if status not in (201, 204):
            sys.exit(f"Seeding failed: {method} {path} -> {status}")
    upload = f"/api/namespaces/{namespace}/projects/{PROJECT}/upload"
    status, _ = _request(
        base_url, "POST", upload, {**auth, "Content-Type": content_type}, body
    )
    if status not in (201, 409):
        sys.exit(f"Seeding failed: POST {upload} -> {status}")


def _rows(public: str, private: str) -> list[tuple[str, bool, int]]:
    """Return the probe matrix as ``(path, with_cookie, expected)``.

    :param public: Slug of the publicly readable namespace.
    :param private: Slug of the private namespace.
    :returns: Probe rows.
    """
    rows = []
    for namespace, anonymous in ((public, 200), (private, 401)):
        for suffix in (
            "1.0/en/",
            "ref/latest/en/",
            "ref/latest/en/asset.txt",
            "docs/latest/en",
        ):
            path = f"/{namespace}/{PROJECT}/{suffix}"
            rows.append((path, False, anonymous))
            if namespace == private:
                rows.append((path, True, 200))
    target = f"{private}/{PROJECT}"
    for prefix in (
        f"/{public}/../",
        f"/{public}/%2e%2e/",
        f"/{public}/%2E%2E/",
        f"/{public}/.%2e/",
        f"/{public}/x/../../",
        f"/{public}/./../",
        f"/{public}/..//",
    ):
        rows.append((f"{prefix}{target}/ref/latest/en/", False, 401))
    rows += [
        (f"/{public}/../{target}/1.0/en/", False, 401),
        (f"/{public}/../{target}/ref/latest/en/asset.txt", False, 401),
        (f"/{public}/../{target}/ref/latest/en/?x=1", False, 401),
        (f"/{public}/../{target}/docs/latest/en", False, 401),
        (f"/{public}/..%2F{target}/ref/latest/en/", False, 401),
        (f"/{public}%2F..%2F{target}/ref/latest/en/", False, 401),
        (f"/{public}/{PROJECT}/1.0%0d%0aX-Injected:%201/en/", False, 400),
    ]
    return rows


def _cache_rows(public: str, private: str) -> list[tuple[str, bool, str]]:
    """Return the cache rows as ``(path, with_cookie, expected)``.

    *expected* is the ``Cache-Control`` value; empty means absent.
    Public docs under a ref URL get ``no-cache``: the ref can move.

    :param public: Slug of the publicly readable namespace.
    :param private: Slug of the private namespace.
    :returns: Cache rows.
    """
    rows = []
    for suffix in ("1.0/en/", "ref/latest/en/asset.txt", "docs/latest/en"):
        public_cache = "no-cache" if suffix.startswith("ref/") else ""
        rows.append((f"/{public}/{PROJECT}/{suffix}", False, public_cache))
        rows.append((f"/{private}/{PROJECT}/{suffix}", True, PRIVATE_CACHE_CONTROL))
    return rows


def _plant_ref(base_url: str, token: str, public: str, private: str) -> int:
    """Try to upload a ref in *public* that points into *private*.

    :param base_url: Stack origin.
    :param token: JWT with write access to *public*.
    :param public: Slug of the publicly readable namespace.
    :param private: Slug of the private namespace.
    :returns: HTTP status of the upload; 400 when it is rejected.
    """
    version = f"../../../../{private}/projects/{PROJECT}/versions/1.0"
    body, content_type = _upload_body(version, "zz", "planted")
    headers = {"Authorization": f"Bearer {token}", "Content-Type": content_type}
    path = f"/api/namespaces/{public}/projects/{PROJECT}/upload"
    return _request(base_url, "POST", path, headers, body)[0]


def _report(expected: int | str, actual: int | str, who: str, what: str) -> int:
    """Print one matrix row and return 1 if it failed, else 0.

    :param expected: Expected status code or header value.
    :param actual: Observed status code or header value.
    :param who: Credentials used for the request.
    :param what: Request description, usually its path.
    :returns: Failure count of this row.
    """
    verdict = "ok" if actual == expected else "FAIL"
    print(f"{verdict:4} {expected or '-'} {actual or '-'} {who:6} {what}")
    return int(actual != expected)


def main() -> None:
    """Seed the probe namespaces, run the matrix and report."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--base-url", default="http://localhost")
    parser.add_argument("--token", required=True)
    parser.add_argument("--prefix", default="probe")
    args = parser.parse_args()

    public, private = f"{args.prefix}-public", f"{args.prefix}-private"
    _seed(args.base_url, args.token, public, public=True)
    _seed(args.base_url, args.token, private, public=False)

    failures = 0
    cookie = {"Cookie": f"session={args.token}"}
    for path, with_cookie, expected in _rows(public, private):
        headers = cookie if with_cookie else {}
        actual, _ = _request(args.base_url, "GET", path, headers)
        who = "cookie" if with_cookie else "anon"
        failures += _report(expected, actual, who, path)
    for path, with_cookie, expected_cache in _cache_rows(public, private):
        headers = cookie if with_cookie else {}
        status, cache = _request(args.base_url, "GET", path, headers)
        who = "cookie" if with_cookie else "anon"
        what = f"Cache-Control ({status}) {path}"
        failures += _report(expected_cache, cache, who, what)
    actual = _plant_ref(args.base_url, args.token, public, private)
    failures += _report(400, actual, "bearer", "upload: ref into private")
    print(f"{failures} failure(s)")
    sys.exit(1 if failures else 0)


if __name__ == "__main__":
    main()
