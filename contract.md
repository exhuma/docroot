# Implementation Contract — Versioned Static Documentation Host (v1)

This contract defines scope, structure, invariants, and acceptance criteria for
an autonomous coding agent.

---

# 1. Scope of v1

## Included

* Namespace management (single-level only)
* Project management
* Version + locale upload (ZIP with `index.html` at root)
* Refs: named, movable pointers to versions, stored as symlinks
* Builds named by the uploader and published through a ref, deleted
  once no ref points to them
* Per-version locale variants (`en` base locale in v1)
* Static hosting under `/namespace/project/version/locale/`
* Filesystem-backed storage only
* OAuth2 JWT validation (resource server behavior)
* TOML-based namespace ACL
* Hardlink-based sharing of unchanged locales between successive
  builds of a ref
* nginx static serving + rate limiting
* VueJS + Vuetify UI for browsing and upload
* Multi-image deployment stack (one process per container)
* Single mounted volume `/data`

## Explicitly Excluded (must not be implemented)

* Semver parsing or sorting
* Automatic latest detection
* Full-text search
* S3 backend
* CAS storage
* Quota enforcement
* Audit logging
* Cryptographic immutability enforcement

Architecture must not prevent these later.

---

# 2. System Architecture

## Runtime Model

Multiple containers (or equivalent stack deployment), with exactly one long-running
process per container.

Minimum service split:

* FastAPI (uvicorn)
* nginx (reverse proxy + static serving)

Shared directory:

```
/data
```

No database.
No background workers.
No external dependencies except OAuth JWKS endpoint.

---

# 3. Filesystem Specification (Authoritative Data Model)

Root:

```
/data/namespaces/<namespace>/projects/<project>/versions/<version>/<locale>/
```

Each locale directory under a version:

* MUST contain `index.html`
* MAY contain arbitrary files
* MUST contain system-generated `metadata.toml`

Project directory:

```
/data/namespaces/<namespace>/projects/<project>/
  project.toml
  versions/
  refs/
    <ref> -> ../versions/<version>   (symlink)
```

`project.toml` fields:

```
display_name = "<human-readable project name>"
versioning = "<scheme>"
```

The ``versioning`` field is optional.  Supported values: ``semver``,
``calver``, ``pep440``, or a custom regex pattern with named groups used
for sort-key construction.  When absent, versions are listed in
lexicographic order.

Version directory:

```
/data/namespaces/<namespace>/projects/<project>/versions/<version>/
  en/
  fr/
  de/
  ...
```

A version is either *named* (its name was given at upload, e.g.
`1.2.0`) or a *build* published through a ref (see section 6).  A
build's directory is `@` followed by the build key the uploader
chose.

Namespace directory:

```
/data/namespaces/<namespace>/
  namespace.toml
  projects/
```

`namespace.toml` top-level fields include:

```
owner = "<subject>"
owner_display_name = "<display name>"
display_name = "<human-readable namespace name>"
```

Note: the ``versioning`` field has moved to ``project.toml``.  Any
``versioning`` entry that still exists in ``namespace.toml`` is used as a
fallback when the project does not specify its own scheme.

---

# 4. Naming Rules

Namespace and project names accept free-form UTF-8 text (the
*display name*).  The server derives a URL-safe *slug* from the
display name by:

1. Applying NFKD Unicode normalisation and stripping combining marks.
2. Lowercasing.
3. Replacing any run of characters outside `[a-z0-9_]` with a
   single hyphen.
4. Stripping leading and trailing hyphens.

The slug is used as the filesystem directory name and URL path
segment.  The display name is stored in the respective TOML file.
A 400 error is returned when no alphanumeric characters remain after
slugification.

Slugs are unique: a namespace slug across the instance, a project
slug within its namespace.  Creating a namespace or project whose
slug already exists fails with 409 and leaves the existing one
unchanged, whoever asks.  An upload to an existing project adds to
that project.

Display name constraints:

```
min_length = 1
max_length = 200
```

Version:

```
[a-zA-Z0-9._-]+
```

Version names starting with `@` are reserved for builds and MUST be
rejected on upload.  A build key follows the version naming rules.

Locale:

```
[a-z]{2}
```

Locale is mandatory for uploads and resolution. In v1, `en` is the base locale and primary fallback locale.

Reject invalid input with 400.

No nesting in namespaces.

---

# 5. Storage Abstraction Layer (Mandatory)

All filesystem operations MUST go through a storage service interface.

Required interface methods:

* `create_namespace(name)`

* `delete_namespace(name)`

* `list_namespaces()`

* `create_project(namespace, project)`

* `delete_project(namespace, project)`

* `list_projects(namespace)`

* `create_version(namespace, project, version, locale, source_dir, ref, uploader_subject, upload_timestamp, built_at)`

* `create_build(namespace, project, build_key, ref, locale, source_dir, uploader_subject, upload_timestamp, built_at)`

* `delete_version(namespace, project, version, locale)`

* `list_versions(namespace, project)`

* `list_locales(namespace, project, version)`

* `set_ref(namespace, project, ref, version)`

* `delete_ref(namespace, project, ref)`

* `list_refs(namespace, project)`

* `resolve_version(namespace, project, version_or_alias, locale)`

API handlers MUST NOT perform direct filesystem operations.

---

# 6. Upload Contract

Endpoint:

```
POST /api/namespaces/{namespace}/projects/{project}/upload
```

Multipart form:

* `file`: zip archive
* `version`: string (optional; see below)
* `build`: build key string (optional; instead of `version`)
* `locale`: 2-letter lowercase string (required)
* `ref`: string (optional; required with `build`)
* `uploader_subject`: string (optional)
* `upload_timestamp`: ISO 8601 time with a time zone (optional;
  defaults to now)
* `built_at`: ISO 8601 time with a time zone at which the docs were
  built, e.g. the commit time (optional)
* `versioning`: versioning scheme string (optional; used when creating the
  project implicitly, or to validate the stored scheme has not changed)
* `force`: boolean (optional, default false; bypasses versioning-scheme
  mismatch check)

An upload takes one of two forms:

* **Named version** (`version` given): installs the archive as
  `version`+`locale`.  If `ref` is also given, the ref is set to the
  version afterwards.
* **Build** (`build` and `ref` given, `version` absent): installs
  the archive as `locale` of the build named by the `build` key and
  moves the ref to it (see "Refs and builds" below).

Validation:

* Namespace exists
* Locale is valid per naming rules
* Exactly one of `version` and `build` is given; `build` comes with
  a `ref`
* `version`, if given, does not start with `@`
* Version+locale, or build+locale, does not already exist
* `upload_timestamp` and `built_at`, if given, carry a time zone
* Write permission granted
* ZIP contains top-level `index.html`
* No path traversal entries
* Max extracted size enforcement
* Max file count enforcement

Upload archive requirements:

* Archive must be system-agnostic documentation content.
* `metadata.toml` in the archive, if present, MUST NOT be trusted as API metadata input.
* Metadata values are supplied via POST form fields (or derived by server defaults), then written by the server.

Extraction process:

1. Extract to temp dir inside same filesystem.
2. Generate internal `metadata.toml` from POST metadata fields and server defaults.
3. Atomic rename into the final location (the locale directory of a
   named version or of a build).
4. If `ref` is given, atomically update its symlink.

The installed content is exactly the archive content plus
`metadata.toml`.  Nothing from an earlier upload is carried into it,
so a file removed from the documentation disappears with the next
upload.

At no point may partial versions become visible.

## Refs and builds

A ref is a named, movable pointer to a version, comparable to a git
branch.  Several refs may point to the same version.

A build groups the locales of one state of the documentation.  The
uploader names it with a build key, such as a commit SHA, a tag or a
pipeline ID: only the uploader knows which uploads belong together.
A key that is reused for new content (a branch name) cannot group
locales, because the server cannot tell an old locale from a new
one.  Projects without such identifiers need their own rule for
choosing keys.

An upload with a build key:

1. Installs the archive as `locale` of the build.  The other locales
   of that build stay; locales of other builds are never carried
   over.
2. Refuses a locale the build already has (409), like a named
   version.
3. Moves the ref to the build atomically.

A link that must always show the same content uses a named version.
A ref shows the latest build or release it was moved to.

Cleanup: whenever a ref is moved or deleted, a build that no ref
points to any more is deleted.  Named versions are never deleted by
ref changes.

Ref updates, build installs and cleanup for one project MUST be
serialized (for example with a per-project file lock), so that
cleanup cannot delete a build between installing a locale and
pointing a ref at it.

---

# 7. Version Resolution Rules

`resolve_version(namespace, project, version_or_alias, locale)`:

* If `version_or_alias` names a ref:

  * Resolve symlink target.
  * 404 if the target is missing.
* Else:

  * Must match existing directory.

Locale resolution for the resolved version:

1. Try requested locale.
2. If missing, try `en`.
3. If missing, pick any existing locale for that version (deterministic order).
4. If none exists, return 404.

This function MUST be used everywhere.

---

# 8. ACL Specification

Each namespace MUST contain:

```
namespace.toml
```

Structure:

```
[access]
public_read = true|false

[[access.roles]]
role = "<role>"
read = true|false
write = true|false
admin = true|false
```

Rules:

* If `public_read=true`, no token required for read.
* Write always requires valid JWT.
* If role matches and write=true → upload allowed.
* Write covers content: creating and deleting projects, uploads,
  deleting versions, setting and deleting refs.
* Admin covers access: reading and changing roles, the
  `public_read` and `browsable` flags, and taking ownership.  It
  implies read and write.  Write alone never grants admin.
* The owner has read, write and admin; only the owner may
  delete the namespace.

Ownership model:

* Any authenticated user may create a namespace and becomes its
  owner.  No role is needed.
* There is no instance-wide administrator.  Every permission is
  granted by a namespace's own ACL.
* The owner hands a namespace over by giving admin to a role the
  successor holds; the successor then takes ownership.  The same
  path recovers a namespace whose owner has left.
* Role matching is exact string match.

ACL must be:

* Parsed on demand
* Cached in memory
* Invalidated on file mtime change

No in-memory mutation allowed.

---

# 9. OAuth Resource Server Behavior

Environment variables:

```
OAUTH_JWKS_URL
OAUTH_AUDIENCE
OAUTH_ROLE_EXTRACTOR
```

Requirements:

* Validate JWT signature via JWKS
* Validate expiration
* Validate audience
* Keep token validation centralized and IDP-agnostic
* Extract roles via pluggable role-extractor
* Role extractor configuration is extractor-specific; claim paths are owned by the extractor
* Call role extractor with the raw token value after validation
* Call role extractor with authentication context sufficient for opaque-token introspection
* Authentication context MUST include issuer and audience, and MAY include introspection endpoint and client credentials depending on extractor needs
* v1 MUST include keycloak-compatible role extraction
* Architecture MUST allow additional extractors for github, gitlab, and azure IDPs later
* Attach authenticated principal to request context
* A token that fails validation makes the request anonymous; it
  never denies what an anonymous request may do

No session storage.
Stateless only.

A stateless browser cookie carrying a JWT for nginx auth bridging is
permitted. This does not constitute server-side session storage.

---

# 10. Static Hosting Rules

Public route:

```
/{namespace}/{project}/{version}/{locale}/
```

nginx responsibilities:

* Serve static files from `/data` after authorization is
  confirmed via `auth_request`.
* Delegate every static-file request to `GET /api/auth`
  (FastAPI) before serving.  Access is denied if FastAPI
  returns 401 or 403.
* Rate limit upload endpoints.
* Enforce max body size.
* Optional sub_filter rewriting (feature toggle via config).

FastAPI responsibilities:

* Expose `GET /api/auth` as the nginx `auth_request` gate.
* Extract the namespace from the ``X-Original-URI`` header
  and evaluate the namespace ACL.
* Return 200 (allow), 401 (unauthenticated), or 403
  (forbidden).

FastAPI must not serve large static files directly.

---

# 11. UI Requirements (Vue + Vuetify)

Views:

1. Namespace list
2. Project list
3. Version list
4. Upload dialog
5. Documentation iframe view

Behavior:

* Version selector dropdown
* Locale selector in the documentation overlay, scoped to selected version
* Refs clearly labeled on the versions they point to
* Builds shown by their key and upload time, with their refs
* Upload enabled only with write permission, access management only
  with admin permission; otherwise shown disabled, with the reason
* Errors never move or cover controls: page errors go to an app-wide
  status bar, dialog errors to a reserved line in the dialog
* The UI learns the caller's permissions from the API
  (`GET /api/namespaces/{namespace}/permissions` and the namespace
  list), never from the token alone
* Upload requires explicit locale (2-letter standard)
* Docs rendered in iframe pointing to locale-aware static path
* If selected locale is missing, UI must gently inform the user and apply fallback order: requested locale -> `en` -> any available locale -> 404
* If fallback occurs, UI must indicate which locale is currently shown

UI internationalization:

* UI chrome can be translated into English, French, and German
* Documentation locale selection is independent from UI language

UI must rely entirely on REST API.
No filesystem assumptions.

### OIDC UI Mode

When OIDC login is enabled:

* The browser UI acts as a separate OIDC public client.
* The UI uses Authorization Code + PKCE.
* The API remains a stateless JWT resource server.
* Any cookie used for docs access is a stateless browser-to-nginx
  bridge and not server-side session storage.

---

# 12. Security Requirements

Mandatory protections:

* Path normalization for all inputs
* Reject traversal attempts
* Reject overwriting existing version+locale artifacts
* Reject invalid ZIP structure
* Reject symlink entries in ZIP
* Extraction must not follow symlinks
* No executable code execution
* Atomic directory renames only

---

# 13. Concurrency Guarantees

Must handle:

* Concurrent uploads to different projects
* Concurrent uploads to same project (different versions and/or locales)

Must prevent:

* Two uploads creating same version+locale artifact
* Concurrent uploads to the same ref losing a locale

Implementation may use:

* File locks
* Atomic directory creation semantics

No global locks allowed.

---

# 14. Docker Requirements

Multiple Docker images and containers (stack deployment) are required when more
than one process is needed.

Must:

* Provide at least one image per long-running service process
* Keep FastAPI and nginx in separate containers
* Expose nginx on port 80
* Share one external volume: `/data`

All containers must support starting with empty `/data`.

---

# 15. Metadata Stub (Extension Compatibility)

Each version+locale artifact MUST include:

```
metadata.toml
```

Fields:

```
upload_timestamp
uploader_subject
locale
built_at  (only when the upload gave one)
```

Both timestamps are stored in UTC.  The version list shows each
version's build time, or its upload time when none was given.

Nothing else required in v1.

Future features must rely on this file.

---

# 16. Acceptance Criteria

System is complete when:

* Namespaces can be created and deleted.
* Projects can be created and deleted.
* ZIP upload works.
* Version+locale artifacts are immutable.
* Refs work; moving or deleting a ref deletes a build that no ref
  points to any more.
* Static hosting works under prefixed locale-aware route.
* ACL enforcement works for both API and static file routes.
* Static documentation requests are gated by nginx
  ``auth_request`` delegating to ``GET /api/auth``.
* Public namespaces work without JWT.
* Locale-aware resolution and fallback work
  (requested -> `en` -> any -> 404).
* Missing locale is shown gently in UI when fallback is used.
* Invalid uploads are rejected safely.
* System runs as a multi-container stack with one process per
  container.
* Restart does not lose data.
* Successive builds of a ref share unchanged locales via hardlinks
  (verified by inode).

---

# 17. Non-Functional Requirements

* No blocking CPU-heavy work on main event loop.
* Extraction may use threadpool.
* Codebase must have clear service boundaries.
* No direct filesystem calls outside storage layer.
* No ORM.
* No database driver installed.

---

# 18. Architectural Invariants (Must Never Be Violated)

* Filesystem is the source of truth.
* API layer does not depend on directory layout.
* Version resolution always passes through resolver.
* All writes are atomic.
* Version+locale artifacts are immutable.
* Storage backend replaceable in future.
* Role extraction is pluggable and independent from token validation.
