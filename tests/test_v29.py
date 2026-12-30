"""Structural controls for V29 corpus consolidation, masking, gold-priority distillation, decoding, and receipts."""
import json

import numpy as np
import pytest

import v29 as v
from file_privacy import ROOT
_make_targets = v.make_targets


def test_calibrated_threshold_decoding():
    ts = v.tokens("Alpha Beta Corp met Jane Doe in Astana.")
    aligned = v.align(ts, [(0, 15, "ORGANIZATION"), (20, 28, "PERSON"), (32, 38, "LOCATION")])
    scores = np.full((len(ts), len(ts), 4), -5.0, dtype=np.float32)
    scores[:, :, 0] = 0.0
    # ORG log-odds = 0.6, PERSON log-odds = 1.5, LOCATION log-odds = 0.2
    scores[0, 2, 2] = 0.6
    scores[4, 5, 1] = 1.5
    scores[7, 7, 3] = 0.2

    assert len(v.decode(ts, scores, thresholds=(0.0, 0.0, 0.0))) == 3
    # Raising ORG threshold above 0.6 and LOC above 0.2 suppresses ORG and LOC while keeping PERSON
    decoded = v.decode(ts, scores, thresholds=(1.0, 0.8, 0.5))
    assert decoded == [(20, 28, "PERSON")]


def test_partial_supervision_never_creates_false_negatives():
    ts = v.tokens("Alpha Beta Corp met Jane Doe.")
    aligned = v.align(ts, [(0, 15, "ORGANIZATION")])
    y, w = _make_targets(ts, aligned, unknown=[], partial=True, teacher_spans=None, partial_weight=0.25)
    assert y[0, 2] == 2
    assert np.isclose(w[0, 2], 0.25)
    # Every other span must be -100 (ignored), NEVER 0 (negative)
    assert int((y == 0).sum()) == 0
    assert int((y == 2).sum()) == 1


def test_gold_priority_teacher_distillation_invariants():
    ts = v.tokens("Alpha Beta Corp met Jane Doe in Astana.")
    # Gold marks PERSON "Jane Doe" (4, 5) and marks "Alpha Beta Corp" (0, 15) as unknown
    aligned = v.align(ts, [(20, 28, "PERSON")])
    unknown = [[0, 15]]
    # Teacher predicts ORG on (0, 2) [inside unknown], wrong type ORG on (4, 5) [conflicts with gold!],
    # and extra ORG on (7, 7) [complete AI negative conflict]
    teacher = [(0, 2, 2), (4, 5, 2), (7, 7, 2)]

    y, w = _make_targets(
        ts,
        aligned,
        unknown=unknown,
        partial=False,
        teacher_spans=teacher,
        is_ai_source=True,
        teacher_pos_weight=0.35,
    )
    # 1. Gold PERSON (4, 5) is preserved (never overridden by teacher ORG!)
    assert y[4, 5] == 1 and np.isclose(w[4, 5], 1.0)
    # 2. Non-conflicting teacher ORG (0, 2) inside unknown interval gets soft teacher supervision
    assert y[0, 2] == 2 and np.isclose(w[0, 2], 0.35)
    # 3. Complete AI negative conflict (7, 7) is masked to -100, NEVER flipped to positive!
    assert y[7, 7] == -100 and w[7, 7] == 0.0


def test_registered_v29_research_receipts():
    folder = ROOT / "docs/quality/ml/v29-20261230"
    required = ("diag", "train", "teacher", "dev", "export", "installed", "results", "load")
    data = {name: json.loads((folder / f"{name}.json").read_bytes()) for name in required}

    assert data["results"]["qualification"] == "NOT_EVALUATED"
    assert data["load"]["qualification"] == "NOT_EVALUATED"

    # Corpus consolidation expanded distinct rows >7x over V28
    assert data["diag"]["corpus_profiles"]["v28"]["totals"]["distinct_rows"] == 23631
    assert data["diag"]["corpus_profiles"]["v29_complete"]["totals"]["distinct_rows"] == 177248
    assert data["diag"]["corpus_profiles"]["v29_partial"]["totals"]["distinct_rows"] == 217973

    # Controlled training progression on dev
    dev_arms = data["dev"]["arms"]
    a_v27 = dev_arms["e5-12l-v28data"]["cells"]["v27"]["arms"]["raw_0"]["ORGANIZATION"]["exact_f1"]
    b_v27 = dev_arms["e5-12l-scale"]["cells"]["v27"]["arms"]["calibrated"]["ORGANIZATION"]["exact_f1"]
    c_v27 = dev_arms["e5-12l-partial"]["cells"]["v27"]["arms"]["calibrated"]["ORGANIZATION"]["exact_f1"]
    e_v27 = dev_arms["xlmr-12l-scale"]["cells"]["v27"]["arms"]["calibrated"]["ORGANIZATION"]["exact_f1"]
    assert b_v27 > a_v27
    assert c_v27 > b_v27
    assert e_v27 > c_v27

    # ONNX parity passes QR-07 >= 99% for all exported INT8 models
    for arm in ("e5-12l-partial", "e5-12l-distill", "xlmr-12l-scale"):
        exp = data["export"]["arms"][arm]
        assert exp["parity"]["int8"]["qr07_pass"] is True
        assert exp["parity"]["int8"]["all_rate"] >= 0.999
        assert exp["variants"]["int8"]["ancestry"] == "unverifiable_external_pretraining"

    # Installed file privacy: xlmr-12l-scale >= V20 on history ORG & ALL full, all restorations PASS
    res = data["results"]["arms"]
    xlmr_h = res["xlmr-12l-scale"]["panels"]["history"]["base"]
    assert xlmr_h["all/ORGANIZATION"]["candidate"]["full"] > xlmr_h["all/ORGANIZATION"]["base"]["full"]
    assert xlmr_h["all/ALL"]["candidate"]["full"] >= xlmr_h["all/ALL"]["base"]["full"]
    for arm in ("e5-12l-partial", "e5-12l-distill", "xlmr-12l-scale"):
        assert res[arm]["panels"]["history"]["restore"] == {"PASS": 48}
        assert res[arm]["panels"]["extension"]["restore"] == {"PASS": 6}

    # E4 load: e5-12l-distill retains faster analysis and lower peak memory than V20
    e5_load = data["load"]["arms"]["e5-12l-distill"]["medians"]
    assert e5_load["candidate"]["analyze"] < e5_load["base"]["analyze"]
    assert e5_load["candidate"]["peak_mb"] < e5_load["base"]["peak_mb"]

    # Registered in evaluation/models.json as rejected research candidates
    register = {m["id"]: m for m in json.loads((ROOT / "evaluation/models.json").read_bytes())["models"]}
    for model_id, arm in [
        ("e5-small-l12-span-v29-partial-int8-20261230", "e5-12l-partial"),
        ("e5-small-l12-span-v29-distill-int8-20261230", "e5-12l-distill"),
        ("xlmr-base-l12-span-v29-scale-int8-20261230", "xlmr-12l-scale"),
    ]:
        item = register[model_id]
        assert item["status"] == "rejected"
        assert item["artifacts"][0]["sha256"] == data["export"]["arms"][arm]["variants"]["int8"]["sha256"]
