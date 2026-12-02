"""Paired bootstrap of two detector systems scored on the same samples (QR-05, aggregate counts only).

    python evaluation/paired_bootstrap.py BASE.json CANDIDATE.json --output OUT.json

Both reports come from `real_data.py --per-sample` over the same parts; samples are matched by
position (the budgeted selection depends on the data only). For every part and category the
script resamples samples with replacement and reports 95 % bootstrap intervals for:
  - overlap precision, recall, F1, and fully protected rate (point + candidate-minus-base diff)
  - exact-span precision, recall, and F1 (when exact counts are present in per_sample)
  - document-level zero-leakage rate (when document indicators are present in per_sample)

Resamples where precision or recall has a zero denominator are omitted from that metric's CI
(with `valid_resamples` reported) instead of distorting differences by substituting 0.0.
"""

import argparse
import json
import random
from pathlib import Path


def _rates(rows) -> dict[str, float | None]:
    gold = sum(r[0] for r in rows)
    predicted = sum(r[1] for r in rows)
    found = sum(r[2] for r in rows)
    correct = sum(r[3] for r in rows)
    covered = sum(r[4] for r in rows)
    precision = correct / predicted if predicted else None
    recall = found / gold if gold else None
    if precision is not None and recall is not None:
        f1 = 2 * precision * recall / (precision + recall) if (precision + recall) else 0.0
    elif gold or predicted:
        f1 = 0.0
    else:
        f1 = None
    out: dict[str, float | None] = {
        "precision": precision,
        "recall": recall,
        "f1": f1,
        "protected_fully": covered / gold if gold else None,
    }
    if rows and len(rows[0]) >= 6:
        exact = sum(r[5] for r in rows)
        ep = exact / predicted if predicted else None
        er = exact / gold if gold else None
        if ep is not None and er is not None:
            ef1 = 2 * ep * er / (ep + er) if (ep + er) else 0.0
        elif gold or predicted:
            ef1 = 0.0
        else:
            ef1 = None
        out["exact_precision"] = ep
        out["exact_recall"] = er
        out["exact_f1"] = ef1
    if rows and len(rows[0]) >= 8:
        docs_with_gold = sum(r[6] for r in rows)
        docs_zero_leak = sum(r[7] for r in rows)
        out["document_zero_leakage"] = docs_zero_leak / docs_with_gold if docs_with_gold else None
    return out


def _ci(values: list[float]) -> list[float] | None:
    if not values:
        return None
    ordered = sorted(values)
    n = len(ordered)
    lo = ordered[int(0.025 * n)]
    hi = ordered[max(0, int(0.975 * n) - 1)]
    return [round(lo, 4), round(hi, 4)]


def compare(base_rows, candidate_rows, resamples: int, seed: int) -> dict:
    if len(base_rows) != len(candidate_rows) or [r[0] for r in base_rows] != [r[0] for r in candidate_rows]:
        raise ValueError("the two systems were not scored on the same samples")
    generator = random.Random(seed)
    size = len(base_rows)
    point_a, point_b = _rates(base_rows), _rates(candidate_rows)
    keys = list(point_a.keys())
    differences: dict[str, list[float]] = {key: [] for key in keys}
    cand_samples: dict[str, list[float]] = {key: [] for key in keys}
    for _ in range(resamples):
        picks = [generator.randrange(size) for _ in range(size)]
        a = _rates([base_rows[i] for i in picks])
        b = _rates([candidate_rows[i] for i in picks])
        for key in keys:
            if b[key] is not None:
                cand_samples[key].append(b[key])
            if a[key] is not None and b[key] is not None:
                differences[key].append(b[key] - a[key])
    result = {
        "samples": size,
        "gold": sum(r[0] for r in base_rows),
        "base": {k: (None if v is None else round(v, 4)) for k, v in point_a.items()},
        "candidate": {k: (None if v is None else round(v, 4)) for k, v in point_b.items()},
        "candidate_95ci": {k: _ci(v) for k, v in cand_samples.items()},
        "valid_diff_resamples": {k: len(v) for k, v in differences.items()},
    }
    for key, values in differences.items():
        result[f"{key}_difference_95ci"] = _ci(values)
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
    report = {
        "base": {"ner": base["ner"]},
        "candidate": {"ner": candidate["ner"]},
        "resamples": args.resamples,
        "seed": args.seed,
        "method": "paired bootstrap over scored samples; undefined zero-denominator resamples omitted",
        "parts": {},
    }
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
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
