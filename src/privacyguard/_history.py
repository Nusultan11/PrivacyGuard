"""Sealed record storage and label marker lookup."""

import json
import sqlite3
import threading
from collections.abc import Callable
from contextlib import contextmanager
from pathlib import Path

from .errors import ProtectionError


class _History:
    """Restore records. Names and label maps are encrypted for the Windows account."""

    def __init__(self, path: Path, seal: Callable[[bytes], bytes], unseal: Callable[[bytes], bytes]) -> None:
        self._path, self._seal, self._unseal = path, seal, unseal
        self._lock = threading.Lock()
        with self._connect() as db:
            db.execute("CREATE TABLE IF NOT EXISTS records (id TEXT PRIMARY KEY, created INTEGER NOT NULL,"
                       " expires INTEGER NOT NULL, output_sha TEXT NOT NULL, payload BLOB NOT NULL)")
            db.execute("CREATE INDEX IF NOT EXISTS records_by_output ON records(output_sha, created)")
            # 1.15 lifecycle: a revoked or expired record stays listed with its state until deleted.
            columns = {row[1] for row in db.execute("PRAGMA table_info(records)")}
            if "state" not in columns:
                db.execute("ALTER TABLE records ADD COLUMN state TEXT NOT NULL DEFAULT 'active'")
            # 1.21: markers of copies protected without return. A marker is random and names no value;
            # it lets restoration say that such a copy cannot be restored (BUG-008).
            db.execute("CREATE TABLE IF NOT EXISTS masked (marker TEXT PRIMARY KEY, created INTEGER NOT NULL)")
            # 1.22: a record's marker beside its sealed payload, so finding a record by its labels or choosing
            # a fresh marker no longer unseals every record (about 1 ms each with DPAPI; QA-1.22).
            if "marker" not in columns:
                db.execute("ALTER TABLE records ADD COLUMN marker TEXT")
            db.execute("CREATE INDEX IF NOT EXISTS records_by_marker ON records(marker)")
            # 1.33: the Vault scope of a protection in progress, written before the scope is enrolled and
            # removed by the transaction that publishes the result. A row left behind names a scope that an
            # interrupted process never published, so its values can be removed (D-61).
            db.execute("CREATE TABLE IF NOT EXISTS pending (id TEXT PRIMARY KEY, created INTEGER NOT NULL,"
                       " payload BLOB NOT NULL)")
            for record_id, payload in db.execute("SELECT id, payload FROM records WHERE marker IS NULL").fetchall():
                try:
                    marker = json.loads(self._unseal(payload)).get("marker") or ""
                except (OSError, ValueError, AttributeError):
                    marker = ""
                db.execute("UPDATE records SET marker=? WHERE id=?", (marker, record_id))

    @contextmanager
    def _connect(self):
        # sqlite3's own context manager commits but never closes; Windows keeps open files locked.
        with self._lock:
            try:
                db = sqlite3.connect(self._path, timeout=5, isolation_level="IMMEDIATE")
                try:
                    db.execute("PRAGMA secure_delete=ON")
                    db.execute("PRAGMA synchronous=EXTRA")
                    db.execute("PRAGMA journal_mode=DELETE")
                    db.execute("PRAGMA temp_store=MEMORY")
                    with db:
                        yield db
                finally:
                    db.close()
            except sqlite3.Error:
                raise ProtectionError("VAULT_UNAVAILABLE") from None

    def _sealed(self, payload: object) -> bytes:
        try:
            return self._seal(json.dumps(payload, ensure_ascii=False).encode("utf-8"))
        except OSError:
            raise ProtectionError("VAULT_UNAVAILABLE") from None

    def begin(self, record_id: str, created: int, scope: list) -> None:
        """Remember the Vault scope of a protection that has not been published yet."""
        sealed = self._sealed(scope)
        with self._connect() as db:
            db.execute("INSERT INTO pending (id, created, payload) VALUES (?, ?, ?)", (record_id, created, sealed))

    def unfinished(self, before: int, running: frozenset[str]) -> list[tuple[str, list | None]]:
        """Claim the protections begun before `before`, except this process's `running` ones: the result of a
        claimed protection can no longer be published."""
        with self._connect() as db:
            rows = [row for row in db.execute("SELECT id, payload FROM pending WHERE created < ?", (before,))
                    if row[0] not in running]
            db.executemany("UPDATE pending SET created=0 WHERE id=?", [(row[0],) for row in rows])
        result = []
        for record_id, payload in rows:
            try:
                result.append((record_id, json.loads(self._unseal(payload))))
            except (OSError, ValueError):
                result.append((record_id, None))
        return result

    def finish(self, record_id: str) -> None:
        with self._connect() as db:
            db.execute("DELETE FROM pending WHERE id=?", (record_id,))

    def add(self, record_id: str, created: int, expires: int, output_sha: str, payload: dict) -> None:
        """Publish a record. This commit is the point from which the protected copy can be restored."""
        sealed = self._sealed(payload)
        with self._connect() as db:
            if db.execute("DELETE FROM pending WHERE id=? AND created<>0", (record_id,)).rowcount != 1:
                raise ProtectionError("VAULT_UNAVAILABLE")  # Its scope was already claimed for removal.
            db.execute("INSERT INTO records (id, created, expires, output_sha, payload, marker) VALUES (?, ?, ?, ?, ?, ?)",
                       (record_id, created, expires, output_sha, sealed, payload.get("marker") or ""))

    def get(self, record_id: str) -> dict | None:
        with self._connect() as db:
            row = db.execute("SELECT payload FROM records WHERE id=?", (record_id,)).fetchone()
        if row is None:
            return None
        try:
            return json.loads(self._unseal(row[0]))
        except (OSError, ValueError):
            raise ProtectionError("VAULT_UNAVAILABLE") from None

    def by_output(self, digest: str) -> str | None:
        with self._connect() as db:
            row = db.execute("SELECT id FROM records WHERE output_sha=? ORDER BY created DESC, rowid DESC LIMIT 1",
                             (digest,)).fetchone()
        return None if row is None else row[0]

    def state(self, record_id: str) -> str | None:
        with self._connect() as db:
            row = db.execute("SELECT state FROM records WHERE id=?", (record_id,)).fetchone()
        return None if row is None else row[0]

    def set_state(self, record_id: str, state: str, expires: int | None = None) -> bool:
        """End an active record. False when it had already ended: the first reason stays."""
        with self._connect() as db:
            return db.execute("UPDATE records SET state=?, expires=COALESCE(?, expires) WHERE id=? AND state='active'",
                              (state, expires, record_id)).rowcount == 1

    def due(self, now: int, limit_days: int) -> list[tuple[str, int, int]]:
        """Active records past their term or past the organization's retention limit."""
        with self._connect() as db:
            return db.execute("SELECT id, created, expires FROM records WHERE state='active' AND"
                              " (expires <= ? OR created + ? <= ?)", (now, limit_days * 86_400, now)).fetchall()

    def list(self) -> list[tuple[str, int, int, dict, str]]:
        with self._connect() as db:
            rows = db.execute("SELECT id, created, expires, payload, state FROM records"
                              " ORDER BY created DESC").fetchall()
        result = []
        for record_id, created, expires, payload, state in rows:
            try:
                result.append((record_id, created, expires, json.loads(self._unseal(payload)), state))
            except (OSError, ValueError):
                result.append((record_id, created, expires, {"name": "", "unavailable": True}, state))
        return result

    def remove(self, record_id: str) -> None:
        with self._connect() as db:
            db.execute("DELETE FROM records WHERE id=?", (record_id,))

    def contains_marker(self, marker: str) -> bool:
        """Use both marker indexes without materializing every historical label."""
        with self._connect() as db:
            return db.execute("SELECT 1 FROM masked WHERE marker=? UNION ALL "
                              "SELECT 1 FROM records WHERE marker=? LIMIT 1", (marker, marker)).fetchone() is not None

    def markers(self) -> set[str]:
        """Label markers of every listed record (any state) and of copies protected without return,
        so a new marker is never reused."""
        with self._connect() as db:
            return {row[0] for row in db.execute("SELECT marker FROM masked UNION SELECT marker FROM records"
                                                 " WHERE marker <> ''")}

    def add_masked(self, marker: str, created: int) -> None:
        with self._connect() as db:
            db.execute("INSERT OR IGNORE INTO masked (marker, created) VALUES (?, ?)", (marker, created))

    def masked(self, markers: set[str]) -> bool:
        """Whether every one of these markers belongs to a copy protected without return."""
        return bool(markers) and set(self._select("SELECT marker FROM masked", markers)) == markers

    def purge_masked(self, before: int) -> None:
        with self._connect() as db:
            db.execute("DELETE FROM masked WHERE created < ?", (before,))

    def by_marker(self, markers: set[str]) -> tuple[str, ...]:
        """Listed records, in any state, whose labels carry one of these markers."""
        return self._select("SELECT id FROM records", markers)

    def _select(self, query: str, markers: set[str]) -> tuple[str, ...]:
        """`query` rows whose marker is one of `markers`, in chunks within SQLite's parameter limit."""
        values, found = sorted(markers), []
        with self._connect() as db:
            for start in range(0, len(values), 500):
                chunk = values[start:start + 500]
                found += [row[0] for row in db.execute(f"{query} WHERE marker IN ({','.join('?' * len(chunk))})", chunk)]
        return tuple(found)
