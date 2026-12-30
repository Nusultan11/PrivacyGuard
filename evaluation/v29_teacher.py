"""V29 V20-teacher inference and disagreement analysis on admissible real training rows (QR-02, SR-16).

Runs the four shipped V20 production ONNX encoders (ner-org, ner-kk, ner-person, ner-kk-person)
offline on admissible real training rows, quantifies teacher-vs-gold agreement and disagreement
by source and category, and stores private teacher spans outside Git for controlled distillation.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path

import provenance as pv
import v29 as v


def run_teacher(
    out_path: Path,
    *,
    profile: str = "v29_partial",
    target_subsets: str = "unknown_and_partial",
    max_complete_audit: int = 5000,
    batch_size: int = 128,
) -> dict:
    from privacyguard import detection_ner as ner

    v.verify("e5-small", include_partial=(profile == "v29_partial"))
    rows, _ = v.select_v29(profile=profile)
    reg = {i["id"]: i for i in v.read(Path(__file__).with_name("datasets.json"))["datasets"]}

    # Select rows for teacher inference:
    # - Always include ALL unknown-bearing rows (25,616) and ALL partial rows (40,725)
    # - Include a deterministic stratified audit sample of clean complete rows (up to max_complete_audit)
    #   for teacher-vs-gold disagreement analysis (and AI conflict masking).
    selected = []
    clean_ai_count = Counter()
    for r in rows:
        is_unk = bool(r.get("unknown"))
        is_part = bool(r.get("partial"))
        if target_subsets == "all" or is_unk or is_part:
            selected.append(r)
        elif clean_ai_count[r["dataset"]] < max_complete_audit // 10:
            clean_ai_count[r["dataset"]] += 1
            selected.append(r)

    models = ner.packaged_model()
    teacher_pins = {
        "ner-kk": ner.MODEL_SHA256,
        "ner-kk-person": ner.KK_PERSON_MODEL_SHA256,
        "ner-person": ner.PERSON_MODEL_SHA256,
        "ner-org": ner.ORG_MODEL_SHA256,
    }
    print(f"[teacher] Running V20 4-encoder stack on {len(selected)} rows (batch={batch_size})...", flush=True)

    out_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = out_path.with_suffix(".jsonl.tmp")

    # Disagreement counters per dataset and category
    stats = defaultdict(Counter)
    t0 = time.monotonic()

    with tmp_path.open("w", encoding="utf-8", newline="\n") as fh:
        for start in range(0, len(selected), batch_size):
            chunk = selected[start : start + batch_size]
            texts = [r["text"] for r in chunk]
            for m in models:
                m.prefetch(texts)
            try:
                for r in chunk:
                    text = r["text"]
                    seen = set()
                    t_spans = []
                    for m in models:
                        if not m.applies_to(text):
                            continue
                        arts = m.artifacts(text)
                        for ent in arts.entities:
                            key = (ent.start_char, ent.end_char, ent.label_)
                            if key not in seen and ent.label_ in ("PERSON", "ORGANIZATION"):
                                seen.add(key)
                                t_spans.append([ent.start_char, ent.end_char, ent.label_])
                    t_spans.sort()
                    h = v.digest(text)
                    fh.write(json.dumps({"h": h, "spans": t_spans}, separators=(",", ":")) + "\n")

                    # Disagreement analysis against gold (PERSON and ORGANIZATION)
                    ds = r["dataset"]
                    c = stats[ds]
                    c["rows"] += 1
                    unk = r.get("unknown") or []
                    gold_po = [(a, b, k) for a, b, k in r["spans"] if k in ("PERSON", "ORGANIZATION")]
                    gold_set = set(gold_po)
                    for a, b, k in gold_po:
                        c[f"gold_{k}"] += 1
                        if (a, b, k) in seen:
                            c[f"exact_agree_{k}"] += 1
                        elif any(ta < b and a < tb and tk == k for ta, tb, tk in seen):
                            c[f"boundary_diff_{k}"] += 1
                        elif any(ta < b and a < tb and tk != k for ta, tb, tk in seen):
                            c[f"type_conflict_{k}"] += 1
                        else:
                            c[f"teacher_miss_{k}"] += 1
                    for ta, tb, tk in seen:
                        c[f"teacher_{tk}"] += 1
                        if (ta, tb, tk) in gold_set:
                            continue
                        if any(ta < y and x < tb for x, y in unk):
                            c[f"teacher_in_unknown_{tk}"] += 1
                        elif r.get("partial"):
                            if not any(ta < gb and ga < tb for ga, gb, _ in r["spans"]):
                                c[f"teacher_extra_partial_{tk}"] += 1
                        elif not any(ta < gb and ga < tb for ga, gb, _ in r["spans"]):
                            c[f"teacher_extra_complete_{tk}"] += 1
            finally:
                for m in models:
                    m.release()

            done = min(start + batch_size, len(selected))
            if done % 5120 == 0 or done == len(selected):
                rate = done / max(0.1, time.monotonic() - t0)
                print(f"[teacher] {done}/{len(selected)} ({rate:.1f} rows/s)", flush=True)

    tmp_path.replace(out_path)
    elapsed = round(time.monotonic() - t0, 1)

    # Aggregate totals
    totals = Counter()
    for c in stats.values():
        totals.update(c)

    meta = {
        "schema": "privacyguard.v29_teacher_audit.v1",
        "profile": profile,
        "target_subsets": target_subsets,
        "rows_scored": len(selected),
        "seconds": elapsed,
        "teacher_models": teacher_pins,
        "spans_sha256": pv.file_sha256(out_path),
        "code_sha256": pv.file_sha256(Path(__file__)),
        "totals": dict(totals),
        "by_dataset": {k: dict(val) for k, val in sorted(stats.items())},
    }
    meta_path = out_path.with_suffix(".meta.json")
    meta_path.write_text(json.dumps(meta, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(f"[teacher] Done in {elapsed}s -> {out_path} (sha={meta['spans_sha256'][:12]})", flush=True)
    return meta


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("out", type=Path)
    ap.add_argument("--profile", choices=("v29_complete", "v29_partial"), default="v29_partial")
    ap.add_argument("--subsets", choices=("unknown_and_partial", "all"), default="unknown_and_partial")
    ap.add_argument("--max-complete-audit", type=int, default=5000)
    ap.add_argument("--batch-size", type=int, default=128)
    args = ap.parse_args()
    run_teacher(
        args.out,
        profile=args.profile,
        target_subsets=args.subsets,
        max_complete_audit=args.max_complete_audit,
        batch_size=args.batch_size,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
