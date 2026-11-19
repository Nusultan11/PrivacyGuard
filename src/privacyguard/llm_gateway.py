"""Local job orchestration. Provider data is treated as untrusted throughout."""

import hashlib
import hmac
import os
import re
import threading
import time
from dataclasses import dataclass, field
from enum import StrEnum
from uuid import UUID

from ._llm_protocol import MAX_FIELDS, MAX_NODES, PROVIDER_READY, RESPONSE_LIMIT, decode, encode, safe_text
from ._sandbox import ParserSandbox, run_isolated
from . import _provider_routes
from .computation import ComputationRef, LocalResult, Operation, SecureComputation, TableSpec
from .document_ir import MAX_INPUT, DocumentFormat, IngestionError
from .ingestion import analyze_document, ingest_document
from .llm_gate import RIGHTS, Dispatch, GatewayPolicy, Prepared, SecurityGate
from .policies import Action
from .tokenization import Fragment, Text, TokenRef, _valid_id
from .vault import Permission, Scope, TrustedContext, Vault, VaultError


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


_TERMINAL = frozenset({JobState.SUCCEEDED, JobState.BLOCKED, JobState.FAILED, JobState.CANCELLED})
_JOB_LIMIT = 64
_TTL_SECONDS = 300
_RUN_SECONDS = 100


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
class JobStatus:
    state: JobState
    code: str | None = None


@dataclass(frozen=True, slots=True)
class LocalAnswer:
    text: str = field(repr=False)
    computation: LocalResult | None = field(default=None, repr=False)


@dataclass(slots=True, repr=False)
class _Job:
    scope: Scope
    context: TrustedContext
    upload: Upload | None
    expires: float
    policy: bytes
    input_tag: bytes
    status: JobStatus = field(default_factory=lambda: JobStatus(JobState.RECEIVED))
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
    """Bounded in-process jobs. Dispatch reservations survive process and data-only restores."""

    def __init__(self, vault: Vault, sandbox: ParserSandbox, provider: ProviderGateway,
                 policy: GatewayPolicy = GatewayPolicy()) -> None:
        if type(provider) is not ProviderGateway:
            raise VaultError("ROUTE_BLOCKED")
        self._vault = vault
        self._sandbox = sandbox
        self._provider = provider
        self._gate = SecurityGate(vault, policy, provider.route)
        self._compute = SecureComputation(vault)
        self._jobs: dict[str, _Job] = {}
        self._request_key = os.urandom(32)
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
        if upload.compute is not None:
            self._gate.authorize(scope, context, RIGHTS | Permission.COMPUTE)
        mac = hmac.new(self._request_key, digestmod=hashlib.sha256)
        mac.update(hashlib.sha256(upload.blob).digest())
        mac.update(encode([upload.format, upload.question, upload.first_row_header]))
        # The plan remains in trusted memory. Its deterministic fields belong to the input identity.
        if upload.compute is not None:
            table = upload.compute.table
            try:
                mac.update(encode([upload.compute.operation, table.paths, sorted(table.operations), table.unit,
                                   table.division_scale, table.release_approved]))
            except (TypeError, ValueError):
                raise VaultError("INPUT_INVALID") from None
        input_tag = mac.digest()
        with self._lock:
            now = time.monotonic()
            self._jobs = {key: job for key, job in self._jobs.items()
                          if now < job.expires or job.status.state not in _TERMINAL | {JobState.RECEIVED}}
            existing = self._jobs.get(job_id)
            if existing is not None:
                self._check_owner(existing, scope, context)
                if not hmac.compare_digest(existing.input_tag, input_tag):
                    raise VaultError("JOB_CONFLICT")
                return existing.status
            # Bound retained source bytes as well as job count.
            if len(self._jobs) >= _JOB_LIMIT or sum(
                len(job.upload.blob) for job in self._jobs.values() if job.upload is not None
            ) + len(upload.blob) > 2 * MAX_INPUT:
                raise VaultError("RESOURCE_LIMIT")
            job = _Job(scope, context, upload, now + _TTL_SECONDS, self._gate.policy.fingerprint(), input_tag)
            self._jobs[job_id] = job
            return job.status

    @staticmethod
    def _check_owner(job: _Job, scope: Scope, context: TrustedContext) -> None:
        if (job.scope != scope or job.context != context) or time.monotonic() >= job.expires:
            raise VaultError("JOB_UNAVAILABLE")

    def _get(self, job_id: str, scope: Scope, context: TrustedContext) -> _Job:
        if not _valid_id(job_id):
            raise VaultError("JOB_UNAVAILABLE")
        job = self._jobs.get(job_id)
        if job is None:
            raise VaultError("JOB_UNAVAILABLE")
        self._check_owner(job, scope, context)
        return job

    def status(self, job_id: str, scope: Scope, context: TrustedContext) -> JobStatus:
        self._gate.authorize(scope, context)
        with self._lock:
            return self._get(job_id, scope, context).status

    def cancel(self, job_id: str, scope: Scope, context: TrustedContext) -> JobStatus:
        self._gate.authorize(scope, context)
        with self._lock:
            job = self._get(job_id, scope, context)
            if job.status.state not in _TERMINAL:
                job.cancelled.set()
                if job.status.state is JobState.RECEIVED:
                    job.upload = None
                    job.status = JobStatus(JobState.CANCELLED, "CANCELLED")
            return job.status

    def _check(self, job: _Job, deadline: float) -> None:
        if job.cancelled.is_set():
            raise VaultError("CANCELLED")
        if time.monotonic() >= min(deadline, job.expires):
            raise VaultError("JOB_TIMEOUT")
        if job.policy != self._gate.policy.fingerprint():
            raise VaultError("POLICY_STALE")

    def _phase(self, job: _Job, state: JobState, deadline: float) -> None:
        self._check(job, deadline)
        with self._lock:
            job.status = JobStatus(state)

    def _round(self, job: _Job, dispatch: Dispatch, deadline: float) -> tuple[dict, Prepared]:
        self._phase(job, JobState.WAITING_PROVIDER, deadline)
        prepared, permit = self._gate.issue(job.scope, job.context, dispatch)
        reserved = False

        def before_send() -> None:
            nonlocal reserved
            self._check(job, deadline)
            self._gate.consume(job.scope, job.context, dispatch, prepared.payload, permit)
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
        with self._lock:
            job = self._get(job_id, scope, context)
            if job.status.state is not JobState.RECEIVED:
                return job.status
            upload = job.upload
            job.status = JobStatus(JobState.EXTRACTING)
        try:
            self._execute(job_id, job, upload, time.monotonic() + _RUN_SECONDS)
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
            with self._lock:
                job.upload = None
                job.status = JobStatus(JobState.CANCELLED, "DELIVERY_UNKNOWN" if job.dispatched else "INTERRUPTED")
            raise
        with self._lock:
            job.upload = None
            if job.cancelled.is_set():
                status = JobStatus(JobState.CANCELLED, status.code if status.code == "DELIVERY_UNKNOWN" else "CANCELLED")
            if status.state is not JobState.SUCCEEDED:
                job.projection, job.fragments, job.computation = None, (), None
            job.status = status
            return status

    def result(self, job_id: str, scope: Scope, context: TrustedContext, *, restore: bool = False) -> LocalAnswer:
        if type(restore) is not bool:
            raise VaultError("INPUT_INVALID")
        with self._lock:
            job = self._get(job_id, scope, context)
            if job.status.state is not JobState.SUCCEEDED or job.policy != self._gate.policy.fingerprint():
                raise VaultError("JOB_UNAVAILABLE")
            projection, fragments, computation = job.projection, job.fragments, job.computation
        rights = RIGHTS | Permission.RESTORE if restore else RIGHTS
        self._gate.authorize(scope, context, rights)
        local = None
        if restore:
            text = self._vault.restore_fragments(scope, context, projection, fragments)
            if computation is not None:
                rights |= Permission.COMPUTE
                local = self._compute.restore(scope, context, computation)
        else:
            text = "".join(node.text if type(node) is Text else "[REF]" for node in fragments)
        self._gate.authorize(scope, context, rights)
        self._check(job, job.expires)
        return LocalAnswer(text, local)
