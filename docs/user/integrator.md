# Integrator Guide

This guide is for scripts, CI/CD pipelines, and other
programmatic consumers of the Docroot REST API.

---

## Authentication

### Client-credentials grant

Use the OAuth 2.0 client-credentials grant to obtain a token
without user interaction.

```bash
TOKEN=$(curl -s -X POST \
  "https://idp.example.com/realms/myrealm/\
protocol/openid-connect/token" \
  -d grant_type=client_credentials \
  -d client_id=my-ci-client \
  -d client_secret=MY_SECRET \
  | jq -r .access_token)
```

### Setting up for unattended uploads

Before an unattended pipeline can upload, a human operator
must do the following once:

1. Create the namespace (via the UI or API with a human token).
2. In the namespace ACL, add the confidential client's role
   with write access.

Once a role that maps to the confidential client's token has
write access, uploads work without any further manual steps.
Projects are created automatically on first upload.

---

## Common API Operations

### Create a namespace

```bash
curl -s -X POST \
  "https://docroot.example.com/api/namespaces" \
  -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"name": "myns", "public_read": false}'
```

The URL name is derived from `name` (`"Café Docs"` becomes
`cafe-docs`).  URL names are unique: when one is taken the
request fails with `409` and the existing namespace is not
changed.  The same holds for projects within a namespace.

### Upload documentation

The project is created automatically on first upload.
The namespace must already exist.

```bash
curl -s -X POST \
  "https://docroot.example.com/api/namespaces/myns/\
projects/myproject/upload" \
  -H "Authorization: Bearer $TOKEN" \
  -F "file=@docs.zip" \
  -F "version=1.0.0" \
  -F "locale=en" \
  -F "ref=latest"
```

The ZIP must contain `index.html` at the archive root.

The `ref` field is optional.  Omit it to upload the version
without attaching any ref.  A version and locale can be
uploaded only once.

To publish floating docs, for example on every push to `main`,
give a `build` key and a `ref` instead of `version`:

```bash
curl -s -X POST \
  "https://docroot.example.com/api/namespaces/myns/\
projects/myproject/upload" \
  -H "Authorization: Bearer $TOKEN" \
  -F "file=@docs.zip" \
  -F "build=$CI_COMMIT_SHA" \
  -F "built_at=$(git log -1 --format=%cI)" \
  -F "locale=en" \
  -F "ref=main"
```

`built_at` is optional: the version list shows it as the build
date, or the upload time when it is missing.  It needs a time zone,
as does `upload_timestamp`.

The key names one state of the docs: a commit SHA, a tag or a
pipeline ID, never a branch name.  Upload every locale with the
same key; they form one build, stored as `@<key>`, and the ref
moves to it.  A build locale can be uploaded only once (409).  A
new key starts an empty build, so locales are never carried over
from the previous one, which is deleted unless another ref points
to it.  Version names starting with `@` are reserved for builds
and refused.

---

## Managing Refs

Refs are named, movable pointers to versions (like git
branches).  `latest` is conventional but has no special
meaning.  The `version` of a ref may be a build (`@<key>`);
setting another ref to it promotes that build.

```bash
# Create or update a ref
curl -X PUT \
  -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"version": "1.0.0"}' \
  https://docroot.example.com/api/namespaces/myns/\
projects/myproject/refs/latest

# List all refs for a project
curl -H "Authorization: Bearer $TOKEN" \
  https://docroot.example.com/api/namespaces/myns/\
projects/myproject/refs

# Delete a ref (a named version is not affected; a build
# that no ref points to any more is deleted)
curl -X DELETE \
  -H "Authorization: Bearer $TOKEN" \
  https://docroot.example.com/api/namespaces/myns/\
projects/myproject/refs/latest
```

Deleting a version does **not** remove refs that point to it.
The ref is kept; resolving it returns a 404 until the ref is
updated or deleted.

---

## Access Control

ACL roles can be managed via the API or through the
**Manage Access** button (shield icon) on each namespace
in the UI.  This needs admin permission on the namespace: write
permission, which a CI publisher needs, does not include it.
Without it the button is shown disabled, with the reason.

```bash
# Read current ACL
curl -H "Authorization: Bearer $TOKEN" \
  https://docroot.example.com/api/namespaces/myns/acl

# Grant a role write access
curl -X PUT \
  -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"role": "my-role", "read": true, "write": true}' \
  https://docroot.example.com/api/namespaces/myns/acl/roles/my-role

# Revoke a role
curl -X DELETE \
  -H "Authorization: Bearer $TOKEN" \
  https://docroot.example.com/api/namespaces/myns/acl/roles/my-role
```

---

## REST API Reference

The full API reference is available at `/api/docs` (Swagger UI)
when the backend is running.

### Key endpoints

| Method | Path | Description |
|---|---|---|
| `GET` | `/api/namespaces` | List visible namespaces |
| `POST` | `/api/namespaces` | Create a namespace |
| `DELETE` | `/api/namespaces/{ns}` | Delete (owner only) |
| `GET` | `/api/namespaces/{ns}/permissions` | Caller's permissions |
| `GET` | `/api/namespaces/{ns}/acl` | Read ACL (admin) |
| `PUT` | `/api/namespaces/{ns}/acl/roles/{role}` | Add/update role (admin) |
| `DELETE` | `/api/namespaces/{ns}/acl/roles/{role}` | Remove role (admin) |
| `PATCH` | `/api/namespaces/{ns}/owner` | Take ownership (admin) |
| `GET` | `/api/namespaces/{ns}/projects` | List projects |
| `POST` | `/api/namespaces/{ns}/projects` | Create a project |
| `GET` | `/api/namespaces/{ns}/projects/{p}/versions` | List versions |
| `POST` | `/api/namespaces/{ns}/projects/{p}/upload` | Upload version |
| `GET` | `/api/namespaces/{ns}/projects/{p}/resolve/{v}/{l}` | Resolve |
| `GET` | `/api/namespaces/{ns}/projects/{p}/refs` | List refs |
| `PUT` | `/api/namespaces/{ns}/projects/{p}/refs/{ref}` | Create/update ref |
| `DELETE` | `/api/namespaces/{ns}/projects/{p}/refs/{ref}` | Delete ref |
| `GET` | `/api/oidc-config` | OIDC public client config |
