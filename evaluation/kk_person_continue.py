"""One controlled continuation from the verified v5c seed. No reference or test inference."""

import argparse
import json
import sys
from collections import Counter
from pathlib import Path

import provenance
from person_v5_train_job import MODEL, OBJECTIVE, PARAMS, REVISION, TT, run

PARENT = "6c9a755fc47baee8e3677156b225d77ef556f7ee493ff9427a29a9a07065d24c"
EXPANSION = "kk-legal-person-ai-v3"


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--data", type=Path, required=True)
    parser.add_argument("--checkpoint", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--arm", choices=["control", "expanded"], required=True)
    args = parser.parse_args()
    parent = provenance.require_parent_integrity(args.checkpoint, allow_research=False)
    if parent["artifact"]["sha256"] != PARENT:
        raise ValueError("Unexpected v5c parent")
    counts = Counter()
    with (args.data / "auxiliary.jsonl").open(encoding="utf-8") as stream:
        for line in stream:
            row = json.loads(line)
            if row["dataset"] != EXPANSION or row["annotation"]["coverage"] != "partial":
                raise ValueError("Ablation requires a single partial source")
            counts["segments"] += 1
            for start, end, label in row["spans"]:
                if not 0 <= start < end <= len(row["text"]):
                    raise ValueError("Invalid training offset")
                counts[label] += 1
    if not counts["PERSON"]:
        raise ValueError("No new names in the prepared corpus")
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "ablation.json").write_text(json.dumps({
        "available_auxiliary": counts, "arm": args.arm, "parent": PARENT,
        "corpus": provenance.file_sha256(args.data / "provenance.json")}, indent=2) + "\n", encoding="utf-8")
    params = {**PARAMS, "learning_rate": 8e-6, "epochs": 1}
    view = ["--view", "unglue-v1"]
    partial = ["--include-partial", "--partial-weight", "0.35"] if args.arm == "expanded" else []
    run([sys.executable, TT, "train", "--data", str(args.data), "--out", str(args.out / "train"),
         "--model", MODEL, "--revision", REVISION, "--params", json.dumps(params), "--seeds", "0",
         "--init-checkpoint", str(args.checkpoint), *view, *OBJECTIVE, *partial], args.arm)
    if args.arm == "expanded":
        export = args.out / "export"
        quant = "int8-embeddings-per-row-latin-cyrillic"
        run([sys.executable, TT, "export", "--data", str(args.data), "--out", str(export),
             "--checkpoint", str(args.out / "train/checkpoint-seed0"), "--quantization", quant,
             "--base-model", MODEL, *view], "export")
        run([sys.executable, TT, "parity", "--data", str(args.data), "--out", str(args.out / "parity"),
             "--checkpoint-dirs", str(export / quant), *view], "route parity")


if __name__ == "__main__":
    main()
