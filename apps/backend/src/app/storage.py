"""Filesystem-backed storage for namespaces, projects and versions.

This module is the sole point of contact with the filesystem. All
other modules must call methods here; no direct filesystem I/O is
permitted outside this module.

Atomic renames (``os.replace``) guarantee that partial writes are
never visible. Per-locale ``fcntl.flock`` prevents duplicate
concurrent uploads to the same version+locale slot.
"""

import errno
import fcntl
import hashlib
import os
import secrets
import shutil
import tomllib
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path

import tomlkit

from app.logging import get_logger

_log = get_logger(__name__)


BUILD_PREFIX = "@"
"""Name prefix that keeps build directories apart from named versions."""


def is_build(version: str) -> bool:
    """Tell whether *version* names a build.

    :param version: Version directory name.
    :returns: True for names starting with :data:`BUILD_PREFIX`.
    """
    return version.startswith(BUILD_PREFIX)


class VersionConflict(Exception):
    """Raised when a version+locale artifact already exists."""


class VersionNotFound(Exception):
    """Raised when a version or alias cannot be resolved."""


class LocaleNotFound(Exception):
    """Raised when no locale can be resolved for a version."""


class NamespaceNotFound(Exception):
    """Raised when a namespace directory does not exist."""


class ProjectNotFound(Exception):
    """Raised when a project directory does not exist."""


class RefNotFound(Exception):
    """Raised when a named ref does not exist."""


class NamespaceExists(Exception):
    """Raised when a namespace with the same name already exists."""


class ProjectExists(Exception):
    """Raised when a project with the same name already exists."""


@dataclass
class NamespaceUsageInfo:
    """Disk usage information for a single namespace.

    :param name: Namespace slug.
    :param display_name: Human-readable display name.
    :param size_bytes: Total byte size of the namespace directory.
    """

    name: str
    display_name: str
    size_bytes: int


@dataclass
class MountGroupInfo:
    """Disk usage for a group of namespaces on a shared mount point.

    :param mount_group: Ephemeral hash identifying the mount point.
    :param free_bytes: Free bytes available on the device.
    :param total_bytes: Total capacity of the device in bytes.
    :param used_bytes: Used bytes on the device.
    :param namespaces: Namespace usage entries in this group.
    """

    mount_group: str
    free_bytes: int
    total_bytes: int
    used_bytes: int
    namespaces: list[NamespaceUsageInfo] = field(default_factory=list)


def _write_toml_simple(
    path: Path,
    data: dict[str, object],
) -> None:
    """Write a simple flat TOML file (no nested tables).

    :param path: Destination path.
    :param data: Flat key-value pairs to serialise.
    """
    doc = tomlkit.document()
    for key, value in data.items():
        doc.add(key, value)
    path.write_text(tomlkit.dumps(doc), encoding="utf-8")


def _write_upload_metadata(
    source_dir: Path,
    uploader_subject: str,
    upload_timestamp: str,
    locale: str,
    built_at: str | None = None,
) -> None:
    """Replace any uploaded ``metadata.toml`` with the server-generated one.

    :param source_dir: Extracted upload content.
    :param uploader_subject: JWT subject of the uploader.
    :param upload_timestamp: ISO 8601 timestamp string.
    :param locale: Two-letter locale code.
    :param built_at: ISO 8601 time the docs were built, if known.
    """
    (source_dir / "metadata.toml").unlink(missing_ok=True)
    fields: dict[str, object] = {
        "upload_timestamp": upload_timestamp or "",
        "uploader_subject": uploader_subject or "",
        "locale": locale,
    }
    if built_at:
        fields["built_at"] = built_at
    _write_toml_simple(source_dir / "metadata.toml", fields)


def _write_namespace_toml(
    path: Path,
    owner: str,
    public_read: bool,
    roles: list[dict[str, object]],
    versioning: str = "",
    browsable: bool = True,
    owner_display_name: str = "",
    display_name: str = "",
) -> None:
    """Write the namespace.toml access-control file.

    :param path: Destination path.
    :param owner: Subject of the user who created the namespace.
    :param public_read: Whether the namespace is publicly readable.
    :param roles: List of role dicts with 'role', 'read', 'write'
        and 'admin'.
    :param versioning: Optional versioning scheme name or regex.
    :param browsable: Whether unauthenticated callers may list
        this namespace and its contents without gaining doc access.
    :param owner_display_name: Human-readable name for the
        owner, stored as a weak-reference.  May be out of sync
        with the IDP; IDP values always take precedence.
    :param display_name: Human-readable namespace display name.
    """
    doc = tomlkit.document()
    doc.add("owner", owner)
    if owner_display_name:
        doc.add("owner_display_name", owner_display_name)
    if display_name:
        doc.add("display_name", display_name)
    if versioning:
        doc.add("versioning", versioning)
    access = tomlkit.table()
    access.add("public_read", public_read)
    access.add("browsable", browsable)
    if roles:
        roles_aot = tomlkit.aot()
        for role_entry in roles:
            t = tomlkit.table()
            t.add("role", str(role_entry.get("role", "")))
            t.add("read", bool(role_entry.get("read", False)))
            t.add("write", bool(role_entry.get("write", False)))
            t.add("admin", bool(role_entry.get("admin", False)))
            roles_aot.append(t)
        access.add("roles", roles_aot)
    doc.add("access", access)
    path.write_text(tomlkit.dumps(doc), encoding="utf-8")


def _write_project_toml(
    path: Path,
    display_name: str,
    versioning: str = "",
) -> None:
    """Write a project.toml file with project metadata.

    :param path: Destination path.
    :param display_name: Human-readable project display name.
    :param versioning: Optional versioning scheme name or regex.
    """
    doc = tomlkit.document()
    doc.add("display_name", display_name)
    if versioning:
        doc.add("versioning", versioning)
    path.write_text(tomlkit.dumps(doc), encoding="utf-8")


class FilesystemStorage:
    """Storage implementation backed by the local filesystem.

    :param data_root: Root directory for all namespace data.
        Defaults to ``/data``.
    """

    def __init__(
        self,
        data_root: str | Path | None = None,
    ) -> None:
        """Initialise storage with the given data root.

        :param data_root: Override the storage root path.
            If ``None``, falls back to the ``DOCROOT_API_DATA_ROOT``
            environment variable, then to ``/data``.
        """
        if data_root is None:
            data_root = os.environ.get("DOCROOT_API_DATA_ROOT", "/data")
        self.data_root = Path(data_root)

    # ------------------------------------------------------------------
    # Private path helpers
    # ------------------------------------------------------------------

    def _namespaces_dir(self) -> Path:
        """Return the path to the top-level namespaces directory."""
        return self.data_root / "namespaces"

    def _namespace_dir(self, namespace: str) -> Path:
        """Return the path for a specific namespace.

        :param namespace: Namespace name.
        """
        return self._namespaces_dir() / namespace

    def _projects_dir(self, namespace: str) -> Path:
        """Return the path to the projects directory.

        :param namespace: Namespace name.
        """
        return self._namespace_dir(namespace) / "projects"

    def _project_dir(self, namespace: str, project: str) -> Path:
        """Return the path for a specific project.

        :param namespace: Namespace name.
        :param project: Project name.
        """
        return self._projects_dir(namespace) / project

    def _versions_dir(self, namespace: str, project: str) -> Path:
        """Return the path to the versions directory.

        :param namespace: Namespace name.
        :param project: Project name.
        """
        return self._project_dir(namespace, project) / "versions"

    def _version_dir(self, namespace: str, project: str, version: str) -> Path:
        """Return the path for a specific version.

        :param namespace: Namespace name.
        :param project: Project name.
        :param version: Version string.
        """
        return self._versions_dir(namespace, project) / version

    def _locale_path(
        self,
        namespace: str,
        project: str,
        version: str,
        locale: str,
    ) -> Path:
        """Return the path for a specific locale of a version.

        :param namespace: Namespace name.
        :param project: Project name.
        :param version: Version string.
        :param locale: Two-letter locale code.
        """
        return self._version_dir(namespace, project, version) / locale

    def _refs_dir(self, namespace: str, project: str) -> Path:
        """Return the path to the refs directory for a project.

        :param namespace: Namespace name.
        :param project: Project name.
        """
        return self._project_dir(namespace, project) / "refs"

    # ------------------------------------------------------------------
    # Public helpers for route-layer use
    # ------------------------------------------------------------------

    def namespace_dir(self, namespace: str) -> Path:
        """Return the directory path for a namespace.

        :param namespace: Namespace name.
        :returns: Path to the namespace directory.
        """
        return self._namespace_dir(namespace)

    def namespace_exists(self, namespace: str) -> bool:
        """Return True if the namespace directory exists.

        :param namespace: Namespace name.
        :returns: True if the namespace exists.
        """
        return self._namespace_dir(namespace).is_dir()

    def project_exists(self, namespace: str, project: str) -> bool:
        """Return True if the project directory exists.

        :param namespace: Namespace name.
        :param project: Project name.
        :returns: True if the project exists.
        """
        return self._project_dir(namespace, project).is_dir()

    def get_namespace_meta(self, namespace: str) -> dict[str, object]:
        """Return the raw parsed namespace.toml for a namespace.

        :param namespace: Namespace name.
        :returns: Parsed TOML data as a dict.
        """
        toml_path = self._namespace_dir(namespace) / "namespace.toml"
        if not toml_path.exists():
            return {}
        try:
            with open(toml_path, "rb") as fh:
                return tomllib.load(fh)
        except tomllib.TOMLDecodeError, OSError:
            return {}

    def get_project_meta(self, namespace: str, project: str) -> dict[str, object]:
        """Return the raw parsed project.toml for a project.

        :param namespace: Namespace slug.
        :param project: Project slug.
        :returns: Parsed TOML data as a dict, or empty dict if
            the file does not exist or cannot be parsed.
        """
        toml_path = self._project_dir(namespace, project) / "project.toml"
        if not toml_path.exists():
            return {}
        try:
            with open(toml_path, "rb") as fh:
                return tomllib.load(fh)
        except tomllib.TOMLDecodeError, OSError:
            return {}

    # ------------------------------------------------------------------
    # Namespace operations
    # ------------------------------------------------------------------

    def create_namespace(
        self,
        name: str,
        owner: str = "",
        public_read: bool = False,
        roles: list[dict[str, object]] | None = None,
        versioning: str = "",
        browsable: bool = True,
        owner_display_name: str = "",
        display_name: str = "",
    ) -> None:
        """Create a namespace directory with a default ACL file.

        Names are unique: creating the directory is the claim, so of
        two concurrent requests for one name exactly one succeeds.
        The owner is stored in namespace.toml and automatically
        granted read, write and admin (in addition to any supplied
        roles).
        The ``owner_display_name`` is stored as a weak-reference
        for display purposes; the IDP always has precedence.

        :param name: Namespace slug (filesystem directory name).
        :param owner: Subject of the creating user, who becomes owner.
        :param public_read: Whether to allow public read access.
        :param roles: Additional ACL role entries.
        :param versioning: Versioning scheme name or regex string.
        :param browsable: Whether unauthenticated callers may list
            this namespace without gaining doc access.
        :param owner_display_name: Human-readable name for the
            owner stored as a weak-reference.
        :param display_name: Human-readable namespace display name.
        :raises NamespaceExists: If the namespace already exists.
        """
        ns_dir = self._namespace_dir(name)
        ns_dir.parent.mkdir(parents=True, exist_ok=True)
        try:
            ns_dir.mkdir()
        except FileExistsError:
            _log.warning("Namespace already exists: %s", name)
            raise NamespaceExists(name) from None
        (ns_dir / "projects").mkdir()
        _write_namespace_toml(
            ns_dir / "namespace.toml",
            owner=owner,
            public_read=public_read,
            roles=list(roles or []),
            versioning=versioning,
            browsable=browsable,
            owner_display_name=owner_display_name,
            display_name=display_name,
        )
        _log.info("Namespace created: %s", name)

    def delete_namespace(self, name: str) -> None:
        """Delete a namespace and all its contents.

        :param name: Namespace name.
        :raises NamespaceNotFound: If the namespace does not exist.
        """
        ns_dir = self._namespace_dir(name)
        if not ns_dir.exists():
            _log.warning("Namespace not found for deletion: %s", name)
            raise NamespaceNotFound(name)
        shutil.rmtree(ns_dir)
        _log.info("Namespace deleted: %s", name)

    def list_namespaces(self) -> list[str]:
        """Return a sorted list of all namespace names.

        :returns: Sorted list of namespace directory names.
        """
        ns_dir = self._namespaces_dir()
        if not ns_dir.exists():
            return []
        return sorted(
            d.name
            for d in ns_dir.iterdir()
            if d.is_dir() and not d.name.startswith(".")
        )

    def _dir_size(self, path: Path) -> int:
        """Recursively compute the total byte size of a directory.

        Symlinks are not followed to avoid double-counting or
        infinite loops.

        :param path: Directory path.
        :returns: Total byte size of all files under *path*.
        """
        total = 0
        try:
            for entry in os.scandir(path):
                if entry.is_dir(follow_symlinks=False):
                    total += self._dir_size(Path(entry.path))
                else:
                    try:
                        total += entry.stat(follow_symlinks=False).st_size
                    except OSError:
                        pass
        except OSError:
            pass
        return total

    def disk_usage(self) -> list[MountGroupInfo]:
        """Return disk usage per namespace grouped by mount point.

        Each mount point is identified by an ephemeral hash derived
        from a per-call random salt and the underlying device ID.
        This avoids exposing system-level device numbers while
        still enabling grouping within a single response.

        :returns: List of :class:`MountGroupInfo` sorted by
            mount group hash.
        """
        salt = secrets.token_hex(16)
        by_device: dict[int, list[str]] = {}
        for name in self.list_namespaces():
            ns_dir = self._namespace_dir(name)
            try:
                dev = os.stat(ns_dir).st_dev
            except OSError:
                continue
            by_device.setdefault(dev, []).append(name)

        result: list[MountGroupInfo] = []
        for dev, ns_names in by_device.items():
            raw = f"{salt}:{dev}".encode()
            # 16 hex chars = 64 bits. Adequate for grouping a small
            # number of mount points within one response; not intended
            # for persistence or cross-request comparison.
            mount_group = hashlib.sha256(raw).hexdigest()[:16]
            first_dir = self._namespace_dir(ns_names[0])
            try:
                du = shutil.disk_usage(first_dir)
                free_bytes = du.free
                total_bytes = du.total
                used_bytes = du.used
            except OSError:
                free_bytes = total_bytes = used_bytes = 0
            ns_usages: list[NamespaceUsageInfo] = []
            for name in sorted(ns_names):
                meta = self.get_namespace_meta(name)
                display_name = str(meta.get("display_name", ""))
                size = self._dir_size(self._namespace_dir(name))
                ns_usages.append(
                    NamespaceUsageInfo(
                        name=name,
                        display_name=display_name,
                        size_bytes=size,
                    )
                )
            result.append(
                MountGroupInfo(
                    mount_group=mount_group,
                    free_bytes=free_bytes,
                    total_bytes=total_bytes,
                    used_bytes=used_bytes,
                    namespaces=ns_usages,
                )
            )
        return sorted(result, key=lambda g: g.mount_group)

    # ------------------------------------------------------------------
    # Project operations
    # ------------------------------------------------------------------

    def create_project(
        self,
        namespace: str,
        project: str,
        display_name: str = "",
        versioning: str = "",
    ) -> None:
        """Create a project directory within a namespace.

        :param namespace: Namespace slug.
        :param project: Project slug (filesystem directory name).
        :param display_name: Human-readable project display name.
        :param versioning: Versioning scheme name or regex string.
        :raises NamespaceNotFound: If the namespace does not exist.
        :raises ProjectExists: If the project already exists.
        """
        ns_dir = self._namespace_dir(namespace)
        if not ns_dir.exists():
            _log.warning("Namespace not found: %s", namespace)
            raise NamespaceNotFound(namespace)
        proj_dir = self._project_dir(namespace, project)
        proj_dir.parent.mkdir(parents=True, exist_ok=True)
        try:
            proj_dir.mkdir()
        except FileExistsError:
            _log.warning("Project already exists: %s/%s", namespace, project)
            raise ProjectExists(project) from None
        (proj_dir / "versions").mkdir()
        (proj_dir / "refs").mkdir()
        _write_project_toml(
            proj_dir / "project.toml",
            display_name or project,
            versioning=versioning,
        )
        _log.info("Project created: %s/%s", namespace, project)

    def delete_project(self, namespace: str, project: str) -> None:
        """Delete a project directory and all its versions.

        :param namespace: Namespace name.
        :param project: Project name.
        :raises ProjectNotFound: If the project does not exist.
        """
        proj_dir = self._project_dir(namespace, project)
        if not proj_dir.exists():
            _log.warning(
                "Project not found for deletion: %s/%s",
                namespace,
                project,
            )
            raise ProjectNotFound(project)
        shutil.rmtree(proj_dir)
        _log.info("Project deleted: %s/%s", namespace, project)

    def list_projects(self, namespace: str) -> list[str]:
        """Return a sorted list of project names in a namespace.

        :param namespace: Namespace name.
        :returns: Sorted list of project names.
        :raises NamespaceNotFound: If the namespace does not exist.
        """
        ns_dir = self._namespace_dir(namespace)
        if not ns_dir.exists():
            raise NamespaceNotFound(namespace)
        projects_dir = self._projects_dir(namespace)
        if not projects_dir.exists():
            return []
        return sorted(
            d.name
            for d in projects_dir.iterdir()
            if d.is_dir() and not d.name.startswith(".")
        )

    # ------------------------------------------------------------------
    # Version operations
    # ------------------------------------------------------------------

    def create_version(
        self,
        namespace: str,
        project: str,
        version: str,
        locale: str,
        source_dir: Path,
        ref: str | None,
        uploader_subject: str,
        upload_timestamp: str,
        built_at: str | None = None,
    ) -> None:
        """Extract and atomically install a version+locale artifact.

        Uses an exclusive file lock to prevent duplicate concurrent
        uploads to the same version+locale slot.

        :param namespace: Namespace name.
        :param project: Project name.
        :param version: Version string.
        :param locale: Two-letter locale code.
        :param source_dir: Directory with extracted ZIP content.
        :param ref: Optional ref name to assign after install
            (e.g. ``"latest"``). When ``None``, no ref is set.
        :param uploader_subject: JWT subject of the uploader.
        :param upload_timestamp: ISO 8601 timestamp string.
        :param built_at: ISO 8601 time the docs were built, if known.
        :raises VersionConflict: If the version+locale already
            exists.
        """
        final_path = self._locale_path(namespace, project, version, locale)
        version_dir = self._version_dir(namespace, project, version)
        version_dir.mkdir(parents=True, exist_ok=True)

        lock_path = version_dir / f".lock_{locale}"
        with open(lock_path, "w") as lock_file:
            fcntl.flock(lock_file, fcntl.LOCK_EX)
            try:
                if final_path.exists():
                    _log.warning(
                        "Version conflict: %s/%s/%s/%s",
                        namespace,
                        project,
                        version,
                        locale,
                    )
                    raise VersionConflict(f"{namespace}/{project}/{version}/{locale}")

                _write_upload_metadata(
                    source_dir, uploader_subject, upload_timestamp, locale, built_at
                )

                self._atomic_move(source_dir, final_path)
            finally:
                fcntl.flock(lock_file, fcntl.LOCK_UN)

        _log.info(
            "Version installed: %s/%s/%s/%s",
            namespace,
            project,
            version,
            locale,
        )
        if ref is not None:
            self.set_ref(namespace, project, ref, version)

    @staticmethod
    def _atomic_move(src: Path, dst: Path) -> None:
        """Move *src* to *dst* atomically when possible.

        Falls back to a copy-then-delete strategy for cross-device
        moves.

        :param src: Source path.
        :param dst: Destination path.
        """
        try:
            os.rename(src, dst)
        except OSError as exc:
            if exc.errno != errno.EXDEV:
                raise
            shutil.copytree(src, dst)
            shutil.rmtree(src, ignore_errors=True)

    def delete_version(
        self,
        namespace: str,
        project: str,
        version: str,
        locale: str,
    ) -> None:
        """Delete a specific version+locale artifact directory.

        Refs pointing to the deleted version are preserved but
        will raise :exc:`VersionNotFound` when resolved.

        :param namespace: Namespace name.
        :param project: Project name.
        :param version: Version string.
        :param locale: Two-letter locale code.
        :raises VersionNotFound: If the version+locale does not
            exist.
        """
        locale_path = self._locale_path(namespace, project, version, locale)
        if not locale_path.exists():
            raise VersionNotFound(f"{namespace}/{project}/{version}/{locale}")
        shutil.rmtree(locale_path)

        version_dir = self._version_dir(namespace, project, version)
        remaining_locales = [
            d
            for d in version_dir.iterdir()
            if d.is_dir() and not d.name.startswith(".")
        ]
        if not remaining_locales:
            shutil.rmtree(version_dir, ignore_errors=True)

    def _version_entries(self, namespace: str, project: str) -> list[str]:
        """Return the names of all version directories, sorted.

        :param namespace: Namespace name.
        :param project: Project name.
        :returns: Named versions and builds.
        """
        versions_dir = self._versions_dir(namespace, project)
        if not versions_dir.exists():
            return []
        return sorted(
            d.name
            for d in versions_dir.iterdir()
            if d.is_dir() and not d.name.startswith(".")
        )

    def list_versions(self, namespace: str, project: str) -> list[str]:
        """Return a sorted list of named versions for a project.

        Builds are excluded; see :meth:`list_builds`.

        :param namespace: Namespace name.
        :param project: Project name.
        :returns: Sorted list of version strings.
        """
        return [v for v in self._version_entries(namespace, project) if not is_build(v)]

    def list_builds(self, namespace: str, project: str) -> list[str]:
        """Return the builds of a project, sorted by name.

        :param namespace: Namespace name.
        :param project: Project name.
        :returns: Sorted list of ``@<key>`` names.
        """
        return [v for v in self._version_entries(namespace, project) if is_build(v)]

    def get_built_at(self, namespace: str, project: str, version: str) -> str | None:
        """Return when a version's newest locale was built.

        A locale uploaded without a build time counts with its upload
        time.

        :param namespace: Namespace name.
        :param project: Project name.
        :param version: Version or build name.
        :returns: ISO 8601 timestamp from ``metadata.toml``, or None.
        """
        stamps = []
        for locale in self.list_locales(namespace, project, version):
            meta = self._locale_path(namespace, project, version, locale)
            try:
                data = tomllib.loads((meta / "metadata.toml").read_text())
            except OSError, tomllib.TOMLDecodeError:
                continue
            stamp = data.get("built_at") or data.get("upload_timestamp")
            if isinstance(stamp, str) and stamp:
                stamps.append(stamp)
        return max(stamps, default=None)

    def list_locales(self, namespace: str, project: str, version: str) -> list[str]:
        """Return a sorted list of available locales for a version.

        :param namespace: Namespace name.
        :param project: Project name.
        :param version: Version string.
        :returns: Sorted list of two-letter locale codes.
        """
        version_dir = self._version_dir(namespace, project, version)
        if not version_dir.exists():
            return []
        return sorted(
            d.name
            for d in version_dir.iterdir()
            if d.is_dir() and not d.name.startswith(".")
        )

    @contextmanager
    def _ref_lock(self, namespace: str, project: str) -> Iterator[None]:
        """Serialize ref changes, build creation and cleanup per project.

        :param namespace: Namespace name.
        :param project: Project name.
        """
        refs_dir = self._refs_dir(namespace, project)
        refs_dir.mkdir(parents=True, exist_ok=True)
        with open(refs_dir / ".lock", "w") as lock_file:
            fcntl.flock(lock_file, fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(lock_file, fcntl.LOCK_UN)

    def _read_ref(self, namespace: str, project: str, ref_name: str) -> str | None:
        """Return the version a ref points to, or None if it does not exist.

        :param namespace: Namespace name.
        :param project: Project name.
        :param ref_name: Ref name.
        :returns: Target version name or None.
        """
        link = self._refs_dir(namespace, project) / ref_name
        if not link.is_symlink():
            return None
        return Path(os.readlink(link)).name

    def _write_ref(
        self, namespace: str, project: str, ref_name: str, version: str
    ) -> None:
        """Atomically point *ref_name* at *version*.  Caller holds the lock.

        :param namespace: Namespace name.
        :param project: Project name.
        :param ref_name: Ref name.
        :param version: Target version or build name.
        """
        refs_dir = self._refs_dir(namespace, project)
        tmp_link = refs_dir / f".ref_{os.getpid()}_{uuid.uuid4().hex}"
        os.symlink(f"../versions/{version}", tmp_link)
        os.replace(tmp_link, refs_dir / ref_name)
        _log.info("Ref set: %s/%s %s -> %s", namespace, project, ref_name, version)

    def _collect_build(self, namespace: str, project: str, version: str | None) -> None:
        """Delete *version* if it is a build no ref points to.

        Caller holds the ref lock.  Named versions are never deleted.

        :param namespace: Namespace name.
        :param project: Project name.
        :param version: Former ref target, or None.
        """
        if version is None or not is_build(version):
            return
        if version in self.list_refs(namespace, project).values():
            return
        shutil.rmtree(
            self._version_dir(namespace, project, version), ignore_errors=True
        )
        _log.info("Unreferenced build deleted: %s/%s %s", namespace, project, version)

    def set_ref(
        self,
        namespace: str,
        project: str,
        ref_name: str,
        version: str,
    ) -> None:
        """Atomically create or update a ref pointing to *version*.

        The ref is stored as a symlink inside the project's
        ``refs/`` directory, pointing to ``../versions/{version}``.
        A build the ref pointed to before is deleted when no
        other ref points to it.

        :param namespace: Namespace name.
        :param project: Project name.
        :param ref_name: Ref name (e.g. ``"latest"``).
        :param version: Version or build name the ref should point to.
        """
        with self._ref_lock(namespace, project):
            previous = self._read_ref(namespace, project, ref_name)
            self._write_ref(namespace, project, ref_name, version)
            if previous != version:
                self._collect_build(namespace, project, previous)

    def create_build(
        self,
        namespace: str,
        project: str,
        build_key: str,
        ref_name: str,
        locale: str,
        source_dir: Path,
        uploader_subject: str,
        upload_timestamp: str,
        built_at: str | None = None,
    ) -> str:
        """Install an upload as a locale of build *build_key*; move *ref_name*.

        The uploader names the build, so the locales uploaded under
        one key form one build.  Like a named version, a build
        locale is never replaced.  The build the ref pointed to
        before is deleted when no other ref points to it.

        :param namespace: Namespace name.
        :param project: Project name.
        :param build_key: Uploader-chosen build key, without prefix.
        :param ref_name: Ref to move to the build.
        :param locale: Two-letter locale code of the upload.
        :param source_dir: Directory with extracted ZIP content.
        :param uploader_subject: JWT subject of the uploader.
        :param upload_timestamp: ISO 8601 timestamp string.
        :param built_at: ISO 8601 time the docs were built, if known.
        :returns: Name of the build (``@<key>``).
        :raises VersionConflict: If the build already has *locale*.
        """
        build = f"{BUILD_PREFIX}{build_key}"
        # The ref lock keeps cleanup from deleting the build between
        # installing the locale and pointing the ref at it.
        with self._ref_lock(namespace, project):
            self.create_version(
                namespace,
                project,
                build,
                locale,
                source_dir,
                None,
                uploader_subject,
                upload_timestamp,
                built_at,
            )
            previous = self._read_ref(namespace, project, ref_name)
            self._write_ref(namespace, project, ref_name, build)
            if previous != build:
                self._collect_build(namespace, project, previous)
        return build

    def get_ref(
        self,
        namespace: str,
        project: str,
        ref_name: str,
    ) -> str:
        """Return the version pointed to by a named ref.

        :param namespace: Namespace name.
        :param project: Project name.
        :param ref_name: Ref name to look up.
        :returns: Version string.
        :raises RefNotFound: If the ref does not exist.
        """
        link = self._refs_dir(namespace, project) / ref_name
        if not link.is_symlink():
            raise RefNotFound(ref_name)
        target = os.readlink(link)
        return Path(target).name

    def list_refs(
        self,
        namespace: str,
        project: str,
    ) -> dict[str, str]:
        """Return all refs and their target versions.

        :param namespace: Namespace name.
        :param project: Project name.
        :returns: Mapping of ref name to version string.
        """
        refs_dir = self._refs_dir(namespace, project)
        if not refs_dir.exists():
            return {}
        result: dict[str, str] = {}
        for entry in refs_dir.iterdir():
            if entry.is_symlink() and not entry.name.startswith("."):
                target = os.readlink(entry)
                result[entry.name] = Path(target).name
        return result

    def delete_ref(
        self,
        namespace: str,
        project: str,
        ref_name: str,
    ) -> None:
        """Delete a named ref.

        A build the ref pointed to is deleted when no other
        ref points to it.

        :param namespace: Namespace name.
        :param project: Project name.
        :param ref_name: Ref name to delete.
        :raises RefNotFound: If the ref does not exist.
        """
        with self._ref_lock(namespace, project):
            previous = self._read_ref(namespace, project, ref_name)
            if previous is None:
                raise RefNotFound(ref_name)
            (self._refs_dir(namespace, project) / ref_name).unlink()
            _log.info("Ref deleted: %s/%s %s", namespace, project, ref_name)
            self._collect_build(namespace, project, previous)

    def resolve_version(
        self,
        namespace: str,
        project: str,
        version_or_alias: str,
        locale: str,
    ) -> tuple[str, str]:
        """Resolve a version alias and locale with fallback logic.

        Locale resolution order:

        1. Requested locale.
        2. ``en`` (if different and available).
        3. First alphabetically sorted available locale.
        4. :exc:`LocaleNotFound` if no locales exist.

        :param namespace: Namespace name.
        :param project: Project name.
        :param version_or_alias: Version string or ref name.
        :param locale: Requested locale code.
        :returns: Tuple of
            ``(resolved_version, resolved_locale)``.
        :raises VersionNotFound: If the version cannot be
            resolved.
        :raises LocaleNotFound: If no locale is available.
        """
        ref_link = self._refs_dir(namespace, project) / version_or_alias
        if ref_link.is_symlink():
            target = os.readlink(ref_link)
            version = Path(target).name
        else:
            version = version_or_alias

        version_dir = self._version_dir(namespace, project, version)
        if not version_dir.exists():
            _log.warning(
                "Version not found on disk: %s/%s/%s",
                namespace,
                project,
                version,
            )
            raise VersionNotFound(version)

        if (version_dir / locale).is_dir():
            return (version, locale)

        if locale != "en" and (version_dir / "en").is_dir():
            _log.debug(
                "Locale '%s' not found for %s/%s/%s; falling back to 'en'",
                locale,
                namespace,
                project,
                version,
            )
            return (version, "en")

        available = sorted(
            d.name
            for d in version_dir.iterdir()
            if d.is_dir() and not d.name.startswith(".")
        )
        if available:
            _log.debug(
                "Locale '%s' not found for %s/%s/%s; falling back to '%s'",
                locale,
                namespace,
                project,
                version,
                available[0],
            )
            return (version, available[0])

        _log.warning(
            "No locale found on disk: %s/%s/%s",
            namespace,
            project,
            version,
        )
        raise LocaleNotFound(f"No locale found for {namespace}/{project}/{version}")

    def update_namespace_acl(
        self,
        namespace: str,
        role: str,
        read: bool,
        write: bool,
        admin: bool = False,
    ) -> None:
        """Add or update a role entry in the namespace ACL.

        If a role with the given name already exists, updates its
        flags. Otherwise appends a new entry.

        :param namespace: Namespace name.
        :param role: Role string to add or update.
        :param read: Whether to grant read access.
        :param write: Whether to grant write access.
        :param admin: Whether to grant administration.
        :raises NamespaceNotFound: If the namespace does not exist.
        """
        ns_dir = self._namespace_dir(namespace)
        if not ns_dir.exists():
            raise NamespaceNotFound(namespace)
        meta = self.get_namespace_meta(namespace)
        owner = str(meta.get("owner", ""))
        owner_display_name = str(meta.get("owner_display_name", ""))
        display_name = str(meta.get("display_name", ""))
        versioning = str(meta.get("versioning", ""))
        access = meta.get("access", {})
        if not isinstance(access, dict):
            access = {}
        public_read = bool(access.get("public_read", False))
        browsable = bool(access.get("browsable", True))
        roles: list[dict[str, object]] = []
        for entry in access.get("roles", []):
            if not isinstance(entry, dict):
                continue
            if entry.get("role") == role:
                continue
            roles.append(dict(entry))
        roles.append({"role": role, "read": read, "write": write, "admin": admin})
        _write_namespace_toml(
            ns_dir / "namespace.toml",
            owner=owner,
            public_read=public_read,
            roles=roles,
            versioning=versioning,
            browsable=browsable,
            owner_display_name=owner_display_name,
            display_name=display_name,
        )

    def remove_namespace_role(self, namespace: str, role: str) -> None:
        """Remove a role entry from the namespace ACL.

        :param namespace: Namespace name.
        :param role: Role string to remove.
        :raises NamespaceNotFound: If the namespace does not exist.
        """
        ns_dir = self._namespace_dir(namespace)
        if not ns_dir.exists():
            raise NamespaceNotFound(namespace)
        meta = self.get_namespace_meta(namespace)
        owner = str(meta.get("owner", ""))
        owner_display_name = str(meta.get("owner_display_name", ""))
        display_name = str(meta.get("display_name", ""))
        versioning = str(meta.get("versioning", ""))
        access = meta.get("access", {})
        if not isinstance(access, dict):
            access = {}
        public_read = bool(access.get("public_read", False))
        browsable = bool(access.get("browsable", True))
        roles: list[dict[str, object]] = [
            dict(e)
            for e in access.get("roles", [])
            if isinstance(e, dict) and e.get("role") != role
        ]
        _write_namespace_toml(
            ns_dir / "namespace.toml",
            owner=owner,
            public_read=public_read,
            roles=roles,
            versioning=versioning,
            browsable=browsable,
            owner_display_name=owner_display_name,
            display_name=display_name,
        )

    def update_namespace_flags(
        self,
        namespace: str,
        public_read: bool,
        browsable: bool,
    ) -> None:
        """Update the public_read and browsable flags.

        Rewrites namespace.toml preserving all role entries and
        other fields while updating only the two flag values.

        :param namespace: Namespace name.
        :param public_read: New value for the public_read flag.
        :param browsable: New value for the browsable flag.
        :raises NamespaceNotFound: If the namespace does not exist.
        """
        ns_dir = self._namespace_dir(namespace)
        if not ns_dir.exists():
            raise NamespaceNotFound(namespace)
        meta = self.get_namespace_meta(namespace)
        owner = str(meta.get("owner", ""))
        owner_display_name = str(meta.get("owner_display_name", ""))
        display_name = str(meta.get("display_name", ""))
        versioning = str(meta.get("versioning", ""))
        access = meta.get("access", {})
        if not isinstance(access, dict):
            access = {}
        roles: list[dict[str, object]] = [
            dict(e) for e in access.get("roles", []) if isinstance(e, dict)
        ]
        _write_namespace_toml(
            ns_dir / "namespace.toml",
            owner=owner,
            public_read=public_read,
            roles=roles,
            versioning=versioning,
            browsable=browsable,
            owner_display_name=owner_display_name,
            display_name=display_name,
        )

    def transfer_ownership(
        self,
        namespace: str,
        new_owner: str,
        new_owner_display_name: str = "",
    ) -> None:
        """Transfer namespace ownership to a new owner.

        Rewrites namespace.toml preserving all other fields while
        updating the ``owner`` and ``owner_display_name``
        fields.

        :param namespace: Namespace name.
        :param new_owner: Subject of the new owner.
        :param new_owner_display_name: Human-readable name for the
            new owner, stored as a weak-reference.
        :raises NamespaceNotFound: If the namespace does not exist.
        """
        ns_dir = self._namespace_dir(namespace)
        if not ns_dir.exists():
            raise NamespaceNotFound(namespace)
        meta = self.get_namespace_meta(namespace)
        display_name = str(meta.get("display_name", ""))
        versioning = str(meta.get("versioning", ""))
        access = meta.get("access", {})
        if not isinstance(access, dict):
            access = {}
        public_read = bool(access.get("public_read", False))
        browsable = bool(access.get("browsable", True))
        roles: list[dict[str, object]] = [
            dict(e) for e in access.get("roles", []) if isinstance(e, dict)
        ]
        _write_namespace_toml(
            ns_dir / "namespace.toml",
            owner=new_owner,
            public_read=public_read,
            roles=roles,
            versioning=versioning,
            browsable=browsable,
            owner_display_name=new_owner_display_name,
            display_name=display_name,
        )
        _log.info(
            "Namespace ownership transferred: %s -> %s",
            namespace,
            new_owner,
        )
