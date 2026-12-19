# Upgrade Guide

Steps to take when moving an existing installation to a newer
release.  Fresh installations can skip this page.

## From 1.2.x

### Reserved version names

Version names starting with `@` are now reserved for builds, and
uploads using such a name are refused.  Before upgrading, check
that no existing version uses one:

```bash
ls -d /data/namespaces/*/projects/*/versions/@* 2>/dev/null
```

The command prints nothing when there is nothing to do.  Rename
any version it lists (re-upload under a new name, then delete the
old one) before upgrading.

### Upload timestamps need a time zone

An upload's `upload_timestamp` field, if given, must now be an ISO
8601 time with a time zone, for example `2026-12-19T14:00:00Z`.  A
time without one is refused with 400.  Check CI jobs that set the
field.

### Namespace owner fields renamed

The person holding a namespace is now its *owner*.  In each
`namespace.toml`, the keys `creator` and `creator_display_name` are
now `owner` and `owner_display_name`, and the namespace list API
returns them under the new names.  A namespace still using the old
keys has no owner after the upgrade.  Rename them before starting
the new release:

```bash
sed -i -e 's/^creator = /owner = /' \
  -e 's/^creator_display_name = /owner_display_name = /' \
  /data/namespaces/*/namespace.toml
```

API clients that read `creator` from `GET /api/namespaces` must read
`owner` instead.

### Admin permission for access rules

Changing a namespace's roles, its `public_read` and `browsable`
flags or its owner now needs the new `admin` permission.  Before,
`write` was enough.  After the upgrade only the owner of each
namespace has admin until you grant it.  Find the namespaces where
a role has write:

```bash
grep -l 'write = true' /data/namespaces/*/namespace.toml
```

For each role that should keep managing access, add
`admin = true` to its `[[access.roles]]` entry, or let the
namespace's owner tick **Admin** in **Manage Access**.  Roles
used by CI publishers should keep only `write`.

### Issuer validation (recommended)

The API can now check the `iss` claim of tokens.  Set
`DOCROOT_API_OAUTH_ISSUER` to your IDP's issuer to enable it; see
the "Issuer validation" section of the operator manual.  Left
empty, tokens are accepted from any issuer, as before.

### Compose files from this repository

`deploy/compose/docker-compose.yml` no longer mounts the
development key set at `/jwks.json`.  If your deployment used
that mount, point `DOCROOT_API_OAUTH_JWKS_URL` at your IDP
instead; the development key must never be trusted in
production.
