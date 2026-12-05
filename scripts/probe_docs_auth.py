#!/usr/bin/env python3
"""Probe the static documentation auth gate of a running stack.

Seeds a public and a private namespace through the API, then
requests documentation URLs through nginx, anonymously and with a
``session`` cookie, and compares each status code with the expected
one.  The traversal rows check that nginx authorizes the namespace
it serves, not the first segment of the raw request path.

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


def _request(
    base_url: str,
    method: str,
    path: str,
    headers: dict[str, str] | None = None,
    body: bytes | None = None,
) -> int:
    """Send one request with *path* verbatim and return its status.

    :param base_url: Stack origin, e.g. ``http://localhost``.
    :param method: HTTP method.
    :param path: Raw request target, sent without normalisation.
    :param headers: Extra request headers.
    :param body: Request body.
    :returns: HTTP status code.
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
        return response.status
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
        status = _request(base_url, method, path, json_headers, data)
        if status not in (201, 204):
            sys.exit(f"Seeding failed: {method} {path} -> {status}")
    upload = f"/api/namespaces/{namespace}/projects/{PROJECT}/upload"
    status = _request(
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
        actual = _request(args.base_url, "GET", path, headers)
        verdict = "ok" if actual == expected else "FAIL"
        failures += verdict == "FAIL"
        who = "cookie" if with_cookie else "anon"
        print(f"{verdict:4} {expected} {actual} {who:6} {path}")
    print(f"{failures} failure(s)")
    sys.exit(1 if failures else 0)


if __name__ == "__main__":
    main()
