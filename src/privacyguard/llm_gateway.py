"""Local job orchestration. Provider data is treated as untrusted throughout."""

import hashlib
import re
import threading
import time
from dataclasses import dataclass, field
from uuid import UUID

from ._llm_jobs import RUN_SECONDS, TTL_SECONDS, JobJournal, JobState, JobStatus
from ._llm_protocol import MAX_FIELDS, MAX_NODES, PROVIDER_READY, RESPONSE_LIMIT, decode, encode, safe_text
from ._sandbox import ParserSandbox, run_isolated
from . import _provider_routes
from .computation import ComputationRef, LocalResult, Operation, SecureComputation, TableSpec
from .document_ir import MAX_INPUT, DocumentFormat, IngestionError
from .ingestion import analyze_document, ingest_document
from .llm_gate import RIGHTS, Dispatch, GatewayPolicy, Prepared, SecurityGate
from .policies import Action
from .tokenization import Fragment, Text, TokenRef, _valid_id
from .vault import (
    Permission, Scope, TrustedContext, Vault, VaultError,
    _authorize, _check_active, _projection, _render, _space,
)


_JOB_LIMIT = 64
_ACTIVE_JOB_LIMIT = 4


@dataclass(frozen=True, slots=True)
class ComputePlan:
    """Selected by a trusted user or operator, independently of the model."""
    table: TableSpec
    operation: Operation


@dataclass(frozen=True, slots=True)
class Upload:
    blob: bytes = field(repr=False)
    format: DocumentFormat
    question: str = field(repr=False)
    first_row_header: bool = False
    compute: ComputePlan | None = field(default=None, repr=False)


@dataclass(frozen=True, slots=True)
class LocalAnswer:
    text: str = field(repr=False)
    computation: LocalResult | None = field(default=None, repr=False)


@dataclass(slots=True, repr=False)
class _Job:
    job_id: str
    scope: Scope
    context: TrustedContext
    lease: str
    policy: bytes
    cancelled: threading.Event = field(default_factory=threading.Event)
    projection: str | None = None
    fragments: tuple[Fragment, ...] = ()
    computation: ComputationRef | None = None
    dispatched: bool = False


@dataclass(frozen=True, slots=True)
class ProviderGateway:
    """Approved mock image identity. The separate worker receives bytes over stdio."""
    image_id: str
    https: bool = False

    def __post_init__(self) -> None:
        if (
            type(self.image_id) is not str or not re.fullmatch(r"sha256:[0-9a-f]{64}", self.image_id)
            or type(self.https) is not bool
        ):
            raise VaultError("ROUTE_BLOCKED")

    @property
    def route(self) -> str:
        image = self.image_id.removeprefix("sha256:")
        if not self.https:
            return "mock:" + image
        qualification = _provider_routes.QUALIFIED_IMAGE
        if (
            qualification is None or qualification[0] != self.image_id
            or _provider_routes.HTTPS_PROFILE is None
            or not re.fullmatch(r"[0-9a-f]{64}", qualification[1])
        ):
            raise VaultError("ROUTE_UNQUALIFIED")
        return f"https:{image}:{qualification[1]}"

    def _exchange(self, payload, deadline, before_send) -> bytes:
        self.route  # Recheck qualification before starting any worker.
        return run_isolated(self.image_id, b"", payload, output_limit=RESPONSE_LIMIT,
                            deadline=deadline, before_send=before_send, networked=self.https, ready=PROVIDER_READY)


class LLMGateway:
    """Durable job metadata with bounded, process-local source buffers."""

    def __init__(self, vault: Vault, sandbox: ParserSandbox, provider: ProviderGateway,
                 policy: GatewayPolicy = GatewayPolicy()) -> None:
        if type(provider) is not ProviderGateway:
            raise VaultError("ROUTE_BLOCKED")
        self._vault = vault
        self._sandbox = sandbox
        self._provider = provider
        self._gate = SecurityGate(vault, policy, provider.route)
        self._compute = SecureComputation(vault)
        self._journal = JobJournal(vault, self._gate, provider.route)
        self._pending: dict[tuple, tuple[float, Upload]] = {}
        self._active: dict[tuple, _Job] = {}
        self._active_bytes = 0
        self._lock = threading.Lock()

    def submit(self, job_id: str, scope: Scope, context: TrustedContext, upload: Upload) -> JobStatus:
        self._gate.authorize(scope, context)
        if (
            not _valid_id(job_id) or type(upload) is not Upload
            or type(upload.blob) is not bytes or not 0 < len(upload.blob) <= MAX_INPUT
            or type(upload.format) is not DocumentFormat or type(upload.first_row_header) is not bool
            or not safe_text(upload.question, 2048)
            or (upload.compute is not None and (
                type(upload.compute) is not ComputePlan or type(upload.compute.operation) is not Operation
                or type(upload.compute.table) is not TableSpec
            ))
        ):
            raise VaultError("INPUT_INVALID")
        permission = RIGHTS
        identity = hashlib.sha256(hashlib.sha256(upload.blob).digest())
        identity.update(encode([upload.format, upload.question, upload.first_row_header]))
        if upload.compute is not None:
            permission |= Permission.COMPUTE
            table = upload.compute.table
            try:
                identity.update(encode([upload.compute.operation, table.paths, sorted(table.operations), table.unit,
                                        table.division_scale, table.release_approved]))
            except (TypeError, ValueError):
                raise VaultError("INPUT_INVALID") from None
        key = scope, context, job_id
        with self._lock:
            now = time.monotonic()
            self._pending = {key: item for key, item in self._pending.items() if now < item[0]}
            previous_size = len(self._pending[key][1].blob) if key in self._pending else 0
            used = self._active_bytes + sum(len(item[1].blob) for item in self._pending.values())
            if key not in self._pending and len(self._pending) + len(self._active) >= _JOB_LIMIT:
                raise VaultError("RESOURCE_LIMIT")
            if used - previous_size + len(upload.blob) > 2 * MAX_INPUT:
                raise VaultError("RESOURCE_LIMIT")
            status = self._journal.submit(scope, context, job_id, identity.digest(), permission)
            if status.state is JobState.RECEIVED:
                self._pending[key] = now + TTL_SECONDS, upload
            else:
                self._pending.pop(key, None)
            return status

    def status(self, job_id: str, scope: Scope, context: TrustedContext) -> JobStatus:
        return self._journal.get(scope, context, job_id).status

    def cancel(self, job_id: str, scope: Scope, context: TrustedContext) -> JobStatus:
        status = self._journal.cancel(scope, context, job_id)
        key = scope, context, job_id
        with self._lock:
            if key in self._active:
                self._active[key].cancelled.set()
            self._pending.pop(key, None)
        return status

    def _check(self, job: _Job, deadline: float) -> None:
        if job.cancelled.is_set():
            raise VaultError("CANCELLED")
        if time.monotonic() >= deadline:
            raise VaultError("JOB_TIMEOUT")
        if job.policy != self._gate.policy.fingerprint():
            raise VaultError("POLICY_STALE")

    def _phase(self, job: _Job, state: JobState, deadline: float) -> None:
        self._check(job, deadline)
        status = self._journal.update(job.scope, job.context, job.job_id, job.lease, JobStatus(state))
        if status.state is not state:
            raise VaultError(status.code or "JOB_UNAVAILABLE")

    def _round(self, job: _Job, dispatch: Dispatch, deadline: float) -> tuple[dict, Prepared]:
        self._phase(job, JobState.WAITING_PROVIDER, deadline)
        prepared, permit = self._gate.issue(job.scope, job.context, dispatch)
        reserved = False

        def before_send() -> None:
            nonlocal reserved
            self._check(job, deadline)
            self._gate.consume(
                job.scope, job.context, dispatch, prepared.payload, permit,
                checkpoint=lambda tx, tag, access: self._journal.verify_lease(
                    tx, tag, access, job.job_id, job.lease,
                ),
            )
            reserved = True
            job.dispatched = True
            self._check(job, deadline)

        try:
            raw = self._provider._exchange(prepared.payload, deadline, before_send)
        except IngestionError as error:
            code = "DELIVERY_UNKNOWN" if reserved else str(error.code)
            raise VaultError(code) from None
        except OSError:
            raise VaultError("DELIVERY_UNKNOWN" if reserved else "PROVIDER_UNAVAILABLE") from None
        if not reserved:
            raise VaultError("PERMIT_INVALID")
        self._check(job, deadline)
        self._gate.authorize(job.scope, job.context)
        try:
            return decode(raw, RESPONSE_LIMIT), prepared
        except (ValueError, RecursionError):
            raise VaultError("AGENT_RESPONSE_INVALID") from None

    def _answer(self, response: dict, prepared: Prepared, tool_requested: bool) -> tuple[tuple[Fragment, ...], bool]:
        nodes = response.get("answer")
        if set(response) != {"answer"} or type(nodes) is not list or not 0 < len(nodes) <= MAX_NODES:
            raise VaultError("AGENT_RESPONSE_INVALID")
        fragments: list[Fragment] = []
        local_result = False
        for node in nodes:
            if type(node) is not dict or len(node) != 1:
                raise VaultError("AGENT_RESPONSE_INVALID")
            if "text" in node and safe_text(node["text"], 2048):
                text = node["text"]
                if fragments and type(fragments[-1]) is Text:
                    text = fragments.pop().text + text
                self._gate.validate_text(text)
                fragments.append(Text(text))
            elif "ref" in node and type(node["ref"]) is int and 1 <= node["ref"] <= len(prepared.refs):
                fragments.append(prepared.refs[node["ref"] - 1])
            elif node == {"result": True} and node["result"] is True and tool_requested and not local_result:
                local_result = True
            else:
                raise VaultError("AGENT_RESPONSE_INVALID")
        return tuple(fragments), local_result

    def _execute(self, job_id: str, job: _Job, upload: Upload, deadline: float) -> None:
        scope, context = job.scope, job.context
        if self._gate.verify_reservation(scope, context, job_id, 1):
            raise VaultError("DELIVERY_UNKNOWN")
        document = ingest_document(
            upload.blob, upload.format, sandbox=self._sandbox, document_id=UUID(scope.document_id),
            document_version=scope.document_version, first_row_header=upload.first_row_header,
        )
        self._phase(job, JobState.PROTECTING, deadline)
        self._gate.authorize(scope, context)
        if not document.complete:
            raise VaultError("COVERAGE_INCOMPLETE")
        if len(document.elements) > MAX_FIELDS or any(
            len(element.segment.text.encode("utf-8")) > 16 * 1024 for element in document.elements
        ):
            raise VaultError("RESOURCE_LIMIT")
        analysis = analyze_document(document, access_granted=True, profile=self._gate.policy.profile,
                                    checkpoint=lambda: self._check(job, deadline))
        if analysis.action is Action.BLOCK:
            raise VaultError("POLICY_BLOCKED")
        projection = self._vault.tokenize(scope, context, analysis)
        plan = upload.compute
        if plan is not None and plan.operation not in plan.table.operations:
            raise VaultError("TOOL_NOT_ALLOWED")

        route = self._provider.route
        first = Dispatch(job_id, projection.projection_id, upload.question, route, 1,
                         None if plan is None else plan.operation.value)
        response, prepared = self._round(job, first, deadline)
        tool_requested = "tool" in response
        if tool_requested:
            if plan is None or response != {"tool": plan.operation.value}:
                raise VaultError("TOOL_NOT_ALLOWED")
            self._gate.authorize(scope, context, RIGHTS | Permission.COMPUTE)
            second = Dispatch(job_id, projection.projection_id, upload.question, route, 2, None)
            response, prepared = self._round(job, second, deadline)

        fragments, show_result = self._answer(response, prepared, tool_requested)
        result = None
        if tool_requested:
            self._phase(job, JobState.COMPUTING, deadline)
            self._gate.authorize(scope, context, RIGHTS | Permission.COMPUTE)
            table = self._compute.register(scope, context, document, projection.projection_id, plan.table)
            request = self._compute.issue(scope, context, table, plan.operation)
            self._check(job, deadline)
            ref = self._compute.execute(scope, context, request)
            if show_result:
                result = ref
        self._gate.authorize(scope, context)
        self._check(job, deadline)
        job.projection, job.fragments, job.computation = projection.projection_id, fragments, result

    def run(self, job_id: str, scope: Scope, context: TrustedContext) -> JobStatus:
        self._gate.authorize(scope, context)
        if not _valid_id(job_id):
            raise VaultError("JOB_UNAVAILABLE")
        key = scope, context, job_id
        with self._lock:
            pending = self._pending.get(key)
            if pending is not None and time.monotonic() >= pending[0]:
                self._pending.pop(key)
                pending = None
            if pending is not None and len(self._active) >= _ACTIVE_JOB_LIMIT:
                raise VaultError("RESOURCE_LIMIT")
            record, claimed = self._journal.claim(scope, context, job_id, pending is not None)
            if not claimed:
                self._pending.pop(key, None)
                return record.status
            _, upload = self._pending.pop(key)
            job = _Job(job_id, scope, context, record.lease, self._gate.policy.fingerprint())
            self._active[key] = job
            self._active_bytes += len(upload.blob)
        deadline = time.monotonic() + max(0, min(RUN_SECONDS, record.lease_until - time.time()))
        try:
            try:
                self._execute(job_id, job, upload, deadline)
                status = JobStatus(JobState.SUCCEEDED)
            except (VaultError, IngestionError) as error:
                code = str(error.code)
                failed = {"DELIVERY_UNKNOWN", "PARSER_FAILED", "PARSER_TIMEOUT", "SANDBOX_UNAVAILABLE",
                          "PROVIDER_UNAVAILABLE", "VAULT_INTEGRITY", "JOB_TIMEOUT"}
                state = JobState.FAILED if code in failed else JobState.BLOCKED
                status = JobStatus(state, code)
            except (ValueError, TypeError):
                status = JobStatus(JobState.BLOCKED, "INPUT_INVALID")
            except Exception:
                status = JobStatus(JobState.FAILED, "INTERNAL_ERROR")
            except BaseException:
                self._finish(job, JobStatus(JobState.CANCELLED,
                                            "DELIVERY_UNKNOWN" if job.dispatched else "INTERRUPTED"))
                raise
            return self._finish(job, status)
        finally:
            with self._lock:
                self._active.pop(key, None)
                self._active_bytes -= len(upload.blob)

    def _finish(self, job: _Job, status: JobStatus) -> JobStatus:
        try:
            return self._journal.update(job.scope, job.context, job.job_id, job.lease, status,
                                        result=(job.projection, job.fragments, job.computation))
        except VaultError as error:
            if error.code == "AUTH_SCOPE_INVALID":
                return JobStatus(JobState.BLOCKED, error.code)
            # No successful delivery or result can be reported without a durable commit.
            return JobStatus(JobState.FAILED, "DELIVERY_UNKNOWN" if job.dispatched else error.code)

    def result(self, job_id: str, scope: Scope, context: TrustedContext, *, restore: bool = False) -> LocalAnswer:
        if type(restore) is not bool:
            raise VaultError("INPUT_INVALID")
        record = self._journal.get(scope, context, job_id)
        if record.status.state is not JobState.SUCCEEDED:
            raise VaultError("JOB_UNAVAILABLE")
        rights = RIGHTS | Permission.RESTORE if restore else RIGHTS
        self._gate.authorize(scope, context, rights)
        local = None
        if restore:
            text = self._vault.restore_fragments(scope, context, record.projection, record.fragments)
            if record.computation is not None:
                rights |= Permission.COMPUTE
                local = self._compute.restore(scope, context, record.computation)
        else:
            # The live job journal can outlast a data-only snapshot or damaged mapping.
            # Validate the persisted references even when their originals cannot be displayed.
            with self._vault._store.transaction() as tx:
                tag, _, access = _authorize(tx, scope, context, rights)
                space = _space(tx, tag, access)
                projection = _projection(tx, tag, space, record.projection)
                (text,) = _render(tx, tag, space, projection, (record.fragments,), redact_refs=True)
                _check_active(access)
        self._journal.get(scope, context, job_id)
        self._gate.authorize(scope, context, rights)
        return LocalAnswer(text, local)
