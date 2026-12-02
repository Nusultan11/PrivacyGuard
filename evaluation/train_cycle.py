"""One transformer research cycle on a research GPU: Optuna, seeds, export, parity (QR-07, QR-13, QR-14).

    python evaluation/train_cycle.py --data CORPUS --out DIR --model ID@K --revision SHA
        [--init-checkpoint DIR] [--trials 6] [--tune-timeout 9000] [--quantization VARIANT]
        [--include-partial --partial-weight W --complete-ru-repeat N --max-partial-per-dataset N]

Runs `train_transformer.py` stages in order on training and development parts only (no test
part is read): `tune` with a resumable Optuna journal, `train` with the best parameters on
three seeds (continued from `--init-checkpoint` when given, QR-14 checkpoint reuse), `export`
of seed 0, and `parity` of the exported artifact. A stage whose receipt already exists is
skipped, so a resumed job does not recompute finished stages.
"""

import argparse
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TRAIN = str(ROOT / "evaluation" / "train_transformer.py")


def stage(receipt: Path, command: list[str]) -> None:
    if receipt.is_file():
        print(f"skip: {receipt} exists", flush=True)
        return
    print("$", " ".join(command[1:]), flush=True)
    subprocess.run([sys.executable, *command], check=True)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--data", required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--model", required=True)
    parser.add_argument("--revision", required=True)
    parser.add_argument("--base-model", default=None, help="export: hub ID of the base (default: --model without @K)")
    parser.add_argument("--init-checkpoint", default=None)
    parser.add_argument("--trials", type=int, default=6)
    parser.add_argument("--max-epochs", type=int, default=3)
    parser.add_argument("--tune-timeout", type=int, default=9000)
    parser.add_argument("--seeds", type=int, nargs="+", default=[0, 1, 2])
    parser.add_argument("--quantization", default="int8-embeddings-per-row-latin-cyrillic")
    parser.add_argument("--include-partial", action="store_true")
    parser.add_argument("--partial-weight", default="1.0")
    parser.add_argument("--complete-ru-repeat", default="1")
    parser.add_argument("--max-partial-per-dataset", default=None)
    args = parser.parse_args()
    data = ["--data", args.data]
    corpus = [*(["--include-partial"] if args.include_partial else []), "--partial-weight", args.partial_weight,
              "--complete-ru-repeat", args.complete_ru_repeat,
              *(["--max-partial-per-dataset", args.max_partial_per_dataset] if args.max_partial_per_dataset else [])]
    model = ["--model", args.model, "--revision", args.revision]
    tune, train, export, parity = (args.out / name for name in ("tune", "train", "export", "parity"))
    stage(tune / "tune.json", [TRAIN, "tune", *model, *data, "--out", str(tune), *corpus, "--trials", str(args.trials),
                               "--max-epochs", str(args.max_epochs), "--no-label-smoothing", "--journal",
                               "--timeout", str(args.tune_timeout)])
    best = json.loads((tune / "tune.json").read_text(encoding="utf-8"))["best"]
    if best is None:
        raise SystemExit("no Optuna trial completed")
    print(f"best trial {best['number']}: {best['value']} {best['params']}", flush=True)
    stage(train / "train.json", [TRAIN, "train", *model, *data, "--out", str(train), *corpus,
                                 "--params", json.dumps(best["params"]), "--seeds", *map(str, args.seeds),
                                 *(["--init-checkpoint", args.init_checkpoint] if args.init_checkpoint else [])])
    checkpoint = train / json.loads((train / "train.json").read_text(encoding="utf-8"))["checkpoint"]
    base = args.base_model or args.model.split("@", 1)[0]
    stage(export / "export.json",
          [TRAIN, "export", *data, "--out", str(export), "--checkpoint", str(checkpoint), "--base-model", base,
           "--quantization", args.quantization])
    stage(parity / "parity.json", [TRAIN, "parity", *data, "--out", str(parity),
                                   "--checkpoint-dirs", str(export / args.quantization)])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
