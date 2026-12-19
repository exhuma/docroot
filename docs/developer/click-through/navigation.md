# Navigation

Checks the flat structure (namespace → project → version →
locale), unique URL names and the language fallback.

Stack: `task stack-up`.  See the [overview](index.md) for setup.  Log in as
alice for the whole runbook.

::::{runbook}
:::{step} Names become URL names
Create the namespace `Café Docs`; confirm the dialog with
**Enter**.

**Expect:** it is listed as `Café Docs`, and opening it shows
`/cafe-docs` in the address bar.
:::

:::{step} A duplicate URL name is refused
Create a namespace `cafe docs!` (same URL name, different
spelling).

**Expect:** the dialog stays open and says, above its buttons,
that the name is taken; the buttons do not move and the name you
typed is kept.  After **Back**, the list still holds a single
`Café Docs`, created by alice.
:::

:::{step} Another user cannot claim an existing name
As carol, create `Cafe Docs`, then log back in as alice and
open **Manage Access** on `Café Docs`.

**Expect:** carol's create dialog shows the error; alice still manages the
namespace and its access rules are unchanged.
:::

:::{step} Anyone can own a namespace
Log in as carol, who holds no role, and create `Carol Notes`.

**Expect:** created; the list shows "Owner: Carol Example" and the
manage-access icon, and carol can create a project in it.
:::

:::{step} Project names are unique too
In `Café Docs` create the project `Guide`, then create `GUIDE`.

**Expect:** the second attempt is refused; one project `Guide`
exists.
:::

:::{step} No deeper nesting
Look at the screens from the namespace list down to a version.

**Expect:** exactly three levels (namespaces, projects,
versions); a version row links straight to its locales.
:::

:::{step} Versions sort by their scheme
Create a project `Sorted` with versioning scheme **Semantic
versioning**.  Upload `ok-1.0.0-en.zip`, `ok-2.0.0-rc.1-en.zip`
and `ok-10.0.0-en.zip` (mind the upload limit).

**Expect:** choosing each file fills in its version (`1.0.0`,
`2.0.0-rc.1`, `10.0.0`) and locale `en`.  The list shows
`10.0.0`, `2.0.0-rc.1`, `1.0.0`, newest first, not in text order,
each with the date it was uploaded in the **Built** column, in
your system's date format.
:::

:::{step} Several languages of one version
In `Sorted`, upload `ok-1.0.0-fr.zip` as version `1.0.0`,
locale `fr`.

**Expect:** `1.0.0` shows the chips `en` and `fr`, each opening
its own language.
:::

:::{step} A missing language falls back to English
Open <http://localhost/cafe-docs/sorted/docs/1.0.0/de>.

**Expect:** the English docs, with a notice that the requested
locale is not available and `en` is shown.
:::

:::{step} The docs view switches versions and languages
In the docs view use the version and locale selectors.

**Expect:** the page and the address bar follow the selection.
:::
::::
