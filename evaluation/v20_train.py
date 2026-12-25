"""V20 multilingual ORGANIZATION NER training and ONNX export runner (QR-07, QR-13, QR-14).

Addresses the root causes of V18/V19 residual ORGANIZATION mentions diagnosed in V20:
  1. Backbone capacity & multilingual world knowledge: evaluates `FacebookAI/xlm-roberta-base@12`
     (MIT, 768-dim, registered deployable base_model) alongside controlled `e5-small@12` ablations.
  2. Russian Wikipedia & ORG-vs-LOCATION contrast gap: adds deployable partial `-100` Russian
     Wikipedia supervision (`wikiner-ru-wp3`, `wikiann-ru-train`) alongside expanded natural-ratio
     `ru-ai-complete-v3` (45k) and `factrueval-2016` (5x), while preserving `-100` on unannotated
     tokens (QR-02).
  3. English domain balance & unseen-entity recall: expands human `fewnerd-train` (45k),
     `masc-3.0.0-train` (18k), `wnut17-train` (3x), and `uner-en-ewt-train` (2x) at natural
     negative ratios; removes V18's 2x ECHR dominance and 60% positive-row oversampling distortion.
  4. Kazakh business & mixed-language generalization: incorporates `kk-v16-biz-train-ai-20261222`
     (152 KDB/KMG/Goszakup documents) and clean natural-ratio RU/EN transfer into the Kazakh route
     alongside full `kaznerd-train` negatives.
  5. Balanced loss calibration: avoids V19's extreme `o_weight=1.45 / hard_negative_weight=3.0`
     recall collapse by training fresh with moderate `o_weight=1.10-1.15`, `org_weight=1.10`,
     and `hard_negative_weight=1.6-1.8`.

Arms:
  - `v20-xlmr-org-l12`    : Fresh 12L `xlm-roberta-base@12` non-Kazakh ORGANIZATION encoder
  - `v20-e5-org-l12`      : Fresh 12L `e5-small@12` non-Kazakh ORGANIZATION control (same V20 data)
  - `v20-xlmr-kk-org-l12` : Fresh 12L `xlm-roberta-base@12` Kazakh ORGANIZATION encoder
  - `v20-e5-kk-org-l12`   : Fresh 12L `e5-small@12` Kazakh ORGANIZATION control (same V20 KK data)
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

_V20_ORG_COMPLETE: dict[str, tuple[int | None, int]] = {
    # Russian complete (human + expanded natural-ratio E1-AI)
    "factrueval-2016": (None, 5),
    "ru-ai-complete-v3": (45000, 1),
    # English complete (human-heavy, natural negative ratios, balanced domains)
    "fewnerd-train": (45000, 1),
    "uner-en-ewt-train": (None, 2),
    "wnut17-train": (None, 3),
    "btc-twitter": (None, 1),
    "masc-3.0.0-train": (18000, 1),
    "tab-echr-train": (None, 1),
    "mapa-en-train": (None, 2),
    "cap-us-court-ai-v1": (None, 2),
    "cuad-contracts-ai-v1": (None, 2),
    "enron-business-ai-v1": (None, 2),
    # Modest Kazakh cross-lingual transfer (natural ratios)
    "kaznerd-train": (10000, 1),
    "kk-v15-train-ai-20261222": (None, 1),
    "kk-v16-biz-train-ai-20261222": (None, 1),
}

_V20_ORG_PARTIAL: dict[str, tuple[int | None, int]] = {
    # Russian Wikipedia ORG+LOC+PER contrast + Russian legal/business (all unannotated masked -100)
    "wikiner-ru-wp3": (20000, 1),
    "wikiann-ru-train": (10000, 1),
    "ruslawod-09-business": (6000, 1),
    # English legal unambiguous subset
    "opennyai-legal-train": (4000, 1),
}

_V20_KK_COMPLETE: dict[str, tuple[int | None, int]] = {
    # Full human KazNERD (72k natural-ratio rows) + all curated KK multi-domain & business E1-AI
    "kaznerd-train": (None, 1),
    "kk-legal-ai-v1": (None, 1),
    "kk-legal-person-ai-v2": (None, 1),
    "kk-legal-complete-ai-v3": (None, 2),
    "kk-v14-train-ai-20261221": (None, 2),
    "kk-v14-remainder-ai-20261222": (None, 2),
    "kk-v15-train-ai-20261222": (None, 2),
    "kk-v16-biz-train-ai-20261222": (None, 2),
    # Clean natural-ratio RU & EN business/general transfer for bilingual Kazakh documents
    "factrueval-2016": (None, 2),
    "ru-ai-complete-v3": (10000, 1),
    "cuad-contracts-ai-v1": (None, 1),
    "enron-business-ai-v1": (None, 1),
    "uner-en-ewt-train": (5000, 1),
    "fewnerd-train": (5000, 1),
}

_V20B_ORG_COMPLETE: dict[str, tuple[int | None, int]] = {
    # Russian complete (human + expanded natural-ratio E1-AI)
    "factrueval-2016": (None, 5),
    "ru-ai-complete-v3": (40000, 1),
    # English complete (balanced across legal/EU/business/web/social/encyclopedia, natural negatives)
    "fewnerd-train": (30000, 1),
    "uner-en-ewt-train": (None, 2),
    "wnut17-train": (None, 2),
    "btc-twitter": (None, 1),
    "masc-3.0.0-train": (10000, 1),
    "tab-echr-train": (None, 1),
    "mapa-en-train": (None, 4),
    "cap-us-court-ai-v1": (None, 2),
    "cuad-contracts-ai-v1": (None, 3),
    "enron-business-ai-v1": (None, 3),
    # Modest Kazakh cross-lingual transfer (natural ratios)
    "kaznerd-train": (10000, 1),
    "kk-v15-train-ai-20261222": (None, 1),
    "kk-v16-biz-train-ai-20261222": (None, 1),
}

_V20B_ORG_PARTIAL: dict[str, tuple[int | None, int]] = {
    "wikiner-ru-wp3": (15000, 1),
    "wikiann-ru-train": (8000, 1),
    "ruslawod-09-business": (6000, 1),
    "opennyai-legal-train": (4000, 1),
}

RECIPES: dict[str, dict] = {
    "v20b-xlmr-org-l12": {
        "model": "FacebookAI/xlm-roberta-base@12",
        "include_partial": True,
        "partial_weight": 0.30,
        "uppercase_prob": 0.06,
        "objective_category": "ORGANIZATION",
        "objective_languages": ["ru", "en"],
        "objective_threshold": 0.80,
        "precision_floor": 0.80,
        "privacy_weight": 0.25,
        "export_quant": ["int8-embeddings-per-row-latin-cyrillic"],
        "params": {
            "epochs": 2,
            "batch_size": 16,
            "gradient_accumulation": 2,
            "learning_rate": 2.5e-5,
            "o_weight": 1.20,
            "org_weight": 1.15,
            "hard_negative_weight": 2.0,
            "label_smoothing": 0.0,
            "scheduler": "cosine",
        },
        "complete": _V20B_ORG_COMPLETE,
        "partial": _V20B_ORG_PARTIAL,
    },
    "v20-xlmr-org-l12": {
        "model": "FacebookAI/xlm-roberta-base@12",
        "include_partial": True,
        "partial_weight": 0.35,
        "uppercase_prob": 0.06,
        "objective_category": "ORGANIZATION",
        "objective_languages": ["ru", "en"],
        "objective_threshold": 0.80,
        "precision_floor": 0.78,
        "privacy_weight": 0.25,
        "export_quant": ["int8-per-row-mm-uint8-latin-cyrillic", "int8-embeddings-per-row-latin-cyrillic"],
        "params": {
            "epochs": 3,
            "batch_size": 16,
            "gradient_accumulation": 2,
            "learning_rate": 2.5e-5,
            "o_weight": 1.10,
            "org_weight": 1.10,
            "hard_negative_weight": 1.6,
            "label_smoothing": 0.0,
            "scheduler": "cosine",
        },
        "complete": _V20_ORG_COMPLETE,
        "partial": _V20_ORG_PARTIAL,
    },
    "v20-e5-org-l12": {
        "model": "intfloat/multilingual-e5-small@12",
        "include_partial": True,
        "partial_weight": 0.35,
        "uppercase_prob": 0.06,
        "objective_category": "ORGANIZATION",
        "objective_languages": ["ru", "en"],
        "objective_threshold": 0.80,
        "precision_floor": 0.78,
        "privacy_weight": 0.25,
        "export_quant": ["int8-embeddings-per-row-latin-cyrillic"],
        "params": {
            "epochs": 3,
            "batch_size": 16,
            "gradient_accumulation": 2,
            "learning_rate": 3.5e-5,
            "o_weight": 1.10,
            "org_weight": 1.10,
            "hard_negative_weight": 1.6,
            "label_smoothing": 0.0,
            "scheduler": "cosine",
        },
        "complete": _V20_ORG_COMPLETE,
        "partial": _V20_ORG_PARTIAL,
    },
    "v20-xlmr-kk-org-l12": {
        "model": "FacebookAI/xlm-roberta-base@12",
        "include_partial": False,
        "partial_weight": 1.0,
        "uppercase_prob": 0.05,
        "objective_category": "ORGANIZATION",
        "objective_languages": ["kk"],
        "objective_threshold": 0.80,
        "precision_floor": 0.80,
        "privacy_weight": 0.25,
        "export_quant": ["int8-per-row-mm-uint8-latin-cyrillic", "int8-embeddings-per-row-latin-cyrillic"],
        "params": {
            "epochs": 3,
            "batch_size": 16,
            "gradient_accumulation": 2,
            "learning_rate": 2.5e-5,
            "o_weight": 1.15,
            "org_weight": 1.10,
            "hard_negative_weight": 1.8,
            "label_smoothing": 0.0,
            "scheduler": "cosine",
        },
        "complete": _V20_KK_COMPLETE,
        "partial": {},
    },
    "v20-e5-kk-org-l12": {
        "model": "intfloat/multilingual-e5-small@12",
        "include_partial": False,
        "partial_weight": 1.0,
        "uppercase_prob": 0.05,
        "objective_category": "ORGANIZATION",
        "objective_languages": ["kk"],
        "objective_threshold": 0.80,
        "precision_floor": 0.80,
        "privacy_weight": 0.25,
        "export_quant": ["int8-embeddings-per-row-latin-cyrillic"],
        "params": {
            "epochs": 3,
            "batch_size": 16,
            "gradient_accumulation": 2,
            "learning_rate": 3.5e-5,
            "o_weight": 1.15,
            "org_weight": 1.10,
            "hard_negative_weight": 1.8,
            "label_smoothing": 0.0,
            "scheduler": "cosine",
        },
        "complete": _V20_KK_COMPLETE,
        "partial": {},
    },
}


def _row_key(row: dict) -> bytes:
    return hashlib.sha256(row["text"].encode("utf-8")).digest()


def _sample_pool(rows: list[dict], spec: dict[str, tuple[int | None, int]]) -> list[dict]:
    """Deterministic hash-sorted prefix preserves each dataset's natural positive/negative ratio."""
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


def _sample_dev(dev_all: list[dict], langs: list[str], cap_per_ds: int = 500) -> list[dict]:
    by_ds: dict[str, list[dict]] = defaultdict(list)
    for r in dev_all:
        if r.get("language") in langs and r.get("annotation", {}).get("coverage") == "complete" and not r.get("unknown"):
            by_ds[r["dataset"]].append(r)
    out = []
    for ds, pool in sorted(by_ds.items()):
        pool.sort(key=_row_key)
        out.extend(pool[:cap_per_ds])
    return out


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--corpus", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--recipe", choices=tuple(RECIPES.keys()), required=True)
    parser.add_argument("--epochs", type=int, default=None)
    parser.add_argument("--batch-size", type=int, default=None)
    parser.add_argument("--grad-accum", type=int, default=None)
    parser.add_argument("--lr", type=float, default=None)
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--export-onnx", action="store_true")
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
    train_rows = _sample_pool(complete_all, cfg["complete"])

    if include_partial:
        aux_all = trainer.read(args.corpus / "auxiliary.jsonl")
        train_rows.extend(_sample_pool(aux_all, cfg["partial"]))

    if cfg["uppercase_prob"] > 0.0:
        complete_only = [r for r in train_rows if r.get("annotation", {}).get("coverage") == "complete"]
        train_rows.extend(trainer._uppercase_views(complete_only, cfg["uppercase_prob"]))

    dev_all = trainer.read(args.corpus / "development.jsonl")
    dev_rows = _sample_dev(dev_all, cfg["objective_languages"], cap_per_ds=500)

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

    pos_org_rows = sum(1 for r in train_rows if any(c == "ORGANIZATION" for _, _, c in r["spans"]))
    settings = {
        "recipe": args.recipe,
        "model": cfg["model"],
        "init": None,
        "view": "unglue-v1",
        "seed": args.seed,
        "corpus_sha256": corpus_digest,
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
        exp_json = export_dir / "export.json"
        if exp_json.is_file():
            receipt["export"] = json.loads(exp_json.read_text(encoding="utf-8"))

    (out_dir / "train-receipt.json").write_text(
        json.dumps(receipt, ensure_ascii=False, indent=2) + "\n", encoding="utf-8",
    )
    print("V20 TRAIN DONE:", json.dumps({
        "recipe": args.recipe,
        "weights_sha256": receipt["weights_sha256"],
        "objective": stats.get("objective"),
        "seconds": stats.get("seconds"),
    }, indent=2), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
