"""Unified persistent cloud storage, consistent backups, restoration, and bounded local cache.

PrivacyGuard works fully locally without cloud storage. When a persistent storage root
(for example ``G:\\Мой диск\\PrivacyGuard``) is configured via ``PRIVACYGUARD_STORAGE_ROOT``
or a machine-local JSON config file, this module manages datasets, models, experiment
artifacts, verified Git source archives, and consistent encrypted Vault/history snapshots.

Security invariants:
- Live SQLite databases NEVER open directly on synced cloud folders.
- Cryptographic keys (``*.dpapi``, ``*.key``, ``*.pem``) and ``authority.db`` NEVER leave
  the local machine or enter cloud storage.
- Restoring a Vault snapshot honors live ``authority.db`` tombstones, revocations, key
  rotations, and expiry for both ``data.db`` and ``history.db``.
"""

from __future__ import annotations

import argparse
import ctypes
import hashlib
import json
import os
import secrets
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
import zipfile
from collections.abc import Callable, Iterator
from contextlib import closing, contextmanager
from ctypes import wintypes
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .vault import Scope, VaultAuthority, VaultError
from .vault_keys import KeyStore

__all__ = [
    "CATEGORIES",
    "CloudStorage",
    "LocalCacheManager",
    "STORAGE_SCHEMA_VERSION",
    "StorageError",
    "StorageLayout",
    "resolve_storage_root",
    "save_storage_config",
    "sha256_file",
]

STORAGE_SCHEMA_VERSION = 1
DEFAULT_MIN_FREE_BYTES = 50 * 1024 * 1024  # 50 MiB safety margin
DEFAULT_CACHE_MAX_BYTES = 256 * 1024 * 1024  # 256 MiB local cache cap
DEFAULT_CACHE_TTL_SECONDS = 7 * 86_400
CONFIG_FILENAME = ".privacyguard-storage.json"

CATEGORIES: tuple[str, ...] = (
    "datasets/raw",
    "datasets/processed",
    "models/checkpoints",
    "models/artifacts",
    "experiments",
    "backups/source",
    "backups/releases",
    "backups/vaults",
    "metadata",
)

_FORBIDDEN_SUFFIXES = frozenset({".dpapi", ".key", ".pem", ".pfx", ".p12"})
_FORBIDDEN_NAMES = frozenset({"authority.db", "authority.db-journal", "authority.db-wal", ".env"})


class StorageError(RuntimeError):
    """Stable error code for storage, backup, sync, and cache failures."""

    def __init__(self, code: str, detail: str = "") -> None:
        self.code = code
        self.detail = detail
        super().__init__(f"{code}: {detail}" if detail else code)


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        while chunk := stream.read(1024 * 1024):
            digest.update(chunk)
    return digest.hexdigest()


def _utc_now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def _is_forbidden_cloud_path(path: Path) -> bool:
    name = path.name.lower()
    if name in _FORBIDDEN_NAMES or name.startswith(".env."):
        return True
    if path.suffix.lower() in _FORBIDDEN_SUFFIXES:
        return True
    return any(part.lower() == "keys" for part in path.parts)


def _safe_relative(rel: str | Path) -> Path:
    path = Path(rel)
    if path.is_absolute() or ".." in path.parts or not path.parts:
        raise StorageError("STORAGE_POLICY_VIOLATION", "invalid relative storage path")
    if _is_forbidden_cloud_path(path):
        raise StorageError("STORAGE_POLICY_VIOLATION", "secrets and authority databases cannot be stored in cloud")
    return path


def _publish_new(staging: Path, destination: Path) -> None:
    if os.name == "nt":
        move = ctypes.WinDLL("kernel32", use_last_error=True).MoveFileExW
        move.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD]
        move.restype = wintypes.BOOL
        if not move(str(staging), str(destination), 8):  # MOVEFILE_WRITE_THROUGH, no replace
            err = ctypes.get_last_error()
            if err in (80, 183):
                raise FileExistsError(str(destination))
            raise OSError(err, "atomic publish failed")
    else:
        os.link(staging, destination)
        staging.unlink(missing_ok=True)


def _check_free_space(directory: Path, required_bytes: int, min_free_bytes: int) -> None:
    try:
        usage = shutil.disk_usage(directory)
    except OSError as error:
        raise StorageError("STORAGE_UNAVAILABLE", str(error)) from None
    if usage.free < required_bytes + min_free_bytes:
        raise StorageError("STORAGE_SPACE_LOW", f"need {required_bytes + min_free_bytes} bytes, free {usage.free}")


def _atomic_write_bytes(destination: Path, data: bytes, *, overwrite: bool = False,
                        expected_sha256: str | None = None,
                        min_free_bytes: int = DEFAULT_MIN_FREE_BYTES) -> str:
    digest = sha256_bytes(data)
    if expected_sha256 is not None and digest != expected_sha256.lower():
        raise StorageError("STORAGE_INTEGRITY", "checksum mismatch before write")
    destination.parent.mkdir(parents=True, exist_ok=True)
    _check_free_space(destination.parent, len(data), min_free_bytes)
    staging = destination.parent / f".tmp-{os.getpid()}-{secrets.token_hex(6)}"
    try:
        with staging.open("wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        if sha256_file(staging) != digest:
            raise StorageError("STORAGE_INTEGRITY", "staging checksum mismatch")
        if overwrite:
            os.replace(staging, destination)
        else:
            try:
                _publish_new(staging, destination)
            except FileExistsError:
                raise StorageError("STORAGE_EXISTS", f"destination exists: {destination.name}") from None
        if sha256_file(destination) != digest:
            raise StorageError("STORAGE_INTEGRITY", "post-write checksum verification failed")
        return digest
    except StorageError:
        staging.unlink(missing_ok=True)
        raise
    except OSError as error:
        staging.unlink(missing_ok=True)
        raise StorageError("STORAGE_UNAVAILABLE", str(error)) from None


def _atomic_copy_file(source: Path, destination: Path, *, overwrite: bool = False,
                      expected_sha256: str | None = None,
                      min_free_bytes: int = DEFAULT_MIN_FREE_BYTES) -> tuple[str, int]:
    source = Path(source)
    if not source.is_file():
        raise StorageError("STORAGE_NOT_FOUND", f"source missing: {source.name}")
    if _is_forbidden_cloud_path(source):
        raise StorageError("STORAGE_POLICY_VIOLATION", "secrets and authority databases cannot be stored in cloud")
    size = source.stat().st_size
    destination.parent.mkdir(parents=True, exist_ok=True)
    _check_free_space(destination.parent, size, min_free_bytes)
    staging = destination.parent / f".tmp-{os.getpid()}-{secrets.token_hex(6)}"
    try:
        digest = hashlib.sha256()
        with source.open("rb") as src, staging.open("wb") as dst:
            while chunk := src.read(1024 * 1024):
                dst.write(chunk)
                digest.update(chunk)
            dst.flush()
            os.fsync(dst.fileno())
        actual = digest.hexdigest()
        if expected_sha256 is not None and actual != expected_sha256.lower():
            raise StorageError("STORAGE_INTEGRITY", "checksum mismatch during copy")
        if sha256_file(staging) != actual:
            raise StorageError("STORAGE_INTEGRITY", "staging checksum mismatch")
        if overwrite:
            os.replace(staging, destination)
        else:
            try:
                _publish_new(staging, destination)
            except FileExistsError:
                raise StorageError("STORAGE_EXISTS", f"destination exists: {destination.name}") from None
        if sha256_file(destination) != actual or destination.stat().st_size != size:
            raise StorageError("STORAGE_INTEGRITY", "post-copy checksum verification failed")
        return actual, size
    except StorageError:
        staging.unlink(missing_ok=True)
        raise
    except OSError as error:
        staging.unlink(missing_ok=True)
        raise StorageError("STORAGE_UNAVAILABLE", str(error)) from None


def _atomic_write_json(destination: Path, payload: dict[str, Any], *, overwrite: bool = True,
                       min_free_bytes: int = DEFAULT_MIN_FREE_BYTES) -> str:
    raw = (json.dumps(payload, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    return _atomic_write_bytes(destination, raw, overwrite=overwrite, min_free_bytes=min_free_bytes)


def _find_repo_root(start: Path | None = None) -> Path | None:
    current = (start or Path.cwd()).resolve()
    for candidate in (current, *current.parents):
        if (candidate / "pyproject.toml").is_file() and (candidate / "src" / "privacyguard").is_dir():
            return candidate
    return None


def _read_config_root(config_path: Path) -> Path | None:
    if not config_path.is_file():
        return None
    try:
        data = json.loads(config_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    raw = data.get("storage_root") if isinstance(data, dict) else None
    if isinstance(raw, str) and raw.strip():
        return Path(raw.strip())
    return None


def resolve_storage_root(explicit: Path | str | None = None, *, repo_root: Path | None = None) -> Path | None:
    """Resolve persistent storage root without making cloud storage mandatory for local users.

    Precedence:
    1. Explicit path argument
    2. ``PRIVACYGUARD_STORAGE_ROOT`` environment variable
    3. ``<repo_root>/.privacyguard-storage.json`` (machine-local, gitignored)
    4. ``%LOCALAPPDATA%\\PrivacyGuard\\storage.json``
    5. ``None`` (standalone local-only mode)
    """
    if explicit is not None and str(explicit).strip():
        return Path(explicit)
    env = os.environ.get("PRIVACYGUARD_STORAGE_ROOT", "").strip()
    if env:
        return Path(env)
    root = repo_root or _find_repo_root()
    if root is not None:
        configured = _read_config_root(root / CONFIG_FILENAME)
        if configured is not None:
            return configured
    local_app = os.environ.get("LOCALAPPDATA", "").strip()
    if local_app:
        configured = _read_config_root(Path(local_app) / "PrivacyGuard" / "storage.json")
        if configured is not None:
            return configured
    return None


def save_storage_config(storage_root: Path | str, config_path: Path) -> Path:
    """Write a machine-local storage configuration JSON file."""
    target = Path(config_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "schema_version": STORAGE_SCHEMA_VERSION,
        "storage_root": str(Path(storage_root)),
        "updated_at": _utc_now(),
    }
    _atomic_write_json(target, payload, overwrite=True, min_free_bytes=0)
    return target


@dataclass(frozen=True, slots=True)
class StorageLayout:
    """Canonical directory structure under the persistent storage root."""

    root: Path

    @property
    def manifest(self) -> Path:
        return self.root / "manifest.json"

    @property
    def datasets_raw(self) -> Path:
        return self.root / "datasets" / "raw"

    @property
    def datasets_processed(self) -> Path:
        return self.root / "datasets" / "processed"

    @property
    def datasets_registry(self) -> Path:
        return self.root / "datasets" / "registry.json"

    @property
    def models_checkpoints(self) -> Path:
        return self.root / "models" / "checkpoints"

    @property
    def models_artifacts(self) -> Path:
        return self.root / "models" / "artifacts"

    @property
    def experiments(self) -> Path:
        return self.root / "experiments"

    @property
    def backups_source(self) -> Path:
        return self.root / "backups" / "source"

    @property
    def backups_releases(self) -> Path:
        return self.root / "backups" / "releases"

    @property
    def backups_vaults(self) -> Path:
        return self.root / "backups" / "vaults"

    @property
    def metadata(self) -> Path:
        return self.root / "metadata"

    @property
    def migration_log(self) -> Path:
        return self.metadata / "migration-log.json"

    def category_dir(self, category: str) -> Path:
        if category not in CATEGORIES:
            raise StorageError("STORAGE_POLICY_VIOLATION", f"unknown storage category: {category}")
        return self.root / Path(category)


class CloudStorage:
    """Persistent storage manager with atomic writes, SHA-256 verification, and consistent backups."""

    def __init__(self, root: Path | str, *, min_free_bytes: int = DEFAULT_MIN_FREE_BYTES) -> None:
        self.layout = StorageLayout(Path(root))
        self._min_free_bytes = min_free_bytes

    @property
    def root(self) -> Path:
        return self.layout.root

    def _require_available(self) -> None:
        if not self.root.exists() or not self.root.is_dir():
            raise StorageError("STORAGE_UNAVAILABLE", f"storage root unavailable: {self.root}")

    @contextmanager
    def _lock(self, timeout: float = 5.0, stale_seconds: float = 300.0) -> Iterator[None]:
        self._require_available()
        self.layout.metadata.mkdir(parents=True, exist_ok=True)
        lock_path = self.layout.metadata / ".storage.lock"
        deadline = time.monotonic() + timeout
        while True:
            try:
                fd = os.open(lock_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
                try:
                    os.write(fd, json.dumps({"pid": os.getpid(), "ts": time.time()}).encode("ascii"))
                finally:
                    os.close(fd)
                break
            except FileExistsError:
                try:
                    age = time.time() - lock_path.stat().st_mtime
                    if age > stale_seconds:
                        lock_path.unlink(missing_ok=True)
                        continue
                except OSError:
                    pass
                if time.monotonic() >= deadline:
                    raise StorageError("STORAGE_LOCKED", "concurrent storage write in progress") from None
                time.sleep(0.05)
            except OSError as error:
                raise StorageError("STORAGE_UNAVAILABLE", str(error)) from None
        try:
            yield
        finally:
            lock_path.unlink(missing_ok=True)

    def initialize(self) -> dict[str, Any]:
        """Create canonical directory layout and manifest.json idempotently."""
        try:
            self.root.mkdir(parents=True, exist_ok=True)
            for category in CATEGORIES:
                self.layout.category_dir(category).mkdir(parents=True, exist_ok=True)
        except OSError as error:
            raise StorageError("STORAGE_UNAVAILABLE", str(error)) from None
        with self._lock():
            if self.layout.manifest.is_file():
                manifest = self._read_manifest()
            else:
                manifest = {
                    "schema_version": STORAGE_SCHEMA_VERSION,
                    "project": "PrivacyGuard",
                    "created_at": _utc_now(),
                    "categories": list(CATEGORIES),
                    "security": {
                        "keys_synced": False,
                        "authority_db_synced": False,
                        "live_sqlite_on_cloud": False,
                        "vault_snapshots_encrypted": True,
                    },
                }
                _atomic_write_json(self.layout.manifest, manifest, overwrite=True,
                                   min_free_bytes=self._min_free_bytes)
            if not self.layout.datasets_registry.is_file():
                _atomic_write_json(
                    self.layout.datasets_registry,
                    {"schema_version": STORAGE_SCHEMA_VERSION, "datasets": {}},
                    overwrite=True,
                    min_free_bytes=self._min_free_bytes,
                )
            if not self.layout.migration_log.is_file():
                _atomic_write_json(
                    self.layout.migration_log,
                    {"schema_version": STORAGE_SCHEMA_VERSION, "migrations": []},
                    overwrite=True,
                    min_free_bytes=self._min_free_bytes,
                )
        return manifest

    def _read_manifest(self) -> dict[str, Any]:
        try:
            data = json.loads(self.layout.manifest.read_text(encoding="utf-8"))
        except (OSError, ValueError) as error:
            raise StorageError("STORAGE_INTEGRITY", f"invalid manifest: {error}") from None
        if not isinstance(data, dict) or data.get("project") != "PrivacyGuard":
            raise StorageError("STORAGE_INTEGRITY", "unexpected manifest contents")
        return data

    def health(self) -> dict[str, Any]:
        """Verify mount availability, read/write access, free space, and manifest integrity."""
        self._require_available()
        manifest = self._read_manifest()
        usage = shutil.disk_usage(self.root)
        probe = self.layout.metadata / f".health-{os.getpid()}-{secrets.token_hex(4)}"
        try:
            self.layout.metadata.mkdir(parents=True, exist_ok=True)
            probe.write_bytes(b"ok")
            if probe.read_bytes() != b"ok":
                raise StorageError("STORAGE_INTEGRITY", "storage readback mismatch")
        except OSError as error:
            raise StorageError("STORAGE_UNAVAILABLE", str(error)) from None
        finally:
            probe.unlink(missing_ok=True)
        return {
            "ok": True,
            "root": str(self.root),
            "schema_version": manifest.get("schema_version"),
            "free_bytes": usage.free,
            "total_bytes": usage.total,
        }

    # Generic artifact operations ----------------------------------------------

    def put_bytes(self, data: bytes, category: str, rel_name: str | Path, *,
                  expected_sha256: str | None = None, overwrite: bool = False) -> dict[str, Any]:
        self._require_available()
        rel = _safe_relative(rel_name)
        destination = self.layout.category_dir(category) / rel
        digest = _atomic_write_bytes(
            destination, data, overwrite=overwrite, expected_sha256=expected_sha256,
            min_free_bytes=self._min_free_bytes,
        )
        return {"path": str(destination), "relative": f"{category}/{rel.as_posix()}",
                "sha256": digest, "bytes": len(data)}

    def put_file(self, source: Path | str, category: str, rel_name: str | Path | None = None, *,
                 expected_sha256: str | None = None, overwrite: bool = False) -> dict[str, Any]:
        self._require_available()
        src = Path(source)
        rel = _safe_relative(rel_name if rel_name is not None else src.name)
        destination = self.layout.category_dir(category) / rel
        digest, size = _atomic_copy_file(
            src, destination, overwrite=overwrite, expected_sha256=expected_sha256,
            min_free_bytes=self._min_free_bytes,
        )
        return {"path": str(destination), "relative": f"{category}/{rel.as_posix()}",
                "sha256": digest, "bytes": size}

    def verify_file(self, category: str, rel_name: str | Path, expected_sha256: str) -> bool:
        self._require_available()
        target = self.layout.category_dir(category) / _safe_relative(rel_name)
        if not target.is_file():
            raise StorageError("STORAGE_NOT_FOUND", f"missing file: {target.name}")
        actual = sha256_file(target)
        if actual != expected_sha256.lower():
            raise StorageError("STORAGE_INTEGRITY", f"checksum mismatch for {target.name}")
        return True

    def migrate_file(self, source: Path | str, category: str, rel_name: str | Path | None = None, *,
                     delete_source: bool = False, overwrite: bool = False) -> dict[str, Any]:
        """Copy a local file atomically to cloud storage, verify SHA-256, log it, and optionally delete source."""
        src = Path(source).resolve()
        if not src.is_file():
            raise StorageError("STORAGE_NOT_FOUND", f"source missing: {src}")
        expected = sha256_file(src)
        receipt = self.put_file(src, category, rel_name, expected_sha256=expected, overwrite=overwrite)
        # Re-verify destination independently before any source deletion.
        dest = Path(receipt["path"])
        if sha256_file(dest) != expected or dest.stat().st_size != src.stat().st_size:
            raise StorageError("STORAGE_INTEGRITY", "post-migration verification failed; source kept")
        deleted = False
        if delete_source:
            src.unlink()
            deleted = True
        entry = {
            "timestamp": _utc_now(),
            "source": str(src),
            "destination": receipt["relative"],
            "sha256": expected,
            "bytes": receipt["bytes"],
            "source_deleted": deleted,
        }
        with self._lock():
            log = {"schema_version": STORAGE_SCHEMA_VERSION, "migrations": []}
            if self.layout.migration_log.is_file():
                try:
                    log = json.loads(self.layout.migration_log.read_text(encoding="utf-8"))
                except (OSError, ValueError):
                    pass
            log.setdefault("migrations", []).append(entry)
            _atomic_write_json(self.layout.migration_log, log, overwrite=True,
                               min_free_bytes=self._min_free_bytes)
        return entry

    # Dataset management -------------------------------------------------------

    def record_dataset(self, dataset_id: str, rel_name: str, *, sha256: str, size: int,
                       licence: str = "", role: str = "") -> None:
        with self._lock():
            registry = {"schema_version": STORAGE_SCHEMA_VERSION, "datasets": {}}
            if self.layout.datasets_registry.is_file():
                try:
                    registry = json.loads(self.layout.datasets_registry.read_text(encoding="utf-8"))
                except (OSError, ValueError):
                    pass
            registry.setdefault("datasets", {})[dataset_id] = {
                "file": rel_name,
                "sha256": sha256,
                "bytes": size,
                "licence": licence,
                "role": role,
                "stored_at": _utc_now(),
            }
            _atomic_write_json(self.layout.datasets_registry, registry, overwrite=True,
                               min_free_bytes=self._min_free_bytes)

    # Git source backup & restore ----------------------------------------------

    def backup_source(self, repo_root: Path | str, backup_id: str) -> dict[str, Any]:
        """Create a verified Git archive of HEAD in backups/source/ and confirm tree-hash match."""
        self.initialize()
        repo = Path(repo_root).resolve()
        commit = subprocess.run(["git", "rev-parse", "HEAD"], cwd=repo, capture_output=True, text=True, check=True)
        tree = subprocess.run(["git", "rev-parse", "HEAD^{tree}"], cwd=repo, capture_output=True, text=True, check=True)
        commit_sha = commit.stdout.strip()
        expected_tree = tree.stdout.strip()
        safe_id = _safe_relative(backup_id).name
        with tempfile.TemporaryDirectory(prefix="pg-src-backup-") as tmp:
            tmp_path = Path(tmp)
            archive = tmp_path / f"{safe_id}.zip"
            subprocess.run(["git", "archive", "--format=zip", "--output", str(archive), "HEAD"],
                           cwd=repo, capture_output=True, text=True, check=True)
            digest = sha256_file(archive)
            # Independent restoration check: extract and compute Git tree hash.
            verify_dir = tmp_path / "verify"
            verify_dir.mkdir()
            with zipfile.ZipFile(archive, "r") as zf:
                zf.extractall(verify_dir)
            subprocess.run(["git", "init", "-q"], cwd=verify_dir, check=True)
            subprocess.run(["git", "add", "-A"], cwd=verify_dir, check=True)
            restored_tree = subprocess.run(["git", "write-tree"], cwd=verify_dir,
                                           capture_output=True, text=True, check=True).stdout.strip()
            if restored_tree != expected_tree:
                raise StorageError("STORAGE_INTEGRITY",
                                   f"archive tree mismatch: {restored_tree} != {expected_tree}")
            receipt = self.put_file(archive, "backups/source", f"{safe_id}.zip", expected_sha256=digest)
            sha_line = f"{digest}  {safe_id}.zip\n".encode("ascii")
            self.put_bytes(sha_line, "backups/source", f"{safe_id}.zip.sha256", overwrite=True)
            meta = {
                "schema_version": STORAGE_SCHEMA_VERSION,
                "backup_id": safe_id,
                "commit": commit_sha,
                "tree": expected_tree,
                "sha256": digest,
                "bytes": receipt["bytes"],
                "created_at": _utc_now(),
                "verified_tree": restored_tree,
            }
            self.put_bytes((json.dumps(meta, indent=2) + "\n").encode("utf-8"),
                           "backups/source", f"{safe_id}.meta.json", overwrite=True)
        return meta

    def restore_source(self, backup_id: str, destination: Path | str) -> dict[str, Any]:
        """Verify SHA-256 of a stored source archive and safely extract it to destination."""
        self._require_available()
        safe_id = _safe_relative(backup_id).name
        archive = self.layout.backups_source / f"{safe_id}.zip"
        sha_file = self.layout.backups_source / f"{safe_id}.zip.sha256"
        if not archive.is_file() or not sha_file.is_file():
            raise StorageError("STORAGE_NOT_FOUND", f"source backup not found: {safe_id}")
        expected = sha_file.read_text(encoding="ascii").strip().split()[0].lower()
        actual = sha256_file(archive)
        if actual != expected:
            raise StorageError("STORAGE_INTEGRITY", f"source backup checksum mismatch: {safe_id}")
        dest = Path(destination).resolve()
        dest.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(archive, "r") as zf:
            for member in zf.infolist():
                target = (dest / member.filename).resolve()
                if not target.is_relative_to(dest):
                    raise StorageError("STORAGE_INTEGRITY", "unsafe path in archive")
            zf.extractall(dest)
        return {"backup_id": safe_id, "sha256": actual, "destination": str(dest)}

    # Consistent Vault + History snapshot backup & restore ---------------------

    def backup_vault(self, workspace_home: Path | str, *, key_store: KeyStore | None = None,
                     snapshot_id: str | None = None) -> dict[str, Any]:
        """Publish a consistent encrypted data-only Vault + sealed history snapshot.

        Keys (``keys/*.dpapi``) and ``authority.db`` are NEVER copied to cloud storage (`SR-14`).
        """
        self.initialize()
        home = Path(workspace_home).resolve()
        vault_dir = home / "vault"
        authority_path = vault_dir / "authority.db"
        data_path = vault_dir / "data.db"
        history_path = home / "history.db"
        if not authority_path.is_file() or not data_path.is_file():
            raise StorageError("STORAGE_NOT_FOUND", "local vault databases not found")
        if key_store is None:
            from .vault_keys import WindowsKeyStore

            key_store = WindowsKeyStore(vault_dir / "keys")
        authority = VaultAuthority(authority_path, data_path, key_store)
        try:
            meta = authority.vault_metadata()
        except VaultError as error:
            raise StorageError("STORAGE_INTEGRITY", error.code) from None

        snap_id = _safe_relative(
            snapshot_id or f"vault-{meta['vault_id'][:8]}-{time.strftime('%Y%m%dT%H%M%SZ', time.gmtime())}"
        ).name
        snap_dir = self.layout.backups_vaults / snap_id
        if snap_dir.exists():
            raise StorageError("STORAGE_EXISTS", f"snapshot already exists: {snap_id}")

        with tempfile.TemporaryDirectory(prefix="pg-vault-snap-") as tmp:
            tmp_path = Path(tmp)
            staged_data = tmp_path / "data.db"
            try:
                authority.backup_data(staged_data)
            except VaultError as error:
                raise StorageError("STORAGE_INTEGRITY", error.code) from None
            data_sha = sha256_file(staged_data)
            data_size = staged_data.stat().st_size

            files_manifest: dict[str, dict[str, Any]] = {
                "data.db": {"sha256": data_sha, "bytes": data_size},
            }
            staged_history = tmp_path / "history.db"
            has_history = False
            if history_path.is_file():
                _backup_sqlite_consistent(history_path, staged_history)
                files_manifest["history.db"] = {
                    "sha256": sha256_file(staged_history),
                    "bytes": staged_history.stat().st_size,
                }
                has_history = True

            manifest = {
                "schema_version": STORAGE_SCHEMA_VERSION,
                "snapshot_id": snap_id,
                "created_at": _utc_now(),
                "vault_id": meta["vault_id"],
                "key_version": meta["key_version"],
                "includes_keys": False,
                "includes_authority": False,
                "files": files_manifest,
            }
            with self._lock():
                snap_dir.mkdir(parents=True, exist_ok=False)
                try:
                    _atomic_copy_file(staged_data, snap_dir / "data.db",
                                      expected_sha256=data_sha, min_free_bytes=self._min_free_bytes)
                    if has_history:
                        _atomic_copy_file(staged_history, snap_dir / "history.db",
                                          expected_sha256=files_manifest["history.db"]["sha256"],
                                          min_free_bytes=self._min_free_bytes)
                    _atomic_write_json(snap_dir / "snapshot.json", manifest, overwrite=False,
                                       min_free_bytes=self._min_free_bytes)
                except Exception:
                    shutil.rmtree(snap_dir, ignore_errors=True)
                    raise
        return manifest

    def restore_vault(self, snapshot_id: str, workspace_home: Path | str, *,
                      key_store: KeyStore | None = None,
                      sealer: tuple[Callable[[bytes], bytes], Callable[[bytes], bytes]] | None = None) -> dict[str, Any]:
        """Restore encrypted data.db and reconciled history.db while honoring live authority.db (`SR-14`).

        Any scope tombstoned, revoked, or expired in live ``authority.db`` remains permanently
        inaccessible and is stripped from restored ``history.db`` and purged from ``data.db``.
        """
        self._require_available()
        snap_id = _safe_relative(snapshot_id).name
        snap_dir = self.layout.backups_vaults / snap_id
        manifest_path = snap_dir / "snapshot.json"
        if not manifest_path.is_file():
            raise StorageError("STORAGE_NOT_FOUND", f"snapshot not found: {snap_id}")
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as error:
            raise StorageError("STORAGE_INTEGRITY", f"corrupt snapshot manifest: {error}") from None

        files = manifest.get("files", {})
        data_meta = files.get("data.db")
        if not isinstance(data_meta, dict) or "sha256" not in data_meta:
            raise StorageError("STORAGE_INTEGRITY", "snapshot missing data.db metadata")
        snap_data = snap_dir / "data.db"
        if not snap_data.is_file() or sha256_file(snap_data) != data_meta["sha256"]:
            raise StorageError("STORAGE_INTEGRITY", "snapshot data.db checksum mismatch")

        home = Path(workspace_home).resolve()
        vault_dir = home / "vault"
        authority_path = vault_dir / "authority.db"
        data_path = vault_dir / "data.db"
        if not authority_path.is_file():
            raise StorageError("STORAGE_NOT_FOUND", "live local authority.db is required for restoration")
        if key_store is None:
            from .vault_keys import WindowsKeyStore

            key_store = WindowsKeyStore(vault_dir / "keys")
        authority = VaultAuthority(authority_path, data_path, key_store)
        try:
            live_meta = authority.vault_metadata()
        except VaultError as error:
            raise StorageError("STORAGE_INTEGRITY", error.code) from None
        if live_meta["vault_id"] != manifest.get("vault_id"):
            raise StorageError("STORAGE_INTEGRITY", "snapshot vault_id does not match live authority")

        with tempfile.TemporaryDirectory(prefix="pg-vault-restore-") as tmp:
            tmp_path = Path(tmp)
            local_data = tmp_path / "data.db"
            shutil.copy2(snap_data, local_data)
            try:
                authority.restore_data_offline(local_data)
                purged = authority.purge_expired()
            except VaultError as error:
                raise StorageError("STORAGE_INTEGRITY", error.code) from None

            restored_history = 0
            filtered_history = 0
            history_meta = files.get("history.db")
            if isinstance(history_meta, dict) and "sha256" in history_meta:
                snap_history = snap_dir / "history.db"
                if not snap_history.is_file() or sha256_file(snap_history) != history_meta["sha256"]:
                    raise StorageError("STORAGE_INTEGRITY", "snapshot history.db checksum mismatch")
                if sealer is None:
                    from .protection import _windows_seal

                    _, unseal = _windows_seal()
                else:
                    _, unseal = sealer
                staged_history = home / f".history-restore-{os.getpid()}-{secrets.token_hex(4)}.db"
                try:
                    shutil.copy2(snap_history, staged_history)
                    restored_history, filtered_history = _reconcile_history(staged_history, authority, unseal)
                    os.replace(staged_history, home / "history.db")
                finally:
                    staged_history.unlink(missing_ok=True)

        return {
            "snapshot_id": snap_id,
            "vault_id": live_meta["vault_id"],
            "purged_vault_records": purged,
            "history_restored": restored_history,
            "history_filtered_out": filtered_history,
        }

    # Inventory ----------------------------------------------------------------

    def inventory(self) -> dict[str, Any]:
        """Return sizes and file counts across every storage category."""
        self._require_available()
        summary: dict[str, dict[str, Any]] = {}
        total_files = 0
        total_bytes = 0
        for category in CATEGORIES:
            folder = self.layout.category_dir(category)
            count = 0
            size = 0
            if folder.is_dir():
                for path in folder.rglob("*"):
                    if path.is_file() and not path.name.startswith(".tmp-") and path.name != ".storage.lock":
                        count += 1
                        size += path.stat().st_size
            summary[category] = {"files": count, "bytes": size}
            total_files += count
            total_bytes += size
        return {
            "root": str(self.root),
            "total_files": total_files,
            "total_bytes": total_bytes,
            "categories": summary,
        }


def _backup_sqlite_consistent(source: Path, destination: Path) -> None:
    """Create a consistent SQLite snapshot after integrity verification."""
    try:
        with (
            closing(sqlite3.connect(source.as_uri() + "?mode=ro", uri=True, timeout=5)) as src,
            closing(sqlite3.connect(destination, timeout=5)) as dst,
        ):
            if src.execute("PRAGMA integrity_check(1)").fetchall() != [("ok",)]:
                raise StorageError("STORAGE_INTEGRITY", f"corrupt sqlite database: {source.name}")
            src.backup(dst, pages=256, sleep=0.05)
        with closing(sqlite3.connect(destination, timeout=5)) as verify:
            if verify.execute("PRAGMA integrity_check(1)").fetchall() != [("ok",)]:
                raise StorageError("STORAGE_INTEGRITY", f"backup integrity failed: {destination.name}")
    except StorageError:
        raise
    except sqlite3.Error as error:
        raise StorageError("STORAGE_INTEGRITY", str(error)) from None


def _reconcile_history(history_db: Path, authority: VaultAuthority,
                       unseal: Callable[[bytes], bytes]) -> tuple[int, int]:
    """Remove any history record whose scope is tombstoned, revoked, or expired in live authority.db."""
    kept = 0
    removed = 0
    with closing(sqlite3.connect(history_db, timeout=10, isolation_level="IMMEDIATE")) as db:
        if db.execute("PRAGMA integrity_check(1)").fetchall() != [("ok",)]:
            raise StorageError("STORAGE_INTEGRITY", "corrupt history snapshot")
        rows = db.execute("SELECT id, expires, payload FROM records").fetchall()
        now = time.time()
        to_delete: list[str] = []
        for record_id, expires, sealed_payload in rows:
            if expires <= now:
                to_delete.append(record_id)
                continue
            try:
                payload = json.loads(unseal(sealed_payload))
                scope = Scope(*payload["scope"])
                epoch = int(payload["epoch"])
                active = authority.is_scope_active(scope, epoch)
            except Exception:
                active = False
            if active:
                kept += 1
            else:
                to_delete.append(record_id)
        for record_id in to_delete:
            db.execute("DELETE FROM records WHERE id=?", (record_id,))
            removed += 1
        db.commit()
    return kept, removed


class LocalCacheManager:
    """Bounded local ephemeral cache with automatic TTL and LRU eviction."""

    def __init__(self, directory: Path | str, *, max_bytes: int = DEFAULT_CACHE_MAX_BYTES,
                 max_age_seconds: int = DEFAULT_CACHE_TTL_SECONDS) -> None:
        self.directory = Path(directory)
        self.max_bytes = max_bytes
        self.max_age_seconds = max_age_seconds

    def get(self, name: str, *, expected_sha256: str | None = None) -> bytes | None:
        path = self.directory / _safe_relative(name)
        if not path.is_file():
            return None
        try:
            if time.time() - path.stat().st_mtime > self.max_age_seconds:
                path.unlink(missing_ok=True)
                return None
            data = path.read_bytes()
        except OSError:
            return None
        if expected_sha256 is not None and sha256_bytes(data) != expected_sha256.lower():
            path.unlink(missing_ok=True)
            return None
        try:
            os.utime(path, None)
        except OSError:
            pass
        return data

    def put(self, name: str, data: bytes, *, expected_sha256: str | None = None) -> Path:
        self.directory.mkdir(parents=True, exist_ok=True)
        path = self.directory / _safe_relative(name)
        _atomic_write_bytes(path, data, overwrite=True, expected_sha256=expected_sha256, min_free_bytes=0)
        self.cleanup()
        return path

    def cleanup(self) -> dict[str, int]:
        """Remove temp leftovers, expired files, and LRU-evict entries above max_bytes."""
        if not self.directory.is_dir():
            return {"removed_files": 0, "freed_bytes": 0}
        now = time.time()
        removed = 0
        freed = 0
        survivors: list[tuple[float, int, Path]] = []
        for path in self.directory.rglob("*"):
            if not path.is_file():
                continue
            try:
                stat = path.stat()
            except OSError:
                continue
            if path.name.startswith(".tmp-") or (now - stat.st_mtime > self.max_age_seconds):
                path.unlink(missing_ok=True)
                removed += 1
                freed += stat.st_size
            else:
                survivors.append((stat.st_mtime, stat.st_size, path))
        total = sum(size for _, size, _ in survivors)
        survivors.sort(key=lambda item: item[0])  # oldest first
        for _, size, path in survivors:
            if total <= self.max_bytes:
                break
            path.unlink(missing_ok=True)
            total -= size
            removed += 1
            freed += size
        return {"removed_files": removed, "freed_bytes": freed}


# CLI --------------------------------------------------------------------------

def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="PrivacyGuard persistent storage management")
    parser.add_argument("--root", type=Path, default=None, help="Explicit storage root path")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("init", help="Initialize persistent storage layout")
    sub.add_parser("status", help="Check storage health and inventory")

    cfg = sub.add_parser("configure", help="Write machine-local storage config")
    cfg.add_argument("target", type=Path, help="Persistent storage root directory")
    cfg.add_argument("--config", type=Path, default=None, help="Config file path")

    bs = sub.add_parser("backup-source", help="Create verified Git archive backup")
    bs.add_argument("backup_id", help="Backup identifier (e.g. cycle-20261124)")
    bs.add_argument("--repo", type=Path, default=None)

    rs = sub.add_parser("restore-source", help="Verify and extract a Git archive backup")
    rs.add_argument("backup_id")
    rs.add_argument("destination", type=Path)

    bv = sub.add_parser("backup-vault", help="Create consistent encrypted Vault + history snapshot")
    bv.add_argument("--home", type=Path, default=None)
    bv.add_argument("--snapshot-id", default=None)

    rv = sub.add_parser("restore-vault", help="Restore encrypted Vault + reconciled history snapshot")
    rv.add_argument("snapshot_id")
    rv.add_argument("--home", type=Path, default=None)

    mig = sub.add_parser("migrate", help="Migrate a local file to cloud storage with SHA-256 verification")
    mig.add_argument("source", type=Path)
    mig.add_argument("category", choices=CATEGORIES)
    mig.add_argument("--name", default=None)
    mig.add_argument("--delete-source", action="store_true")
    mig.add_argument("--overwrite", action="store_true")

    pc = sub.add_parser("prune-cache", help="Clean up bounded local ephemeral cache")
    pc.add_argument("--cache-dir", type=Path, default=None)

    args = parser.parse_args(argv)
    if os.name == "nt":
        sys.stdout.reconfigure(encoding="utf-8")

    try:
        if args.command == "configure":
            repo = _find_repo_root()
            cfg_path = args.config or ((repo / CONFIG_FILENAME) if repo else Path(CONFIG_FILENAME))
            saved = save_storage_config(args.target, cfg_path)
            print(json.dumps({"configured": str(saved), "storage_root": str(args.target)}, ensure_ascii=False))
            return 0
        if args.command == "prune-cache":
            base = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "PrivacyGuard" / "cache"
            result = LocalCacheManager(args.cache_dir or base).cleanup()
            print(json.dumps(result, ensure_ascii=False))
            return 0

        root = resolve_storage_root(args.root)
        if root is None:
            raise StorageError("STORAGE_UNCONFIGURED", "no persistent storage root configured")
        storage = CloudStorage(root)

        if args.command == "init":
            print(json.dumps(storage.initialize(), ensure_ascii=False, indent=2))
        elif args.command == "status":
            print(json.dumps({"health": storage.health(), "inventory": storage.inventory()},
                             ensure_ascii=False, indent=2))
        elif args.command == "backup-source":
            repo = args.repo or _find_repo_root() or Path.cwd()
            print(json.dumps(storage.backup_source(repo, args.backup_id), ensure_ascii=False, indent=2))
        elif args.command == "restore-source":
            print(json.dumps(storage.restore_source(args.backup_id, args.destination), ensure_ascii=False, indent=2))
        elif args.command == "backup-vault":
            from .protection import default_home

            print(json.dumps(storage.backup_vault(args.home or default_home(), snapshot_id=args.snapshot_id),
                             ensure_ascii=False, indent=2))
        elif args.command == "restore-vault":
            from .protection import default_home

            print(json.dumps(storage.restore_vault(args.snapshot_id, args.home or default_home()),
                             ensure_ascii=False, indent=2))
        elif args.command == "migrate":
            print(json.dumps(storage.migrate_file(args.source, args.category, args.name,
                                                  delete_source=args.delete_source, overwrite=args.overwrite),
                             ensure_ascii=False, indent=2))
        return 0
    except StorageError as error:
        print(json.dumps({"error": error.code, "detail": error.detail}, ensure_ascii=False), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
