#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.12"
# dependencies = ["pyjwt[crypto]>=2.8"]
# ///
"""Generate a development JWT for local testing.

Usage::

    uv run scripts/gen_dev_token.py [--as USER] [--sub NAME]
        [--roles ROLE,...] [--client CLIENT] [--client-roles ROLE,...]
        [--shape SHAPE] [--days N] [--audience AUD] [--issuer ISS]

The token is signed with the dev RSA private key at
``deploy/dev/dev_key.pem`` and can be verified by the backend when
``DOCROOT_API_OAUTH_JWKS_URL`` points to ``deploy/dev/jwks.json``.

``--as`` picks a preset user that mirrors the development Keycloak
realm: ``alice`` holds ``docroot-editor``, ``bob`` holds
``docroot-reader``, ``carol`` holds no role and ``ci`` holds
``docroot-publisher`` (the realm's ``docroot-cli`` service
account).  ``--sub`` and ``--roles`` override the preset.

``--shape`` selects the identity provider whose claim layout the
token imitates, so that the matching role extractor can read it.
Only ``keycloak`` exists so far; add a shape with each new
extractor.

Client-scoped roles (``--client`` + ``--client-roles``) are
extracted by the backend as ``<client>/<role>``.  Reference them in
``namespace.toml`` ACL entries using that prefixed form.
"""

import argparse
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).parent.parent

USERS: dict[str, dict[str, str]] = {
    "alice": {"name": "Alice Example", "roles": "docroot-editor"},
    "bob": {"name": "Bob Example", "roles": "docroot-reader"},
    "carol": {"name": "Carol Example", "roles": ""},
    "ci": {"name": "CI publisher", "roles": "docroot-publisher"},
}

try:
    import jwt
    from cryptography.hazmat.primitives.serialization import (
        load_pem_private_key,
    )
except ImportError:
    print(
        "Missing dependencies. Run:\n  uv run scripts/gen_dev_token.py",
        file=sys.stderr,
    )
    sys.exit(1)


def keycloak_claims(
    roles: list[str], client: str, client_roles: list[str]
) -> dict[str, object]:
    """Return role claims laid out the way Keycloak issues them.

    :param roles: Realm roles.
    :param client: Client ID for client-level roles, or empty.
    :param client_roles: Roles scoped to *client*.
    :returns: Claims to merge into the token payload.
    """
    claims: dict[str, object] = {"realm_access": {"roles": roles}}
    if client and client_roles:
        claims["resource_access"] = {client: {"roles": client_roles}}
    return claims


SHAPES = {"keycloak": keycloak_claims}


def split(value: str) -> list[str]:
    """Split a comma-separated option into its non-empty items.

    :param value: Comma-separated text.
    :returns: Stripped, non-empty items.
    """
    return [item.strip() for item in value.split(",") if item.strip()]


def main() -> None:
    """Entry point: parse arguments and print the generated JWT."""
    parser = argparse.ArgumentParser(description="Generate a dev JWT token")
    parser.add_argument(
        "--as",
        dest="user",
        choices=sorted(USERS),
        help="Preset user matching the dev Keycloak realm.",
    )
    parser.add_argument(
        "--sub",
        help="Subject (user identity). Default: the preset, else dev-user",
    )
    parser.add_argument(
        "--roles",
        help="Comma-separated realm roles. Default: the preset's roles",
    )
    parser.add_argument(
        "--client",
        default="",
        help="Client ID for client-level roles.",
    )
    parser.add_argument(
        "--client-roles",
        default="",
        dest="client_roles",
        help="Comma-separated client-level roles.",
    )
    parser.add_argument(
        "--shape",
        choices=sorted(SHAPES),
        default="keycloak",
        help="IDP whose claim layout to imitate. Default: keycloak",
    )
    parser.add_argument(
        "--days",
        type=int,
        default=365,
        help="Token validity in days. Default: 365",
    )
    parser.add_argument(
        "--audience",
        default="docroot-dev",
        help="Token audience. Default: docroot-dev",
    )
    parser.add_argument(
        "--issuer",
        default="docroot-dev",
        help="Token issuer. Default: docroot-dev",
    )
    args = parser.parse_args()

    key_path = ROOT / "deploy" / "dev" / "dev_key.pem"
    if not key_path.exists():
        print(
            f"Dev private key not found: {key_path}",
            file=sys.stderr,
        )
        sys.exit(1)

    private_key = load_pem_private_key(key_path.read_bytes(), password=None)

    preset = USERS.get(args.user or "", {})
    subject = args.sub or args.user or "dev-user"
    roles = split(preset.get("roles", "") if args.roles is None else args.roles)

    now = datetime.now(timezone.utc)
    payload: dict[str, object] = {
        "sub": subject,
        "iss": args.issuer,
        "aud": args.audience,
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(days=args.days)).timestamp()),
        "preferred_username": subject,
        **SHAPES[args.shape](roles, args.client, split(args.client_roles)),
    }
    if "name" in preset:
        payload["name"] = preset["name"]

    token = jwt.encode(
        payload,
        private_key,
        algorithm="RS256",
        headers={"kid": "dev-key-1"},
    )
    print(token)


if __name__ == "__main__":
    main()
