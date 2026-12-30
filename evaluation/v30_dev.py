"""V30 development evaluation, temperature scaling, and precision-guarded threshold calibration.

Evaluates every V30 arm on BOTH:
  1. The exact 3,909-row V28/V29 dev benchmark (v27 + extension, apples-to-apples comparison)
  2. The 3,371-row expanded admissible dev panel (kk-fresh-dev-ai, btc-twitter, wnut17-dev)
Fits temperature T (NLL minimization on dev spans) and per-category thresholds (tau_PER, tau_ORG, tau_LOC)
with explicit PERSON recall + ORG precision balance, and records ECE/Brier before and after calibration.
"""
from __future__ import annotations

import argparse
import json
import re
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np
import torch
from safetensors.torch import load_file
from tokenizers import Tokenizer

import file_privacy as fp
import provenance as pv
import v29_dev as v29d
import v30 as v
from v29_train import SpanHead, UnifiedSpanModel
from v30_diag import _ece_brier
from v30_train import load_encoder_v30


def load_trained_v30(root: Path, arm: str) -> tuple[UnifiedSpanModel, dict, dict]:
    manifest = v.read(root / "train_manifest.json")["arms"][arm]
    folder = root / arm
    record = pv.require_parent_integrity(folder, allow_research=False)
    v.require(
        record["artifact"]["sha256"] == manifest["sha256"]
        and pv.file_sha256(folder / pv.FILE) == manifest["provenance"],
        f"PIN_MISMATCH:{arm}",
    )
    backbone = manifest["backbone"]
    num_layers = manifest.get("num_layers")
    spec = v.BACKBONES[backbone]
    encoder = load_encoder_v30(backbone, num_layers=num_layers, attn="eager", grad_ckpt=False)
    head = SpanHead(spec["hidden"])
    model = UnifiedSpanModel(encoder, head, spec["hidden"])
    model.load_state_dict(load_file(folder / "model.safetensors"))
    return model.eval(), manifest, record


def decode_all_cal(
    per_text_scores,
    thresholds: tuple[float, float, float],
    temperature: float = 1.0,
) -> list[list[tuple[int, int, str]]]:
    out = []
    for chunks_list in per_text_scores:
        spans = []
        for offset, ts, sc in chunks_list:
            for a, b, k in v.decode_calibrated(ts, sc, thresholds=thresholds, temperature=temperature):
                spans.append((a + offset, b + offset, k))
        spans.sort()
        out.append(spans)
    return out


def fit_temperature(rows: list[dict], per_text_scores) -> tuple[float, dict, dict]:
    """Fit scalar temperature T > 0 by minimizing NLL over dev gold + candidate spans;
    return (best_T, raw_calibration, temp_calibration)."""
    logits_list = []
    labels_list = []
    for r, chunks_list in zip(rows, per_text_scores, strict=True):
        if r["dataset"] in v.DEV_V29[1:3]:
            continue  # skip datasets without LOCATION gold for clean 4-class NLL
        gold_map = {(a, b): v.LABELS.index(k) + 1 for a, b, k in r["spans"] if k in v.LABELS}
        for offset, ts, sc in chunks_list:
            n = len(ts)
            for i in range(n):
                si = ts[i].start() + offset
                for j in range(i, min(n, i + v.WIDTH)):
                    ej = ts[j].end() + offset
                    lg = sc[i, j]
                    y = gold_map.get((si, ej), 0)
                    # Include all gold spans + any span with non-trivial entity score (> -2.0)
                    if y > 0 or float(lg[1:].max() - lg[0]) > -2.0:
                        logits_list.append(lg)
                        labels_list.append(y)

    L = np.asarray(logits_list, dtype=np.float64)
    Y = np.asarray(labels_list, dtype=np.int64)

    def nll(temp: float) -> float:
        scaled = L / temp
        scaled = scaled - scaled.max(axis=1, keepdims=True)
        log_z = np.log(np.exp(scaled).sum(axis=1))
        return float(np.mean(log_z - scaled[np.arange(len(Y)), Y]))

    best_t = 1.0
    best_nll = nll(1.0)
    for t in np.linspace(0.7, 2.5, 37):
        val = nll(float(t))
        if val < best_nll:
            best_nll = val
            best_t = round(float(t), 3)

    def cal_stats(temp: float) -> dict:
        scaled = L / temp
        scaled = scaled - scaled.max(axis=1, keepdims=True)
        probs = np.exp(scaled)
        probs /= probs.sum(axis=1, keepdims=True)
        out = {"temperature": temp, "nll": round(nll(temp), 5)}
        for idx, lab in enumerate(v.LABELS, 1):
            out[lab] = _ece_brier(probs[:, idx], (Y == idx).astype(np.float64))
            out[lab].pop("bins", None)
        return out

    return best_t, cal_stats(1.0), cal_stats(best_t)


def calibrate_v30(
    rows: list[dict],
    per_text_scores,
    temperature: float,
) -> tuple[tuple[float, float, float], list[dict]]:
    """Precision-guarded, privacy-aware coordinate search on development data.

    Fixes V29's defect (where tau_PER=1.0 killed 38% of missed PERSONs and tau_ORG=0.25 inflated ORG FPs):
    - Balances exact F1 and full protection for BOTH ORG and PERSON across v27, extension, KK-biz, KazNERD, TAB.
    - Penalizes excessive ORG false positives (fp > 140 on v27) so recall gains cannot conceal precision loss.
    """
    grid = [-0.25, 0.0, 0.25, 0.5, 0.75, 1.0, 1.25, 1.5]
    sweep = []
    best_obj = -1e9
    best_tau = (0.0, 0.0, 0.0)

    def eval_tau(tau: tuple[float, float, float]) -> dict:
        preds = decode_all_cal(per_text_scores, tau, temperature=temperature)
        cells = v29d.score_predictions(rows, preds, "cand")
        v27_o = cells["v27"]["arms"]["cand"]["ORGANIZATION"]
        v27_p = cells["v27"]["arms"]["cand"]["PERSON"]
        ext_o = cells["extension"]["arms"]["cand"]["ORGANIZATION"]
        ext_p = cells["extension"]["arms"]["cand"]["PERSON"]
        kk_o = cells["kk-v16-biz-dev-ai-20261222"]["arms"]["cand"]["ORGANIZATION"]
        kaz_o = cells["kaznerd-valid"]["arms"]["cand"]["ORGANIZATION"]
        tab_p = cells["tab-echr-dev"]["arms"]["cand"]["PERSON"]

        # Privacy-aware + precision-guarded objective
        v27_o_full_rate = v27_o["full"] / max(1, v27_o["gold"])
        v27_p_full_rate = v27_p["full"] / max(1, v27_p["gold"])
        fp_penalty = max(0, v27_o["fp"] - 135) * 0.0005 + max(0, v27_p["fp"] - 85) * 0.0005
        obj = (
            0.24 * v27_o["exact_f1"]
            + 0.10 * v27_o_full_rate
            + 0.20 * ext_o["exact_f1"]
            + 0.12 * kk_o["exact_f1"]
            + 0.08 * kaz_o["exact_f1"]
            + 0.10 * v27_p["exact_f1"]
            + 0.06 * v27_p_full_rate
            + 0.05 * ext_p["exact_f1"]
            + 0.05 * tab_p["exact_f1"]
            - fp_penalty
        )
        return {
            "tau": list(tau),
            "obj": round(obj, 6),
            "v27_org_exf1": round(v27_o["exact_f1"], 4),
            "v27_org_fp": v27_o["fp"],
            "v27_org_full": v27_o["full"],
            "v27_per_exf1": round(v27_p["exact_f1"], 4),
            "v27_per_fp": v27_p["fp"],
            "v27_per_full": v27_p["full"],
            "ext_org_exf1": round(ext_o["exact_f1"], 4),
            "ext_per_exf1": round(ext_p["exact_f1"], 4),
            "kk_biz_org_exf1": round(kk_o["exact_f1"], 4),
            "tab_per_exf1": round(tab_p["exact_f1"], 4),
        }

    # Pass 1: uniform tau
    for t in grid:
        res = eval_tau((t, t, t))
        sweep.append(res)
        if res["obj"] > best_obj:
            best_obj = res["obj"]
            best_tau = (t, t, t)

    # Pass 2: refine ORG threshold
    tp0, to0, tl0 = best_tau
    for to in [round(to0 + d, 2) for d in (-0.5, -0.35, -0.2, -0.1, 0.1, 0.2, 0.35, 0.5, 0.75)]:
        tau = (tp0, to, tl0)
        res = eval_tau(tau)
        sweep.append(res)
        if res["obj"] > best_obj:
            best_obj = res["obj"]
            best_tau = tau

    # Pass 3: refine PERSON threshold
    tp0, to0, tl0 = best_tau
    for tp in [round(tp0 + d, 2) for d in (-0.6, -0.4, -0.25, -0.15, 0.15, 0.25, 0.4, 0.6)]:
        tau = (tp, to0, tl0)
        res = eval_tau(tau)
        sweep.append(res)
        if res["obj"] > best_obj:
            best_obj = res["obj"]
            best_tau = tau

    return best_tau, sweep


def score_extra_dev(rows: list[dict], preds: list[list[tuple[int, int, str]]]) -> dict:
    from v27_report import metrics

    cells = {}
    for r, pred in zip(rows, preds, strict=True):
        for key in (r["dataset"], "extra_all"):
            cell = cells.setdefault(key, {"n": 0, "stats": defaultdict(Counter)})
            cell["n"] += 1
            text = r["text"]
            scope = set(v.LABELS[:2])
            gold = [(0, a, b, k) for a, b, k in r["spans"] if k in scope]
            p = [(0, a, b, k) for a, b, k in pred if k in scope]
            sc = fp.score([text], gold, p, [s[:3] for s in p], [], scope)
            for k in scope:
                c = sc[k]
                cell["stats"][k].update({
                    n: c.get(n, 0)
                    for n in "gold predicted found exact full correct fp boundary miss wrong_type".split()
                })
    out = {}
    for key, cell in cells.items():
        stats_out = {}
        for k, c in cell["stats"].items():
            metrics(c)
            stats_out[k] = dict(c)
        out[key] = {"n": cell["n"], "categories": stats_out}
    return out


def evaluate_arm(root: Path, arm: str) -> dict:
    v.verify("e5-small", include_partial=True)
    rows_v29, _ = v.v29.select_dev()
    rows_extra, _ = v.select_dev_extra()

    model, manifest, _ = load_trained_v30(root, arm)
    tok = Tokenizer.from_file(str(v.BACKBONES[manifest["backbone"]]["path"] / "tokenizer.json"))

    per_v29 = v29d.predict_raw_scores(model, tok, [r["text"] for r in rows_v29])
    per_extra = v29d.predict_raw_scores(model, tok, [r["text"] for r in rows_extra])

    # 1. Temperature scaling on dev
    best_temp, cal_raw, cal_temp = fit_temperature(rows_v29, per_v29)

    # 2. Raw (0,0,0) and temperature-calibrated threshold selection
    preds_zero = decode_all_cal(per_v29, (0.0, 0.0, 0.0), temperature=1.0)
    cells_zero = v29d.score_predictions(rows_v29, preds_zero, "raw_0")

    best_tau, sweep = calibrate_v30(rows_v29, per_v29, temperature=best_temp)
    preds_cal = decode_all_cal(per_v29, best_tau, temperature=best_temp)
    cells_cal = v29d.score_predictions(rows_v29, preds_cal, "calibrated")

    merged = {}
    for key in cells_zero:
        merged[key] = {
            "n": cells_zero[key]["n"],
            "arms": {
                "raw_0": cells_zero[key]["arms"]["raw_0"],
                "calibrated": cells_cal[key]["arms"]["calibrated"],
            },
        }

    # 3. Evaluate frozen (best_temp, best_tau) on the 3,371-row expanded admissible dev panel!
    preds_extra = decode_all_cal(per_extra, best_tau, temperature=best_temp)
    extra_cells = score_extra_dev(rows_extra, preds_extra)

    out = {
        "arm": arm,
        "backbone": manifest["backbone"],
        "num_layers": manifest.get("num_layers"),
        "sha256": manifest["sha256"],
        "inputs_v29": fp.digest(rows_v29),
        "inputs_extra": fp.digest(rows_extra),
        "temperature": best_temp,
        "calibration_raw": cal_raw,
        "calibration_temp": cal_temp,
        "best_thresholds": list(best_tau),
        "sweep": sweep,
        "cells": merged,
        "extra_dev": extra_cells,
    }
    dev_dir = root / "dev"
    dev_dir.mkdir(exist_ok=True)
    (dev_dir / f"{arm}.json").write_text(json.dumps(out, indent=2, sort_keys=True) + "\n", encoding="utf-8")

    c_v27 = merged["v27"]["arms"]["calibrated"]
    c_ext = merged["extension"]["arms"]["calibrated"]
    c_kk = merged["kk-v16-biz-dev-ai-20261222"]["arms"]["calibrated"]
    c_kaz = merged["kaznerd-valid"]["arms"]["calibrated"]
    c_tab = merged["tab-echr-dev"]["arms"]["calibrated"]
    c_mix = merged["mixed_script"]["arms"]["calibrated"]
    ex_all = extra_cells["extra_all"]["categories"]
    print(
        f"[{arm}:cal] T={best_temp} tau={best_tau} | "
        f"ECE ORG {cal_raw['ORGANIZATION']['ece']:.4f}->{cal_temp['ORGANIZATION']['ece']:.4f} "
        f"PER {cal_raw['PERSON']['ece']:.4f}->{cal_temp['PERSON']['ece']:.4f}\n"
        f"  v27 ORG={c_v27['ORGANIZATION']['exact_f1']:.4f}(fp={c_v27['ORGANIZATION']['fp']},full={c_v27['ORGANIZATION']['full']}) "
        f"PER={c_v27['PERSON']['exact_f1']:.4f}(fp={c_v27['PERSON']['fp']},full={c_v27['PERSON']['full']}) | "
        f"ext ORG={c_ext['ORGANIZATION']['exact_f1']:.4f} PER={c_ext['PERSON']['exact_f1']:.4f}\n"
        f"  kk-biz={c_kk['ORGANIZATION']['exact_f1']:.4f} kaz={c_kaz['ORGANIZATION']['exact_f1']:.4f} "
        f"tab_PER={c_tab['PERSON']['exact_f1']:.4f} mix_ORG={c_mix['ORGANIZATION']['exact_f1']:.4f} | "
        f"extra_dev(3371) ORG={ex_all['ORGANIZATION']['exact_f1']:.4f} PER={ex_all['PERSON']['exact_f1']:.4f}",
        flush=True,
    )
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("root", type=Path)
    ap.add_argument("--arm", required=True)
    args = ap.parse_args()
    evaluate_arm(args.root, args.arm)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
