# Author Guide

This guide is for people who want to publish documentation to a
Docroot instance via the web UI.

---

## Prerequisites

- An account with **write** access to the target namespace.
- A ZIP archive of your documentation.

---

## 1. Prepare Your Archive

The ZIP file must contain `index.html` at the **archive root**.
That is the only hard requirement.

A minimal archive:

```
docs.zip
└── index.html
```

---

## 2. Log In

Click **Login** in the top-right toolbar and authenticate with
your identity provider.  Write-access controls appear once you
are logged in.

---

## 3. Create a Namespace (first time only)

On the home page click **New namespace** and enter a name.

Two visibility flags control access:

- **Browsable** (default: on) — the namespace and its
  projects appear in the listing for everyone.  Visitors
  still need appropriate permission to open the
  documentation itself.
- **Public read** — anyone can browse, open, and read the
  documentation without logging in.  Enable this for fully
  public documentation.

---

## 4. Create a Project (first time only)

Navigate into the namespace and click **New project**.

---

## 5. Upload a Version

1. Navigate into the project.
2. Click **Upload**.
3. Select your ZIP file.  A version matching the project's
   versioning scheme and a language code in the file name, as in
   `docs-1.2.0-en.zip`, fill in the version and locale fields.
4. Enter the version string (e.g. `1.0.0`), or leave it empty
   to publish a build (see below).
5. Select the locale (e.g. `en`).
6. Optionally enter a **Ref / tag** name (e.g. `latest`) to
   attach a named pointer to this version.  Leave the field
   blank to upload without any ref.
7. Click **Upload**.

The version appears in the list once processing completes.
A version cannot be overwritten: uploading the same version and
locale again is refused.

### Publish a build (floating docs)

For docs that follow a branch, such as `main` or `beta`, leave
the version empty and enter a **Build key** and a ref.  The key
names one state of the docs, typically the commit SHA:

- Upload each locale with the same key; together they form one
  build.  A locale can be uploaded once per key.
- A new key starts a new build with only the locales uploaded
  under it.  Nothing from the previous build is carried over, so
  a locale that was not rebuilt disappears instead of showing
  outdated content.
- The ref moves to the build.  The previous build is deleted
  unless another ref still points to it.

Do not use a branch name as the key: the next push would reuse
it, and its locales could not be uploaded again.  The version
list shows a build as *build* with its key and upload time,
next to its refs.  For a link that must always show the same
content, publish a named version instead.

---

## Refs (Tags)

A **ref** is a named, movable pointer to a version, similar to
a git branch.  Refs are stored in the project's `refs/`
directory as symlinks.

- Any ref name is valid.  `latest` is a conventional name
  with no special meaning beyond convention.
- Multiple refs can point to the same version.
- Refs can be created, updated, or deleted independently of
  the version through the **Manage refs** button (tag icon)
  on any version row.
- A visitor who navigates to a project using a ref URL
  (e.g. `.../ref/latest/en/`) is served the documentation
  for whichever version the ref currently points to.
- If a version is deleted while a ref still points to it,
  the ref is kept but returns a 404 until reassigned.
- A ref can point to a build, e.g. to promote
  what `main` shows as `beta`.  The build is kept as long as
  any ref points to it, and deleted when the last one moves on
  or is removed.
