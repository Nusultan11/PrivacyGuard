"""Development threshold grid for a transformer candidate composed beside the shipped models (QR-03).

    python evaluation/dev_sweep.py --candidate DIR --output DIR --grid PERSON=0.8,0.9/ORGANIZATION=0.9,0.95
        [--pipeline detector] [--labels JSON] [--scope JSON] -- REAL_DATA_ARGS ...
    python evaluation/dev_sweep.py --select DIR [--parity SHARE]

Runs `real_data.py --split development` once for the shipped detector and once per threshold
combination (development parts only: selection evidence, never quality evidence), and writes
`sweep.json` with every report name. `--select` applies the pre-registered rule of
docs/quality/ml/v6-20261202/qualification-plan.json to those reports and writes `selection.json`.
"""

import argparse
import itertools
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MULTI_LABELS = {"PERSON": "PERSON", "ORGANIZATION": "ORGANIZATION"}


def run(arguments: list[str]) -> None:
    command = [sys.executable, str(ROOT / "evaluation" / "real_data.py"), *arguments]
    print("$", " ".join(command[1:]), flush=True)
    subprocess.run(command, check=True)


SOCIAL = {"btc-twitter", "wnut17-dev"}


def _parts(report: dict) -> dict:
    return {row["dataset"]: row for row in report["results"] if row.get("samples")}


def check(shipped: dict, candidate: dict, parity: float | None) -> list[str]:
    """Failures of one candidate report against the shipped detector (plan `pass_if`)."""
    failures, base, cand = [], _parts(shipped), _parts(candidate)
    if parity is None or parity < 0.99:
        failures.append(f"onnx-parity {parity}")
    gained = False
    for name, row in sorted(base.items()):
        other = cand.get(name)
        if other is None or other["samples"] != row["samples"]:
            failures.append(f"{name}/cohort")
            continue
        leak = (row.get("document_privacy") or {}).get("document_leakage_rate")
        new_leak = (other.get("document_privacy") or {}).get("document_leakage_rate")
        if leak is not None and new_leak is not None and new_leak > leak + 0.01:
            failures.append(f"{name}/document-leakage {leak}->{new_leak}")
        if row["language"] == "kk":
            continue
        a, b = row["metrics"].get("PERSON"), other["metrics"].get("PERSON")
        if a and a["gold"]:
            for metric, before, after in (("overlap-f1", a["overlap"]["f1"], b["overlap"]["f1"]),
                                          ("protected", a["protected_fully"], b["protected_fully"])):
                if before is not None and (after or 0) < before - 0.01:
                    failures.append(f"{name}/PERSON/{metric} {before}->{after}")
        a, b = row["metrics"].get("ORGANIZATION"), other["metrics"].get("ORGANIZATION")
        if a and a["gold"]:
            floor = 0.80 if name in SOCIAL else 0.85
            if b["predicted"] >= 30 and (b["overlap"]["precision"] or 0) < floor:
                failures.append(f"{name}/ORGANIZATION/precision {b['overlap']['precision']}")
            gained |= (b["protected_fully"] or 0) > (a["protected_fully"] or 0)
    if not gained:
        failures.append("no-organization-protection-gain")
    return failures


def select(directory: Path, parity: float | None) -> dict:
    sweep = json.loads((directory / "sweep.json").read_text(encoding="utf-8"))
    load = lambda name: json.loads((directory / name).read_text(encoding="utf-8"))
    shipped = load(sweep["reports"]["shipped"])
    results = {key: check(shipped, load(name), parity) for key, name in sweep["reports"].items() if key != "shipped"}
    passing = [json.loads(key) for key, failures in results.items() if not failures]
    best = max(passing, key=lambda t: tuple(t[c] for c in sorted(t, reverse=True)), default=None)
    return {"purpose": "development selection (QR-03); never quality evidence", "pipeline": sweep["pipeline"],
            "parity": parity, "failures": results, "selected_thresholds": best,
            "rule": "docs/quality/ml/v6-20261202/qualification-plan.json development_selection"}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--candidate", required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--grid", required=True, help="CATEGORY=T,T/CATEGORY=T (no quotes, safe on every shell)")
    parser.add_argument("--labels", default=None, help="JSON label mapping (default: PERSON and ORGANIZATION)")
    parser.add_argument("--scope", default="non_kazakh")
    parser.add_argument("--pipeline", choices=("detector", "document"), default="detector")
    parser.add_argument("--replace-kazakh", action="store_true",
                        help="compose a Kazakh-scope candidate in place of the shipped Kazakh spaCy models")
    parser.add_argument("--replace-organization", action="store_true",
                        help="an ORGANIZATION-only candidate in place of the shipped multilingual organization model")
    argv = sys.argv[1:]
    if argv[:1] == ["--select"]:
        chooser = argparse.ArgumentParser()
        chooser.add_argument("--select", type=Path, required=True)
        chooser.add_argument("--parity", type=float, default=None, help="ONNX parity share of the candidate")
        options = chooser.parse_args(argv)
        result = select(options.select, options.parity)
        (options.select / "selection.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8",
                                                       newline="\n")
        print(json.dumps(result["selected_thresholds"]))
        return 0
    split = argv.index("--") if "--" in argv else len(argv)
    args, extra = parser.parse_args(argv[:split]), argv[split + 1:]
    if args.replace_kazakh and args.replace_organization:
        parser.error("--replace-kazakh and --replace-organization exclude each other")
    grid = {category: [float(v) for v in values.split(",")]
            for category, _, values in (part.partition("=") for part in args.grid.split("/"))}
    args.output.mkdir(parents=True, exist_ok=True)
    common = [*extra, "--split", "development", "--pipeline", args.pipeline]
    reports = {"shipped": "shipped.json"}
    run([*common, "--ner", "packaged", "--output", str(args.output / "shipped.json")])
    categories = sorted(grid)
    for values in itertools.product(*(grid[c] for c in categories)):
        thresholds = dict(zip(categories, values))
        name = "candidate-" + "-".join(f"{c[:3].lower()}{v}" for c, v in thresholds.items()) + ".json"
        mode = ("--ner-replace-kazakh" if args.replace_kazakh else
                "--ner-replace-organization" if args.replace_organization else "--ner-beside-packaged")
        run([*common, "--ner", args.candidate, mode,
             "--ner-labels", args.labels or json.dumps(MULTI_LABELS), "--ner-scope", args.scope, "--ner-threshold", json.dumps(thresholds),
             "--output", str(args.output / name)])
        reports[json.dumps(thresholds, sort_keys=True)] = name
    (args.output / "sweep.json").write_text(json.dumps({"pipeline": args.pipeline, "grid": grid,
                                                        "reports": reports}, indent=2) + "\n",
                                            encoding="utf-8", newline="\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
