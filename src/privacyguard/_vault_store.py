"""Private persistence and cryptographic framing for the local Vault."""

import hmac
import json
import os
import sqlite3
from collections.abc import Iterator
from contextlib import closing, contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from uuid import UUID, uuid4

from cryptography.exceptions import InvalidTag, UnsupportedAlgorithm
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from .vault_keys import KeyStore


class VaultError(RuntimeError):
    """Stable code without keys, identifiers, values, paths or SQL diagnostics."""

    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(code)


_SCHEMA = (
    "CREATE TABLE main.header (slot INTEGER PRIMARY KEY CHECK(slot=1), id BLOB NOT NULL, state BLOB NOT NULL) STRICT",
    "CREATE TABLE main.documents (tag BLOB PRIMARY KEY, state BLOB NOT NULL) STRICT, WITHOUT ROWID",
    """CREATE TABLE main.scopes (
        tag BLOB PRIMARY KEY, doc BLOB NOT NULL REFERENCES documents(tag), state BLOB NOT NULL
    ) STRICT, WITHOUT ROWID""",
    "CREATE TABLE data.header (slot INTEGER PRIMARY KEY CHECK(slot=1), marker BLOB NOT NULL) STRICT",
    """CREATE TABLE data.records (
        scope BLOB NOT NULL, space BLOB NOT NULL, kind INTEGER NOT NULL CHECK(kind IN (1,2,3,4)),
        id BLOB NOT NULL CHECK(length(id)=16), lookup BLOB NOT NULL, payload BLOB NOT NULL,
        PRIMARY KEY(scope, space, kind, id), UNIQUE(scope, space, kind, lookup)
    ) STRICT, WITHOUT ROWID""",
)


def _pack(value: object) -> bytes:
    return json.dumps(value, separators=(",", ":"), ensure_ascii=False, allow_nan=False).encode("utf-8")


def _unpack(value: bytes) -> object:
    return json.loads(value.decode("utf-8"))


def _mac(key: bytes, *parts: bytes) -> bytes:
    mac = hmac.new(key, digestmod="sha256")
    for part in parts:
        mac.update(len(part).to_bytes(8, "big"))
        mac.update(part)
    return mac.digest()


def _aad(domain: str, *parts: bytes) -> bytes:
    return _pack(["privacyguard.vault.v1", domain, *(part.hex() for part in parts)])


def _seal(key: bytes, aad: bytes, value: bytes) -> bytes:
    # Fresh 256-bit salt gives each encryption its own derived AES key, including on retries.
    salt = os.urandom(32)
    return salt + AESGCM(_mac(key, b"aes-gcm", salt)).encrypt(salt[:12], value, aad)


def _open(key: bytes, aad: bytes, envelope: bytes) -> bytes:
    salt = envelope[:32]
    if len(envelope) < 48:
        raise InvalidTag
    return AESGCM(_mac(key, b"aes-gcm", salt)).decrypt(salt[:12], envelope[32:], aad)


def _key(store: KeyStore, vault_id: UUID, version: int, *, create: bool = False) -> bytes:
    try:
        key = store.create(vault_id, version) if create else store.load(vault_id, version)
        if type(key) is bytes and len(key) == 32:
            return key
    except Exception:
        pass
    raise VaultError("KEY_UNAVAILABLE")


@dataclass(slots=True, repr=False)
class _AuthorityTransaction:
    db: sqlite3.Connection
    vault_id: UUID
    version: int
    authority: bytes = field(repr=False)
    index: bytes = field(repr=False)
    def auth_aad(self, domain: str, *parts: bytes) -> bytes:
        return _aad(domain, self.vault_id.bytes, *parts)


@dataclass(slots=True, repr=False)
class _Transaction(_AuthorityTransaction):
    encryption: bytes = field(repr=False)

    def data_aad(self, domain: str, *parts: bytes, version: int | None = None) -> bytes:
        active = self.version if version is None else version
        return self.auth_aad(domain, active.to_bytes(8, "big"), *parts)


@contextmanager
def _stable_errors() -> Iterator[None]:
    try:
        yield
        return
    except (InvalidTag, UnicodeError, ValueError, TypeError, OverflowError, KeyError, RecursionError,
            UnsupportedAlgorithm):
        code = "VAULT_INTEGRITY"
    except sqlite3.Error as error:
        code = ("VAULT_INTEGRITY" if getattr(error, "sqlite_errorcode", 0) & 255 in
                (sqlite3.SQLITE_CORRUPT, sqlite3.SQLITE_NOTADB) else "VAULT_UNAVAILABLE")
    except OSError:
        code = "VAULT_UNAVAILABLE"
    # A generator context manager still has the caller's active exception.
    # Suppress it and drop the object itself from the public exception.
    error = VaultError(code)
    try:
        raise error from None
    except VaultError:
        error.__context__ = None
        raise


class _Store:
    def __init__(self, authority: Path, data: Path, keys: KeyStore) -> None:
        with _stable_errors():
            self.authority = Path(authority).resolve()
            self.data = Path(data).resolve()
            if self.authority == self.data or self.authority.parent.stat().st_dev != self.data.parent.stat().st_dev:
                raise VaultError("VAULT_UNAVAILABLE")
        self.keys = keys

    @contextmanager
    def connect(self, *, with_data: bool = True) -> Iterator[sqlite3.Connection]:
        with closing(sqlite3.connect(self.authority.as_uri() + "?mode=rw", uri=True,
                                     timeout=5, isolation_level=None)) as db:
            db.execute("PRAGMA trusted_schema=OFF")
            db.execute("PRAGMA foreign_keys=ON")
            db.execute("PRAGMA temp_store=MEMORY")
            if with_data:
                db.execute("ATTACH DATABASE ? AS data", (self.data.as_uri() + "?mode=rw",))
                if os.path.samefile(self.authority, self.data):
                    raise VaultError("VAULT_UNAVAILABLE")
            for schema in ("main", "data") if with_data else ("main",):
                # Atomic multi-file commit requires persistent rollback journals, not WAL.
                if db.execute(f"PRAGMA {schema}.journal_mode").fetchone() != ("delete",):
                    raise VaultError("VAULT_UNAVAILABLE")
                db.execute(f"PRAGMA {schema}.synchronous=EXTRA")
                db.execute(f"PRAGMA {schema}.secure_delete=ON")
            db.execute("BEGIN IMMEDIATE")
            yield db
            db.execute("COMMIT")

    def initialize(self) -> None:
        with _stable_errors():
            created: list[Path] = []
            try:
                for path in (self.authority, self.data):
                    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
                    created.append(path)
                    os.close(fd)
                with self.connect() as db:
                    for statement in _SCHEMA:
                        db.execute(statement)
                    db.execute("PRAGMA data.user_version=1")
                    ident = uuid4()
                    root = _key(self.keys, ident, 0, create=True)
                    tx = self._transaction(db, ident, 1, root, create=True)
                    db.execute("INSERT INTO main.header VALUES (1, ?, ?)", (
                        ident.bytes, _seal(tx.authority, tx.auth_aad("header"), _pack(tx.version)),
                    ))
                    db.execute("INSERT INTO data.header VALUES (1, ?)", (self.marker(tx, tx.encryption, tx.version),))
            except Exception:
                # SQLite rolls back uncommitted bootstrap. Leave nonempty files for operator inspection.
                for path in created:
                    if path.stat().st_size == 0:
                        path.unlink()
                raise

    def discard_unused(self) -> None:
        """Remove databases that hold nothing, left by a process killed inside `initialize`.

        Opening a database first lets SQLite roll back what that process had begun to write. Files with
        any content stay for operator inspection."""
        with _stable_errors():
            files = [path for path in (self.authority, self.data) if path.exists()]
            for path in files:
                with closing(sqlite3.connect(path.as_uri() + "?mode=rw", uri=True, timeout=5)) as db:
                    db.execute("SELECT COUNT(*) FROM sqlite_schema").fetchone()
            if not any(path.stat().st_size for path in files):
                for path in files:
                    path.unlink()

    def _transaction(self, db: sqlite3.Connection, vault_id: UUID, version: int, root: bytes,
                     *, create: bool = False) -> _Transaction:
        return _Transaction(
            db, vault_id, version, _mac(root, b"authority"), _mac(root, b"index"),
            _key(self.keys, vault_id, version, create=create),
        )

    @contextmanager
    def control_transaction(self) -> Iterator[_AuthorityTransaction]:
        with _stable_errors(), self.connect(with_data=False) as db:
            yield self._read_authority(db)

    def _read_authority(self, db: sqlite3.Connection) -> _AuthorityTransaction:
        row = db.execute("SELECT id, state FROM main.header WHERE slot=1").fetchone()
        if row is None:
            raise VaultError("VAULT_INTEGRITY")
        ident = UUID(bytes=row[0])
        root = _key(self.keys, ident, 0)
        authority = _mac(root, b"authority")
        version = _unpack(_open(authority, _aad("header", ident.bytes), row[1]))
        if type(version) is not int or not 1 <= version < 2**63:
            raise ValueError
        return _AuthorityTransaction(db, ident, version, authority, _mac(root, b"index"))

    @contextmanager
    def transaction(self) -> Iterator[_Transaction]:
        with _stable_errors(), self.connect() as db:
            guard = self._read_authority(db)
            tx = _Transaction(db, guard.vault_id, guard.version, guard.authority, guard.index,
                              _key(self.keys, guard.vault_id, guard.version))
            marker = db.execute("SELECT marker FROM data.header WHERE slot=1").fetchone()
            if marker is None or _open(tx.encryption, tx.data_aad("marker"), marker[0]) != b"data":
                raise VaultError("VAULT_INTEGRITY")
            yield tx

    @staticmethod
    def marker(tx: _Transaction, key: bytes, version: int) -> bytes:
        return _seal(key, tx.data_aad("marker", version=version), b"data")


def _record_aad(tx: _Transaction, scope: bytes, space: bytes, kind: int, ref: bytes, lookup: bytes,
                *, version: int | None = None) -> bytes:
    return tx.data_aad("record", scope, space, bytes((kind,)), ref, lookup, version=version)


def _read_record(tx: _Transaction, scope: bytes, space: bytes, kind: int, *, ref: bytes | None = None,
                 lookup: bytes | None = None) -> tuple[bytes, bytes] | None:
    if ref is None:
        condition, value = "lookup", lookup
    else:
        condition, value = "id", ref
    row = tx.db.execute(
        f"SELECT id, lookup, payload FROM data.records WHERE scope=? AND space=? AND kind=? AND {condition}=?",
        (scope, space, kind, value),
    ).fetchone()
    if row is None:
        return None
    ref, lookup, payload = row
    return ref, _open(tx.encryption, _record_aad(tx, scope, space, kind, ref, lookup), payload)


def _write_record(tx: _Transaction, scope: bytes, space: bytes, kind: int, ref: bytes, lookup: bytes,
                  value: bytes) -> None:
    payload = _seal(tx.encryption, _record_aad(tx, scope, space, kind, ref, lookup), value)
    tx.db.execute("INSERT INTO data.records VALUES (?,?,?,?,?,?)", (scope, space, kind, ref, lookup, payload))
