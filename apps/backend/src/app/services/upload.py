"""Upload service: ZIP extraction and version installation.

Orchestrates ZIP validation, extraction to a temporary directory,
metadata generation, and atomic installation via the storage layer.
"""

import shutil
import stat
import tempfile
import zipfile
from datetime import datetime, timezone
from pathlib import Path

from fastapi import HTTPException, UploadFile

from app.logging import get_logger
from app.storage import FilesystemStorage, VersionConflict
from app.zipvalidator import validate_zip

_log = get_logger(__name__)


def _extract(zip_path: Path, extract_dir: Path) -> None:
    """Extract a validated archive, skipping metadata and symlinks.

    An uploaded ``metadata.toml`` is dropped because the server
    writes its own.  Symlink entries are skipped as a second line
    of defence; :func:`validate_zip` already rejects them.

    :param zip_path: Archive that passed :func:`validate_zip`.
    :param extract_dir: Empty directory to extract into.
    :raises ValueError: If an entry's data is corrupt.
    """
    try:
        with zipfile.ZipFile(zip_path) as zf:
            for member in zf.infolist():
                if member.filename == "metadata.toml":
                    continue
                if stat.S_ISLNK(member.external_attr >> 16):
                    continue
                zf.extract(member, extract_dir)
    except zipfile.BadZipFile as exc:
        raise ValueError(f"Archive is corrupt: {exc}") from exc


async def install_upload(
    file: UploadFile,
    namespace: str,
    project: str,
    version: str | None,
    locale: str,
    ref: str | None,
    build: str | None,
    uploader_subject: str,
    upload_timestamp: str | None,
    storage: FilesystemStorage,
    built_at: str | None = None,
) -> None:
    """Validate, extract, and install a documentation ZIP upload.

    Extracts the ZIP to a temporary directory on the same
    filesystem as the data root (enabling atomic rename). Generates
    ``metadata.toml`` from the supplied form fields. Calls
    :meth:`FilesystemStorage.create_version` for the atomic
    install.

    :param file: Uploaded ZIP file.
    :param namespace: Target namespace name.
    :param project: Target project name.
    :param version: Target version string, or None for a build.
    :param locale: Target locale code.
    :param ref: Ref name to assign after install; required with
        *build*.
    :param build: Build key, instead of *version*.
    :param uploader_subject: JWT subject of the uploader.
    :param upload_timestamp: ISO 8601 timestamp; defaults to now.
    :param storage: Storage instance.
    :param built_at: ISO 8601 time the docs were built, if known.
    :raises HTTPException: 422 for invalid ZIP; 409 for conflicts.
    """
    if upload_timestamp is None:
        upload_timestamp = datetime.now(timezone.utc).isoformat()

    _log.info(
        "Upload started: %s/%s/%s/%s by %s",
        namespace,
        project,
        version or f"(build {build} for ref {ref})",
        locale,
        uploader_subject,
    )

    uploads_tmp = storage.data_root / ".uploads"
    uploads_tmp.mkdir(parents=True, exist_ok=True)
    tmpdir = Path(tempfile.mkdtemp(dir=uploads_tmp))
    try:
        zip_path = tmpdir / "upload.zip"
        zip_path.write_bytes(await file.read())

        extract_dir = tmpdir / "content"
        extract_dir.mkdir()
        try:
            validate_zip(zip_path)
            _extract(zip_path, extract_dir)
        except ValueError as exc:
            _log.warning(
                "Upload rejected (invalid ZIP): %s/%s/%s/%s — %s",
                namespace,
                project,
                version,
                locale,
                exc,
            )
            raise HTTPException(status_code=422, detail=str(exc)) from exc

        try:
            if build is not None and ref is not None:
                storage.create_build(
                    namespace,
                    project,
                    build,
                    ref,
                    locale,
                    extract_dir,
                    uploader_subject,
                    upload_timestamp,
                    built_at,
                )
            elif version is not None:
                storage.create_version(
                    namespace,
                    project,
                    version,
                    locale,
                    extract_dir,
                    ref,
                    uploader_subject,
                    upload_timestamp,
                    built_at,
                )
            else:
                raise ValueError("An upload needs a version, or a build and a ref")
        except VersionConflict:
            raise HTTPException(
                status_code=409,
                detail="Version+locale already exists",
            )
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)
