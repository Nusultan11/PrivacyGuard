"""V23 controlled supervision-fix training runner (QR-02, QR-07, QR-13, QR-14).

Holds V20's exact data mix, architecture (`FacebookAI/xlm-roberta-base@12`), seed, and
hyperparameters constant while isolating two verified pipeline/supervision defects found in V23:
  1. `marginalize_missing_location=True`: datasets with zero LOCATION annotations
     (`ru-ai-complete-v3`, `cuad-contracts-ai-v1`, `enron-business-ai-v1`, `kk-*-ai-*`) no longer
     treat unannotated LOCATION tokens as negative `O`, preserving the LOCATION contrast head
     (QR-02: missing labels must not become negative examples).
  2. Fixed `train_transformer._uppercase_views`: generates span-level ALL-CAPS views for
     ORGANIZATION mentions as well as PERSON mentions (V20–V22 only uppercased PERSON spans).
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
import train_transformer as trainer  # noqa: E402
from v22_train import (  # noqa: E402
    _BASE_PARAMS,
    _V20_COMPLETE,
    _V20_PARTIAL,
    _row_key,
    _sample_dev,
    _sample_pool,
    _score_allcaps_ru,
    _split_internal_ru_val,
)

RECIPES: dict[str, dict] = {
    "v23-abl-loc-caps": {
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
        "params": {**_BASE_PARAMS, "epochs": 2, "marginalize_missing_location": True},
        "complete": _V20_COMPLETE,
        "partial": _V20_PARTIAL,
    },
    "v23-xlmr-l12-org": {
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
        "params": {**_BASE_PARAMS, "epochs": 3, "marginalize_missing_location": True},
        "complete": _V20_COMPLETE,
        "partial": _V20_PARTIAL,
    },
}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--corpus", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--recipe", choices=tuple(RECIPES.keys()), required=True)
    parser.add_argument("--ru-internal-val", type=int, default=0)
    parser.add_argument("--epochs", type=int, default=None)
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
