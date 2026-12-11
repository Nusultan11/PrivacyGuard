"""Run several `real_data.py` configurations in one research job and keep every report (QR-13).

    python evaluation/person_eval_job.py --out @OUT --config CONFIG.json [--cache DIR]

CONFIG.json is a list of {"name": str, "args": [real_data.py arguments without --output/--cache]}.
Each configuration writes `<name>.json` (aggregate counts only); a failed configuration is recorded
in `summary.json` and the next one still runs. The first run's leakage scan receipt in
`--contamination` is reused by every later run with the same fingerprint, so all systems are
scored on the same eligible samples.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PERSON = '{"PERSON":"PERSON"}'
COMMON = ["--language-mode", "mixed", "--pipeline", "document"]


def candidate(name: str, model: str, threshold: float, split: str = "development", union: bool = False) -> dict:
    """A PERSON-only candidate of any scope in place of every shipped PERSON route."""
    return {"name": name, "args": ["--split", split, *COMMON, "--ner", model, "--ner-labels", PERSON,
                                   "--ner-scope", "all", "--ner-threshold", str(threshold), "--ner-replace-person",
                                   *(["--ner-person-kazakh-union"] if union else [])]}


# Named configuration sets (the research bundle carries Python files only).
PRESETS = {
    # Trilingual candidate of the 2026-12-08 session, before any view or data change.
    "b1": lambda root: [
        candidate("m2-r050", f"{root}/export/int8-embeddings-per-row-latin-cyrillic", 0.5),
        candidate("m2-r070", f"{root}/export/int8-embeddings-per-row-latin-cyrillic", 0.7),
        candidate("m2-r085", f"{root}/export/int8-embeddings-per-row-latin-cyrillic", 0.85),
        candidate("m2-u070", f"{root}/export/int8-embeddings-per-row-latin-cyrillic", 0.7,
                  union=True),
        candidate("m2-r070-ref", f"{root}/export/int8-embeddings-per-row-latin-cyrillic",
                  0.7, split="reference"),
        candidate("m2-u070-ref", f"{root}/export/int8-embeddings-per-row-latin-cyrillic",
                  0.7, split="reference", union=True),
    ],
    # Best arm of the 2026-12-09 v5a study (unglue-v1 input view, no case augmentation).
    "v5a": lambda root: [
        candidate(f"v5a-r{int(t * 100):03d}", f"{root}/export/int8-embeddings-per-row-latin-cyrillic", t)
        for t in (0.6, 0.7, 0.8, 0.9)
    ] + [
        candidate("v5a-u070", f"{root}/export/int8-embeddings-per-row-latin-cyrillic", 0.7, union=True),
        candidate("v5a-r070-ref", f"{root}/export/int8-embeddings-per-row-latin-cyrillic", 0.7,
                  split="reference"),
        candidate("v5a-u070-ref", f"{root}/export/int8-embeddings-per-row-latin-cyrillic", 0.7,
                  split="reference", union=True),
    ],
    # Final 2026-12-11 candidate (v5c corpus, view arm): the threshold is chosen on development only.
    "v5c-dev": lambda root, threshold: [
        candidate(f"v5c-r{int(t * 100):03d}", f"{root}/export/int8-embeddings-per-row-latin-cyrillic", t)
        for t in (0.6, 0.7, 0.75, 0.8, 0.9)
    ],
    # One frozen run of the chosen threshold on test and reference parts, beside the shipped baseline.
    "v5c-test": lambda root, threshold: [
        {"name": "shipped-test", "args": ["--split", "test", *COMMON]},
        candidate(f"v5c-r{int(threshold * 100):03d}-test", f"{root}/export/int8-embeddings-per-row-latin-cyrillic",
                  threshold, split="test"),
        {"name": "shipped-ref", "args": ["--split", "reference", *COMMON]},
        candidate(f"v5c-r{int(threshold * 100):03d}-ref", f"{root}/export/int8-embeddings-per-row-latin-cyrillic",
                  threshold, split="reference"),
    ],
}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--config", help="JSON file or inline JSON list")
    parser.add_argument("--preset", choices=sorted(PRESETS))
    parser.add_argument("--threshold", type=float, default=0.7, help="v5c-test: threshold frozen on development")
    parser.add_argument("--inputs", default="/kaggle/input", help="mounted earlier job output folder (@IN/JOB)")
    parser.add_argument("--cache", default="/kaggle/temp/cache")
    args = parser.parse_args()
    if args.preset:
        preset = PRESETS[args.preset]
        configs = preset(args.inputs, args.threshold) if args.preset.startswith("v5c") else preset(args.inputs)
    else:
        raw = Path(args.config).read_text(encoding="utf-8") if Path(args.config).is_file() else args.config
        configs = json.loads(raw)
    args.out.mkdir(parents=True, exist_ok=True)
    contamination = args.out / "contamination"
    summary = {}
    for config in configs:
        name = config["name"]
        command = [sys.executable, str(ROOT / "evaluation" / "real_data.py"), *config["args"],
                   "--cache", args.cache, "--output", str(args.out / f"{name}.json")]
        if "--split" in config["args"] and config["args"][config["args"].index("--split") + 1] != "development":
            command += ["--contamination", str(contamination)]
        print(f"\n=== {name} ===\n{' '.join(command)}", flush=True)
        started = time.time()
        result = subprocess.run(command, cwd=ROOT)
        summary[name] = {"returncode": result.returncode, "seconds": round(time.time() - started, 1)}
        (args.out / "summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    return 0 if all(item["returncode"] == 0 for item in summary.values()) else 1


if __name__ == "__main__":
    raise SystemExit(main())
