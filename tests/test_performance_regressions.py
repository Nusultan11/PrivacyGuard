"""Regression tests for runtime performance optimizations and bounded resource guarantees."""

import hashlib
from dataclasses import replace
from pathlib import Path
from uuid import uuid4

import pytest

from privacyguard import detection, ingestion, vault as vault_module
from privacyguard.app import bulk
from privacyguard.document_ir import (
    CoverageReport, DocumentElement, DocumentFormat, DocumentIR, InventoryItem, Locator, ValueKind, decode_ir,
)
from privacyguard.policies import Action, PolicyEngine, Profile
from privacyguard.segments import Segment
from privacyguard.tokenization import Text, TokenRef
from privacyguard.vault import Permission, Scope, TrustedContext, Vault, VaultAuthority, VaultError
from privacyguard.vault_keys import KeyStore


class _MemKeyStore(KeyStore):
    def __init__(self) -> None:
        self._keys: dict[tuple, bytes] = {}

    def create(self, vault_id, version: int) -> bytes:
        key = hashlib.sha256(f"{vault_id}:{version}".encode()).digest()
        self._keys[(vault_id, version)] = key
        return key

    def load(self, vault_id, version: int) -> bytes:
        return self._keys[(vault_id, version)]


def _make_doc(texts: list[str], fmt: DocumentFormat = DocumentFormat.CSV) -> DocumentIR:
    items = [InventoryItem(("document",), "document"), InventoryItem(("table",), "row")]
    elements = []
    for idx, text in enumerate(texts, 1):
        path = ("table", f"row.{idx}", "cell.1")
        items.append(InventoryItem(path, "value"))
        elements.append(DocumentElement(Locator(path), ValueKind.TEXT, Segment(f"d:1:{idx}", text)))
    done = frozenset(item.path for item in items)
    return DocumentIR("d", 1, fmt, CoverageReport(tuple(items), done, ()), tuple(elements))


def test_default_policy_engine_cached_and_invalidated_on_model_swap(monkeypatch):
    """analyze_document reuses the default PolicyEngine while packaged_model() is unchanged,
    and rebuilds it when packaged_model is replaced (e.g. --candidate or tests)."""
    calls = []
    real_detector = detection.Detector

    def counting_detector(*args, **kwargs):
        calls.append(1)
        return real_detector(*args, **kwargs)

    monkeypatch.setattr(ingestion, "_DEFAULT_ENGINE", None)
    monkeypatch.setattr(ingestion, "_DEFAULT_ENGINE_KEY", None)
    monkeypatch.setattr(detection, "Detector", counting_detector)
    monkeypatch.setattr(detection, "packaged_model", lambda: None)

    doc = _make_doc(["plain text"])
    a1 = ingestion.analyze_document(doc, access_granted=True, profile=Profile.FINANCIAL_ANALYSIS)
    a2 = ingestion.analyze_document(doc, access_granted=True, profile=Profile.FINANCIAL_ANALYSIS)
    assert len(calls) == 1
    assert a1.action is Action.ALLOW and a2.action is Action.ALLOW

    # Swapping packaged_model provider must invalidate the cache.
    monkeypatch.setattr(detection, "packaged_model", lambda: ())
    ingestion.analyze_document(doc, access_granted=True, profile=Profile.FINANCIAL_ANALYSIS)
    assert len(calls) == 2


def test_cross_chunk_element_reuse_preserves_segment_ids_and_findings(monkeypatch):
    """Repeated elements across >1,024-element chunks reuse cached PolicyDecision with exact
    per-element segment_ids and findings."""
    monkeypatch.setattr(ingestion, "_DEFAULT_ENGINE", None)
    monkeypatch.setattr(ingestion, "_DEFAULT_ENGINE_KEY", None)
    monkeypatch.setattr(detection, "packaged_model", lambda: None)

    # 1,200 elements span 2 chunks (_CHUNK_ELEMENTS = 1024); values repeat across chunks.
    texts = ["user1@example.kz" if i % 2 == 0 else "visible" for i in range(1200)]
    doc = _make_doc(texts)
    cached_res = ingestion.analyze_document(doc, access_granted=True, profile=Profile.FINANCIAL_ANALYSIS)
    uncached_res = ingestion.analyze_document(
        doc, access_granted=True, profile=Profile.FINANCIAL_ANALYSIS,
        engine=PolicyEngine(detection.Detector(ner_model=None)),
    )
    assert len(cached_res.decisions) == len(uncached_res.decisions) == 1200
    for (p1, d1), (p2, d2) in zip(cached_res.decisions, uncached_res.decisions, strict=True):
        assert p1 == p2
        assert d1.action == d2.action
        assert d1.report.segment_id == d2.report.segment_id
        assert d1.spans == d2.spans


def test_decode_ir_path_cache_accepts_valid_and_rejects_malformed():
    """Cached path component validation in decode_ir accepts repeated valid paths and still
    fails closed on any malformed path component (SR-03)."""
    inv = [[["document"], "document"], [["table"], "row"]]
    records = []
    pos = 0
    for i in range(1, 51):
        path = ["table", f"row.{i}", "cell.1"]
        val = f"v{i}"
        inv.append([path, "value"])
        records.append([path, "text", val, val, None, [pos, pos + len(val)], [], False])
        pos += len(val) + 1
    processed = [p for p, _ in inv]
    doc = decode_ir([inv, processed, [], records], "doc1", 1, DocumentFormat.CSV)
    assert len(doc.elements) == 50

    bad_inv = list(inv) + [[["table", "row.1", "INVALID_PART"], "value"]]
    bad_proc = list(processed) + [["table", "row.1", "INVALID_PART"]]
    with pytest.raises(ValueError):
        decode_ir([bad_inv, bad_proc, [], records], "doc1", 1, DocumentFormat.CSV)


def test_vault_batched_materialize_and_multi_chunk_restore(tmp_path):
    """Batched _materialize (executemany + in-tx lookup cache) and chunked _render (>500 refs)
    preserve exact round-trip restoration and fail closed on missing/tampered refs (SR-08, SR-14)."""
    keys = _MemKeyStore()
    authority, data = tmp_path / "authority.db", tmp_path / "data.db"
    ctrl = VaultAuthority(authority, data, keys)
    ctrl.initialize()
    v = Vault(authority, data, keys)

    # 620 distinct emails + 100 repeats -> exercises >500-item chunked IN(...) restore and dedup cache.
    texts = [f"user{i}@example.kz" for i in range(620)] + [f"user{i}@example.kz" for i in range(100)]
    doc = _make_doc(texts)
    scope = Scope("local", "owner", uuid4().hex, doc.document_id, doc.document_version)
    epoch = ctrl.enroll(scope, Permission.TOKENIZE | Permission.RESTORE, expires_at=2**32)
    ctx = TrustedContext("local", "owner", scope.session_id, epoch)
    engine = PolicyEngine(detection.Detector(ner_model=None))
    analysis = ingestion.analyze_document(doc, access_granted=True, profile=Profile.FINANCIAL_ANALYSIS, engine=engine)

    proj = v.tokenize(scope, ctx, analysis)
    restored = v.restore_document(scope, ctx, proj.projection_id)
    assert [e.text for e in restored.elements] == texts

    # Also exercise restore_fragments across all 620 distinct refs.
    refs = []
    seen = set()
    for elem in proj.elements:
        for frag in elem.fragments:
            if isinstance(frag, TokenRef) and frag not in seen:
                seen.add(frag)
                refs.append(frag)
    assert len(refs) == 620
    fragments = []
    for ref in refs:
        fragments.extend((ref, Text("\x00")))
    joined = v.restore_fragments(scope, ctx, proj.projection_id, tuple(fragments))
    assert joined.split("\x00")[:-1] == [f"user{i}@example.kz" for i in range(620)]

    # Forged / unknown ref still fails closed with REFERENCE_INVALID.
    forged = TokenRef("00" * 16, "EMAIL_ADDRESS", ValueKind.TEXT)
    with pytest.raises(VaultError, match="REFERENCE_INVALID"):
        v.restore_fragments(scope, ctx, proj.projection_id, (forged,))


def test_bulk_default_workers_bounded():
    """DEFAULT_WORKERS stays bounded to avoid oversubscribing workstation CPU and memory."""
    assert 2 <= bulk.DEFAULT_WORKERS <= 6


def test_a_rule_skipped_by_its_prefilter_has_nothing_to_find():
    """Every prefiltered rule gives the same findings with its conditions removed, also on values cut short."""
    detector = detection.Detector(ner_model=None)
    conditions = dict(min_len=0, min_digits=0, needs_cyrillic=False, needs_latin=False, needs_letter=False,
                      needs_dot_or_colon=False, needs_slash=False, needs_paren=False)
    steps = [step for step in detector._plans["mixed"] if any(getattr(step, name) for name in conditions)]
    values = [
        "::1", "fe80::1", "10.0.0.1", "KZ86125KZT5004100100", "DE89370400440532013000", "4111 1111 1111 1111",
        "1A1zP1eP5QGefi2DMPTfTL5SLmv7DivfNa", "bc1qar0srrr7xfkvy5l643lydnw9re59gtzzwf5mdq", "ИИН 900101300017",
        "+7 701 123 45 67", "(212) 555-0187", "серия 45 08 номер 123456", "дело № 2-1234/2024", "(2024/1234)",
        "Иванов Иван Иванович", "Mr. John Smith", "1 250 000 тенге", "$1,200", "СНИЛС 112-233-445 95",
    ]
    for value in values:
        for text in {value, value[1:], value[:-1], value[:7], value[-7:], f"№ {value}.", value.replace(" ", "\u00a0")}:
            segment = Segment("s", text)
            for step in steps:
                expected = {step.recognizer.name: step.recognizer.supported_entities[0]}
                found, _ = detector._detect(segment, (step,), expected, ())
                assert found == detector._detect(segment, (replace(step, **conditions),), expected, ())[0], (
                    step.recognizer.name, text)
