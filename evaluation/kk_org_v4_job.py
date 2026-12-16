"""End-to-end Kaggle GPU/TPU training & ONNX export job for Kazakh ORGANIZATION v4 (QR-07, QR-13)."""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

KK_TRAINING_DATASETS = (
    "kaznerd-train",
    "wikiann-kk-train",
    "wikiann-kk-validation",
    "wikiann-kk-test",
    "kk-legal-ai-v1",
    "kk-legal-person-ai-v2",
    "kk-legal-complete-ai-v2",
    "kk-legal-person-ai-v3",
)


def _run(cmd: list[str]) -> None:
    print(">>>", " ".join(cmd), flush=True)
    subprocess.run(cmd, cwd=ROOT, check=True)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--corpus", type=Path, default=None, help="reuse an existing prepared corpus")
    parser.add_argument("--init-checkpoint", type=Path, default=None)
    parser.add_argument("--model", default="intfloat/multilingual-e5-small@6")
    parser.add_argument("--epochs", type=int, default=4)
    parser.add_argument("--lr", type=float, default=3e-5)
    parser.add_argument("--batch-size", type=int, default=32)
    parser.add_argument("--o-weight", type=float, default=1.0)
    parser.add_argument("--hard-negative-weight", type=float, default=1.0)
    parser.add_argument("--partial-weight", type=float, default=0.8)
    parser.add_argument("--complete-kk-legal-repeat", type=int, default=3)
    parser.add_argument("--uppercase-prob", type=float, default=0.15)
    parser.add_argument("--tpu", action="store_true")
    parser.add_argument("--seed", type=int, default=0)
    args = parser.parse_args()

    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=True)
    corpus = args.corpus.resolve() if args.corpus else (out / "corpus")

    if not (corpus / "provenance.json").is_file():
        prep_cmd = [
            sys.executable, "evaluation/train_ner.py", "prepare",
            "--work", str(corpus),
            "--jsonl-only", "--include-partial",
        ]
        for ds in KK_TRAINING_DATASETS:
            prep_cmd.extend(["--training-dataset", ds])
        _run(prep_cmd)

    params = {
        "learning_rate": args.lr,
        "batch_size": args.batch_size,
        "epochs": args.epochs,
        "o_weight": args.o_weight,
        "hard_negative_weight": args.hard_negative_weight,
    }
    train_out = out / "train"
    train_cmd = [
        sys.executable, "evaluation/train_transformer.py", "train",
        "--data", str(corpus),
        "--model", args.model,
        "--include-partial",
        "--partial-weight", str(args.partial_weight),
        "--complete-kk-legal-repeat", str(args.complete_kk_legal_repeat),
        "--view", "unglue-v1",
        "--uppercase-prob", str(args.uppercase_prob),
        "--train-languages", "kk",
        "--objective-category", "ORGANIZATION",
        "--objective-languages", "kk",
        "--precision-floor", "0.85",
        "--privacy-weight", "0.35",
        "--objective-threshold", "0.7",
        "--seeds", str(args.seed),
        "--params", json.dumps(params),
        "--out", str(train_out),
    ]
    if args.init_checkpoint:
        train_cmd.extend(["--init-checkpoint", str(args.init_checkpoint)])
    if args.tpu:
        train_cmd.append("--tpu")
    _run(train_cmd)

    export_out = out / "export"
    _run([
        sys.executable, "evaluation/train_transformer.py", "export",
        "--data", str(corpus),
        "--checkpoint", str(train_out / f"checkpoint-seed{args.seed}"),
        "--quantization", "int8-embeddings-per-row-latin-cyrillic",
        "--view", "unglue-v1",
        "--out", str(export_out),
    ])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
