"""Structural controls for V28 whole-span alignment, decoding, unknown masking, and receipts."""
import json

import numpy as np
import pytest

import v28 as v
import v28_errors
from file_privacy import ROOT


def test_align_and_span_vs_bio_decode():
    ts = v.tokens("Alpha Beta Corp met Jane Doe in Astana.")
    spans = [(0, 15, "ORGANIZATION"), (20, 28, "PERSON"), (32, 38, "LOCATION")]
    aligned = v.align(ts, spans)
    assert aligned == [(0, 2, 2), (4, 5, 1), (7, 7, 3)]

    scores = np.full((len(ts), len(ts), 4), -5.0, dtype=np.float32)
    scores[:, :, 0] = 0.0
    for i, j, k in aligned:
        scores[i, j, k] = 4.0
    assert v.decode(ts, scores, bio=False) == spans

    bio_scores = np.full((len(ts), 7), -5.0, dtype=np.float32)
    bio_scores[:, 0] = 0.0
    bio_scores[0, 3] = 4.0
    bio_scores[1, 4] = 4.0
    bio_scores[2, 4] = 4.0
    bio_scores[4, 1] = 4.0
    bio_scores[5, 2] = 4.0
    bio_scores[7, 5] = 4.0
    assert v.decode(ts, bio_scores, bio=True) == spans


def test_align_rejects_unrepresentable_and_overlapping():
    ts = v.tokens("ABC DEF")
    assert v.align(ts, [(0, 2, "ORGANIZATION")]) is None
    assert v.align(ts, [(0, 7, "ORGANIZATION"), (4, 7, "PERSON")]) is None
    with pytest.raises(ValueError, match="TYPE"):
        v.align(ts, [(0, 3, "EMAIL")])


def test_v28_script_digests_and_chunks():
    text = " ".join(f"w{i}" for i in range(110))
    parts = list(v.chunks(text))
    assert len(parts) == 2 and parts[0][0] == 0 and parts[1][0] > 0
    results = json.loads((ROOT / "docs/quality/ml/v28-20261230/results.json").read_bytes())
    for name, digest in results["scripts"].items():
        assert v.pv.file_sha256(ROOT / "evaluation" / name) == digest


def test_v27_error_classifier_attributes_overlap_losses():
    gold = {(0, 10, "PERSON"), (15, 30, "ORGANIZATION")}
    base = {(0, 10, "PERSON"), (15, 30, "ORGANIZATION")}
    joint = {(0, 10, "ORGANIZATION"), (35, 45, "ORGANIZATION")}
    learned = {(0, 10, "ORGANIZATION"), (15, 30, "ORGANIZATION"), (35, 45, "ORGANIZATION")}
    stats = v28_errors.classify(gold, base, joint, learned)
    assert stats["PERSON_lost"] == 1
    assert stats["PERSON_lost_crossed_by_crf"] == 1
    assert stats["PERSON_lost_to_org"] == 1
    assert stats["added_fp"] == 2
    assert stats["added_raw"] == 2
    assert stats["added_person"] == 1
    assert stats["added_no_recorded_overlap"] == 1


def test_registered_v28_research_receipts():
    folder = ROOT / "docs/quality/ml/v28-20261230"
    required = ("train", "export", "audit", "probes", "installed", "load", "results",
                "tune", "errors", "follow-export", "follow-probes", "follow-installed",
                "follow-results", "intake")
    data = {name: json.loads((folder / f"{name}.json").read_bytes()) for name in required}

    assert data["results"]["qualification"] == "NOT_EVALUATED"
    assert data["intake"]["independent_quality"] == "NOT_EVALUATED"
    assert data["intake"]["candidates"][0]["elements"] == 954
    assert data["audit"]["dev_sha256"] == data["probes"]["inputs"] == data["installed"]["inputs"]
    assert data["errors"]["counts"]["v27"]["PERSON_lost"] == 14
    assert data["errors"]["counts"]["v27"]["PERSON_lost_to_org"] == 14
    assert data["errors"]["counts"]["v27"]["added_fp"] == 100
    assert data["errors"]["counts"]["v27"]["added_raw"] == 100

    # Whole-span beats BIO on identical draws; top-3 unfreezing beats frozen continuation.
    v27_probes = data["probes"]["cells"]["v27"]["arms"]
    assert v27_probes["span"]["ORGANIZATION"]["exact_f1"] > v27_probes["bio"]["ORGANIZATION"]["exact_f1"]
    assert v27_probes["span"]["ORGANIZATION"]["exact_f1"] > v27_probes["static"]["ORGANIZATION"]["exact_f1"]
    assert v27_probes["span"]["ORGANIZATION"]["exact_f1"] > v27_probes["org"]["ORGANIZATION"]["exact_f1"]
    follow_v27 = data["follow-probes"]["cells"]["v27"]["arms"]
    assert follow_v27["tuned"]["ORGANIZATION"]["exact_f1"] > follow_v27["continued"]["ORGANIZATION"]["exact_f1"]
    assert follow_v27["masked"]["ORGANIZATION"]["exact_f1"] > follow_v27["continued"]["ORGANIZATION"]["exact_f1"]

    # Exported models registered as rejected with verifiable provenance chains.
    assert data["export"]["int8"]["ancestry"] == "unverifiable_external_pretraining"
    assert data["follow-export"]["int8"]["ancestry"] == "unverifiable_external_pretraining"
    assert data["tune"]["models"]["tuned"]["ancestry"] == "unverifiable_external_pretraining"
    register = {m["id"]: m for m in json.loads((ROOT / "evaluation/models.json").read_bytes())["models"]}
    for model_id, sha in [
        ("e5-small-l8-span-v28-frozen-int8-20261230", data["export"]["int8"]["sha256"]),
        ("e5-small-l8-span-v28-masked-int8-20261230", data["follow-export"]["int8"]["sha256"]),
        ("e5-small-l8-span-v28-tuned-20261230", data["tune"]["models"]["tuned"]["sha256"]),
    ]:
        item = register[model_id]
        assert item["status"] == "rejected"
        assert item["ancestry_status"] == "unverifiable_ancestry"
        assert item["artifacts"][0]["sha256"] == sha
