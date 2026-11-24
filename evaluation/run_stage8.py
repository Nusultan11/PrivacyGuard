"""Synthetic load runner. Run with the project test dependencies and psutil."""

import argparse
import json
import os
import platform
import sqlite3
import sys
import tempfile
import time
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, contextmanager
from decimal import Decimal
from importlib.metadata import PackageNotFoundError, version
from io import BytesIO
from math import ceil
from pathlib import Path
from threading import Event
from unittest.mock import patch
from uuid import UUID, uuid5
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

import psutil
import pymupdf

from privacyguard import ingestion
from privacyguard._llm_protocol import mock_response
from privacyguard._parser_worker import extract
from privacyguard.computation import Operation, SecureComputation, TableSpec
from privacyguard.document_ir import DocumentFormat, IngestionError
from privacyguard.llm_gate import GatewayPolicy, SecurityGate
from privacyguard.llm_gateway import JobState, LLMGateway, ProviderGateway, Upload
from privacyguard.policies import Action, PolicyEngine, Profile
from privacyguard.vault import Permission, Scope, TrustedContext, Vault, VaultAuthority, VaultError


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))
from conftest import R, S, W, make_package, relationships
sys.path.pop(0)

NAMESPACE = UUID("34d2e119-ef70-4f19-b698-c60d591d9a01")
DUMMY_IMAGE = "sha256:" + "1" * 64
PARTITION = {"pdf": 100, "docx": 2000, "xlsx": 5000, "csv": 5000, "gateway": 250}
RIGHTS = Permission.TOKENIZE | Permission.RESTORE | Permission.COMPUTE | Permission.EGRESS
QUESTION = "Summarize the document"


def dependency_versions(*names: str) -> dict[str, str]:
    versions = {name: version(name) for name in names}
    try:
        versions["pymupdf-lite"] = version("pymupdf-lite")
    except PackageNotFoundError:
        versions["PyMuPDF"] = version("PyMuPDF")
    return versions


def email(index):
    return f"record-{index:06}@example.test"


def amount(index):
    return f"{index}.125"


def package(*args):
    # Normalize OOXML ZIP metadata so identical logical inputs yield identical bytes.
    with ZipFile(BytesIO(make_package(*args))) as source:
        stream = BytesIO()
        with ZipFile(stream, "w", ZIP_DEFLATED) as output:
            for key in source.namelist():
                output.writestr(ZipInfo(key), source.read(key), compress_type=ZIP_DEFLATED)
    return stream.getvalue()


def fixture(kind, start, count, *, dense_pdf=False):
    indices = range(start, start + count)
    if kind == "csv":
        return "".join(f"{email(i)},{amount(i)}\n" for i in indices).encode()
    if kind in ("docx", "gateway"):
        name = "word/document.xml"
        paragraphs = "".join(f"<w:p><w:r><w:t>{email(i)}</w:t></w:r></w:p>" for i in indices)
        return package({name: f'<w:document xmlns:w="{W}"><w:body>{paragraphs}</w:body></w:document>'},
                       {name: "wordprocessingml.document.main+xml"}, name)
    if kind == "xlsx":
        name, sheet = "xl/workbook.xml", "xl/worksheets/sheet1.xml"
        rows = "".join(f'<row r="{row}"><c r="A{row}" t="inlineStr"><is><t>{email(i)}</t></is></c>'
                       f'<c r="B{row}"><v>{amount(i)}</v></c></row>'
                       for row, i in enumerate(indices, 1))
        return package({
            name: f'<workbook xmlns="{S}" xmlns:r="{R}"><sheets>'
                  '<sheet name="Synthetic" sheetId="1" r:id="rId1"/></sheets></workbook>',
            "xl/_rels/workbook.xml.rels": relationships(("rId1", "worksheet", "worksheets/sheet1.xml", "")),
            sheet: f'<worksheet xmlns="{S}"><sheetData>{rows}</sheetData></worksheet>',
        }, {name: "spreadsheetml.sheet.main+xml", sheet: "spreadsheetml.worksheet+xml"}, name)
    with pymupdf.open() as pdf:
        per_page = 20 if dense_pdf else 1
        for offset in range(0, count, per_page):
            page = pdf.new_page()
            for line in range(min(per_page, count - offset)):
                page.insert_text((72, 80 + 32 * line), email(start + offset + line))
        return pdf.tobytes(no_new_id=True, deflate=True)


class MemoryKeys:
    def __init__(self):
        self.values = {}

    def create(self, vault_id, version):
        return self.values.setdefault((vault_id, version), os.urandom(32))

    def load(self, vault_id, version):
        return self.values[vault_id, version]


class Metrics:
    def __init__(self, directory):
        self.directory = directory
        self.proc = psutil.Process()
        self.spans = defaultdict(list)
        self.peak_rss = self.peak_disk = self.peak_auxiliary = 0
        self.stop = Event()

    def sample(self):
        while not self.stop.is_set():
            self.peak_rss = max(self.peak_rss, self.proc.memory_info().rss)
            files = {p.name: p for p in self.directory.iterdir()}
            sizes = {}
            for name, path in files.items():
                try:
                    sizes[name] = path.stat().st_size
                except FileNotFoundError:
                    pass
            self.peak_disk = max(self.peak_disk, sum(sizes.values()))
            self.peak_auxiliary = max(self.peak_auxiliary, sum(
                size for name, size in sizes.items() if name not in {"authority.db", "data.db"}
            ))
            self.stop.wait(0.02)

    @contextmanager
    def measure(self, phase, records):
        start = time.perf_counter()
        cpu = time.thread_time()
        try:
            yield
        finally:
            self.spans[phase].append((time.perf_counter() - start, time.thread_time() - cpu, records))

    def summary(self):
        result = {}
        for phase, spans in sorted(self.spans.items()):
            delays = sorted(row[0] for row in spans)
            seconds = sum(delays)
            result[phase] = dict(samples=len(spans), seconds=seconds,
                                 records_per_second=sum(row[2] for row in spans) / seconds,
                                 p50_seconds=delays[ceil(len(delays) * .50) - 1],
                                 p95_seconds=delays[ceil(len(delays) * .95) - 1],
                                 thread_cpu_seconds=sum(row[1] for row in spans))
        return result


def synthetic_parse(_sandbox, header, blob):
    raw_format, length, options = json.loads(header)
    assert length == len(blob)
    return json.dumps(["ok", extract(blob, DocumentFormat(raw_format), options)],
                      separators=(",", ":"), ensure_ascii=False).encode()


def synthetic_exchange(self, payload, deadline, before_send):
    before_send()
    assert b"@example.test" not in payload and b"record-" not in payload
    return mock_response(payload)


def enroll(control, kind, start, *, document_id=None):
    ident = str(document_id or uuid5(NAMESPACE, f"{kind}:{start}"))
    scope = Scope("synthetic-tenant", "synthetic-owner", "synthetic-session", ident, 1)
    epoch = control.enroll(scope, RIGHTS, expires_at=int(time.time()) + 3600)
    return scope, TrustedContext(scope.tenant_id, scope.owner_user_id, scope.session_id, epoch)


def verify_document(document, start, count, blob):
    assert document.complete
    tabular = document.format in (DocumentFormat.CSV, DocumentFormat.XLSX)
    expected = (value for index in range(start, start + count)
                for value in ((email(index), amount(index)) if tabular else (email(index),)))
    elements = (element for element in document.elements if (
        element.locator.path[-1].startswith(("cell.", "block."))
        or element.locator.path[-1] == "paragraph"
    ))
    for index, (element, value) in enumerate(zip(elements, expected, strict=True)):
        locator = element.locator
        assert element.segment.text == value
        if document.format is DocumentFormat.CSV:
            left, right = locator.source_range
            assert blob[left:right].decode() == value
            assert locator.path == ("table", f"row.{index // 2 + 1}", f"cell.{index % 2 + 1}")
        elif document.format is DocumentFormat.XLSX:
            assert locator.path[-2:] == (f"row.{index // 2 + 1}", f"cell.{index % 2 + 1}")
            if index % 2:
                assert element.lexical == value and element.decimal == Decimal(value)
        elif document.format is DocumentFormat.PDF:
            assert locator.path[0] == f"page.{index + 1}" and locator.bbox is not None
        else:
            assert locator.path[-1] == "paragraph"


def local_partition(metrics, vault, scope, context, sandbox, engine, kind, start, count, blob):
    with metrics.measure("extract", count):
        document = ingestion.ingest_document(blob, kind, sandbox=sandbox, document_id=UUID(scope.document_id),
                                             delimiter="," if kind == "csv" else None)
    verify_document(document, start, count, blob)
    with metrics.measure("detect_policy", count):
        analysis = ingestion.analyze_document(document, access_granted=True, engine=engine,
                                              profile=Profile.FINANCIAL_ANALYSIS)
    assert analysis.action is Action.TOKENIZE
    with metrics.measure("tokenize", count):
        projection = vault.tokenize(scope, context, analysis)
    with metrics.measure("restore", count):
        restored = vault.restore_document(scope, context, projection.projection_id)
    for clear, original in zip(restored.elements, document.elements, strict=True):
        assert (clear.text, clear.locator, clear.value_kind) == (
            original.segment.text, original.locator, original.kind
        )
    if kind in ("csv", "xlsx"):
        operation = Operation.SUM
        paths = tuple(element.locator.path for element in document.elements
                      if element.locator.path[-1] == "cell.2")
        compute = SecureComputation(vault)
        with metrics.measure("compute_register", count):
            table = compute.register(scope, context, document, projection.projection_id,
                                     TableSpec(paths, frozenset({operation}), release_approved=True))
        with metrics.measure("compute_execute_restore", count):
            request = compute.issue(scope, context, table, operation)
            result = compute.restore(scope, context, compute.execute(scope, context, request))
        assert result.value == Decimal(sum(range(start, start + count))) + Decimal(".125") * count


def batch_scenario(args, directory, metrics, control, vault, sandbox, outcomes):
    from privacyguard.batch import BatchComputation, BatchPart, LocalBatch, RecordLayout, partition_document_id

    kind = args.scenario
    width = 1000 if kind == "pdf" else PARTITION[kind]
    layout = {"csv": RecordLayout.CSV_ROW, "xlsx": RecordLayout.XLSX_ROW,
              "pdf": RecordLayout.PDF_BLOCK, "docx": RecordLayout.DOCX_PARAGRAPH}[kind]
    processor = LocalBatch(vault, sandbox, profile=Profile.FINANCIAL_ANALYSIS)
    source = directory / "synthetic-part"
    input_bytes = 0
    current = None

    def parts():
        nonlocal current, input_bytes
        for start in range(0, args.records, width):
            count = min(width, args.records - start)
            blob = fixture(kind, start, count, dense_pdf=True)
            source.write_bytes(blob)
            input_bytes += len(blob)
            scope, context = enroll(control, kind, start, document_id=partition_document_id(NAMESPACE, start))
            plan = None
            if kind in ("csv", "xlsx"):
                prefix = ("table",) if kind == "csv" else ("workbook", "sheet.1")
                paths = tuple((*prefix, f"row.{row}", "cell.2") for row in range(1, count + 1))
                operation = Operation.SUM
                plan = BatchComputation(TableSpec(paths, frozenset({operation}), release_approved=True), operation)
            current = BatchPart(start, count, source, layout, scope, context, computation=plan,
                                delimiter="," if kind == "csv" else None)
            yield current

    def receive(receipt):
        if receipt.code is not None:
            outcomes[receipt.code] += receipt.records
            return
        with metrics.measure("batch_restore", receipt.records):
            restored = vault.restore_document(current.scope, current.context, receipt.projection_id)
        records = (element for element in restored.elements if (
            element.locator.path[-1].startswith(("cell.", "block."))
            or element.locator.path[-1] == "paragraph"
        ))
        indices = range(receipt.start, receipt.start + receipt.records)
        for offset, index in enumerate(indices):
            restored_email = next(records)
            assert restored_email.text == email(index)
            if kind == "pdf":
                assert restored_email.locator.path[0] == f"page.{offset // 20 + 1}"
                assert restored_email.locator.bbox is not None
            if current.computation is not None:
                assert next(records).text == amount(index)
        assert next(records, None) is None
        if current.computation is not None:
            result = SecureComputation(vault).restore(current.scope, current.context, receipt.computation)
            assert result.value == Decimal(sum(indices)) + Decimal(".125") * receipt.records
        outcomes["processed"] += receipt.records

    process_part = processor._process

    def measured_part(part, *args):
        with metrics.measure("batch_partition", part.records):
            return process_part(part, *args)

    with patch.object(processor, "_process", measured_part):
        summary = processor.run(NAMESPACE, args.records, parts(), receive, timeout=args.timeout)
    return dict(input_bytes=input_bytes, outcomes=dict(outcomes), unprocessed=summary.unprocessed,
                accepted=summary.accepted, rejected=summary.rejected, stop_code=summary.stop_code,
                batch_complete=summary.complete, partition=width)


def scenario(args, directory, metrics, outcome):
    control = VaultAuthority(directory / "authority.db", directory / "data.db", keys := MemoryKeys())
    control.initialize()
    vault = Vault(directory / "authority.db", directory / "data.db", keys)
    sandbox = (ingestion.WindowsSandbox(Path(args.runtime)) if args.runtime
               else ingestion.ParserSandbox(args.parser_image or DUMMY_IMAGE))
    if args.batch:
        return batch_scenario(args, directory, metrics, control, vault, sandbox, outcome)
    gateway = LLMGateway(vault, sandbox, ProviderGateway(args.provider_image or DUMMY_IMAGE),
                         GatewayPolicy(profile=Profile.BASIC_PII))
    engine = PolicyEngine()
    size = 0
    kind = args.scenario
    width = PARTITION[kind]
    pending = []
    deadline = time.monotonic() + args.timeout
    stop_code = None
    with ThreadPoolExecutor(max_workers=args.parallel) as workers:
        def process(entry):
            start, count, scope, context, job = entry
            try:
                with metrics.measure("gateway_run", count):
                    status = gateway.run(job, scope, context)
                if status.state is not JobState.SUCCEEDED:
                    return count, status.code or status.state
                with metrics.measure("gateway_restore", count):
                    answer = gateway.result(job, scope, context, restore=True)
                assert email(start) in answer.text
                assert gateway.run(job, scope, context).state is JobState.SUCCEEDED
                return count, "processed"
            except (VaultError, IngestionError) as error:
                return count, str(error.code)

        for start in range(0, args.records, width):
            if time.monotonic() >= deadline:
                stop_code = "BENCHMARK_TIMEOUT"
                break
            count = min(width, args.records - start)
            blob = fixture(kind, start, count)
            size += len(blob)
            try:
                scope, context = enroll(control, kind, start)
                if kind == "gateway":
                    job = uuid5(NAMESPACE, f"job:{start}").hex
                    with metrics.measure("gateway_submit", count):
                        gateway.submit(job, scope, context, Upload(blob, DocumentFormat.DOCX, QUESTION))
                    pending.append((start, count, scope, context, job))
                else:
                    local_partition(metrics, vault, scope, context, sandbox, engine, kind, start, count, blob)
                    outcome["processed"] += count
            except (VaultError, IngestionError) as error:
                outcome[str(error.code)] += count
            if len(pending) == args.parallel or pending and start + count == args.records:
                for rows, result in workers.map(process, pending):
                    outcome[result] += rows
                pending.clear()
    accepted = outcome.total()
    return dict(input_bytes=size, outcomes=dict(outcome), unprocessed=args.records - accepted,
                accepted=accepted, rejected=accepted - outcome["processed"], stop_code=stop_code)


def time_gate(metrics, method):
    def timed(*args, **kwargs):
        with metrics.measure(f"gate_{method.__name__}", 1):
            return method(*args, **kwargs)
    return timed


def main():
    if not __debug__:
        raise SystemExit("Enable assertions for the integrity oracle.")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("scenario", choices=PARTITION)
    parser.add_argument("records", type=int, choices=(1000, 10000, 100000))
    parser.add_argument("--parser-image")
    parser.add_argument("--provider-image")
    parser.add_argument("--runtime", help="Installed PrivacyGuard runtime for the Windows AppContainer worker")
    parser.add_argument("--batch", action="store_true", help="Use LocalBatch and verify recovered records")
    parser.add_argument("--parallel", type=int, choices=range(1, 5), default=2)
    parser.add_argument("--timeout", type=int, default=1800, help="Scenario deadline in seconds")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if not 1 <= args.timeout <= 86_400:
        parser.error("Timeout must be between 1 and 86400 seconds")
    if args.batch and args.scenario == "gateway":
        parser.error("LocalBatch has no provider route")
    if (args.scenario == "gateway" and args.parser_image and not args.provider_image
            or args.provider_image and not args.parser_image):
        parser.error("Isolated gateway scenario requires both image IDs")
    dependencies = dependency_versions("presidio-analyzer", "cryptography", "regex", "psutil", "defusedxml")
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="pg-stage8-") as name:
        directory = Path(name)
        metrics = Metrics(directory)
        before_io = metrics.proc.io_counters()
        before_cpu = time.process_time()
        start = time.perf_counter()
        report = {}
        outcomes = Counter()
        failure = None
        with ThreadPoolExecutor(max_workers=1) as sampler, ExitStack() as stack:
            sampling = sampler.submit(metrics.sample)
            if not args.parser_image and not args.runtime:
                stack.enter_context(patch.object(ingestion, "parse_isolated", synthetic_parse))
            if not args.provider_image:
                stack.enter_context(patch.object(ProviderGateway, "_exchange", synthetic_exchange))
            if args.scenario == "gateway":
                for phase in ("issue", "consume"):
                    stack.enter_context(patch.object(SecurityGate, phase, time_gate(metrics, getattr(SecurityGate, phase))))
            try:
                report.update(scenario(args, directory, metrics, outcomes))
            except BaseException as error:
                failure = error
                observed = outcomes.total()
                report.update(outcomes=dict(outcomes), accepted=observed,
                              rejected=observed - outcomes["processed"], unprocessed=args.records - observed)
            finally:
                metrics.stop.set()
                sampling.result()
        elapsed = time.perf_counter() - start
        after_io = metrics.proc.io_counters()
        report.update(
            scenario=args.scenario, records=args.records, batch=args.batch,
            partition=report.get("partition", PARTITION[args.scenario]),
            parallel=args.parallel if args.scenario == "gateway" else 1, timeout_seconds=args.timeout,
            parser="docker" if args.parser_image else "appcontainer" if args.runtime else "in_process_synthetic",
            parser_image=args.parser_image, provider_image=args.provider_image,
            wall_seconds=elapsed, process_cpu_seconds=time.process_time() - before_cpu,
            processed_records_per_second=outcomes["processed"] / elapsed,
            rejection_rate=report["rejected"] / args.records,
            process_io={field: getattr(after_io, field) - getattr(before_io, field)
                        for field in before_io._fields},
            sampled_host_peak_rss_bytes=metrics.peak_rss, sampled_workspace_peak_bytes=metrics.peak_disk,
            sampled_auxiliary_peak_bytes=metrics.peak_auxiliary, sampling_interval_seconds=.02,
            phases=metrics.summary(), run_failure=None if failure is None else type(failure).__name__,
            environment=dict(os=platform.platform(), cpu=platform.processor(), python=sys.version,
                             sqlite=sqlite3.sqlite_version,
                             logical_cpus=os.cpu_count(), ram_bytes=psutil.virtual_memory().total,
                             dependencies=dependencies),
        )
        args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
        if failure is not None:
            raise failure
        return int(bool(report["rejected"] or report["unprocessed"] or report.get("stop_code")))


if __name__ == "__main__":
    raise SystemExit(main())
