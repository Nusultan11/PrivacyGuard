"""Kaggle CPU job: leakage-checked trilingual PERSON corpus preparation (`train_ner.py prepare`).

    python evaluation/person_multi_prep_job.py --out @OUT [--corpus NAME] [--datasets ID,...]
        [--budget kk=N en=N ru=N]

The default dataset list is the 2026-12-08 corpus; the PERSON cycle of 2026-12-09 passes its own.
Rows excluded by `contamination-scan.v3` and the preparation receipt are written by `prepare`.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
# btc-twitter (handles labelled as names) and kk-legalrag-distant-v2 (rule-projected spans) stay out.
DEFAULT_DATASETS = [
    "kaznerd-train", "kk-legal-ai-v1", "factrueval-2016", "ru-ai-complete-v1", "tab-echr-train",
    "mapa-en-train", "masc-3.0.0-train", "uner-en-ewt-train", "fewnerd-train", "wnut17-train",
    "opennyai-legal-train", "openlit-pushkin-a001", "ruslawod-09-business", "ruslawod-10", "ruslawod-11",
    "wikiner-ru-wp3", "wikiann-ru-train",
]


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--corpus", default="corpus-multi")
    parser.add_argument("--datasets", default=",".join(DEFAULT_DATASETS))
    parser.add_argument("--budget", nargs="*", default=["kk=25000", "en=60000", "ru=10000"])
    args = parser.parse_args()
    corpus_dir = args.out / args.corpus
    cache_dir = Path("/kaggle/temp/datasets")
    cache_dir.mkdir(parents=True, exist_ok=True)
    flags = [flag for ds in args.datasets.split(",") if ds.strip() for flag in ("--training-dataset", ds.strip())]
    subprocess.run([
        sys.executable, str(ROOT / "evaluation" / "train_ner.py"), "prepare",
        "--work", str(corpus_dir), "--cache", str(cache_dir), "--purpose", "deployment",
        "--jsonl-only", "--positive-auxiliary-only", "--training-budget", *args.budget, *flags,
    ], check=True)
    receipt = json.loads((corpus_dir / "prepare-receipt.json").read_text(encoding="utf-8"))
    print("PREPARE RECEIPT SUMMARY:", json.dumps({
        "purpose": receipt.get("purpose"),
        "excluded_document_leakage": receipt.get("excluded_document_leakage"),
        "datasets": {k: {kk: vv for kk, vv in v.items() if kk.endswith(("_samples", "_PERSON"))}
                     for k, v in receipt.get("datasets", {}).items()},
    }, indent=2), flush=True)


if __name__ == "__main__":
    main()
