"""Controlled before/after measurement of two detector source trees (QR-03, QR-05).

    python evaluation/before_after.py --baseline-src baseline/src --output DIR \
        [--pipelines detector document] [--splits test development] -- REAL_DATA_ARGS ...

Only the detector differs between the two runs. Both use this checkout's evaluation harness,
dataset register, parsers and leakage scan: the baseline tree is this `evaluation/` folder beside
the baseline `src/` (packaged model files are taken from this checkout and verified by the
baseline detector's own pinned digests). The leakage scan of the first run is reused by every
later run through its fingerprint, so both systems are scored on the same eligible samples;
`paired_bootstrap.py` then compares them sample by sample. Outputs are aggregate counts only.
"""

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def baseline_tree(baseline_src: Path, work: Path, label: dict) -> Path:
    tree = work / "baseline-tree"
    if tree.exists():
        shutil.rmtree(tree)
    shutil.copytree(ROOT / "evaluation", tree / "evaluation",
                    ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copytree(baseline_src, tree / "src", ignore=shutil.ignore_patterns("__pycache__"))
    models = tree / "src" / "privacyguard" / "models"
    if not models.exists():
        shutil.copytree(ROOT / "src" / "privacyguard" / "models", models)
    (tree / "SOURCE.json").write_text(json.dumps(label, indent=2) + "\n", encoding="utf-8", newline="\n")
    return tree


def run(tree: Path, arguments: list[str]) -> None:
    command = [sys.executable, str(tree / "evaluation" / "real_data.py"), *arguments]
    print("$", " ".join(command[1:]), flush=True)
    # Without PYTHONPATH each tree imports its own src/ (real_data.py puts it first on sys.path).
    env = {key: value for key, value in os.environ.items() if key != "PYTHONPATH"}
    subprocess.run(command, cwd=tree, check=True, env={**env, "PYTHONHASHSEED": "0"})


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--baseline-src", type=Path, required=True, help="src/ folder of the baseline detector")
    parser.add_argument("--baseline-label", default="baseline", help="name of the baseline (e.g. detection.v10)")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--pipelines", nargs="+", choices=("detector", "document"), default=["detector"])
    parser.add_argument("--splits", nargs="+", choices=("test", "development", "reference"), default=["test"])
    argv = sys.argv[1:]
    split = argv.index("--") if "--" in argv else len(argv)
    args, extra = parser.parse_args(argv[:split]), argv[split + 1:]
    if any(flag in extra for flag in ("--output", "--split", "--pipeline", "--contamination", "--per-sample")):
        parser.error("--output, --split, --pipeline, --contamination and --per-sample are set by this script")
    args.output.mkdir(parents=True, exist_ok=True)
    current = json.loads((ROOT / "SOURCE.json").read_text(encoding="utf-8")) if (ROOT / "SOURCE.json").is_file() else {}
    label = {"role": f"{args.baseline_label} detector with the current evaluation harness",
             "baseline": json.loads((args.baseline_src.parent / "BASELINE.json").read_text(encoding="utf-8"))
             if (args.baseline_src.parent / "BASELINE.json").is_file() else {}, "harness": current}
    work = Path(tempfile.mkdtemp(prefix="privacyguard-before-after-"))
    try:
        trees = {"before": baseline_tree(args.baseline_src, work, label), "after": ROOT}
        contamination = args.output / "contamination"
        summary = {"baseline": label, "runs": []}
        for split_name in args.splits:
            for pipeline in args.pipelines:
                reports = {}
                for side, tree in trees.items():
                    out = args.output / f"{split_name}-{pipeline}-{side}.json"
                    run(tree, [*extra, "--split", split_name, "--pipeline", pipeline, "--per-sample",
                               "--contamination", str(contamination), "--output", str(out)])
                    reports[side] = out
                paired = args.output / f"{split_name}-{pipeline}-paired.json"
                subprocess.run([sys.executable, str(ROOT / "evaluation" / "paired_bootstrap.py"),
                                str(reports["before"]), str(reports["after"]), "--output", str(paired)], check=True)
                loaded = {side: json.loads(path.read_text(encoding="utf-8")) for side, path in reports.items()}
                scans = {side: report.get("leakage_scan", {}).get("fingerprint") for side, report in loaded.items()}
                if scans["before"] != scans["after"]:
                    raise SystemExit(f"{split_name}/{pipeline}: the two runs used different leakage decisions")
                summary["runs"].append({
                    "split": split_name, "pipeline": pipeline, "leakage_fingerprint": scans["after"],
                    "policies": {side: report["policy"] for side, report in loaded.items()},
                    "reports": {side: path.name for side, path in reports.items()}, "paired": paired.name})
        (args.output / "before-after.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8",
                                                      newline="\n")
    finally:
        shutil.rmtree(work, ignore_errors=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
