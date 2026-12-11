"""Controlled multilingual PERSON training, ablation, Optuna TPE tuning, 3-seed, ONNX export & parity."""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TT = str(ROOT / "evaluation" / "train_transformer.py")
MODEL = "intfloat/multilingual-e5-small@6"


def run_step(cmd: list[str], label: str) -> None:
    print(f"\n=== {label} ===", flush=True)
    subprocess.run(cmd, check=True)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--data", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--trials", type=int, default=6)
    args = parser.parse_args()
    out = args.out
    out.mkdir(parents=True, exist_ok=True)

    obj_flags = [
        "--objective-category", "PERSON",
        "--objective-languages", "en", "ru", "kk",
        "--precision-floor", "0.90",
        "--privacy-weight", "0.25",
        "--objective-threshold", "0.70",
    ]
    base_params = json.dumps({
        "learning_rate": 5e-5,
        "batch_size": 32,
        "epochs": 3,
        "warmup": 0.1,
        "weight_decay": 0.01,
        "dropout": 0.1,
        "o_weight": 1.0,
        "label_smoothing": 0.0,
    })

    # Arm M1: complete-only expanded corpus (mapa-en-train + masc-3.0.0 + ru-ai-complete-v1 + kaznerd + kk-legal-ai-v1 + tab + uner + fewnerd + wnut17)
    m1_dir = out / "arm-m1-complete"
    run_step([
        sys.executable, TT, "train",
        "--data", str(args.data), "--out", str(m1_dir),
        "--model", MODEL, "--params", base_params, "--seeds", "0",
        "--complete-ru-repeat", "4",
        *obj_flags,
    ], "Arm M1: Complete-only expanded corpus (seed 0)")

    # Arm M2: complete + partial legal/RU (adds opennyai-legal-train 9.4k legal PERSONs + ruslawod + openlit + wikiner/wikiann, O masked -100)
    m2_dir = out / "arm-m2-partial"
    run_step([
        sys.executable, TT, "train",
        "--data", str(args.data), "--out", str(m2_dir),
        "--model", MODEL, "--params", base_params, "--seeds", "0",
        "--complete-ru-repeat", "4",
        "--include-partial", "--partial-weight", "0.35", "--max-partial-per-dataset", "8000",
        *obj_flags,
    ], "Arm M2: Complete + partial legal/RU (seed 0)")

    m1 = json.loads((m1_dir / "train.json").read_text(encoding="utf-8"))
    m2 = json.loads((m2_dir / "train.json").read_text(encoding="utf-8"))
    obj1 = m1["runs"]["0"]["objective"]
    obj2 = m2["runs"]["0"]["objective"]
    use_partial = obj2 > obj1
    winner_name = "arm-m2-partial" if use_partial else "arm-m1-complete"
    print(f"\nABLATION WINNER: {winner_name} (M1={obj1:.4f}, M2={obj2:.4f})", flush=True)

    partial_flags = (["--include-partial", "--partial-weight", "0.35", "--max-partial-per-dataset", "8000"]
                     if use_partial else [])

    # Step 2: Optuna TPE hyperparameter optimization on winning arm
    tune_dir = out / "tune"
    run_step([
        sys.executable, TT, "tune",
        "--data", str(args.data), "--out", str(tune_dir),
        "--model", MODEL,
        "--trials", str(args.trials), "--max-epochs", "4",
        "--journal", "--no-label-smoothing",
        "--complete-ru-repeat", "4",
        *partial_flags, *obj_flags,
    ], f"Optuna TPE tuning ({args.trials} trials) on {winner_name}")

    tune_res = json.loads((tune_dir / "tune.json").read_text(encoding="utf-8"))
    best_params = tune_res["best"]["params"] if tune_res.get("best") else json.loads(base_params)
    best_params["label_smoothing"] = 0.0
    best_params_path = out / "best-params.json"
    best_params_path.write_text(json.dumps(best_params, indent=2) + "\n", encoding="utf-8")

    # Step 3: 3-seed final training with best Optuna params
    final_dir = out / "final-3seed"
    run_step([
        sys.executable, TT, "train",
        "--data", str(args.data), "--out", str(final_dir),
        "--model", MODEL, "--params", str(best_params_path),
        "--seeds", "0", "1", "2",
        "--complete-ru-repeat", "4",
        *partial_flags, *obj_flags,
    ], f"Final 3-seed training on {winner_name}")

    # Step 4: ONNX int8 export & PyTorch parity
    export_dir = out / "export"
    run_step([
        sys.executable, TT, "export",
        "--data", str(args.data), "--out", str(export_dir),
        "--checkpoint", str(final_dir / "checkpoint-seed0"),
        "--quantization", "int8-embeddings-per-row-latin-cyrillic",
    ], "ONNX int8-embeddings-per-row-latin-cyrillic export & parity")

    # Step 5: Route parity check
    onnx_dir = export_dir / "int8-embeddings-per-row-latin-cyrillic"
    run_step([
        sys.executable, TT, "parity",
        "--data", str(args.data), "--out", str(out / "parity"),
        "--checkpoint-dirs", str(onnx_dir),
    ], "Route parity verification")

    summary = {
        "ablation": {"m1_complete": obj1, "m2_partial": obj2, "winner": winner_name},
        "best_params": best_params,
        "tune_best_value": tune_res.get("best", {}).get("value"),
        "final_3seed_objectives": {
            s: r["objective"] for s, r in json.loads((final_dir / "train.json").read_text(encoding="utf-8"))["runs"].items()
        },
        "export": json.loads((export_dir / "export.json").read_text(encoding="utf-8")),
    }
    (out / "summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    print("\nSUMMARY:", json.dumps(summary, indent=2), flush=True)


if __name__ == "__main__":
    main()
