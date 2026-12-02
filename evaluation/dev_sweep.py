"""Development threshold grid for a transformer candidate composed beside the shipped models (QR-03).

    python evaluation/dev_sweep.py --candidate DIR --output DIR --grid PERSON=0.8,0.9/ORGANIZATION=0.9,0.95
        [--pipeline detector] [--labels JSON] [--scope JSON] -- REAL_DATA_ARGS ...

Runs `real_data.py --split development` once for the shipped detector and once per threshold
combination (development parts only: selection evidence, never quality evidence), and writes
`sweep.json` with every report name. The selection rule is applied to these reports afterwards.
"""

import argparse
import itertools
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MULTI_LABELS = {"PERSON": "PERSON", "ORGANIZATION": "ORGANIZATION"}


def run(arguments: list[str]) -> None:
    command = [sys.executable, str(ROOT / "evaluation" / "real_data.py"), *arguments]
    print("$", " ".join(command[1:]), flush=True)
    subprocess.run(command, check=True)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--candidate", required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--grid", required=True, help="CATEGORY=T,T/CATEGORY=T (no quotes, safe on every shell)")
    parser.add_argument("--labels", default=None, help="JSON label mapping (default: PERSON and ORGANIZATION)")
    parser.add_argument("--scope", default="non_kazakh")
    parser.add_argument("--pipeline", choices=("detector", "document"), default="detector")
    argv = sys.argv[1:]
    split = argv.index("--") if "--" in argv else len(argv)
    args, extra = parser.parse_args(argv[:split]), argv[split + 1:]
    grid = {category: [float(v) for v in values.split(",")]
            for category, _, values in (part.partition("=") for part in args.grid.split("/"))}
    args.output.mkdir(parents=True, exist_ok=True)
    common = [*extra, "--split", "development", "--pipeline", args.pipeline]
    reports = {"shipped": "shipped.json"}
    run([*common, "--ner", "packaged", "--output", str(args.output / "shipped.json")])
    categories = sorted(grid)
    for values in itertools.product(*(grid[c] for c in categories)):
        thresholds = dict(zip(categories, values))
        name = "candidate-" + "-".join(f"{c[:3].lower()}{v}" for c, v in thresholds.items()) + ".json"
        run([*common, "--ner", args.candidate, "--ner-beside-packaged",
             "--ner-labels", args.labels or json.dumps(MULTI_LABELS), "--ner-scope", args.scope, "--ner-threshold", json.dumps(thresholds),
             "--output", str(args.output / name)])
        reports[json.dumps(thresholds, sort_keys=True)] = name
    (args.output / "sweep.json").write_text(json.dumps({"pipeline": args.pipeline, "grid": grid,
                                                        "reports": reports}, indent=2) + "\n",
                                            encoding="utf-8", newline="\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
