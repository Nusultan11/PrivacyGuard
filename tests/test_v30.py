"""Structural controls for V30 augmentation, temperature calibration, gold-guarded soft KD, receipts, and provenance."""
import json

import numpy as np
import pytest

import provenance as pv
import v30 as v
from file_privacy import ROOT


def test_uppercase_row_preserves_offsets_and_rejects_length_shift():
    row = {
        "text": "Alpha Corp met Jane Doe.",
        "spans": [[0, 10, "ORGANIZATION"], [15, 23, "PERSON"]],
        "dataset": "uner-en-ewt-train",
    }
    up = v.uppercase_row(row)
    assert up is not None
    assert up["text"] == "ALPHA CORP MET JANE DOE."
    assert up["augmented_upper"] is True
    assert up["text"][0:10] == "ALPHA CORP"
    assert up["text"][15:23] == "JANE DOE"

    # German eszett expands 1->2 chars on .upper(); must be rejected to preserve offsets
    bad = {"text": "Straße GmbH", "spans": [[0, 11, "ORGANIZATION"]], "dataset": "test"}
    assert v.uppercase_row(bad) is None


def test_decode_calibrated_temperature_scaling():
    ts = v.tokens("Alpha Beta Corp met Jane Doe.")
    scores = np.full((len(ts), len(ts), 4), -5.0, dtype=np.float32)
    scores[:, :, 0] = 0.0
    # Raw ORG log-odds = 1.0, PERSON log-odds = 2.0
    scores[0, 2, 2] = 1.0
    scores[4, 5, 1] = 2.0

    # At T=1.0, tau=(0.8, 0.8, 0.8): both pass (1.0 > 0.8 and 2.0 > 0.8)
    assert len(v.decode_calibrated(ts, scores, thresholds=(0.8, 0.8, 0.8), temperature=1.0)) == 2
    # At T=2.0, scaled gains are 0.5 (ORG) and 1.0 (PER): only PERSON passes 0.8
    decoded = v.decode_calibrated(ts, scores, thresholds=(0.8, 0.8, 0.8), temperature=2.0)
    assert decoded == [(20, 28, "PERSON")]


def test_gold_guarded_soft_teacher_filter_invariants():
    ts = v.tokens("Alpha Beta Corp met Jane Doe in Astana.")
    # Gold: PERSON "Jane Doe" (4, 5); unknown: "Alpha Beta Corp" (0, 15)
    gold_aligned = v.align(ts, [(20, 28, "PERSON")])
    unknown = [[0, 15]]

    soft_entries = [
        (4, 5, [-2.0, 3.5, -1.0, -2.0]),   # agrees with gold PERSON -> KEEP
        (4, 5, [-2.0, -1.0, 3.5, -2.0]),   # conflicts with gold PERSON (predicts ORG) -> DROP
        (0, 2, [-1.0, -2.0, 2.8, -1.5]),   # inside unknown interval, non-overlapping gold -> KEEP
        (7, 7, [-1.0, -2.0, 2.5, -1.5]),   # complete authoritative negative, teacher predicts ORG FP -> DROP!
        (3, 4, [3.0, -1.0, -2.0, -2.0]),   # boundary neighbor negative, teacher agrees O -> KEEP
    ]
    kept = v.filter_soft_teacher_spans(soft_entries, gold_aligned, unknown=unknown, partial=False, ts=ts)
    kept_coords = [(i, j, int(np.argmax(lg))) for i, j, lg in kept]
    assert kept_coords == [(4, 5, 1), (0, 2, 2), (3, 4, 0)]


def test_registered_v30_research_receipts_and_resolved_provenance():
    folder = ROOT / "docs/quality/ml/v30-20261230"
    required = ("diag", "train", "soft_teacher", "dev", "export", "installed", "results", "load")
    data = {name: json.loads((folder / f"{name}.json").read_bytes()) for name in required}

    assert data["results"]["qualification"] == "NOT_EVALUATED"
    assert data["load"]["qualification"] == "NOT_EVALUATED"

    # Runtime profiling empirically proves transformer MatMuls dominate XLM-R latency (>85%), not embeddings (<1%)
    xlmr_prof = data["diag"]["runtime_profiles"]["xlmr-12l-scale"]
    assert xlmr_prof["unpruned_runtime"]["ort_op_shares"]["transformer_matmul"] > 0.85
    assert xlmr_prof["unpruned_runtime"]["ort_op_shares"]["embedding_gather"] < 0.01
    assert xlmr_prof["vocab_pruning_test"]["dev_unk_pruned"] == 0

    # Controlled training & calibration improvements on dev
    dev_arms = data["dev"]["arms"]
    assert dev_arms["xlmr-12l-v30-partial"]["cells"]["v27"]["arms"]["calibrated"]["ORGANIZATION"]["exact_f1"] > 0.76
    assert dev_arms["xlmr-12l-v30-partial"]["calibration_temp"]["ORGANIZATION"]["ece"] < dev_arms["xlmr-12l-v30-partial"]["calibration_raw"]["ORGANIZATION"]["ece"]
    # Pure XLM-R soft-logit KD improves compact E5-12L PERSON over non-soft-KD control
    assert (
        dev_arms["e5-12l-v30-xlmrkd"]["cells"]["v27"]["arms"]["calibrated"]["PERSON"]["exact_f1"]
        > dev_arms["e5-12l-v30-cal"]["cells"]["v27"]["arms"]["calibrated"]["PERSON"]["exact_f1"]
    )

    # All 3 Pareto finalists pass QR-07 >= 99% parity with pruned_int8_fp16 compression
    for arm in ("xlmr-12l-v30-partial", "e5-12l-v30-xlmrkd", "e5-8l-v30-kd"):
        exp = data["export"]["arms"][arm]
        assert exp["parity"]["pruned_int8_fp16"]["qr07_pass"] is True
        assert exp["parity"]["pruned_int8_fp16"]["all_rate"] >= 0.998
        assert exp["variants"]["pruned_int8_fp16"]["ancestry"] == "unverifiable_external_pretraining"

    # Installed file privacy: xlmr-12l-v30-partial beats V20 on PERSON & cuts ORG FPs; all restorations PASS
    res = data["results"]["arms"]
    xh = res["xlmr-12l-v30-partial"]["panels"]["history"]["base"]
    assert xh["all/PERSON"]["candidate"]["full"] > xh["all/PERSON"]["base"]["full"]
    assert xh["all/ORGANIZATION"]["candidate"]["fp"] < xh["all/ORGANIZATION"]["base"]["fp"]
    for arm in ("xlmr-12l-v30-partial", "e5-12l-v30-xlmrkd", "e5-8l-v30-kd"):
        assert res[arm]["panels"]["history"]["restore"] == {"PASS": 48}
        assert res[arm]["panels"]["extension"]["restore"] == {"PASS": 6}

    # E4 load: compact E5-12L & E5-8L beat V20 on latency and cut peak RSS >50%
    e5_12_load = data["load"]["arms"]["e5-12l-v30-xlmrkd"]["medians"]
    e5_8_load = data["load"]["arms"]["e5-8l-v30-kd"]["medians"]
    assert e5_12_load["candidate"]["analyze"] < e5_12_load["base"]["analyze"]
    assert e5_12_load["candidate"]["peak_mb"] < 0.5 * e5_12_load["base"]["peak_mb"]
    assert e5_8_load["candidate"]["analyze"] < 0.5 * e5_8_load["base"]["analyze"]

    # Provenance resolution: all 3 registered V30 models recompute unverifiable_external_pretraining & deployable=True
    inv = {r["id"]: r for r in pv.inventory(None)["models"]}
    register = {m["id"]: m for m in json.loads((ROOT / "evaluation/models.json").read_bytes())["models"]}
    for model_id, arm in [
        ("xlmr-base-l12-span-v30-partial-pruned-fp16-20261230", "xlmr-12l-v30-partial"),
        ("e5-small-l12-span-v30-xlmrkd-pruned-fp16-20261230", "e5-12l-v30-xlmrkd"),
        ("e5-small-l8-span-v30-kd-pruned-fp16-20261230", "e5-8l-v30-kd"),
    ]:
        item = register[model_id]
        assert item["status"] == "rejected"
        assert item["ancestry_status"] == "unverifiable_external_pretraining"
        assert item["artifacts"][0]["sha256"] == data["export"]["arms"][arm]["variants"]["pruned_int8_fp16"]["sha256"]
        assert inv[model_id]["recomputed_ancestry_status"] == "unverifiable_external_pretraining"
        assert inv[model_id]["deployable"] is True
