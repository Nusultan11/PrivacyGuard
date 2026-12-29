"""V24 calibrated LOCATION contrast annotation & fresh E1-AI dev/confirm annotation (QR-02, QR-15, SR-16).

Resolves the V23 root-cause supervision defect: existing AI-annotated corpora (`ru-ai-complete-v3`,
`cuad-contracts-ai-v1`, `enron-business-ai-v1`, `cap-us-court-ai-v1`, `kk-v15-train-ai-20261222`,
`kk-v16-biz-train-ai-20261222`) lacked `LOCATION` annotations despite being trained with complete
7-class BIO supervision, forcing every location token to `O` and driving 37%–44% of neural FPs.

This script uses the already registered, deployable 3-class (`PERSON`, `ORGANIZATION`, `LOCATION`)
teacher ensembles:
  - Russian: 3 FactRuEval-aligned teachers (`xlm-roberta-large-ner-ru-fre`,
    `sberbank-rubert-base-ner-ru-fre`, `rubert-collection3-ner-ru-fre`) calibrated on
    `factrueval-2016/development` for PERSON, ORGANIZATION, AND LOCATION.
  - English: 3 schema-aligned teachers (`bert-large-ner-en`, `roberta-large-ner-en`,
    `distilbert-ner-en` from `h7-en-teachers-20261214`) calibrated on `tab-echr-dev` and
    `uner-en-ewt-dev` for PERSON, ORGANIZATION, AND LOCATION.
  - Kazakh: 3 KazNERD teachers (`xlm-roberta-large-kaznerd`, `kk-bert-small-morph-bpe-kaznerd`,
    `kk-bert-small-unigram-kaznerd`) calibrated on `kaznerd-valid` for PERSON, ORGANIZATION,
    AND LOCATION.

Subcommands:
  ru-loc-enrich     Calibrate RU teachers on FactRuEval dev (3 categories), enrich
                    `ru-ai-complete-v3` -> `ru-ai-complete-v4` with calibrated LOCATION spans
                    (+ uncertain masking for minority LOCATION proposals), and annotate fresh
                    RU dev/confirm inventories.
  en-kk-loc-enrich  Calibrate EN and KK teachers (3 categories), enrich CUAD/Enron/CAP and
                    KK-v15/KK-v16-biz training releases with calibrated LOCATION spans (+ uncertain
                    masking), and annotate fresh EN/KK confirm inventories.
"""

from __future__ import annotations

import argparse
import gc
import json
import platform
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "evaluation"))
sys.path.insert(0, str(ROOT / "src"))

import ai_annotation as ai  # noqa: E402
import annotation  # noqa: E402
import h7_annotate_v3 as h7  # noqa: E402
import real_data  # noqa: E402
import teacher_ft  # noqa: E402

CATS3 = ("PERSON", "ORGANIZATION", "LOCATION")
RU_TEACHERS = (
    "xlm-roberta-large-ner-ru-fre",
    "sberbank-rubert-base-ner-ru-fre",
    "rubert-collection3-ner-ru-fre",
)


def _merge_intervals(regions: set[tuple[int, int, int]], segments: list[str] | None = None) -> set[tuple[int, int, int]]:
    merged: list[tuple[int, int, int]] = []
    for i, a, b in sorted(regions):
        if a >= b:
            continue
        if merged and merged[-1][0] == i and a <= merged[-1][2]:
            merged[-1] = (i, merged[-1][1], max(b, merged[-1][2]))
        else:
            merged.append((i, a, b))
    if segments is None:
        return set(merged)
    cleaned: set[tuple[int, int, int]] = set()
    for i, a, b in merged:
        seg = segments[i]
        b = min(b, len(seg))
        a = max(0, a)
        while a < b and annotation.blank(seg[a]):
            a += 1
        while a < b and annotation.blank(seg[b - 1]):
            b -= 1
        if a < b and "\n" not in seg[a:b] and "\r" not in seg[a:b]:
            cleaned.add((i, a, b))
    return cleaned


def _subtract_mentions(
    regions: set[tuple[int, int, int]],
    mentions: set[tuple[int, int, int, str]],
    segments: list[str],
) -> set[tuple[int, int, int]]:
    """Remove any overlap between uncertain regions and accepted mentions, trimming edges."""
    by_seg: dict[int, list[tuple[int, int]]] = defaultdict(list)
    for i, s, e, _ in mentions:
        by_seg[i].append((s, e))
    for i in by_seg:
        by_seg[i].sort()
    out: set[tuple[int, int, int]] = set()
    for i, a, b in sorted(regions):
        cur = a
        seg = segments[i]
        for ms, me in by_seg.get(i, ()):
            if me <= cur:
                continue
            if ms >= b:
                break
            if cur < ms:
                s0, e0 = cur, ms
                while s0 < e0 and annotation.blank(seg[s0]):
                    s0 += 1
                while s0 < e0 and annotation.blank(seg[e0 - 1]):
                    e0 -= 1
                if s0 < e0:
                    out.add((i, s0, e0))
            cur = max(cur, me)
        if cur < b:
            s0, e0 = cur, b
            while s0 < e0 and annotation.blank(seg[s0]):
                s0 += 1
            while s0 < e0 and annotation.blank(seg[e0 - 1]):
                e0 -= 1
            if s0 < e0:
                out.add((i, s0, e0))
    return _merge_intervals(out, segments)


def _score_3cat(gold: set, predicted: set) -> dict:
    """Compute exact and overlap P/R/F1 for PERSON, ORGANIZATION, and LOCATION."""
    out = {}
    for cat in CATS3:
        g = {m for m in gold if m[3] == cat}
        p = {m for m in predicted if m[3] == cat}
        exact = len(g & p)
        ov_g = sum(1 for m in g if any(q[0] == m[0] and q[1] < m[2] and m[1] < q[2] for q in p))
        ov_p = sum(1 for m in p if any(q[0] == m[0] and q[1] < m[2] and m[1] < q[2] for q in g))

        def _prf(hit_p, hit_r, n_p, n_r):
            pr = hit_p / n_p if n_p else None
            rc = hit_r / n_r if n_r else None
            f1 = (2 * pr * rc / (pr + rc)) if (pr is not None and rc is not None and (pr + rc) > 0) else (0.0 if pr is not None and rc is not None else None)
            return {
                "precision": round(pr, 4) if pr is not None else None,
                "recall": round(rc, 4) if rc is not None else None,
                "f1": round(f1, 4) if f1 is not None else None,
            }

        out[cat] = {
            "gold": len(g),
            "predicted": len(p),
            "exact": _prf(exact, exact, len(p), len(g)),
            "overlap": _prf(ov_p, ov_g, len(p), len(g)),
        }
    return out


def _predict_ru_fast(tokenizer, model, docs: list[dict], device: str, batch_size: int = 128) -> dict[int, set]:
    """Fast length-bucketed FP16 batched inference for Russian 3-class teachers."""
    import torch

    rows = []
    for d, doc in enumerate(docs):
        for i, text in enumerate(doc["segments"]):
            if text.strip():
                rows.append((d, i, text, []))
    if not rows:
        return {d: set() for d in range(len(docs))}
    features = teacher_ft.encode(tokenizer, rows)
    # Sort by length for minimal padding waste
    order = sorted(range(len(features)), key=lambda idx: len(features[idx]["input_ids"]))
    tags_of: dict[int, list] = defaultdict(list)
    pad = tokenizer.pad_token_id or 0
    with torch.no_grad():
        for start in range(0, len(order), batch_size):
            batch = [features[idx] for idx in order[start:start + batch_size]]
            ids, mask, _ = teacher_ft.tensors(batch, pad, device)
            with torch.autocast(device_type="cuda", dtype=torch.float16, enabled=device == "cuda"):
                logits = model(input_ids=ids, attention_mask=mask).logits
            preds = logits.argmax(-1).tolist()
            for f, row_tags in zip(batch, preds):
                tags_of[f["row"]].append(list(zip(f["offsets"], row_tags)))
    per_doc: dict[int, set] = {d: set() for d in range(len(docs))}
    for n, (d, i, text, _) in enumerate(rows):
        spans = []
        for window in tags_of[n]:
            current = None
            for (s, e), tag in window:
                if s == e:
                    continue
                name = teacher_ft.LABELS[tag]
                if name == "O":
                    current = None
                    continue
                prefix, cat = name.split("-", 1)
                if current and current[2] == cat and (prefix == "I" or text[current[1]:s] == ""):
                    current[1] = e
                else:
                    current = [s, e, cat]
                    spans.append(current)
        flat_spans = [m[1:] for m in ai.flat((0, *m) for m in teacher_ft._widen(text, spans))]
        for s, e, cat in flat_spans:
            per_doc[d].add((i, s, e, cat))
    return per_doc


def _enrich_release_with_loc(
    src_bytes: bytes,
    per_teacher_preds: dict[str, dict[int, set]],
    need_loc: int = 2,
) -> tuple[bytes, dict]:
    """Preserve existing PERSON/ORGANIZATION mentions & links, add calibrated LOCATION spans,
    and mask minority LOCATION proposals into uncertain regions (QR-02)."""
    docs = list(annotation.release_rows(src_bytes, annotation.AI_FORMAT))
    lines = []
    added_loc = 0
    added_uncertain = 0
    skipped_overlap = 0
    for d, doc in enumerate(docs):
        segs = [s.text for s in doc.segments]
        existing_mentions = {(i, s, e, cat) for i, s, e, cat, _ in doc.mentions}
        existing_links = {(i, s, e): ent for i, s, e, cat, ent in doc.mentions if cat == "PERSON" and ent is not None}
        existing_unc = set(doc.uncertain)

        # Keep only LOCATION proposals from teachers
        loc_passes = {
            name: {m for m in preds[d] if m[3] == "LOCATION"}
            for name, preds in per_teacher_preds.items()
        }
        acc_loc, unc_loc = ai.ensemble(loc_passes, need=need_loc, categories=("LOCATION",))

        # Only accept LOCATION spans disjoint from existing PERSON/ORGANIZATION mentions & existing uncertain
        final_mentions = set(existing_mentions)
        for m in sorted(acc_loc):
            i, s, e, _ = m
            if any(em[0] == i and em[1] < e and s < em[2] for em in existing_mentions):
                skipped_overlap += 1
                continue
            if any(u[0] == i and u[1] < e and s < u[2] for u in existing_unc):
                skipped_overlap += 1
                continue
            final_mentions.add(m)
            added_loc += 1

        # Merge minority LOCATION proposals into uncertain, strictly disjoint from all final mentions
        merged_unc = _subtract_mentions(existing_unc | unc_loc, final_mentions, segs)
        added_uncertain += max(0, len(merged_unc) - len(existing_unc))

        row = {
            "document_id": doc.document_id,
            "source_group": doc.source_group,
            "source_record": doc.source_record,
            "source_sha256": doc.source_sha256,
            "domain": doc.domain,
            "language": doc.language,
            "segments": segs,
        }
        line = ai.release_line(
            row, final_mentions, existing_links, annotation.AI_FORMAT,
            uncertain=merged_unc, categories=list(CATS3),
        )
        lines.append(annotation.encode(line))

    out_bytes = b"".join(lines)
    # Fail-closed validation via annotation.release_rows
    validated = list(annotation.release_rows(out_bytes, annotation.AI_FORMAT))
    summary = {
        "sha256": annotation.digest(out_bytes),
        "bytes": len(out_bytes),
        "documents": len(validated),
        "segments": sum(len(d.segments) for d in validated),
        "mentions": dict(Counter(m[3] for d in validated for m in d.mentions)),
        "added_location_mentions": added_loc,
        "skipped_location_overlapping_existing": skipped_overlap,
        "uncertain_regions": sum(len(d.uncertain) for d in validated),
        "added_uncertain_regions": added_uncertain,
    }
    return out_bytes, summary


def _annotate_inventory_3cat(
    inv_path: Path,
    per_teacher_preds: dict[str, dict[int, set]],
    need_per: int = 2,
    need_org: int = 2,
    need_loc: int = 2,
) -> tuple[bytes, dict]:
    """Annotate a fresh human_documents_v1 inventory with 3 categories (PERSON, ORG, LOC) + uncertain."""
    inv = json.loads(inv_path.read_text(encoding="utf-8"))
    docs = inv["documents"]
    lines = []
    for d, row in enumerate(docs):
        segs = row["segments"]
        doc_passes = {name: preds[d] for name, preds in per_teacher_preds.items()}
        if need_per == need_org == need_loc:
            acc, unc = ai.ensemble(doc_passes, need=need_org, categories=CATS3)
        else:
            # Per-category vote thresholds (e.g., EN 2/3 PERSON, 3/3 ORG, 2/3 LOC)
            acc2, unc2 = ai.ensemble(doc_passes, need=2, categories=CATS3)
            acc3, unc3 = ai.ensemble(doc_passes, need=3, categories=CATS3)
            acc = set()
            for m in acc2:
                if (m[3] == "PERSON" and need_per <= 2) or (m[3] == "ORGANIZATION" and need_org <= 2) or (m[3] == "LOCATION" and need_loc <= 2):
                    acc.add(m)
            for m in acc3:
                if m[3] == "ORGANIZATION" and need_org == 3:
                    acc.add(m)
            # Any 2/3 ORG not reaching 3/3 becomes uncertain (QR-02)
            demoted_org = {(m[0], m[1], m[2]) for m in acc2 if m[3] == "ORGANIZATION" and m not in acc}
            unc = _subtract_mentions(unc2 | unc3 | demoted_org, acc, segs)

        # Mask disputed boundary extensions for all 3 categories
        winners = defaultdict(list)
        for i, a, b, _ in acc:
            winners[i].append((a, b))
        ext_unc = set(unc)
        for spans in doc_passes.values():
            for i, a, b, label in spans:
                if label not in CATS3 or (i, a, b, label) in acc:
                    continue
                hits = sorted((x, y) for x, y in winners[i] if x < b and a < y)
                if not hits:
                    continue
                cur = a
                for x, y in hits + [(b, b)]:
                    end = min(x, b)
                    while cur < end and annotation.blank(segs[i][cur]):
                        cur += 1
                    while cur < end and annotation.blank(segs[i][end - 1]):
                        end -= 1
                    if cur < end:
                        ext_unc.add((i, cur, end))
                    cur = max(cur, y)
        final_unc = _subtract_mentions(ext_unc, acc, segs)
        links = teacher_ft.link_people({"segments": segs}, acc)
        line = ai.release_line(row, acc, links, annotation.AI_FORMAT, uncertain=final_unc, categories=list(CATS3))
        lines.append(annotation.encode(line))

    out_bytes = b"".join(lines)
    validated = list(annotation.release_rows(out_bytes, annotation.AI_FORMAT))
    summary = {
        "sha256": annotation.digest(out_bytes),
        "bytes": len(out_bytes),
        "documents": len(validated),
        "segments": sum(len(d.segments) for d in validated),
        "mentions": dict(Counter(m[3] for d in validated for m in d.mentions)),
        "uncertain_regions": sum(len(d.uncertain) for d in validated),
    }
    return out_bytes, summary


def cmd_ru_loc_enrich(args) -> int:
    import torch

    started = time.time()
    device = "cuda" if torch.cuda.is_available() else "cpu"
    teachers = teacher_ft.registered_teachers(list(RU_TEACHERS), args.teacher_root)
    item, parts = teacher_ft.factrueval(args.cache)
    dev_docs = parts["development"]
    gold_dev = {(f"{d}:{i}", s, e, c) for d, doc in enumerate(dev_docs) for i, s, e, c in doc["gold"] if c in CATS3}

    # 1. Calibrate all 3 Russian teachers on FactRuEval dev (PERSON, ORG, LOCATION)
    dev_preds: dict[str, dict[int, set]] = {}
    for mid, (_, tdir) in teachers.items():
        tok, mdl = teacher_ft.load_teacher(tdir, device)
        dev_preds[mid] = _predict_ru_fast(tok, mdl, dev_docs, device, batch_size=args.batch_size)
        del mdl
        if device == "cuda":
            torch.cuda.empty_cache()

    cal_rules = {}
    for need in (2, 3):
        pred_all = set()
        for d in range(len(dev_docs)):
            doc_p = {m: dev_preds[m][d] for m in dev_preds}
            acc, _ = ai.ensemble(doc_p, need=need, categories=CATS3)
            for i, s, e, c in acc:
                pred_all.add((f"{d}:{i}", s, e, c))
        cal_rules[f"vote>={need}"] = _score_3cat(gold_dev, pred_all)

    single_scores = {}
    for mid, preds in dev_preds.items():
        p_all = {(f"{d}:{i}", s, e, c) for d, ms in preds.items() for i, s, e, c in ms}
        single_scores[mid] = _score_3cat(gold_dev, p_all)

    v2_q = cal_rules["vote>=2"]
    loc_gate_passed = (
        (v2_q["LOCATION"]["overlap"]["precision"] or 0.0) >= 0.85
        and (v2_q["LOCATION"]["overlap"]["recall"] or 0.0) >= 0.80
        and (v2_q["PERSON"]["overlap"]["precision"] or 0.0) >= 0.90
        and (v2_q["ORGANIZATION"]["overlap"]["precision"] or 0.0) >= 0.85
    )
    cal_report = {
        "schema": "privacyguard.v24_loc_calibration.v1",
        "language": "ru",
        "benchmark": {"dataset": item["id"], "part": "development", "sha256": item["sha256"], "documents": len(dev_docs)},
        "teachers": {m: {"revision": spec["revision"], "licence": spec["licence"]} for m, (spec, _) in teachers.items()},
        "single_teachers": single_scores,
        "ensemble": cal_rules,
        "chosen_rule": "vote>=2",
        "gate_passed": loc_gate_passed,
        "device": device,
        "seconds": round(time.time() - started, 1),
    }
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "ru-loc-calibration.json").write_text(json.dumps(cal_report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"ru_cal_gate_passed": loc_gate_passed, "vote2": v2_q}, indent=2), flush=True)
    if not loc_gate_passed:
        raise SystemExit("Russian 3-category LOCATION calibration gate failed")

    # 2. Load ru-ai-complete-v3 + any fresh RU inventories
    reg = {x["id"]: x for x in real_data.load_registry()["datasets"]}
    v3_bytes = real_data.fetch(reg["ru-ai-complete-v3"], args.cache)
    v3_docs = [{"segments": [s.text for s in d.segments]} for d in annotation.release_rows(v3_bytes, annotation.AI_FORMAT)]

    extra_invs: list[tuple[str, Path, list[dict]]] = []
    for inv_spec in (args.inventories or ()):
        name, p_str = inv_spec.split("=", 1)
        inv_path = Path(p_str)
        inv_data = json.loads(inv_path.read_text(encoding="utf-8"))
        extra_invs.append((name, inv_path, inv_data["documents"]))

    # Run each teacher ONCE across all RU docs (v3 + fresh inventories)
    v3_preds: dict[str, dict[int, set]] = {}
    inv_preds: dict[str, dict[str, dict[int, set]]] = {name: {} for name, _, _ in extra_invs}
    for mid, (_, tdir) in teachers.items():
        t0 = time.time()
        tok, mdl = teacher_ft.load_teacher(tdir, device)
        v3_preds[mid] = _predict_ru_fast(tok, mdl, v3_docs, device, batch_size=args.batch_size)
        for name, _, idocs in extra_invs:
            inv_preds[name][mid] = _predict_ru_fast(tok, mdl, idocs, device, batch_size=args.batch_size)
        del mdl
        gc.collect()
        if device == "cuda":
            torch.cuda.empty_cache()
        print(f"[ru-loc-enrich] {mid} done in {time.time() - t0:.1f}s", flush=True)

    priv = args.out / "private"
    priv.mkdir(parents=True, exist_ok=True)
    v4_bytes, v4_summary = _enrich_release_with_loc(v3_bytes, v3_preds, need_loc=2)
    (priv / "ru-ai-complete-v4-release.jsonl").write_bytes(v4_bytes)

    releases_report = {"ru-ai-complete-v4": v4_summary}
    for name, inv_path, _ in extra_invs:
        out_b, summ = _annotate_inventory_3cat(inv_path, inv_preds[name], need_per=2, need_org=2, need_loc=2)
        (priv / f"{name}.jsonl").write_bytes(out_b)
        releases_report[name] = summ

    report = {
        "schema": "privacyguard.v24_loc_annotate.v1",
        "language": "ru",
        "teachers": list(RU_TEACHERS),
        "calibration": cal_report,
        "releases": releases_report,
        "seconds": round(time.time() - started, 1),
    }
    (args.out / "ru-loc-annotate-report.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"done": "ru-loc-enrich", "releases": releases_report}, indent=2), flush=True)
    return 0


def cmd_en_kk_loc_enrich(args) -> int:
    import torch
    from huggingface_hub import snapshot_download

    started = time.time()
    device = "cuda" if torch.cuda.is_available() else "cpu"
    reg = {x["id"]: x for x in real_data.load_registry()["datasets"]}
    priv = args.out / "private"
    priv.mkdir(parents=True, exist_ok=True)
    args.out.mkdir(parents=True, exist_ok=True)

    # --- ENGLISH ---
    en_cal_report = None
    en_releases = {}
    if not args.skip_en:
        en_specs = teacher_ft.annotation_specs(list(h7.EN_TEACHERS))
        en_cal_report = {"schema": "privacyguard.v24_loc_calibration.v1", "language": "en", "benchmarks": {}}
        en_dev_sets = {}
        for ds_id in ("tab-echr-dev", "uner-en-ewt-dev"):
            item = reg[ds_id]
            data = real_data.fetch(item, args.cache)
            labels = {**item.get("auxiliary_labels", {}), **item["labels"]}
            docs, _ = ai.gold_documents(ds_id, real_data.dataset_samples(item, data, None), labels, preserve_offsets=False)
            en_dev_sets[ds_id] = (item, docs)

        en_train_ids = ("cuad-contracts-ai-v1", "enron-business-ai-v1", "cap-us-court-ai-v1")
        en_train_raw = {}
        en_train_docs = {}
        for ds_id in en_train_ids:
            raw_b = real_data.fetch(reg[ds_id], args.cache)
            en_train_raw[ds_id] = raw_b
            en_train_docs[ds_id] = [{"segments": [s.text for s in d.segments]} for d in annotation.release_rows(raw_b, annotation.AI_FORMAT)]

        en_inv_docs = None
        if args.en_inventory:
            en_inv_docs = json.loads(args.en_inventory.read_text(encoding="utf-8"))["documents"]

        en_dev_preds: dict[str, dict[str, dict[int, set]]] = {ds_id: {} for ds_id in en_dev_sets}
        en_train_preds: dict[str, dict[str, dict[int, set]]] = {ds_id: {} for ds_id in en_train_ids}
        en_inv_preds: dict[str, dict[int, set]] = {}

        for mid in h7.EN_TEACHERS:
            t0 = time.time()
            tpath = str(args.en_teacher_root / mid)
            for ds_id, (_, docs) in en_dev_sets.items():
                en_dev_preds[ds_id][mid] = h7.predict_docs(tpath, en_specs[mid], docs, batch_size=args.batch_size)
            for ds_id in en_train_ids:
                en_train_preds[ds_id][mid] = h7.predict_docs(tpath, en_specs[mid], en_train_docs[ds_id], batch_size=args.batch_size)
            if en_inv_docs is not None:
                en_inv_preds[mid] = h7.predict_docs(tpath, en_specs[mid], en_inv_docs, batch_size=args.batch_size)
            print(f"[en-loc-enrich] {mid} done in {time.time() - t0:.1f}s", flush=True)

        for ds_id, (item, docs) in en_dev_sets.items():
            gold = {(f"{d}:{i}", s, e, c) for d, doc in enumerate(docs) for i, s, e, c in doc["gold"] if c in CATS3}
            pred2 = set()
            for d in range(len(docs)):
                acc, _ = ai.ensemble({m: en_dev_preds[ds_id][m][d] for m in h7.EN_TEACHERS}, need=2, categories=CATS3)
                for i, s, e, c in acc:
                    pred2.add((f"{d}:{i}", s, e, c))
            en_cal_report["benchmarks"][ds_id] = {"sha256": item["sha256"], "vote>=2": _score_3cat(gold, pred2)}
        (args.out / "en-loc-calibration.json").write_text(json.dumps(en_cal_report, indent=2) + "\n", encoding="utf-8")

        for src_id, dst_name in (
            ("cuad-contracts-ai-v1", "cuad-contracts-ai-v2-release.jsonl"),
            ("enron-business-ai-v1", "enron-business-ai-v2-release.jsonl"),
            ("cap-us-court-ai-v1", "cap-us-court-ai-v2-release.jsonl"),
        ):
            out_b, summ = _enrich_release_with_loc(en_train_raw[src_id], en_train_preds[src_id], need_loc=2)
            (priv / dst_name).write_bytes(out_b)
            en_releases[dst_name] = summ

        if args.en_inventory:
            out_b, summ = _annotate_inventory_3cat(args.en_inventory, en_inv_preds, need_per=2, need_org=3, need_loc=2)
            (priv / "en-v24-confirm-e1ai-20261228.jsonl").write_bytes(out_b)
            en_releases["en-v24-confirm-e1ai-20261228"] = summ
    elif (args.out / "en-loc-calibration.json").is_file():
        en_cal_report = json.loads((args.out / "en-loc-calibration.json").read_text(encoding="utf-8"))

    # --- KAZAKH ---
    kk_specs = teacher_ft.annotation_specs(list(h7.KK_TEACHERS))
    kk_item = reg["kaznerd-valid"]
    kk_dev_data = real_data.fetch(kk_item, args.cache)
    kk_labels = {**kk_item.get("auxiliary_labels", {}), **kk_item["labels"]}
    kk_dev_docs, _ = ai.gold_documents("kaznerd-valid", real_data.dataset_samples(kk_item, kk_dev_data, None), kk_labels, preserve_offsets=False)
    kk_dev_sample = kk_dev_docs[:1500]  # deterministic prefix for fast LOCATION calibration

    kk_train_ids = ("kk-v15-train-ai-20261222", "kk-v16-biz-train-ai-20261222")
    kk_train_raw = {}
    kk_train_docs = {}
    for ds_id in kk_train_ids:
        raw_b = real_data.fetch(reg[ds_id], args.cache)
        kk_train_raw[ds_id] = raw_b
        kk_train_docs[ds_id] = [{"segments": [s.text for s in d.segments]} for d in annotation.release_rows(raw_b, annotation.AI_FORMAT)]

    kk_inv_docs = None
    if args.kk_inventory:
        kk_inv_docs = json.loads(args.kk_inventory.read_text(encoding="utf-8"))["documents"]

    kk_dev_preds: dict[str, dict[int, set]] = {}
    kk_train_preds: dict[str, dict[str, dict[int, set]]] = {ds_id: {} for ds_id in kk_train_ids}
    kk_inv_preds: dict[str, dict[int, set]] = {}

    for mid in h7.KK_TEACHERS:
        t0 = time.time()
        spec = kk_specs[mid]
        mpath = snapshot_download(spec["repo"], revision=spec["revision"])
        kk_dev_preds[mid] = h7.predict_docs(mpath, spec, kk_dev_sample, batch_size=args.batch_size)
        for ds_id in kk_train_ids:
            kk_train_preds[ds_id][mid] = h7.predict_docs(mpath, spec, kk_train_docs[ds_id], batch_size=args.batch_size)
        if kk_inv_docs is not None:
            kk_inv_preds[mid] = h7.predict_docs(mpath, spec, kk_inv_docs, batch_size=args.batch_size)
        print(f"[kk-loc-enrich] {mid} done in {time.time() - t0:.1f}s", flush=True)

    kk_gold = {(f"{d}:{i}", s, e, c) for d, doc in enumerate(kk_dev_sample) for i, s, e, c in doc["gold"] if c in CATS3}
    kk_pred2 = set()
    for d in range(len(kk_dev_sample)):
        acc, _ = ai.ensemble({m: kk_dev_preds[m][d] for m in h7.KK_TEACHERS}, need=2, categories=CATS3)
        for i, s, e, c in acc:
            kk_pred2.add((f"{d}:{i}", s, e, c))
    kk_cal_report = {
        "schema": "privacyguard.v24_loc_calibration.v1",
        "language": "kk",
        "benchmark": {"dataset": "kaznerd-valid", "sha256": kk_item["sha256"], "documents": len(kk_dev_sample)},
        "vote>=2": _score_3cat(kk_gold, kk_pred2),
    }
    (args.out / "kk-loc-calibration.json").write_text(json.dumps(kk_cal_report, indent=2) + "\n", encoding="utf-8")

    kk_releases = {}
    for src_id, dst_name in (
        ("kk-v15-train-ai-20261222", "kk-v15-train-ai-v2-release.jsonl"),
        ("kk-v16-biz-train-ai-20261222", "kk-v16-biz-train-ai-v2-release.jsonl"),
    ):
        out_b, summ = _enrich_release_with_loc(kk_train_raw[src_id], kk_train_preds[src_id], need_loc=2)
        (priv / dst_name).write_bytes(out_b)
        kk_releases[dst_name] = summ

    if args.kk_inventory:
        out_b, summ = _annotate_inventory_3cat(args.kk_inventory, kk_inv_preds, need_per=2, need_org=2, need_loc=2)
        (priv / "kk-v24-confirm-e1ai-20261228.jsonl").write_bytes(out_b)
        kk_releases["kk-v24-confirm-e1ai-20261228"] = summ

    report = {
        "schema": "privacyguard.v24_en_kk_loc_annotate.v1",
        "en_calibration": en_cal_report,
        "kk_calibration": kk_cal_report,
        "en_releases": en_releases,
        "kk_releases": kk_releases,
        "seconds": round(time.time() - started, 1),
    }
    (args.out / "en-kk-loc-annotate-report.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"done": "en-kk-loc-enrich", "en": en_releases, "kk": kk_releases}, indent=2), flush=True)
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_ru = sub.add_parser("ru-loc-enrich")
    p_ru.add_argument("--teacher-root", type=Path, required=True)
    p_ru.add_argument("--cache", type=Path, required=True)
    p_ru.add_argument("--out", type=Path, required=True)
    p_ru.add_argument("--batch-size", type=int, default=128)
    p_ru.add_argument("--inventories", nargs="*", default=[], help="name=path pairs for fresh RU inventories")

    p_ek = sub.add_parser("en-kk-loc-enrich")
    p_ek.add_argument("--en-teacher-root", type=Path, required=True)
    p_ek.add_argument("--cache", type=Path, required=True)
    p_ek.add_argument("--out", type=Path, required=True)
    p_ek.add_argument("--batch-size", type=int, default=64)
    p_ek.add_argument("--en-inventory", type=Path, default=None)
    p_ek.add_argument("--kk-inventory", type=Path, default=None)
    p_ek.add_argument("--skip-en", action="store_true")

    args = parser.parse_args()
    if args.cmd == "ru-loc-enrich":
        return cmd_ru_loc_enrich(args)
    return cmd_en_kk_loc_enrich(args)


if __name__ == "__main__":
    raise SystemExit(main())
