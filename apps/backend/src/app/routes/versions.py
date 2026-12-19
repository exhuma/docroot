"""Version and locale management routes.

Handles version listing (with optional sorting by namespace
versioning config), documentation uploads, and version/locale
resolution with fallback logic.
"""

from datetime import datetime, timezone
from typing import Annotated

from fastapi import (
    APIRouter,
    Depends,
    File,
    Form,
    HTTPException,
    UploadFile,
)

from app.acl import AclCache
from app.auth import AuthContext, get_optional_auth
from app.dependencies import (
    get_acl,
    get_storage,
    require_browse,
    require_path_segment,
    require_write,
)
from app.schemas import ResolveOut, VersionOut
from app.services.upload import install_upload
from app.storage import (
    BUILD_PREFIX,
    FilesystemStorage,
    LocaleNotFound,
    ProjectExists,
    VersionNotFound,
    is_build,
)
from app.version_sorter import sort_versions

router = APIRouter(tags=["versions"])


def _utc_timestamp(value: str | None, field: str) -> str | None:
    """Normalise an ISO 8601 form value to UTC, or answer 400.

    Stored timestamps are compared as strings, so they must all use
    the same offset.

    :param value: Form value, or None when absent.
    :param field: Form field name, for the error message.
    :returns: The UTC timestamp in ISO 8601, or None.
    :raises HTTPException: 400 if the value is not an ISO 8601 time
        with a time zone.
    """
    if value is None:
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        parsed = None
    if parsed is None or parsed.tzinfo is None:
        raise HTTPException(
            status_code=400,
            detail=f"Invalid {field}: needs an ISO 8601 time with a time zone",
        )
    return parsed.astimezone(timezone.utc).isoformat()


@router.get(
    "/api/namespaces/{namespace}/projects/{project}/versions",
    response_model=list[VersionOut],
)
async def list_versions(
    namespace: str,
    project: str,
    auth: Annotated[AuthContext | None, Depends(get_optional_auth)] = None,
    storage: FilesystemStorage = Depends(get_storage),
    acl: AclCache = Depends(get_acl),
) -> list[VersionOut]:
    """List all versions of a project.

    Builds come first, most recently built first, with ``build`` set.
    Every entry carries the time its newest locale was built, or
    uploaded when no build time was given.  Named versions follow,
    sorted according to the namespace versioning
    scheme (``semver``, ``calver``, ``pep440``, custom regex,
    or default lexicographic order).

    Requires read access to the namespace.

    ---

    :param namespace: Namespace name.
    :param project: Project name.
    :param auth: Optional authenticated principal (injected).
    :param storage: Storage instance (injected).
    :param acl: ACL cache instance (injected).
    :returns: List of version objects ordered by versioning
        scheme.
    :raises 404: If the namespace or project does not exist.
    """
    if not storage.namespace_exists(namespace):
        raise HTTPException(status_code=404, detail="Namespace not found")
    if not storage.project_exists(namespace, project):
        raise HTTPException(status_code=404, detail="Project not found")
    require_browse(namespace, storage, acl, auth)
    versions = storage.list_versions(namespace, project)
    proj_meta = storage.get_project_meta(namespace, project)
    versioning = str(proj_meta.get("versioning", ""))
    if not versioning:
        ns_meta = storage.get_namespace_meta(namespace)
        versioning = str(ns_meta.get("versioning", ""))
    if versioning:
        versions = reversed(sort_versions(versions, versioning))
    refs_map = storage.list_refs(namespace, project)
    # Invert: {ref_name: version} -> {version: [ref_names]}
    version_refs: dict[str, list[str]] = {}
    for ref_name, ver in refs_map.items():
        version_refs.setdefault(ver, []).append(ref_name)
    result = [
        VersionOut(
            name=build,
            locales=storage.list_locales(namespace, project, build),
            refs=sorted(version_refs.get(build, [])),
            build=True,
            built_at=storage.get_built_at(namespace, project, build),
        )
        for build in storage.list_builds(namespace, project)
    ]
    result.sort(key=lambda b: b.built_at or "", reverse=True)
    for v in versions:
        locales = storage.list_locales(namespace, project, v)
        result.append(
            VersionOut(
                name=v,
                locales=locales,
                refs=sorted(version_refs.get(v, [])),
                built_at=storage.get_built_at(namespace, project, v),
            )
        )
    return result


@router.get(
    "/api/namespaces/{namespace}/projects/{project}/versions/{version}/locales",
    response_model=list[str],
)
async def list_locales(
    namespace: str,
    project: str,
    version: str,
    auth: Annotated[AuthContext | None, Depends(get_optional_auth)] = None,
    storage: FilesystemStorage = Depends(get_storage),
    acl: AclCache = Depends(get_acl),
) -> list[str]:
    """List available locales for a specific version.

    Requires read access to the namespace.

    ---

    :param namespace: Namespace name.
    :param project: Project name.
    :param version: Version string.
    :param auth: Optional authenticated principal (injected).
    :param storage: Storage instance (injected).
    :param acl: ACL cache instance (injected).
    :returns: Sorted list of locale codes.
    :raises 404: If the namespace does not exist.
    """
    if not storage.namespace_exists(namespace):
        raise HTTPException(status_code=404, detail="Namespace not found")
    require_browse(namespace, storage, acl, auth)
    return storage.list_locales(namespace, project, version)


@router.post(
    "/api/namespaces/{namespace}/projects/{project}/upload",
    status_code=201,
)
async def upload_version(
    namespace: str,
    project: str,
    file: Annotated[UploadFile, File(...)],
    locale: Annotated[str, Form(...)],
    version: Annotated[str | None, Form()] = None,
    ref: Annotated[str | None, Form()] = None,
    build: Annotated[str | None, Form()] = None,
    uploader_subject: Annotated[str | None, Form()] = None,
    upload_timestamp: Annotated[str | None, Form()] = None,
    built_at: Annotated[str | None, Form()] = None,
    versioning: Annotated[str | None, Form()] = None,
    force: Annotated[bool, Form()] = False,
    auth: Annotated[AuthContext | None, Depends(get_optional_auth)] = None,
    storage: FilesystemStorage = Depends(get_storage),
    acl: AclCache = Depends(get_acl),
) -> dict[str, str]:
    """Upload a documentation ZIP for a version or a build.

    With ``version``, the archive becomes that version+locale; an
    optional ``ref`` is then pointed at it.  With ``build`` instead,
    ``ref`` is required: the archive becomes that locale of the
    build named by the uploader's key, and the ref moves to it.  The
    build the ref pointed to before is deleted once no ref points to
    it.

    The ZIP must contain a top-level ``index.html``. The
    ``metadata.toml`` file in the archive (if present) is
    discarded; the server generates it from the supplied form
    fields.

    When the project does not yet exist it is created implicitly
    using the supplied ``versioning`` scheme (if any).

    When the project already exists and a ``versioning`` value is
    supplied that differs from the stored scheme, the upload is
    rejected with **409** unless ``force=true`` is also provided.

    Requires write access to the namespace.

    ---

    :param namespace: Namespace name.
    :param project: Project name.
    :param file: ZIP archive (multipart field ``file``).
    :param version: Target version string (form field).  Omit
        when ``build`` is given.
    :param locale: Two-letter locale code (form field).
    :param ref: Optional ref name to assign after upload
        (form field, e.g. ``"latest"``).  Required with ``build``.
    :param build: Build key chosen by the uploader, e.g. a commit
        SHA (form field).  Excludes ``version``.
    :param uploader_subject: Override uploader identity.
    :param upload_timestamp: ISO 8601 timestamp with a time zone
        (form field).  Defaults to now.
    :param built_at: ISO 8601 time with a time zone at which the
        docs were built, e.g. the commit time (form field).
    :param versioning: Versioning scheme for the project
        (form field).  Only used when the project does not yet
        exist, or to validate that the stored scheme has not
        changed.
    :param force: When ``true``, bypass a versioning-scheme
        mismatch and proceed with the upload (form field).
    :param auth: Optional authenticated principal (injected).
    :param storage: Storage instance (injected).
    :param acl: ACL cache instance (injected).
    :returns: ``{"status": "created"}``.
    :raises 404: If the namespace does not exist.
    :raises 409: If the versioning scheme conflicts with the
        stored project scheme and ``force`` is not set.
    :raises 400: If the version, build, locale or ref is not a
        single path segment, if not exactly one of version and build
        is given, if a build comes without a ref, if the version
        starts with the reserved ``@``, or if a timestamp is not an
        ISO 8601 time with a time zone.
    :raises 422: If the ZIP fails validation.
    :raises 409: If the version+locale or build+locale already
        exists.
    """
    if not storage.namespace_exists(namespace):
        raise HTTPException(status_code=404, detail="Namespace not found")
    require_write(namespace, storage, acl, auth)
    if (version is None) == (build is None):
        raise HTTPException(
            status_code=400, detail="Give either a version or a build key"
        )
    if build is not None:
        require_path_segment(build, "build")
        if ref is None:
            raise HTTPException(status_code=400, detail="A build needs a ref")
    if version is not None:
        require_path_segment(version, "version")
        if is_build(version):
            raise HTTPException(
                status_code=400,
                detail=f"Invalid version: names starting with "
                f"'{BUILD_PREFIX}' are reserved",
            )
    require_path_segment(locale, "locale")
    upload_timestamp = _utc_timestamp(upload_timestamp, "upload_timestamp")
    built_at = _utc_timestamp(built_at, "built_at")
    if ref is not None:
        require_path_segment(ref, "ref")
    requested_versioning = versioning or ""
    if not storage.project_exists(namespace, project):
        try:
            storage.create_project(
                namespace,
                project,
                versioning=requested_versioning,
            )
        except ProjectExists:
            pass  # a concurrent upload created it; use that one
    elif requested_versioning:
        proj_meta = storage.get_project_meta(namespace, project)
        stored_versioning = str(proj_meta.get("versioning", ""))
        if (
            stored_versioning
            and stored_versioning != requested_versioning
            and not force
        ):
            raise HTTPException(
                status_code=409,
                detail=(
                    f"Versioning scheme mismatch: project uses "
                    f"'{stored_versioning}' but upload specifies "
                    f"'{requested_versioning}'. "
                    f"Pass force=true to override."
                ),
            )

    subject = uploader_subject or (auth.subject if auth else "")
    await install_upload(
        file=file,
        namespace=namespace,
        project=project,
        version=version,
        locale=locale,
        ref=ref,
        build=build,
        uploader_subject=subject,
        upload_timestamp=upload_timestamp,
        built_at=built_at,
        storage=storage,
    )
    return {"status": "created"}


@router.delete(
    "/api/namespaces/{namespace}/projects/{project}/versions/{version}/{locale}",
    status_code=204,
)
async def delete_version(
    namespace: str,
    project: str,
    version: str,
    locale: str,
    auth: Annotated[AuthContext | None, Depends(get_optional_auth)] = None,
    storage: FilesystemStorage = Depends(get_storage),
    acl: AclCache = Depends(get_acl),
) -> None:
    """Delete a specific version+locale artifact.

    If the deleted version was the latest, the latest symlink is
    updated to the most recently uploaded remaining version.

    Requires write access to the namespace.

    ---

    :param namespace: Namespace name.
    :param project: Project name.
    :param version: Version string.
    :param locale: Locale code.
    :param auth: Optional authenticated principal (injected).
    :param storage: Storage instance (injected).
    :param acl: ACL cache instance (injected).
    :raises 404: If the namespace or version+locale does not
        exist.
    """
    if not storage.namespace_exists(namespace):
        raise HTTPException(status_code=404, detail="Namespace not found")
    require_write(namespace, storage, acl, auth)
    try:
        storage.delete_version(namespace, project, version, locale)
    except VersionNotFound:
        raise HTTPException(
            status_code=404,
            detail="Version+locale not found",
        )


@router.get(
    "/api/namespaces/{namespace}/projects/{project}/resolve/{version}/{locale}",
    response_model=ResolveOut,
)
async def resolve_endpoint(
    namespace: str,
    project: str,
    version: str,
    locale: str,
    auth: Annotated[AuthContext | None, Depends(get_optional_auth)] = None,
    storage: FilesystemStorage = Depends(get_storage),
    acl: AclCache = Depends(get_acl),
) -> ResolveOut:
    """Resolve a version alias and locale with fallback logic.

    Returns the concrete version and locale that will be served.
    When a locale fallback is applied, ``fallback_used`` is
    ``true``.

    Requires read access to the namespace.

    ---

    :param namespace: Namespace name.
    :param project: Project name.
    :param version: Version string or ``"latest"``.
    :param locale: Requested locale code.
    :param auth: Optional authenticated principal (injected).
    :param storage: Storage instance (injected).
    :param acl: ACL cache instance (injected).
    :returns: Resolved version and locale information.
    :raises 404: If the namespace, version, or locale cannot be
        resolved.
    """
    if not storage.namespace_exists(namespace):
        raise HTTPException(status_code=404, detail="Namespace not found")
    require_browse(namespace, storage, acl, auth)
    try:
        resolved_version, resolved_locale = storage.resolve_version(
            namespace, project, version, locale
        )
    except (VersionNotFound, LocaleNotFound) as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return ResolveOut(
        version=resolved_version,
        locale=resolved_locale,
        fallback_used=(resolved_locale != locale),
    )
