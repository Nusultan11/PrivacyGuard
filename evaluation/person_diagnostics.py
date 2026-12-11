"""Comprehensive aggregate-only PERSON error analysis on dev & R2 cohorts (QR-04, QR-13).

Zero raw text is written: only aggregate metrics, score distributions, shape breakdowns,
routing splits, and boundary classifications.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "evaluation"))

import real_data  # noqa: E402
from privacyguard.detection import Detector  # noqa: E402
from privacyguard.detection_ner import (  # noqa: E402
    KAZAKH_LETTERS,
    MODEL_DIR,
    MODEL_SHA256,
    PERSON_MODEL_DIR,
    PERSON_MODEL_SHA256,
    OnnxNerModel,
)
from privacyguard.segments import Segment  # noqa: E402

_LATIN = re.compile(r"[A-Za-z]")
_CYRILLIC = re.compile(r"[\u0400-\u04ff]")
_SPACED_INIT = re.compile(r"(?:^|\s)[A-Za-zА-ЯЁӘҒҚҢӨҰҮҺІ]\s+\.\s+[A-Za-zА-ЯЁӘҒҚҢӨҰҮҺІ]")
_COMPACT_INIT = re.compile(r"(?:^|[\s\W])[A-Za-zА-ЯЁӘҒҚҢӨҰҮҺІ]\.(?:\s*[A-Za-zА-ЯЁӘҒҚҢӨҰҮҺІ]\.)?\s*[A-Za-zА-ЯЁӘҒҚҢӨҰҮҺІ]{2,}")
_TRAILING_INIT = re.compile(r"[A-Za-zА-ЯЁӘҒҚҢӨҰҮҺІ]{2,}\s+[A-Za-zА-ЯЁӘҒҚҢӨҰҮҺІ]\.(?:\s*[A-Za-zА-ЯЁӘҒҚҢӨҰҮҺІ]\.)?")
_PATRONYMIC = re.compile(r"(?:ович|евич|овна|евна|ұлы|улы|қызы|кызы)\b", re.IGNORECASE)
_TITLE_PREFIX = re.compile(
    r"^(?:Mr|Mrs|Ms|Dr|Prof|Judge|Justice|President|Minister|Advocate\s+General|Sir|Lord|Lady|"
    r"Г-н|Г-жа|Господин|Госпожа|Президент|Министр|Судья|Әкім|Төраға)\.?\s+",
    re.IGNORECASE,
)


def classify_person_shape(span: str) -> str:
    s = span.strip()
    if not s:
        return "empty"
    words = s.split()
    if _SPACED_INIT.search(s):
        return "spaced-initials-and-name"
    if _COMPACT_INIT.search(s) or _TRAILING_INIT.search(s):
        return "initials-and-name"
    if len(words) == 1:
        if s.isupper() and len(s) >= 2:
            return "one-allcaps-word"
        if s.islower():
            return "one-lowercase-word"
        if any(c in s for c in "-'’"):
            return "one-hyphen-or-apostrophe"
        return "one-capitalized-word"
    if _PATRONYMIC.search(s):
        return "name-with-patronymic"
    if all(w.isupper() for w in words if any(c.isalpha() for c in w)):
        return "multiword-allcaps"
    if any(c in s for c in "-'’"):
        return "multiword-hyphen-or-apostrophe"
    return "multiword-name"


def score_mentions(gold_spans: list[tuple[int, int]], pred_spans: list[tuple[int, int]]) -> dict:
    exact = len(set(gold_spans) & set(pred_spans))
    found = sum(any(ps < e and s < pe for ps, pe in pred_spans) for s, e in gold_spans)
    covered = sum(any(ps <= s and e <= pe for ps, pe in pred_spans) for s, e in gold_spans)
    correct = sum(any(ps < e and s < pe for s, e in gold_spans) for ps, pe in pred_spans)
    p = correct / len(pred_spans) if pred_spans else None
    r = found / len(gold_spans) if gold_spans else None
    f1 = 2 * p * r / (p + r) if p and r else (0.0 if p is not None and r is not None else None)
    ep = exact / len(pred_spans) if pred_spans else None
    er = exact / len(gold_spans) if gold_spans else None
    ef1 = 2 * ep * er / (ep + er) if ep and er else (0.0 if ep is not None and er is not None else None)
    return {
        "gold": len(gold_spans),
        "predicted": len(pred_spans),
        "precision": round(p, 4) if p is not None else None,
        "recall": round(r, 4) if r is not None else None,
        "f1": round(f1, 4) if f1 is not None else None,
        "exact_f1": round(ef1, 4) if ef1 is not None else None,
        "protected_fully": round(covered / len(gold_spans), 4) if gold_spans else None,
    }


def analyze_dataset(
    ds_id: str,
    samples: list[tuple[str, list]],
    labels_map: dict[str, str],
    aux_map: dict[str, str],
    detector: Detector,
    raw_kk: OnnxNerModel,
    raw_multi: OnnxNerModel,
    *,
    max_samples: int | None = None,
) -> dict:
    if max_samples is not None and len(samples) > max_samples:
        samples = samples[:max_samples]

    # Collect segments (split documents by newline so raw models match OnnxNerModel line-level behavior)
    # Actually Detector runs on the full sample text (or per-line in document pipeline). Let's run on each sample text.
    texts = [t for t, sp in samples if sp is not None]
    valid_samples = [(t, sp) for t, sp in samples if sp is not None]

    # Raw model predictions (threshold=0.0, scope=all)
    kk_raw_preds = raw_kk.predict(texts)
    multi_raw_preds = raw_multi.predict(texts)

    # Full packaged detector predictions
    det_findings = []
    detector.prefetch([Segment("s", t) for t in texts])
    for t in texts:
        det_findings.append(detector.detect(Segment("s", t), language="mixed"))
    detector.release()

    all_gold_per = []
    all_pred_per = []
    miss_reasons = Counter()
    miss_shapes = Counter()
    boundary_types = Counter()
    fp_reasons = Counter()
    fp_shapes = Counter()
    fp_rules = Counter()
    routing_stats = Counter()
    len_buckets = defaultdict(Counter)
    # Threshold sweeps for raw models (standalone PERSON)
    thresholds = (0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9)
    kk_sweep = {t: [0, 0, 0, 0] for t in thresholds}  # gold, pred, found, correct
    multi_sweep = {t: [0, 0, 0, 0] for t in thresholds}
    # Glued-boundary check
    glued_before = 0
    glued_pred_wider = 0

    for (text, raw_spans), findings, kk_m, multi_m in zip(valid_samples, det_findings, kk_raw_preds, multi_raw_preds):
        gold_per = []
        gold_org = []
        gold_loc = []
        for s, e, lbl in raw_spans:
            mapped = labels_map.get(lbl) or aux_map.get(lbl)
            if mapped == "PERSON":
                gold_per.append((s, e))
            elif mapped == "ORGANIZATION":
                gold_org.append((s, e))
            elif mapped == "LOCATION":
                gold_loc.append((s, e))

        pred_per = [(f.start, f.end, f.rule_id) for f in findings if f.entity_type == "PERSON"]
        pred_other = [(f.start, f.end, f.entity_type) for f in findings if f.entity_type != "PERSON"]

        all_gold_per.append(gold_per)
        all_pred_per.append([(s, e) for s, e, _ in pred_per])

        has_kk = not KAZAKH_LETTERS.isdisjoint(text)
        has_lat = _LATIN.search(text) is not None
        has_cyr = _CYRILLIC.search(text) is not None
        seg_len = len(text)
        lb = "<40" if seg_len < 40 else ("40-120" if seg_len < 120 else ("120-350" if seg_len < 350 else "350+"))

        # Sweep raw models
        for thr in thresholds:
            kp = [(s, e) for s, e, c, sc in kk_m if c == "PERSON" and sc >= thr]
            kk_sweep[thr][0] += len(gold_per)
            kk_sweep[thr][1] += len(kp)
            kk_sweep[thr][2] += sum(any(ps < e and s < pe for ps, pe in kp) for s, e in gold_per)
            kk_sweep[thr][3] += sum(any(ps < e and s < pe for s, e in gold_per) for ps, pe in kp)

            mp = [(s, e) for s, e, c, sc in multi_m if c == "PERSON" and sc >= thr]
            multi_sweep[thr][0] += len(gold_per)
            multi_sweep[thr][1] += len(mp)
            multi_sweep[thr][2] += sum(any(ps < e and s < pe for ps, pe in mp) for s, e in gold_per)
            multi_sweep[thr][3] += sum(any(ps < e and s < pe for s, e in gold_per) for ps, pe in mp)

        for s, e in gold_per:
            span_txt = text[s:e]
            shape = classify_person_shape(span_txt)
            len_buckets[lb]["gold"] += 1
            if has_kk:
                routing_stats["gold_in_kk_segment"] += 1
            else:
                routing_stats["gold_in_non_kk_segment"] += 1
            if has_lat and has_cyr:
                routing_stats["gold_in_mixed_script"] += 1
            if s > 0 and text[s - 1].islower() and text[s].isupper():
                glued_before += 1

            touching = [(ps, pe, rid) for ps, pe, rid in pred_per if ps < e and s < pe]
            if touching:
                len_buckets[lb]["found"] += 1
                if any(ps == s and pe == e for ps, pe, _ in touching):
                    boundary_types["exact"] += 1
                elif any(ps <= s and e <= pe for ps, pe, _ in touching):
                    boundary_types["pred_wider"] += 1
                    ps, pe, _ = touching[0]
                    if _TITLE_PREFIX.match(text[ps:pe]):
                        boundary_types["pred_wider_includes_title"] += 1
                    if ps < s and text[s - 1].islower() and text[s].isupper():
                        glued_pred_wider += 1
                elif any(s <= ps and pe <= e for ps, pe, _ in touching):
                    boundary_types["pred_narrower"] += 1
                else:
                    boundary_types["pred_shifted"] += 1
                continue

            # Missed by packaged detector! Diagnose why:
            len_buckets[lb]["missed"] += 1
            miss_shapes[shape] += 1
            if has_kk:
                routing_stats["missed_in_kk_segment"] += 1
            else:
                routing_stats["missed_in_non_kk_segment"] += 1
            if has_lat and has_cyr:
                routing_stats["missed_in_mixed_script"] += 1

            # Did another category cover it?
            other_hit = [cat for ps, pe, cat in pred_other if ps < e and s < pe]
            if other_hit:
                miss_reasons[f"covered_as_{other_hit[0]}"] += 1

            # Check raw_multi and raw_kk scores on this span
            m_per = [sc for ps, pe, c, sc in multi_m if c == "PERSON" and ps < e and s < pe]
            m_other = [c for ps, pe, c, sc in multi_m if c != "PERSON" and ps < e and s < pe]
            k_per = [sc for ps, pe, c, sc in kk_m if c == "PERSON" and ps < e and s < pe]
            k_other = [c for ps, pe, c, sc in kk_m if c != "PERSON" and ps < e and s < pe]

            active_per = k_per if has_kk else m_per
            active_other = k_other if has_kk else m_other
            alt_per = m_per if has_kk else k_per
            if active_per:
                best_sc = max(active_per)
                bucket = "0.70-0.80" if best_sc >= 0.7 else ("0.50-0.70" if best_sc >= 0.5 else ("0.30-0.50" if best_sc >= 0.3 else "<0.30"))
                miss_reasons[f"active_model_below_threshold_{bucket}"] += 1
            elif active_other:
                miss_reasons[f"active_model_wrong_class_{active_other[0]}"] += 1
            else:
                miss_reasons["active_model_predicted_O"] += 1

            if alt_per and max(alt_per) >= 0.5:
                miss_reasons["other_model_would_catch_ge0.5"] += 1

        # False positives
        for ps, pe, rid in pred_per:
            if any(ps < e and s < pe for s, e in gold_per):
                continue
            fp_rules[rid] += 1
            fp_shapes[classify_person_shape(text[ps:pe])] += 1
            if any(ps < e and s < pe for s, e in gold_org):
                fp_reasons["on_gold_ORGANIZATION"] += 1
            elif any(ps < e and s < pe for s, e in gold_loc):
                fp_reasons["on_gold_LOCATION"] += 1
            else:
                fp_reasons["on_nothing"] += 1

    # Aggregate overall metrics
    flat_gold = [(i, s, e) for i, gs in enumerate(all_gold_per) for s, e in gs]
    flat_pred = [(i, s, e) for i, ps in enumerate(all_pred_per) for s, e in ps]
    exact = len(set(flat_gold) & set(flat_pred))
    found = sum(any(ps < e and s < pe for ps, pe in all_pred_per[i]) for i, s, e in flat_gold)
    covered = sum(any(ps <= s and e <= pe for ps, pe in all_pred_per[i]) for i, s, e in flat_gold)
    correct = sum(any(ps < e and s < pe for s, e in all_gold_per[i]) for i, ps, pe in flat_pred)
    g_n, p_n = len(flat_gold), len(flat_pred)
    p = correct / p_n if p_n else None
    r = found / g_n if g_n else None
    f1 = 2 * p * r / (p + r) if p and r else 0.0

    def _fmt_sweep(sw):
        out = {}
        for thr, (g, pr, fd, cr) in sw.items():
            pp = cr / pr if pr else None
            rr = fd / g if g else None
            ff = 2 * pp * rr / (pp + rr) if pp and rr else 0.0
            out[str(thr)] = {"P": round(pp, 4) if pp is not None else None, "R": round(rr, 4) if rr is not None else None, "F1": round(ff, 4), "pred": pr}
        return out

    return {
        "dataset": ds_id,
        "samples": len(valid_samples),
        "gold_person": g_n,
        "pred_person": p_n,
        "packaged_person": {
            "precision": round(p, 4) if p is not None else None,
            "recall": round(r, 4) if r is not None else None,
            "f1": round(f1, 4),
            "exact_f1": round(2 * exact / (g_n + p_n), 4) if (g_n + p_n) else 0.0,
            "protected_fully": round(covered / g_n, 4) if g_n else None,
        },
        "boundary_types": dict(boundary_types),
        "glued_before_gold": glued_before,
        "glued_pred_wider": glued_pred_wider,
        "miss_reasons": dict(miss_reasons.most_common()),
        "miss_shapes": dict(miss_shapes.most_common()),
        "fp_reasons": dict(fp_reasons.most_common()),
        "fp_rules": dict(fp_rules.most_common()),
        "fp_shapes": dict(fp_shapes.most_common()),
        "routing_stats": dict(routing_stats),
        "length_buckets": {k: dict(v) for k, v in len_buckets.items()},
        "raw_kk_sweep": _fmt_sweep(kk_sweep),
        "raw_multi_sweep": _fmt_sweep(multi_sweep),
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--cache", type=Path, default=Path("/kaggle/temp/cache"))
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    args.cache.mkdir(parents=True, exist_ok=True)

    started = time.time()
    detector = Detector()
    raw_kk = OnnxNerModel(MODEL_DIR, MODEL_SHA256, labels={"PERSON": "PERSON", "ORGANIZATION": "ORGANIZATION", "LOCATION": "LOCATION"}, scope="all", threshold=0.0)
    raw_multi = OnnxNerModel(PERSON_MODEL_DIR, PERSON_MODEL_SHA256, labels={"PERSON": "PERSON", "ORGANIZATION": "ORGANIZATION", "LOCATION": "LOCATION"}, scope="all", threshold=0.0)

    registry = real_data.load_registry()
    target_ids = {
        "kaznerd-valid",
        "factrueval-2016",
        "mapa-en-dev",
        "tab-echr-dev",
        "uner-en-ewt-dev",
        "wnut17-dev",
        "fewnerd-dev",
        "btc-twitter",
        "kk-adilet-r2-20261204",
        "ru-admin-reselect-20261202",
    }
    loaded = real_data.registered_parts(
        {"datasets": [d for d in registry["datasets"] if d["id"] in target_ids]},
        args.cache,
    )
    reports = {}
    for item, samples, roles in loaded:
        ds_id = item["id"]
        role_filter = "reference" if item["role"] == "reference" else "development"
        part_samples = [s for s, r in zip(samples, roles) if r == role_filter]
        if not part_samples:
            continue
        max_n = 4000 if ds_id == "fewnerd-dev" else None
        print(f"Analyzing {ds_id} ({role_filter}): {len(part_samples)} samples...", flush=True)
        reports[f"{ds_id}/{role_filter}"] = analyze_dataset(
            ds_id, part_samples, item["labels"], item.get("auxiliary_labels", {}),
            detector, raw_kk, raw_multi, max_samples=max_n,
        )

    out_path = args.out / "person-diag.json"
    # Also run quick EDA on kk-legalrag-distant-v2 PERSON pool and OpenNyAI GitHub train/dev.spacy
    extras = {}
    try:
        import urllib.request, hashlib, spacy
        from spacy.tokens import DocBin
        nlp = spacy.blank("en")
        ny = {}
        for sp in ("train", "dev"):
            u = f"https://raw.githubusercontent.com/Legal-NLP-EkStep/legal_NER/a25ca29c876cd96d9d3a2635e424eadf95c4986a/training/Combined_Data_Judgement_Preamble_spacy_format/{sp}.spacy"
            raw = urllib.request.urlopen(u, timeout=60).read()
            db = DocBin().from_bytes(raw)
            docs = list(db.get_docs(nlp.vocab))
            lc = Counter()
            for d in docs:
                for ent in d.ents:
                    lc[ent.label_] += 1
            ny[sp] = {"sha256": hashlib.sha256(raw).hexdigest(), "bytes": len(raw), "docs": len(docs), "labels": dict(lc.most_common())}
        extras["opennyai_github"] = ny
    except Exception as exc:
        extras["opennyai_github_error"] = str(exc)

    try:
        from person_eda_sources import eda_kk_legal_person
        extras["kk_legal_person_pool"] = eda_kk_legal_person(args.cache)
    except Exception as exc:
        extras["kk_legal_person_pool_error"] = str(exc)

    out_path.write_text(json.dumps({"seconds": round(time.time() - started, 1), "reports": reports, "extras": extras}, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"Done in {time.time() - started:.1f}s -> {out_path}", flush=True)


if __name__ == "__main__":
    main()
