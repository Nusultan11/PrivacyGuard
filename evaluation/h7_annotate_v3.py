"""Schema-aligned ai-annotation-v3 teacher ensembles for Kazakh and English (QR-15).

Uses registered, deployable Hugging Face encoders (`evaluation/models.json` `annotation_models`),
votes with `ai_annotation.ensemble` (2-of-3 majority; disagreements become `uncertain` regions so
unknown tokens never supply negative supervision under QR-02), verifies every release with
`annotation.release_rows`, and writes aggregate-only receipts (QR-04, SR-16).

Subcommands:
    kk-annotate  Calibrate the 3 KazNERD encoders on kaznerd-valid (PERSON+ORG+LOC contrast) and
                 annotate `kk-legal-complete-v2` (200 acts, unglue-v1 view).
    en-fit       Fine-tune 3 diverse deployable English encoders on admitted E1 English training sets
                 (`tab-echr-train`, `uner-en-ewt-train`, `masc-3.0.0-train`, sampled `fewnerd-train`)
                 to align with PrivacyGuard's PERSON/ORGANIZATION/LOCATION schema.
    en-annotate  Calibrate the 3 schema-aligned English teachers on `tab-echr-dev` and `uner-en-ewt-dev`
                 and annotate CAP, CUAD, and Enron training inventories.
"""

from __future__ import annotations

import argparse
import gc
import hashlib
import json
import platform
import random
import re
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "evaluation"))
sys.path.insert(0, str(ROOT / "src"))

import ai_annotation as ai  # noqa: E402
import annotate_run as ar  # noqa: E402
import annotation  # noqa: E402
import real_data  # noqa: E402
import teacher_ft  # noqa: E402
from privacyguard.detection_ner import glue_view, view_offsets  # noqa: E402

KK_TEACHERS = (
    "xlm-roberta-large-kaznerd",
    "kk-bert-small-morph-bpe-kaznerd",
    "kk-bert-small-unigram-kaznerd",
)
EN_TEACHERS = (
    "distilbert-ner-en",
    "bert-large-ner-en",
    "roberta-large-ner-en",
)

_NER_MAP3 = {
    "PERSON": "PERSON", "PER": "PERSON",
    "ORGANISATION": "ORGANIZATION", "ORGANIZATION": "ORGANIZATION", "ORG": "ORGANIZATION", "MEDIA": "ORGANIZATION",
    "LOCATION": "LOCATION", "LOC": "LOCATION", "GPE": "LOCATION", "GEOPOLIT": "LOCATION",
}


def _decode_spans_3cat(seg: str, offsets, label_ids, id2label: dict[int, str]):
    spans = []
    cur_cat, cur_s, cur_e = None, None, None
    for (s, e), lid in zip(offsets, label_ids):
        if s == e:
            continue
        s, e = int(s), int(e)
        while s < e and seg[s].isspace():
            s += 1
        if s >= e:
            continue
        raw = id2label.get(int(lid), "O")
        if raw == "O" or "-" not in raw:
            if cur_cat is not None:
                spans.append((cur_s, cur_e, cur_cat))
                cur_cat = None
            continue
        prefix, tag = raw.split("-", 1)
        cat = _NER_MAP3.get(tag.upper())
        if cat is None:
            if cur_cat is not None:
                spans.append((cur_s, cur_e, cur_cat))
                cur_cat = None
            continue
        same_word = cur_cat == cat and s <= cur_e
        if (prefix == "B" and not same_word) or cur_cat != cat:
            if cur_cat is not None:
                spans.append((cur_s, cur_e, cur_cat))
            cur_cat, cur_s, cur_e = cat, s, e
        else:
            cur_e = max(cur_e, e)
    if cur_cat is not None:
        spans.append((cur_s, cur_e, cur_cat))
    snapped = []
    for s, e, cat in spans:
        while s > 0 and ai._word(seg[s - 1]) and ai._word(seg[s]):
            s -= 1
        while e < len(seg) and ai._word(seg[e]) and ai._word(seg[e - 1]):
            e += 1
        s, e = ai.trim(seg, s, e)
        if s < e:
            snapped.append((s, e, cat))
    return [(m[1], m[2], m[3]) for m in ai.flat([(0, s, e, c) for s, e, c in snapped])]


def _decode_word_3cat(seg: str, word_matches, word_tags):
    spans = []
    cur_cat, cur_s, cur_e = None, None, None
    for m, raw in zip(word_matches, word_tags):
        if raw == "O" or "-" not in raw:
            if cur_cat is not None:
                spans.append((cur_s, cur_e, cur_cat))
                cur_cat = None
            continue
        prefix, tag = raw.split("-", 1)
        cat = _NER_MAP3.get(tag.upper())
        if cat is None:
            if cur_cat is not None:
                spans.append((cur_s, cur_e, cur_cat))
                cur_cat = None
            continue
        if prefix == "B" or cur_cat != cat:
            if cur_cat is not None:
                spans.append((cur_s, cur_e, cur_cat))
            cur_cat, cur_s, cur_e = cat, m.start(), m.end()
        else:
            cur_e = m.end()
    if cur_cat is not None:
        spans.append((cur_s, cur_e, cur_cat))
    snapped = []
    for s, e, cat in spans:
        s, e = ai.trim(seg, s, e)
        if s < e:
            snapped.append((s, e, cat))
    return [(m[1], m[2], m[3]) for m in ai.flat([(0, s, e, c) for s, e, c in snapped])]


def _load_hf_model(model_path: str, spec: dict, dev):
    import torch
    from tokenizers.processors import Sequence, TemplateProcessing
    from transformers import AutoModelForTokenClassification, AutoTokenizer, PreTrainedTokenizerFast

    model = AutoModelForTokenClassification.from_pretrained(model_path).to(dev)
    if dev.type == "cuda":
        model = model.half()
    model.eval()
    try:
        tokenizer = AutoTokenizer.from_pretrained(model_path, use_fast=True)
    except ValueError:
        tok_file = Path(model_path) / "tokenizer.json"
        tok_cfg = {}
        cfg_file = Path(model_path) / "tokenizer_config.json"
        if cfg_file.is_file():
            tok_cfg = json.loads(cfg_file.read_text(encoding="utf-8"))
        tokenizer = PreTrainedTokenizerFast(tokenizer_file=str(tok_file))
        for attr in ("cls_token", "sep_token", "pad_token", "unk_token", "mask_token"):
            val = tok_cfg.get(attr)
            if isinstance(val, dict):
                val = val.get("content")
            if isinstance(val, str):
                setattr(tokenizer, attr, val)
        for attr, candidates in (
            ("cls_token", ("[CLS]", "<cls>", "<bos>", "<s>")),
            ("sep_token", ("[SEP]", "<sep>", "<eos>", "</s>")),
            ("pad_token", ("[PAD]", "<pad>")),
            ("unk_token", ("[UNK]", "<unk>")),
        ):
            if getattr(tokenizer, f"{attr}_id", None) is None:
                vocab = tokenizer.get_vocab()
                for cand in candidates:
                    if cand in vocab:
                        setattr(tokenizer, attr, cand)
                        break
        if tokenizer.pad_token_id is None:
            pad_id = getattr(model.config, "pad_token_id", 0) or 0
            tokenizer.pad_token = tokenizer.convert_ids_to_tokens(pad_id) or tokenizer.eos_token or "[PAD]"
        if tokenizer.cls_token_id is not None and tokenizer.sep_token_id is not None:
            if not tokenizer("test")["input_ids"] or tokenizer("test")["input_ids"][0] != tokenizer.cls_token_id:
                tpl = TemplateProcessing(
                    single=f"{tokenizer.cls_token} $A {tokenizer.sep_token}",
                    pair=f"{tokenizer.cls_token} $A {tokenizer.sep_token} $B:1 {tokenizer.sep_token}:1",
                    special_tokens=[
                        (tokenizer.cls_token, tokenizer.cls_token_id),
                        (tokenizer.sep_token, tokenizer.sep_token_id),
                    ],
                )
                existing = tokenizer._tokenizer.post_processor
                tokenizer._tokenizer.post_processor = Sequence([existing, tpl]) if existing is not None else tpl
    id2label = {int(k): v for k, v in model.config.id2label.items()}
    if spec.get("runtime", {}).get("io_labels"):
        id2label = {k: v if v == "O" or "-" in v else f"I-{v}" for k, v in id2label.items()}
    return model, tokenizer, id2label


def predict_docs(model_path: str, spec: dict, docs: list[dict], *, unglue: bool = False, batch_size: int = 32) -> dict[int, set]:
    import torch

    dev = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    model, tokenizer, id2label = _load_hf_model(model_path, spec, dev)
    max_len = min(getattr(model.config, "max_position_embeddings", 512) - 2, 510)
    word_split = bool(spec.get("runtime", {}).get("word_split"))
    word_re = re.compile(r"\S+")

    items = []
    origins = {}
    for d_idx, doc in enumerate(docs):
        for s_idx, raw_seg in enumerate(doc["segments"]):
            if not raw_seg.strip():
                continue
            if unglue:
                seg, origin = glue_view(raw_seg)
                origins[(d_idx, s_idx)] = origin
            else:
                seg = raw_seg
            items.append((d_idx, s_idx, seg))

    per_doc: dict[int, set] = {d_idx: set() for d_idx in range(len(docs))}
    with torch.no_grad():
        for start in range(0, len(items), batch_size):
            batch = items[start:start + batch_size]
            if word_split:
                matches_batch = [list(word_re.finditer(seg)) for _, _, seg in batch]
                words_batch = [[m.group(0) for m in ms] or [""] for ms in matches_batch]
                enc = tokenizer(
                    words_batch, is_split_into_words=True, return_overflowing_tokens=True,
                    truncation=True, max_length=max_len, stride=64, padding=True, return_tensors="pt",
                )
                overflow = enc.pop("overflow_to_sample_mapping").tolist()
                word_id_lists = [enc.word_ids(w) for w in range(len(overflow))]
                enc = {k: v.to(dev) for k, v in enc.items()}
                preds = model(**enc).logits.argmax(dim=-1).cpu().tolist()
                merged = defaultdict(list)
                for win_idx, sample_idx in enumerate(overflow):
                    d_idx, s_idx, seg = batch[sample_idx]
                    ms = matches_batch[sample_idx]
                    if not ms:
                        continue
                    wtags = ["O"] * len(ms)
                    seen = set()
                    for wid, pid in zip(word_id_lists[win_idx], preds[win_idx]):
                        if wid is not None and wid < len(ms) and wid not in seen:
                            seen.add(wid)
                            wtags[wid] = id2label.get(int(pid), "O")
                    merged[(d_idx, s_idx, seg)].extend(_decode_word_3cat(seg, ms, wtags))
            else:
                texts = [seg for _, _, seg in batch]
                enc = tokenizer(
                    texts, return_offsets_mapping=True, return_overflowing_tokens=True,
                    truncation=True, max_length=max_len, stride=64, padding=True, return_tensors="pt",
                )
                overflow = enc.pop("overflow_to_sample_mapping").tolist()
                offsets = enc.pop("offset_mapping").tolist()
                if getattr(model.config, "model_type", "") == "distilbert":
                    enc.pop("token_type_ids", None)
                enc = {k: v.to(dev) for k, v in enc.items()}
                preds = model(**enc).logits.argmax(dim=-1).cpu().tolist()
                merged = defaultdict(list)
                for win_idx, sample_idx in enumerate(overflow):
                    d_idx, s_idx, seg = batch[sample_idx]
                    merged[(d_idx, s_idx, seg)].extend(_decode_spans_3cat(seg, offsets[win_idx], preds[win_idx], id2label))
            for (d_idx, s_idx, _seg), spans in merged.items():
                origin = origins.get((d_idx, s_idx))
                for s, e, cat in spans:
                    if origin is not None:
                        s, e = view_offsets(origin, s, e)
                    per_doc[d_idx].add((s_idx, s, e, cat))
    del model
    if torch.cuda.is_available():
        torch.cuda.empty_cache()
    gc.collect()
    return {k: set(ai.flat(v)) for k, v in per_doc.items()}


def _ensemble_cat(passes: dict[str, set], *, per_need: int = 2, org_need: int = 3):
    """Category-specific quorum over ai.ensemble: PERSON requires `per_need`, ORGANIZATION requires
    `org_need` (unanimous 3/3 for high precision); every non-quorum candidate becomes an `uncertain`
    region (merged disjoint intervals) so disagreements never teach false negatives (QR-02)."""
    acc_p, unc_p = ai.ensemble(passes, need=per_need, categories=("PERSON",))
    acc_o, unc_o = ai.ensemble(passes, need=org_need, categories=("ORGANIZATION",))
    acc = set(ai.flat(acc_p | acc_o))
    raw_unc = sorted(u for u in (unc_p | unc_o) if not any(a[0] == u[0] and a[1] < u[2] and u[1] < a[2] for a in acc))
    merged_unc = []
    for seg_i, s, e in raw_unc:
        if merged_unc and merged_unc[-1][0] == seg_i and s <= merged_unc[-1][2]:
            merged_unc[-1] = (seg_i, merged_unc[-1][1], max(merged_unc[-1][2], e))
        else:
            merged_unc.append((seg_i, s, e))
    return acc, set(merged_unc)


def _score_ensemble(docs: list[dict], passes: dict[str, dict[int, set]], *, drop_single_lower: bool = False,
                    per_need: int = 2, org_need: int = 2):
    gold = {(f"{k}:{m[0]}", *m[1:]) for k, d in enumerate(docs) for m in d["gold"]}
    single = {}
    for m, per in passes.items():
        pred = {(f"{k}:{x[0]}", *x[1:]) for k in range(len(docs)) for x in per[k] if x[3] in ai.CATEGORIES}
        single[m] = ai.score(gold, pred)
    ens_pred, ens_unc = set(), 0
    for k, doc in enumerate(docs):
        if per_need == org_need:
            acc, unc = ai.ensemble({m: passes[m][k] for m in passes}, need=per_need)
        else:
            acc, unc = _ensemble_cat({m: passes[m][k] for m in passes}, per_need=per_need, org_need=org_need)
        if drop_single_lower:
            segs = doc["segments"]
            acc = {x for x in acc if not (len(segs[x[0]][x[1]:x[2]].split()) == 1 and not any(c.isupper() for c in segs[x[0]][x[1]:x[2]]))}
        ens_pred |= {(f"{k}:{x[0]}", *x[1:]) for x in acc}
        ens_unc += len(unc)
    return {"single_annotators": single, "workflow": ai.score(gold, ens_pred), "uncertain_regions": ens_unc}


def _release_from_passes(rows: list[dict], passes: dict[str, dict[int, set]], *, drop_single_lower: bool = False,
                         per_need: int = 2, org_need: int = 2):
    records = []
    unc_total = 0
    for k, row in enumerate(rows):
        if per_need == org_need:
            acc, unc = ai.ensemble({m: passes[m][k] for m in passes}, need=per_need)
        else:
            acc, unc = _ensemble_cat({m: passes[m][k] for m in passes}, per_need=per_need, org_need=org_need)
        if drop_single_lower:
            segs = row["segments"]
            acc = {x for x in acc if not (len(segs[x[0]][x[1]:x[2]].split()) == 1 and not any(c.isupper() for c in segs[x[0]][x[1]:x[2]]))}
        links = teacher_ft.link_people(row, acc)
        records.append(ai.release_line(row, acc, links, annotation.AI_FORMAT, unc))
        unc_total += len(unc)
    release = b"".join(map(annotation.encode, records))
    docs = list(annotation.release_rows(release, annotation.AI_FORMAT))
    pos_segs = sum(1 for d in docs for i in range(len(d.segments)) if any(m[0] == i for m in d.mentions))
    total_segs = sum(len(d.segments) for d in docs)
    return release, {
        "sha256": annotation.digest(release),
        "documents": len(docs),
        "segments": total_segs,
        "positive_segments": pos_segs,
        "negative_segments": total_segs - pos_segs,
        "uncertain_regions": unc_total,
        "mentions": dict(sorted(Counter(m[3] for d in docs for m in d.mentions).items())),
        "domains": dict(sorted(Counter(d.domain for d in docs).items())),
    }


def cmd_kk_annotate(args) -> int:
    from huggingface_hub import snapshot_download

    started = time.time()
    specs = teacher_ft.annotation_specs(KK_TEACHERS)
    datasets = {item["id"]: item for item in real_data.load_registry()["datasets"]}
    item = datasets["kaznerd-valid"]
    data = real_data.fetch(item, args.data_cache)
    samples = sorted(real_data.dataset_samples(item, data, None), key=lambda s: hashlib.sha256(s[0].encode()).digest())[:1600]
    cal_docs, _ = ai.gold_documents("kaznerd-valid", samples, item["labels"], preserve_offsets=True)

    inv_bytes = args.inventory.read_bytes()
    annotation.inventory(inv_bytes)
    inv_rows = json.loads(inv_bytes)["documents"]

    cal_passes, inv_passes = {}, {}
    for mid in KK_TEACHERS:
        t0 = time.time()
        model_path = snapshot_download(specs[mid]["repo"], revision=specs[mid]["revision"])
        cal_passes[mid] = predict_docs(model_path, specs[mid], cal_docs, unglue=True, batch_size=args.batch_size)
        inv_passes[mid] = predict_docs(model_path, specs[mid], inv_rows, unglue=True, batch_size=args.batch_size)
        print(f"[kk] {mid} done in {time.time() - t0:.1f}s", flush=True)

    cal_metrics = _score_ensemble(cal_docs, cal_passes, drop_single_lower=True)
    wf = cal_metrics["workflow"]
    passed = (
        (wf["PERSON"]["overlap"]["f1"] or 0) >= 0.95
        and (wf["PERSON"]["exact"]["f1"] or 0) >= 0.92
        and (wf["ORGANIZATION"]["overlap"]["precision"] or 0) >= 0.85
        and (wf["ORGANIZATION"]["overlap"]["f1"] or 0) >= 0.84
    )
    cal_report = {
        "protocol": "ai-annotation-v3",
        "language": "kk",
        "input_view": "unglue-v1",
        "teachers": {m: {k: specs[m][k] for k in ("repo", "revision", "licence")} for m in KK_TEACHERS},
        "benchmark": {"id": "kaznerd-valid", "sha256": item["sha256"], "samples": len(cal_docs)},
        "quality_against_human": {"kaznerd-valid": cal_metrics},
        "training_gate_passed": passed,
        "seconds": round(time.time() - started, 1),
    }
    args.cal_receipt.parent.mkdir(parents=True, exist_ok=True)
    args.cal_receipt.write_text(json.dumps(cal_report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"kk_cal_passed": passed, "workflow": wf, "unc": cal_metrics["uncertain_regions"]}, indent=2))
    if not passed:
        raise SystemExit("Kazakh ai-annotation-v3 calibration gate FAILED")

    release, summary = _release_from_passes(inv_rows, inv_passes, drop_single_lower=True)
    args.out_release.parent.mkdir(parents=True, exist_ok=True)
    args.out_release.write_bytes(release)
    ann_report = {
        "protocol": "ai-annotation-v3",
        "language": "kk",
        "input_view": "unglue-v1",
        "calibration_sha256": ai.fingerprint(cal_report),
        "inventory_sha256": annotation.digest(inv_bytes),
        "release": summary,
        "seconds": round(time.time() - started, 1),
    }
    args.ann_receipt.write_text(json.dumps(ann_report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(ann_report, indent=2))
    return 0


def _load_en_training_rows(data_cache: Path, fewnerd_limit: int = 5000):
    datasets = {item["id"]: item for item in real_data.load_registry()["datasets"]}
    rows = []
    counts = Counter()
    for ds_id, limit in (
        ("tab-echr-train", 5000),
        ("uner-en-ewt-train", 6000),
        ("masc-3.0.0-train", 4000),
        ("fewnerd-train", fewnerd_limit),
    ):
        item = datasets[ds_id]
        data = real_data.fetch(item, data_cache)
        labels = {**item.get("auxiliary_labels", {}), **item["labels"]}
        samples = real_data.dataset_samples(item, data, None)
        docs, _ = ai.gold_documents(ds_id, samples, labels, preserve_offsets=False)
        if ds_id == "tab-echr-train":
            docs = [{**d, "gold": sorted(ar.strip_honorific(d["segments"], m) for m in d["gold"])} for d in docs]
        ds_rows = []
        for doc in docs:
            for s_idx, seg in enumerate(doc["segments"]):
                if not seg.strip():
                    continue
                spans = [(s, e, c) for j, s, e, c in doc["gold"] if j == s_idx]
                ds_rows.append((0, s_idx, seg, spans))
        if limit is not None and len(ds_rows) > limit:
            ds_rows = sorted(ds_rows, key=lambda r: hashlib.sha256(r[2].encode()).digest())[:limit]
        rows.extend(ds_rows)
        counts[ds_id] = len(ds_rows)
    return rows, dict(counts)


def _bucketed_batches(features, size: int, rng: random.Random):
    order = list(range(len(features)))
    rng.shuffle(order)
    mega = size * 64
    batches = []
    for start in range(0, len(order), mega):
        chunk = order[start:start + mega]
        chunk.sort(key=lambda i: len(features[i]["input_ids"]))
        for begin in range(0, len(chunk), size):
            batches.append([features[i] for i in chunk[begin:begin + size]])
    rng.shuffle(batches)
    yield from batches


def cmd_en_fit(args) -> int:
    import torch
    from transformers import get_linear_schedule_with_warmup

    started = time.time()
    dev = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    specs = teacher_ft.annotation_specs(EN_TEACHERS)
    rows, src_counts = _load_en_training_rows(args.data_cache, fewnerd_limit=args.fewnerd_limit)
    print(f"[en-fit] Loaded {len(rows)} English E1 training lines: {src_counts}", flush=True)

    out_dir = args.teachers_dir
    out_dir.mkdir(parents=True, exist_ok=True)
    fit_report = {"protocol": "ai-annotation-v3", "language": "en", "device": str(dev), "training_lines": src_counts, "teachers": {}}

    for mid in EN_TEACHERS:
        t0 = time.time()
        t_dir = out_dir / mid
        if (t_dir / "teacher.json").is_file() and not args.force:
            print(f"[en-fit] Skipping {mid} (already fitted)", flush=True)
            fit_report["teachers"][mid] = json.loads((t_dir / "teacher.json").read_text(encoding="utf-8"))
            continue
        teacher = teacher_ft.Teacher(specs[mid], dev)
        tokenizer, model, copied = teacher.fresh()
        features = teacher_ft.encode(tokenizer, rows)
        is_large = teacher.size == "large"
        batch_size = 8 if is_large else 32
        grad_accum = 2 if is_large else 1
        epochs = 2
        lr = 2e-5 if is_large else 4e-5
        rng = random.Random(0)
        torch.manual_seed(0)
        if torch.cuda.is_available():
            torch.cuda.manual_seed_all(0)
        optimizer = torch.optim.AdamW(model.parameters(), lr=lr, weight_decay=0.01)
        steps_per_epoch = max(1, (len(features) + batch_size * grad_accum - 1) // (batch_size * grad_accum))
        scheduler = get_linear_schedule_with_warmup(optimizer, int(0.1 * steps_per_epoch * epochs), steps_per_epoch * epochs)
        scaler = torch.amp.GradScaler("cuda", enabled=dev.type == "cuda")
        loss_fn = torch.nn.CrossEntropyLoss(ignore_index=-100)
        model.train()
        for ep in range(epochs):
            ep_loss, n_steps = 0.0, 0
            optimizer.zero_grad(set_to_none=True)
            for b_idx, batch in enumerate(_bucketed_batches(features, batch_size, rng), 1):
                ids, mask, tags = teacher_ft.tensors(batch, tokenizer.pad_token_id or 0, dev)
                with torch.amp.autocast("cuda", dtype=torch.float16, enabled=dev.type == "cuda"):
                    logits = model(input_ids=ids, attention_mask=mask).logits
                    loss = loss_fn(logits.view(-1, logits.size(-1)), tags.view(-1)) / grad_accum
                scaler.scale(loss).backward()
                ep_loss += float(loss.item()) * grad_accum
                if b_idx % grad_accum == 0:
                    scaler.unscale_(optimizer)
                    torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
                    scaler.step(optimizer)
                    scaler.update()
                    scheduler.step()
                    optimizer.zero_grad(set_to_none=True)
                    n_steps += 1
                    if n_steps % 200 == 0:
                        print(f"[en-fit] {mid} ep {ep + 1} step {n_steps}/{steps_per_epoch} loss={ep_loss / b_idx:.4f} ({time.time() - t0:.0f}s)", flush=True)
            print(f"[en-fit] {mid} epoch {ep + 1}/{epochs} loss={ep_loss / max(1, b_idx):.4f} ({time.time() - t0:.1f}s)", flush=True)
        t_dir.mkdir(parents=True, exist_ok=True)
        model.save_pretrained(t_dir)
        tokenizer.save_pretrained(t_dir)
        meta = {
            "id": mid,
            "repo": specs[mid]["repo"],
            "revision": specs[mid]["revision"],
            "licence": specs[mid]["licence"],
            "copied_head_rows": copied,
            "epochs": epochs,
            "lr": lr,
            "seconds": round(time.time() - t0, 1),
            "sha256": teacher_ft.directory_digest(t_dir),
        }
        (t_dir / "teacher.json").write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")
        fit_report["teachers"][mid] = meta
        del model, optimizer, scheduler
        if torch.cuda.is_available():
            torch.cuda.empty_cache()
        gc.collect()

    fit_report["seconds"] = round(time.time() - started, 1)
    args.fit_receipt.parent.mkdir(parents=True, exist_ok=True)
    args.fit_receipt.write_text(json.dumps(fit_report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(fit_report, indent=2))
    return 0


def cmd_en_annotate(args) -> int:
    started = time.time()
    specs = teacher_ft.annotation_specs(EN_TEACHERS)
    datasets = {item["id"]: item for item in real_data.load_registry()["datasets"]}

    def load_dev(ds_id: str, limit: int):
        item = datasets[ds_id]
        data = real_data.fetch(item, args.data_cache)
        samples = sorted(real_data.dataset_samples(item, data, None), key=lambda s: hashlib.sha256(s[0].encode()).digest())[:limit]
        docs, _ = ai.gold_documents(ds_id, samples, item["labels"], preserve_offsets=False)
        if ds_id == "tab-echr-dev":
            docs = [{**d, "gold": sorted(ar.strip_honorific(d["segments"], m) for m in d["gold"])} for d in docs]
        return item, docs

    tab_item, tab_docs = load_dev("tab-echr-dev", 50)
    ewt_item, ewt_docs = load_dev("uner-en-ewt-dev", 1000)

    inventories = {}
    for pair in args.inventories:
        name, inv_str, out_str = pair.split("::", 2)
        inv_path = Path(inv_str)
        inv_bytes = inv_path.read_bytes()
        annotation.inventory(inv_bytes)
        inventories[name] = (inv_bytes, json.loads(inv_bytes)["documents"], Path(out_str))

    tab_passes, ewt_passes = {}, {}
    inv_passes = {name: {} for name in inventories}
    teacher_meta = {}
    for mid in EN_TEACHERS:
        t0 = time.time()
        t_dir = args.teachers_dir / mid
        meta = json.loads((t_dir / "teacher.json").read_text(encoding="utf-8"))
        if teacher_ft.directory_digest(t_dir) != meta["sha256"]:
            raise SystemExit(f"Teacher digest mismatch: {mid}")
        teacher_meta[mid] = meta
        spec_clean = {**specs[mid], "runtime": {**specs[mid].get("runtime", {}), "io_labels": False}}
        tab_passes[mid] = predict_docs(str(t_dir), spec_clean, tab_docs, unglue=False, batch_size=32)
        ewt_passes[mid] = predict_docs(str(t_dir), spec_clean, ewt_docs, unglue=False, batch_size=32)
        for name, (_, rows, _) in inventories.items():
            inv_passes[name][mid] = predict_docs(str(t_dir), spec_clean, rows, unglue=False, batch_size=32)
        print(f"[en-annotate] {mid} done in {time.time() - t0:.1f}s", flush=True)

    tab_metrics = _score_ensemble(tab_docs, tab_passes, per_need=2, org_need=args.org_need)
    ewt_metrics = _score_ensemble(ewt_docs, ewt_passes, per_need=2, org_need=args.org_need)
    tab_wf, ewt_wf = tab_metrics["workflow"], ewt_metrics["workflow"]
    passed = (
        (tab_wf["PERSON"]["overlap"]["precision"] or 0) >= 0.92
        and (tab_wf["PERSON"]["overlap"]["recall"] or 0) >= 0.88
        and (tab_wf["ORGANIZATION"]["overlap"]["precision"] or 0) >= 0.85
        and (ewt_wf["PERSON"]["overlap"]["f1"] or 0) >= 0.88
        and (ewt_wf["ORGANIZATION"]["overlap"]["precision"] or 0) >= 0.80
        and (ewt_wf["ORGANIZATION"]["overlap"]["f1"] or 0) >= 0.65
    )
    cal_report = {
        "protocol": "ai-annotation-v3",
        "language": "en",
        "quorum": {"PERSON": 2, "ORGANIZATION": args.org_need},
        "teachers": teacher_meta,
        "benchmarks": {
            "tab-echr-dev": {"sha256": tab_item["sha256"], "documents": len(tab_docs)},
            "uner-en-ewt-dev": {"sha256": ewt_item["sha256"], "documents": len(ewt_docs)},
        },
        "quality_against_human": {"tab-echr-dev": tab_metrics, "uner-en-ewt-dev": ewt_metrics},
        "training_gate_passed": passed,
        "seconds": round(time.time() - started, 1),
    }
    args.cal_receipt.parent.mkdir(parents=True, exist_ok=True)
    args.cal_receipt.write_text(json.dumps(cal_report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"en_cal_passed": passed, "tab_wf": tab_wf, "ewt_wf": ewt_wf}, indent=2))
    if not passed:
        raise SystemExit("English ai-annotation-v3 calibration gate FAILED")

    releases = {}
    for name, (inv_bytes, rows, out_path) in inventories.items():
        release, summary = _release_from_passes(rows, inv_passes[name], per_need=2, org_need=args.org_need)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_bytes(release)
        releases[name] = {"inventory_sha256": annotation.digest(inv_bytes), **summary}

    ann_report = {
        "protocol": "ai-annotation-v3",
        "language": "en",
        "calibration_sha256": ai.fingerprint(cal_report),
        "releases": releases,
        "seconds": round(time.time() - started, 1),
    }
    args.ann_receipt.write_text(json.dumps(ann_report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(ann_report, indent=2))
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_kk = sub.add_parser("kk-annotate")
    p_kk.add_argument("--inventory", type=Path, required=True)
    p_kk.add_argument("--out-release", type=Path, required=True)
    p_kk.add_argument("--cal-receipt", type=Path, required=True)
    p_kk.add_argument("--ann-receipt", type=Path, required=True)
    p_kk.add_argument("--data-cache", type=Path, default=Path(r"G:\Мой диск\PrivacyGuard\datasets\raw"))
    p_kk.add_argument("--batch-size", type=int, default=32, help="teacher batch (lower on small GPUs)")

    p_fit = sub.add_parser("en-fit")
    p_fit.add_argument("--teachers-dir", type=Path, required=True)
    p_fit.add_argument("--fit-receipt", type=Path, required=True)
    p_fit.add_argument("--fewnerd-limit", type=int, default=12000)
    p_fit.add_argument("--force", action="store_true")
    p_fit.add_argument("--data-cache", type=Path, default=Path(r"G:\Мой диск\PrivacyGuard\datasets\raw"))

    p_en = sub.add_parser("en-annotate")
    p_en.add_argument("--teachers-dir", type=Path, required=True)
    p_en.add_argument("--cal-receipt", type=Path, required=True)
    p_en.add_argument("--ann-receipt", type=Path, required=True)
    p_en.add_argument("--inventories", nargs="+", required=True, help="name::inventory.json::out.jsonl")
    p_en.add_argument("--org-need", type=int, default=3, help="quorum for ORGANIZATION (default 3 = unanimous)")
    p_en.add_argument("--data-cache", type=Path, default=Path(r"G:\Мой диск\PrivacyGuard\datasets\raw"))

    args = parser.parse_args()
    if args.cmd == "kk-annotate":
        return cmd_kk_annotate(args)
    if args.cmd == "en-fit":
        return cmd_en_fit(args)
    return cmd_en_annotate(args)


if __name__ == "__main__":
    raise SystemExit(main())
