"""Paired bootstrap of two detector systems scored on the same samples (QR-05, aggregate counts only).

    python evaluation/paired_bootstrap.py BASE.json CANDIDATE.json --output OUT.json

Both reports come from `real_data.py --per-sample` over the same parts; samples are matched by
position (the budgeted selection depends on the data only). For every part and category the
script resamples samples with replacement and reports the 95 % interval of the candidate minus
base difference in overlap precision, recall, F1 and fully protected rate.
"""

import argparse
import json
import random
from pathlib import Path


def _rates(rows):
    gold = sum(r[0] for r in rows)
    predicted = sum(r[1] for r in rows)
    found, correct, covered = (sum(r[i] for r in rows) for i in (2, 3, 4))
    precision = correct / predicted if predicted else 0.0
    recall = found / gold if gold else 0.0
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    return {"precision": precision, "recall": recall, "f1": f1, "protected_fully": covered / gold if gold else 0.0}


def compare(base_rows, candidate_rows, resamples: int, seed: int) -> dict:
    if len(base_rows) != len(candidate_rows) or [r[0] for r in base_rows] != [r[0] for r in candidate_rows]:
        raise ValueError("the two systems were not scored on the same samples")
    generator = random.Random(seed)
    size = len(base_rows)
    differences = {key: [] for key in ("precision", "recall", "f1", "protected_fully")}
    for _ in range(resamples):
        picks = [generator.randrange(size) for _ in range(size)]
        a = _rates([base_rows[i] for i in picks])
        b = _rates([candidate_rows[i] for i in picks])
        for key in differences:
            differences[key].append(b[key] - a[key])
    point_a, point_b = _rates(base_rows), _rates(candidate_rows)
    result = {"samples": size, "gold": sum(r[0] for r in base_rows), "base": {k: round(v, 4) for k, v in point_a.items()},
              "candidate": {k: round(v, 4) for k, v in point_b.items()}}
    for key, values in differences.items():
        values.sort()
        result[f"{key}_difference_95ci"] = [round(values[int(0.025 * resamples)], 4), round(values[int(0.975 * resamples) - 1], 4)]
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("base", type=Path)
    parser.add_argument("candidate", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--resamples", type=int, default=2000)
    parser.add_argument("--seed", type=int, default=0)
    args = parser.parse_args()
    base, candidate = (json.loads(path.read_text(encoding="utf-8")) for path in (args.base, args.candidate))
    parts = {(r["dataset"], r["part"]): r for r in base["results"]}
    report = {"base": {"ner": base["ner"]}, "candidate": {"ner": candidate["ner"]}, "resamples": args.resamples,
              "seed": args.seed, "method": "paired bootstrap over scored samples; overlap match", "parts": {}}
    for result in candidate["results"]:
        other = parts.get((result["dataset"], result["part"]))
        if other is None:
            continue
        if ("scored_positions_sha256" in other or "scored_positions_sha256" in result) and any(
                other.get(key) != result.get(key) for key in
                ("sha256", "budget_samples", "scored_positions_sha256", "bootstrap_unit")):
            raise SystemExit("the two systems were not scored on the same frozen cohort")
        report["parts"][f"{result['dataset']}/{result['part']}"] = {
            category: compare(other["per_sample"][category], result["per_sample"][category], args.resamples, args.seed)
            for category in result["per_sample"] if any(r[0] or r[1] for r in result["per_sample"][category])}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
