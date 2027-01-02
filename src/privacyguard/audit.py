"""Local operational audit log (D-37).

One SQLite database in the user's data folder records what PrivacyGuard did, never what a
document contained: time, operation, outcome, error code, program, detection and organization
policy versions, format, protection mode, coverage, output verification and per-category counts.
File names, values, labels, restoration keys, account names and machine names are never stored.

Rows form a SHA-256 chain, so an edited or deleted row is detected (`verify`). Retention removes the
oldest rows and keeps the hash of the last removed one as the new anchor. The log is an
accountability record of this computer; it is not recognition-quality evidence (QUALITY.md).
"""

import csv
import hashlib
import io
import json
import sqlite3
import threading
import time
from collections.abc import Callable
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

__all__ = ["AuditLog", "EVENTS", "OUTCOMES"]

EVENTS = ("analyze", "protect", "restore", "delete", "revoke", "expire", "batch", "policy", "selfcheck")
OUTCOMES = ("ok", "failed", "denied", "cancelled")
FORMATS = ("pdf", "docx", "xlsx", "pptx", "csv", "txt", "")
MODES = ("reversible", "final", "text", "")
_COLUMNS = ("id", "ts", "event", "outcome", "code", "app", "detection", "policy_id", "policy_version",
            "policy_digest", "profile", "format", "mode", "coverage", "verified", "findings", "kept", "counts")
MAX_PAGE = 500
MAX_EXPORT = 100_000


class AuditError(RuntimeError):
    def __init__(self, code: str = "AUDIT_UNAVAILABLE") -> None:
        self.code = code
        super().__init__(code)


@dataclass(frozen=True, slots=True)
class Query:
    start: int | None = None
    end: int | None = None
    event: str | None = None
    outcome: str | None = None


def _code(value: str) -> str:
    return value if value.replace("_", "").isalnum() and value.isupper() and len(value) <= 48 else "INTERNAL"


def _row_hash(previous: str, values: tuple) -> str:
    data = json.dumps([previous, *values], ensure_ascii=True, separators=(",", ":"))
    return hashlib.sha256(data.encode("ascii")).hexdigest()


class AuditLog:
    def __init__(self, path: Path, *, clock: Callable[[], float] = time.time) -> None:
        self._path = Path(path)
        self._clock = clock
        self._lock = threading.Lock()
        self._prepared = False
        try:
            with self._lock, self._connect():
                pass
        except AuditError:
            pass  # Every later use tries again: an unusable log refuses restoration, not the application (SR-20).

    def _prepare(self, db: sqlite3.Connection) -> None:
        """Create the tables in the caller's transaction (once per program run)."""
        if not self._prepared:
            db.execute("CREATE TABLE IF NOT EXISTS entries (id INTEGER PRIMARY KEY AUTOINCREMENT, ts INTEGER NOT NULL,"
                       " event TEXT NOT NULL, outcome TEXT NOT NULL, code TEXT NOT NULL, app TEXT NOT NULL,"
                       " detection TEXT NOT NULL, policy_id TEXT NOT NULL, policy_version INTEGER NOT NULL,"
                       " policy_digest TEXT NOT NULL, profile TEXT NOT NULL, format TEXT NOT NULL,"
                       " mode TEXT NOT NULL, coverage TEXT NOT NULL, verified INTEGER, findings INTEGER NOT NULL,"
                       " kept INTEGER NOT NULL, counts TEXT NOT NULL, hash TEXT NOT NULL)")
            db.execute("CREATE INDEX IF NOT EXISTS entries_by_time ON entries(ts)")
            db.execute("CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
            db.execute("INSERT OR IGNORE INTO meta VALUES ('anchor', ?)", ("0" * 64,))

    @contextmanager
    def _connect(self):
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            db = sqlite3.connect(self._path, timeout=5, isolation_level="IMMEDIATE")
            try:
                db.execute("PRAGMA journal_mode=DELETE")
                db.execute("PRAGMA synchronous=FULL")
                db.execute("PRAGMA secure_delete=ON")
                with db:
                    self._prepare(db)
                    yield db
                self._prepared = True
            finally:
                db.close()
        except (sqlite3.Error, OSError):
            raise AuditError() from None

    def record(self, event: str, outcome: str = "ok", *, code: str = "", app: str = "", detection: str = "",
               policy=None, profile: str = "", format: str = "", mode: str = "", coverage: str = "",
               verified: bool | None = None, counts: dict[str, int] | None = None, kept: int = 0) -> None:
        """Append one entry. Everything is validated against closed vocabularies or counted."""
        counts = {str(key): int(value) for key, value in (counts or {}).items()
                  if key.replace("_", "").isalnum() and key.isupper() and 0 <= int(value) < 10**9}
        if event not in EVENTS or outcome not in OUTCOMES or format not in FORMATS or mode not in MODES or (
                coverage not in ("complete", "partial", "")):
            raise AuditError("AUDIT_INVALID")
        values = (
            int(self._clock()), event, outcome, _code(code) if code else "", app[:32], detection[:32],
            getattr(policy, "policy_id", "")[:64], int(getattr(policy, "version", 0)),
            getattr(policy, "digest", "")[:16], profile[:32], format, mode, coverage,
            None if verified is None else int(bool(verified)), sum(counts.values()), max(0, int(kept)),
            json.dumps(counts, sort_keys=True, separators=(",", ":")),
        )
        with self._lock, self._connect() as db:
            last = db.execute("SELECT hash FROM entries ORDER BY id DESC LIMIT 1").fetchone()
            previous = last[0] if last else db.execute("SELECT value FROM meta WHERE key='anchor'").fetchone()[0]
            db.execute("INSERT INTO entries (ts, event, outcome, code, app, detection, policy_id, policy_version,"
                       " policy_digest, profile, format, mode, coverage, verified, findings, kept, counts, hash)"
                       " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", (*values, _row_hash(previous, values)))

    def purge(self, days: int) -> int:
        """Remove entries older than `days`; the hash of the newest removed one becomes the anchor."""
        limit = int(self._clock()) - int(days) * 86_400
        with self._lock, self._connect() as db:
            last = db.execute("SELECT id, hash FROM entries WHERE ts < ? ORDER BY id DESC LIMIT 1",
                              (limit,)).fetchone()
            if last is None:
                return 0
            removed = db.execute("DELETE FROM entries WHERE id <= ?", (last[0],)).rowcount
            db.execute("UPDATE meta SET value=? WHERE key='anchor'", (last[1],))
            return removed

    def verify(self) -> dict:
        """Recompute the chain. Returns {'ok', 'entries', 'broken_at'}."""
        with self._lock, self._connect() as db:
            previous = db.execute("SELECT value FROM meta WHERE key='anchor'").fetchone()[0]
            count = 0
            for row in db.execute(f"SELECT {', '.join(_COLUMNS[1:])}, hash, id FROM entries ORDER BY id"):
                *values, stored, identifier = row
                if _row_hash(previous, tuple(values)) != stored:
                    return {"ok": False, "entries": count, "broken_at": identifier}
                previous = stored
                count += 1
        return {"ok": True, "entries": count, "broken_at": None}

    @staticmethod
    def _where(query: Query) -> tuple[str, list]:
        clauses, arguments = [], []
        if query.start is not None:
            clauses.append("ts >= ?")
            arguments.append(int(query.start))
        if query.end is not None:
            clauses.append("ts < ?")
            arguments.append(int(query.end))
        if query.event is not None:
            if query.event not in EVENTS:
                raise AuditError("AUDIT_INVALID")
            clauses.append("event = ?")
            arguments.append(query.event)
        if query.outcome is not None:
            if query.outcome not in OUTCOMES:
                raise AuditError("AUDIT_INVALID")
            clauses.append("outcome = ?")
            arguments.append(query.outcome)
        return (" WHERE " + " AND ".join(clauses)) if clauses else "", arguments

    def entries(self, query: Query = Query(), *, offset: int = 0, limit: int = 100) -> dict:
        if not 0 <= offset <= 10**9 or not 0 < limit <= MAX_PAGE:
            raise AuditError("AUDIT_INVALID")
        where, arguments = self._where(query)
        with self._lock, self._connect() as db:
            total = db.execute(f"SELECT COUNT(*) FROM entries{where}", arguments).fetchone()[0]
            rows = db.execute(f"SELECT {', '.join(_COLUMNS)} FROM entries{where} ORDER BY id DESC LIMIT ? OFFSET ?",
                              (*arguments, limit, offset)).fetchall()
        return {"total": total, "entries": [self._view(row) for row in rows]}

    @staticmethod
    def _view(row) -> dict:
        entry = dict(zip(_COLUMNS, row))
        entry["counts"] = json.loads(entry["counts"])
        entry["verified"] = None if entry["verified"] is None else bool(entry["verified"])
        return entry

    def report(self, query: Query = Query()) -> dict:
        """Aggregates that answer operational questions: volume, outcomes, categories, failures."""
        where, arguments = self._where(query)
        with self._lock, self._connect() as db:
            rows = db.execute(f"SELECT event, outcome, code, mode, coverage, verified, counts, policy_id,"
                              f" policy_version FROM entries{where}", arguments).fetchall()
        report = {"operations": {}, "categories": {}, "failures": {}, "modes": {}, "partial": 0,
                  "verified": 0, "policies": {}, "total": len(rows)}
        for event, outcome, code, mode, coverage, verified, counts, policy_id, version in rows:
            report["operations"].setdefault(event, {}).setdefault(outcome, 0)
            report["operations"][event][outcome] += 1
            if outcome in ("failed", "denied") and code:
                report["failures"][code] = report["failures"].get(code, 0) + 1
            if event == "protect" and outcome == "ok":
                report["modes"][mode] = report["modes"].get(mode, 0) + 1
                report["verified"] += int(bool(verified))
                report["partial"] += int(coverage == "partial")
                for category, value in json.loads(counts).items():
                    report["categories"][category] = report["categories"].get(category, 0) + value
                if policy_id:
                    key = f"{policy_id} v{version}"
                    report["policies"][key] = report["policies"].get(key, 0) + 1
        return report

    def export_csv(self, query: Query = Query()) -> tuple[bytes, int]:
        """The latest entries, oldest first, and how many earlier ones the limit left out."""
        where, arguments = self._where(query)
        with self._lock, self._connect() as db:
            total = db.execute(f"SELECT COUNT(*) FROM entries{where}", arguments).fetchone()[0]
            rows = db.execute(f"SELECT {', '.join(_COLUMNS)}, hash FROM entries{where} ORDER BY id DESC LIMIT ?",
                              (*arguments, MAX_EXPORT)).fetchall()
        rows.reverse()
        stream = io.StringIO()
        writer = csv.writer(stream, lineterminator="\r\n")
        writer.writerow([*_COLUMNS, "hash"])
        for row in rows:
            values = list(row)
            values[1] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(values[1]))
            # Values are closed vocabularies, versions and counts; quote any leading formula sign anyway.
            writer.writerow(["'" + str(value) if str(value)[:1] in "=+-@" else value for value in values])
        return ("﻿" + stream.getvalue()).encode("utf-8"), total - len(rows)
