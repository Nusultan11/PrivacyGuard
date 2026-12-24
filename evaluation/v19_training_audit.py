"""Replay V19 row selection locally. This never fits a model or accesses protected parts."""

import argparse
import hashlib
import json
from collections import Counter
from pathlib import Path

import provenance
import v19_train


def audit(root: Path, recipe: str) -> dict:
    corpus = root / "corpus/corpus-v18"
    source = corpus / "training.jsonl"
    manifest = json.loads((corpus / "provenance.json").read_bytes())
    receipt = root / "runs" / (recipe + "-s0") / "train-receipt.json"
    run = json.loads(receipt.read_bytes())
    digest = provenance.file_sha256(source)
    if digest != manifest["files"][source.name] or run["recipe"] != recipe:
        raise ValueError("unmatched training file or recipe")
    spec = v19_train.RECIPES[recipe]
    with source.open(encoding="utf-8") as handle:
        rows = v19_train._sample_pool(
            (row for row in map(json.loads, handle) if row["annotation"]["coverage"] == "complete"),
            spec["complete"], target_cat=spec["objective_category"],
        )
    unique = len({v19_train._row_key(row) for row in rows})
    views = v19_train.trainer._uppercase_views(rows, spec["uppercase_prob"])
    rows.extend(views)
    order = hashlib.sha256(b"".join(map(v19_train._row_key, rows))).hexdigest()
    positive = sum(any(label == "ORGANIZATION" for _, _, label in row["spans"]) for row in rows)
    counts = Counter(row["dataset"] for row in rows)
    if (order != run["training_order_sha256"] or counts != run["training_rows_by_dataset"]
            or len(rows) != run["training_rows_total"] or positive != run["training_rows_org_positive"]):
        raise ValueError("training selection differs from the archived run")
    return {
        "recipe": recipe, "training_file_sha256": digest, "receipt_sha256": provenance.file_sha256(receipt),
        "training_order_sha256": order, "weights_sha256": run["weights_sha256"],
        "unique_source_texts": unique, "repeated_source_rows": len(rows) - len(views) - unique,
        "case_views": len(views), "total_rows": len(rows), "organization_positive_rows": positive,
        "unique_texts_including_views": len({v19_train._row_key(row) for row in rows}),
        "rows_by_dataset": counts,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    results = [audit(args.root, "v19-org-prec-" + arm) for arm in ("cont", "fresh")]
    args.output.write_text(json.dumps(results, indent=2) + "\n", encoding="utf-8", newline="\n")
