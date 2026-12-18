"""Agreement of an AI-annotated release with a reference annotation of the same documents (QR-15).

Measures a calibrated AI workflow in the target domain against an R2 or human release of identical
documents: exact and overlap precision, recall and F1 per category, with uncertain regions of the AI
release reported apart (an AI mention never counts inside one; a reference mention fully inside one is
"masked", neither found nor missed). Aggregate counts only (QR-04).

    python evaluation/ai_domain_agreement.py --ai AI.jsonl --reference REF.jsonl --output RECEIPT.json
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "evaluation"))
import annotation  # noqa: E402
import real_data  # noqa: E402

CATEGORIES = ("PERSON", "ORGANIZATION")


def _rows(path: Path, release_format: str) -> dict:
    return {doc.document_id: doc for doc in annotation.release_rows(path.read_bytes(), release_format)}


def agreement(ai: dict, reference: dict) -> dict:
    if ai.keys() != reference.keys():
        raise SystemExit("the two releases must hold the same documents")
    counts: dict[str, Counter] = defaultdict(Counter)
    for key, ref in reference.items():
        doc = ai[key]
        if [s.text for s in doc.segments] != [s.text for s in ref.segments]:
            raise SystemExit("document text differs between the releases")
        unknown = defaultdict(list)
        for i, s, e in doc.uncertain:
            unknown[i].append((s, e))
        for cat in CATEGORIES:
            gold = [(i, s, e) for i, s, e, c, _ in ref.mentions if c == cat]
            pred = [(i, s, e) for i, s, e, c, _ in doc.mentions if c == cat]
            c = counts[cat]
            for i, s, e in gold:
                if any(us <= s and e <= ue for us, ue in unknown[i]):
                    c["gold_masked_uncertain"] += 1
                    continue
                c["gold"] += 1
                c["exact_found"] += (i, s, e) in pred
                c["overlap_found"] += any(j == i and ps < e and s < pe for j, ps, pe in pred)
            for i, s, e in pred:
                c["predicted"] += 1
                c["exact_correct"] += (i, s, e) in gold
                c["overlap_correct"] += any(j == i and gs < e and s < ge for j, gs, ge in gold)
    result = {}
    for cat, c in counts.items():
        def prf(hit_p, hit_r):
            p = hit_p / c["predicted"] if c["predicted"] else None
            r = hit_r / c["gold"] if c["gold"] else None
            return {"precision": real_data._round(p), "recall": real_data._round(r), "f1": real_data._round(real_data._f1(p, r)),
                    "wilson_95ci": {"precision": real_data.wilson(hit_p, c["predicted"]), "recall": real_data.wilson(hit_r, c["gold"])}}
        result[cat] = {"gold": c["gold"], "predicted": c["predicted"], "gold_masked_uncertain": c["gold_masked_uncertain"],
                       "exact": prf(c["exact_correct"], c["exact_found"]), "overlap": prf(c["overlap_correct"], c["overlap_found"])}
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ai", type=Path, nargs="+", required=True, help="AI release(s), e.g. raw and curated")
    parser.add_argument("--reference", type=Path, required=True)
    parser.add_argument("--reference-format", default=annotation.AGENT_FORMAT)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)
    reference = _rows(args.reference, args.reference_format)
    receipt = {"tool": "evaluation/ai_domain_agreement.py",
               "reference_sha256": hashlib.sha256(args.reference.read_bytes()).hexdigest(),
               "documents": len(reference), "releases": {}}
    for path in args.ai:
        receipt["releases"][path.name] = {"sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
                                          "by_category": agreement(_rows(path, annotation.AI_FORMAT), reference)}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(receipt, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(json.dumps(receipt, ensure_ascii=False)[:1500])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
