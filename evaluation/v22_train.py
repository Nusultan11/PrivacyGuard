"""V22 controlled ablation and multilingual ORGANIZATION NER training runner (QR-07, QR-13, QR-14).

Built from the V20/V21 root-cause diagnosis:
  - Shipped V20 (`xlmr-base-l12-org-v20-20261225`, `@0.75`) used `ru-ai-complete-v3=45k x 1`,
    `factrueval-2016 x 5`, `partial_weight=0.35`, `uppercase_prob=0.06`, `o_weight=1.10`,
    `org_weight=1.10`, `hard_negative_weight=1.6`, and balanced English domains (`wnut17 x 3`,
    `uner-en-ewt x 2`, `cuad x 2`, `enron x 2`, `mapa x 2`, `fewnerd=45k`, `masc=18k`).
  - Rejected V21 Arm B (`xlmr-base-l12-org-v21-20261227`, `@0.60`) did NOT reduce Russian
    supervision relative to V20; it tripled `ru-ai-complete-v3` to `60k x 3 = 180k` (49% of the
    entire training set), doubled `partial_weight` (`0.35 -> 0.70`), disabled `uppercase_prob`
    (`0.06 -> 0.0`), cut `factrueval-2016` (`5x -> 3x`), and cut informal/web/business/legal
    English (`wnut17 3x->1x`, `ewt 2x->1x`, `cuad 2x->1x`, `enron 2x->1x`, `mapa 2x->1x`).

This runner supports:
  1. Controlled development ablations (`abl-*`) with a deterministic 5,000-row hash-held-out
     internal validation slice of `ru-ai-complete-v3` (training-only, never touching protected
     confirmation/reference cohorts) to isolate Russian corpus size/repetition, uppercase
     augmentation, partial weight, and English domain balance.
  2. Full production V22 training (`v22-xlmr-l12-org`, `v22-xlmr-l8-org`, `v22-xlmr-l10-org`)
     using 100% of eligible `ru-ai-complete-v3` (~97.7k unique rows, no artificial repetition),
     anchored by human Russian gold (`factrueval-2016`), moderate partial supervision, preserved
     uppercase augmentation (`0.06`), and strengthened informal/general/business/legal English.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "evaluation"))

import provenance  # noqa: E402
import train_transformer as trainer  # noqa: E402

# V20 baseline mix (for controlled ablation reproduction)
_V20_COMPLETE: dict[str, tuple[int | None, int]] = {
    "factrueval-2016": (None, 5),
    "ru-ai-complete-v3": (45000, 1),
    "fewnerd-train": (45000, 1),
    "uner-en-ewt-train": (None, 2),
    "wnut17-train": (None, 3),
    "btc-twitter": (None, 1),
    "masc-3.0.0-train": (18000, 1),
    "tab-echr-train": (None, 1),
    "mapa-en-train": (None, 2),
    "cuad-contracts-ai-v1": (None, 2),
    "enron-business-ai-v1": (None, 2),
    "kaznerd-train": (10000, 1),
    "kk-v15-train-ai-20261222": (None, 1),
    "kk-v16-biz-train-ai-20261222": (None, 1),
}

_V20_PARTIAL: dict[str, tuple[int | None, int]] = {
    "wikiner-ru-wp3": (20000, 1),
    "wikiann-ru-train": (10000, 1),
    "ruslawod-09-business": (6000, 1),
    "opennyai-legal-train": (4000, 1),
}

# Controlled ablation B: isolate V21's Russian & augmentation changes on top of V20 EN/KK
_ABL_V21_RU_COMPLETE: dict[str, tuple[int | None, int]] = {
    **_V20_COMPLETE,
    "factrueval-2016": (None, 3),
    "ru-ai-complete-v3": (60000, 3),
}

# Controlled ablation C: isolate full eligible ru-ai-complete-v3 (no repetition) on top of V20 EN/KK
_ABL_FULL_RU_COMPLETE: dict[str, tuple[int | None, int]] = {
    **_V20_COMPLETE,
    "factrueval-2016": (None, 6),
    "ru-ai-complete-v3": (None, 1),
}

# V22 balanced multilingual mix: full eligible Russian (no repetition) + stronger human RU anchor +
# expanded informal/general/legal/business English + preserved uppercase augmentation
_V22_COMPLETE: dict[str, tuple[int | None, int]] = {
    # Russian complete: 100% of eligible ru-ai-complete-v3 (~97.7k unique rows) + human FactRuEval anchor
    "factrueval-2016": (None, 8),
    "ru-ai-complete-v3": (None, 1),
    # English complete: stronger informal social, general web, legal, business, and encyclopedia coverage
    "fewnerd-train": (65000, 1),
    "uner-en-ewt-train": (None, 3),
    "wnut17-train": (None, 4),
    "btc-twitter": (None, 2),
    "masc-3.0.0-train": (25000, 1),
    "tab-echr-train": (None, 1),
    "mapa-en-train": (None, 4),
    "cuad-contracts-ai-v1": (None, 3),
    "enron-business-ai-v1": (None, 3),
    # Modest Kazakh cross-lingual transfer for mixed KK+RU/Latin disclosures
    "kaznerd-train": (10000, 1),
    "kk-v15-train-ai-20261222": (None, 1),
    "kk-v16-biz-train-ai-20261222": (None, 1),
}

_V22_PARTIAL: dict[str, tuple[int | None, int]] = {
    "wikiner-ru-wp3": (25000, 1),
    "wikiann-ru-train": (10000, 1),
    "ruslawod-09-business": (8000, 1),
    "opennyai-legal-train": (5000, 1),
}

_BASE_PARAMS = {
    "epochs": 3,
    "batch_size": 16,
    "gradient_accumulation": 2,
    "learning_rate": 2.5e-5,
    "o_weight": 1.10,
    "org_weight": 1.10,
    "hard_negative_weight": 1.6,
    "label_smoothing": 0.0,
    "scheduler": "cosine",
}

RECIPES: dict[str, dict] = {
    "abl-a-v20-repro": {
        "model": "FacebookAI/xlm-roberta-base@12",
        "include_partial": True,
        "partial_weight": 0.35,
        "uppercase_prob": 0.06,
        "objective_category": "ORGANIZATION",
        "objective_languages": ["ru", "en"],
        "objective_threshold": 0.75,
        "precision_floor": 0.78,
        "privacy_weight": 0.25,
        "export_quant": ["int8-embeddings-per-row-latin-cyrillic"],
        "params": {**_BASE_PARAMS, "epochs": 2},
        "complete": _V20_COMPLETE,
        "partial": _V20_PARTIAL,
    },
    "abl-b-v21-ru": {
        "model": "FacebookAI/xlm-roberta-base@12",
        "include_partial": True,
        "partial_weight": 0.70,
        "uppercase_prob": 0.0,
        "objective_category": "ORGANIZATION",
        "objective_languages": ["ru", "en"],
        "objective_threshold": 0.75,
        "precision_floor": 0.78,
        "privacy_weight": 0.25,
        "export_quant": ["int8-embeddings-per-row-latin-cyrillic"],
        "params": {**_BASE_PARAMS, "epochs": 2, "o_weight": 1.15, "org_weight": 1.0, "hard_negative_weight": 1.5},
        "complete": _ABL_V21_RU_COMPLETE,
        "partial": _V20_PARTIAL,
    },
    "abl-c-full-ru": {
        "model": "FacebookAI/xlm-roberta-base@12",
        "include_partial": True,
        "partial_weight": 0.35,
        "uppercase_prob": 0.06,
        "objective_category": "ORGANIZATION",
        "objective_languages": ["ru", "en"],
        "objective_threshold": 0.75,
        "precision_floor": 0.78,
        "privacy_weight": 0.25,
        "export_quant": ["int8-embeddings-per-row-latin-cyrillic"],
        "params": {**_BASE_PARAMS, "epochs": 2},
        "complete": _ABL_FULL_RU_COMPLETE,
        "partial": _V20_PARTIAL,
    },
    "abl-d-v22-balanced": {
        "model": "FacebookAI/xlm-roberta-base@12",
        "include_partial": True,
        "partial_weight": 0.30,
        "uppercase_prob": 0.08,
        "objective_category": "ORGANIZATION",
        "objective_languages": ["ru", "en"],
        "objective_threshold": 0.75,
        "precision_floor": 0.78,
        "privacy_weight": 0.25,
        "export_quant": ["int8-embeddings-per-row-latin-cyrillic"],
        "params": {**_BASE_PARAMS, "epochs": 2, "org_weight": 1.12},
        "complete": _V22_COMPLETE,
        "partial": _V22_PARTIAL,
    },
    "v22-xlmr-l12-org": {
        "model": "FacebookAI/xlm-roberta-base@12",
        "include_partial": True,
        "partial_weight": 0.30,
        "uppercase_prob": 0.08,
        "objective_category": "ORGANIZATION",
        "objective_languages": ["ru", "en"],
        "objective_threshold": 0.75,
        "precision_floor": 0.78,
        "privacy_weight": 0.25,
        "export_quant": ["int8-embeddings-per-row-latin-cyrillic"],
        "params": {**_BASE_PARAMS, "epochs": 3, "org_weight": 1.12},
        "complete": _V22_COMPLETE,
        "partial": _V22_PARTIAL,
    },
    "v22-xlmr-l8-org": {
        "model": "FacebookAI/xlm-roberta-base@8",
        "include_partial": True,
        "partial_weight": 0.30,
        "uppercase_prob": 0.08,
        "objective_category": "ORGANIZATION",
        "objective_languages": ["ru", "en"],
        "objective_threshold": 0.75,
        "precision_floor": 0.78,
        "privacy_weight": 0.25,
        "export_quant": ["int8-embeddings-per-row-latin-cyrillic"],
        "params": {**_BASE_PARAMS, "epochs": 3, "learning_rate": 3.0e-5, "org_weight": 1.12},
        "complete": _V22_COMPLETE,
        "partial": _V22_PARTIAL,
    },
    "v22-xlmr-l10-org": {
        "model": "FacebookAI/xlm-roberta-base@10",
        "include_partial": True,
        "partial_weight": 0.30,
        "uppercase_prob": 0.08,
        "objective_category": "ORGANIZATION",
        "objective_languages": ["ru", "en"],
        "objective_threshold": 0.75,
        "precision_floor": 0.78,
        "privacy_weight": 0.25,
        "export_quant": ["int8-embeddings-per-row-latin-cyrillic"],
        "params": {**_BASE_PARAMS, "epochs": 3, "learning_rate": 2.8e-5, "org_weight": 1.12},
        "complete": _V22_COMPLETE,
        "partial": _V22_PARTIAL,
    },
}


def _row_key(row: dict) -> bytes:
    return hashlib.sha256(row["text"].encode("utf-8")).digest()


def _split_internal_ru_val(complete_all: list[dict], holdout_n: int) -> tuple[list[dict], list[dict]]:
    """Deterministic hash-sorted tail of ru-ai-complete-v3 for ablation-only RU diagnostics."""
    if holdout_n <= 0:
        return complete_all, []
    ru_rows = sorted((r for r in complete_all if r["dataset"] == "ru-ai-complete-v3"), key=_row_key)
    val_keys = {_row_key(r) for r in ru_rows[-holdout_n:]}
    train_out: list[dict] = []
    val_out: list[dict] = []
    for r in complete_all:
        if r["dataset"] == "ru-ai-complete-v3" and _row_key(r) in val_keys:
            row_copy = dict(r)
            row_copy["dataset"] = "ru-v3-internal-val"
            val_out.append(row_copy)
        else:
            train_out.append(r)
    return train_out, val_out


def _sample_pool(rows: list[dict], spec: dict[str, tuple[int | None, int]]) -> list[dict]:
    by_ds: dict[str, list[dict]] = defaultdict(list)
    for r in rows:
        ds = r["dataset"]
        if ds in spec:
            by_ds[ds].append(r)
    selected: list[dict] = []
    for ds, (cap, rep) in spec.items():
        pool = sorted(by_ds.get(ds, []), key=_row_key)
        if not pool:
            continue
        chosen = pool if (cap is None or len(pool) <= cap) else pool[:cap]
        for _ in range(rep):
            selected.extend(chosen)
    return selected


def _sample_dev(dev_all: list[dict], langs: list[str], cap_per_ds: int = 1000) -> list[dict]:
    by_ds: dict[str, list[dict]] = defaultdict(list)
    for r in dev_all:
        if r.get("language") in langs and r.get("annotation", {}).get("coverage") == "complete" and not r.get("unknown"):
            by_ds[r["dataset"]].append(r)
    out = []
    for ds, pool in sorted(by_ds.items()):
        pool.sort(key=_row_key)
        out.extend(pool[:cap_per_ds])
    return out


def _score_allcaps_ru(model_dir: Path, ru_val_rows: list[dict], thresholds: tuple[float, ...] = (0.65, 0.70, 0.75, 0.80)) -> dict:
    """Measure ALL-CAPS Russian ORG recall on the internal ablation validation slice."""
    import torch
    from transformers import AutoModelForTokenClassification, AutoTokenizer

    if not ru_val_rows:
        return {}
    device, kind, xm = trainer._select_device()
    tok = AutoTokenizer.from_pretrained(str(model_dir))
    mdl = AutoModelForTokenClassification.from_pretrained(str(model_dir)).to(device)
    viewed = trainer.view_rows(ru_val_rows)
    feats = trainer.encode(tok, viewed)
    preds = trainer.predict(mdl, tok, viewed, feats, device, kind=kind, xm=xm)
    out = {}
    for thr in thresholds:
        gold_total = 0
        found_ov = 0
        found_full = 0
        for row, spans in zip(viewed, preds):
            text = row["text"]
            p_org = [(s, e) for s, e, c, sc in spans if c == "ORGANIZATION" and sc >= thr]
            for gs, ge, gc in row["spans"]:
                if gc != "ORGANIZATION":
                    continue
                frag = text[gs:ge]
                if not (frag.isupper() and any(ch.isalpha() for ch in frag)):
                    continue
                gold_total += 1
                if any(ps < ge and gs < pe for ps, pe in p_org):
                    found_ov += 1
                if any(ps <= gs and ge <= pe for ps, pe in p_org):
                    found_full += 1
        out[f"t{thr:.2f}"] = {
            "gold_allcaps_org": gold_total,
            "overlap_recall": round(found_ov / max(1, gold_total), 4),
            "full_recall": round(found_full / max(1, gold_total), 4),
        }
    return out


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--corpus", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--recipe", choices=tuple(RECIPES.keys()), required=True)
    parser.add_argument("--ru-internal-val", type=int, default=0,
                        help="Hold out N deterministic rows of ru-ai-complete-v3 for ablation diagnostics (0 for production)")
    parser.add_argument("--epochs", type=int, default=None)
    parser.add_argument("--batch-size", type=int, default=None)
    parser.add_argument("--grad-accum", type=int, default=None)
    parser.add_argument("--lr", type=float, default=None)
    parser.add_argument("--grad-ckpt", action="store_true")
    parser.add_argument("--optimizer", choices=("adamw", "adafactor"), default="adamw")
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--export-onnx", action="store_true")
    parser.add_argument("--shard-onnx", action="store_true")
    args = parser.parse_args()

    if args.output.resolve().is_relative_to(ROOT):
        raise ValueError("training outputs must stay outside the repository")

    cfg = RECIPES[args.recipe]
    include_partial = bool(cfg["include_partial"] and cfg["partial"])
    out_dir = args.output / f"{args.recipe}-s{args.seed}"
    ckpt_dir = out_dir / "checkpoint"
    out_dir.mkdir(parents=True, exist_ok=True)
    trainer.VIEW = "unglue-v1"

    corpus, corpus_digest = trainer._verify_corpus(args.corpus, include_partial=include_partial)
    complete_all = [r for r in trainer.read(args.corpus / "training.jsonl") if r["annotation"]["coverage"] == "complete"]
    complete_pool, ru_val_rows = _split_internal_ru_val(complete_all, args.ru_internal_val)
    train_rows = _sample_pool(complete_pool, cfg["complete"])

    if include_partial:
        aux_all = trainer.read(args.corpus / "auxiliary.jsonl")
        train_rows.extend(_sample_pool(aux_all, cfg["partial"]))

    if cfg["uppercase_prob"] > 0.0:
        complete_only = [r for r in train_rows if r.get("annotation", {}).get("coverage") == "complete"]
        train_rows.extend(trainer._uppercase_views(complete_only, cfg["uppercase_prob"]))

    dev_all = trainer.read(args.corpus / "development.jsonl")
    dev_rows = _sample_dev(dev_all, cfg["objective_languages"], cap_per_ds=1000)
    if ru_val_rows:
        dev_rows.extend(ru_val_rows)

    params = {
        **trainer.DEFAULTS,
        **cfg["params"],
        "partial_weight": cfg["partial_weight"],
        "objective_threshold": cfg["objective_threshold"],
        "objective_languages": cfg["objective_languages"],
        "precision_floor": cfg["precision_floor"],
        "privacy_weight": cfg["privacy_weight"],
    }
    if cfg["objective_category"]:
        params["objective_category"] = cfg["objective_category"]
    if args.epochs is not None:
        params["epochs"] = args.epochs
    if args.batch_size is not None:
        params["batch_size"] = args.batch_size
    if args.grad_accum is not None:
        params["gradient_accumulation"] = args.grad_accum
    if args.lr is not None:
        params["learning_rate"] = args.lr
    if args.grad_ckpt:
        params["gradient_checkpointing"] = True
    if args.optimizer != "adamw":
        params["optimizer"] = args.optimizer

    pos_org_rows = sum(1 for r in train_rows if any(c == "ORGANIZATION" for _, _, c in r["spans"]))
    settings = {
        "recipe": args.recipe,
        "model": cfg["model"],
        "init": None,
        "view": "unglue-v1",
        "seed": args.seed,
        "corpus_sha256": corpus_digest,
        "ru_internal_val_rows": len(ru_val_rows),
        "include_partial": include_partial,
        "uppercase_prob": cfg["uppercase_prob"],
        "params": params,
        "training_rows_total": len(train_rows),
        "training_rows_org_positive": pos_org_rows,
        "training_rows_org_positive_share": round(pos_org_rows / max(1, len(train_rows)), 4),
        "training_rows_by_language": dict(Counter(r["language"] for r in train_rows)),
        "training_rows_by_dataset": dict(Counter(r["dataset"] for r in train_rows)),
        "development_rows_by_dataset": dict(Counter(r["dataset"] for r in dev_rows)),
        "training_order_sha256": hashlib.sha256(b"".join(map(_row_key, train_rows))).hexdigest(),
    }
    print(json.dumps(settings, indent=2), flush=True)

    stats = trainer.fit(
        cfg["model"],
        trainer.view_rows(train_rows),
        trainer.view_rows(dev_rows),
        params,
        args.seed,
        out=ckpt_dir,
    )
    record = provenance.derive(
        "train",
        source=None,
        corpus=corpus,
        include_partial=include_partial,
        base_model=cfg["model"].split("@")[0],
        settings=settings,
        unverified=[],
    )
    provenance.stamp(ckpt_dir, record)
    receipt = {
        **settings,
        "weights_sha256": provenance.weights_digest(ckpt_dir),
        "result": stats,
    }
    if ru_val_rows:
        receipt["ru_allcaps_diag"] = _score_allcaps_ru(ckpt_dir, ru_val_rows)

    if args.export_onnx:
        export_dir = out_dir / "export"
        export_dir.mkdir(parents=True, exist_ok=True)
        env = {**os.environ, "PYTHONPATH": f"{ROOT / 'src'}{os.pathsep}{ROOT / 'evaluation'}"}
        cmd = [
            sys.executable, str(ROOT / "evaluation" / "train_transformer.py"), "export",
            "--data", str(args.corpus),
            "--out", str(export_dir),
            "--checkpoint", str(ckpt_dir),
            "--base-model", cfg["model"].split("@")[0],
            "--view", "unglue-v1",
            "--quantization", *cfg["export_quant"],
        ]
        subprocess.run(cmd, env=env, check=True)
        export_receipt = json.loads((export_dir / "export.json").read_text(encoding="utf-8"))
        receipt["export"] = export_receipt
        if args.shard_onnx:
            src_onnx = export_dir / "int8-embeddings-per-row-latin-cyrillic"
            sharded_dir = out_dir / "sharded-onnx"
            subprocess.run(
                [sys.executable, str(ROOT / "evaluation" / "v21_shard_onnx.py"),
                 "--source", str(src_onnx), "--target", str(sharded_dir)],
                env=env, check=True,
            )
            from privacyguard.detection_ner import model_digest
            receipt["sharded_onnx_sha256"] = model_digest(sharded_dir)

    (out_dir / "receipt.json").write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"done": args.recipe, "receipt": str(out_dir / "receipt.json")}, indent=2), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
