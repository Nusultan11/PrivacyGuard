"""V24 controlled LOCATION-complete multilingual ORGANIZATION NER training runner (QR-02, QR-07, QR-13, QR-14).

Resolves V23's root-cause supervision defects without unregularized marginalization:
  1. Every complete training dataset in the V24 corpus now carries explicit calibrated LOCATION
     annotations (ru-ai-complete-v4, cuad-contracts-ai-v2, enron-business-ai-v2, cap-us-court-ai-v2,
     kk-v15-train-ai-v2, kk-v16-biz-train-ai-v2, plus all human E1 sets).
  2. Preserves the fixed ORGANIZATION + PERSON `_uppercase_views` augmentation.
  3. Uses the expanded Russian development evidence (`factrueval-2016` + `ru-v24-dev-e1ai-20261228`)
     so Russian selection is no longer driven solely by 88 FactRuEval dev mentions.

Recipes:
  - `v24-arm-a-loc-control`: Exact V20 data mix sizes, architecture (`xlm-roberta-base@12`), and
    hyperparameters on the LOCATION-complete V24 corpus + fixed ORG ALL-CAPS views (clean causal
    comparison against V20 and V23).
  - `v24-arm-b-legal-multidomain`: Expanded V24 multilingual mix adding `cap-us-court-ai-v2`,
    `tab-echr-train x 2`, `mapa-en-train x 3`, `cuad-ai-v2 x 3`, `enron-ai-v2 x 3`, and larger
    LOCATION-complete `ru-ai-complete-v4` (`70k x 1`) + `factrueval-2016 x 6`.
  - `v24-arm-c-full-ru-legal`: Full eligible `ru-ai-complete-v4` (`~97k x 1`) + `factrueval-2016 x 8`
    + `cap-us-court-ai-v2 x 2` + `tab-echr-train x 2` + `o_weight=1.15`, `org_weight=1.12`.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "evaluation"))

import provenance  # noqa: E402
import effective_recipe  # noqa: E402
import train_transformer as trainer  # noqa: E402
from v22_train import (  # noqa: E402
    _BASE_PARAMS,
    _V20_PARTIAL,
    _row_key,
    _sample_dev,
    _sample_pool,
)

# Arm A: V20 exact sample budgets on V24 LOCATION-complete releases
_V24_ARM_A_COMPLETE: dict[str, tuple[int | None, int]] = {
    "factrueval-2016": (None, 5),
    "ru-ai-complete-v4": (45000, 1),
    "fewnerd-train": (45000, 1),
    "uner-en-ewt-train": (None, 2),
    "wnut17-train": (None, 3),
    "btc-twitter": (None, 1),
    "masc-3.0.0-train": (18000, 1),
    "tab-echr-train": (None, 1),
    "mapa-en-train": (None, 2),
    "cuad-contracts-ai-v2": (None, 2),
    "enron-business-ai-v2": (None, 2),
    "kaznerd-train": (10000, 1),
    "kk-v15-train-ai-v2": (None, 1),
    "kk-v16-biz-train-ai-v2": (None, 1),
}

# Arm B: Legal/business strengthened + larger LOCATION-complete RU + CAP US court opinions
_V24_ARM_B_COMPLETE: dict[str, tuple[int | None, int]] = {
    "factrueval-2016": (None, 6),
    "ru-ai-complete-v4": (70000, 1),
    "fewnerd-train": (55000, 1),
    "uner-en-ewt-train": (None, 2),
    "wnut17-train": (None, 3),
    "btc-twitter": (None, 1),
    "masc-3.0.0-train": (20000, 1),
    "tab-echr-train": (None, 2),
    "mapa-en-train": (None, 3),
    "cap-us-court-ai-v2": (None, 2),
    "cuad-contracts-ai-v2": (None, 3),
    "enron-business-ai-v2": (None, 3),
    "kaznerd-train": (10000, 1),
    "kk-v15-train-ai-v2": (None, 1),
    "kk-v16-biz-train-ai-v2": (None, 1),
}

_V24_ARM_B_PARTIAL: dict[str, tuple[int | None, int]] = {
    "wikiner-ru-wp3": (20000, 1),
    "wikiann-ru-train": (10000, 1),
    "ruslawod-09-business": (8000, 1),
    "opennyai-legal-train": (6000, 1),
}

# Arm C: Full eligible LOCATION-complete RU + strengthened legal/business + slightly higher precision bias
_V24_ARM_C_COMPLETE: dict[str, tuple[int | None, int]] = {
    **_V24_ARM_B_COMPLETE,
    "factrueval-2016": (None, 8),
    "ru-ai-complete-v4": (None, 1),
}

RECIPES: dict[str, dict] = {
    "v24-arm-a-loc-control": {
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
        "params": {**_BASE_PARAMS, "epochs": 3},
        "complete": _V24_ARM_A_COMPLETE,
        "partial": _V20_PARTIAL,
    },
    "v24-arm-b-legal-multidomain": {
        "model": "FacebookAI/xlm-roberta-base@12",
        "include_partial": True,
        "partial_weight": 0.35,
        "uppercase_prob": 0.08,
        "objective_category": "ORGANIZATION",
        "objective_languages": ["ru", "en"],
        "objective_threshold": 0.75,
        "precision_floor": 0.78,
        "privacy_weight": 0.25,
        "export_quant": ["int8-embeddings-per-row-latin-cyrillic"],
        "params": {**_BASE_PARAMS, "epochs": 3},
        "complete": _V24_ARM_B_COMPLETE,
        "partial": _V24_ARM_B_PARTIAL,
    },
    "v24-arm-c-full-ru-legal": {
        "model": "FacebookAI/xlm-roberta-base@12",
        "include_partial": True,
        "partial_weight": 0.30,
        "uppercase_prob": 0.08,
        "objective_category": "ORGANIZATION",
        "objective_languages": ["ru", "en"],
        "objective_threshold": 0.75,
        "precision_floor": 0.80,
        "privacy_weight": 0.25,
        "export_quant": ["int8-embeddings-per-row-latin-cyrillic"],
        "params": {**_BASE_PARAMS, "epochs": 3, "o_weight": 1.15, "org_weight": 1.12},
        "complete": _V24_ARM_C_COMPLETE,
        "partial": _V24_ARM_B_PARTIAL,
    },
}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--corpus", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--recipe", choices=tuple(RECIPES.keys()), required=True)
    parser.add_argument("--epochs", type=int, default=None)
    parser.add_argument("--batch-size", type=int, default=None)
    parser.add_argument("--grad-accum", type=int, default=None)
    parser.add_argument("--lr", type=float, default=None)
    parser.add_argument("--grad-ckpt", action="store_true")
    parser.add_argument("--freeze-embeddings", action="store_true")
    parser.add_argument("--init-checkpoint", type=Path, default=None)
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
    train_rows = _sample_pool(complete_all, cfg["complete"])
    effective = effective_recipe.verify(complete_all, train_rows, cfg["complete"], "complete")

    if include_partial:
        aux_all = trainer.read(args.corpus / "auxiliary.jsonl")
        auxiliary = _sample_pool(aux_all, cfg["partial"])
        if effective.keys() & cfg["partial"].keys():
            raise ValueError("AMBIGUOUS_SOURCE")
        effective.update(effective_recipe.verify(aux_all, auxiliary, cfg["partial"], "partial"))
        train_rows.extend(auxiliary)

    if cfg["uppercase_prob"] > 0.0:
        complete_only = [r for r in train_rows if r.get("annotation", {}).get("coverage") == "complete"]
        train_rows.extend(trainer._uppercase_views(complete_only, cfg["uppercase_prob"]))

    dev_all = trainer.read(args.corpus / "development.jsonl")
    dev_rows = _sample_dev(dev_all, cfg["objective_languages"], cap_per_ds=1000)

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
    if args.freeze_embeddings:
        params["freeze_embeddings"] = True
    if args.optimizer != "adamw":
        params["optimizer"] = args.optimizer

    parent_record = None
    if args.init_checkpoint is not None:
        parent_record = provenance.require_parent_integrity(args.init_checkpoint, allow_research=False)

    pos_org_rows = sum(1 for r in train_rows if any(c == "ORGANIZATION" for _, _, c in r["spans"]))
    pos_loc_rows = sum(1 for r in train_rows if any(c == "LOCATION" for _, _, c in r["spans"]))
    fit_rows = trainer.view_rows(train_rows)
    fit_dev = trainer.view_rows(dev_rows)
    settings = {
        "effective_sources": effective,
        "recipe_sha256": provenance.canonical_digest(cfg),
        "fit_sha256": effective_recipe.fingerprint(fit_rows),
        "fit_dev_sha256": effective_recipe.fingerprint(fit_dev),
        "recipe": args.recipe,
        "model": cfg["model"],
        "init": str(args.init_checkpoint.name) if args.init_checkpoint else None,
        "view": "unglue-v1",
        "seed": args.seed,
        "corpus_sha256": corpus_digest,
        "include_partial": include_partial,
        "uppercase_prob": cfg["uppercase_prob"],
        "params": params,
        "training_rows_total": len(train_rows),
        "training_rows_org_positive": pos_org_rows,
        "training_rows_loc_positive": pos_loc_rows,
        "training_rows_org_positive_share": round(pos_org_rows / max(1, len(train_rows)), 4),
        "training_rows_loc_positive_share": round(pos_loc_rows / max(1, len(train_rows)), 4),
        "training_rows_by_language": dict(Counter(r["language"] for r in train_rows)),
        "training_rows_by_dataset": dict(Counter(r["dataset"] for r in train_rows)),
        "development_rows_by_dataset": dict(Counter(r["dataset"] for r in dev_rows)),
        "training_order_sha256": hashlib.sha256(b"".join(map(_row_key, train_rows))).hexdigest(),
    }
    print(json.dumps(settings, indent=2), flush=True)

    stats = trainer.fit(
        cfg["model"],
        fit_rows,
        fit_dev,
        params,
        args.seed,
        out=ckpt_dir,
        init_checkpoint=args.init_checkpoint,
    )
    record = provenance.derive(
        "continue" if parent_record is not None else "train",
        source=parent_record,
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
