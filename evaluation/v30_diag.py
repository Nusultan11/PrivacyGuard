"""V30 baseline diagnosis: V29 failure mechanisms, calibration audit, and XLM-R/E5 runtime profiling.

Produces strictly aggregate-only JSON (QR-04: zero text or mention surfaces).
"""
from __future__ import annotations

import argparse
import gc
import json
import os
import re
import sys
import tempfile
import time
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np
import onnx
import onnxruntime as ort
from tokenizers import Tokenizer

import provenance as pv
import train_transformer as tt
import v29 as v
import v29_dev as v29d
import v29_runtime as v29rt

ROOT = Path(__file__).resolve().parents[1]
V29_ROOT = Path.home() / ".pg-v29-20261230"
V29_DOCS = ROOT / "docs/quality/ml/v29-20261230"


def _sigmoid(x: np.ndarray) -> np.ndarray:
    return 1.0 / (1.0 + np.exp(-np.clip(x, -30.0, 30.0)))


def _ece_brier(probs: np.ndarray, labels: np.ndarray, n_bins: int = 10) -> dict:
    if len(probs) == 0:
        return {"n": 0, "ece": None, "brier": None}
    brier = float(np.mean((probs - labels) ** 2))
    edges = np.linspace(0.0, 1.0, n_bins + 1)
    ece = 0.0
    bins = []
    for lo, hi in zip(edges[:-1], edges[1:]):
        if hi == 1.0:
            mask = (probs >= lo) & (probs <= hi)
        else:
            mask = (probs >= lo) & (probs < hi)
        cnt = int(mask.sum())
        if cnt > 0:
            conf = float(probs[mask].mean())
            acc = float(labels[mask].mean())
            ece += (cnt / len(probs)) * abs(acc - conf)
            bins.append({"lo": round(float(lo), 2), "hi": round(float(hi), 2), "n": cnt, "conf": round(conf, 4), "acc": round(acc, 4)})
    return {"n": int(len(probs)), "ece": round(ece, 5), "brier": round(brier, 5), "bins": bins}


def analyze_dev_errors(arm: str) -> dict:
    """Deep privacy-safe error & calibration breakdown of a V29 trained model on the 3,909 dev lines."""
    rows, _ = v.select_dev()
    texts = [r["text"] for r in rows]
    model, manifest, _ = v29d.load_trained(V29_ROOT, arm)
    dev_rec = v.read(V29_ROOT / "dev" / f"{arm}.json")
    tau = tuple(dev_rec["best_thresholds"])
    tok = Tokenizer.from_file(str(v.BACKBONES[manifest["backbone"]]["path"] / "tokenizer.json"))
    per_text = v29d.predict_raw_scores(model, tok, texts)
    preds = v29d.decode_all(per_text, tau)

    per_miss = Counter()
    org_miss = Counter()
    org_fp = Counter()
    per_fp = Counter()
    boundary_types = {"PERSON": Counter(), "ORGANIZATION": Counter()}
    confusion = Counter()
    by_dataset_errors = defaultdict(Counter)

    # Calibration arrays for emitted/candidate spans (positive log-odds > -1.0 or gold)
    cal_probs = {k: [] for k in v.LABELS}
    cal_labels = {k: [] for k in v.LABELS}

    for r, chunks_list, pred in zip(rows, per_text, preds, strict=True):
        text = r["text"]
        ds = r["dataset"]
        scope = set(v.LABELS[:2])
        if ds not in v.DEV[1:3]:
            scope.add("LOCATION")
        gold = [(a, b, k) for a, b, k in r["spans"] if k in scope]
        p_scoped = [(a, b, k) for a, b, k in pred if k in scope]
        gold_set = set(gold)
        pred_set = set(p_scoped)

        # Build lookup from (char_start, char_end) -> raw 4-class logits
        span_logits: dict[tuple[int, int], np.ndarray] = {}
        for offset, ts, sc in chunks_list:
            n = len(ts)
            for i in range(n):
                si = ts[i].start() + offset
                for j in range(i, min(n, i + v.WIDTH)):
                    ej = ts[j].end() + offset
                    span_logits[(si, ej)] = sc[i, j]

        # Collect calibration data on all gold spans + all predicted spans
        eval_spans = {(a, b) for a, b, _ in gold} | {(a, b) for a, b, _ in p_scoped}
        gold_by_span = {(a, b): k for a, b, k in gold}
        for a, b in eval_spans:
            lg = span_logits.get((a, b))
            if lg is None:
                continue
            # Softmax probability for each entity class
            ex = np.exp(lg - lg.max())
            probs = ex / ex.sum()
            gk = gold_by_span.get((a, b))
            for idx, lab in enumerate(v.LABELS, 1):
                if lab in scope:
                    cal_probs[lab].append(float(probs[idx]))
                    cal_labels[lab].append(1.0 if gk == lab else 0.0)

        # Analyze misses and boundary errors for PERSON and ORGANIZATION
        for a, b, k in gold:
            if k not in ("PERSON", "ORGANIZATION"):
                continue
            if (a, b, k) in pred_set:
                continue
            surf = text[a:b]
            n_words = len(surf.split())
            is_caps = surf.isupper() and any(c.isalpha() for c in surf)
            is_short = len(surf) <= 4
            overlaps_same = [(pa, pb) for pa, pb, pk in p_scoped if pk == k and pa < b and a < pb]
            overlaps_other = [(pa, pb, pk) for pa, pb, pk in p_scoped if pk != k and pa < b and a < pb]
            cnt = per_miss if k == "PERSON" else org_miss
            cnt["total_non_exact"] += 1
            by_dataset_errors[ds][f"{k}_non_exact"] += 1

            if overlaps_same:
                cnt["boundary_error"] += 1
                bc = boundary_types[k]
                if len(overlaps_same) >= 2:
                    bc["split_fragments"] += 1
                else:
                    pa, pb = overlaps_same[0]
                    if pa > a and pb < b:
                        bc["both_truncated"] += 1
                    elif pa > a and pb == b:
                        bc["left_truncated"] += 1
                    elif pa == a and pb < b:
                        bc["right_truncated"] += 1
                    elif pa <= a and pb >= b:
                        bc["over_extended"] += 1
                    else:
                        bc["shifted"] += 1
            elif overlaps_other:
                other_k = overlaps_other[0][2]
                cnt[f"confused_as_{other_k}"] += 1
                confusion[f"gold_{k}_pred_{other_k}"] += 1
            else:
                cnt["complete_miss"] += 1
                lg = span_logits.get((a, b))
                k_idx = v.LABELS.index(k) + 1
                if lg is None:
                    cnt["miss_unaligned_or_gt_width"] += 1
                else:
                    margin = float(lg[k_idx] - lg[0])
                    if margin > 0.0:
                        cnt["miss_sub_threshold_pos_logit"] += 1
                    elif margin > -1.0:
                        cnt["miss_near_zero_logit"] += 1
                    else:
                        cnt["miss_strong_negative_logit"] += 1
                if n_words == 1:
                    cnt["miss_single_word"] += 1
                else:
                    cnt["miss_multi_word"] += 1
                if is_caps:
                    cnt["miss_all_caps"] += 1
                if is_short:
                    cnt["miss_short_le4"] += 1

        # Analyze false positives for PERSON and ORGANIZATION
        for pa, pb, pk in p_scoped:
            if pk not in ("PERSON", "ORGANIZATION"):
                continue
            if (pa, pb, pk) in gold_set:
                continue
            cnt = per_fp if pk == "PERSON" else org_fp
            cnt["total_non_exact_pred"] += 1
            overlaps_same = [(a, b) for a, b, k in gold if k == pk and pa < b and a < pb]
            overlaps_other = [(a, b, k) for a, b, k in gold if k != pk and pa < b and a < pb]
            if overlaps_same:
                if len(overlaps_same) >= 2:
                    cnt["merged_gold"] += 1
                else:
                    cnt["boundary_of_same"] += 1
            elif overlaps_other:
                cnt[f"overlaps_gold_{overlaps_other[0][2]}"] += 1
            else:
                cnt["pure_fp"] += 1
                by_dataset_errors[ds][f"{pk}_pure_fp"] += 1
                if not gold:
                    cnt["pure_fp_on_negative_line"] += 1
                else:
                    cnt["pure_fp_on_positive_line"] += 1
                surf = text[pa:pb]
                if len(surf.split()) == 1:
                    cnt["pure_fp_single_word"] += 1
                else:
                    cnt["pure_fp_multi_word"] += 1
                if surf.isupper() and any(c.isalpha() for c in surf):
                    cnt["pure_fp_all_caps"] += 1

    calibration = {
        lab: _ece_brier(np.asarray(cal_probs[lab], dtype=np.float64), np.asarray(cal_labels[lab], dtype=np.float64))
        for lab in v.LABELS
    }

    del model
    gc.collect()
    return {
        "arm": arm,
        "backbone": manifest["backbone"],
        "thresholds": list(tau),
        "person_misses": dict(per_miss),
        "org_misses": dict(org_miss),
        "org_fps": dict(org_fp),
        "person_fps": dict(per_fp),
        "boundary_types": {k: dict(val) for k, val in boundary_types.items()},
        "confusion": dict(confusion),
        "by_dataset": {k: dict(val) for k, val in sorted(by_dataset_errors.items())},
        "calibration": calibration,
    }


def profile_onnx_breakdown(arm: str) -> dict:
    """Quantify artifact size breakdown, op-level ORT CPU latency, and vocabulary pruning impact."""
    from load_app import _prose

    export_dir = V29_ROOT / "exports" / arm / "int8"
    fp32_dir = V29_ROOT / "exports" / arm / "fp32"
    onnx_path = export_dir / "model.onnx"
    tok_path = export_dir / "tokenizer.json"
    cfg = v.read(export_dir / "span_config.json")

    # 1. Size breakdown of INT8 ONNX initializers
    m = onnx.load(str(onnx_path), load_external_data=False)
    size_buckets = Counter()
    for init in m.graph.initializer:
        nbytes = len(init.raw_data) if init.raw_data else int(np.prod(init.dims)) * 4
        name = init.name
        if "embedding" in name.lower() or "word_embeddings" in name.lower():
            size_buckets["embeddings_bytes"] += nbytes
        elif "head" in name.lower():
            size_buckets["span_head_bytes"] += nbytes
        elif "encoder.layer" in name.lower() or "layer." in name.lower():
            size_buckets["transformer_layers_bytes"] += nbytes
        else:
            size_buckets["other_bytes"] += nbytes
    size_buckets["onnx_file_bytes"] = onnx_path.stat().st_size
    size_buckets["tokenizer_bytes"] = tok_path.stat().st_size
    del m

    # 2. Build prose fixture texts (identical to E4 load benchmark)
    _, raw_prose, _ = _prose(40)
    fixture_texts = [line for line in raw_prose.decode("utf-8").splitlines() if line]
    tok = Tokenizer.from_file(str(tok_path))
    tau = tuple(cfg["thresholds"])
    pad_id = int(cfg.get("pad_id", 0))

    # Measure stage-by-stage latency on CPU (2 threads, matching v29_runtime.py)
    t_load0 = time.perf_counter()
    opt = ort.SessionOptions()
    opt.intra_op_num_threads = 2
    opt.inter_op_num_threads = 1
    opt.enable_profiling = True
    sess = ort.InferenceSession(str(onnx_path), opt, providers=["CPUExecutionProvider"])
    load_s = time.perf_counter() - t_load0

    t_tok = 0.0
    t_ort = 0.0
    t_dec = 0.0
    for group in v29rt._batches(fixture_texts):
        t0 = time.perf_counter()
        lines, ids, first, last = v.encode(tok, [t for _, _, t in group])
        feed = {}
        for key, seqs, pv_pad in (("ids", ids, pad_id), ("first", first, 0), ("last", last, 0)):
            a = np.full((len(seqs), max(len(s) for s in seqs)), pv_pad, dtype=np.int64)
            for i, seq in enumerate(seqs):
                a[i, : len(seq)] = seq
            feed[key] = a
        feed["mask"] = (
            np.arange(feed["ids"].shape[1])[None, :] < np.array([len(s) for s in ids])[:, None]
        ).astype(np.int64)
        t1 = time.perf_counter()
        (scores,) = sess.run(None, feed)
        t2 = time.perf_counter()
        for (_, _, _), line, sc in zip(group, lines, scores, strict=True):
            v.decode(line, sc, thresholds=tau)
        t3 = time.perf_counter()
        t_tok += t1 - t0
        t_ort += t2 - t1
        t_dec += t3 - t2

    prof_file = Path(sess.end_profiling())
    prof_events = json.loads(prof_file.read_text(encoding="utf-8"))
    prof_file.unlink(missing_ok=True)
    op_us = Counter()
    for ev in prof_events:
        if ev.get("cat") == "Node" and "dur" in ev:
            op = ev.get("args", {}).get("op_name", "Other")
            name = ev.get("name", "")
            if op in ("Gather", "Cast") and "embedding" in name.lower():
                op_us["embedding_gather"] += ev["dur"]
            elif "head" in name.lower():
                op_us["span_head"] += ev["dur"]
            elif op in ("MatMul", "Gemm", "FusedMatMul"):
                op_us["transformer_matmul"] += ev["dur"]
            elif op in ("Softmax", "LayerNormalization", "SkipLayerNormalization", "Gelu", "FastGelu", "Erf"):
                op_us["transformer_norm_act_softmax"] += ev["dur"]
            else:
                op_us["other_ops"] += ev["dur"]
    total_op_us = max(1, sum(op_us.values()))
    op_shares = {k: round(val / total_op_us, 4) for k, val in op_us.items()}
    del sess
    gc.collect()

    # 3. Empirical test of Latin+Cyrillic vocabulary pruning (on FP32 -> pruned INT8)
    tok_json = json.loads(tok_path.read_text(encoding="utf-8"))
    had_type = "type" in tok_json["model"]
    if not had_type and "unk_id" in tok_json["model"]:
        tok_json["model"]["type"] = "Unigram"
    orig_vocab = len(tok_json["model"]["vocab"])
    pruned_tok_json, keep = tt.prune_vocabulary(tok_json)
    if not had_type:
        pruned_tok_json["model"].pop("type", None)
    pruned_vocab = len(keep)

    # Check tokenization coverage on ALL 3,909 dev lines
    dev_rows, _ = v.select_dev()
    dev_texts = [r["text"] for r in dev_rows]
    with tempfile.TemporaryDirectory() as tmp:
        tmp_p = Path(tmp)
        pruned_tok_path = tmp_p / "tokenizer.json"
        pruned_tok_path.write_text(json.dumps(pruned_tok_json, ensure_ascii=False), encoding="utf-8")
        pruned_tok = Tokenizer.from_file(str(pruned_tok_path))
        unk_id = pruned_tok.token_to_id("<unk>")
        orig_unk_id = tok.token_to_id("<unk>")
        dev_unk_orig = 0
        dev_unk_pruned = 0
        dev_piece_count_diff = 0
        for txt in dev_texts:
            e1 = tok.encode(txt)
            e2 = pruned_tok.encode(txt)
            dev_unk_orig += e1.ids.count(orig_unk_id)
            dev_unk_pruned += e2.ids.count(unk_id)
            if len(e1.ids) != len(e2.ids):
                dev_piece_count_diff += 1

        # Build pruned INT8 ONNX and measure size, load time, inference time, and parity
        pruned_onnx = tmp_p / "model.onnx"
        tt.quantize_embeddings_per_row(fp32_dir / "model.onnx", pruned_onnx, rows=keep)
        pruned_pad_id = keep.index(pad_id)
        pruned_bytes = pruned_onnx.stat().st_size + pruned_tok_path.stat().st_size

        t_pl0 = time.perf_counter()
        opt2 = ort.SessionOptions()
        opt2.intra_op_num_threads = 2
        opt2.inter_op_num_threads = 1
        sess2 = ort.InferenceSession(str(pruned_onnx), opt2, providers=["CPUExecutionProvider"])
        pruned_load_s = time.perf_counter() - t_pl0

        t_ptok, t_port, t_pdec = 0.0, 0.0, 0.0
        for group in v29rt._batches(fixture_texts):
            t0 = time.perf_counter()
            lines, ids, first, last = v.encode(pruned_tok, [t for _, _, t in group])
            feed = {}
            for key, seqs, pv_pad in (("ids", ids, pruned_pad_id), ("first", first, 0), ("last", last, 0)):
                a = np.full((len(seqs), max(len(s) for s in seqs)), pv_pad, dtype=np.int64)
                for i, seq in enumerate(seqs):
                    a[i, : len(seq)] = seq
                feed[key] = a
            feed["mask"] = (
                np.arange(feed["ids"].shape[1])[None, :] < np.array([len(s) for s in ids])[:, None]
            ).astype(np.int64)
            t1 = time.perf_counter()
            (scores,) = sess2.run(None, feed)
            t2 = time.perf_counter()
            for (_, _, _), line, sc in zip(group, lines, scores, strict=True):
                v.decode(line, sc, thresholds=tau)
            t3 = time.perf_counter()
            t_ptok += t1 - t0
            t_port += t2 - t1
            t_pdec += t3 - t2
        del sess2

    return {
        "arm": arm,
        "size_breakdown": dict(size_buckets),
        "unpruned_runtime": {
            "total_mb": round((onnx_path.stat().st_size + tok_path.stat().st_size) / (1024 * 1024), 2),
            "load_s": round(load_s, 4),
            "tokenize_s": round(t_tok, 4),
            "ort_run_s": round(t_ort, 4),
            "decode_s": round(t_dec, 4),
            "total_infer_s": round(t_tok + t_ort + t_dec, 4),
            "ort_op_shares": op_shares,
        },
        "vocab_pruning_test": {
            "orig_vocab": orig_vocab,
            "pruned_vocab": pruned_vocab,
            "vocab_reduction_pct": round(100.0 * (1.0 - pruned_vocab / orig_vocab), 2),
            "dev_unk_orig": dev_unk_orig,
            "dev_unk_pruned": dev_unk_pruned,
            "dev_piece_len_diff_lines": dev_piece_count_diff,
            "pruned_total_mb": round(pruned_bytes / (1024 * 1024), 2),
            "size_saved_mb": round((onnx_path.stat().st_size + tok_path.stat().st_size - pruned_bytes) / (1024 * 1024), 2),
            "pruned_load_s": round(pruned_load_s, 4),
            "pruned_tokenize_s": round(t_ptok, 4),
            "pruned_ort_run_s": round(t_port, 4),
            "pruned_decode_s": round(t_pdec, 4),
            "pruned_total_infer_s": round(t_ptok + t_port + t_pdec, 4),
        },
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("out", type=Path)
    args = ap.parse_args()

    v.verify("e5-small", include_partial=True)
    v.verify("xlmr-base", include_partial=True)

    print("[v30_diag] Analyzing V29 dev errors & calibration...", flush=True)
    errors = {}
    for arm in ("xlmr-12l-scale", "e5-12l-distill", "e5-12l-partial"):
        errors[arm] = analyze_dev_errors(arm)
        pm = errors[arm]["person_misses"]
        of = errors[arm]["org_fps"]
        print(
            f"  [{arm}] PER non_exact={pm.get('total_non_exact',0)} (miss={pm.get('complete_miss',0)}, "
            f"sub_thr={pm.get('miss_sub_threshold_pos_logit',0)}, bnd={pm.get('boundary_error',0)}, "
            f"conf_ORG={pm.get('confused_as_ORGANIZATION',0)}) | "
            f"ORG non_exact_pred={of.get('total_non_exact_pred',0)} (pure_fp={of.get('pure_fp',0)}, "
            f"gold_LOC={of.get('overlaps_gold_LOCATION',0)}, bnd={of.get('boundary_of_same',0)}) | "
            f"ECE PER={errors[arm]['calibration']['PERSON']['ece']} ORG={errors[arm]['calibration']['ORGANIZATION']['ece']}",
            flush=True,
        )

    print("[v30_diag] Profiling ONNX artifact breakdown & vocab pruning impact...", flush=True)
    profiles = {}
    for arm in ("xlmr-12l-scale", "e5-12l-distill"):
        profiles[arm] = profile_onnx_breakdown(arm)
        u = profiles[arm]["unpruned_runtime"]
        p = profiles[arm]["vocab_pruning_test"]
        print(
            f"  [{arm}] unpruned={u['total_mb']}MB load={u['load_s']}s infer={u['total_infer_s']}s "
            f"(tok={u['tokenize_s']}s ort={u['ort_run_s']}s dec={u['decode_s']}s) ops={u['ort_op_shares']}",
            flush=True,
        )
        print(
            f"  [{arm}] pruned={p['pruned_total_mb']}MB (-{p['size_saved_mb']}MB, vocab {p['orig_vocab']}->{p['pruned_vocab']}) "
            f"load={p['pruned_load_s']}s infer={p['pruned_total_infer_s']}s dev_unk={p['dev_unk_orig']}->{p['dev_unk_pruned']}",
            flush=True,
        )

    # Record V29 decisive summary for exact baseline reference
    v29_res = v.read(V29_DOCS / "results.json")
    v29_load = v.read(V29_DOCS / "load.json")
    baseline = {
        "v29_history_files": {
            arm: {
                "org_full": v29_res["arms"][arm]["panels"]["history"]["base"]["all/ORGANIZATION"]["candidate"]["full"],
                "org_exf1": v29_res["arms"][arm]["panels"]["history"]["base"]["all/ORGANIZATION"]["paired"]["candidate"]["exact_f1"],
                "org_fp": v29_res["arms"][arm]["panels"]["history"]["base"]["all/ORGANIZATION"]["candidate"]["fp"],
                "per_full": v29_res["arms"][arm]["panels"]["history"]["base"]["all/PERSON"]["candidate"]["full"],
                "per_exf1": v29_res["arms"][arm]["panels"]["history"]["base"]["all/PERSON"]["paired"]["candidate"]["exact_f1"],
                "per_fp": v29_res["arms"][arm]["panels"]["history"]["base"]["all/PERSON"]["candidate"]["fp"],
                "all_full": v29_res["arms"][arm]["panels"]["history"]["base"]["all/ALL"]["candidate"]["full"],
                "clean_docs": v29_res["arms"][arm]["panels"]["history"]["base"]["all/ALL"]["candidate"]["clean"],
            }
            for arm in ("xlmr-12l-scale", "e5-12l-distill", "e5-12l-partial")
        },
        "v20_history_files": {
            "org_full": v29_res["arms"]["xlmr-12l-scale"]["panels"]["history"]["base"]["all/ORGANIZATION"]["base"]["full"],
            "org_exf1": v29_res["arms"]["xlmr-12l-scale"]["panels"]["history"]["base"]["all/ORGANIZATION"]["paired"]["base"]["exact_f1"],
            "org_fp": v29_res["arms"]["xlmr-12l-scale"]["panels"]["history"]["base"]["all/ORGANIZATION"]["base"]["fp"],
            "per_full": v29_res["arms"]["xlmr-12l-scale"]["panels"]["history"]["base"]["all/PERSON"]["base"]["full"],
            "per_exf1": v29_res["arms"]["xlmr-12l-scale"]["panels"]["history"]["base"]["all/PERSON"]["paired"]["base"]["exact_f1"],
            "per_fp": v29_res["arms"]["xlmr-12l-scale"]["panels"]["history"]["base"]["all/PERSON"]["base"]["fp"],
            "all_full": v29_res["arms"]["xlmr-12l-scale"]["panels"]["history"]["base"]["all/ALL"]["base"]["full"],
            "clean_docs": v29_res["arms"]["xlmr-12l-scale"]["panels"]["history"]["base"]["all/ALL"]["base"]["clean"],
        },
        "v29_load_medians": {arm: v29_load["arms"][arm]["medians"] for arm in ("xlmr-12l-scale", "e5-12l-distill")},
    }

    report = {
        "schema": "privacyguard.v30_diag.v1",
        "code_sha256": pv.file_sha256(Path(__file__)),
        "baseline": baseline,
        "dev_errors": errors,
        "runtime_profiles": profiles,
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(f"[v30_diag] Wrote {args.out}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
