"""V30 cross-architecture span-level soft-logit teacher extraction (XLM-R-12L -> E5-small).

Runs an upgraded V30 XLM-R-12L teacher on all admissible v30_continue training rows on GPU
and stores compact, boundary-aware top-K span logits (gold spans + boundary neighbors + top
teacher candidate spans) in private storage outside Git (QR-02, QR-04, SR-16).
"""
from __future__ import annotations

import argparse
import json
import time
from collections import Counter
from pathlib import Path

import numpy as np
import torch
from tokenizers import Tokenizer

import provenance as pv
import v30 as v
from v29_train import _pad2d
from v30_dev import load_trained_v30


def extract_soft_teacher(
    root: Path,
    teacher_arm: str,
    out_path: Path,
    *,
    batch_size: int = 32,
    max_extra_per_row: int = 12,
    cand_logit_margin: float = -1.5,
) -> dict:
    v.verify("xlmr-base", include_partial=True)
    rows, _ = v.select_v30_continue()
    model, manifest, _ = load_trained_v30(root, teacher_arm)
    tok = Tokenizer.from_file(str(v.BACKBONES[manifest["backbone"]]["path"] / "tokenizer.json"))
    pad_id = tok.token_to_id("<pad>") if tok.token_to_id("<pad>") is not None else 0

    print(f"[soft_teacher] Extracting span logits from {teacher_arm} on {len(rows)} rows...", flush=True)
    model = model.cuda().eval()

    out_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = out_path.with_suffix(".jsonl.tmp")
    stats = Counter()
    t0 = time.monotonic()

    # Sort by length for fast batched GPU inference
    order = sorted(range(len(rows)), key=lambda idx: len(rows[idx]["text"]))

    with tmp_path.open("w", encoding="utf-8", newline="\n") as fh, torch.no_grad():
        for start in range(0, len(order), batch_size):
            batch_idx = order[start : start + batch_size]
            chunk = [rows[idx] for idx in batch_idx]
            ts_list, ids_list, first_list, last_list = v.encode(tok, [r["text"] for r in chunk])
            ids_np = _pad2d(ids_list, pad_id)
            mask_np = (
                np.arange(ids_np.shape[1])[None, :] < np.array([len(s) for s in ids_list])[:, None]
            ).astype(np.int64)
            first_np = _pad2d(first_list, 0)
            last_np = _pad2d(last_list, 0)

            with torch.amp.autocast("cuda"):
                scores = (
                    model(
                        torch.from_numpy(ids_np).cuda(non_blocking=True),
                        torch.from_numpy(mask_np).cuda(non_blocking=True),
                        torch.from_numpy(first_np).cuda(non_blocking=True),
                        torch.from_numpy(last_np).cuda(non_blocking=True),
                    )
                    .float()
                    .cpu()
                    .numpy()
                )

            for r, ts, sc in zip(chunk, ts_list, scores, strict=True):
                n = len(ts)
                aligned = v.align(ts, r["spans"])
                selected: set[tuple[int, int]] = set()
                # 1. Always include gold spans and their immediate boundary neighbors (i±1, j), (i, j±1)
                if aligned:
                    for gi, gj, _ in aligned:
                        selected.add((gi, gj))
                        for di, dj in ((-1, 0), (1, 0), (0, -1), (0, 1)):
                            ni, nj = gi + di, gj + dj
                            if 0 <= ni <= nj < n and (nj - ni) < v.WIDTH:
                                selected.add((ni, nj))

                # 2. Include top-K candidate spans with non-trivial entity log-odds (margin > cand_logit_margin)
                sub = sc[:n, :n, :]
                margins = sub[:, :, 1:].max(axis=-1) - sub[:, :, 0]
                d = np.arange(n)[None, :] - np.arange(n)[:, None]
                valid = (d >= 0) & (d < v.WIDTH) & (margins > cand_logit_margin)
                cand_coords = np.argwhere(valid)
                if len(cand_coords) > 0:
                    cand_scores = margins[cand_coords[:, 0], cand_coords[:, 1]]
                    top_idx = np.argsort(-cand_scores)[:max_extra_per_row]
                    for idx in top_idx:
                        ci, cj = int(cand_coords[idx, 0]), int(cand_coords[idx, 1])
                        selected.add((ci, cj))

                if selected:
                    soft_list = [
                        [i, j, [round(float(x), 3) for x in sub[i, j]]]
                        for i, j in sorted(selected)
                    ]
                    fh.write(
                        json.dumps({"h": v.digest(r["text"]), "soft": soft_list}, separators=(",", ":")) + "\n"
                    )
                    stats["rows_with_soft"] += 1
                    stats["total_soft_spans"] += len(soft_list)
                stats["rows_processed"] += 1

            done = min(start + batch_size, len(order))
            if done % 20480 == 0 or done == len(order):
                rate = done / max(0.1, time.monotonic() - t0)
                print(f"[soft_teacher] {done}/{len(order)} ({rate:.1f} rows/s)", flush=True)

    model.cpu()
    torch.cuda.empty_cache()
    tmp_path.replace(out_path)
    elapsed = round(time.monotonic() - t0, 1)
    meta = {
        "schema": "privacyguard.v30_soft_teacher.v1",
        "teacher_arm": teacher_arm,
        "teacher_sha256": manifest["sha256"],
        "teacher_provenance": manifest["provenance"],
        "soft_sha256": pv.file_sha256(out_path),
        "code_sha256": pv.file_sha256(Path(__file__)),
        "seconds": elapsed,
        "stats": dict(stats),
    }
    meta_path = out_path.with_suffix(".meta.json")
    meta_path.write_text(json.dumps(meta, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(f"[soft_teacher] Done in {elapsed}s -> {out_path} (spans={stats['total_soft_spans']})", flush=True)
    return meta


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("root", type=Path)
    ap.add_argument("--teacher-arm", required=True)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--batch-size", type=int, default=32)
    args = ap.parse_args()
    extract_soft_teacher(args.root, args.teacher_arm, args.out, batch_size=args.batch_size)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
