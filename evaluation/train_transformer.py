"""Fine-tune, tune and export a compact multilingual transformer name/organization recognizer (Kaggle GPU).

    python evaluation/train_transformer.py screen --data DIR --out DIR --models ID ...
    python evaluation/train_transformer.py tune   --data DIR --out DIR --model ID --trials N
    python evaluation/train_transformer.py train  --data DIR --out DIR --model ID --params JSON --seeds 0 1 2
    python evaluation/train_transformer.py export --data DIR --out DIR --checkpoint DIR
    python evaluation/train_transformer.py parity --data DIR --out DIR --checkpoint-dirs ONNX_DIR ...

Run through evaluation/kaggle_run.py (QR-13). DIR holds training.jsonl and development.jsonl
from `train_ner.py prepare`; no test part is read. Every command scores the model alone on
each development dataset (overlap and exact match, per category) and writes an aggregate
JSON receipt; checkpoints and corpora stay in the Kaggle output. Model-level scores select
candidates; the QR-07 gate is applied to the whole detector by real_data.py.
Saved checkpoints and every exported or fused ONNX artifact carry a provenance record bound to
their files (evaluation/provenance.py): corpus, base model, source checkpoint, settings.
"""

import argparse
import hashlib
import json
import math
import random
import shutil
import time
import unicodedata
from collections import Counter, defaultdict
from pathlib import Path

import provenance
from onnx_ner import LABELS, MAX_TOKENS, STRIDE, decode_window, merge_spans

TARGETS = ("PERSON", "ORGANIZATION")
SUPERVISED_LABELS = ("PERSON", "ORGANIZATION", "LOCATION")
THRESHOLD_SWEEP = (0.0, 0.5, 0.6, 0.7, 0.8, 0.85, 0.9, 0.95, 0.98)
# Dynamic quantization variants (onnxruntime.quantization.quantize_dynamic keyword arguments).
QUANTIZATION = {
    "int8": {"weight_type": "QInt8"},
    "int8-per-channel": {"weight_type": "QInt8", "per_channel": True},
    "int8-per-channel-reduce-range": {"weight_type": "QInt8", "per_channel": True, "reduce_range": True},
    "int8-embeddings": {"weight_type": "QInt8", "op_types_to_quantize": ["Gather"]},
}
DEFAULTS = {"learning_rate": 5e-5, "batch_size": 32, "epochs": 3, "warmup": 0.1, "weight_decay": 0.01,
            "dropout": 0.1, "o_weight": 1.0, "label_smoothing": 0.0}


def read(path: Path) -> list[dict]:
    with open(path, encoding="utf-8") as handle:
        return [json.loads(line) for line in handle]


def _seed(seed: int) -> None:
    import numpy
    import torch

    random.seed(seed)
    numpy.random.seed(seed)
    torch.manual_seed(seed)
    torch.cuda.manual_seed_all(seed)


def encode(tokenizer, rows: list[dict]) -> list[dict]:
    """Windows of MAX_TOKENS with STRIDE overlap; every subword inside a mention is tagged (B on the
    first subword of the mention in the window). Special tokens are ignored by the loss."""
    features = []
    chunk_size = 4096
    for base in range(0, len(rows), chunk_size):
        chunk = rows[base:base + chunk_size]
        encoded = tokenizer(
            [row["text"] for row in chunk],
            return_offsets_mapping=True, truncation=True, max_length=MAX_TOKENS,
            stride=STRIDE, return_overflowing_tokens=True, return_special_tokens_mask=True,
        )
        mapping = encoded.get("overflow_to_sample_mapping")
        if mapping is None:
            mapping = list(range(len(encoded["input_ids"])))
        for sample_idx, ids, offsets, special in zip(
            mapping, encoded["input_ids"], encoded["offset_mapping"], encoded["special_tokens_mask"]
        ):
            number = base + sample_idx
            row = rows[number]
            tags, opened = [], set()
            for (start, end), is_special in zip(offsets, special):
                if is_special or start == end:
                    tags.append(-100)
                    continue
                tag = -100 if row.get("annotation", {}).get("coverage", "complete") != "complete" else 0
                # Uncertain regions of an AI release are unknown, never negative (QR-02).
                if any(start < e and s < end for s, e in row.get("unknown", ())):
                    tag = -100
                for index, (s, e, label) in enumerate(row["spans"]):
                    if start < e and s < end:
                        tag = LABELS.index(("I-" if index in opened else "B-") + label)
                        opened.add(index)
                        break
                tags.append(tag)
            if all(tag == -100 for tag in tags):
                continue
            features.append({"input_ids": ids, "labels": tags, "row": number,
                             "partial": row.get("annotation", {}).get("coverage", "complete") != "complete",
                             "offsets": [(a, b) if not sp else (0, 0) for (a, b), sp in zip(offsets, special)]})
    return features


def _batches(features, size, shuffle, generator=None):
    order = list(range(len(features)))
    if shuffle:
        # Length-bucketed batching: shuffle within megabatches, sort each megabatch by length,
        # form batches, then shuffle batch order. Cuts padding waste ~5x on mixed-length corpora.
        generator.shuffle(order)
        mega = size * 64
        batches = []
        for start in range(0, len(order), mega):
            chunk = order[start:start + mega]
            chunk.sort(key=lambda i: len(features[i]["input_ids"]))
            for begin in range(0, len(chunk), size):
                batches.append([features[i] for i in chunk[begin:begin + size]])
        generator.shuffle(batches)
        yield from batches
        return
    order.sort(key=lambda i: len(features[i]["input_ids"]))
    for begin in range(0, len(order), size):
        yield [features[i] for i in order[begin:begin + size]]


def _select_device():
    """Return (device, kind, xm_module) supporting Kaggle TPU (torch_xla), CUDA, or CPU."""
    import os
    import torch

    if os.environ.get("PJRT_DEVICE") == "TPU" or os.environ.get("TPU_NAME") or os.environ.get("COLAB_TPU_ADDR"):
        try:
            import torch_xla
            import torch_xla.core.xla_model as xm

            dev = torch_xla.device() if hasattr(torch_xla, "device") else xm.xla_device()
            return dev, "xla", xm
        except Exception:
            pass
    if torch.cuda.is_available():
        return "cuda", "cuda", None
    return "cpu", "cpu", None


def _bucket_width(width: int, is_xla: bool) -> int:
    """Pad sequence length to a small set of static buckets on XLA/TPU to avoid graph recompilations."""
    if not is_xla:
        return width
    for bucket in (64, 128, 192, 256):
        if width <= bucket:
            return bucket
    return width


def _tensors(batch, pad, device, *, is_xla: bool = False):
    import torch

    width = _bucket_width(max(len(f["input_ids"]) for f in batch), is_xla)
    ids = [f["input_ids"] + [pad] * (width - len(f["input_ids"])) for f in batch]
    mask = [[1] * len(f["input_ids"]) + [0] * (width - len(f["input_ids"])) for f in batch]
    tags = [f["labels"] + [-100] * (width - len(f["input_ids"])) for f in batch]
    return (torch.tensor(ids, dtype=torch.long, device=device),
            torch.tensor(mask, dtype=torch.long, device=device),
            torch.tensor(tags, dtype=torch.long, device=device))


def predict(model, tokenizer, rows, features, device, batch_size=64, *, kind: str | None = None, xm=None) -> list[list]:
    import torch

    if kind is None:
        kind = "cuda" if device == "cuda" else ("xla" if str(device).startswith("xla") else "cpu")
    is_xla = kind == "xla"
    found = [[] for _ in rows]
    model.eval()
    with torch.no_grad():
        for batch in _batches(features, batch_size, shuffle=False):
            ids, mask, _ = _tensors(batch, tokenizer.pad_token_id, device, is_xla=is_xla)
            if kind == "cuda":
                with torch.autocast("cuda", dtype=torch.float16):
                    logits = model(input_ids=ids, attention_mask=mask).logits
            elif is_xla:
                with torch.autocast("xla", dtype=torch.bfloat16):
                    logits = model(input_ids=ids, attention_mask=mask).logits
            else:
                logits = model(input_ids=ids, attention_mask=mask).logits
            probabilities = torch.softmax(logits.float(), dim=-1).cpu().numpy()
            if is_xla and xm is not None:
                xm.mark_step()
            for row, feature in enumerate(batch):
                text = rows[feature["row"]]["text"]
                count = len(feature["input_ids"])
                found[feature["row"]].extend(decode_window(text, feature["offsets"], probabilities[row, :count]))
    model.train()
    return [merge_spans(spans) for spans in found]


def score(rows, predictions, threshold=0.0) -> dict:
    """Model-level development metrics per dataset and category, like real_data.evaluate."""
    counts = defaultdict(Counter)
    confidence = defaultdict(list)  # (score, correct) per category for calibration
    for row, mentions in zip(rows, predictions):
        for target in TARGETS:
            truth = [(s, e) for s, e, label in row["spans"] if label == target]
            predicted = [(s, e, c) for s, e, label, c in mentions if label == target and c >= threshold]
            key = row["dataset"], target
            counts[key]["gold"] += len(truth)
            counts[key]["predicted"] += len(predicted)
            counts[key]["exact"] += len(set(truth) & {(s, e) for s, e, _ in predicted})
            counts[key]["found"] += sum(any(ps < e and s < pe for ps, pe, _ in predicted) for s, e in truth)
            counts[key]["covered"] += sum(any(ps <= s and e <= pe for ps, pe, _ in predicted)
                                          for s, e in truth)
            for ps, pe, c in predicted:
                correct = any(ps < e and s < pe for s, e in truth)
                counts[key]["correct"] += correct
                confidence[target].append((c, correct))
    result = {}
    for (dataset, target), c in sorted(counts.items()):
        p = c["correct"] / c["predicted"] if c["predicted"] else None
        r = c["found"] / c["gold"] if c["gold"] else None
        f = 2 * p * r / (p + r) if p is not None and r is not None and p + r else (0.0 if p is not None and r is not None else None)
        result.setdefault(dataset, {})[target] = {"gold": c["gold"], "predicted": c["predicted"],
                                                  "precision": _r(p), "recall": _r(r), "f1": _r(f),
                                                  "exact_precision": _r(c["exact"] / c["predicted"]) if c["predicted"] else None,
                                                  "protected_fully": _r(c["covered"] / c["gold"]) if c["gold"] else None,
                                                  "exact_recall": _r(c["exact"] / c["gold"]) if c["gold"] else None}
    result["_calibration"] = {target: _ece(values) for target, values in confidence.items()}
    return result


def _ece(values, bins=10) -> dict:
    """Expected calibration error of mention confidence against overlap correctness."""
    if not values:
        return {"n": 0}
    buckets = defaultdict(list)
    for confidence, correct in values:
        buckets[min(bins - 1, int(confidence * bins))].append((confidence, correct))
    ece = sum(len(b) / len(values) * abs(sum(c for c, _ in b) / len(b) - sum(k for _, k in b) / len(b))
              for b in buckets.values())
    return {"n": len(values), "ece": round(ece, 4)}


def _r(value):
    return None if value is None else round(value, 4)


def objective(metrics: dict, *, precision_floor: float = 0.0, privacy_weight: float = 0.25) -> float:
    """Language-balanced privacy-oriented development objective.
    Averages per-category score across datasets (weighting overlap F1, exact F1, and
    fully-protected rate) and penalizes overlap precision below `precision_floor`."""
    values = []
    for dataset, cats in metrics.items():
        if dataset.startswith("_"):
            continue
        for m in cats.values():
            if not m.get("gold"):
                continue
            f1 = m.get("f1") or 0.0
            prot = m.get("protected_fully")
            score_val = f1 if prot is None else (1.0 - privacy_weight) * f1 + privacy_weight * prot
            prec = m.get("precision")
            if precision_floor > 0.0 and prec is not None and prec < precision_floor:
                score_val -= 2.0 * (precision_floor - prec)
            values.append(score_val)
    return sum(values) / len(values) if values else 0.0


def selection_objective(metrics: dict, dataset_languages: dict[str, str], params: dict) -> float:
    """Score the configured category and give each requested language equal weight."""
    dataset = params.get("objective_dataset")
    category = params.get("objective_category")
    languages = params.get("objective_languages")
    scoped = {dataset: metrics[dataset]} if dataset else metrics
    if category:
        scoped = {name: {category: by_category[category]} for name, by_category in scoped.items()
                  if category in by_category}
    options = {"precision_floor": float(params.get("precision_floor", 0.0)),
               "privacy_weight": float(params.get("privacy_weight", 0.0))}
    if not languages:
        return objective(scoped, **options)
    values = []
    for language in languages:
        rows = {name: categories for name, categories in scoped.items()
                if dataset_languages.get(name) == language}
        if not any(m.get("gold") for categories in rows.values() for m in categories.values()):
            raise ValueError(f"development selection has no gold mentions for {language}")
        values.append(objective(rows, **options))
    return sum(values) / len(values)


def _trusted_negative_row(row):
    """Only complete human supervision can increase the loss for an outside token."""
    ann = row.get("annotation", {})
    return ann.get("human_verified") is True and ann.get("coverage") == "complete"


def _false_entity_tokens(tags, predicted, eligible):
    """A human O token currently classified as a name or organization. Never mine -100."""
    entity = (predicted == LABELS.index("B-PERSON")) | (predicted == LABELS.index("I-PERSON"))
    entity |= (predicted == LABELS.index("B-ORGANIZATION")) | (predicted == LABELS.index("I-ORGANIZATION"))
    return (tags == LABELS.index("O")) & eligible & entity


def fit(model_id, train_rows, dev_rows, params, seed, out: Path | None = None, trial=None, log=print,
        revision=None, encoded=None, init_checkpoint: Path | None = None):
    import optuna
    import torch
    from transformers import (
        AutoModelForTokenClassification, AutoTokenizer,
        get_cosine_schedule_with_warmup, get_linear_schedule_with_warmup,
    )

    _seed(seed)
    device, kind, xm = _select_device()
    is_cuda = kind == "cuda"
    is_xla = kind == "xla"
    base, layers = _base(model_id)
    if encoded is not None:
        tokenizer, train_features, dev_features = encoded
    else:
        tokenizer = AutoTokenizer.from_pretrained(str(init_checkpoint) if init_checkpoint else base,
                                                  revision=None if init_checkpoint else revision)
        train_features, dev_features = encode(tokenizer, train_rows), encode(tokenizer, dev_rows)
    if init_checkpoint is not None:
        model = AutoModelForTokenClassification.from_pretrained(
            str(init_checkpoint), num_labels=len(LABELS), id2label=dict(enumerate(LABELS)),
            label2id={label: i for i, label in enumerate(LABELS)},
            **_dropout(str(init_checkpoint), params["dropout"]),
        ).to(device)
    else:
        model = AutoModelForTokenClassification.from_pretrained(
            base, num_labels=len(LABELS), id2label=dict(enumerate(LABELS)),
            label2id={label: i for i, label in enumerate(LABELS)}, revision=revision,
            **_dropout(base, params["dropout"], revision),
            **({"num_hidden_layers": layers} if layers else {})).to(device)
    if params.get("freeze_embeddings", False):
        model.get_input_embeddings().requires_grad_(False)
    if params.get("gradient_checkpointing", False):
        model.gradient_checkpointing_enable()
    grad_accum = max(1, int(params.get("gradient_accumulation", 1)))
    steps = math.ceil(math.ceil(len(train_features) / params["batch_size"]) / grad_accum) * params["epochs"]
    if params.get("optimizer") == "adafactor":
        from transformers import Adafactor
        optimizer = Adafactor(
            model.parameters(),
            lr=params["learning_rate"],
            scale_parameter=False,
            relative_step=False,
            warmup_init=False,
            weight_decay=params["weight_decay"],
        )
    else:
        optimizer = torch.optim.AdamW(model.parameters(), lr=params["learning_rate"], weight_decay=params["weight_decay"])
    sched_fn = get_cosine_schedule_with_warmup if params.get("scheduler") == "cosine" else get_linear_schedule_with_warmup
    schedule = sched_fn(optimizer, int(params["warmup"] * steps), max(1, steps))
    weights = torch.ones(len(LABELS), device=device)
    weights[0] = params["o_weight"]
    org_weight = float(params.get("org_weight", 1.0))
    if org_weight != 1.0:
        weights[LABELS.index("B-ORGANIZATION")] = org_weight
        weights[LABELS.index("I-ORGANIZATION")] = org_weight
    partial_weight = float(params.get("partial_weight", 1.0))
    hard_weight = float(params.get("hard_negative_weight", 1.0))
    marginalize_loc = bool(params.get("marginalize_missing_location", False))
    if not math.isfinite(hard_weight) or hard_weight < 1 or not math.isfinite(partial_weight) or partial_weight <= 0:
        raise ValueError("Invalid training supervision weight")
    # Identify datasets that never annotate LOCATION so O tokens in those datasets do not
    # suppress the LOCATION contrast head (QR-02: missing labels must not become negatives).
    loc_datasets: set[str] = set()
    if marginalize_loc:
        for row in train_rows:
            if any(lab == "LOCATION" for _, _, lab in (row.get("spans") or ())):
                loc_datasets.add(row.get("dataset", ""))
    weighted = partial_weight != 1.0 or hard_weight != 1.0 or marginalize_loc
    label_smoothing = float(params.get("label_smoothing", 0.0))
    loss_function = torch.nn.CrossEntropyLoss(
        weight=weights, ignore_index=-100, label_smoothing=label_smoothing,
        reduction="none" if weighted else "mean",
    )
    o_idx = LABELS.index("O")
    b_loc_idx = LABELS.index("B-LOCATION")
    i_loc_idx = LABELS.index("I-LOCATION")
    scaler = torch.amp.GradScaler(enabled=is_cuda)
    if is_cuda:
        torch.cuda.reset_peak_memory_stats()
    generator = random.Random(seed)
    history, best = [], (-1e9, None)
    patience = int(params.get("early_stopping_patience", 0))
    no_improve = 0
    dataset_languages = {row["dataset"]: row["language"] for row in dev_rows if row.get("language")}
    started = time.time()
    for epoch in range(params["epochs"]):
        total, batches = 0.0, 0
        mined = torch.zeros((), device=device, dtype=torch.long)
        optimizer.zero_grad(set_to_none=True)
        batch_list = list(_batches(train_features, params["batch_size"], True, generator))
        for step_idx, batch in enumerate(batch_list, 1):
            ids, mask, tags = _tensors(batch, tokenizer.pad_token_id, device, is_xla=is_xla)
            if is_cuda:
                with torch.autocast("cuda", dtype=torch.float16):
                    logits = model(input_ids=ids, attention_mask=mask).logits
            elif is_xla:
                with torch.autocast("xla", dtype=torch.bfloat16):
                    logits = model(input_ids=ids, attention_mask=mask).logits
            else:
                logits = model(input_ids=ids, attention_mask=mask).logits
            if weighted:
                logits_f = logits.float()
                per_token = loss_function(logits_f.view(-1, len(LABELS)), tags.view(-1)).view_as(tags)
                if marginalize_loc:
                    # For complete rows from datasets without LOCATION annotations, tag==0 means
                    # "not PERSON and not ORGANIZATION" (i.e. O or B-LOCATION or I-LOCATION).
                    no_loc_row = torch.tensor(
                        [(not f.get("partial")) and (train_rows[f["row"]].get("dataset", "") not in loc_datasets)
                         for f in batch],
                        device=device, dtype=torch.bool,
                    ).unsqueeze(1)
                    no_loc_o = no_loc_row & (tags == o_idx)
                    if no_loc_o.any():
                        log_probs = torch.log_softmax(logits_f, dim=-1)
                        # Marginalized NLL: -log(P(O) + P(B-LOC) + P(I-LOC)), scaled by o_weight
                        non_target_lp = torch.logsumexp(
                            torch.stack((log_probs[..., o_idx], log_probs[..., b_loc_idx], log_probs[..., i_loc_idx]), dim=-1),
                            dim=-1,
                        )
                        marg_loss = -non_target_lp * weights[o_idx]
                        per_token = torch.where(no_loc_o, marg_loss, per_token)
                row_scale = torch.tensor(
                    [partial_weight if f.get("partial") else 1.0 for f in batch],
                    device=device, dtype=torch.float32,
                ).unsqueeze(1)
                valid = (tags != -100).float()
                if hard_weight != 1.0:
                    eligible = torch.tensor([_trusted_negative_row(train_rows[f["row"]]) for f in batch],
                                            device=device, dtype=torch.bool).unsqueeze(1)
                    hard = _false_entity_tokens(tags, logits.detach().argmax(-1), eligible)
                    mined += hard.sum()
                    row_scale = row_scale * (1.0 + (hard_weight - 1.0) * hard.float())
                denom = (valid * row_scale).sum().clamp_min(1.0)
                loss = (per_token * valid * row_scale).sum() / denom
            else:
                loss = loss_function(logits.float().view(-1, len(LABELS)), tags.view(-1))
            if is_xla:
                (loss / grad_accum).backward()
                if step_idx % grad_accum == 0 or step_idx == len(batch_list):
                    torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
                    xm.optimizer_step(optimizer, barrier=True)
                    optimizer.zero_grad(set_to_none=True)
                    schedule.step()
                else:
                    xm.mark_step()
            else:
                scaler.scale(loss / grad_accum).backward()
                if step_idx % grad_accum == 0 or step_idx == len(batch_list):
                    scaler.unscale_(optimizer)
                    torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
                    scale_before = scaler.get_scale() if is_cuda else 1.0
                    scaler.step(optimizer)
                    scaler.update()
                    optimizer.zero_grad(set_to_none=True)
                    # Only advance LR scheduler if optimizer actually stepped (not skipped by FP16 overflow).
                    if not is_cuda or scaler.get_scale() >= scale_before:
                        schedule.step()
            total, batches = total + float(loss.detach().item()), batches + 1
        metrics = score(dev_rows, predict(model, tokenizer, dev_rows, dev_features, device,
                                          batch_size=128 if (is_cuda or is_xla) else 64, kind=kind, xm=xm),
                        threshold=float(params.get("objective_threshold", 0.0)))
        value = selection_objective(metrics, dataset_languages, params)
        history.append({"epoch": epoch + 1, "train_loss": round(total / max(1, batches), 4),
                        "objective": round(value, 4), "seconds": round(time.time() - started)})
        if hard_weight != 1.0:
            history[-1]["human_hard_negative_tokens"] = int(mined.item())
        log(json.dumps(history[-1]))
        if value > best[0]:
            best = (value, metrics)
            no_improve = 0
            if out is not None:
                if is_xla:
                    model.to("cpu")
                    model.save_pretrained(out)
                    model.to(device)
                else:
                    model.save_pretrained(out)
                tokenizer.save_pretrained(out)
        else:
            no_improve += 1
        if trial is not None:
            trial.set_user_attr("history", history)
            trial.set_user_attr("cuda_peak_allocated_bytes",
                                torch.cuda.max_memory_allocated() if is_cuda else None)
            trial.report(value, epoch)
            if trial.should_prune():
                raise optuna.TrialPruned()
        if patience > 0 and no_improve >= patience:
            break
    device_name = torch.cuda.get_device_name(0) if is_cuda else (str(device) if is_xla else "cpu")
    return {"objective": round(best[0], 4), "metrics": best[1], "history": history,
            "parameters": sum(p.numel() for p in model.parameters()), "train_windows": len(train_features),
            "seconds": round(time.time() - started),
            "device": device_name,
            "cuda_peak_allocated_bytes": torch.cuda.max_memory_allocated() if is_cuda else None}


def _base(model_id: str) -> tuple[str, int | None]:
    """`org/model@K` is the pretrained encoder cut to its first K layers (the lower layers keep their
    pretrained weights; the rest are not loaded): K/12 of the compute per token of a 12-layer model."""
    base, _, layers = model_id.partition("@")
    if layers and not (layers.isdigit() and int(layers) >= 1):
        raise ValueError(f"layer count in {model_id}")
    return base, int(layers) if layers else None


def _dropout(model_id: str, value: float, revision=None) -> dict:
    from transformers import AutoConfig

    config = AutoConfig.from_pretrained(model_id, revision=revision)
    keys = [k for k in ("hidden_dropout_prob", "attention_probs_dropout_prob", "dropout", "attention_dropout")
            if hasattr(config, k)]
    return {key: value for key in keys}


def _uppercase_views(rows: list[dict], prob: float) -> list[dict]:
    """Deterministic training-only case-robust views of real human-written rows (QR-02 compliant).
    Teaches ALL-CAPS headers and mixed-case legal signatures with ALL-CAPS surnames without
    fabricating any source text; only transforms rows where uppercasing preserves exact char offsets."""
    if prob <= 0.0:
        return []
    views = []
    for row in rows:
        if row.get("annotation", {}).get("coverage", "complete") != "complete":
            continue
        spans = row.get("spans") or []
        if not spans:
            continue
        text = row["text"]
        digest = int(hashlib.sha256(text.encode("utf-8")).hexdigest()[:8], 16) / 0xFFFFFFFF
        if digest < prob:
            # Span-level ALL-CAPS view for PERSON and ORGANIZATION mentions (matches legal
            # signatures like "төрағасы СӘРСЕНОВ" and ALL-CAPS company names like "ACME CORP").
            target_spans = [(s, e) for s, e, lab in spans if lab in ("PERSON", "ORGANIZATION")]
            if target_spans:
                chars = list(text)
                ok = True
                for s, e in target_spans:
                    seg = text[s:e]
                    up = seg.upper()
                    if len(up) != len(seg):
                        ok = False
                        break
                    chars[s:e] = list(up)
                transformed = "".join(chars)
                if ok and transformed != text:
                    views.append({**row, "text": transformed})
        if digest < prob * 0.5:
            # Whole-sentence ALL-CAPS view (matches ALL-CAPS headings, tables, party blocks).
            up_all = text.upper()
            if len(up_all) == len(text) and up_all != text:
                views.append({**row, "text": up_all})
    return views


# Input view declared by the exported artifact (detection_ner.VIEWS); set from --view in main().
VIEW: str | None = None


def view_rows(rows: list[dict], view: str | None = None) -> list[dict]:
    """Rows as the model reads them under `view` (detection_ner.glue_view), mentions moved with
    their characters, so training, development scoring and the shipped runtime see one text."""
    view = VIEW if view is None else view
    if view is None:
        return rows
    from privacyguard.detection_ner import VIEWS, glue_view

    if view not in VIEWS:
        raise SystemExit(f"unknown input view {view!r}")
    result = []
    for row in rows:
        text, origin = glue_view(row["text"])
        if origin is None:
            result.append(row)
            continue
        position = [0] * len(row["text"])
        for index, source in enumerate(origin):
            position[source] = index  # the source character, not the blank inserted before it
        spans = [[position[s], position[e - 1] + 1, *rest] for s, e, *rest in row["spans"]]
        viewed = {**row, "text": text, "spans": spans}
        if "unknown" in row:
            viewed["unknown"] = [[position[s], position[e - 1] + 1] for s, e in row["unknown"]]
        result.append(viewed)
    return result


def _data(directory: Path, include_partial=False, complete_ru_repeat: int = 1,
          max_partial_per_dataset: int | None = None, *,
          complete_kk_legal_repeat: int = 1, uppercase_prob: float = 0.0,
          max_per_dataset: int | None = None, train_languages: list[str] | None = None,
          train_datasets: list[str] | None = None, dataset_caps: dict[str, int] | None = None):
    training = read(directory / "training.jsonl")
    if train_languages:
        allowed_langs = set(train_languages)
        training = [row for row in training if row.get("language") in allowed_langs]
    if train_datasets:
        # One prepared corpus serves several data-mix arms; every arm names its datasets.
        allowed = set(train_datasets)
        training = [row for row in training if row.get("dataset") in allowed]
    if max_per_dataset is not None or dataset_caps:
        by_ds_complete: dict[str, list[dict]] = defaultdict(list)
        for row in training:
            by_ds_complete[row.get("dataset", "")].append(row)
        capped = []
        for ds_name, rows in sorted(by_ds_complete.items()):
            cap = (dataset_caps or {}).get(ds_name, max_per_dataset)
            if cap is not None and len(rows) > cap:
                rows.sort(key=lambda r: hashlib.sha256(r["text"].encode("utf-8")).hexdigest())
                rows = rows[:cap]
            capped.extend(rows)
        training = capped
    if complete_ru_repeat > 1:
        ru_complete = [row for row in training if row.get("language") == "ru"]
        for _ in range(complete_ru_repeat - 1):
            training.extend(ru_complete)
    if complete_kk_legal_repeat > 1:
        kk_legal = [row for row in training if row.get("dataset", "").startswith("kk-legal-")]
        for _ in range(complete_kk_legal_repeat - 1):
            training.extend(kk_legal)
    if uppercase_prob > 0.0:
        training.extend(_uppercase_views(training, uppercase_prob))
    if include_partial:
        by_ds: dict[str, list[dict]] = defaultdict(list)
        with open(directory / "auxiliary.jsonl", encoding="utf-8") as handle:
            for line in handle:
                row = json.loads(line)
                if row["annotation"]["coverage"] != "partial":
                    continue
                if train_datasets and row["dataset"] not in train_datasets:
                    continue
                if train_languages and row.get("language") not in allowed_langs:
                    continue
                spans = [span for span in row["spans"] if span[2] in SUPERVISED_LABELS]
                if spans:
                    by_ds[row["dataset"]].append({**row, "spans": spans})
        for ds_name, rows in sorted(by_ds.items()):
            cap = (dataset_caps or {}).get(ds_name, max_partial_per_dataset)
            if cap is not None and len(rows) > cap:
                rows.sort(key=lambda r: hashlib.sha256(r["text"].encode("utf-8")).hexdigest())
                rows = rows[:cap]
            training.extend(rows)
    selected = {row["dataset"] for row in training}
    if (set(train_datasets or ()) | set(dataset_caps or ())) - selected:
        raise SystemExit("requested training datasets or caps have no matching rows")
    return view_rows(training), view_rows(read(directory / "development.jsonl"))


def _caps(raw: str | None) -> dict[str, int] | None:
    """Per-dataset deterministic row caps, a JSON object of dataset id to a positive count."""
    if not raw:
        return None
    caps = json.loads(raw)
    if not isinstance(caps, dict) or not all(isinstance(k, str) and type(v) is int and v > 0 for k, v in caps.items()):
        raise SystemExit("--dataset-caps must map dataset ids to positive row counts")
    return caps


def _verify_corpus(directory: Path, *, include_partial: bool = False, need_train: bool = True) -> tuple[dict, str]:
    """Fail-closed verification of corpus provenance, file hashes, and leakage freshness."""
    required = (("training.jsonl",) if need_train else ()) + ("development.jsonl",) + (
        ("auxiliary.jsonl",) if include_partial else ()
    )
    try:
        return provenance.require_corpus_integrity(directory, allow_research=True, require_fresh=True,
                                                   require_files=required, include_partial=include_partial)
    except provenance.ProvenanceError as exc:
        raise SystemExit(f"transformer pipeline blocked by leakage/provenance gate: {exc}") from None


def _study_fingerprint(corpus_prov_sha: str, args, *, repeat: int, pweight: float,
                       max_partial: int | None) -> str:
    payload = {
        "corpus_provenance_sha256": corpus_prov_sha,
        "model": args.model,
        "revision": args.revision,
        "include_partial": bool(args.include_partial),
        "complete_ru_repeat": repeat,
        "complete_kk_legal_repeat": getattr(args, "complete_kk_legal_repeat", 1),
        "uppercase_prob": getattr(args, "uppercase_prob", 0.0),
        "view": getattr(args, "view", None),
        "max_partial_per_dataset": max_partial,
        "partial_weight": pweight,
        "max_epochs": getattr(args, "max_epochs", None),
        "objective_dataset": getattr(args, "objective_dataset", None),
        "no_label_smoothing": bool(getattr(args, "no_label_smoothing", False)),
        "supervision": "masked-v2",
    }
    payload.update(_objective_options(args))
    return provenance.canonical_digest(payload)


def _objective_options(args) -> dict:
    return {key: value for key in ("objective_category", "objective_languages", "precision_floor",
                                   "privacy_weight", "objective_threshold")
            if (value := getattr(args, key, None)) is not None}


def _write(path: Path, value) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def screen(args) -> None:
    """Each candidate encoder with the same default fine-tuning (controlled comparison)."""
    _verify_corpus(args.data, include_partial=args.include_partial)
    repeat = getattr(args, "complete_ru_repeat", 1)
    kk_legal_repeat = getattr(args, "complete_kk_legal_repeat", 1)
    uppercase_prob = getattr(args, "uppercase_prob", 0.0)
    pweight = getattr(args, "partial_weight", 1.0)
    max_partial = getattr(args, "max_partial_per_dataset", None)
    train_rows, dev_rows = _data(args.data, args.include_partial, repeat, max_partial,
                                 complete_kk_legal_repeat=kk_legal_repeat, uppercase_prob=uppercase_prob)
    params = {**DEFAULTS, "epochs": args.epochs, "partial_weight": pweight, **_objective_options(args)}
    results = {}
    for model_id in args.models:
        print(f"screening {model_id}", flush=True)
        results[model_id] = fit(model_id, train_rows, dev_rows, params, 0, revision=args.revision)
        _write(args.out / "screen.json", {"parameters": params, "include_partial": args.include_partial,
                                          "complete_ru_repeat": repeat,
                                          "max_partial_per_dataset": max_partial,
                                          "results": results})


def tune(args) -> None:
    """Optuna TPE search on development data with median pruning per epoch."""
    import optuna
    from transformers import AutoTokenizer

    _, corpus_prov_sha = _verify_corpus(args.data, include_partial=args.include_partial)
    repeat = getattr(args, "complete_ru_repeat", 1)
    kk_legal_repeat = getattr(args, "complete_kk_legal_repeat", 1)
    uppercase_prob = getattr(args, "uppercase_prob", 0.0)
    pweight = getattr(args, "partial_weight", 1.0)
    max_partial = getattr(args, "max_partial_per_dataset", None)
    fingerprint = _study_fingerprint(corpus_prov_sha, args, repeat=repeat, pweight=pweight, max_partial=max_partial)
    train_rows, dev_rows = _data(args.data, args.include_partial, repeat, max_partial,
                                 complete_kk_legal_repeat=kk_legal_repeat, uppercase_prob=uppercase_prob)
    base, _ = _base(args.model)
    tokenizer = AutoTokenizer.from_pretrained(base, revision=args.revision)
    cached = (tokenizer, encode(tokenizer, train_rows), encode(tokenizer, dev_rows))
    args.out.mkdir(parents=True, exist_ok=True)
    log = open(args.out / "tune.log", "a", encoding="utf-8")

    def run(trial):
        params = {
            "learning_rate": trial.suggest_float("learning_rate", 1e-5, 1.5e-4, log=True),
            "batch_size": trial.suggest_categorical("batch_size", [32, 64]),
            "epochs": trial.suggest_int("epochs", 2, args.max_epochs),
            "warmup": trial.suggest_float("warmup", 0.0, 0.2),
            "weight_decay": trial.suggest_float("weight_decay", 0.0, 0.1),
            "dropout": trial.suggest_float("dropout", 0.0, 0.2),
            "o_weight": trial.suggest_float("o_weight", 0.8, 2.4),
            "label_smoothing": 0.0 if args.no_label_smoothing else trial.suggest_float("label_smoothing", 0.0, 0.1),
            "partial_weight": pweight,
        }
        if args.objective_dataset:
            params["objective_dataset"] = args.objective_dataset
        params.update(_objective_options(args))
        result = fit(args.model, train_rows, dev_rows, params, 0, trial=trial, revision=args.revision,
                     encoded=cached,
                     log=lambda line: (log.write(f"trial {trial.number} {line}\n"), log.flush()))
        trial.set_user_attr("metrics", result["metrics"])
        trial.set_user_attr("history", result["history"])
        return result["objective"]

    storage = f"sqlite:///{args.out / 'optuna.db'}"
    if args.journal:
        from optuna.storages import JournalStorage
        from optuna.storages.journal import JournalFileBackend

        storage = JournalStorage(JournalFileBackend(str(args.out / "optuna.jsonl")))
    study = optuna.create_study(direction="maximize", sampler=optuna.samplers.TPESampler(seed=0),
                                pruner=optuna.pruners.MedianPruner(n_startup_trials=4, n_warmup_steps=1),
                                study_name=f"privacyguard-{args.model.split('/')[-1]}",
                                storage=storage, load_if_exists=True)
    recorded_fp = study.user_attrs.get("study_fingerprint")
    if recorded_fp is not None and recorded_fp != fingerprint:
        raise SystemExit("resumed Optuna study fingerprint does not match current corpus or configuration")
    if recorded_fp is None and study.trials:
        raise SystemExit("resumed Optuna study lacks a bound corpus/configuration fingerprint")
    study.set_user_attr("study_fingerprint", fingerprint)
    study.set_user_attr("corpus_provenance_sha256", corpus_prov_sha)
    if args.journal:
        # A single worker owns a restored journal. An interrupted trial consumes budget
        # and remains in the record. Seed each sampling attempt by its ordinal on resume.
        for trial in study.get_trials(states=(optuna.trial.TrialState.RUNNING,)):
            study.tell(trial.number, state=optuna.trial.TrialState.FAIL)
    if not args.journal or not study.trials:
        study.enqueue_trial(DEFAULTS | {"epochs": min(3, args.max_epochs)})
    if args.journal:
        started = time.monotonic()
        completed = sum(t.state.is_finished() for t in study.trials)
        stop = args.trials if args.trial_chunk is None else min(args.trials, completed + args.trial_chunk)
        for number in range(completed, stop):
            remaining = None if args.timeout is None else args.timeout - (time.monotonic() - started)
            if remaining is not None and remaining <= 0:
                break
            study.sampler = optuna.samplers.TPESampler(seed=number)
            study.optimize(run, n_trials=1, timeout=remaining, gc_after_trial=True)
    else:
        study.optimize(run, n_trials=args.trials, timeout=args.timeout, gc_after_trial=True)
    trials = [{"number": t.number, "state": t.state.name, "value": t.value, "params": t.params,
               "history": t.user_attrs.get("history"), "metrics": t.user_attrs.get("metrics"),
               "cuda_peak_allocated_bytes": t.user_attrs.get("cuda_peak_allocated_bytes"),
               "seconds": t.duration.total_seconds() if t.duration else None}
              for t in study.trials]
    complete = [t for t in study.trials if t.state.name == "COMPLETE"]
    _write(args.out / "tune.json", {"model": args.model, "include_partial": args.include_partial,
                                    "sampler": "TPE seed by trial ordinal" if args.journal else "TPE seed 0",
                                    "revision": args.revision, "pruner": "median, 4 startup, 1 warmup",
                                    "objective": objective.__doc__, "objective_options": _objective_options(args),
                                    "study_fingerprint": fingerprint, "best": {"number": study.best_trial.number,
                                    "value": study.best_value, "params": study.best_params} if complete else None,
                                    "trials": trials})


def train(args) -> None:
    """The selected configuration with several seeds; seed variance shows whether the result is stable."""
    corpus, _ = _verify_corpus(args.data, include_partial=args.include_partial)
    max_partial = getattr(args, "max_partial_per_dataset", None)
    train_rows, dev_rows = _data(
        args.data, args.include_partial, getattr(args, "complete_ru_repeat", 1), max_partial,
        complete_kk_legal_repeat=getattr(args, "complete_kk_legal_repeat", 1),
        uppercase_prob=getattr(args, "uppercase_prob", 0.0),
        max_per_dataset=getattr(args, "max_per_dataset", None),
        train_languages=getattr(args, "train_languages", None),
        train_datasets=getattr(args, "train_datasets", None),
        dataset_caps=_caps(getattr(args, "dataset_caps", None)),
    )
    selection = {
        "train_languages": getattr(args, "train_languages", None),
        "train_datasets": getattr(args, "train_datasets", None),
        "dataset_caps": _caps(getattr(args, "dataset_caps", None)),
        "max_per_dataset": getattr(args, "max_per_dataset", None),
        "complete_kk_legal_repeat": getattr(args, "complete_kk_legal_repeat", 1),
        "uppercase_prob": getattr(args, "uppercase_prob", 0.0),
        "view": VIEW, "training_rows": dict(Counter(row["dataset"] for row in train_rows)),
    }
    raw_params = (json.loads(Path(args.params).read_text(encoding="utf-8"))
                  if Path(args.params).is_file() else json.loads(args.params))
    if "best_params" in raw_params and isinstance(raw_params["best_params"], dict):
        raw_params = raw_params["best_params"]
    if "lr" in raw_params and "learning_rate" not in raw_params:
        raw_params["learning_rate"] = raw_params.pop("lr")
    params = {**DEFAULTS, "partial_weight": getattr(args, "partial_weight", 1.0), **raw_params,
              **_objective_options(args)}
    revision = getattr(args, "revision", None)
    init_checkpoint = getattr(args, "init_checkpoint", None)
    parent_record = None
    if init_checkpoint is not None:
        try:
            parent_record = provenance.require_parent_integrity(init_checkpoint, allow_research=True)
        except provenance.ProvenanceError as exc:
            raise SystemExit(f"continued training blocked by parent provenance gate: {exc}") from None
    cached = None
    try:
        from transformers import AutoTokenizer

        base, _ = _base(args.model)
        tokenizer = AutoTokenizer.from_pretrained(str(init_checkpoint) if init_checkpoint else base,
                                                  revision=None if init_checkpoint else revision)
        cached = (tokenizer, encode(tokenizer, train_rows), encode(tokenizer, dev_rows))
    except ImportError:
        cached = None
    runs = {}
    for seed in args.seeds:
        out = args.out / f"checkpoint-seed{seed}" if seed == args.seeds[0] else None
        runs[seed] = fit(args.model, train_rows, dev_rows, params, seed, out=out, revision=revision,
                         encoded=cached, init_checkpoint=init_checkpoint)
        if out is not None:
            provenance.stamp(out, provenance.derive(
                "continue" if init_checkpoint is not None else "train",
                source=parent_record, corpus=corpus, include_partial=args.include_partial,
                base_model=_base(args.model)[0], unverified=[],
                settings={**selection, "model": args.model, "revision": revision, "params": params, "seed": seed,
                          "complete_ru_repeat": getattr(args, "complete_ru_repeat", 1),
                          "max_partial_per_dataset": max_partial,
                          "supervision": "masked-v2"}))
        _write(args.out / "train.json", {**selection, "model": args.model, "revision": revision,
                                         "init_checkpoint": str(init_checkpoint) if init_checkpoint else None,
                                         "params": params, "include_partial": args.include_partial,
                                         "complete_ru_repeat": getattr(args, "complete_ru_repeat", 1),
                                         "max_partial_per_dataset": max_partial,
                                         "supervision": "masked-v2",
                                         "runs": runs,
                                         "checkpoint": f"checkpoint-seed{args.seeds[0]}"})


def _script_allowed(piece: str) -> bool:
    """A vocabulary piece of the product's scripts: its letters are Latin or Cyrillic; digits,
    punctuation, symbols (including the word-start marker) and combining marks are allowed."""
    for char in piece:
        category = unicodedata.category(char)
        if category[0] not in "LM":  # the word-start marker U+2581 is a symbol
            continue
        name = unicodedata.name(char, "")
        if not (name.startswith(("LATIN", "CYRILLIC")) or (category[0] == "M" and ord(char) < 0x370)):
            return False
    return True


def prune_vocabulary(tokenizer: dict) -> tuple[dict, list[int]]:
    """A Unigram or WordPiece tokenizer limited to Latin and Cyrillic pieces, and the kept old ids in order.

    Kazakh, Russian and English words segment identically (every piece they can use is kept);
    characters of other scripts become `<unk>` / `[UNK]`. Special and added tokens keep their role."""
    model = tokenizer["model"]
    kind = model["type"]
    if kind not in ("Unigram", "WordPiece"):
        raise SystemExit(f"vocabulary pruning supports Unigram and WordPiece tokenizers only, got {kind}")
    pruned = json.loads(json.dumps(tokenizer))
    if kind == "Unigram":
        special = {item["id"] for item in tokenizer.get("added_tokens", [])} | {model["unk_id"]}
        keep = [index for index, (piece, _) in enumerate(model["vocab"]) if index in special or _script_allowed(piece)]
        new_id = {old: new for new, old in enumerate(keep)}
        pruned["model"]["vocab"] = [model["vocab"][index] for index in keep]
        pruned["model"]["unk_id"] = new_id[model["unk_id"]]
    else:
        vocab = model["vocab"]
        unk_token = model.get("unk_token", "[UNK]")
        special = {item["id"] for item in tokenizer.get("added_tokens", [])}
        if unk_token in vocab:
            special.add(vocab[unk_token])
        prefix = model.get("continuing_subword_prefix", "##")
        ordered = sorted(vocab.items(), key=lambda pair: pair[1])
        kept = [
            (piece, index)
            for piece, index in ordered
            if index in special or _script_allowed(piece[len(prefix):] if prefix and piece.startswith(prefix) else piece)
        ]
        keep = [index for _, index in kept]
        new_id = {old: new for new, old in enumerate(keep)}
        pruned["model"]["vocab"] = {piece: new_id[index] for piece, index in kept}
    for item in pruned.get("added_tokens", []):
        item["id"] = new_id[item["id"]]

    def remap(node):
        if isinstance(node, dict):
            for key, value in node.items():
                if key in ("cls", "sep") and isinstance(value, list) and len(value) == 2:
                    node[key] = [value[0], new_id[value[1]]]
                elif key == "ids" and isinstance(value, list) and all(isinstance(v, int) for v in value):
                    node[key] = [new_id[v] for v in value]
                else:
                    remap(value)
        elif isinstance(node, list):
            for value in node:
                remap(value)

    remap(pruned.get("post_processor"))
    return pruned, keep


def quantize_embeddings_per_row(source: Path, target: Path, min_rows: int = 25000, rows=None) -> None:
    """Symmetric int8 word embeddings with one scale per vocabulary row; all other weights stay
    fp32. A shared scale over a 250k-row table is what costs dynamic quantization its parity.
    `rows` keeps only those vocabulary rows (see `prune_vocabulary`), in that order."""
    import numpy
    import onnx
    from onnx import helper, numpy_helper

    model = onnx.load(str(source))
    graph = model.graph
    initializers = {item.name: item for item in graph.initializer}
    for node in list(graph.node):
        table = initializers.get(node.input[0]) if node.op_type == "Gather" else None
        if table is None or len(table.dims) != 2 or table.dims[0] < min_rows:
            continue
        weights = numpy_helper.to_array(table).astype(numpy.float32)
        if rows is not None:
            weights = weights[numpy.asarray(rows)]
        scales = numpy.maximum(numpy.abs(weights).max(axis=1), 1e-12) / 127.0
        values = numpy.clip(numpy.rint(weights / scales[:, None]), -127, 127).astype(numpy.int8)
        name = table.name
        graph.initializer.remove(table)
        graph.initializer.extend([numpy_helper.from_array(values, f"{name}_int8"),
                                  numpy_helper.from_array(scales.astype(numpy.float32), f"{name}_scale"),
                                  numpy_helper.from_array(numpy.array([-1], dtype=numpy.int64), f"{name}_axis")])
        output = node.output[0]
        replacement = [
            helper.make_node("Gather", [f"{name}_int8", node.input[1]], [f"{output}_q"], axis=0),
            helper.make_node("Cast", [f"{output}_q"], [f"{output}_f"], to=onnx.TensorProto.FLOAT),
            helper.make_node("Gather", [f"{name}_scale", node.input[1]], [f"{output}_s"], axis=0),
            helper.make_node("Unsqueeze", [f"{output}_s", f"{name}_axis"], [f"{output}_s2"]),
            helper.make_node("Mul", [f"{output}_f", f"{output}_s2"], [output]),
        ]
        position = list(graph.node).index(node)
        graph.node.remove(node)
        for offset, item in enumerate(replacement):
            graph.node.insert(position + offset, item)
    onnx.checker.check_model(model)
    onnx.save(model, str(target))


def export(args) -> None:
    """ONNX export, int8 dynamic quantization, and parity of the shipped runtime with PyTorch."""
    import numpy
    import onnxruntime
    import torch
    from onnxruntime.quantization import QuantType, quantize_dynamic
    from transformers import AutoModelForTokenClassification, AutoTokenizer

    from onnx_ner import OnnxNerModel
    from privacyguard.detection_ner import model_digest

    _verify_corpus(args.data, need_train=False)
    try:
        origin = provenance.require_parent_integrity(args.checkpoint, allow_research=True)
    except provenance.ProvenanceError as exc:
        raise SystemExit(f"export blocked by checkpoint provenance gate: {exc}") from None
    if args.out.resolve().is_relative_to((provenance.ROOT / "src" / "privacyguard" / "models").resolve()):
        provenance.require_deployable(origin)
    unverified = []
    tokenizer = AutoTokenizer.from_pretrained(args.checkpoint)
    model = AutoModelForTokenClassification.from_pretrained(args.checkpoint).eval()
    work = args.out / "fp32-export"
    work.mkdir(parents=True, exist_ok=True)
    sample = tokenizer(["Пример текста", "Example"], return_tensors="pt", padding=True)

    class Logits(torch.nn.Module):
        def __init__(self, inner):
            super().__init__()
            self.inner = inner

        def forward(self, input_ids, attention_mask):
            return self.inner(input_ids=input_ids, attention_mask=attention_mask).logits

    kwargs = {"dynamo": False} if "dynamo" in torch.onnx.export.__code__.co_varnames else {}
    torch.onnx.export(Logits(model), (sample["input_ids"], sample["attention_mask"]), str(work / "model.onnx"),
                      input_names=["input_ids", "attention_mask"], output_names=["logits"], opset_version=17,
                      dynamic_axes={"input_ids": {0: "batch", 1: "tokens"}, "attention_mask": {0: "batch", 1: "tokens"},
                                    "logits": {0: "batch", 1: "tokens"}}, do_constant_folding=True, **kwargs)
    dev_rows = view_rows(read(args.data / "development.jsonl"))
    texts = [row["text"] for row in dev_rows]
    # Parity on every development line (QR-07 criterion 5); speed on an evenly spaced sample.
    ref_device = "cuda" if torch.cuda.is_available() else "cpu"
    if ref_device == "cuda":
        model.to(ref_device)
    reference = predict(model, tokenizer, dev_rows, encode(tokenizer, dev_rows), ref_device)
    timed = texts[:: max(1, len(texts) // args.parity)][: args.parity]
    characters = sum(len(text) for text in timed)
    variants = {}
    for name in args.quantization:
        target = args.out / name
        target.mkdir(parents=True, exist_ok=True)
        if name == "fp32":
            shutil.copyfile(work / "model.onnx", target / "model.onnx")
        elif name == "int8-embeddings-per-row":
            quantize_embeddings_per_row(work / "model.onnx", target / "model.onnx")
        elif name == "int8-embeddings-per-row-latin-cyrillic":
            pruned, keep = prune_vocabulary(json.loads(tokenizer.backend_tokenizer.to_str()))
            quantize_embeddings_per_row(work / "model.onnx", target / "model.onnx", rows=keep)
        elif name in ("int8-per-row-mm-uint8-latin-cyrillic", "int8-per-row-mm-int8-latin-cyrillic"):
            pruned, keep = prune_vocabulary(json.loads(tokenizer.backend_tokenizer.to_str()))
            stage = target / "emb.onnx"
            quantize_embeddings_per_row(work / "model.onnx", stage, rows=keep)
            wtype = QuantType.QUInt8 if "uint8" in name else QuantType.QInt8
            quantize_dynamic(str(stage), str(target / "model.onnx"),
                             op_types_to_quantize=["MatMul"], per_channel=True, weight_type=wtype)
            stage.unlink()
        else:
            options = {**QUANTIZATION[name], "weight_type": QuantType[QUANTIZATION[name]["weight_type"]]}
            quantize_dynamic(str(work / "model.onnx"), str(target / "model.onnx"), **options)
        if name.endswith("-latin-cyrillic"):
            (target / "tokenizer.json").write_text(json.dumps(pruned, ensure_ascii=False), encoding="utf-8")
            pad_id = keep.index(tokenizer.pad_token_id)
        else:
            tokenizer.backend_tokenizer.save(str(target / "tokenizer.json"))
            pad_id = tokenizer.pad_token_id
        (target / "labels.json").write_text(json.dumps({"labels": list(LABELS), "pad_token_id": pad_id,
                                                        "base_model": args.base_model,
                                                        **({"view": VIEW} if VIEW else {})}, indent=2) + "\n",
                                            encoding="utf-8")
        provenance.stamp(target, provenance.derive("export" if name == "fp32" else "quantize", source=origin,
                                                   unverified=unverified, settings={"variant": name}))
        digest = model_digest(target)
        runtime = OnnxNerModel(target, digest, labels={c: c for c in TARGETS}, scope="all", threads=1)
        started = time.perf_counter()
        runtime.predict(timed)
        seconds = time.perf_counter() - started
        shipped = OnnxNerModel(target, digest, labels={c: c for c in TARGETS}, scope="all", threads=4).predict(texts)
        same = sum([(s, e, c) for s, e, c, _ in a] == [(s, e, c) for s, e, c, _ in b]
                   for a, b in zip(reference, shipped))
        full = score(dev_rows, shipped)
        sweep = {f"{t:.2f}": score(dev_rows, shipped, threshold=t) for t in THRESHOLD_SWEEP}
        variants[name] = {
            "quantization": QUANTIZATION.get(name),
            "model_sha256": digest, "directory_bytes": sum(f.stat().st_size for f in target.iterdir()),
            "files": {f.name: {"bytes": f.stat().st_size, "sha256": hashlib.sha256(f.read_bytes()).hexdigest()}
                      for f in sorted(target.iterdir())},
            "parity_rows": len(dev_rows), "parity_identical_rows_vs_pytorch_fp32": same,
            "parity_share": round(same / len(dev_rows), 4),
            "cpu_one_thread_characters_per_second": round(characters / seconds),
            "development_metrics": full, "objective": round(objective(full), 4),
            "threshold_sweep": sweep,
        }
        print(name, json.dumps({k: v for k, v in variants[name].items()
                                if k not in ("files", "development_metrics", "threshold_sweep")}),
              flush=True)
    _write(args.out / "export.json", {"checkpoint": str(args.checkpoint.name), "base_model": args.base_model,
                                      "fp32_onnx_bytes": (work / "model.onnx").stat().st_size,
                                      "onnxruntime": onnxruntime.__version__, "numpy": numpy.__version__,
                                      "variants": variants})


def fuse_graph(source: Path, target: Path) -> Path:
    """ONNX Runtime transformer fusions (attention, layer norm, GELU) of an exported artifact:
    the weights are unchanged, only operators are merged (`opt_level=0` bakes in no host-specific
    optimization). The fused file is a different artifact; `parity` decides whether its mentions
    are identical on every development line (QR-07 criterion 5)."""
    from onnxruntime.transformers.optimizer import optimize_model

    target.mkdir(parents=True, exist_ok=True)
    model = optimize_model(str(source / "model.onnx"), model_type="bert", num_heads=12, hidden_size=384,
                           opt_level=0)
    print(target.name, "fused operators", json.dumps(model.get_fused_operator_statistics()), flush=True)
    model.save_model_to_file(str(target / "model.onnx"))
    for name in ("tokenizer.json", "labels.json"):
        shutil.copyfile(source / name, target / name)
    try:
        origin = provenance.require_parent_integrity(source, allow_research=True)
    except provenance.ProvenanceError as exc:
        raise SystemExit(f"graph fusion blocked by provenance gate: {exc}") from None
    if target.resolve().is_relative_to((provenance.ROOT / "src" / "privacyguard" / "models").resolve()):
        provenance.require_deployable(origin)
    provenance.stamp(target, provenance.derive("fuse", source=origin, unverified=[], settings={"opt_level": 0}))
    return target


def parity(args) -> None:
    """Inference-route parity of exported ONNX artifacts (QR-07 criterion 5, no retraining).

    Reference: one `predict` call over every development line, as measured by `export`
    (4 threads) and by the load measurement (2 threads). Compared routes: other thread counts
    and the background `prefetch`/`artifacts` route the detector uses, fed in document parts of
    256 texts like `ingestion.analyze_document`. Every mention (all labels, offsets and
    confidence) must be identical on every line; only counts are written."""
    import onnx_ner
    from onnx_ner import LABELS as ALL, OnnxNerModel
    from privacyguard.detection_ner import model_digest

    _verify_corpus(args.data, need_train=False)
    directories = list(args.checkpoint_dirs)
    for directory in directories:
        try:
            provenance.require_parent_integrity(directory, allow_research=True)
        except provenance.ProvenanceError as exc:
            raise SystemExit(f"parity blocked by checkpoint provenance gate: {exc}") from None

    dev_rows = view_rows(read(args.data / "development.jsonl"))
    texts = [row["text"] for row in dev_rows]
    labels = {label[2:]: label[2:] for label in ALL if label != "O"}
    unfused = {}
    report = {"rows": len(texts), "prefetch_texts": onnx_ner.PREFETCH_TEXTS, "default_threads": onnx_ner.THREADS,
              "artifacts": {}}

    def route(model):
        found = []
        for begin in range(0, len(texts), 256):
            part = texts[begin:begin + 256]
            model.prefetch(part)
            for text in part:
                artifacts = model.artifacts(text)
                found.append([(e.label_, e.start_char, e.end_char, score)
                              for e, score in zip(artifacts.entities, artifacts.scores)])
            model.release()
        return found

    def as_artifacts(model, predictions):
        found = []
        for mentions in predictions:
            made = model._make(mentions)
            found.append([(e.label_, e.start_char, e.end_char, score) for e, score in zip(made.entities, made.scores)])
        return found

    if args.fuse:
        directories += [fuse_graph(directory, args.out / "fused" / f"{directory.name}-fused") for directory in directories]
    for directory in directories:
        digest = model_digest(directory)
        entry = {"model_sha256": digest}
        reference = {}
        for threads in (4, 2):
            model = OnnxNerModel(directory, digest, labels=labels, scope="all", threads=threads)
            started = time.perf_counter()
            reference[threads] = as_artifacts(model, model.predict(texts))
            entry[f"predict_threads_{threads}_seconds"] = round(time.perf_counter() - started, 1)
        base = reference[4]
        entry["mentions"] = sum(len(item) for item in base)
        entry["identical_rows"] = {"predict_threads_2": sum(a == b for a, b in zip(base, reference[2]))}
        for threads in (1, 4, 8):
            model = OnnxNerModel(directory, digest, labels=labels, scope="all", threads=threads)
            started = time.perf_counter()
            found = route(model)
            entry[f"prefetch_threads_{threads}_seconds"] = round(time.perf_counter() - started, 1)
            entry["identical_rows"][f"prefetch_threads_{threads}"] = sum(a == b for a, b in zip(base, found))
        model = OnnxNerModel(directory, digest, labels=labels, scope="all", threads=1, workers=4)
        started = time.perf_counter()
        found = route(model)
        entry["prefetch_workers_4_threads_1_seconds"] = round(time.perf_counter() - started, 1)
        entry["identical_rows"]["prefetch_workers_4_threads_1"] = sum(a == b for a, b in zip(base, found))
        if directory.name.endswith("-fused"):  # the same rows of the unfused artifact are the reference
            source = report["artifacts"][directory.name[:-len("-fused")]]
            entry["identical_rows_vs_unfused"] = sum(a == b for a, b in zip(base, unfused[directory.name[:-6]]))
            entry["identical_spans_vs_unfused"] = sum([m[:3] for m in a] == [m[:3] for m in b] for a, b
                                                      in zip(base, unfused[directory.name[:-6]]))
            entry["unfused_model_sha256"] = source["model_sha256"]
        else:
            unfused[directory.name] = base
        entry["all_identical"] = all(count == len(texts) for count in entry["identical_rows"].values())
        report["artifacts"][directory.name] = entry
        print(directory.name, json.dumps(entry), flush=True)
    _write(args.out / "parity.json", report)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("command", choices=("screen", "tune", "train", "export", "parity"))
    parser.add_argument("--data", type=Path, required=True)
    parser.add_argument("--include-partial", action="store_true",
                        help="screen/tune/train: learn from positive auxiliary spans with all other tokens masked")
    parser.add_argument("--partial-weight", type=float, default=1.0,
                        help="loss weight multiplier for partial-coverage auxiliary rows (default 1.0)")
    parser.add_argument("--complete-ru-repeat", type=int, default=1,
                        help="repeat complete-label Russian training rows to balance partial-label batches")
    parser.add_argument("--complete-kk-legal-repeat", type=int, default=1,
                        help="repeat complete-label Kazakh legal training rows (kk-legal-*)")
    parser.add_argument("--view", choices=("unglue-v1",), default=None,
                        help="input view the model reads (detection_ner.glue_view); written to labels.json")
    parser.add_argument("--uppercase-prob", type=float, default=0.0,
                        help="deterministic training-only ALL-CAPS case-augmentation probability on real rows")
    parser.add_argument("--max-partial-per-dataset", type=int, default=None,
                        help="optional deterministic hash cap per partial auxiliary dataset")
    parser.add_argument("--max-per-dataset", type=int, default=None,
                        help="optional deterministic hash cap per complete training dataset")
    parser.add_argument("--train-languages", nargs="+", default=None,
                        help="optional subset of training languages (e.g. kk or ru en)")
    parser.add_argument("--train-datasets", nargs="+", default=None,
                        help="optional subset of training datasets of the prepared corpus")
    parser.add_argument("--dataset-caps", default=None,
                        help="optional JSON object of per-dataset deterministic hash caps (overrides --max-per-dataset)")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--models", nargs="*", default=[])
    parser.add_argument("--model", default=None)
    parser.add_argument("--revision", help="immutable upstream model revision")
    parser.add_argument("--journal", action="store_true", help="resume a single-worker Optuna trial budget")
    parser.add_argument("--trial-chunk", type=int, help="maximum new trials per journal invocation")
    parser.add_argument("--objective-dataset", help="development dataset optimized by tune")
    parser.add_argument("--objective-category", choices=TARGETS)
    parser.add_argument("--objective-languages", nargs="+")
    parser.add_argument("--precision-floor", type=float, help="development precision penalty floor")
    parser.add_argument("--privacy-weight", type=float, help="weight of fully covered gold spans in selection")
    parser.add_argument("--objective-threshold", type=float,
                        help="confidence threshold used when scoring development epochs for selection (default 0.0)")
    parser.add_argument("--epochs", type=int, default=3)
    parser.add_argument("--max-epochs", type=int, default=5)
    parser.add_argument("--trials", type=int, default=12)
    parser.add_argument("--no-label-smoothing", action="store_true",
                        help="tune: fix label_smoothing=0.0 to preserve probability calibration")
    parser.add_argument("--timeout", type=int, default=None, help="Optuna budget in seconds")
    parser.add_argument("--params", default="{}")
    parser.add_argument("--seeds", type=int, nargs="*", default=[0, 1, 2])
    parser.add_argument("--checkpoint", type=Path, default=None)
    parser.add_argument("--init-checkpoint", type=Path, default=None,
                        help="train: continue fine-tuning from a registered PyTorch checkpoint (QR-14)")
    parser.add_argument("--checkpoint-dirs", type=Path, nargs="*", default=[], help="parity: ONNX artifact directories")
    parser.add_argument("--fuse", action="store_true", help="parity: also ONNX Runtime fusions of each artifact")
    parser.add_argument("--base-model", default=None)
    parser.add_argument("--parity", type=int, default=2000, help="development rows timed for CPU speed")
    parser.add_argument("--quantization", nargs="*", default=["int8"],
                        choices=sorted(QUANTIZATION) + [
                            "fp32", "int8-embeddings-per-row", "int8-embeddings-per-row-latin-cyrillic",
                            "int8-per-row-mm-uint8-latin-cyrillic", "int8-per-row-mm-int8-latin-cyrillic",
                        ],
                        help="exported variants; each is a separate candidate (QR-07 criterion 5)")
    args = parser.parse_args()
    for option in ("precision_floor", "privacy_weight", "objective_threshold"):
        value = getattr(args, option)
        if value is not None and not 0 <= value <= 1:
            parser.error(f"--{option.replace('_', '-')} must be between 0 and 1")
    if args.objective_languages and len(set(args.objective_languages)) != len(args.objective_languages):
        parser.error("--objective-languages must be unique")
    if args.trial_chunk is not None and (not args.journal or args.trial_chunk < 1):
        parser.error("--trial-chunk requires --journal and a positive limit")
    global VIEW
    VIEW = args.view
    args.out.mkdir(parents=True, exist_ok=True)
    {"screen": screen, "tune": tune, "train": train, "export": export, "parity": parity}[args.command](args)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
