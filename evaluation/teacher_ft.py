"""Schema-aligned Russian annotation teachers (QR-15, protocol ai-annotation-v3).

Off-the-shelf Russian NER extractors follow the Collection3 or WikiANN schema and reach only
about 60-68 % ORGANIZATION overlap recall on FactRuEval development (docs/quality/README.md
section 38). This script fine-tunes registered annotation encoders on the human-annotated
FactRuEval-2016 `training` part (PERSON, ORGANIZATION and the competing LOCATION category),
estimates out-of-fold annotation quality by document-grouped cross-fitting, scores every
ensemble rule on the same out-of-fold predictions, and saves the final teachers trained on
the whole `training` part. The FactRuEval `development` part stays out of every fit: it is the
frozen calibration benchmark of `teacher_ft.py calibrate`, and `teacher_ft.py annotate` releases
only after that calibration passes (profile `russian-ft`).

    python evaluation/teacher_ft.py {fit,calibrate,annotate} --out OUT --cache CACHE [options]

Outputs: OUT/report.json (aggregate metrics only), OUT/teachers/<id>/ (weights, tokenizer,
teacher.json with the directory digest) and, for `annotate`, OUT/private/*.jsonl. Teachers are private research artifacts (SR-16).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import platform
import random
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import ai_annotation as ai  # noqa: E402
import real_data  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
PROFILE = "russian-ft"
CATEGORIES3 = ("PERSON", "ORGANIZATION", "LOCATION")
LABELS = ["O"] + [f"{p}-{c}" for c in CATEGORIES3 for p in ("B", "I")]
ALIASES = {"PER": "PERSON", "PERSON": "PERSON", "ORG": "ORGANIZATION", "ORGANIZATION": "ORGANIZATION",
           "ORGANISATION": "ORGANIZATION", "LOC": "LOCATION", "LOCATION": "LOCATION", "GEOPOLIT": "LOCATION"}
# Per-teacher fit settings, fixed before any run (base sizes take the larger rate).
FIT = {"large": {"lr": 2e-5, "epochs": 8, "batch": 8}, "base": {"lr": 4e-5, "epochs": 8, "batch": 16}}
MAX_TOKENS, STRIDE = 256, 64


def annotation_specs(ids):
    models = json.loads((ROOT / "evaluation" / "models.json").read_text(encoding="utf-8"))
    by_id = {entry["id"]: entry for entry in models["annotation_models"]}
    specs = {}
    for model_id in ids:
        spec = by_id.get(model_id)
        if not spec or spec.get("runtime", {}).get("backend") != "hf_ner" or not spec.get("deployable_teacher"):
            raise SystemExit(f"not a deployable hf_ner annotation model: {model_id}")
        specs[model_id] = spec
    return specs


def factrueval(cache):
    item = next(i for i in real_data.load_registry()["datasets"] if i["id"] == "factrueval-2016")
    data = real_data.fetch(item, cache)
    labels = {**item["auxiliary_labels"], **item["labels"]}
    parts = {}
    for part in ("training", "development"):
        documents, crossing = ai.gold_documents(f"factrueval-{part}", real_data.dataset_samples(item, data, part), labels)
        parts[part] = documents
    return item, parts


def lines_of(documents):
    """(document index, segment index, text, gold spans) of every non-empty segment."""
    rows = []
    for d, doc in enumerate(documents):
        for i, text in enumerate(doc["segments"]):
            if text.strip():
                rows.append((d, i, text, [(s, e, c) for j, s, e, c in doc["gold"] if j == i]))
    return rows


def folds_of(documents, k):
    order = sorted(range(len(documents)), key=lambda d: hashlib.sha256(documents[d]["document_id"].encode()).digest())
    return {d: n % k for n, d in enumerate(order)}


def directory_digest(directory: Path) -> str:
    digest = hashlib.sha256()
    for path in sorted(p for p in directory.rglob("*") if p.is_file() and p.name != "teacher.json"):
        digest.update(path.relative_to(directory).as_posix().encode() + b"\0")
        digest.update(hashlib.sha256(path.read_bytes()).digest())
    return digest.hexdigest()


class Teacher:
    def __init__(self, spec, device):
        from huggingface_hub import snapshot_download

        self.spec, self.device = spec, device
        self.path = snapshot_download(spec["repo"], revision=spec["revision"])
        self.size = "large" if "large" in spec["repo"].lower() else "base"

    def fresh(self):
        import torch
        from transformers import AutoConfig, AutoModelForTokenClassification, AutoTokenizer

        tokenizer = AutoTokenizer.from_pretrained(self.path, use_fast=True)
        old = AutoModelForTokenClassification.from_pretrained(self.path)
        config = AutoConfig.from_pretrained(self.path, num_labels=len(LABELS),
                                            id2label=dict(enumerate(LABELS)), label2id={l: i for i, l in enumerate(LABELS)})
        model = AutoModelForTokenClassification.from_pretrained(self.path, config=config, ignore_mismatched_sizes=True)
        # Keep the published head rows of matching tags (B-ORG -> B-ORGANIZATION): schema transfer,
        # not a fresh classifier.
        old_head, new_head = old.classifier, model.classifier
        copied = 0
        with torch.no_grad():
            for old_id, name in old.config.id2label.items():
                prefix, _, tag = str(name).upper().partition("-")
                target = f"{prefix}-{ALIASES.get(tag, '')}" if tag else ("O" if prefix == "O" else None)
                if target in LABELS:
                    new_head.weight[LABELS.index(target)] = old_head.weight[int(old_id)]
                    new_head.bias[LABELS.index(target)] = old_head.bias[int(old_id)]
                    copied += 1
        del old
        return tokenizer, model.to(self.device), copied


def encode(tokenizer, rows):
    features = []
    enc = tokenizer([r[2] for r in rows], return_offsets_mapping=True, truncation=True, max_length=MAX_TOKENS,
                    stride=STRIDE, return_overflowing_tokens=True)
    for w, sample in enumerate(enc["overflow_to_sample_mapping"]):
        spans = rows[sample][3]
        tags, opened = [], set()
        for start, end in enc["offset_mapping"][w]:
            if start == end:
                tags.append(-100)
                continue
            tag = 0
            for n, (s, e, c) in enumerate(spans):
                if start < e and s < end:
                    tag = LABELS.index(("I-" if n in opened else "B-") + c)
                    opened.add(n)
                    break
            tags.append(tag)
        features.append({"input_ids": enc["input_ids"][w], "labels": tags, "row": sample,
                         "offsets": enc["offset_mapping"][w]})
    return features


def batches(features, size, rng=None):
    order = list(range(len(features)))
    if rng is not None:
        rng.shuffle(order)
    for start in range(0, len(order), size):
        yield [features[i] for i in order[start:start + size]]


def tensors(batch, pad, device):
    import torch

    width = max(len(f["input_ids"]) for f in batch)
    ids = torch.tensor([f["input_ids"] + [pad] * (width - len(f["input_ids"])) for f in batch], device=device)
    mask = torch.tensor([[1] * len(f["input_ids"]) + [0] * (width - len(f["input_ids"])) for f in batch], device=device)
    labels = torch.tensor([f["labels"] + [-100] * (width - len(f["labels"])) for f in batch], device=device)
    return ids, mask, labels


def fit(teacher, rows, seed):
    import torch
    from transformers import get_linear_schedule_with_warmup

    random.seed(seed)
    torch.manual_seed(seed)
    tokenizer, model, copied = teacher.fresh()
    settings = FIT[teacher.size]
    features = encode(tokenizer, rows)
    steps = settings["epochs"] * ((len(features) + settings["batch"] - 1) // settings["batch"])
    optimizer = torch.optim.AdamW(model.parameters(), lr=settings["lr"], weight_decay=0.01)
    schedule = get_linear_schedule_with_warmup(optimizer, int(0.1 * steps), steps)
    scaler = torch.amp.GradScaler(enabled=teacher.device == "cuda")
    rng = random.Random(seed)
    model.train()
    for _ in range(settings["epochs"]):
        for batch in batches(features, settings["batch"], rng):
            ids, mask, labels = tensors(batch, tokenizer.pad_token_id, teacher.device)
            with torch.autocast(device_type="cuda", dtype=torch.float16, enabled=teacher.device == "cuda"):
                loss = model(input_ids=ids, attention_mask=mask, labels=labels).loss
            optimizer.zero_grad(set_to_none=True)
            scaler.scale(loss).backward()
            scaler.unscale_(optimizer)
            torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
            scaler.step(optimizer)
            scaler.update()
            schedule.step()
    model.eval()
    return tokenizer, model, {"head_rows_copied": copied, "windows": len(features), "steps": steps, **settings}


def predict(tokenizer, model, rows, device):
    """Spans (start, end, category) per row; subword tags are merged and widened to word bounds."""
    import torch

    features = encode(tokenizer, [(d, i, text, []) for d, i, text, _ in rows])
    tags_of = defaultdict(list)
    with torch.no_grad():
        for batch in batches(features, 32):
            ids, mask, _ = tensors(batch, tokenizer.pad_token_id, device)
            with torch.autocast(device_type="cuda", dtype=torch.float16, enabled=device == "cuda"):
                logits = model(input_ids=ids, attention_mask=mask).logits
            for f, row in zip(batch, logits.argmax(-1).tolist()):
                tags_of[f["row"]].append(list(zip(f["offsets"], row)))
    result = []
    for n, (_, _, text, _) in enumerate(rows):
        spans = []
        for window in tags_of[n]:
            current = None
            for (start, end), tag in window:
                if start == end:
                    continue
                name = LABELS[tag]
                if name == "O":
                    current = None
                    continue
                prefix, category = name.split("-", 1)
                if current and current[2] == category and (prefix == "I" or text[current[1]:start] == ""):
                    current[1] = end
                else:
                    current = [start, end, category]
                    spans.append(current)
        result.append([m[1:] for m in ai.flat((0, *m) for m in _widen(text, spans))])
    return result


def _widen(text, spans):
    out = set()
    for start, end, category in spans:
        while start > 0 and ai._word(text[start - 1]) and ai._word(text[start]):
            start -= 1
        while end < len(text) and ai._word(text[end]) and ai._word(text[end - 1]):
            end += 1
        start, end = ai.trim(text, start, end)
        if start < end:
            out.add((start, end, category))
    return sorted(out)


def as_mentions(rows, predictions):
    """(document:segment, start, end, category) keys comparable with ai.score."""
    return {(f"{d}:{i}", s, e, c) for (d, i, _, _), spans in zip(rows, predictions) for s, e, c in spans}


def gold_mentions(rows):
    return {(f"{d}:{i}", s, e, c) for d, i, _, spans in rows for s, e, c in spans}


def flat_passes(rows, per_teacher):
    """Per teacher: flat (segment key index, start, end, category) mentions over all rows."""
    passes = {}
    for name, predictions in per_teacher.items():
        passes[name] = set(ai.flat((n, s, e, c) for n, spans in enumerate(predictions) for s, e, c in spans))
    return passes


def masked_vote(passes, need, segments):
    """Withhold extensions of losing target boundaries from negative supervision."""
    accepted, uncertain = ai.ensemble(passes, need=need)
    winners = defaultdict(list)
    for i, a, b, _ in accepted:
        winners[i].append((a, b))
    regions = set(uncertain)
    for spans in passes.values():
        for i, a, b, label in spans:
            if label not in ai.CATEGORIES or (i, a, b, label) in accepted:
                continue
            hits = sorted((x, y) for x, y in winners[i] if x < b and a < y)
            if not hits:
                continue
            for x, y in hits + [(b, b)]:
                end = min(x, b)
                while a < end and real_data.annotation.blank(segments[i][a]):
                    a += 1
                while a < end and real_data.annotation.blank(segments[i][end - 1]):
                    end -= 1
                if a < end:
                    regions.add((i, a, end))
                a = max(a, y)
    merged = []
    for i, a, b in sorted(regions):
        if merged and merged[-1][0] == i and a < merged[-1][2]:
            merged[-1] = (i, merged[-1][1], max(b, merged[-1][2]))
        else:
            merged.append((i, a, b))
    return accepted, set(merged)


def ensemble_scores(rows, per_teacher, gold):
    """Every rule scored on the same predictions, with the share of residual misses that fall in
    uncertain (masked) regions instead of becoming negative supervision."""
    keys = [(f"{d}:{i}") for d, i, _, _ in rows]
    passes = flat_passes(rows, per_teacher)
    names = sorted(passes)
    results = {}
    rules = {f"vote>={k}": k for k in range(1, len(names) + 1)}
    for rule, need in rules.items():
        accepted, uncertain = masked_vote(passes, need, [r[2] for r in rows])
        predicted = {(keys[m[0]], m[1], m[2], m[3]) for m in accepted}
        regions = defaultdict(list)
        for n, s, e in uncertain:
            regions[keys[n]].append((s, e))
        target_gold = {g for g in gold if g[3] in ai.CATEGORIES}
        missed = [g for g in target_gold if not any(p[0] == g[0] and p[1] < g[2] and g[1] < p[2] and p[3] == g[3]
                                                  for p in predicted)]
        masked = sum(1 for g in missed if any(s < g[2] and g[1] < e for s, e in regions[g[0]]))
        uncertain_chars = sum(e - s for n, s, e in uncertain)
        total_chars = sum(len(r[2]) for r in rows)
        results[rule] = {"quality": ai.score(target_gold, predicted),
                         "uncertain_regions": len(uncertain),
                         "uncertain_character_share": round(uncertain_chars / max(1, total_chars), 4),
                         "missed_target_mentions": len(missed),
                         "missed_inside_uncertain": masked,
                         "false_negative_supervision": len(missed) - masked}
    return results


def run_fit(args) -> int:
    if args.smoke:
        for settings in FIT.values():
            settings["epochs"] = 1
        args.folds = 2

    import torch

    started = time.time()
    device = "cuda" if torch.cuda.is_available() else "cpu"
    specs = annotation_specs(args.teachers)
    item, parts = factrueval(args.cache)
    train_docs, dev_docs = parts["training"], parts["development"]
    if args.smoke:
        train_docs, dev_docs = train_docs[:6], dev_docs[:2]
    train_rows, dev_rows = lines_of(train_docs), lines_of(dev_docs)
    fold = folds_of(train_docs, args.folds)
    gold_train, gold_dev = gold_mentions(train_rows), gold_mentions(dev_rows)
    report = {"protocol": "ai-annotation-v3", "stage": "teacher-fit", "dataset": {
        "id": item["id"], "sha256": item["sha256"],
        "training": {"documents": len(train_docs), "segments": len(train_rows),
                     "mentions": dict(Counter(g[3] for g in gold_train))},
        "development": {"documents": len(dev_docs), "segments": len(dev_rows),
                        "mentions": dict(Counter(g[3] for g in gold_dev))}},
        "folds": args.folds, "fold_documents": dict(Counter(fold.values())), "seed": args.seed,
        "device": f"1x {torch.cuda.get_device_name(0)}" if device == "cuda" else "cpu",
        "fit": FIT, "max_tokens": MAX_TOKENS, "teachers": {}}
    oof = {name: [None] * len(train_rows) for name in specs}
    dev_predictions, zero_shot_dev = {}, {}
    out_teachers = args.out / "teachers"
    for name, spec in specs.items():
        teacher = Teacher(spec, device)
        begin = time.time()
        # Zero-shot reference: the published model's own head on development (schema mismatch).
        from transformers import AutoModelForTokenClassification, AutoTokenizer

        tok0 = AutoTokenizer.from_pretrained(teacher.path, use_fast=True)
        base = AutoModelForTokenClassification.from_pretrained(teacher.path).to(device).eval()
        zero_shot_dev[name] = _zero_shot(tok0, base, dev_rows, device)
        del base
        for k in range(args.folds):
            learn = [r for r in train_rows if fold[r[0]] != k]
            held = [n for n, r in enumerate(train_rows) if fold[r[0]] == k]
            tokenizer, model, info = fit(teacher, learn, args.seed)
            for n, spans in zip(held, predict(tokenizer, model, [train_rows[n] for n in held], device)):
                oof[name][n] = spans
            del model
            torch.cuda.empty_cache()
        tokenizer, model, info = fit(teacher, train_rows, args.seed)
        dev_predictions[name] = predict(tokenizer, model, dev_rows, device)
        target = out_teachers / name
        target.mkdir(parents=True, exist_ok=True)
        model.half().save_pretrained(target, safe_serialization=True)
        tokenizer.save_pretrained(target)
        digest = directory_digest(target)
        (target / "teacher.json").write_text(json.dumps({
            "id": f"{name}-fre", "base": {"id": name, "repo": spec["repo"], "revision": spec["revision"],
                                          "licence": spec["licence"]},
            "training": {"dataset": item["id"], "sha256": item["sha256"], "part": "training",
                         "documents": len(train_docs)},
            "labels": LABELS, "directory_sha256": digest, "fit": info}, indent=1) + "\n", encoding="utf-8")
        del model
        torch.cuda.empty_cache()
        report["teachers"][name] = {
            "base": {"repo": spec["repo"], "revision": spec["revision"], "licence": spec["licence"]},
            "fit": info, "seconds": round(time.time() - begin, 1), "directory_sha256": digest,
            "zero_shot_development": ai.score({g for g in gold_dev if g[3] in ai.CATEGORIES},
                                              as_mentions(dev_rows, zero_shot_dev[name])),
            "out_of_fold_training": ai.score(gold_train, as_mentions(train_rows, oof[name])),
            "development": ai.score(gold_dev, as_mentions(dev_rows, dev_predictions[name]))}
        print(f"{name}: {time.time() - begin:.0f}s", flush=True)
    report["ensemble_out_of_fold_training"] = ensemble_scores(train_rows, oof, gold_train)
    report["ensemble_development"] = ensemble_scores(dev_rows, dev_predictions, gold_dev)
    combined_rows = train_rows + [(d + 10_000, i, t, s) for d, i, t, s in dev_rows]
    combined = {name: oof[name] + dev_predictions[name] for name in specs}
    report["ensemble_out_of_fold_plus_development"] = ensemble_scores(combined_rows, combined,
                                                                      gold_mentions(combined_rows))
    from itertools import combinations

    report["teacher_subsets_out_of_fold_plus_development"] = {
        "+".join(subset): ensemble_scores(combined_rows, {n: combined[n] for n in subset}, gold_mentions(combined_rows))
        for size in range(2, len(specs)) for subset in combinations(sorted(specs), size)}
    report["environment"] = {"python": platform.python_version(), "platform": platform.platform(),
                             "seconds": round(time.time() - started, 1),
                             "torch": torch.__version__}
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "report.json").write_text(json.dumps(report, indent=1) + "\n", encoding="utf-8")
    return 0


def _zero_shot(tokenizer, model, rows, device):
    import torch

    labels = {int(k): str(v).upper() for k, v in model.config.id2label.items()}
    result = []
    with torch.no_grad():
        for d, i, text, _ in rows:
            enc = tokenizer(text, return_offsets_mapping=True, truncation=True, max_length=510, return_tensors="pt")
            offsets = enc.pop("offset_mapping")[0].tolist()
            enc = {k: v.to(device) for k, v in enc.items()}
            tags = model(**enc).logits.argmax(-1)[0].tolist()
            spans, current = [], None
            for (start, end), tag in zip(offsets, tags):
                if start == end:
                    continue
                prefix, _, kind = labels.get(tag, "O").partition("-")
                category = ALIASES.get(kind) if kind else None
                if category is None:
                    current = None
                    continue
                if current and current[2] == category and prefix != "B":
                    current[1] = end
                else:
                    current = [start, end, category]
                    spans.append(current)
            out = set()
            for start, end, category in spans:
                while start > 0 and ai._word(text[start - 1]) and ai._word(text[start]):
                    start -= 1
                while end < len(text) and ai._word(text[end]) and ai._word(text[end - 1]):
                    end += 1
                start, end = ai.trim(text, start, end)
                if start < end and category in ai.CATEGORIES:
                    out.add((start, end, category))
            result.append(sorted(out))
    return result


# Calibration and corpus annotation with the saved teachers -----------------------------

RU_GATE = {"PERSON": {"overlap_precision": 0.90, "overlap_recall": 0.90},
           "ORGANIZATION": {"overlap_precision": 0.85, "overlap_recall": 0.75, "exact_f1": 0.65}}


def registered_teachers(ids, root: Path):
    """Saved teachers whose directory digest matches teacher.json and the annotation-model register
    (`revision` of the registered entry); anything else fails closed."""
    models = json.loads((ROOT / "evaluation" / "models.json").read_text(encoding="utf-8"))
    by_id = {entry["id"]: entry for entry in models["annotation_models"]}
    found = {}
    for model_id in ids:
        spec = by_id.get(model_id)
        if not spec or spec.get("runtime", {}).get("backend") != "local_teacher" or not spec.get("deployable_teacher"):
            raise SystemExit(f"not a registered deployable local teacher: {model_id}")
        directory = root / spec["runtime"]["checkpoint"]
        record = json.loads((directory / "teacher.json").read_text(encoding="utf-8"))
        digest = directory_digest(directory)
        if digest != record["directory_sha256"] or digest != spec["revision"]:
            raise SystemExit(f"teacher digest mismatch: {model_id}")
        found[model_id] = (spec, directory)
    return found


def load_teacher(directory: Path, device):
    from transformers import AutoModelForTokenClassification, AutoTokenizer

    tokenizer = AutoTokenizer.from_pretrained(directory, use_fast=True)
    model = AutoModelForTokenClassification.from_pretrained(directory).to(device)
    if device != "cuda":
        model = model.float()
    return tokenizer, model.eval()


def teacher_passes(teachers, rows, device):
    import torch

    per_teacher = {}
    for model_id, (_, directory) in teachers.items():
        tokenizer, model = load_teacher(directory, device)
        per_teacher[model_id] = predict(tokenizer, model, rows, device)
        del model
        if device == "cuda":
            torch.cuda.empty_cache()
    return per_teacher


def link_people(document, mentions):
    """Deterministic PERSON linking inside one document: surfaces sharing a 5-letter word stem."""
    surfaces = sorted({document["segments"][i][s:e] for i, s, e, c in mentions if c == "PERSON"})
    groups = []
    for surface in surfaces:
        stems = {w.lower()[:5] for w in surface.replace(".", " ").split() if len(w) >= 5}
        for group_stems, members in groups:
            if stems and stems & group_stems:
                group_stems |= stems
                members.append(surface)
                break
        else:
            groups.append((set(stems), [surface]))
    number = {surface: g + 1 for g, (_, members) in enumerate(groups) for surface in members}
    return {(i, s, e): number[document["segments"][i][s:e]] for i, s, e, c in mentions if c == "PERSON"}


def workflow(teachers, documents, device, rule_need):
    """Final mentions, uncertain regions and per-teacher passes for documents with `segments`."""
    rows = lines_of([{**d, "gold": []} for d in documents])
    per_teacher = teacher_passes(teachers, rows, device)
    final = defaultdict(set)
    uncertain = defaultdict(set)
    passes = {name: defaultdict(set) for name in per_teacher}
    by_document = defaultdict(list)
    for n, row in enumerate(rows):
        by_document[row[0]].append(n)
    for d, numbers in by_document.items():
        doc_passes = {name: {(rows[n][1], s, e, c) for n in numbers for s, e, c in predictions[n]}
                      for name, predictions in per_teacher.items()}
        accepted, regions = masked_vote(doc_passes, rule_need, documents[d]["segments"])
        final[d] = accepted
        uncertain[d] = regions
        for name, found in doc_passes.items():
            passes[name][d] = {m for m in found if m[3] in ai.CATEGORIES}
    return final, uncertain, passes, rows


def gate_passed(quality):
    def value(metrics, key):
        scheme, measure = key.split("_", 1)
        return metrics[scheme][measure] or 0.0

    return all(quality[c]["gold"] >= 50 and all(value(quality[c], k) >= v for k, v in limits.items())
               for c, limits in RU_GATE.items())


def _device():
    try:
        import torch
    except ImportError:  # E2 tests replace the teachers
        return "cpu"
    return "cuda" if torch.cuda.is_available() else "cpu"


def run_calibrate(args) -> int:
    started = time.time()
    device = _device()
    teachers = registered_teachers(args.teachers, args.teacher_root)
    item, parts = factrueval(args.cache)
    documents = parts["development"]
    final, uncertain, passes, rows = workflow(teachers, documents, device, args.need)
    gold = {(f"{d}:{i}", s, e, c) for d, doc in enumerate(documents) for i, s, e, c in doc["gold"] if c in ai.CATEGORIES}

    def keyed(per_doc):
        return {(f"{d}:{m[0]}", *m[1:]) for d, ms in per_doc.items() for m in ms}

    quality = ai.score(gold, keyed(final))
    missed = [g for g in gold if not any(p[0] == g[0] and p[1] < g[2] and g[1] < p[2] and p[3] == g[3]
                                         for p in keyed(final))]
    regions = {(f"{d}:{r[0]}", r[1], r[2]) for d, rs in uncertain.items() for r in rs}
    masked = sum(1 for g in missed if any(r[0] == g[0] and r[1] < g[2] and g[1] < r[2] for r in regions))
    report = {"protocol": "ai-annotation-v3", "stage": "calibrate", "profile": PROFILE,
              "mask_disputed_extensions": True,
              "rule": f"ensemble vote>={args.need} of {len(teachers)}",
              "teachers": {m: {"repo": spec["repo"], "revision": spec["revision"], "licence": spec["licence"],
                               "base": spec.get("base")} for m, (spec, _) in teachers.items()},
              "sets": {"factrueval-development": {"dataset": item["id"], "part": "development", "sha256": item["sha256"],
                                                  "documents": len(documents), "segments": len(rows),
                                                  "gold_mentions": len(gold)}},
              "quality_against_human": {"factrueval-development": {
                  "single_annotators": {m: ai.score(gold, keyed(p)) for m, p in passes.items()},
                  "workflow": quality}},
              "uncertain": {"regions": len(regions), "missed_target_mentions": len(missed),
                            "missed_inside_uncertain": masked, "false_negative_supervision": len(missed) - masked},
              "gate": RU_GATE, "counts": {"incomplete_documents": {"factrueval-development": 0}},
              "device": device, "seconds": round(time.time() - started, 1)}
    report["training_gate_passed"] = gate_passed(quality)
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(json.dumps({"training_gate_passed": report["training_gate_passed"]}), flush=True)
    return 0


def run_annotate(args) -> int:
    import annotate_run
    import annotation

    started = time.time()
    calibration = json.loads(args.calibration.read_text(encoding="utf-8"))
    benchmark = "factrueval-development"
    source = next(d for d in real_data.load_registry()["datasets"] if d["id"] == "factrueval-2016")
    try:
        part = calibration["sets"][benchmark]
        passed = (calibration["training_gate_passed"] is True and calibration["stage"] == "calibrate"
                  and calibration["profile"] == PROFILE and calibration["protocol"] == "ai-annotation-v3"
                  and calibration["mask_disputed_extensions"] is True and calibration["gate"] == RU_GATE
                  and part["dataset"] == source["id"] and part["sha256"] == source["sha256"]
                  and part["part"] == "development" and calibration["counts"]["incomplete_documents"][benchmark] == 0
                  and gate_passed(calibration["quality_against_human"][benchmark]["workflow"]))
    except (KeyError, TypeError):
        passed = False
    if not passed:
        raise SystemExit("Russian teacher calibration did not pass the frozen gate.")
    if sorted(calibration["teachers"]) != sorted(args.teachers) or calibration["rule"] != \
            f"ensemble vote>={args.need} of {len(args.teachers)}":
        raise SystemExit("annotation must use the calibrated teachers and rule")
    device = _device()
    teachers = registered_teachers(args.teachers, args.teacher_root)
    for model_id, (spec, _) in teachers.items():
        if calibration["teachers"][model_id]["revision"] != spec["revision"]:
            raise SystemExit("annotation teachers differ from the calibrated ones")
    rows = annotate_run.ru_corpus_inventory(args.cache, args.sources, args.limit, offset=args.offset)
    documents = [{"segments": r["segments"]} for r in rows]
    final, uncertain, passes, _ = workflow(teachers, documents, device, args.need)
    lines = []
    for d, row in enumerate(rows):
        links = link_people(documents[d], final[d])
        lines.append(annotation.encode(ai.release_line(row, final[d], links, annotation.AI_FORMAT,
                                                       uncertain=uncertain[d])))
    release = b"".join(lines)
    released = list(annotation.release_rows(release, annotation.AI_FORMAT))
    private = args.out / "private"
    private.mkdir(parents=True, exist_ok=True)
    (private / "release.jsonl").write_bytes(release)
    subsets = {}
    if args.match_release:
        # Controlled annotation-quality arm: the same documents (identical segments) as an earlier release.
        earlier = {d.document_id: [seg.text for seg in d.segments]
                   for d in annotation.release_rows(args.match_release.read_bytes(), annotation.AI_FORMAT)}
        subsets["matched"] = [line for line, row in zip(lines, rows) if earlier.get(row["document_id"]) == row["segments"]]
    if args.subset_sentences:
        # Controlled domain arm: equal sentence budgets from the narrow v1 domains and from every domain.
        narrow_domains = {"public-administration", "encyclopedia", "literary-reference"}
        def budget(pairs):
            chosen, total = [], 0
            for line, row in pairs:
                if total >= args.subset_sentences:
                    break
                chosen.append(line)
                total += len(row["segments"])
            return chosen
        ordered = sorted(zip(lines, rows), key=lambda pair: hashlib.sha256(pair[1]["document_id"].encode()).digest())
        subsets["narrow"] = budget([pair for pair in ordered if pair[1]["domain"] in narrow_domains])
        subsets["diverse"] = budget(ordered)
    subset_reports = {}
    for name, chosen in subsets.items():
        data = b"".join(chosen)
        docs = list(annotation.release_rows(data, annotation.AI_FORMAT)) if data else []
        if data:
            (private / f"{name}-release.jsonl").write_bytes(data)
        subset_reports[name] = {"sha256": annotation.digest(data) if data else None, "bytes": len(data),
                                "documents": len(docs), "sentences": sum(len(d.segments) for d in docs),
                                "counts_by_domain": dict(Counter(d.domain for d in docs)),
                                "mentions": dict(Counter(m[3] for d in docs for m in d.mentions)),
                                "uncertain_regions": sum(len(d.uncertain) for d in docs)}
    report = {"protocol": "ai-annotation-v3", "stage": "annotate", "profile": PROFILE,
              "rule": calibration["rule"], "calibration_sha256": ai.fingerprint(calibration),
              "teachers": {m: spec["revision"] for m, (spec, _) in teachers.items()},
              "sources": args.sources, "offset": args.offset, "limit": args.limit,
              "release": {"sha256": annotation.digest(release), "bytes": len(release),
                          "inventory_sha256": annotation.digest(annotation.encode(rows)),
                          "documents": len(released), "sentences": sum(len(d.segments) for d in released),
                          "counts_by_domain": dict(Counter(d.domain for d in released)),
                          "mentions": dict(Counter(m[3] for d in released for m in d.mentions)),
                          "mentions_by_domain": {dom: dict(Counter(m[3] for d in released if d.domain == dom
                                                                   for m in d.mentions))
                                                 for dom in sorted({d.domain for d in released})},
                          "uncertain_regions": sum(len(d.uncertain) for d in released),
                          "uncertain_characters": sum(e - s for d in released for _, s, e in d.uncertain),
                          "characters": sum(len(seg.text) for d in released for seg in d.segments),
                          "documents_without_mentions": sum(1 for d in released if not d.mentions)},
              "subsets": subset_reports,
              "pairwise_agreement": {f"{a}|{b}": ai.agreement({(f"{d}:{m[0]}", *m[1:]) for d, ms in passes[a].items() for m in ms},
                                                               {(f"{d}:{m[0]}", *m[1:]) for d, ms in passes[b].items() for m in ms})
                                     for a in sorted(passes) for b in sorted(passes) if a < b},
              "device": device, "seconds": round(time.time() - started, 1)}
    (args.out / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("command", choices=("fit", "calibrate", "annotate"))
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--cache", type=Path, required=True)
    parser.add_argument("--teachers", nargs="+", default=["xlm-roberta-large-ner-ru", "sberbank-rubert-base-ner-ru",
                                                        "rubert-collection3-ner-ru"])
    parser.add_argument("--folds", type=int, default=5)
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--smoke", action="store_true", help="fit: transport check (6 documents, 1 epoch, 2 folds)")
    parser.add_argument("--teacher-root", type=Path, help="calibrate/annotate: directory of saved teachers")
    parser.add_argument("--need", type=int, default=2, help="calibrate/annotate: votes needed (frozen rule)")
    parser.add_argument("--calibration", type=Path, help="annotate: the passing calibration report")
    parser.add_argument("--sources", nargs="+", default=[], help="annotate: Russian training dataset IDs")
    parser.add_argument("--limit", type=int, default=0, help="annotate: maximum sentences")
    parser.add_argument("--offset", type=int, default=0, help="annotate: sentences skipped per source")
    parser.add_argument("--match-release", type=Path, help="annotate: also release the documents of this earlier release")
    parser.add_argument("--subset-sentences", type=int, default=0,
                        help="annotate: also release equal-budget narrow-domain and all-domain subsets")
    args = parser.parse_args()
    return {"fit": run_fit, "calibrate": run_calibrate, "annotate": run_annotate}[args.command](args)


if __name__ == "__main__":
    raise SystemExit(main())
