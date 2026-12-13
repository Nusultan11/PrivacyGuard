"""Kaggle driver for QR-15 calibration and Kazakh or English legal annotation."""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--acts", type=int, default=80)
    parser.add_argument("--stage", choices=("legal-person", "legal-person-v2", "kk-reserve", "en-legal"), default="legal-person")
    parser.add_argument("--profile", choices=("kazakh-gpu", "english-gpu"), default="kazakh-gpu")
    parser.add_argument("--view", choices=("unglue-v1",), default=None)
    parser.add_argument("--majority-fallback", action="store_true")
    parser.add_argument("--retries", type=int, choices=(2, 3), default=2)
    parser.add_argument("--inventory-only", action="store_true",
                        help="build the v2 selection on CPU and write aggregate counts only")
    args = parser.parse_args()
    expected = "english-gpu" if args.stage == "en-legal" else "kazakh-gpu"
    if args.profile != expected:
        parser.error(f"{args.stage} requires --profile {expected}")
    if args.stage == "kk-reserve" and (args.profile != "kazakh-gpu" or args.acts != 43 or args.inventory_only):
        parser.error("kk-reserve requires the full 43-act Kazakh evaluation run")
    if args.inventory_only:
        from collections import Counter

        sys.path.insert(0, str(ROOT / "evaluation"))
        sys.path.insert(0, str(ROOT / "src"))
        import annotate_run

        data_cache = Path("/kaggle/temp/datasets")
        data_cache.mkdir(parents=True, exist_ok=True)
        rows = (annotate_run.en_legal_inventory(data_cache, args.acts) if args.stage == "en-legal"
                else annotate_run.kk_legal_person_inventory_v2(data_cache, args.acts))
        args.out.mkdir(parents=True, exist_ok=True)
        summary = {"acts": len(rows), "sentences": sum(len(r["segments"]) for r in rows),
                   "by_domain": dict(Counter(r["domain"] for r in rows))}
        (args.out / "inventory-summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
        print(json.dumps(summary), flush=True)
        return
    options = [*(["--view", args.view] if args.view else []),
               *(["--majority-fallback"] if args.majority_fallback else []),
               *(["--retries", str(args.retries)] if args.retries != 2 else [])]
    out = args.out
    cal_out = out / "calibrate"
    rel_out = out / (args.stage if args.stage in {"kk-reserve", "en-legal"} else "legal-person")
    cache_dir = out / "private-cache"
    data_cache = Path("/kaggle/temp/datasets")
    data_cache.mkdir(parents=True, exist_ok=True)

    print(f"=== Step 1: {args.profile} calibration ===", flush=True)
    subprocess.run([
        sys.executable, str(ROOT / "evaluation" / "annotate_run.py"),
        "calibrate", "--profile", args.profile,
        "--out", str(cal_out),
        "--cache", str(cache_dir),
        "--data-cache", str(data_cache), *options,
    ], check=True)

    cal = json.loads((cal_out / "report.json").read_text(encoding="utf-8"))
    print("CALIBRATION RESULT:", json.dumps({
        "training_gate_passed": cal.get("training_gate_passed"),
        "incomplete": cal.get("counts", {}).get("incomplete_documents"),
        "workflow": {name: value.get("workflow") for name, value in cal.get("quality_against_human", {}).items()},
    }, indent=2), flush=True)
    if not cal.get("training_gate_passed"):
        raise SystemExit(f"{args.profile} calibration failed")

    print(f"=== Step 2: {args.profile} {args.stage} annotation ({args.acts} acts) ===", flush=True)
    subprocess.run([
        sys.executable, str(ROOT / "evaluation" / "annotate_run.py"),
        args.stage, "--profile", args.profile,
        "--legal-acts", str(args.acts),
        "--calibration", str(cal_out / "report.json"),
        "--out", str(rel_out),
        "--cache", str(cache_dir),
        "--data-cache", str(data_cache), *options,
    ], check=True)

    rel = json.loads((rel_out / "report.json").read_text(encoding="utf-8"))
    print(args.stage, "release", json.dumps(rel.get("release"), indent=2), flush=True)


if __name__ == "__main__":
    main()
