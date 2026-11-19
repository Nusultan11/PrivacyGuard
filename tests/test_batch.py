"""Batch accounting, fault boundaries and retry through the usual scoped APIs."""

import json
from dataclasses import replace
from decimal import Decimal
from threading import Event
from types import SimpleNamespace
from uuid import uuid4

import pytest

from privacyguard import batch as batch_module, ingestion
from privacyguard._parser_worker import extract
from privacyguard.batch import BatchComputation, BatchPart, LocalBatch, RecordLayout, partition_document_id
from privacyguard.computation import Operation, SecureComputation, TableSpec
from privacyguard.document_ir import DocumentFormat, IngestionError, Issue
from privacyguard.policies import Profile
from privacyguard.vault import Permission, VaultError
from test_vault import ALL, enroll, make_scope, store


@pytest.fixture
def setup(store, tmp_path, monkeypatch):
    def wire(_, header, blob):
        fmt, length, options = json.loads(header)
        assert length == len(blob)
        return json.dumps(["ok", extract(blob, DocumentFormat(fmt), options)]).encode()

    monkeypatch.setattr(ingestion, "parse_isolated", wire)
    authority, vault, _, _ = store
    batch_id = uuid4()
    batch = LocalBatch(vault, ingestion.ParserSandbox("sha256:" + "1" * 64),
                       profile=Profile.FINANCIAL_ANALYSIS)

    def build(start, count, blob=b"contact@example.test,1.125\n", **options):
        scope = replace(make_scope(), document_id=str(partition_document_id(batch_id, start)))
        context = enroll(authority, scope, ALL | Permission.COMPUTE)
        filename = tmp_path / f"part-{start}"
        filename.write_bytes(blob)
        return BatchPart(start, count, filename, RecordLayout.CSV_ROW, scope, context, delimiter=",", **options)

    return batch, batch_id, build, vault


def test_streamed_batch_fails_one_partition_and_retries_stable_projection(setup):
    batch, ident, build, vault = setup
    parts = [build(0, 1), build(1, 2), build(3, 1)]
    receipts = []

    def source():
        for index, part in enumerate(parts):
            assert len(receipts) == index
            yield part

    summary = batch.run(ident, 4, source(), receipts.append, timeout=10)
    assert (summary.accepted, summary.processed, summary.rejected, summary.unprocessed) == (4, 2, 2, 0)
    assert not summary.complete and receipts[1].code == "RECORD_COUNT_MISMATCH"
    assert receipts[1].projection_id is None
    projection = vault.restore_document(parts[0].scope, parts[0].context, receipts[0].projection_id)
    assert projection.elements[0].text == "contact@example.test"
    original_id = receipts[0].projection_id
    retry = []
    assert batch.run(ident, 1, parts[:1], retry.append, timeout=10).complete
    assert retry[0].projection_id == original_id
    parts[0].source.write_bytes(b"new@example.test,1.125\n")
    batch.run(ident, 1, parts[:1], retry.append, timeout=10)
    assert retry[-1].code == "DOCUMENT_VERSION_CONFLICT"


def test_partition_computation_requires_the_existing_restore_policy(setup):
    batch, ident, build, vault = setup
    operation = Operation.SUM
    table = TableSpec((("table", "row.2", "cell.2"), ("table", "row.3", "cell.2")),
                      frozenset({operation}), release_approved=True)
    part = build(0, 2, b"Email,Amount\na@example.test,1.125\nb@example.test,2.1300\n",
                 first_row_header=True, computation=BatchComputation(table, operation))
    receipts = []
    summary = batch.run(ident, 2, [part], receipts.append, timeout=10)
    assert summary.complete
    result = SecureComputation(vault).restore(part.scope, part.context, receipts[0].computation)
    assert result.value == Decimal("3.2550")


def test_batch_instance_rejects_overlap_and_can_retry_failed_receipt(setup):
    batch, ident, build, _ = setup
    part = build(0, 1)
    receipts = []

    def unavailable(receipt):
        overlap = batch.run(ident, 1, [part], receipts.append, timeout=10)
        assert (overlap.stop_code, overlap.unprocessed) == ("RESOURCE_LIMIT", 1)
        receipts.append(receipt)
        raise OSError("synthetic disk failure")

    failed = batch.run(ident, 1, [part], unavailable, timeout=10)
    assert (failed.stop_code, failed.unprocessed) == ("RECEIPT_UNAVAILABLE", 1)
    assert batch.run(ident, 1, [part], receipts.append, timeout=10).complete
    assert receipts[0] == receipts[1]


@pytest.mark.parametrize(("failure", "stop_code"), [
    (MemoryError(), "RESOURCE_LIMIT"),
    (VaultError("VAULT_UNAVAILABLE"), "VAULT_UNAVAILABLE"),
    (IngestionError(Issue.SANDBOX_UNAVAILABLE), Issue.SANDBOX_UNAVAILABLE),
])
def test_batch_stops_without_acknowledging_unfinished_records(setup, monkeypatch, failure, stop_code):
    batch, ident, build, _ = setup
    part = build(0, 1)

    def fail(*_):
        raise failure

    monkeypatch.setattr(batch, "_process", fail)
    receipts = []
    summary = batch.run(ident, 10, [part], receipts.append, timeout=10)
    assert (summary.stop_code, summary.accepted, summary.unprocessed, receipts) == (stop_code, 0, 10, [])


def test_manifest_gap_duplicate_cancellation_and_short_input(setup, monkeypatch):
    batch, ident, build, _ = setup
    part = build(0, 1)
    receipts = []
    assert batch.run(ident, 2, [], receipts.append, timeout=10).stop_code == "BATCH_MANIFEST_SHORT"
    assert batch.run(ident, 2, [None], receipts.append, timeout=10).stop_code == "BATCH_MANIFEST_INVALID"
    repeated = batch.run(ident, 2, [part, part], receipts.append, timeout=10)
    assert (repeated.processed, repeated.unprocessed, repeated.stop_code) == (1, 1, "BATCH_MANIFEST_INVALID")
    stopped = Event()
    stopped.set()

    def unread():
        pytest.fail("consumed a partition after cancel")
        yield part

    assert batch.run(ident, 2, unread(), receipts.append, timeout=10, cancelled=stopped).stop_code == "BATCH_CANCELLED"
    clock = iter((100, 102))
    monkeypatch.setattr(batch_module, "time", SimpleNamespace(monotonic=lambda: next(clock)))
    assert batch.run(ident, 2, [], receipts.append, timeout=1).stop_code == "BATCH_TIMEOUT"
