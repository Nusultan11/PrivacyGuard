"""Regression tests for document-level evaluation contracts in evaluation/doc_quality.py."""

from __future__ import annotations

import json
import sys
from collections import Counter
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "evaluation"))
sys.path.insert(0, str(ROOT / "src"))

import doc_quality as dq  # noqa: E402
from privacyguard.policies import Action, PolicyDecision, PolicyEngine, SpanDecision  # noqa: E402
from privacyguard.detection import DetectionReport, Finding  # noqa: E402


def test_repeat_consistency_separates_all_protected_from_all_missed():
    stats = Counter(
        documents=1,
        docs_with_gold=1,
        docs_zero_leak=0,
        gold=4,
        predicted=2,
        found=2,
        covered=2,
        covered_any=2,
        exact=2,
        correct=2,
        matched_1to1=2,
        words=50,
        repeat_groups=2,
        repeat_all_protected=1,
        repeat_all_missed=1,
        repeat_inconsistent=0,
    )
    bucket = dq._score_bucket(stats, extraction_measured=False)
    assert bucket["repeat_all_protected"] == 1
    assert bucket["repeat_all_missed"] == 1
    assert bucket["repeat_inconsistent"] == 0
    # 1 of 2 repeat groups protected (the all-missed group MUST NOT inflate consistency to 1.0)
    assert bucket["repeat_protection_consistency"] == 0.5
    assert bucket["repeat_all_missed_rate"] == 0.5
    # Unmeasured stages MUST be None, never 0
    assert bucket["stage_breakdown"]["extraction_failures"] is None
    assert bucket["stage_breakdown"]["file_write_failures"] is None
    assert bucket["stage_breakdown"]["output_reextraction_failures"] is None


def test_empty_denominators_return_none_safely():
    bucket = dq._score_bucket(Counter(documents=1, words=0))
    assert bucket["precision"] is None
    assert bucket["recall"] is None
    assert bucket["f1"] is None
    assert bucket["one_to_one_f1"] is None
    assert bucket["exact_f1"] is None
    assert bucket["protected_fully"] is None
    assert bucket["document_leakage_rate"] is None
    assert bucket["fp_per_1k_words"] is None
    assert bucket["repeat_protection_consistency"] is None
    assert bucket["repeat_all_missed_rate"] is None
    assert bucket["precision_ci95"] is None
    assert bucket["recall_ci95"] is None


def test_greedy_one_to_one_detects_fragmented_and_wide_predictions():
    # Two fragmented predictions hitting one gold span
    matched, multi_pred, multi_gold = dq._greedy_one_to_one_overlaps([(0, 20)], [(0, 8), (10, 20)])
    assert matched == 1
    assert multi_pred == 1
    assert multi_gold == 0

    # One wide prediction covering two gold spans
    matched2, multi_pred2, multi_gold2 = dq._greedy_one_to_one_overlaps([(0, 8), (12, 20)], [(0, 20)])
    assert matched2 == 1
    assert multi_pred2 == 0
    assert multi_gold2 == 1


def test_admissibility_rejects_training_incomplete_and_quarantined_datasets():
    base = {
        "id": "demo-ds",
        "role": "training",
        "sha256": "a" * 64,
        "annotation": {"coverage": "complete", "human_verified": True},
    }
    with pytest.raises(SystemExit, match="not admissible"):
        dq._check_dataset_admissibility(base)

    # Diagnostic training allowed only when explicitly opted in, and never independent
    adm = dq._check_dataset_admissibility(base, allow_diagnostic_training=True)
    assert adm["text_level_independent_allowed"] is False
    assert adm["e2e_independent_claim_allowed"] is False
    assert "training_split_diagnostic_only" in adm["disqualifications"]

    incomplete = {**base, "role": "reference", "annotation": {"coverage": "partial", "human_verified": True}}
    with pytest.raises(SystemExit, match="incomplete annotation coverage"):
        dq._check_dataset_admissibility(incomplete)

    quarantined = {**base, "role": "held_out", "quarantined_corrupt_source": True}
    with pytest.raises(SystemExit, match="quarantined"):
        dq._check_dataset_admissibility(quarantined)

    split_item = {**base, "role": "split"}
    with pytest.raises(SystemExit, match="explicit --part"):
        dq._check_dataset_admissibility(split_item)


def test_admissibility_flags_r2_and_reported_before_as_non_independent():
    r2_item = {
        "id": "kk-adilet-r2-20261204",
        "role": "reference",
        "sha256": "b" * 64,
        "annotation": {"coverage": "complete", "human_verified": False, "ai_verified": False, "self_verified": True},
    }
    adm = dq._check_dataset_admissibility(r2_item)
    assert adm["evidence_class"] == "R2"
    assert adm["text_level_independent_allowed"] is False
    assert adm["e2e_independent_claim_allowed"] is False
    assert "r2_self_verified_diagnostic_only" in adm["disqualifications"]
    assert "text_ir_only_not_original_file" in adm["disqualifications"]


def test_compare_receipts_blocks_incompatible_baselines():
    current = [{
        "dataset": "ds-1",
        "sha256": "1" * 64,
        "documents": 20,
        "categories": {
            "ORGANIZATION": {
                "gold": 100, "precision": 0.9, "recall": 0.85, "f1": 0.8743,
                "exact_f1": 0.8, "protected_fully": 0.82, "document_leakage_rate": 0.4,
                "repeat_protection_consistency": 0.75, "residual_mentions": 18,
            }
        },
    }]
    # Legacy v1 receipt without scoring_contract
    legacy_baseline = {
        "tool": "evaluation/doc_quality.py",
        "cohorts": [{
            "dataset": "ds-1",
            "sha256": "1" * 64,
            "documents": 20,
            "categories": {"ORGANIZATION": {"gold": 100, "f1": 0.80}},
        }],
    }
    cmp_legacy = dq.compare_receipts(current, legacy_baseline, allow_incompatible=False)
    assert cmp_legacy["compatible"] is False
    assert cmp_legacy["datasets"]["ds-1"]["deltas"] is None
    assert any("scoring_contract_mismatch" in r for r in cmp_legacy["datasets"]["ds-1"]["incompatible_reasons"])

    # Matching contract but different dataset sha256 or gold support
    mismatch_baseline = {
        "scoring_contract": dq.SCORING_CONTRACT,
        "evaluation_mode": dq.EVALUATION_MODE,
        "cohorts": [{
            "dataset": "ds-1",
            "sha256": "2" * 64,
            "documents": 20,
            "categories": {"ORGANIZATION": {"gold": 99, "f1": 0.80}},
        }],
    }
    cmp_mis = dq.compare_receipts(current, mismatch_baseline, allow_incompatible=False)
    assert cmp_mis["compatible"] is False
    reasons = cmp_mis["datasets"]["ds-1"]["incompatible_reasons"]
    assert any("dataset_sha256_mismatch" in r for r in reasons)
    assert any("gold_support_mismatch" in r for r in reasons)

    # Fully compatible baseline computes deltas cleanly
    good_baseline = {
        "scoring_contract": dq.SCORING_CONTRACT,
        "evaluation_mode": dq.EVALUATION_MODE,
        "cohorts": [{
            "dataset": "ds-1",
            "sha256": "1" * 64,
            "documents": 20,
            "categories": {
                "ORGANIZATION": {
                    "gold": 100, "precision": 0.88, "recall": 0.80, "f1": 0.8381,
                    "exact_f1": 0.75, "protected_fully": 0.78, "document_leakage_rate": 0.5,
                    "repeat_protection_consistency": 0.70, "residual_mentions": 22,
                }
            },
        }],
    }
    cmp_ok = dq.compare_receipts(current, good_baseline)
    assert cmp_ok["compatible"] is True
    assert cmp_ok["datasets"]["ds-1"]["deltas"]["ORGANIZATION"]["residual_mentions"] == -4
    assert cmp_ok["datasets"]["ds-1"]["deltas"]["ORGANIZATION"]["protected_fully"] == 0.04


def test_linking_identity_consistency_detects_over_split_and_over_merge(monkeypatch):
    # Synthetic unit test of evaluate_cohort's linking & UNKNOWN handling using a stubbed loader and analyzer.
    fake_doc = {
        "document_id": "d1",
        "source_group": "g1",
        "domain": "legal",
        "segments": [
            "Acme Corporation signed with Beta Holdings.",
            "Acme Corporation paid Beta Holdings in UnknownRegion.",
        ],
        "spans_by_seg": {
            0: [(0, 16, "ORGANIZATION", "E1"), (29, 42, "ORGANIZATION", "E2")],
            1: [(0, 16, "ORGANIZATION", "E1"), (22, 35, "ORGANIZATION", "E2")],
        },
        "unknown_by_seg": {1: [(39, 52)]},
        "chars": 96,
        "words": 13,
    }
    monkeypatch.setattr(dq, "_load_documents", lambda item, data, part=None: ([fake_doc], {"parse_verified": True}))

    def _mk_span(seg_id, s, e, cat="ORGANIZATION", rule="r1", action=Action.TOKENIZE):
        return SimpleNamespace(
            finding=SimpleNamespace(segment_id=seg_id, start=s, end=e, entity_type=cat, score=0.9, rule_id=rule),
            action=action,
            reasons=("TEST",),
        )

    def fake_analyze(ir, **kwargs):
        decisions = []
        for idx, el in enumerate(ir.elements):
            if idx == 0:
                spans = (
                    _mk_span("s0", 0, 16),
                    _mk_span("s0", 29, 42),
                )
            else:
                spans = (
                    _mk_span("s1", 0, 16),
                    _mk_span("s1", 22, 35),
                    # Prediction inside UNKNOWN region: must be unscored, not an FP
                    _mk_span("s1", 39, 52),
                )
            decisions.append((el.locator.path, SimpleNamespace(spans=spans)))
        return SimpleNamespace(decisions=tuple(decisions))

    monkeypatch.setattr(dq, "analyze_document", fake_analyze)

    item = {
        "id": "unit-ref",
        "language": "en",
        "domain": "legal",
        "role": "reference",
        "sha256": "c" * 64,
        "annotation": {"coverage": "complete", "human_verified": True},
    }
    res = dq.evaluate_cohort(item, b"", engine=None)  # type: ignore[arg-type]
    org = res["categories"]["ORGANIZATION"]
    assert org["gold"] == 4
    assert org["predicted"] == 4  # UNKNOWN-region prediction was excluded
    assert org["unscored_in_unknown"] == 1
    assert org["precision"] == 1.0
    assert org["recall"] == 1.0
    assert org["repeat_protection_consistency"] == 1.0
    assert org["repeat_all_missed"] == 0
    assert res["linking"]["entity_groups_evaluated"] == 2
    assert res["linking"]["entity_groups_consistent_id"] == 2
    assert res["linking"]["entity_groups_over_split"] == 0
    assert res["linking"]["distinct_entities_over_merged"] == 0
    assert res["linking"]["identity_consistency_rate"] == 1.0


def test_kk_annotation_curate_expands_boundaries_and_recovers_repeats():
    import kk_annotation_curate as curate  # noqa: PLC0415

    seg0 = "Қазақстан Республикасының Қаржы министрлігі және ЖШС «Алатау Инвест» шарт жасасты."
    seg1 = "Қаржы министрлігінің шешімі бойынша Алатау Инвест есеп тапсырды."
    # Simulate KazNERD-truncated initial annotations:
    # - "Қаржы министрлігі" missing "Қазақстан Республикасының "
    # - "Алатау Инвест" missing "ЖШС «" and "»"
    # - seg1 repeats completely missed!
    raw_doc = {
        "format": "ai_documents_v1",
        "categories": ["ORGANIZATION", "PERSON"],
        "document": {
            "document_id": "test-kk-1",
            "source_group": "test-kk-1",
            "source_record": "test-kk-1",
            "source_sha256": "a" * 64,
            "domain": "public-administration-kz",
            "language": "kk",
            "segments": [seg0, seg1],
        },
        "mentions": [
            [0, seg0.index("Қаржы министрлігі"), seg0.index("Қаржы министрлігі") + len("Қаржы министрлігі"), "ORGANIZATION", None],
            [0, seg0.index("Алатау Инвест"), seg0.index("Алатау Инвест") + len("Алатау Инвест"), "ORGANIZATION", None],
        ],
        "uncertain": [],
    }
    stats = Counter()
    curated = curate.curate_document(raw_doc, curate._compiled_kk_rules(), stats)
    seg0_orgs = [seg0[m[1]:m[2]] for m in curated["mentions"] if m[0] == 0 and m[3] == "ORGANIZATION"]
    seg1_orgs = [seg1[m[1]:m[2]] for m in curated["mentions"] if m[0] == 1 and m[3] == "ORGANIZATION"]
    assert "Қазақстан Республикасының Қаржы министрлігі" in seg0_orgs
    assert any("ЖШС «Алатау Инвест»" in s for s in seg0_orgs)
    assert any("Алатау Инвест" in s for s in seg1_orgs)
    assert any("Қаржы министрлігінің" in s for s in seg1_orgs)


def test_linking_kazakh_voicing_and_extended_legal_forms():
    from privacyguard.linking import link  # noqa: PLC0415

    pairs = [
        ("ORGANIZATION", "Алматы облысы әкімдік"),
        ("ORGANIZATION", "Алматы облысы әкімдігі"),
        ("ORGANIZATION", "КММ «Балабақша Нұр»"),
        ("ORGANIZATION", "Балабақша Нұр"),
        ("ORGANIZATION", "ФГБУ «Рослесинфорг»"),
        ("ORGANIZATION", "Рослесинфорг"),
    ]
    groups = link(pairs)
    assert groups[("ORGANIZATION", "Алматы облысы әкімдік")] == groups[("ORGANIZATION", "Алматы облысы әкімдігі")]
    assert groups[("ORGANIZATION", "КММ «Балабақша Нұр»")] == groups[("ORGANIZATION", "Балабақша Нұр")]
    assert groups[("ORGANIZATION", "ФГБУ «Рослесинфорг»")] == groups[("ORGANIZATION", "Рослесинфорг")]


def test_glue_view_regex_matches_reference_behaviour():
    from privacyguard.detection_ner import glue_view  # noqa: PLC0415

    samples = [
        "директорыВ.И. Тараскин2017Қазақстан",
        "SaparovaAigerim McDonald DiCaprio iPhone MacArthur",
        "2026Алматы облысы әкіміАсқар Серікбаев",
        "plain ASCII text without glued tokens 12345",
    ]
    for text in samples:
        view, origin = glue_view(text)
        # Reference character-loop cuts
        ref_cuts = []
        for i in range(1, len(text)):
            ch, prev = text[i], text[i - 1]
            up = ch.isupper()
            if (up or ch.isdigit()) and i >= 3 and prev.islower() and text[i - 2].islower() and text[i - 3].islower():
                ref_cuts.append(i)
            elif up and prev.isdigit() and i + 1 < len(text) and text[i + 1].islower():
                ref_cuts.append(i)
        if not ref_cuts:
            assert view == text and origin is None
        else:
            parts, prev_i = [], 0
            for c in ref_cuts:
                parts.append(text[prev_i:c])
                parts.append(" ")
                prev_i = c
            parts.append(text[prev_i:])
            assert view == "".join(parts)
            assert origin is not None


def test_e2e_label_regex_matches_reversible_and_irreversible_labels():
    import e2e_doc_quality as e2e  # noqa: PLC0415

    sample = "Шарт [ОРГАНИЗАЦИЯ-1#a3f1] және [ИМЯ-2.2#00ff] мен [ОРГАНИЗАЦИЯ-3] арасында жасалды."
    found = e2e._LABEL_RE.findall(sample)
    assert len(found) == 3


def test_ingestion_short_form_case_insensitive_and_referred_to_herein():
    from privacyguard.ingestion import _DEFINED_SHORT, _short_form  # noqa: PLC0415

    intro = 'This Agreement is made by Acme Biotech Solutions Inc. (referred to herein as "ACME").'
    m = _DEFINED_SHORT.search(intro)
    assert m is not None and (m.group(1) or m.group(2)) == "ACME"

    assert _short_form("Acme Biotech Solutions Inc.", "ACME")
    assert _short_form("ACME BIOTECH SOLUTIONS INC.", "Acme")
    assert not _short_form("Acme Biotech Solutions Inc.", "acme")


