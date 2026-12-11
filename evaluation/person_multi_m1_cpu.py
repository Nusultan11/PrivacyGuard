"""Kaggle CPU Arm M1 baseline: train e5-small@6 on complete-only expanded multilingual PERSON corpus + ONNX export + parity."""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TT = str(ROOT / "evaluation" / "train_transformer.py")
MODEL = "intfloat/multilingual-e5-small@6"


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--data", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    out = args.out
    out.mkdir(parents=True, exist_ok=True)

    params = json.dumps({
        "learning_rate": 5e-5,
        "batch_size": 32,
        "epochs": 3,
        "warmup": 0.1,
        "weight_decay": 0.01,
        "dropout": 0.1,
        "o_weight": 1.0,
        "label_smoothing": 0.0,
    })
    train_dir = out / "train"
    subprocess.run([
        sys.executable, TT, "train",
        "--data", str(args.data), "--out", str(train_dir),
        "--model", MODEL, "--params", params, "--seeds", "0",
        "--complete-ru-repeat", "4",
        "--objective-category", "PERSON",
        "--objective-languages", "en", "ru", "kk",
        "--precision-floor", "0.90",
        "--privacy-weight", "0.25",
        "--objective-threshold", "0.70",
    ], check=True)

    export_dir = out / "export"
    subprocess.run([
        sys.executable, TT, "export",
        "--data", str(args.data), "--out", str(export_dir),
        "--checkpoint", str(train_dir / "checkpoint-seed0"),
        "--quantization", "int8-embeddings-per-row-latin-cyrillic",
    ], check=True)

    onnx_dir = export_dir / "int8-embeddings-per-row-latin-cyrillic"
    subprocess.run([
        sys.executable, TT, "parity",
        "--data", str(args.data), "--out", str(out / "parity"),
        "--checkpoint-dirs", str(onnx_dir),
    ], check=True)


if __name__ == "__main__":
    main()
