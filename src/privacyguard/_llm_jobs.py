"""Scoped job metadata and validated answers in the live authority database."""

import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from enum import StrEnum
from uuid import uuid4

from ._vault_store import _Transaction, _mac, _open, _pack, _seal, _unpack
from .computation import ComputationRef
from .llm_gate import RIGHTS, SecurityGate
from .tokenization import Fragment, _fragment_wire, _restore_fragment, _valid_id
from .vault import Permission, Scope, TrustedContext, Vault, VaultError, _Access, _authorize, _check_active, _space


class JobState(StrEnum):
    RECEIVED = "RECEIVED"
    EXTRACTING = "EXTRACTING"
    PROTECTING = "PROTECTING"
    WAITING_PROVIDER = "WAITING_PROVIDER"
    COMPUTING = "COMPUTING"
    SUCCEEDED = "SUCCEEDED"
    BLOCKED = "BLOCKED"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"


TERMINAL = frozenset({JobState.SUCCEEDED, JobState.BLOCKED, JobState.FAILED, JobState.CANCELLED})
TTL_SECONDS = 300
RUN_SECONDS = 100


@dataclass(frozen=True, slots=True)
class JobStatus:
    state: JobState
    code: str | None = None


@dataclass(slots=True, repr=False)
class JobRecord:
    expires: int
    identity: bytes
    profile: bytes
    status: JobStatus = field(default_factory=lambda: JobStatus(JobState.RECEIVED))
    lease: str | None = None
    lease_until: int = 0
    cancelled: bool = False
    projection: str | None = None
    fragments: tuple[Fragment, ...] = ()
    computation: ComputationRef | None = None

    def wire(self) -> list:
        return [
            1, self.expires, self.identity.hex(), self.profile.hex(), self.status.state,
            self.status.code, self.lease, self.lease_until, self.cancelled, self.projection,
            [_fragment_wire(fragment) for fragment in self.fragments],
            None if self.computation is None else self.computation.ref_id,
        ]

    @classmethod
    def load(cls, data: list) -> "JobRecord":
        version, expiry, identity, profile, state, code, lease, until, cancelled, projection, nodes, computation = data
        if (
            version != 1 or type(expiry) is not int or type(until) is not int or type(cancelled) is not bool
            or (lease is not None and not _valid_id(lease))
            or (projection is not None and not _valid_id(projection))
            or (computation is not None and not _valid_id(computation))
            or (code is not None and type(code) is not str) or type(nodes) is not list or len(nodes) > 128
        ):
            raise ValueError
        return cls(expiry, bytes.fromhex(identity), bytes.fromhex(profile), JobStatus(JobState(state), code),
                   lease, until, cancelled, projection, tuple(map(_restore_fragment, nodes)),
                   None if computation is None else ComputationRef(computation))


class JobJournal:
    def __init__(self, vault: Vault, gate: SecurityGate, route: str) -> None:
        self._vault = vault
        self._gate = gate
        self._route = route

    def _profile(self, tx: _Transaction) -> bytes:
        return _mac(tx.index, b"llm-job-policy-v1", self._gate.policy.fingerprint(), self._route.encode("ascii"))

    @staticmethod
    def _slot(tx: _Transaction, tag: bytes, access: _Access, job_id: str) -> bytes:
        return _mac(tx.index, b"llm-job-v1", _space(tx, tag, access), job_id.encode("ascii"))

    @contextmanager
    def _access(
        self, scope: Scope, context: TrustedContext, job_id: str, permission: Permission = RIGHTS,
    ) -> Iterator[tuple[_Transaction, bytes, _Access, bytes]]:
        if not _valid_id(job_id):
            raise VaultError("JOB_UNAVAILABLE")
        with self._vault._store.transaction() as tx:
            tag, _, access = _authorize(tx, scope, context, permission)
            tx.db.execute("""CREATE TABLE IF NOT EXISTS main.llm_jobs (
                          slot BLOB PRIMARY KEY, expires INTEGER NOT NULL, body BLOB NOT NULL
                          ) STRICT, WITHOUT ROWID""")
            tx.db.execute("CREATE INDEX IF NOT EXISTS main.llm_jobs_expiry ON llm_jobs(expires)")
            yield tx, tag, access, self._slot(tx, tag, access, job_id)
            _check_active(access)

    @staticmethod
    def _read(tx: _Transaction, slot: bytes) -> JobRecord | None:
        row = tx.db.execute("SELECT expires, body FROM main.llm_jobs WHERE slot=?", (slot,)).fetchone()
        if row is None:
            return None
        record = JobRecord.load(_unpack(_open(tx.authority, tx.auth_aad("llm-job", slot), row[1])))
        if row[0] != record.expires:
            raise ValueError
        return record

    @staticmethod
    def _write(tx: _Transaction, slot: bytes, record: JobRecord) -> None:
        body = _seal(tx.authority, tx.auth_aad("llm-job", slot), _pack(record.wire()))
        tx.db.execute("INSERT INTO main.llm_jobs VALUES (?, ?, ?) ON CONFLICT(slot) DO UPDATE SET body=excluded.body",
                      (slot, record.expires, body))

    def _require(self, tx: _Transaction, tag: bytes, slot: bytes, job_id: str) -> JobRecord:
        record = self._read(tx, slot)
        now = time.time()
        if record is None or record.expires <= now:
            raise VaultError("JOB_UNAVAILABLE")
        if record.profile != self._profile(tx):
            raise VaultError("POLICY_STALE")
        if record.lease is not None and record.lease_until <= now:
            reserved = self._gate._read_reservation(tx, tag, job_id, 1) is not None
            state = JobState.CANCELLED if record.cancelled else JobState.FAILED
            record.status = JobStatus(state, "DELIVERY_UNKNOWN" if reserved else "INTERRUPTED")
            record.lease = None
            self._write(tx, slot, record)
        return record

    def submit(
        self, scope: Scope, context: TrustedContext, job_id: str, input_digest: bytes,
        permission: Permission = RIGHTS,
    ) -> JobStatus:
        with self._access(scope, context, job_id, permission) as (tx, tag, access, slot):
            identity = _mac(tx.index, b"llm-job-input-v1", slot, input_digest)
            if self._read(tx, slot) is not None:
                record = self._require(tx, tag, slot, job_id)
                if identity != record.identity:
                    raise VaultError("JOB_CONFLICT")
                return record.status
            now = int(time.time())
            tx.db.execute("DELETE FROM main.llm_jobs WHERE expires <= ?", (now,))
            count, = tx.db.execute("SELECT count(*) FROM main.llm_jobs").fetchone()
            if count >= 256:
                raise VaultError("RESOURCE_LIMIT")
            reserved = self._gate._read_reservation(tx, tag, job_id, 1) is not None
            record = JobRecord(min(now + TTL_SECONDS, access.expires_at), identity, self._profile(tx))
            if reserved:
                record.status = JobStatus(JobState.FAILED, "DELIVERY_UNKNOWN")
            self._write(tx, slot, record)
            return record.status

    def get(self, scope: Scope, context: TrustedContext, job_id: str) -> JobRecord:
        with self._access(scope, context, job_id) as (tx, tag, _, slot):
            return self._require(tx, tag, slot, job_id)

    def claim(
        self, scope: Scope, context: TrustedContext, job_id: str, has_input: bool,
    ) -> tuple[JobRecord, bool]:
        with self._access(scope, context, job_id) as (tx, tag, _, slot):
            record = self._require(tx, tag, slot, job_id)
            if record.status.state is not JobState.RECEIVED:
                return record, False
            if not has_input:
                raise VaultError("UPLOAD_REQUIRED")
            record.lease = uuid4().hex
            record.lease_until = min(record.expires, int(time.time()) + RUN_SECONDS)
            record.status = JobStatus(JobState.EXTRACTING)
            self._write(tx, slot, record)
            return record, True

    def cancel(self, scope: Scope, context: TrustedContext, job_id: str) -> JobStatus:
        with self._access(scope, context, job_id) as (tx, tag, _, slot):
            record = self._require(tx, tag, slot, job_id)
            if record.status.state not in TERMINAL:
                record.cancelled = True
                if record.lease is None:
                    record.status = JobStatus(JobState.CANCELLED, "CANCELLED")
                self._write(tx, slot, record)
            return record.status

    def verify_lease(
        self, tx: _Transaction, tag: bytes, access: _Access, job_id: str, lease: str,
    ) -> None:
        record = self._require(tx, tag, self._slot(tx, tag, access, job_id), job_id)
        if record.cancelled:
            raise VaultError("CANCELLED")
        if record.lease != lease or lease is None:
            raise VaultError("JOB_TIMEOUT")

    def update(
        self, scope: Scope, context: TrustedContext, job_id: str, lease: str, status: JobStatus, *,
        result: tuple[str | None, tuple[Fragment, ...], ComputationRef | None] | None = None,
    ) -> JobStatus:
        with self._access(scope, context, job_id) as (tx, tag, _, slot):
            record = self._require(tx, tag, slot, job_id)
            if lease is None or record.lease != lease:
                return record.status
            if record.cancelled:
                if status.state not in TERMINAL:
                    raise VaultError("CANCELLED")
                status = JobStatus(JobState.CANCELLED, "DELIVERY_UNKNOWN" if status.code == "DELIVERY_UNKNOWN" else "CANCELLED")
            record.status = status
            if status.state in TERMINAL:
                record.lease = None
            if status.state is JobState.SUCCEEDED and result is not None:
                record.projection, record.fragments, record.computation = result
            self._write(tx, slot, record)
            return status
