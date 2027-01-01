"""Local pseudonymization, current authorization, and controlled restoration."""

import ctypes
import hmac
import os
import shutil
import sqlite3
import tempfile
import time
from contextlib import closing
from ctypes import wintypes
from dataclasses import dataclass
from enum import IntFlag
from pathlib import Path

from ._vault_store import (
    VaultError, _AuthorityTransaction, _Store, _Transaction, _key, _mac, _open, _pack, _read_record,
    _record_aad, _seal, _stable_errors, _unpack, _write_record,
)
from .document_ir import MAX_ITEMS, MAX_OUTPUT, DocumentIR
from .ingestion import DocumentAnalysis
from .tokenization import (
    Fragment, Mask, RestoredDocument, RestoredElement, SanitizedDocument, SanitizedElement, Text,
    TokenRef, _document_wire, _fragment_wire, _locator_wire, _Original, _plan, _Plan,
    _rebuild_document, _valid_id, _valid_ref, later_policy,
)
from .vault_keys import KeyStore

__all__ = ["Permission", "Scope", "TrustedContext", "Vault", "VaultAuthority", "VaultError"]

_MAPPING = 1
_PROJECTION = 2
_MASK_TEXT = "[MASK]"
_MAX_RESTORED_BYTES = MAX_OUTPUT


@dataclass(frozen=True, slots=True, repr=False)
class Scope:
    tenant_id: str
    owner_user_id: str
    session_id: str
    document_id: str
    document_version: int


@dataclass(frozen=True, slots=True, repr=False)
class TrustedContext:
    """Server-owned identity and the current scope epoch observed by the Core."""

    tenant_id: str
    user_id: str
    session_id: str
    authz_epoch: int


class Permission(IntFlag):
    NONE = 0
    TOKENIZE = 1
    RESTORE = 2


@dataclass(frozen=True, slots=True, repr=False)
class _Access:
    epoch: int
    generation: str
    expires_at: int
    permissions: Permission
    deleted: bool
    document_version: int


def _integer(value: object) -> bool:
    return type(value) is int and 1 <= value < 2**63


def _valid_identifier(value: object) -> bool:
    return type(value) is str and 0 < len(value) <= 256


def _valid_permissions(permissions: object) -> bool:
    return type(permissions) is Permission and 0 <= permissions.value <= 3


def _scope_tags(tx: _AuthorityTransaction, scope: Scope) -> tuple[bytes, bytes]:
    if (type(scope) is not Scope or not _integer(scope.document_version)
            or not all(map(_valid_identifier, (scope.tenant_id, scope.owner_user_id, scope.session_id,
                                               scope.document_id)))):
        raise VaultError("AUTH_SCOPE_INVALID")
    doc = _mac(tx.index, b"document", _pack([scope.tenant_id, scope.owner_user_id, scope.document_id]))
    tag = _mac(tx.index, b"scope", doc, _pack([scope.session_id, scope.document_version]))
    return tag, doc


def _space(tx: _Transaction, tag: bytes, access: _Access) -> bytes:
    return _mac(tx.index, b"epoch", tag, _pack([access.epoch, access.generation]))


def _access(tx: _AuthorityTransaction, tag: bytes, doc: bytes, state: bytes) -> _Access:
    epoch, generation, expiry, flags, deleted, version = _unpack(
        _open(tx.authority, tx.auth_aad("scope", tag, doc), state),
    )
    if (not all(map(_integer, (epoch, expiry, version))) or type(flags) is not int
            or not _valid_id(generation) or not 0 <= flags <= 15 or type(deleted) is not bool):
        raise ValueError
    return _Access(epoch, generation, expiry, Permission(flags & 3), deleted, version)


def _access_state(tx: _AuthorityTransaction, tag: bytes, doc: bytes, access: _Access) -> bytes:
    return _seal(tx.authority, tx.auth_aad("scope", tag, doc),
                 _pack([access.epoch, access.generation, access.expires_at, access.permissions,
                        access.deleted, access.document_version]))


def _document(tx: _AuthorityTransaction, doc: bytes) -> tuple[int, str | None] | None:
    row = tx.db.execute("SELECT state FROM main.documents WHERE tag=?", (doc,)).fetchone()
    if row is None:
        return None
    version, source = _unpack(_open(tx.authority, tx.auth_aad("document", doc), row[0]))
    if not _integer(version) or (source is not None and (type(source) is not str or len(source) != 64)):
        raise ValueError
    return version, source


def _set_document(tx: _AuthorityTransaction, doc: bytes, version: int, source: str | None) -> None:
    tx.db.execute("INSERT INTO main.documents VALUES (?, ?) ON CONFLICT(tag) DO UPDATE SET state=excluded.state",
                  (doc, _seal(tx.authority, tx.auth_aad("document", doc), _pack([version, source]))))


def _check_active(access: _Access) -> None:
    if access.deleted or access.expires_at <= time.time():
        raise VaultError("AUTH_SCOPE_INVALID")


def _get_access(tx: _AuthorityTransaction, tag: bytes, doc: bytes) -> _Access:
    row = tx.db.execute("SELECT doc, state FROM main.scopes WHERE tag=?", (tag,)).fetchone()
    if row is None or row[0] != doc:
        raise VaultError("AUTH_SCOPE_INVALID")
    return _access(tx, tag, doc, row[1])


def _authorize(tx: _Transaction, scope: Scope, context: TrustedContext,
               permission: Permission) -> tuple[bytes, bytes, _Access]:
    if (type(scope) is not Scope or type(context) is not TrustedContext or not _integer(context.authz_epoch)
            or (context.tenant_id, context.user_id, context.session_id)
            != (scope.tenant_id, scope.owner_user_id, scope.session_id)):
        raise VaultError("AUTH_SCOPE_INVALID")
    tag, doc = _scope_tags(tx, scope)
    access = _get_access(tx, tag, doc)
    _check_active(access)
    document = _document(tx, doc)
    if (access.epoch != context.authz_epoch or permission not in access.permissions or document is None
            or document[0] != scope.document_version or access.document_version != scope.document_version):
        raise VaultError("AUTH_SCOPE_INVALID")
    return tag, doc, access


def _publish_new_file(staging: Path, destination: Path) -> None:
    """Atomically publish staging to destination without overwriting an existing file."""
    if os.name == "nt":
        move = ctypes.WinDLL("kernel32", use_last_error=True).MoveFileExW
        move.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD]
        move.restype = wintypes.BOOL
        # MOVEFILE_WRITE_THROUGH (8) without MOVEFILE_REPLACE_EXISTING.
        if not move(str(staging), str(destination), 8):
            raise OSError(ctypes.get_last_error(), "publish failed")
    else:
        os.link(staging, destination)


class VaultAuthority:
    """Trusted provisioning and retention plane. Keep out of request handlers and workers."""

    def __init__(self, authority: Path, data: Path, keys: KeyStore) -> None:
        self._store = _Store(authority, data, keys)

    def initialize(self) -> None:
        """Create one Vault explicitly. Refuse to overwrite existing databases."""
        self._store.initialize()

    def discard_unused(self) -> None:
        """Remove the empty databases of an `initialize` that a killed process never committed."""
        self._store.discard_unused()

    def enroll(self, scope: Scope, permissions: Permission, *, expires_at: int) -> int:
        """Register a never-used scope from server ACL, returning its initial epoch."""
        if not _valid_permissions(permissions) or not _integer(expires_at) or expires_at <= time.time():
            raise VaultError("AUTH_SCOPE_INVALID")
        with self._store.control_transaction() as tx:
            tag, doc = _scope_tags(tx, scope)
            if tx.db.execute("SELECT 1 FROM main.scopes WHERE tag=?", (tag,)).fetchone():
                raise VaultError("AUTH_SCOPE_INVALID")
            current = _document(tx, doc)
            if current is not None and current[0] > scope.document_version:
                raise VaultError("AUTH_SCOPE_INVALID")
            if current is None or current[0] < scope.document_version:
                _set_document(tx, doc, scope.document_version, None)
            access = _Access(1, os.urandom(16).hex(), expires_at, permissions, False, scope.document_version)
            tx.db.execute("INSERT INTO main.scopes VALUES (?,?,?)",
                          (tag, doc, _access_state(tx, tag, doc, access)))
            _check_active(access)
        return access.epoch

    def set_access(self, scope: Scope, expected_epoch: int, permissions: Permission) -> int:
        """Replace rights, invalidate prior projections and mappings, and fence stale ACL updates."""
        if not _valid_permissions(permissions):
            raise VaultError("AUTH_SCOPE_INVALID")
        return self._change(scope, expected_epoch, permissions, delete=False)

    def delete(self, scope: Scope, expected_epoch: int) -> None:
        """Tombstone a scope, allowing a retry of the same deletion."""
        self._change(scope, expected_epoch, Permission.NONE, delete=True)

    def _change(self, scope: Scope, epoch: int, permissions: Permission, *, delete: bool) -> int:
        if not _integer(epoch) or epoch == 2**63 - 1:
            raise VaultError("AUTH_SCOPE_INVALID")
        with self._store.control_transaction() as tx:
            tag, doc = _scope_tags(tx, scope)
            old = _get_access(tx, tag, doc)
            # Deleted by an earlier call (next epoch) or by `purge_expired` (same epoch).
            if delete and old.deleted and old.epoch in (epoch, epoch + 1):
                return old.epoch
            if old.epoch != epoch or old.deleted:
                raise VaultError("AUTH_SCOPE_INVALID")
            if not delete:
                _check_active(old)
                current = _document(tx, doc)
                if current is None or current[0] != scope.document_version:
                    raise VaultError("AUTH_SCOPE_INVALID")
            access = _Access(epoch + 1, os.urandom(16).hex(), old.expires_at, permissions, delete,
                             old.document_version)
            tx.db.execute("UPDATE main.scopes SET state=? WHERE tag=?",
                          (_access_state(tx, tag, doc, access), tag))
        return access.epoch

    def purge_expired(self) -> int:
        """Remove ciphertext for expired, revoked, deleted, and superseded scopes or epochs."""
        removed = 0
        with self._store.transaction() as tx:
            now = time.time()
            scopes = tx.db.execute("SELECT tag, doc, state FROM main.scopes").fetchall()
            for tag, doc, state in scopes:
                access = _access(tx, tag, doc, state)
                current = _document(tx, doc)
                if not access.deleted and access.expires_at <= now:
                    expired = _Access(access.epoch, access.generation, access.expires_at, Permission.NONE, True,
                                      access.document_version)
                    tx.db.execute("UPDATE main.scopes SET state=? WHERE tag=?",
                                  (_access_state(tx, tag, doc, expired), tag))
                if (access.deleted or access.expires_at <= now or access.permissions == Permission.NONE
                        or current is None or current[0] != access.document_version):
                    removed += tx.db.execute("DELETE FROM data.records WHERE scope=?", (tag,)).rowcount
                else:
                    space = _space(tx, tag, access)
                    removed += tx.db.execute("DELETE FROM data.records WHERE scope=? AND space!=?",
                                             (tag, space)).rowcount
        return removed

    def rotate_keys(self) -> int:
        """Verify and re-encrypt every record before atomically advancing the key version."""
        with self._store.transaction() as tx:
            version = tx.version + 1
            if not _integer(version):
                raise VaultError("KEY_UNAVAILABLE")
            key = _key(self._store.keys, tx.vault_id, version, create=True)
            self._verify_data(tx)
            records = tx.db.execute("SELECT scope, space, kind, id, lookup FROM data.records").fetchall()
            for scope, space, kind, ref, lookup in records:
                existing = _read_record(tx, scope, space, kind, ref=ref)
                if existing is None:
                    raise VaultError("VAULT_INTEGRITY")
                _, clear = existing
                aad = _record_aad(tx, scope, space, kind, ref, lookup, version=version)
                updated = _seal(key, aad, clear)
                if _open(key, aad, updated) != clear:
                    raise VaultError("VAULT_INTEGRITY")
                tx.db.execute("UPDATE data.records SET payload=? WHERE scope=? AND space=? AND kind=? AND id=?",
                              (updated, scope, space, kind, ref))
            tx.db.execute("UPDATE data.header SET marker=? WHERE slot=1", (self._store.marker(tx, key, version),))
            tx.db.execute("UPDATE main.header SET state=? WHERE slot=1",
                          (_seal(tx.authority, tx.auth_aad("header"), _pack(version)),))
        return version

    def backup_data(self, destination: Path) -> None:
        """Publish an encrypted data-only SQLite snapshot with no ACL or key material."""
        with _stable_errors():
            destination = Path(destination).resolve()
            with tempfile.NamedTemporaryFile(dir=destination.parent, prefix=".vault-backup-", delete=False) as file:
                staging = Path(file.name)
            try:
                with self._store.transaction() as tx:
                    self._verify_data(tx)
                    deadline = time.monotonic() + 30

                    def check_deadline(_status: int, _remaining: int, _total: int) -> None:
                        if time.monotonic() >= deadline:
                            raise VaultError("VAULT_UNAVAILABLE")

                    with (
                        closing(sqlite3.connect(self._store.data.as_uri() + "?mode=ro", uri=True, timeout=5)) as src,
                        closing(sqlite3.connect(staging, timeout=5)) as dst,
                    ):
                        src.backup(dst, pages=256, progress=check_deadline, sleep=0.05)
                with staging.open("r+b") as stream:
                    os.fsync(stream.fileno())
                _publish_new_file(staging, destination)
            finally:
                staging.unlink(missing_ok=True)

    def verify_data(self) -> None:
        """Validate the current data snapshot before resuming Core after offline recovery."""
        with self._store.transaction() as tx:
            self._verify_data(tx)

    def restore_data_offline(self, snapshot: Path) -> None:
        """Replace only the data DB. The operator must stop every Vault client first."""
        with _stable_errors():
            data, authority = self._store.data, self._store.authority
            snapshot = Path(snapshot).resolve(strict=True)
            if snapshot == data or os.path.samefile(snapshot, authority):
                raise VaultError("VAULT_UNAVAILABLE")
            for path in (authority, data, snapshot):
                if any(path.with_name(path.name + suffix).exists() for suffix in ("-journal", "-wal", "-shm")):
                    raise VaultError("VAULT_UNAVAILABLE")
            with tempfile.NamedTemporaryFile(dir=data.parent, prefix=".vault-recovery-", delete=False) as file:
                staging = Path(file.name)
                try:
                    with snapshot.open("rb") as source:
                        shutil.copyfileobj(source, file)
                    file.flush()
                    os.fsync(file.fileno())
                    file.close()
                    candidate = _Store(authority, staging, self._store.keys)
                    with candidate.transaction() as tx:
                        self._verify_data(tx)
                    os.replace(staging, data)
                finally:
                    file.close()
                    staging.unlink(missing_ok=True)

    @staticmethod
    def _verify_data(tx: _Transaction) -> None:
        if tx.db.execute("PRAGMA data.integrity_check(1)").fetchall() != [("ok",)]:
            raise VaultError("VAULT_INTEGRITY")
        if tx.db.execute("PRAGMA main.integrity_check(1)").fetchall() != [("ok",)]:
            raise VaultError("VAULT_INTEGRITY")
        documents = {tag for (tag,) in tx.db.execute("SELECT tag FROM main.documents")}
        for tag in documents:
            _document(tx, tag)
        scopes = set()
        for tag, doc, state in tx.db.execute("SELECT tag, doc, state FROM main.scopes"):
            if doc not in documents:
                raise VaultError("VAULT_INTEGRITY")
            _access(tx, tag, doc, state)
            scopes.add(tag)
        # Primary key order: every mapping of a space comes before the projections that refer to it, so
        # each value is decrypted once and only the current space is held.
        current, mappings = None, {}
        for scope, space, kind, ref, lookup, payload in tx.db.execute(
            "SELECT scope, space, kind, id, lookup, payload FROM data.records ORDER BY scope, space, kind, id"
        ):
            if scope not in scopes:
                raise VaultError("VAULT_INTEGRITY")
            if current != (scope, space):
                current, mappings = (scope, space), {}
            clear = _open(tx.encryption, _record_aad(tx, scope, space, kind, ref, lookup), payload)
            if kind == _MAPPING:
                mappings[ref] = _mapping_kind(clear)
            elif kind == _PROJECTION:
                data = _unpack(clear)
                if later_policy(data):
                    continue  # Authentic, written by a later version; restoring it is refused.
                projection = _rebuild_document(ref.hex(), data)
                references = {node for item in projection.elements for node in item.fragments if type(node) is TokenRef}
                for node in references:
                    found = mappings.get(bytes.fromhex(node.ref_id), ())
                    if found == ():
                        raise VaultError("REFERENCE_INVALID")
                    if found != (node.category, node.value_kind):
                        raise VaultError("VAULT_INTEGRITY")


def _bind_source(tx: _Transaction, doc: bytes, document: DocumentIR) -> None:
    digest = hmac.new(_mac(tx.index, b"document-source", doc), digestmod="sha256")
    digest.update(_pack([document.format, document.extraction_version]))
    for item in document.coverage.inventory:
        digest.update(_pack([item.path, item.kind]))
    for item in document.elements:
        digest.update(_pack([_locator_wire(item.locator), item.kind, item.segment.text, item.lexical]))
    source = digest.hexdigest()
    version, previous = _document(tx, doc)
    if previous is None:
        _set_document(tx, doc, version, source)
    elif not hmac.compare_digest(source, previous):
        raise VaultError("DOCUMENT_VERSION_CONFLICT")


def _mapping(tx: _Transaction, tag: bytes, space: bytes, original: _Original, *,
             has_existing: bool = True, seen: dict[bytes, tuple[bytes, bytes]] | None = None,
             pending: list[tuple[bytes, bytes, int, bytes, bytes, bytes]] | None = None) -> TokenRef:
    raw = original.text.encode("utf-8")
    value = _pack([original.category, original.value_kind, original.text])
    lookup = _mac(tx.index, b"mapping", space, _pack([original.category, original.value_kind]), raw)
    existing = seen.get(lookup) if seen is not None else None
    if existing is None and has_existing:
        existing = _read_record(tx, tag, space, _MAPPING, lookup=lookup)
        if existing is not None and seen is not None:
            seen[lookup] = existing
    if existing is None:
        ref = os.urandom(16)
        if pending is not None:
            payload = _seal(tx.encryption, _record_aad(tx, tag, space, _MAPPING, ref, lookup), value)
            pending.append((tag, space, _MAPPING, ref, lookup, payload))
        else:
            _write_record(tx, tag, space, _MAPPING, ref, lookup, value)
        if seen is not None:
            seen[lookup] = (ref, value)
    else:
        ref, found = existing
        if not hmac.compare_digest(found, value):
            raise VaultError("VAULT_INTEGRITY")
    return TokenRef(ref.hex(), original.category, original.value_kind)


def _materialize(tx: _Transaction, tag: bytes, space: bytes, plan: _Plan,
                 document: DocumentIR) -> SanitizedDocument:
    plan_digest = hmac.new(_mac(tx.index, b"projection", space), digestmod="sha256")
    plan_digest.update(_pack([plan.profile, plan.policy_version]))
    has_existing = tx.db.execute(
        "SELECT 1 FROM data.records WHERE scope=? AND space=? AND kind=? LIMIT 1",
        (tag, space, _MAPPING),
    ).fetchone() is not None
    seen: dict[bytes, tuple[bytes, bytes]] = {}
    pending: list[tuple[bytes, bytes, int, bytes, bytes, bytes]] = []
    elements = []
    for element, nodes in zip(document.elements, plan.elements, strict=True):
        plan_digest.update(_pack(tuple(map(_fragment_wire, nodes))))
        fragments = tuple(
            _mapping(tx, tag, space, item, has_existing=has_existing, seen=seen, pending=pending)
            if type(item) is _Original else item
            for item in nodes
        )
        elements.append(SanitizedElement(element.locator, element.kind, fragments))
    if pending:
        tx.db.executemany("INSERT INTO data.records VALUES (?,?,?,?,?,?)", pending)
    lookup = plan_digest.digest()
    existing = _read_record(tx, tag, space, _PROJECTION, lookup=lookup)
    projection_id = os.urandom(16) if existing is None else existing[0]
    result = SanitizedDocument(projection_id.hex(), document.format, document.extraction_version,
                               plan.profile, plan.policy_version, tuple(elements))
    value = _pack(_document_wire(result))
    if len(value) > 4 * MAX_OUTPUT:
        raise VaultError("RESOURCE_LIMIT")
    if existing is None:
        _write_record(tx, tag, space, _PROJECTION, projection_id, lookup, value)
    elif not hmac.compare_digest(existing[1], value):
        raise VaultError("VAULT_INTEGRITY")
    return result


def _projection(tx: _Transaction, tag: bytes, space: bytes, projection_id: str, *,
                max_bytes: int | None = None) -> SanitizedDocument:
    if not _valid_id(projection_id):
        raise VaultError("REFERENCE_INVALID")
    ref = bytes.fromhex(projection_id)
    if max_bytes is not None:
        row = tx.db.execute(
            "SELECT length(payload) FROM data.records WHERE scope=? AND space=? AND kind=? AND id=?",
            (tag, space, _PROJECTION, ref),
        ).fetchone()
        if row is not None and row[0] > max_bytes:
            raise VaultError("RESOURCE_LIMIT")
    record = _read_record(tx, tag, space, _PROJECTION, ref=ref)
    if record is None:
        raise VaultError("REFERENCE_INVALID")
    data = _unpack(record[1])
    if later_policy(data):
        raise VaultError("VAULT_RECORD_NEWER")
    return _rebuild_document(projection_id, data)


def _original(tx: _Transaction, tag: bytes, space: bytes, fragment: TokenRef) -> str:
    record = _read_record(tx, tag, space, _MAPPING, ref=bytes.fromhex(fragment.ref_id))
    if record is None:
        raise VaultError("REFERENCE_INVALID")
    category, kind, text = _unpack(record[1])
    if (category, kind) != (fragment.category, fragment.value_kind) or type(text) is not str:
        raise VaultError("VAULT_INTEGRITY")
    return text


def _mapping_kind(clear: bytes) -> tuple[str, str] | None:
    """Category and value kind of an authentic mapping; None for a shape only a later version reads."""
    try:
        category, kind, text = _unpack(clear)
    except (ValueError, TypeError):
        return None
    return (category, kind) if type(text) is str else None


def _render(tx: _Transaction, tag: bytes, space: bytes, projection: SanitizedDocument,
            groups: tuple[tuple[Fragment, ...], ...]) -> tuple[str, ...]:
    permitted = {node for item in projection.elements for node in item.fragments if type(node) is TokenRef}
    needed: list[TokenRef] = []
    needed_set: set[TokenRef] = set()
    for nodes in groups:
        for node in nodes:
            if type(node) is Text and type(node.text) is str:
                continue
            if type(node) is Mask:
                continue
            if _valid_ref(node) and node in permitted:
                if node not in needed_set:
                    needed_set.add(node)
                    needed.append(node)
            else:
                raise VaultError("REFERENCE_INVALID")
    cache: dict[TokenRef, str] = {}
    if needed:
        by_ref: dict[bytes, list[TokenRef]] = {}
        for node in needed:
            by_ref.setdefault(bytes.fromhex(node.ref_id), []).append(node)
        raw_ids = list(by_ref)
        for start in range(0, len(raw_ids), 500):
            chunk = raw_ids[start:start + 500]
            placeholders = ",".join("?" * len(chunk))
            for ref, lookup, payload in tx.db.execute(
                f"SELECT id, lookup, payload FROM data.records"
                f" WHERE scope=? AND space=? AND kind=? AND id IN ({placeholders})",
                (tag, space, _MAPPING, *chunk),
            ):
                clear = _open(tx.encryption, _record_aad(tx, tag, space, _MAPPING, ref, lookup), payload)
                category, kind, text = _unpack(clear)
                for node in by_ref[ref]:
                    if (category, kind) != (node.category, node.value_kind) or type(text) is not str:
                        raise VaultError("VAULT_INTEGRITY")
                    cache[node] = text
        if len(cache) != len(needed):
            raise VaultError("REFERENCE_INVALID")
    output = []
    size = 0
    for nodes in groups:
        parts = []
        for node in nodes:
            if type(node) is Text and type(node.text) is str:
                text = node.text
            elif type(node) is Mask:
                text = _MASK_TEXT
            else:
                text = cache[node]
            size += len(text.encode("utf-8"))
            if size > _MAX_RESTORED_BYTES:
                raise VaultError("RESOURCE_LIMIT")
            parts.append(text)
        output.append("".join(parts))
    return tuple(output)


class Vault:
    """Local Core use cases. The caller authenticates identity before building TrustedContext."""

    def __init__(self, authority: Path, data: Path, keys: KeyStore) -> None:
        self._store = _Store(authority, data, keys)

    def tokenize(self, scope: Scope, context: TrustedContext, analysis: DocumentAnalysis) -> SanitizedDocument:
        """Store one local projection and its references atomically, or raise a coded error."""
        try:
            plan = _plan(analysis)
        except (ValueError, KeyError, TypeError, AttributeError):
            pass
        else:
            with self._store.transaction() as tx:
                tag, doc, access = _authorize(tx, scope, context, Permission.TOKENIZE)
                document = analysis.document
                if (scope.document_id, scope.document_version) != (document.document_id, document.document_version):
                    raise VaultError("AUTH_SCOPE_INVALID")
                _bind_source(tx, doc, document)
                projection = _materialize(tx, tag, _space(tx, tag, access), plan, document)
                _check_active(access)
            return projection
        raise VaultError("POLICY_BLOCKED")

    def restore_document(self, scope: Scope, context: TrustedContext, projection_id: str) -> RestoredDocument:
        """Restore a persisted local document; irreversible masks remain markers."""
        with self._store.transaction() as tx:
            tag, _, access = _authorize(tx, scope, context, Permission.RESTORE)
            space = _space(tx, tag, access)
            projection = _projection(tx, tag, space, projection_id)
            values = _render(tx, tag, space, projection, tuple(item.fragments for item in projection.elements))
            result = RestoredDocument(projection.format, tuple(
                RestoredElement(item.locator, item.value_kind, value)
                for item, value in zip(projection.elements, values, strict=True)
            ))
            _check_active(access)
        return result

    def restore_fragments(self, scope: Scope, context: TrustedContext, projection_id: str,
                          fragments: tuple[Fragment, ...]) -> str:
        """Resolve an ordered subset of the persisted projection's typed references once."""
        if type(fragments) is not tuple or len(fragments) > MAX_ITEMS:
            raise VaultError("REFERENCE_INVALID")
        with self._store.transaction() as tx:
            tag, _, access = _authorize(tx, scope, context, Permission.RESTORE)
            space = _space(tx, tag, access)
            projection = _projection(tx, tag, space, projection_id)
            (result,) = _render(tx, tag, space, projection, (fragments,))
            _check_active(access)
        return result
