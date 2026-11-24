"""Functional, security, integrity, and adverse tests for persistent cloud storage."""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import time
from pathlib import Path
from uuid import UUID

import pytest

from privacyguard import ingestion
from privacyguard._write_document import write_document as worker_write
from privacyguard.document_ir import DocumentFormat, IngestionError
from privacyguard.protection import Workspace
from privacyguard.storage import (
    CATEGORIES,
    CloudStorage,
    LocalCacheManager,
    StorageError,
    resolve_storage_root,
    save_storage_config,
    sha256_file,
)
from privacyguard.vault import VaultAuthority


def _inprocess_parse(_sandbox, header: bytes, blob: bytes) -> bytes:
    from privacyguard._parser_worker import extract

    request = json.loads(header)
    try:
        if request[0] == "write":
            _, raw_format, _, options, edits_length = request
            document = worker_write(blob[edits_length:], DocumentFormat(raw_format), options,
                                    json.loads(blob[:edits_length]))
            return json.dumps(["ok", len(document)]).encode() + b"\n" + document
        raw_format, _, options = request
        return json.dumps(["ok", extract(blob, DocumentFormat(raw_format), options)], ensure_ascii=False).encode()
    except IngestionError as error:
        return json.dumps(["error", error.code]).encode()


class _MemoryKeyStore:
    def __init__(self) -> None:
        self.values: dict[tuple[UUID, int], bytes] = {}

    def create(self, vault_id: UUID, version: int) -> bytes:
        return self.values.setdefault((vault_id, version), os.urandom(32))

    def load(self, vault_id: UUID, version: int) -> bytes:
        try:
            return self.values[(vault_id, version)]
        except KeyError:
            raise OSError("KEY_UNAVAILABLE") from None


def _xor_sealer() -> tuple:
    key = b"\x5a" * 32

    def xor(data: bytes) -> bytes:
        return bytes(b ^ key[i % len(key)] for i, b in enumerate(data))

    return xor, xor


def test_config_resolution_precedence_and_standalone_mode(tmp_path, monkeypatch):
    repo = tmp_path / "repo"
    (repo / "src" / "privacyguard").mkdir(parents=True)
    (repo / "pyproject.toml").write_text("[project]\nname='privacyguard-ai'\n", encoding="utf-8")
    local_app = tmp_path / "localapp"
    monkeypatch.delenv("PRIVACYGUARD_STORAGE_ROOT", raising=False)
    monkeypatch.setenv("LOCALAPPDATA", str(local_app))

    # Standalone ordinary user: no config -> None
    assert resolve_storage_root(repo_root=repo) is None

    # LOCALAPPDATA config
    app_target = tmp_path / "app-cloud"
    save_storage_config(app_target, local_app / "PrivacyGuard" / "storage.json")
    assert resolve_storage_root(repo_root=repo) == app_target

    # Repo-local config overrides LOCALAPPDATA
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
    for bad in ("secret.dpapi", "vault.key", "cert.pem", "authority.db", ".env", ".env.local", "keys/k1.bin", "../x"):
        with pytest.raises(StorageError) as exc:
            storage.put_bytes(b"secret", "backups/vaults", bad)
        assert exc.value.code == "STORAGE_POLICY_VIOLATION"

    bad_src = tmp_path / "authority.db"
    bad_src.write_bytes(b"sqlite")
    with pytest.raises(StorageError) as exc:
        storage.migrate_file(bad_src, "backups/vaults", "safe.bin", delete_source=True)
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


def test_migrate_file_verifies_and_deletes_only_when_requested(tmp_path):
    storage = CloudStorage(tmp_path / "cloud", min_free_bytes=0)
    storage.initialize()
    src = tmp_path / "artifact.whl"
    src.write_bytes(b"wheel-bytes-12345")
    expected = sha256_file(src)

    entry = storage.migrate_file(src, "backups/releases", delete_source=False)
    assert entry["sha256"] == expected
    assert entry["source_deleted"] is False
    assert src.exists()

    entry2 = storage.migrate_file(src, "backups/releases", delete_source=True, overwrite=True)
    assert entry2["source_deleted"] is True
    assert not src.exists()
    assert storage.verify_file("backups/releases", "artifact.whl", expected) is True
    log = json.loads(storage.layout.migration_log.read_text(encoding="utf-8"))
    assert len(log["migrations"]) == 2


def test_vault_snapshot_backup_restore_honors_tombstones_and_rotation(tmp_path, monkeypatch):
    monkeypatch.setattr(ingestion, "parse_isolated", _inprocess_parse)
    storage = CloudStorage(tmp_path / "cloud", min_free_bytes=0)
    storage.initialize()
    home = tmp_path / "home"
    keys = _MemoryKeyStore()
    sealer = _xor_sealer()
    ws = Workspace(home, object(), key_store=keys, sealer=sealer)

    s1 = ws.analyze_text("Контакт: survivor@example.kz")
    out1 = ws.protect(s1.session_id, reversible=True)
    s2 = ws.analyze_text("Контакт: forgotten@example.kz")
    out2 = ws.protect(s2.session_id, reversible=True)
    assert out1.record_id and out2.record_id

    # Create cloud snapshot BEFORE forgetting out2
    snap = storage.backup_vault(home, key_store=keys, snapshot_id="snap-1")
    snap_dir = storage.layout.backups_vaults / "snap-1"
    assert snap["includes_keys"] is False
    assert snap["includes_authority"] is False
    assert not (snap_dir / "authority.db").exists()
    assert not (snap_dir / "keys").exists()
    # Encrypted ciphertext must never contain plaintext user values
    raw_data = (snap_dir / "data.db").read_bytes()
    assert b"survivor@example.kz" not in raw_data
    assert b"forgotten@example.kz" not in raw_data

    # Now forget out2 locally (tombstone in live authority.db + remove from history.db)
    ws.forget(out2.record_id)
    assert len(ws.history()) == 1

    # Simulate loss of local data.db and history.db (live authority.db and keys remain local)
    (home / "vault" / "data.db").unlink()
    (home / "history.db").unlink()

    # Restore from older cloud snapshot
    result = storage.restore_vault("snap-1", home, key_store=keys, sealer=sealer)
    assert result["history_restored"] == 1
    assert result["history_filtered_out"] == 1
    assert result["purged_vault_records"] >= 2

    # Re-open workspace: survivor restores byte-exact, forgotten record stays dead!
    ws2 = Workspace(home, object(), key_store=keys, sealer=sealer)
    assert [row["id"] for row in ws2.history()] == [out1.record_id]
    restored_text, count = ws2.restore_text(out1.content.decode("utf-8"), out1.record_id)
    assert count == 1
    assert "survivor@example.kz" in restored_text
    with pytest.raises(Exception):
        ws2.restore_text(out2.content.decode("utf-8"), out2.record_id)

    # Key rotation invalidates older snapshot
    authority = VaultAuthority(home / "vault" / "authority.db", home / "vault" / "data.db", keys)
    assert authority.rotate_keys() == 2
    with pytest.raises(StorageError) as exc:
        storage.restore_vault("snap-1", home, key_store=keys, sealer=sealer)
    assert exc.value.code == "STORAGE_INTEGRITY"

    # Tampering with snapshot data.db is detected before touching local files
    (snap_dir / "data.db").write_bytes(b"tampered")
    with pytest.raises(StorageError) as exc:
        storage.restore_vault("snap-1", home, key_store=keys, sealer=sealer)
    assert exc.value.code == "STORAGE_INTEGRITY"


def test_source_backup_and_restore_roundtrip_and_tamper(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
    subprocess.run(["git", "config", "user.email", "test@example.com"], cwd=repo, check=True)
    subprocess.run(["git", "config", "user.name", "Test"], cwd=repo, check=True)
    (repo / "hello.txt").write_text("privacyguard\n", encoding="utf-8")
    subprocess.run(["git", "add", "hello.txt"], cwd=repo, check=True)
    subprocess.run(["git", "commit", "-q", "-m", "init"], cwd=repo, check=True)

    storage = CloudStorage(tmp_path / "cloud", min_free_bytes=0)
    meta = storage.backup_source(repo, "test-backup-1")
    assert meta["tree"] == meta["verified_tree"]

    restored = tmp_path / "restored"
    info = storage.restore_source("test-backup-1", restored)
    assert (restored / "hello.txt").read_text(encoding="utf-8") == "privacyguard\n"
    assert info["sha256"] == meta["sha256"]

    # Corrupt archive -> rejected
    (storage.layout.backups_source / "test-backup-1.zip").write_bytes(b"bad-zip")
    with pytest.raises(StorageError) as exc:
        storage.restore_source("test-backup-1", tmp_path / "restored2")
    assert exc.value.code == "STORAGE_INTEGRITY"


def test_local_cache_manager_eviction_and_ttl(tmp_path):
    cache = LocalCacheManager(tmp_path / "cache", max_bytes=20, max_age_seconds=60)
    cache.put("a.bin", b"0123456789")
    time.sleep(0.02)
    cache.put("b.bin", b"abcdefghij")
    assert cache.get("a.bin") == b"0123456789"
    # Putting c.bin exceeds 20 bytes -> oldest gets evicted
    time.sleep(0.02)
    cache.put("c.bin", b"klmnopqrst")
    files = [p.name for p in (tmp_path / "cache").iterdir() if p.is_file()]
    assert len(files) <= 2

    # Temp file cleanup
    (tmp_path / "cache" / ".tmp-stale").write_bytes(b"123")
    res = cache.cleanup()
    assert res["removed_files"] >= 1
    assert not (tmp_path / "cache" / ".tmp-stale").exists()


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
