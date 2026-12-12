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
from pathlib import Path

import numpy as np


def _rates(totals):
    """One last axis of integer counts, one rate per resample. NaN represents no support."""
    def divide(a, b):
        return np.divide(a, b, out=np.full_like(b, np.nan, dtype=float), where=b != 0)

    gold, predicted, found, correct, covered, *extra = totals.T
    precision = divide(correct, predicted)
    recall = divide(found, gold)
    f1 = divide(2 * precision * recall, precision + recall)
    out = {
        "precision": precision,
        "recall": recall,
        "f1": np.where((gold > 0) | (predicted > 0), np.nan_to_num(f1), np.nan),
        "protected_fully": divide(covered, gold),
    }
    if extra:
        exact = extra[0]
        out.update(exact_precision=divide(exact, predicted), exact_recall=divide(exact, gold),
                   exact_f1=divide(2.0 * exact, gold.astype(float) + predicted))
    if len(extra) == 3:
        out["document_zero_leakage"] = divide(extra[2], extra[1])
    return out


def _ci(values):
    valid = values[np.isfinite(values)]
    if not valid.size:
        return None
    return [round(float(x), 4) for x in np.quantile(valid, [0.025, 0.975], method="linear")]


def _counts(rows):
    data = np.asarray(rows)
    if (data.ndim != 2 or not len(data) or data.shape[1] not in (5, 6, 8)
            or data.dtype.kind not in "iu" or data.min() < 0
            or int(data.max()) > np.iinfo(np.int64).max // len(data)):
        raise ValueError("invalid per-sample counts")
    data = data.astype(np.int64, copy=False)
    g, p, found, correct, covered, *extra = data.T
    if (np.any(found > g) or np.any(correct > p) or np.any(covered > g)
            or (extra and np.any(extra[0] > np.minimum(found, correct)))
            or (len(extra) == 3 and (np.any(extra[2] > extra[1]) or np.any(extra[1] > g)))):
        raise ValueError("inconsistent per-sample counts")
    return data


def compare(base_rows, candidate_rows, resamples: int, seed: int) -> dict:
    if resamples <= 0:
        raise ValueError("resamples must be positive")
    base, candidate = _counts(base_rows), _counts(candidate_rows)
    if (base.shape != candidate.shape or not np.array_equal(base[:, 0], candidate[:, 0])
            or (base.shape[1] == 8 and not np.array_equal(base[:, 6], candidate[:, 6]))):
        raise ValueError("the two systems were not scored on the same samples")
    size, columns = base.shape
    # The same index vector selects both systems. Bound the gather to about 16 MiB
    # even when a single corpus contains hundreds of thousands of source groups.
    rng = np.random.Generator(np.random.PCG64(seed))
    totals = np.zeros((2, resamples + 1, columns), dtype=np.int64)
    for target, rows in zip(totals, (base, candidate)):
        target[0] = rows.sum(axis=0)
    limit = 2**21 // (columns + 1)
    batch = max(1, limit // size)
    for start in range(1, resamples + 1, batch):
        n = min(batch, resamples + 1 - start)
        for offset in range(0, size, limit):
            picks = rng.integers(size, size=(n, min(limit, size - offset)))
            for target, rows in zip(totals, (base, candidate)):
                target[start:start + n] += rows[picks].sum(axis=1)
    a, b = map(_rates, totals)

    def point(rates):
        return {k: round(float(v[0]), 4) if np.isfinite(v[0]) else None for k, v in rates.items()}

    diff = {k: b[k][1:] - a[k][1:] for k in a}
    return {
        "samples": size, "gold": int(totals[0, 0, 0]),
        "base": point(a), "candidate": point(b),
        "candidate_95ci": {k: _ci(v[1:]) for k, v in b.items()},
        "valid_candidate_resamples": {k: int(np.isfinite(v[1:]).sum()) for k, v in b.items()},
        "valid_diff_resamples": {k: int(np.isfinite(v).sum()) for k, v in diff.items()},
        **{f"{key}_difference_95ci": _ci(values) for key, values in diff.items()},
    }


def _parts(report):
    results = report["results"]
    parts = {(r["dataset"], r["part"]): r for r in results}
    if not parts or len(parts) != len(results):
        raise ValueError("empty or duplicate scored parts")
    return parts


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("base", type=Path)
    parser.add_argument("candidate", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--resamples", type=int, default=2000)
    parser.add_argument("--seed", type=int, default=0)
    args = parser.parse_args()
    base, candidate = (json.loads(path.read_text(encoding="utf-8")) for path in (args.base, args.candidate))
    parts = _parts(base)
    if parts.keys() != _parts(candidate).keys() or args.resamples <= 0:
        parser.error("matching nonempty parts and positive resamples are required")
    report = {
        "base": {"ner": base["ner"]},
        "candidate": {"ner": candidate["ner"]},
        "resamples": args.resamples,
        "seed": args.seed,
        "method": "paired PCG64 bootstrap over scored units, linear percentile CI, undefined rates omitted",
        "numpy": np.__version__,
        "parts": {},
    }
    for result in candidate["results"]:
        other = parts[result["dataset"], result["part"]]
        if (not result.get("scored_positions_sha256") or not result.get("sha256")
                or other["per_sample"].keys() != result["per_sample"].keys()
                or any(other.get(key) != result.get(key) for key in (
                    "sha256", "budget_samples", "scored_positions_sha256", "bootstrap_unit",
                    "document_counts", "language_mode", "pipeline", "independence"))):
            raise SystemExit("the two systems were not scored on the same frozen cohort")
        report["parts"][f"{result['dataset']}/{result['part']}"] = {
            category: compare(other["per_sample"][category], result["per_sample"][category], args.resamples, args.seed)
            for category in result["per_sample"]
            if any(r[0] or r[1] for side in (other, result) for r in side["per_sample"][category])}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
