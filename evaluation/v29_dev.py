"""V29 development evaluation and per-category log-odds threshold calibration (development only)."""
from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np
import torch
from safetensors.torch import load_file
from tokenizers import Tokenizer

import file_privacy as fp
import provenance as pv
import v28_dev
import v28_runtime as v28_rt
import v29 as v
from v29_train import SpanHead, UnifiedSpanModel, _pad2d, load_encoder


def load_trained(root: Path, arm: str) -> tuple[UnifiedSpanModel, dict, dict]:
    manifest = v.read(root / "train_manifest.json")["arms"][arm]
    folder = root / arm
    record = pv.require_parent_integrity(folder, allow_research=False)
    v.require(
        record["artifact"]["sha256"] == manifest["sha256"]
        and pv.file_sha256(folder / pv.FILE) == manifest["provenance"],
        f"PIN_MISMATCH:{arm}",
    )
    backbone = manifest["backbone"]
    spec = v.BACKBONES[backbone]
    encoder = load_encoder(backbone, attn="eager", grad_ckpt=False)
    head = SpanHead(spec["hidden"])
    model = UnifiedSpanModel(encoder, head, spec["hidden"])
    model.load_state_dict(load_file(folder / "model.safetensors"))
    return model.eval(), manifest, record


def predict_raw_scores(model: UnifiedSpanModel, tok: Tokenizer, texts: list[str], batch_size: int = 32):
    """Return per-text list of (offset, ts, scores_ndarray) chunks for fast threshold sweeps."""
    parts = [
        (i, m.start() + a, t)
        for i, text in enumerate(texts)
        for m in re.finditer(r"[^\r\n]+", text)
        for a, t in v.chunks(m.group())
    ]
    parts.sort(key=lambda p: len(p[2]))
    pad_id = tok.token_to_id("<pad>") if tok.token_to_id("<pad>") is not None else 0
    per_text = [[] for _ in texts]
    model.cuda().eval()
    with torch.no_grad():
        for j in range(0, len(parts), batch_size):
            group = parts[j : j + batch_size]
            lines, ids, first, last = v.encode(tok, [t for _, _, t in group])
            ids_np = _pad2d(ids, pad_id)
            mask_np = (np.arange(ids_np.shape[1])[None, :] < np.array([len(s) for s in ids])[:, None]).astype(np.int64)
            first_np = _pad2d(first, 0)
            last_np = _pad2d(last, 0)
            with torch.amp.autocast("cuda"):
                scores = model(
                    torch.from_numpy(ids_np).cuda(),
                    torch.from_numpy(mask_np).cuda(),
                    torch.from_numpy(first_np).cuda(),
                    torch.from_numpy(last_np).cuda(),
                ).float().cpu().numpy()
            for (text_idx, offset, _), ts, sc in zip(group, lines, scores, strict=True):
                n = len(ts)
                per_text[text_idx].append((offset, ts, sc[:n, :n, :].copy()))
    model.cpu()
    torch.cuda.empty_cache()
    return per_text


def decode_all(per_text_scores, thresholds: tuple[float, float, float]) -> list[list[tuple[int, int, str]]]:
    out = []
    for chunks_list in per_text_scores:
        spans = []
        for offset, ts, sc in chunks_list:
            for a, b, k in v.decode(ts, sc, thresholds=thresholds):
                spans.append((a + offset, b + offset, k))
        spans.sort()
        out.append(spans)
    return out


def score_predictions(rows: list[dict], preds: list[list[tuple[int, int, str]]], arm_name: str) -> dict:
    from v27_report import metrics

    cells = {}
    for r, pred in zip(rows, preds, strict=True):
        keys = [r["dataset"], "v27" if r["dataset"] in v.DEV[:5] else "extension"]
        if re.search("[а-яА-Я]", r["text"]) and re.search("[a-zA-Z]", r["text"]):
            keys.append("mixed_script")
        for key in keys:
            cell = cells.setdefault(key, {"n": 0, "arms": {}})
            cell["n"] += 1
            text = r["text"]
            scope = set(v.LABELS[:2])
            if r["dataset"] not in v.DEV[1:3]:
                scope.add("LOCATION")
            gold = [(0, a, b, k) for a, b, k in r["spans"] if k in scope]
            p = [(0, a, b, k) for a, b, k in pred if k in scope]
            sc = fp.score([text], gold, p, [s[:3] for s in p], [], scope)
            stats = cell["arms"].setdefault(arm_name, defaultdict(Counter))
            for k in scope:
                c = sc[k]
                stats[k].update({
                    n: c.get(n, 0)
                    for n in "gold predicted found exact full correct fp boundary miss wrong_type".split()
                })
                if not c["gold"]:
                    stats[k]["negative_fp"] += c["fp"]
                for _, a, b, t in gold:
                    if k == t and len(text[a:b].split()) >= 4:
                        stats[k].update(long_gold=1, long_exact=int((0, a, b, t) in p))
    for cell in cells.values():
        for stats in cell["arms"].values():
            for c in stats.values():
                metrics(c)
    return cells


def calibrate_thresholds(rows: list[dict], per_text_scores) -> tuple[tuple[float, float, float], list[dict]]:
    """Sweep per-category log-odds thresholds on development data (joint v27 + extension exact F1 & full protection)."""
    grid = [-0.5, 0.0, 0.5, 1.0, 1.5, 2.0, 2.5, 3.0]
    # Coordinate search: first sweep uniform tau, then refine PER and ORG independently
    sweep = []
    best_obj = -1.0
    best_tau = (0.0, 0.0, 0.0)

    def eval_tau(tau: tuple[float, float, float]) -> dict:
        preds = decode_all(per_text_scores, tau)
        cells = score_predictions(rows, preds, "cand")
        v27_o = cells["v27"]["arms"]["cand"]["ORGANIZATION"]
        v27_p = cells["v27"]["arms"]["cand"]["PERSON"]
        ext_o = cells["extension"]["arms"]["cand"]["ORGANIZATION"]
        ext_p = cells["extension"]["arms"]["cand"]["PERSON"]
        kk_o = cells["kk-v16-biz-dev-ai-20261222"]["arms"]["cand"]["ORGANIZATION"]
        kaz_o = cells["kaznerd-valid"]["arms"]["cand"]["ORGANIZATION"]
        # Balanced development objective: exact F1 across v27, extension, KK biz, KazNERD + PERSON exact F1
        obj = (
            0.30 * v27_o["exact_f1"]
            + 0.25 * ext_o["exact_f1"]
            + 0.15 * kk_o["exact_f1"]
            + 0.10 * kaz_o["exact_f1"]
            + 0.10 * v27_p["exact_f1"]
            + 0.10 * ext_p["exact_f1"]
        )
        return {
            "tau": list(tau),
            "obj": round(obj, 6),
            "v27_org_exf1": round(v27_o["exact_f1"], 4),
            "v27_org_fp": v27_o["fp"],
            "v27_org_full": v27_o["full"],
            "v27_per_exf1": round(v27_p["exact_f1"], 4),
            "v27_per_fp": v27_p["fp"],
            "ext_org_exf1": round(ext_o["exact_f1"], 4),
            "ext_per_exf1": round(ext_p["exact_f1"], 4),
            "kk_biz_org_exf1": round(kk_o["exact_f1"], 4),
            "kaznerd_org_exf1": round(kaz_o["exact_f1"], 4),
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
    for to in [round(to0 + d, 2) for d in (-0.75, -0.5, -0.25, 0.25, 0.5, 0.75, 1.0)]:
        tau = (tp0, to, tl0)
        res = eval_tau(tau)
        sweep.append(res)
        if res["obj"] > best_obj:
            best_obj = res["obj"]
            best_tau = tau

    # Pass 3: refine PERSON threshold
    tp0, to0, tl0 = best_tau
    for tp in [round(tp0 + d, 2) for d in (-0.75, -0.5, -0.25, 0.25, 0.5, 0.75, 1.0)]:
        tau = (tp, to0, tl0)
        res = eval_tau(tau)
        sweep.append(res)
        if res["obj"] > best_obj:
            best_obj = res["obj"]
            best_tau = tau

    return best_tau, sweep


def evaluate_arm(root: Path, arm: str) -> dict:
    v.verify("e5-small")
    rows, _ = v.select_dev()
    texts = [r["text"] for r in rows]
    model, manifest, _ = load_trained(root, arm)
    tok = Tokenizer.from_file(str(v.BACKBONES[manifest["backbone"]]["path"] / "tokenizer.json"))
    per_text = predict_raw_scores(model, tok, texts)

    # Score at default (0, 0, 0)
    preds_zero = decode_all(per_text, (0.0, 0.0, 0.0))
    cells_zero = score_predictions(rows, preds_zero, "raw_0")

    # Calibrate per-category thresholds on dev
    best_tau, sweep = calibrate_thresholds(rows, per_text)
    preds_cal = decode_all(per_text, best_tau)
    cells_cal = score_predictions(rows, preds_cal, "calibrated")

    # Merge into one clean cells dict
    merged = {}
    for key in cells_zero:
        merged[key] = {
            "n": cells_zero[key]["n"],
            "arms": {
                "raw_0": cells_zero[key]["arms"]["raw_0"],
                "calibrated": cells_cal[key]["arms"]["calibrated"],
            },
        }

    out = {
        "arm": arm,
        "backbone": manifest["backbone"],
        "sha256": manifest["sha256"],
        "inputs": fp.digest(rows),
        "best_thresholds": list(best_tau),
        "sweep": sweep,
        "cells": merged,
    }
    dev_dir = root / "dev"
    dev_dir.mkdir(exist_ok=True)
    (dev_dir / f"{arm}.json").write_text(json.dumps(out, indent=2, sort_keys=True) + "\n", encoding="utf-8")

    # Print crisp summary
    for mode in ("raw_0", "calibrated"):
        c_v27 = merged["v27"]["arms"][mode]
        c_ext = merged["extension"]["arms"][mode]
        c_kk = merged["kk-v16-biz-dev-ai-20261222"]["arms"][mode]
        c_kaz = merged["kaznerd-valid"]["arms"][mode]
        c_tab = merged["tab-echr-dev"]["arms"][mode]
        c_mix = merged["mixed_script"]["arms"][mode]
        print(
            f"[{arm}:{mode}] tau={best_tau if mode == 'calibrated' else (0,0,0)} | "
            f"v27 ORG={c_v27['ORGANIZATION']['exact_f1']:.4f}(fp={c_v27['ORGANIZATION']['fp']},full={c_v27['ORGANIZATION']['full']}) "
            f"PER={c_v27['PERSON']['exact_f1']:.4f}(fp={c_v27['PERSON']['fp']}) | "
            f"ext ORG={c_ext['ORGANIZATION']['exact_f1']:.4f} PER={c_ext['PERSON']['exact_f1']:.4f} | "
            f"kk-biz ORG={c_kk['ORGANIZATION']['exact_f1']:.4f} kaz ORG={c_kaz['ORGANIZATION']['exact_f1']:.4f} "
            f"tab PER={c_tab['PERSON']['exact_f1']:.4f} mix ORG={c_mix['ORGANIZATION']['exact_f1']:.4f}",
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
