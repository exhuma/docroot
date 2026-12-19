# Team Docs

Checks that documentation of a namespace without public read
reaches only the roles named in its access rules, also through
direct links, crafted paths and the browser cache.

Stack: `task stack-up`.  See the [overview](index.md) for setup.  The team
is the role `docroot-reader` (bob); carol is outside it.

::::{runbook}
:::{step} Create a hidden team namespace as alice
Log in as alice, click **Create**, enter `Team Secret`, leave
**Public read** and **Browsable** unticked.

**Expect:** `Team Secret` appears in alice's list.
:::

:::{step} Grant the team read access
The access dialog only lists the signed-in user's own roles, so
grant `docroot-reader` with the API:

```bash
curl -s -o /dev/null -w '%{http_code}\n' -X PUT \
  -H "Authorization: Bearer $ALICE" \
  -H 'Content-Type: application/json' \
  -d '{"role":"docroot-reader","read":true,"write":false}' \
  $B/api/namespaces/team-secret/acl/roles/docroot-reader
```

**Expect:** `204`.
:::

:::{step} Upload the team's docs
As alice, create project `Handbook` in `Team Secret` and upload
`ok-1.0.0-en.zip` as version `1.0.0`, locale `en`, ref
`latest`.

**Expect:** `1.0.0` is listed with `latest`.
:::

:::{step} The namespace is invisible to outsiders
Look at the namespace list anonymously (private window), then
logged in as carol.

**Expect:** `Team Secret` is listed in neither case.
:::

:::{step} A new token shows what it may see
Still on carol's namespace list, set bob's token through
**Login** without reloading the page.

**Expect:** `Team Secret` appears right away.
:::

:::{step} A team member can read
Log in as bob and open `Team Secret` → `Handbook` → `en`.

**Expect:** the page shows "Demo docs 1.0.0 en".  For bob,
**Upload** and **Create** are disabled and say they need write
permission; the manage-access (shield) button on `Team Secret` is
disabled and says it needs admin permission.
:::

:::{step} Direct links refuse outsiders
Log in as carol and open
<http://localhost/team-secret/handbook/1.0.0/en/>; then the same
link in a private window.

**Expect:** `403 Forbidden` for carol, `401` anonymously.
:::

:::{step} Crafted paths refuse outsiders
As carol open
<http://localhost/public-docs/../team-secret/handbook/1.0.0/en/>
(the browser may tidy the `..`; both forms must fail).

**Expect:** `403` or `401`, never the page.
:::

:::{step} Logout does not leave a readable copy
As bob open the handbook page, log out, then press the browser's
back button and reload.

**Expect:** the page is not shown again after logout; the
response headers of the docs carried
`Cache-Control: private, no-cache` (developer tools, Network).
:::

:::{step} Listed but not readable
As alice open **Manage Access** on `Team Secret` and switch on
**Browsable**.  In a private window open the namespace list.

**Expect:** `Team Secret`, its project and versions are listed
anonymously, but opening the docs gives `401`.
:::

:::{step} Access management can be delegated
As alice open **Manage Access** on `Team Secret`.  The table
lists alice's own roles; tick **Can manage access** for
`docroot-editor`, then untick it again.

**Expect:** each change saves without error.  A role with
**Can manage access** also reads and writes.
:::

:::{step} Readers cannot write
```bash
curl -s -o /dev/null -w '%{http_code}\n' \
  -H "Authorization: Bearer $BOB" -X POST \
  $B/api/namespaces/team-secret/projects/handbook/upload \
  -F file=@$C/ok-1.1.0-en.zip -F version=1.1.0 -F locale=en
```

**Expect:** `403`.
:::
:::{step} Ownership can be handed over
As alice open **Manage Access** on `Team Secret`.  It lists only
alice's roles, so give bob's role admin with the API:

```bash
curl -s -o /dev/null -w '%{http_code}\n' -X PUT \
  -H "Authorization: Bearer $ALICE" \
  -H 'Content-Type: application/json' \
  -d '{"role":"docroot-reader","read":true,"admin":true}' \
  $B/api/namespaces/team-secret/acl/roles/docroot-reader
```

Then log in as bob and click **Take ownership** on `Team Secret`.

**Expect:** `204`; the list shows "Owner: Bob Example".  Logged
in as alice again, whose roles get nothing on `Team Secret`, the
manage-access icon is gone and its docs answer 403.
:::
::::
