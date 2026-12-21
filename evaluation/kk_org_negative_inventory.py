"""Mine unmatched frozen V6f proposals from complete human-labelled training rows."""

import argparse
import hashlib
import json
from collections import Counter
from pathlib import Path

import provenance
import real_data
from kk_org_fusion import ORG, encoder, extract, gold, overlap
from privacyguard.detection_ner import MODEL_SHA256


def inventory(corpus, output):
    _, corpus_sha256 = provenance.require_corpus_integrity(
        corpus, allow_research=False, require_files=("training.jsonl",)
    )
    candidates = []
    with (corpus / "training.jsonl").open(encoding="utf-8") as stream:
        for index, row in enumerate(map(json.loads, stream)):
            if row["dataset"] != "kaznerd-train":
                continue
            annotation = row["annotation"]
            if annotation["coverage"] != "complete" or annotation.get("human_verified") is not True:
                raise ValueError("KazNERD training supervision is incomplete")
            if row.get("unknown"):
                continue
            candidates.append((index, row))

    # V10/V11 mined the first 16,000 eligible rows. V6f has historical
    # KazNERD exposure. These predictions are deliberately in-sample.
    held = candidates[16000:]
    if not held:
        raise ValueError("no additional eligible KazNERD training rows")
    rows = [row for _, row in held]
    forecasts = extract(encoder(None, "V6f"), rows)
    counts = Counter()
    hard_negatives = []
    for (index, row), proposals in zip(held, forecasts, strict=True):
        expected = gold(row)
        counts["gold_organization"] += len(expected)
        counts["gold_organization_four_or_more_words"] += sum(
            len(row["text"][a:b].split()) >= 4 for a, b in expected
        )
        counts["proposals"] += len(proposals)
        for a, b, _ in proposals:
            if overlap((a, b), expected):
                counts["exact_proposals" if (a, b) in expected else "boundary_proposals"] += 1
                continue
            counts["hard_negatives"] += 1
            counts["hard_negatives_one_word"] += len(row["text"][a:b].split()) == 1
            counts["hard_negatives_overlapping_gold_person"] += overlap((a, b), gold(row, "PERSON"))
            counts["hard_negatives_overlapping_gold_location"] += overlap((a, b), gold(row, "LOCATION"))
            hard_negatives.append((index, a, b))

    private_index = {
        "corpus_provenance_sha256": corpus_sha256,
        "model_sha256": MODEL_SHA256,
        "category": ORG,
        "negative_spans": hard_negatives,
    }
    data = (json.dumps(private_index, separators=(",", ":")) + "\n").encode("utf-8")
    with output.open("xb") as stream:
        stream.write(data)
    return {
        "git": real_data.git_state(),
        "script_lf_sha256": hashlib.sha256(Path(__file__).read_bytes().replace(b"\r\n", b"\n")).hexdigest(),
        "corpus_provenance_sha256": corpus_sha256,
        "model_sha256": MODEL_SHA256,
        "dataset": "kaznerd-train",
        "model_exposure": "in-sample",
        "minimum_confidence": 0.70,
        "complete_training_rows": len(candidates),
        "excluded_training_prefix": 16000,
        "scanned_training_rows": len(held),
        "rows_with_hard_negatives": len({index for index, _, _ in hard_negatives}),
        "counts": dict(sorted(counts.items())),
        "private_index_sha256": hashlib.sha256(data).hexdigest(),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("corpus", type=Path)
    parser.add_argument("index", type=Path)
    args = parser.parse_args()
    output = args.index.resolve()
    if output.is_relative_to(Path(__file__).resolve().parents[1]):
        parser.error("keep the row-level index outside the repository")
    print(json.dumps(inventory(args.corpus, output), indent=2))


if __name__ == "__main__":
    main()
