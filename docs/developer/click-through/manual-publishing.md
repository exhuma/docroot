# Manual Publishing

Checks uploads through the UI: accepted archives install
completely, rejected ones explain why and leave nothing behind.

Stack: `task stack-up`.  See the [overview](index.md) for setup.  As alice,
create the namespace `Uploads` (not public) and the project
`Demo`.  The upload limit applies: about one upload every 12
seconds.

::::{runbook}
:::{step} A valid archive installs
Upload `ok-1.0.0-en.zip` as `1.0.0`, locale `en`.

**Expect:** "Upload successful."; `1.0.0` opens and its
**Install** and **API** links work.
:::

:::{step} A version cannot be overwritten
Upload `ok-1.1.0-en.zip` again as `1.0.0`, locale `en`.

**Expect:** an error that the version already exists; `1.0.0`
still shows "Demo docs 1.0.0 en".
:::

:::{step} Each version holds exactly its archive
Upload `ok-1.2.0-en-no-api-page.zip` as `1.2.0` and open
<http://localhost/uploads/demo/1.2.0/en/api.html>.

**Expect:** 404: nothing from `1.0.0` is carried over.
:::

:::{step} Archive metadata is not trusted
Upload `ok-with-metadata-toml.zip` as `meta`.  It contains a
`metadata.toml` naming the uploader `mallory`.

```bash
docker compose -p compose exec api \
  cat /data/namespaces/uploads/projects/demo/\
versions/meta/en/metadata.toml
```

**Expect:** `uploader_subject = "alice"`.
:::

:::{step} Unusual file names survive
Upload `ok-unicode-names.zip` as `unicode`.  Open
<http://localhost/uploads/demo/unicode/en/> (the docs address
without `/docs/`: the viewer page takes no file path) and append
`Überblick und Ärger.html`.

**Expect:** the page with "ÄÖÜ ß 日本語" loads.
:::

:::{step} The file-count limit is inclusive
Upload `ok-500-files.zip` as `500`.

**Expect:** accepted (exactly 500 files).
:::

:::{step} Rejected archives explain why
Upload each archive as version `bad`, locale `en`:

| Archive | Message mentions |
|---|---|
| `bad-no-index.zip` | top-level index.html |
| `bad-nested-index.zip` | top-level index.html |
| `bad-traversal.zip` | traversal |
| `bad-absolute.zip` | absolute path |
| `bad-symlink.zip` | symlink |
| `bad-501-files.zip` | file count (500) |
| `bad-too-large.zip` | extracted size (500 MB) |
| `bad-not-a-zip.zip` | not a ZIP archive |

**Expect:** each upload fails with a readable message; none
shows a server error.
:::

:::{step} Rejected uploads leave nothing behind
Reload the version list.

```bash
docker compose -p compose exec api ls -A /data/.uploads
```

**Expect:** no version `bad` is listed, and the command prints
nothing.
:::

:::{step} Readers see no upload button
Grant bob's role read access, then log in as bob and open
`Uploads` → `Demo`:

```bash
curl -s -o /dev/null -w '%{http_code}\n' -X PUT \
  -H "Authorization: Bearer $ALICE" \
  -H 'Content-Type: application/json' \
  -d '{"role":"docroot-reader","read":true,"write":false}' \
  $B/api/namespaces/uploads/acl/roles/docroot-reader
```

**Expect:** bob sees the versions but no **Upload** button.
:::
::::
