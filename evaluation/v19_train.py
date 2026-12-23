"""V19 precision-calibrated multilingual NER training and ONNX export runner (QR-07, QR-13, QR-14).

Addresses V18's diagnosed ORGANIZATION precision and generalization weaknesses:
  1. Eliminates V18's 60% positive-row oversampling inflation by preserving natural negative
     ratios on capped datasets (keeping rich corporate, legal, web, and social negative context).
  2. Eliminates partial-only positive gradient bias (`-100` on O tokens) from precision arms.
  3. Calibrates class weights (`o_weight > org_weight = 1.0`) and strengthens human hard-negative
     mining (`hard_negative_weight = 2.5-3.0`) while strictly preserving `-100` on unknown regions.
  4. Rebalances English & Russian domain mix (upweights WNUT17, UNER EWT, FactRuEval, and
     natural-ratio Russian/English business negatives; trims ECHR 2x dominance).

Arms:
  - `v19-org-prec-fresh`: Fresh 12L `e5-small@12` non-Kazakh ORGANIZATION encoder
  - `v19-org-prec-cont` : Precision-calibrated continuation from shipped V18 checkpoint
  - `v19-kk-org-prec`   : 12L `e5-small@12` Kazakh ORGANIZATION encoder with full KazNERD negatives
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

RECIPES: dict[str, dict] = {
    # Arm 1: Fresh 12-layer precision-calibrated non-Kazakh ORGANIZATION encoder
    "v19-org-prec-fresh": {
        "model": "intfloat/multilingual-e5-small@12",
        "include_partial": False,
        "partial_weight": 1.0,
        "uppercase_prob": 0.06,
        "objective_category": "ORGANIZATION",
        "objective_languages": ["ru", "en"],
        "objective_threshold": 0.75,
        "precision_floor": 0.80,
        "privacy_weight": 0.25,
        "params": {
            "epochs": 2,
            "batch_size": 8,
            "gradient_accumulation": 4,
            "learning_rate": 3.0e-5,
            "o_weight": 1.35,
            "org_weight": 1.0,
            "hard_negative_weight": 2.5,
            "label_smoothing": 0.0,
            "scheduler": "cosine",
        },
        # Format: dataset_id -> (cap_or_None, repeat_int, pos_ratio_or_None)
        # pos_ratio=None preserves the dataset's natural positive/negative ratio.
        "complete": {
            # Russian complete (human + natural-ratio E1-AI with ~28k negative segments)
            "factrueval-2016": (None, 5, None),
            "ru-ai-complete-v3": (36000, 1, None),
            # English complete (rebalanced: informal/web/business/legal with natural negatives)
            "tab-echr-train": (None, 1, None),
            "mapa-en-train": (None, 2, None),
            "cuad-contracts-ai-v1": (None, 2, None),
            "enron-business-ai-v1": (None, 2, None),
            "uner-en-ewt-train": (None, 2, None),
            "wnut17-train": (None, 3, None),
            "btc-twitter": (None, 1, None),
            "masc-3.0.0-train": (10000, 1, None),
            "fewnerd-train": (20000, 1, None),
            # Modest Kazakh cross-lingual transfer (natural ratios)
            "kaznerd-train": (8000, 1, None),
            "kk-v15-train-ai-20261222": (None, 1, None),
            "kk-v16-biz-train-ai-20261222": (None, 1, None),
        },
        "partial": {},
    },
    # Arm 2: Precision-calibrated continuation from shipped V18 checkpoint
    "v19-org-prec-cont": {
        "model": "intfloat/multilingual-e5-small@12",
        "include_partial": False,
        "partial_weight": 1.0,
        "uppercase_prob": 0.05,
        "objective_category": "ORGANIZATION",
        "objective_languages": ["ru", "en"],
        "objective_threshold": 0.75,
        "precision_floor": 0.82,
        "privacy_weight": 0.25,
        "params": {
            "epochs": 2,
            "batch_size": 8,
            "gradient_accumulation": 4,
            "learning_rate": 1.5e-5,
            "o_weight": 1.45,
            "org_weight": 1.0,
            "hard_negative_weight": 3.0,
            "label_smoothing": 0.0,
            "scheduler": "cosine",
        },
        "complete": {
            "factrueval-2016": (None, 5, None),
            "ru-ai-complete-v3": (36000, 1, None),
            "tab-echr-train": (None, 1, None),
            "mapa-en-train": (None, 2, None),
            "cuad-contracts-ai-v1": (None, 2, None),
            "enron-business-ai-v1": (None, 2, None),
            "uner-en-ewt-train": (None, 2, None),
            "wnut17-train": (None, 3, None),
            "btc-twitter": (None, 1, None),
            "masc-3.0.0-train": (10000, 1, None),
            "fewnerd-train": (20000, 1, None),
            "kaznerd-train": (8000, 1, None),
            "kk-v15-train-ai-20261222": (None, 1, None),
            "kk-v16-biz-train-ai-20261222": (None, 1, None),
        },
        "partial": {},
    },
    # Arm 3: Precision-calibrated 12-layer Kazakh ORGANIZATION encoder (full KazNERD negatives + biz)
    "v19-kk-org-prec": {
        "model": "intfloat/multilingual-e5-small@12",
        "include_partial": False,
        "partial_weight": 1.0,
        "uppercase_prob": 0.05,
        "objective_category": "ORGANIZATION",
        "objective_languages": ["kk"],
        "objective_threshold": 0.80,
        "precision_floor": 0.82,
        "privacy_weight": 0.25,
        "params": {
            "epochs": 2,
            "batch_size": 8,
            "gradient_accumulation": 4,
            "learning_rate": 2.5e-5,
            "o_weight": 1.35,
            "org_weight": 1.0,
            "hard_negative_weight": 2.5,
            "label_smoothing": 0.0,
            "scheduler": "cosine",
        },
        "complete": {
            # Full KazNERD (72k rows, natural 5.9% positive -> massive human negative pool)
            "kaznerd-train": (None, 1, None),
            "kk-legal-complete-ai-v3": (None, 1, None),
            "kk-v14-train-ai-20261221": (None, 1, None),
            "kk-v14-remainder-ai-20261222": (None, 1, None),
            "kk-v15-train-ai-20261222": (None, 2, None),
            "kk-v16-biz-train-ai-20261222": (None, 2, None),
            # Clean natural-ratio RU & EN transfer
            "factrueval-2016": (None, 2, None),
            "ru-ai-complete-v3": (6000, 1, None),
            "cuad-contracts-ai-v1": (None, 1, None),
            "uner-en-ewt-train": (4000, 1, None),
        },
        "partial": {},
    },
}


def _row_key(row: dict) -> bytes:
    return hashlib.sha256(row["text"].encode("utf-8")).digest()


def _sample_pool(
    rows: list[dict],
    spec: dict[str, tuple[int | None, int, float | None]],
    *,
    target_cat: str | None = None,
) -> list[dict]:
    by_ds: dict[str, list[dict]] = defaultdict(list)
    for r in rows:
        ds = r["dataset"]
        if ds in spec:
            by_ds[ds].append(r)

    selected: list[dict] = []
    for ds, (cap, rep, pos_ratio) in spec.items():
        pool = sorted(by_ds.get(ds, []), key=_row_key)
        if not pool:
            continue
        if cap is None or len(pool) <= cap:
            chosen = pool
        elif pos_ratio is None:
            # Deterministic hash-sorted prefix preserves the dataset's natural positive/negative ratio.
            chosen = pool[:cap]
        else:
            if target_cat:
                pos = [r for r in pool if any(c == target_cat for _, _, c in r["spans"])]
                neg = [r for r in pool if not any(c == target_cat for _, _, c in r["spans"])]
            else:
                pos = [r for r in pool if any(c in ("PERSON", "ORGANIZATION") for _, _, c in r["spans"])]
                neg = [r for r in pool if not any(c in ("PERSON", "ORGANIZATION") for _, _, c in r["spans"])]
            pos_take = min(len(pos), int(cap * pos_ratio))
            neg_take = min(len(neg), cap - pos_take)
            chosen = pos[:pos_take] + neg[:neg_take]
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
    parser.add_argument("--init", type=Path, default=None)
    parser.add_argument("--epochs", type=int, default=None)
    parser.add_argument("--lr", type=float, default=None)
    parser.add_argument("--o-weight", type=float, default=None)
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
    train_rows = _sample_pool(complete_all, cfg["complete"], target_cat=cfg["objective_category"])

    if cfg["uppercase_prob"] > 0.0:
        train_rows.extend(trainer._uppercase_views(train_rows, cfg["uppercase_prob"]))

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
    if args.lr is not None:
        params["learning_rate"] = args.lr
    if args.o_weight is not None:
        params["o_weight"] = args.o_weight

    pos_org_rows = sum(1 for r in train_rows if any(c == "ORGANIZATION" for _, _, c in r["spans"]))
    settings = {
        "recipe": args.recipe,
        "model": cfg["model"],
        "init": str(args.init) if args.init else None,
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

    source_prov = None
    if args.init is not None:
        source_prov = provenance.require_parent_integrity(args.init, allow_research=False)

    stats = trainer.fit(
        cfg["model"],
        trainer.view_rows(train_rows),
        trainer.view_rows(dev_rows),
        params,
        args.seed,
        out=ckpt_dir,
        init_checkpoint=args.init,
    )
    record = provenance.derive(
        "continue" if args.init is not None else "train",
        source=source_prov,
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
        subprocess.run([
            sys.executable, str(ROOT / "evaluation" / "train_transformer.py"), "export",
            "--data", str(args.corpus),
            "--out", str(export_dir),
            "--checkpoint", str(ckpt_dir),
            "--view", "unglue-v1",
            "--quantization", "int8-embeddings-per-row-latin-cyrillic",
        ], env=env, check=True)
        exp_json = export_dir / "export.json"
        if exp_json.is_file():
            receipt["export"] = json.loads(exp_json.read_text(encoding="utf-8"))

    (out_dir / "train-receipt.json").write_text(
        json.dumps(receipt, ensure_ascii=False, indent=2) + "\n", encoding="utf-8",
    )
    print("V19 TRAIN DONE:", json.dumps({
        "recipe": args.recipe,
        "weights_sha256": receipt["weights_sha256"],
        "objective": stats.get("objective"),
        "seconds": stats.get("seconds"),
    }, indent=2), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
