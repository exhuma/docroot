# Frozen and Floating Docs

Checks that released versions never change, that refs move, and
that a ref holding a build (floating docs) leaves nothing behind
when it advances.

Stack: `task stack-up`.  See the [overview](index.md) for setup.  As alice,
create the namespace `Product` (public read) and the project
`App` with versioning scheme **Semantic versioning**.  Uploads
use the upload dialog; mind the upload limit.

::::{runbook}
:::{step} Publish a release with a ref
Upload `ok-1.0.0-en.zip` as `1.0.0`, locale `en`, ref `stable`.

**Expect:** `1.0.0` carries the chip `stable`.
:::

:::{step} A release is frozen
Upload `ok-1.1.0-en.zip` as `1.0.0`, locale `en`.

**Expect:** refused, "already exists";
<http://localhost/product/app/1.0.0/en/> still shows "Demo docs
1.0.0 en".
:::

:::{step} Moving a ref keeps the release
Upload `ok-1.1.0-en.zip` as `1.1.0`, ref `stable`.

**Expect:** `stable` moved to `1.1.0`;
<http://localhost/product/app/ref/stable/en/> shows 1.1.0, and
`1.0.0` is still listed and readable.
:::

:::{step} Publish floating docs
Upload `main-a-en.zip` with the version left **empty**, build key
`a1` and ref `main`.

**Expect:** a row "build a1" with the chip `main` and its upload
time; <http://localhost/product/app/ref/main/en/old.html> shows
"Old page (main A)".
:::

:::{step} Advancing leaves no residue
Upload `main-b-en.zip`, version empty, build key `b2`, ref `main`.

**Expect:** `ref/main/en/` shows "Demo docs main B en",
`ref/main/en/old.html` is 404, and the list has a single build
row, "build b2".
:::

:::{step} The superseded build is gone from storage
```bash
docker compose -p compose exec api \
  ls /data/namespaces/product/projects/app/versions
```

**Expect:** `1.0.0`, `1.1.0` and `@b2`.
:::

:::{step} Another language joins the build
Upload `main-b-de.zip`, version empty, build key `b2`, locale
`de`, ref `main`.

**Expect:** the row "build b2" shows `de` and `en`; both open.
:::

:::{step} A build's locale is frozen
Upload `main-a-en.zip`, version empty, build key `b2`, ref
`main`.

**Expect:** refused, "already exists"; `ref/main/en/` still shows
main B.
:::

:::{step} Promote a build to a second ref
Open **Manage refs** on the build row and assign the new ref
`beta`.  The dialog names the build by its key and warns that
removing its last ref deletes it.

**Expect:** the dialog closes on **Assign**; the build row carries
`main` and `beta`.
:::

:::{step} A new build starts empty
Upload `main-a-en.zip`, version empty, build key `c3`, ref
`main`.

**Expect:** two build rows: "build c3" with `main` and only `en`,
"build b2" with `beta`.  `ref/beta/en/` still shows main B, and
`ref/main/de/` is 404: nothing is carried over from `b2`.
:::

:::{step} Removing the last ref deletes the build
In **Manage refs** of the `b2` build remove `beta`.

**Expect:** that build row disappears; the storage listing from
above shows `@c3` as the only `@…` entry.
:::

:::{step} An open tab follows the ref
Open `main` → `en` in the docs view and keep the tab open.
Upload `main-b-en.zip` with build key `d4` and ref `main`, then
reload the tab.

**Expect:** the tab shows main B; the docs view loads
`/product/app/ref/main/en/`, which is sent with
`Cache-Control: no-cache` (developer tools, Network).
:::

:::{step} Reserved names are refused
Upload `ok-1.0.0-en.zip` with version `@mine`.

**Expect:** an error that names starting with `@` are reserved.
:::
::::
