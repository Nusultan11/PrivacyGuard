"""Reconstruct V19 stabilization inventories from frozen private inputs, without using draft labels.

Run h7_annotate_v3.py on the inventories. Only calibrated releases enter the dataset register.
The old proposals stay archived and cannot be used for recognition evidence.
"""

import argparse
import hashlib
import json
from pathlib import Path

import annotation

STUDY = Path(__file__).resolve().parents[1] / "docs/quality/ml/v19-multilingual-20261223"


def inventory(root, key, expected):
    path = root / key / f"{key}.jsonl"
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != expected:
        raise ValueError("draft archive digest mismatch")
    docs = [json.loads(line)["document"] for line in data.splitlines()]
    payload = annotation.encode(dict(format=annotation.FORMAT, categories=["ORGANIZATION", "PERSON"],
                                     documents=docs))
    annotation.inventory(payload)
    for doc in docs:
        raw = path.parent / "raw" / doc["source_record"]
        if not raw.resolve().is_relative_to((path.parent / "raw").resolve()):
            raise ValueError("unexpected source path")
        content = raw.read_bytes()
        if (hashlib.sha256(content).hexdigest() != doc["source_sha256"]
                or content != ("\n".join(doc["segments"]) + "\n").encode()):
            raise ValueError("source identity mismatch")
    return payload


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    for name, record in json.loads((STUDY / "v19s-confirm-intake.json").read_bytes())["cohorts"].items():
        if not annotation.slug(name):
            raise ValueError("invalid cohort identifier")
        data = inventory(args.archive, name, record["release_sha256"])
        with (args.output / (name[:2] + "-inventory.json")).open("xb") as handle:
            handle.write(data)
