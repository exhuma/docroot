# Login

Checks the OIDC login flow: redirect, return, token renewal after
idle time, and logout.

Stack: `task stack-up:oidc` (Keycloak at
<http://localhost:8080>, users `alice`/`alice`, `bob`/`bob`,
`carol`/`carol`).  See the [overview](index.md) for setup.

::::{runbook}
:::{step} Log in
Open <http://localhost>, click **Login** and sign in at Keycloak
as alice.

**Expect:** you return to the namespace list, logged in as
"Alice Example", with **Create** available.
:::

:::{step} A wrong password stays at Keycloak
Log out, click **Login** and enter a wrong password for bob.

**Expect:** Keycloak shows an error; docroot is not reached.
Sign in with the right password afterwards.
:::

:::{step} Prepare private docs
As alice create `Team Secret` (not public), project `Handbook`,
and upload `ok-1.0.0-en.zip` as `1.0.0`, locale `en`.

**Expect:** the docs open for alice.
:::

:::{step} Tokens renew while idle
In the Keycloak admin console (<http://localhost:8080/admin>,
admin/admin) set realm `docroot` → **Realm settings** →
**Tokens** → **Access Token Lifespan** to 1 minute.  Log in
again as alice, open the handbook docs, wait three minutes, then
switch to another handbook page.

**Expect:** the page loads without a login prompt or error.
:::

:::{step} Returning to an idle docs tab
Leave the docs tab in the background for three minutes, then
return to it and navigate inside the docs.

**Expect:** the docs keep loading; no 401 inside the frame.
:::

:::{step} Logout ends access
Click **Logout**, then open
<http://localhost/team-secret/handbook/1.0.0/en/> directly.

**Expect:** `401`; the page is not shown from the cache.
:::

:::{step} A user without roles cannot write
Log in as carol.

**Expect:** `Team Secret` is not listed; on any namespace carol
can see there is no **Upload** button.
:::
::::
