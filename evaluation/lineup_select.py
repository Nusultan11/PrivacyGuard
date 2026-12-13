"""Development selection of encoder arrangements (docs/quality/ml/consolidation-20261213/plan.json).

    python evaluation/lineup_select.py --shipped DEV/shipped.json --arm NAME=DEV/arm.json ... --output FILE
        [--require-org-gain factrueval-2016]

Each arm report comes from `real_data.py --split development --pipeline document` with `--ner-lineup`.
Applies the plan's `pass_if` rules against the shipped report on identical development parts and
writes aggregate rows only. Development evidence selects; it is never quality evidence (QR-03).
"""

import argparse
import json
import sys
from pathlib import Path

SOCIAL = {"btc-twitter", "wnut17-dev"}


def _parts(report: dict) -> dict:
    return {row["dataset"]: row for row in report["results"] if row.get("samples")}


def _leak(row: dict):
    return (row.get("document_privacy") or {}).get("document_leakage_rate")


def check(shipped: dict, arm: dict, require_gain: str | None = None) -> tuple[list[str], dict]:
    """Failures of one arm and its per-part ORGANIZATION summary."""
    failures, base, cand, rows = [], _parts(shipped), _parts(arm), {}
    for name, row in sorted(base.items()):
        other = cand.get(name)
        if other is None or other["samples"] != row["samples"]:
            failures.append(f"{name}/cohort")
            continue
        before, after = _leak(row), _leak(other)
        if before is not None and after is not None and after > before + 0.01:
            failures.append(f"{name}/document-leakage {before}->{after}")
        a, b = row["metrics"].get("PERSON"), other["metrics"].get("PERSON")
        if a and a["gold"]:
            for metric, x, y in (("overlap-f1", a["overlap"]["f1"], b["overlap"]["f1"]),
                                 ("protected", a["protected_fully"], b["protected_fully"])):
                if x is not None and (y or 0) < x - 0.005:
                    failures.append(f"{name}/PERSON/{metric} {x}->{y}")
        a, b = row["metrics"].get("ORGANIZATION"), other["metrics"].get("ORGANIZATION")
        if not a or not a["gold"]:
            continue
        rows[name] = {"gold": a["gold"], "predicted": [a["predicted"], b["predicted"]],
                      "overlap_precision": [a["overlap"]["precision"], b["overlap"]["precision"]],
                      "overlap_f1": [a["overlap"]["f1"], b["overlap"]["f1"]],
                      "exact_f1": [a["exact"]["f1"], b["exact"]["f1"]],
                      "protected_fully": [a["protected_fully"], b["protected_fully"]],
                      "document_leakage": [before, after]}
        if a["gold"] >= 30 and (b["protected_fully"] or 0) < a["protected_fully"] - 0.01:
            failures.append(f"{name}/ORGANIZATION/protected {a['protected_fully']}->{b['protected_fully']}")
        floor = min(0.80 if name in SOCIAL else 0.85, (a["overlap"]["precision"] or 0) - 0.01)
        if b["predicted"] >= 30 and (b["overlap"]["precision"] or 0) < floor:
            failures.append(f"{name}/ORGANIZATION/precision {b['overlap']['precision']} < {round(floor, 4)}")
    if require_gain:
        row = rows.get(require_gain)
        if row is None or not row["protected_fully"][1] > row["protected_fully"][0]:
            failures.append(f"{require_gain}/ORGANIZATION/no-gain")
    large = [r["protected_fully"][1] for r in rows.values() if r["gold"] >= 30]
    return failures, {"parts": rows, "mean_protected_fully": round(sum(large) / len(large), 4) if large else None}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--shipped", type=Path, required=True)
    parser.add_argument("--arm", action="append", default=[], metavar="NAME=REPORT")
    parser.add_argument("--passes", default="{}", help='JSON {arm: encoder passes per segment kind}')
    parser.add_argument("--require-org-gain", action="append", default=[], metavar="ARM=DATASET")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    shipped = json.loads(args.shipped.read_text(encoding="utf-8"))
    gains = dict(item.split("=", 1) for item in args.require_org_gain)
    out = {"plan": "docs/quality/ml/consolidation-20261213/plan.json", "shipped": args.shipped.name,
           "passes": json.loads(args.passes), "arms": {}}
    for item in args.arm:
        name, path = item.split("=", 1)
        report = json.loads(Path(path).read_text(encoding="utf-8"))
        failures, summary = check(shipped, report, gains.get(name))
        out["arms"][name] = {"report": Path(path).name, "ner": report.get("ner", {}).get("lineup"),
                             "pass": not failures, "failures": failures, **summary}
    args.output.write_text(json.dumps(out, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    for name, row in out["arms"].items():
        print(name, "PASS" if row["pass"] else "FAIL", row["mean_protected_fully"], row["failures"][:6])
    return 0


if __name__ == "__main__":
    sys.exit(main())
