# CI Publishing

Checks that a pipeline identity can publish exactly where its
role has write access, both as releases and as floating docs.

Stack: `task stack-up` for part one, `task stack-up:oidc` for
part two.  See the [overview](index.md) for setup.  The pipeline identity
holds the role `docroot-publisher`.

## Part one: generated token

::::{runbook} token
:::{step} Prepare a namespace for the pipeline
As alice create the namespace `Product` (public read) and grant
the publisher role write access:

```bash
curl -s -o /dev/null -w '%{http_code}\n' -X PUT \
  -H "Authorization: Bearer $ALICE" \
  -H 'Content-Type: application/json' \
  -d '{"role":"docroot-publisher","read":true,"write":true}' \
  $B/api/namespaces/product/acl/roles/docroot-publisher
```

**Expect:** `204`.
:::

:::{step} Publish a release
```bash
curl -s -w '\n%{http_code}\n' -X POST \
  -H "Authorization: Bearer $PUBLISHER" \
  $B/api/namespaces/product/projects/app/upload \
  -F file=@$C/ok-1.0.0-en.zip -F version=1.0.0 \
  -F locale=en -F ref=latest
```

**Expect:** `201`; the project `app` was created on the fly and
lists `1.0.0` with `latest`.
:::

:::{step} Publish floating docs
```bash
curl -s -w '\n%{http_code}\n' -X POST \
  -H "Authorization: Bearer $PUBLISHER" \
  $B/api/namespaces/product/projects/app/upload \
  -F file=@$C/main-a-en.zip -F build=a1b2c3 \
  -F built_at=2026-01-02T03:04:05Z -F locale=en -F ref=main
```

**Expect:** `201`; the version list shows "build a1b2c3" with the
chip `main`, and **Built** shows 2 January 2026, not today.
:::

:::{step} Timestamps need a time zone
Repeat the floating upload with `-F built_at=2026-01-02T03:04:05`
(no `Z`).

**Expect:** `400`, naming `built_at`.
:::

:::{step} A build needs a key and a ref
Repeat the floating upload twice: once without `-F build=a1b2c3`,
once without `-F ref=main`.

**Expect:** `400` both times.
:::

:::{step} No write access elsewhere
As alice create the namespace `Other` (public read, no roles
granted), then repeat the release upload against
`$B/api/namespaces/other/projects/app/upload`.

**Expect:** `403`; `Other` has no project `app`.
:::

:::{step} No token, no upload
Repeat the release upload without the `Authorization` header.

**Expect:** `401`.
:::

:::{step} The publisher cannot widen its reach
Write covers content only.  Try to make `Product` private, to
grant the publisher more, and to take `Product` over:

```bash
try_as_publisher() {
  curl -s -o /dev/null -w '%{http_code}\n' -X "$1" \
    -H "Authorization: Bearer $PUBLISHER" \
    -H 'Content-Type: application/json' -d "$3" \
    "$B/api/namespaces/product/$2"
}
try_as_publisher PATCH acl '{"public_read":false,"browsable":false}'
try_as_publisher PUT acl/roles/docroot-publisher \
  '{"role":"docroot-publisher","admin":true}'
try_as_publisher PATCH owner '{}'
```

**Expect:** `403` three times; alice still owns `Product`.
:::

:::{step} The uploader is recorded
```bash
docker compose -p compose exec api cat \
  /data/namespaces/product/projects/app/versions/1.0.0/en/metadata.toml
```

**Expect:** `uploader_subject = "ci"`.
:::
::::

## Part two: client-credentials grant

Restart with `task stack-down -- -v` and `task stack-up:oidc`.
Log in as alice through **Login with OIDC**, create `Product`
again and grant `docroot-publisher` write access as in part one.
Use alice's Keycloak token as `$ALICE`: in the browser's
developer tools it is the local-storage entry `docroot_token`.

::::{runbook} oidc
:::{step} Get a pipeline token from Keycloak
```bash
export PUBLISHER=$(curl -s \
  http://localhost:8080/realms/docroot/protocol/openid-connect/token \
  -d grant_type=client_credentials -d client_id=docroot-cli \
  -d client_secret=docroot-cli-dev-secret \
  | python3 -c 'import json,sys; print(json.load(sys.stdin)["access_token"])')
curl -s -H "Authorization: Bearer $PUBLISHER" $B/api/me
```

**Expect:** `/api/me` lists the role `docroot-publisher`.
:::

:::{step} Publish with the Keycloak token
Run the release upload from part one.

**Expect:** `201`, and `1.0.0` with `latest` in the UI.
:::

:::{step} A tampered token is refused
Change one character in the middle of `$PUBLISHER` and upload
again.

**Expect:** `401`.
:::
::::
