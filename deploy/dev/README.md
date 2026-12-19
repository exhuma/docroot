# Development Auth Files

Files for local development only.  **Do not use these keys or
this realm in production.**

## Files

- `dev_key.pem` — RSA private key (signs development JWTs)
- `jwks.json` — JWKS with the corresponding public key
  (used by the backend to verify tokens in dev)
- `keycloak-realm.json` — realm imported by the Keycloak overlay
  (`task stack-up:oidc`)

## Usage

`task stack-up` starts the stack without an identity provider; the
API trusts `jwks.json`.  `task gen-token -- --as alice` prints a
token signed with `dev_key.pem` to paste into the UI.  See the
"Development Setup" section of the operator manual for both
stacks.

When running the backend outside Docker, point it at the key file:

```
DOCROOT_API_OAUTH_JWKS_URL=file:///absolute/path/to/deploy/dev/jwks.json
```
