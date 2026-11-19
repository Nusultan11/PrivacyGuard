"""Bounded, sequential local processing of an ordered document manifest."""

import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path
from threading import Event, Lock
from uuid import UUID, uuid5

from .computation import ComputationRef, Operation, SecureComputation, TableSpec
from .document_ir import MAX_INPUT, DocumentFormat, DocumentIR, ElementType, IngestionError, Issue
from .ingestion import ParserSandbox, analyze_document, ingest_document
from .policies import Action, PolicyEngine, Profile
from .vault import Permission, Scope, TrustedContext, Vault, VaultError, _authorize


MAX_BATCH_RECORDS = 100_000


class RecordLayout(StrEnum):
    PDF_PAGE = "pdf_page"
    PDF_BLOCK = "pdf_block"
    DOCX_PARAGRAPH = "docx_paragraph"
    DOCX_TABLE_ROW = "docx_table_row"
    CSV_ROW = "csv_row"
    XLSX_ROW = "xlsx_row"


_FORMATS = {
    RecordLayout.PDF_PAGE: DocumentFormat.PDF,
    RecordLayout.PDF_BLOCK: DocumentFormat.PDF,
    RecordLayout.DOCX_PARAGRAPH: DocumentFormat.DOCX,
    RecordLayout.DOCX_TABLE_ROW: DocumentFormat.DOCX,
    RecordLayout.CSV_ROW: DocumentFormat.CSV,
    RecordLayout.XLSX_ROW: DocumentFormat.XLSX,
}


def partition_document_id(batch_id: UUID, start: int) -> UUID:
    """Derive a stable document identity for authorization and retry of one partition."""
    if type(batch_id) is not UUID or type(start) is not int or not 0 <= start < MAX_BATCH_RECORDS:
        raise ValueError("BATCH_MANIFEST_INVALID")
    return uuid5(batch_id, f"privacyguard-local-partition-v1:{start}")


@dataclass(frozen=True, slots=True)
class BatchComputation:
    table: TableSpec = field(repr=False)
    operation: Operation


@dataclass(frozen=True, slots=True)
class BatchPart:
    start: int
    records: int
    source: Path = field(repr=False)
    layout: RecordLayout
    scope: Scope = field(repr=False)
    context: TrustedContext = field(repr=False)
    first_row_header: bool = False
    encoding: str | None = None
    delimiter: str | None = None
    computation: BatchComputation | None = field(default=None, repr=False)


@dataclass(frozen=True, slots=True)
class BatchReceipt:
    start: int
    records: int
    code: str | None = None
    projection_id: str | None = field(default=None, repr=False)
    computation: ComputationRef | None = field(default=None, repr=False)


@dataclass(frozen=True, slots=True)
class BatchSummary:
    expected: int
    processed: int
    rejected: int
    stop_code: str | None = None

    @property
    def accepted(self) -> int:
        return self.processed + self.rejected

    @property
    def unprocessed(self) -> int:
        return self.expected - self.accepted

    @property
    def complete(self) -> bool:
        return self.stop_code is None and self.processed == self.expected


class _Stopped(Exception):
    pass


def _count(document: DocumentIR, layout: RecordLayout) -> int:
    if layout is RecordLayout.PDF_BLOCK:
        return sum(item.element_type is ElementType.PDF_BLOCK for item in document.elements)
    if layout is RecordLayout.DOCX_PARAGRAPH:
        return sum(
            len(item.locator.path) == 4 and item.locator.path[1] == "body"
            and item.element_type in (ElementType.WORD_PARAGRAPH, ElementType.WORD_HEADING)
            for item in document.elements
        )
    if layout is RecordLayout.PDF_PAGE:
        return sum(item.kind == "page" for item in document.coverage.inventory)
    return sum(item.kind == "row" for item in document.coverage.inventory)


class LocalBatch:
    """Consumes one trusted manifest partition at a time through the isolated parser and Vault."""

    def __init__(self, vault: Vault, sandbox: ParserSandbox, *, profile: Profile = Profile.STRICT) -> None:
        if type(profile) is not Profile:
            raise ValueError("POLICY_CONFIG_INVALID")
        self._vault = vault
        self._sandbox = sandbox
        self._profile = profile
        self._engine = PolicyEngine()
        self._lock = Lock()

    def _process(self, part: BatchPart, document_id: UUID, checkpoint: Callable[[], None]) -> BatchReceipt:
        with self._vault._store.transaction() as tx:
            rights = Permission.TOKENIZE
            if part.computation is not None:
                rights |= Permission.COMPUTE
            _authorize(tx, part.scope, part.context, rights)
        checkpoint()
        try:
            with part.source.open("rb") as stream:
                blob = stream.read(MAX_INPUT + 1)
        except OSError:
            raise VaultError("SOURCE_UNAVAILABLE") from None
        checkpoint()
        document = ingest_document(
            blob, _FORMATS[part.layout], sandbox=self._sandbox, document_id=document_id,
            document_version=part.scope.document_version, first_row_header=part.first_row_header,
            encoding=part.encoding, delimiter=part.delimiter,
        )
        checkpoint()
        if not document.complete:
            raise VaultError("COVERAGE_INCOMPLETE")
        if _count(document, part.layout) != part.records:
            raise VaultError("RECORD_COUNT_MISMATCH")
        analysis = analyze_document(document, profile=self._profile, access_granted=True,
                                    engine=self._engine, checkpoint=checkpoint)
        if analysis.action is Action.BLOCK:
            raise VaultError("POLICY_BLOCKED")
        checkpoint()
        projection = self._vault.tokenize(part.scope, part.context, analysis)
        result = None
        if part.computation is not None:
            checkpoint()
            plan = part.computation
            compute = SecureComputation(self._vault)
            table = compute.register(part.scope, part.context, document, projection.projection_id, plan.table)
            checkpoint()
            request = compute.issue(part.scope, part.context, table, plan.operation)
            result = compute.execute(part.scope, part.context, request)
        return BatchReceipt(part.start, part.records, projection_id=projection.projection_id, computation=result)

    def run(
        self, batch_id: UUID, expected_records: int, parts: Iterable[BatchPart],
        receive: Callable[[BatchReceipt], None], *, timeout: float, cancelled: Event | None = None,
    ) -> BatchSummary:
        """Deliver local receipts in order. An interrupted partition remains unprocessed."""
        if (
            type(batch_id) is not UUID or type(expected_records) is not int
            or not 1 <= expected_records <= MAX_BATCH_RECORDS or not callable(receive)
            or type(timeout) not in (float, int) or not 0 < timeout <= 86_400
        ):
            raise ValueError("BATCH_CONFIG_INVALID")
        if not self._lock.acquire(blocking=False):
            return BatchSummary(expected_records, 0, 0, "RESOURCE_LIMIT")
        try:
            return self._run(batch_id, expected_records, parts, receive, timeout, cancelled)
        finally:
            self._lock.release()

    def _run(
        self, batch_id: UUID, expected_records: int, parts: Iterable[BatchPart],
        receive: Callable[[BatchReceipt], None], timeout: float, cancelled: Event | None,
    ) -> BatchSummary:
        deadline = time.monotonic() + timeout
        processed = rejected = 0

        def checkpoint():
            if cancelled is not None and cancelled.is_set():
                raise _Stopped("BATCH_CANCELLED")
            if time.monotonic() >= deadline:
                raise _Stopped("BATCH_TIMEOUT")

        try:
            checkpoint()
            iterator = iter(parts)
            while True:
                checkpoint()
                try:
                    part = next(iterator)
                except StopIteration:
                    break
                checkpoint()
                start = processed + rejected
                if (
                    type(part) is not BatchPart or type(part.start) is not int or part.start != start
                    or type(part.records) is not int or not 1 <= part.records <= expected_records - start
                    or not isinstance(part.source, Path) or type(part.layout) is not RecordLayout
                    or type(part.scope) is not Scope or type(part.context) is not TrustedContext
                    or (part.computation is not None and type(part.computation) is not BatchComputation)
                ):
                    raise _Stopped("BATCH_MANIFEST_INVALID")
                document_id = partition_document_id(batch_id, start)
                if part.scope.document_id != str(document_id):
                    raise _Stopped("BATCH_MANIFEST_INVALID")
                try:
                    receipt = self._process(part, document_id, checkpoint)
                except (VaultError, IngestionError) as error:
                    if error.code in ("VAULT_UNAVAILABLE", "VAULT_INTEGRITY", Issue.SANDBOX_UNAVAILABLE):
                        raise _Stopped(str(error.code)) from None
                    receipt = BatchReceipt(start, part.records, str(error.code))
                checkpoint()
                try:
                    receive(receipt)
                except OSError:
                    raise _Stopped("RECEIPT_UNAVAILABLE") from None
                if receipt.code is None:
                    processed += part.records
                else:
                    rejected += part.records
        except _Stopped as error:
            return BatchSummary(expected_records, processed, rejected, str(error))
        except MemoryError:
            return BatchSummary(expected_records, processed, rejected, "RESOURCE_LIMIT")
        return BatchSummary(expected_records, processed, rejected,
                            "BATCH_MANIFEST_SHORT" if processed + rejected != expected_records else None)
