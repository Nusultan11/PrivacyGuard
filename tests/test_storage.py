"""Functional, security, integrity, and adverse tests for persistent cloud storage."""

from __future__ import annotations

import hashlib
import json
import os
import time
import zipfile
from pathlib import Path

import pytest

from privacyguard.storage import (
    CATEGORIES,
    CloudStorage,
    LocalCacheManager,
    StorageError,
    resolve_storage_root,
    save_storage_config,
    sha256_file,
)


def test_config_resolution_precedence_and_standalone_mode(tmp_path, monkeypatch):
    repo = tmp_path / "repo"
    (repo / "src" / "privacyguard").mkdir(parents=True)
    (repo / "pyproject.toml").write_text("[project]\nname='privacyguard-ai'\n", encoding="utf-8")
    local_app = tmp_path / "localapp"
    monkeypatch.delenv("PRIVACYGUARD_STORAGE_ROOT", raising=False)
    monkeypatch.setenv("LOCALAPPDATA", str(local_app))

    # Standalone ordinary user: no config -> None
    assert resolve_storage_root(repo_root=repo) is None

    # A per-user pointer is ignored: the installed application must never see cloud storage.
    save_storage_config(tmp_path / "app-cloud", local_app / "PrivacyGuard" / "storage.json")
    assert resolve_storage_root(repo_root=repo) is None

    # Repo-local config
    repo_target = tmp_path / "repo-cloud"
    save_storage_config(repo_target, repo / ".privacyguard-storage.json")
    assert resolve_storage_root(repo_root=repo) == repo_target

    # Env var overrides config files
    env_target = tmp_path / "env-cloud"
    monkeypatch.setenv("PRIVACYGUARD_STORAGE_ROOT", str(env_target))
    assert resolve_storage_root(repo_root=repo) == env_target

    # Explicit overrides everything
    explicit_target = tmp_path / "explicit-cloud"
    assert resolve_storage_root(explicit_target, repo_root=repo) == explicit_target


def test_initialize_health_inventory_and_atomic_writes(tmp_path):
    root = tmp_path / "cloud"
    storage = CloudStorage(root, min_free_bytes=0)
    manifest = storage.initialize()
    assert manifest["project"] == "PrivacyGuard"
    assert manifest["security"]["keys_synced"] is False
    assert manifest["security"]["authority_db_synced"] is False
    for category in CATEGORIES:
        assert (root / Path(category)).is_dir()

    health = storage.health()
    assert health["ok"] is True

    receipt = storage.put_bytes(b"hello-world", "experiments", "run1.json")
    assert storage.verify_file("experiments", "run1.json", receipt["sha256"]) is True

    # Duplicate write refused when overwrite=False
    with pytest.raises(StorageError) as exc:
        storage.put_bytes(b"other", "experiments", "run1.json", overwrite=False)
    assert exc.value.code == "STORAGE_EXISTS"

    # Tampering detected
    (root / "experiments" / "run1.json").write_bytes(b"corrupted")
    with pytest.raises(StorageError) as exc:
        storage.verify_file("experiments", "run1.json", receipt["sha256"])
    assert exc.value.code == "STORAGE_INTEGRITY"

    inv = storage.inventory()
    assert inv["categories"]["experiments"]["files"] == 1


def test_policy_blocks_secrets_authority_and_traversal(tmp_path):
    storage = CloudStorage(tmp_path / "cloud", min_free_bytes=0)
    storage.initialize()
    for bad in ("secret.dpapi", "vault.key", "cert.pem", "authority.db", "data.db", "history.db",
                "data.db-journal", "snap/history.sqlite", ".env", ".env.local", ".envrc", "keys/k1.bin", "../x"):
        with pytest.raises(StorageError) as exc:
            storage.put_bytes(b"secret", "backups/releases", bad)
        assert exc.value.code == "STORAGE_POLICY_VIOLATION"

    bad_src = tmp_path / "authority.db"
    bad_src.write_bytes(b"sqlite")
    with pytest.raises(StorageError) as exc:
        storage.migrate_file(bad_src, "backups/releases", "safe.bin", delete_source=True)
    assert exc.value.code == "STORAGE_POLICY_VIOLATION"
    assert bad_src.exists()  # source never deleted on refusal


def test_adverse_unavailable_low_space_and_lock(tmp_path):
    missing = CloudStorage(tmp_path / "disconnected-drive")
    with pytest.raises(StorageError) as exc:
        missing.health()
    assert exc.value.code == "STORAGE_UNAVAILABLE"

    # Low free space check
    storage = CloudStorage(tmp_path / "cloud", min_free_bytes=10**18)
    with pytest.raises(StorageError) as exc:
        storage.initialize()
    assert exc.value.code == "STORAGE_SPACE_LOW"

    # Lock contention
    storage2 = CloudStorage(tmp_path / "cloud2", min_free_bytes=0)
    storage2.initialize()
    lock_file = storage2.layout.metadata / ".storage.lock"
    lock_file.write_text('{"pid": 999999, "ts": 9999999999}', encoding="utf-8")
    with pytest.raises(StorageError) as exc:
        with storage2._lock(timeout=0.1, stale_seconds=999999):
            pass
    assert exc.value.code == "STORAGE_LOCKED"
    lock_file.unlink()


def test_migration_is_immutable_and_preserves_source(tmp_path):
    storage = CloudStorage(tmp_path / "cloud", min_free_bytes=0)
    storage.initialize()
    src = tmp_path / "artifact.whl"
    src.write_bytes(b"wheel-bytes-12345")
    expected = sha256_file(src)

    entry = storage.migrate_file(src, "backups/releases", delete_source=False)
    assert entry["sha256"] == expected
    assert entry["source_deleted"] is False
    assert src.exists()

    assert "source" not in entry
    for flags in (dict(delete_source=True), dict(overwrite=True), {}):
        with pytest.raises(StorageError) as exc:
            storage.migrate_file(src, "backups/releases", **flags)
        assert exc.value.code == ("STORAGE_POLICY_VIOLATION" if flags else "STORAGE_EXISTS")
        assert src.exists()
    assert storage.verify_file("backups/releases", "artifact.whl", expected) is True
    log = json.loads(storage.layout.migration_log.read_text(encoding="utf-8"))
    assert log["migrations"] == [entry]
    storage.layout.migration_log.write_text("{")
    with pytest.raises(StorageError, match="STORAGE_INTEGRITY"):
        storage.migrate_file(src, "experiments", "next")
    assert storage.layout.migration_log.read_text() == "{" and src.exists()


def test_vault_snapshots_are_not_a_storage_category():
    # AGENTS.md forbids Vault contents in any external service, even encrypted.
    assert not any("vault" in category for category in CATEGORIES)
    assert not hasattr(CloudStorage, "backup_vault") and not hasattr(CloudStorage, "restore_vault")


def test_historical_source_recovery_and_tamper(tmp_path):
    storage = CloudStorage(tmp_path / "cloud", min_free_bytes=0)
    storage.initialize()
    assert "backups/source" not in CATEGORIES
    storage.layout.backups_source.mkdir()
    archive = storage.layout.backups_source / "test-backup-1.zip"
    with zipfile.ZipFile(archive, "w") as zf:
        zf.writestr("hello.txt", b"privacyguard\n")
        zf.writestr("test hook", b"hook\n")
    digest = sha256_file(archive)
    archive.with_suffix(".zip.sha256").write_text(digest + "  test-backup-1.zip")
    restored = tmp_path / "restored"
    info = storage.restore_source("test-backup-1", restored)
    assert (restored / "hello.txt").read_text(encoding="utf-8") == "privacyguard\n"
    assert (restored / "test hook").read_text(encoding="utf-8") == "hook\n"
    assert info["sha256"] == digest

    # Corrupt archive -> rejected
    (storage.layout.backups_source / "test-backup-1.zip").write_bytes(b"bad-zip")
    with pytest.raises(StorageError) as exc:
        storage.restore_source("test-backup-1", tmp_path / "restored2")
    assert exc.value.code == "STORAGE_INTEGRITY"


def test_local_cache_manager_eviction_and_ttl(tmp_path):
    cache = LocalCacheManager(tmp_path / "cache", max_bytes=20, max_age_seconds=60)
    a = cache.put("a.bin", b"0123456789")
    b = cache.put("b.bin", b"abcdefghij")
    earlier = time.time() - 10
    os.utime(a, (earlier, earlier))
    os.utime(b, (earlier + 1, earlier + 1))
    assert cache.get("a.bin") == b"0123456789"
    # Putting c.bin exceeds 20 bytes -> oldest gets evicted
    cache.put("c.bin", b"klmnopqrst")
    files = {p.name for p in a.parent.iterdir() if p.is_file()}
    assert files == {"a.bin", "c.bin"}

    # Temp file cleanup
    stale = a.parent / ".tmp-stale"
    stale.write_bytes(b"123")
    os.utime(stale, (0, 0))
    retained = tmp_path / "cache" / "checkpoint.bin"
    retained.write_bytes(b"irreplaceable")
    os.utime(retained, (0, 0))
    assert cache.cleanup(dry_run=True) == {"would_remove_files": 1, "would_free_bytes": 3}
    assert stale.is_file()
    res = cache.cleanup()
    assert res == {"removed_files": 1, "freed_bytes": 3}
    assert not stale.exists()
    assert retained.read_bytes() == b"irreplaceable"


def test_real_data_fetch_uses_cloud_storage_offline(tmp_path):
    import sys
    root = Path(__file__).resolve().parents[1]
    sys.path.insert(0, str(root / "evaluation"))
    import real_data

    payload = b"# text = Test\n1\tAlice\tB-PER\n\n"
    digest = hashlib.sha256(payload).hexdigest()
    item = {"id": "sample-set", "sha256": digest, "url": "http://127.0.0.1:1/unreachable", "licence": "MIT"}
    storage = CloudStorage(tmp_path / "cloud", min_free_bytes=0)
    storage.initialize()
    storage.put_bytes(payload, "datasets/raw", f"sample-set-{digest[:12]}", expected_sha256=digest)

    # Reads directly from cloud storage without network or local cache
    fetched = real_data.fetch(item, cache=None, storage=storage)
    assert fetched == payload


def test_immutable_research_release_and_dataset_index(tmp_path):
    storage = CloudStorage(tmp_path / "drive")
    storage.initialize()
    storage.put_bytes(b"v1", "datasets/raw", "set")
    with pytest.raises(StorageError, match="STORAGE_POLICY_VIOLATION"):
        storage.put_bytes(b"v2", "datasets/raw", "set", overwrite=True)
    storage.record_dataset("id", "set", sha256="a" * 64, size=2)
    storage.record_dataset("id", "set", sha256="a" * 64, size=2)
    with pytest.raises(StorageError, match="STORAGE_INTEGRITY"):
        storage.record_dataset("id", "set", sha256="b" * 64, size=2)
    storage.layout.datasets_registry.write_text("{")
    with pytest.raises(StorageError, match="STORAGE_INTEGRITY"):
        storage.record_dataset("id", "set", sha256="b" * 64, size=2)
    assert storage.layout.datasets_registry.read_text() == "{"
