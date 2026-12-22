"""Train and export deployable V15 Kazakh ORGANIZATION encoder candidates (QR-07, QR-13, QR-14).

Supports controlled ablations (corpus composition, oversampling ratio, epoch count, model depth
`e5-small@6` vs `e5-small@12`, and clean two-stage continuation with frozen embeddings) with
full `provenance.json` stamping and automatic `int8-embeddings-per-row-latin-cyrillic` ONNX
export + parity verification.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "evaluation"))

import provenance  # noqa: E402
import train_transformer as trainer  # noqa: E402

ORG = "ORGANIZATION"
DEV_DATASETS = ("kaznerd-valid", "kk-fresh-dev-ai-20261217")


def _key(row: dict) -> bytes:
    return hashlib.sha256(row["text"].encode("utf-8")).digest()


def _select_rows(rows: list[dict], caps: dict[str, int | None], repeats: dict[str, int]) -> list[dict]:
    selected = []
    for ds, cap in caps.items():
        pool = sorted((r for r in rows if r["dataset"] == ds), key=_key)
        if not pool:
            raise ValueError(f"no training rows found for dataset {ds}")
        if cap is None or len(pool) <= cap:
            chosen = pool
        else:
            pos = [r for r in pool if any(c == ORG for _, _, c in r["spans"])]
            neg = [r for r in pool if not any(c == ORG for _, _, c in r["spans"])]
            pos_take = min(len(pos), cap // 2)
            neg_take = min(len(neg), cap - pos_take)
            if pos_take + neg_take < cap:
                rem = cap - (pos_take + neg_take)
                if len(pos) > pos_take:
                    pos_take += min(rem, len(pos) - pos_take)
                else:
                    neg_take += min(rem, len(neg) - neg_take)
            chosen = pos[:pos_take] + neg[:neg_take]
        rep = repeats.get(ds, 1)
        for _ in range(rep):
            selected.extend(chosen)
    return selected


def _parse_dataset_specs(specs: list[str]) -> tuple[dict[str, int | None], dict[str, int]]:
    """Parse `dataset[:cap[:repeat]]`, e.g. `kaznerd-train:all:1`, `kk-v15-train-ai-20261222:all:3`."""
    caps: dict[str, int | None] = {}
    repeats: dict[str, int] = {}
    for raw in specs:
        parts = raw.split(":")
        ds = parts[0]
        cap = None if len(parts) < 2 or parts[1] in ("", "all", "none") else int(parts[1])
        rep = 1 if len(parts) < 3 or not parts[2] else int(parts[2])
        caps[ds] = cap
        repeats[ds] = rep
    return caps, repeats


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--corpus", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--name", type=str, required=True)
    parser.add_argument("--model", type=str, default="intfloat/multilingual-e5-small@6")
    parser.add_argument("--init", type=Path, default=None, help="Optional Stage-1 checkpoint for clean continuation")
    parser.add_argument("--datasets", nargs="+", required=True, help="dataset[:cap[:repeat]]")
    parser.add_argument("--epochs", type=int, default=3)
    parser.add_argument("--lr", type=float, default=5e-5)
    parser.add_argument("--batch-size", type=int, default=16)
    parser.add_argument("--grad-accum", type=int, default=2)
    parser.add_argument("--o-weight", type=float, default=1.0)
    parser.add_argument("--org-weight", type=float, default=1.2)
    parser.add_argument("--hard-neg", type=float, default=1.8)
    parser.add_argument("--label-smoothing", type=float, default=0.0)
    parser.add_argument("--scheduler", choices=("linear", "cosine"), default="linear")
    parser.add_argument("--freeze-embeddings", action="store_true")
    parser.add_argument("--objective-dataset", type=str, default=None)
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--export-onnx", action="store_true")
    args = parser.parse_args()

    if args.output.resolve().is_relative_to(ROOT):
        raise ValueError("run outputs must be outside the repository")

    out_dir = args.output / f"{args.name}-s{args.seed}"
    ckpt_dir = out_dir / "checkpoint"
    out_dir.mkdir(parents=True, exist_ok=True)
    trainer.VIEW = "unglue-v1"

    corpus, corpus_digest = trainer._verify_corpus(args.corpus, include_partial=False)
    training_all = trainer.read(args.corpus / "training.jsonl")
    complete = [r for r in training_all if r["annotation"]["coverage"] == "complete"]
    caps, repeats = _parse_dataset_specs(args.datasets)
    train_rows = _select_rows(complete, caps, repeats)

    dev_all = [
        r for r in trainer.read(args.corpus / "development.jsonl")
        if r["dataset"] in DEV_DATASETS and r["annotation"]["coverage"] == "complete"
        and not r.get("unknown")
    ]
    dev_rows = _select_rows(dev_all, {d: 512 for d in DEV_DATASETS}, {})

    params = {
        **trainer.DEFAULTS,
        "epochs": args.epochs,
        "batch_size": args.batch_size,
        "gradient_accumulation": args.grad_accum,
        "learning_rate": args.lr,
        "o_weight": args.o_weight,
        "org_weight": args.org_weight,
        "hard_negative_weight": args.hard_neg,
        "label_smoothing": args.label_smoothing,
        "scheduler": args.scheduler,
        "freeze_embeddings": args.freeze_embeddings,
        "objective_threshold": 0.70,
        "objective_category": ORG,
    }
    if args.objective_dataset:
        params["objective_dataset"] = args.objective_dataset

    settings = {
        "name": args.name,
        "model": args.model,
        "init": str(args.init) if args.init else None,
        "view": "unglue-v1",
        "seed": args.seed,
        "corpus_sha256": corpus_digest,
        "caps": caps,
        "repeats": repeats,
        "params": params,
        "training_rows": dict(Counter(r["dataset"] for r in train_rows)),
        "development_rows": dict(Counter(r["dataset"] for r in dev_rows)),
        "training_order_sha256": hashlib.sha256(b"".join(map(_key, train_rows))).hexdigest(),
    }
    print(json.dumps(settings, indent=2), flush=True)

    source_prov = None
    if args.init is not None:
        source_prov = provenance.require_parent_integrity(args.init, allow_research=False)

    stats = trainer.fit(
        args.model,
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
        base_model=args.model.split("@")[0],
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
        import os
        import subprocess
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
    print("TRAIN DONE:", json.dumps({
        "name": args.name,
        "weights_sha256": receipt["weights_sha256"],
        "best_objective": stats.get("best_objective"),
    }, indent=2), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
