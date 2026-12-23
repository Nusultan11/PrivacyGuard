"""V18 unified multilingual NER training, ablation, and ONNX export runner (QR-07, QR-13, QR-14).

Consumes the unified V18 multilingual corpus prepared by `evaluation/v18_corpus.py`
(`training.jsonl`, `development.jsonl`, `auxiliary.jsonl`, `provenance.json`) and supports
reproducible controlled experiments comparing:
  - `arm-a-org-l12`     : 12-layer RU/EN/mixed ORGANIZATION encoder with KK cross-lingual transfer
  - `arm-b-person-l12`  : 12-layer KK/RU/EN multilingual PERSON encoder (with partial PERSON + uppercase views)
  - `arm-c-unified-l12` : 12-layer unified multilingual joint PERSON+ORGANIZATION encoder (KK+RU+EN)
  - `arm-d-kk-org-l12`  : 12-layer Kazakh ORGANIZATION encoder with unified multilingual transfer

All recipes preserve partial annotation semantics (`-100` on unannotated tokens and `unknown`
regions), cap dominant corpora deterministically by text SHA-256 to prevent language/domain
imbalance, stamp `provenance.json`, and optionally export `int8-embeddings-per-row-latin-cyrillic`
ONNX artifacts with parity receipts.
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

# Balanced multilingual recipes over the unified V18 corpus.
# Each entry maps dataset_id -> (cap_or_None, repeat_int)
RECIPES: dict[str, dict] = {
    # Arm A: Upgraded 12-layer non-Kazakh (RU + EN + mixed) ORGANIZATION encoder with KK transfer
    "arm-a-org-l12": {
        "model": "intfloat/multilingual-e5-small@12",
        "include_partial": True,
        "partial_weight": 0.35,
        "uppercase_prob": 0.08,
        "objective_category": "ORGANIZATION",
        "objective_languages": ["ru", "en"],
        "objective_threshold": 0.80,
        "precision_floor": 0.78,
        "privacy_weight": 0.25,
        "params": {
            "epochs": 3,
            "batch_size": 8,
            "gradient_accumulation": 4,
            "learning_rate": 3.5e-5,
            "o_weight": 1.15,
            "org_weight": 1.25,
            "hard_negative_weight": 1.8,
            "label_smoothing": 0.0,
            "scheduler": "cosine",
        },
        "complete": {
            # Russian complete (human + calibrated E1-AI 10k)
            "factrueval-2016": (None, 4),
            "ru-ai-complete-v3": (24000, 1),
            # English complete (balanced across legal, business, web, social, encyclopedia)
            "tab-echr-train": (None, 2),
            "mapa-en-train": (None, 3),
            "cap-us-court-ai-v1": (None, 2),
            "cuad-contracts-ai-v1": (None, 3),
            "enron-business-ai-v1": (None, 3),
            "uner-en-ewt-train": (12000, 1),
            "wnut17-train": (None, 2),
            "btc-twitter": (6000, 1),
            "masc-3.0.0-train": (6000, 1),
            "fewnerd-train": (18000, 1),
            # Cross-lingual Kazakh transfer (modest share so RU/EN remain primary)
            "kaznerd-train": (8000, 1),
            "kk-v15-train-ai-20261222": (None, 1),
            "kk-v16-biz-train-ai-20261222": (None, 1),
        },
        "partial": {
            "ruslawod-09-business": (6000, 1),
            "opennyai-legal-train": (4000, 1),
        },
    },
    # Arm B: Upgraded 12-layer trilingual (KK + RU + EN) PERSON encoder
    "arm-b-person-l12": {
        "model": "intfloat/multilingual-e5-small@12",
        "include_partial": True,
        "partial_weight": 0.40,
        "uppercase_prob": 0.15,
        "objective_category": "PERSON",
        "objective_languages": ["kk", "ru", "en"],
        "objective_threshold": 0.70,
        "precision_floor": 0.88,
        "privacy_weight": 0.25,
        "params": {
            "epochs": 3,
            "batch_size": 8,
            "gradient_accumulation": 4,
            "learning_rate": 3.5e-5,
            "o_weight": 1.25,
            "org_weight": 1.0,
            "hard_negative_weight": 2.0,
            "label_smoothing": 0.0,
            "scheduler": "cosine",
        },
        "complete": {
            # Kazakh complete
            "kaznerd-train": (28000, 1),
            "kk-legal-ai-v1": (None, 2),
            "kk-legal-person-ai-v2": (None, 3),
            "kk-legal-complete-ai-v3": (None, 2),
            "kk-v14-train-ai-20261221": (None, 1),
            "kk-v14-remainder-ai-20261222": (None, 1),
            "kk-v15-train-ai-20261222": (None, 2),
            "kk-v16-biz-train-ai-20261222": (None, 2),
            # Russian complete
            "factrueval-2016": (None, 4),
            "ru-ai-complete-v3": (24000, 1),
            # English complete
            "tab-echr-train": (None, 2),
            "mapa-en-train": (None, 2),
            "cap-us-court-ai-v1": (None, 2),
            "cuad-contracts-ai-v1": (None, 2),
            "enron-business-ai-v1": (None, 2),
            "uner-en-ewt-train": (12000, 1),
            "wnut17-train": (None, 3),
            "btc-twitter": (6000, 1),
            "masc-3.0.0-train": (6000, 1),
            "fewnerd-train": (16000, 1),
        },
        "partial": {
            "kk-legal-person-ai-v3": (None, 2),
            "openlit-pushkin-a001": (None, 2),
            "ruslawod-09-business": (4000, 1),
            "opennyai-legal-train": (4000, 1),
        },
    },
    # Arm C: Unified 12-layer Multilingual Joint PERSON + ORGANIZATION encoder (balanced KK + RU + EN)
    "arm-c-unified-l12": {
        "model": "intfloat/multilingual-e5-small@12",
        "include_partial": True,
        "partial_weight": 0.35,
        "uppercase_prob": 0.08,
        "objective_category": None,
        "objective_languages": ["kk", "ru", "en"],
        "objective_threshold": 0.75,
        "precision_floor": 0.80,
        "privacy_weight": 0.25,
        "params": {
            "epochs": 2,
            "batch_size": 8,
            "gradient_accumulation": 4,
            "learning_rate": 3.5e-5,
            "o_weight": 1.15,
            "org_weight": 1.15,
            "hard_negative_weight": 1.9,
            "label_smoothing": 0.0,
            "scheduler": "cosine",
        },
        "complete": {
            # Kazakh (~26k rows)
            "kaznerd-train": (18000, 1),
            "kk-legal-ai-v1": (None, 1),
            "kk-legal-person-ai-v2": (None, 1),
            "kk-legal-complete-ai-v3": (None, 1),
            "kk-v14-train-ai-20261221": (None, 1),
            "kk-v14-remainder-ai-20261222": (None, 1),
            "kk-v15-train-ai-20261222": (None, 1),
            "kk-v16-biz-train-ai-20261222": (None, 1),
            # Russian (~22k rows)
            "factrueval-2016": (None, 3),
            "ru-ai-complete-v3": (18000, 1),
            # English (~26k rows)
            "tab-echr-train": (6000, 1),
            "mapa-en-train": (None, 2),
            "cap-us-court-ai-v1": (None, 1),
            "cuad-contracts-ai-v1": (None, 1),
            "enron-business-ai-v1": (None, 1),
            "uner-en-ewt-train": (5000, 1),
            "wnut17-train": (None, 1),
            "btc-twitter": (3000, 1),
            "masc-3.0.0-train": (2000, 1),
            "fewnerd-train": (5000, 1),
        },
        "partial": {
            "kk-legal-person-ai-v3": (None, 1),
            "openlit-pushkin-a001": (None, 1),
            "ruslawod-09-business": (2000, 1),
            "opennyai-legal-train": (2000, 1),
        },
    },
    # Arm D: Specialized 12-layer Kazakh ORGANIZATION with multilingual transfer + full KazNERD negatives
    "arm-d-kk-org-l12": {
        "model": "intfloat/multilingual-e5-small@12",
        "include_partial": False,
        "partial_weight": 1.0,
        "uppercase_prob": 0.05,
        "objective_category": "ORGANIZATION",
        "objective_languages": ["kk"],
        "objective_threshold": 0.80,
        "precision_floor": 0.80,
        "privacy_weight": 0.25,
        "params": {
            "epochs": 3,
            "batch_size": 8,
            "gradient_accumulation": 4,
            "learning_rate": 3.0e-5,
            "o_weight": 1.10,
            "org_weight": 1.15,
            "hard_negative_weight": 1.8,
            "label_smoothing": 0.0,
            "scheduler": "cosine",
        },
        "complete": {
            # Full KazNERD (all 72k rows including negatives!) + clean KK domain releases
            "kaznerd-train": (None, 1),
            "kk-legal-complete-ai-v3": (None, 1),
            "kk-v14-train-ai-20261221": (None, 1),
            "kk-v14-remainder-ai-20261222": (None, 1),
            "kk-v15-train-ai-20261222": (None, 2),
            "kk-v16-biz-train-ai-20261222": (None, 2),
            # Multilingual transfer from clean RU & EN org corpora
            "factrueval-2016": (None, 2),
            "ru-ai-complete-v3": (8000, 1),
            "tab-echr-train": (None, 1),
            "cuad-contracts-ai-v1": (None, 1),
            "enron-business-ai-v1": (None, 1),
        },
        "partial": {},
    },
}


def _row_key(row: dict) -> bytes:
    return hashlib.sha256(row["text"].encode("utf-8")).digest()


def _sample_pool(rows: list[dict], spec: dict[str, tuple[int | None, int]], *, target_cat: str | None = None) -> list[dict]:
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
        if cap is None or len(pool) <= cap:
            chosen = pool
        else:
            # Stratified cap: keep up to 60% positive-target rows and 40% negative/other rows
            if target_cat:
                pos = [r for r in pool if any(c == target_cat for _, _, c in r["spans"])]
                neg = [r for r in pool if not any(c == target_cat for _, _, c in r["spans"])]
            else:
                pos = [r for r in pool if any(c in ("PERSON", "ORGANIZATION") for _, _, c in r["spans"])]
                neg = [r for r in pool if not any(c in ("PERSON", "ORGANIZATION") for _, _, c in r["spans"])]
            pos_take = min(len(pos), int(cap * 0.6))
            neg_take = min(len(neg), cap - pos_take)
            if pos_take + neg_take < cap:
                rem = cap - (pos_take + neg_take)
                if len(pos) > pos_take:
                    pos_take += min(rem, len(pos) - pos_take)
                else:
                    neg_take += min(rem, len(neg) - neg_take)
            chosen = pos[:pos_take] + neg[:neg_take]
        for _ in range(rep):
            selected.extend(chosen)
    return selected


def _sample_dev(dev_all: list[dict], langs: list[str], cap_per_ds: int = 400) -> list[dict]:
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
    parser.add_argument("--init", type=Path, default=None, help="Optional parent checkpoint for continued fine-tuning")
    parser.add_argument("--epochs", type=int, default=None)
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
    train_rows = _sample_pool(complete_all, cfg["complete"], target_cat=cfg["objective_category"])

    if cfg["uppercase_prob"] > 0.0:
        train_rows.extend(trainer._uppercase_views(train_rows, cfg["uppercase_prob"]))

    if include_partial:
        partial_all = []
        with (args.corpus / "auxiliary.jsonl").open("r", encoding="utf-8") as fh:
            for line in fh:
                row = json.loads(line)
                if row["annotation"]["coverage"] == "partial" and row["dataset"] in cfg["partial"]:
                    spans = [s for s in row["spans"] if s[2] in trainer.SUPERVISED_LABELS]
                    if spans:
                        partial_all.append({**row, "spans": spans})
        train_rows.extend(_sample_pool(partial_all, cfg["partial"], target_cat=cfg["objective_category"]))

    dev_all = trainer.read(args.corpus / "development.jsonl")
    dev_rows = _sample_dev(dev_all, cfg["objective_languages"], cap_per_ds=400)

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
    print("V18 TRAIN DONE:", json.dumps({
        "recipe": args.recipe,
        "weights_sha256": receipt["weights_sha256"],
        "objective": stats.get("objective"),
        "seconds": stats.get("seconds"),
    }, indent=2), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
