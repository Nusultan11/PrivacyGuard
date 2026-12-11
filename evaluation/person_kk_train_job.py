"""Controlled Kazakh PERSON+ORGANIZATION (ner-kk v2) training, case-robust ablation, Optuna tuning, and ONNX export.

Runs on hosted Colab T4 or Kaggle GPU (QR-13). Uses only deployable, leakage-checked Kazakh data:
  - kaznerd-train (E1 complete)
  - wikiann-kk-train (E1 complete)
  - kk-legal-ai-v1 (E1-AI complete)
  - kk-legal-person-ai-v1 (E1-AI complete)
Development selection: kaznerd-valid (E1 complete).
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path

BASE_MODEL = "intfloat/multilingual-e5-small@6"
BASE_REVISION = "c007d7ef6fd86656326059b28395a7a03a7c5846"


def run(cmd: list[str], *, cwd: Path, env: dict[str, str]) -> None:
    print("+", " ".join(cmd), flush=True)
    subprocess.run(cmd, cwd=cwd, env=env, check=True)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--cache", type=Path, default=None)
    parser.add_argument("--storage-root", type=Path, default=None)
    parser.add_argument("--trials", type=int, default=4)
    parser.add_argument("--seeds", type=int, nargs="+", default=[0, 1])
    parser.add_argument("--uppercase-prob", type=float, default=0.15)
    parser.add_argument("--kk-legal-repeat", type=int, default=5)
    args = parser.parse_args()

    repo = Path(__file__).resolve().parents[1]
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=True)
    cache_dir = args.cache.resolve() if args.cache else Path("/kaggle/temp/pg-cache")
    corpus_dir = out / "corpus-kk"
    env = {
        **os.environ,
        "PYTHONPATH": os.pathsep.join([str(repo / "src"), str(repo / "evaluation")]),
        "PYTHONHASHSEED": "0",
        "HF_HUB_DISABLE_TELEMETRY": "1",
    }
    if args.storage_root is not None:
        env["PRIVACYGUARD_STORAGE_ROOT"] = str(args.storage_root.resolve())

    started = time.time()
    summary: dict = {
        "model": BASE_MODEL,
        "revision": BASE_REVISION,
        "kk_legal_repeat": args.kk_legal_repeat,
        "uppercase_prob": args.uppercase_prob,
    }

    # 1. Prepare leakage-checked Kazakh corpus
    if not (corpus_dir / "provenance.json").is_file():
        run([
            sys.executable, "evaluation/train_ner.py", "prepare",
            "--cache", str(cache_dir),
            "--out", str(corpus_dir),
            "--language", "kk",
            "--training-dataset", "kaznerd-train",
            "--training-dataset", "wikiann-kk-train",
            "--training-dataset", "kk-legal-ai-v1",
            "--training-dataset", "kk-legal-person-ai-v1",
            "--development-dataset", "kaznerd-valid",
        ], cwd=repo, env=env)

    # 2. Controlled ablation: K1 (no case aug) vs K2 (case-robust uppercase-prob)
    ablation = {}
    for arm, up_prob in (("K1-base-legal", 0.0), ("K2-caserobust-legal", args.uppercase_prob)):
        arm_dir = out / f"ablation-{arm}"
        if not (arm_dir / "screen.json").is_file():
            run([
                sys.executable, "evaluation/train_transformer.py", "screen",
                "--data", str(corpus_dir),
                "--out", str(arm_dir),
                "--models", BASE_MODEL,
                "--revision", BASE_REVISION,
                "--epochs", "2",
                "--complete-kk-legal-repeat", str(args.kk_legal_repeat),
                "--uppercase-prob", str(up_prob),
                "--objective-languages", "kk",
                "--precision-floor", "0.90",
                "--privacy-weight", "0.25",
                "--objective-threshold", "0.70",
            ], cwd=repo, env=env)
        scr = json.loads((arm_dir / "screen.json").read_text(encoding="utf-8"))
        res = scr["results"][BASE_MODEL]
        ablation[arm] = {
            "uppercase_prob": up_prob,
            "objective": res["objective"],
            "kaznerd_valid": res["metrics"].get("kaznerd-valid", {}),
            "train_windows": res.get("train_windows"),
            "seconds": res.get("seconds"),
        }
        print(f"ABLATION {arm}: obj={res['objective']} metrics={ablation[arm]['kaznerd_valid']}", flush=True)

    summary["ablation"] = ablation
    # Choose K2 (case-robust) unless it drops > 0.004 on Title-Case kaznerd-valid
    k1_obj = ablation["K1-base-legal"]["objective"]
    k2_obj = ablation["K2-caserobust-legal"]["objective"]
    chosen_up = args.uppercase_prob if (k2_obj >= k1_obj - 0.004) else 0.0
    summary["chosen_arm"] = "K2-caserobust-legal" if chosen_up > 0 else "K1-base-legal"
    summary["chosen_uppercase_prob"] = chosen_up
    (out / "summary.json").write_text(json.dumps(summary, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    # 3. Optuna TPE tuning on winning arm
    tune_dir = out / "tune"
    if not (tune_dir / "tune.json").is_file():
        run([
            sys.executable, "evaluation/train_transformer.py", "tune",
            "--data", str(corpus_dir),
            "--out", str(tune_dir),
            "--model", BASE_MODEL,
            "--revision", BASE_REVISION,
            "--trials", str(args.trials),
            "--max-epochs", "4",
            "--no-label-smoothing",
            "--complete-kk-legal-repeat", str(args.kk_legal_repeat),
            "--uppercase-prob", str(chosen_up),
            "--objective-languages", "kk",
            "--precision-floor", "0.90",
            "--privacy-weight", "0.25",
            "--objective-threshold", "0.70",
        ], cwd=repo, env=env)
    tune_data = json.loads((tune_dir / "tune.json").read_text(encoding="utf-8"))
    best_params = tune_data["best"]["params"]
    best_params["label_smoothing"] = 0.0
    params_path = out / "best_params.json"
    params_path.write_text(json.dumps(best_params, indent=2) + "\n", encoding="utf-8")
    summary["tune_best"] = tune_data["best"]

    # 4. Multi-seed training
    train_dir = out / "train"
    if not (train_dir / "train.json").is_file():
        run([
            sys.executable, "evaluation/train_transformer.py", "train",
            "--data", str(corpus_dir),
            "--out", str(train_dir),
            "--model", BASE_MODEL,
            "--revision", BASE_REVISION,
            "--params", str(params_path),
            "--seeds", *[str(s) for s in args.seeds],
            "--complete-kk-legal-repeat", str(args.kk_legal_repeat),
            "--uppercase-prob", str(chosen_up),
            "--objective-languages", "kk",
            "--precision-floor", "0.90",
            "--privacy-weight", "0.25",
            "--objective-threshold", "0.70",
        ], cwd=repo, env=env)
    train_data = json.loads((train_dir / "train.json").read_text(encoding="utf-8"))
    # Select best seed by objective
    best_seed = max(train_data["seeds"], key=lambda s: train_data["seeds"][s]["objective"])
    best_ckpt = train_dir / f"seed-{best_seed}"
    summary["train"] = {
        "best_seed": best_seed,
        "seeds": {s: {"objective": v["objective"], "metrics": v["metrics"]} for s, v in train_data["seeds"].items()},
    }

    # 5. Export ONNX int8-embeddings-per-row-latin-cyrillic + PyTorch parity
    export_dir = out / "export"
    if not (export_dir / "export.json").is_file():
        run([
            sys.executable, "evaluation/train_transformer.py", "export",
            "--data", str(corpus_dir),
            "--out", str(export_dir),
            "--checkpoint", str(best_ckpt),
            "--base-model", BASE_MODEL,
            "--quantization", "int8-embeddings-per-row-latin-cyrillic",
            "--parity", "2000",
        ], cwd=repo, env=env)
    export_data = json.loads((export_dir / "export.json").read_text(encoding="utf-8"))
    summary["export"] = export_data

    # 6. Route parity check
    onnx_dir = export_dir / "int8-embeddings-per-row-latin-cyrillic"
    parity_dir = out / "parity"
    if not (parity_dir / "parity.json").is_file():
        run([
            sys.executable, "evaluation/train_transformer.py", "parity",
            "--data", str(corpus_dir),
            "--out", str(parity_dir),
            "--checkpoint-dirs", str(onnx_dir),
            "--parity", "2000",
        ], cwd=repo, env=env)
    summary["parity"] = json.loads((parity_dir / "parity.json").read_text(encoding="utf-8"))
    summary["total_seconds"] = round(time.time() - started, 1)
    (out / "summary.json").write_text(json.dumps(summary, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print("DONE:", json.dumps({"chosen_arm": summary["chosen_arm"], "best_seed": best_seed, "total_seconds": summary["total_seconds"]}), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
