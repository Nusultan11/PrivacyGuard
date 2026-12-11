"""Controlled trilingual PERSON encoder arms, seeds of the winner, ONNX export and parity (QR-13).

    python evaluation/person_v5_train_job.py --data @IN/<prep job>/<corpus> --out @OUT
        --arms NAME[,NAME...] [--seeds 0 1 2]
    python evaluation/person_v5_train_job.py --data ... --out @OUT --arms NAME --arm-seed N

`--arm-seed N` trains only seed N of one arm (no export): a CPU run of one seed takes about
9.5 hours, so the seeds of the final arm run as separate jobs within the 12-hour limit.

Every arm fine-tunes intfloat/multilingual-e5-small@6 from the pinned revision with the same
configuration (the defaults Optuna confirmed on 2026-12-08: learning rate 5e-5, batch 32, three
epochs, no label smoothing) and the same PERSON development objective; arms differ only in the
named option, so each comparison isolates one cause. The best arm by objective gets the other
seeds; seed 0 of it is exported (int8 per-row Latin+Cyrillic embeddings) and checked for parity.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TT = str(ROOT / "evaluation" / "train_transformer.py")
MODEL = "intfloat/multilingual-e5-small@6"
REVISION = "c007d7ef6fd86656326059b28395a7a03a7c5846"
PARAMS = {"learning_rate": 5e-5, "batch_size": 32, "epochs": 3, "warmup": 0.1, "weight_decay": 0.01,
          "dropout": 0.1, "o_weight": 1.0, "label_smoothing": 0.0}
OBJECTIVE = ["--objective-category", "PERSON", "--objective-languages", "en", "ru", "kk",
             "--precision-floor", "0.90", "--privacy-weight", "0.25", "--objective-threshold", "0.70"]
PARTIAL = ["--include-partial", "--partial-weight", "0.35", "--max-partial-per-dataset", "8000"]
ARMS = {
    # the 2026-12-08 winner (M2) on this corpus: partial auxiliary rows, no view, no case views
    "base": [*PARTIAL, "--complete-ru-repeat", "2"],
    # + the unglue-v1 input view (glued legal text)
    "view": [*PARTIAL, "--complete-ru-repeat", "2", "--view", "unglue-v1"],
    # + training-only capital-letter views of real rows (capitalised surnames, headings)
    "view-case": [*PARTIAL, "--complete-ru-repeat", "2", "--view", "unglue-v1", "--uppercase-prob", "0.12"],
    # + Kazakh legal rows repeated (scarce domain)
    "view-case-kk": [*PARTIAL, "--complete-ru-repeat", "2", "--view", "unglue-v1", "--uppercase-prob", "0.12",
                     "--complete-kk-legal-repeat", "3"],
    # without partial auxiliary rows (complete supervision only)
    "view-case-complete": ["--complete-ru-repeat", "2", "--view", "unglue-v1", "--uppercase-prob", "0.12"],
}


def run(command: list[str], label: str) -> None:
    print(f"\n=== {label} ===\n{' '.join(command)}", flush=True)
    subprocess.run(command, check=True)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--data", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--arms", required=True, help="comma-separated names of ARMS")
    parser.add_argument("--seeds", type=int, nargs="*", default=[1, 2], help="extra seeds of the best arm")
    parser.add_argument("--arm-seed", type=int, default=0, help="train only this seed of one arm, no export")
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    params = json.dumps(PARAMS)
    if args.arm_seed:
        arm = args.arms.strip()
        if arm not in ARMS:
            raise SystemExit(f"--arm-seed needs exactly one arm name, got {args.arms!r}")
        run([sys.executable, TT, "train", "--data", str(args.data), "--out", str(args.out / f"arm-{arm}-seed{args.arm_seed}"),
             "--model", MODEL, "--revision", REVISION, "--params", params, "--seeds", str(args.arm_seed),
             *ARMS[arm], *OBJECTIVE], f"arm {arm}, seed {args.arm_seed}")
        return
    objectives = {}
    for arm in [name.strip() for name in args.arms.split(",") if name.strip()]:
        run([sys.executable, TT, "train", "--data", str(args.data), "--out", str(args.out / f"arm-{arm}"),
             "--model", MODEL, "--revision", REVISION, "--params", params, "--seeds", "0", *ARMS[arm], *OBJECTIVE],
            f"arm {arm}, seed 0")
        result = json.loads((args.out / f"arm-{arm}" / "train.json").read_text(encoding="utf-8"))
        objectives[arm] = result["runs"]["0"]["objective"]
        (args.out / "arms.json").write_text(json.dumps(objectives, indent=2) + "\n", encoding="utf-8")
    best = max(objectives, key=objectives.get)
    print(f"\nBEST ARM: {best} {json.dumps(objectives)}", flush=True)
    if args.seeds:
        run([sys.executable, TT, "train", "--data", str(args.data), "--out", str(args.out / f"seeds-{best}"),
             "--model", MODEL, "--revision", REVISION, "--params", params,
             "--seeds", *map(str, args.seeds), *ARMS[best], *OBJECTIVE], f"arm {best}, seeds {args.seeds}")
    view = ["--view", "unglue-v1"] if "--view" in ARMS[best] else []
    export = args.out / "export"
    run([sys.executable, TT, "export", "--data", str(args.data), "--out", str(export),
         "--checkpoint", str(args.out / f"arm-{best}" / "checkpoint-seed0"),
         "--quantization", "int8-embeddings-per-row-latin-cyrillic", "--base-model", MODEL, *view], "export")
    run([sys.executable, TT, "parity", "--data", str(args.data), "--out", str(args.out / "parity"),
         "--checkpoint-dirs", str(export / "int8-embeddings-per-row-latin-cyrillic"), *view], "route parity")
    (args.out / "summary.json").write_text(json.dumps({"arms": objectives, "best": best}, indent=2) + "\n",
                                           encoding="utf-8")


if __name__ == "__main__":
    main()
