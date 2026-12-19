# Public Docs

Checks that public documentation is readable by anyone, without
logging in, and that only writers can change it.

Stack: `task stack-up`.  See the [overview](index.md) for setup.

::::{runbook}
:::{step} Create a public namespace as alice
Log in as alice.  On the namespace list click **Create**, enter
`Public Docs`, tick **Public read** and **Browsable**, and
create it.

**Expect:** `Public Docs` appears in the list.
:::

:::{step} Upload a version with a ref
Open `Public Docs`, create a project `Demo`, open it and click
**Upload**.  Choose `ok-1.0.0-en.zip`, version `1.0.0`, locale
`en`, ref `latest`.

**Expect:** version `1.0.0` is listed with the chip `latest`.
:::

:::{step} Browse anonymously
In a private window open <http://localhost>.

**Expect:** `Public Docs` is listed without logging in.  No
upload, create or manage-access controls are shown.
:::

:::{step} Read the docs anonymously
Still anonymous, open `Public Docs` → `Demo` and click the `en`
chip of `1.0.0`.

**Expect:** the page shows "Demo docs 1.0.0 en".
:::

:::{step} Open a direct link anonymously
Open <http://localhost/public-docs/demo/ref/latest/en/>.

**Expect:** the same page, served without a login.
:::

:::{step} A stale login does not hide public docs
In the private window click the login button, **Set token** and
paste `not-a-token`.

**Expect:** `Public Docs` and its docs stay readable, as for an
anonymous visitor.  Log out again afterwards.
:::

:::{step} Anonymous writes are refused
```bash
curl -s -o /dev/null -w '%{http_code}\n' \
  -X POST $B/api/namespaces/public-docs/projects/demo/upload \
  -F file=@$C/ok-1.1.0-en.zip -F version=1.1.0 -F locale=en
```

**Expect:** `401`.
:::

:::{step} Logged-in users without write access are refused
Repeat the upload with `-H "Authorization: Bearer $CAROL"`.

**Expect:** `403`, and no version `1.1.0` appears in the UI.
:::

:::{step} Only writers can use write controls
Log in as carol and open `Public Docs` → `Demo`.

**Expect:** **Upload** and the manage-refs buttons are disabled;
hovering one says it needs write permission.  On the namespace
list, the manage-access (shield) button of `Public Docs` is
disabled and says it needs admin permission.
:::
::::
