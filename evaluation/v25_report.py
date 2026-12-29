"""Recompute R2 aggregates from private counts. No document rows leave storage."""
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

import annotation as a
import privacy_report as pr
from file_privacy import ROOT, DIAGNOSTICS, check, digest

ARMS = ("extend", "combined", "bridge")
FIRST_SHARDS = "c5dca035b553e4c81eadc2a78b91f2db9bb68aae98f2a9b8c3c355d3929a73b3"
FIRST_DRIVER = "acc239973a81b26dd5f445bb1a6d18dc3f925f027002a240df0498e85f27d30d"


def compare(rows, arm):
    cells = defaultdict(list)
    for r in rows:
        for k in ("base", arm):
            check(r[k]["status"] == "MEASURED", "UNMEASURED")
        for name in ("all", r["dataset"] + "/" + r["language"], "domain/" + r["domain"]):
            cells[name].append(dict(group=r["group"], rules=r["base"], shipped=r[arm]))
    result = {}
    for scope, group in cells.items():
        for label in ("ALL", "PERSON", "ORGANIZATION"):
            stats = pr.summarize(group, label, len(cells)*3)
            stats["base"] = stats.pop("rules")
            stats["candidate"] = stats.pop("shipped")
            stats.pop("required")
            if scope.startswith("domain/"):
                stats["paired"] = {k: stats["paired"][k] for k in ("base", "candidate")}
            result[scope + "/" + label] = stats
    return result


def paired(rows, bridge, trace, baseline):
    expected = [(k, n) for k in DIAGNOSTICS for n in range(16)]
    check([(r["dataset"], r["ordinal"]) for r in rows] == expected, "PANEL")
    for row, other in zip(rows, bridge["rows"], strict=True):
        check(all(row[k] == other[k] for k in ("dataset", "language", "domain", "ordinal", "group")), "PAIR")
        row["bridge"] = other["bridge"]
    initial = [r for r in rows if r["ordinal"] < 8]
    for row, t, b in zip(initial, trace["rows"], baseline["rows"], strict=True):
        check(row["base"] == t["base"] == b["shipped"] and row["group"] == t["group"] == b["group"],
              "BASELINE")


def main(folder, out):
    def read(name):
        return a.decode(a.read(folder / (name + ".json")))
    baseline, trace, bridge, load, recipe = map(read, ("baseline/counts", "trace", "bridge", "load", "recipe"))
    rows = [read(f"pair-{n:03}") for n in range(1, 49)]
    dev, context, serial = read("dev"), read("context"), read("load-serial")
    published = json.loads((ROOT / "docs/quality/ml/file-privacy-20261229/baseline.json").read_bytes())
    report = pr.report(baseline)
    for k in ("cells", "status", "sources", "inventory"):
        check(report[k] == published[k], "REPLAY_" + k)
    for run in (baseline, trace, bridge, load, dev, serial):
        for key in ("models", "package", "policy", "rule_inventory_sha256", "privacyguard"):
            check(run["build"][key] == published["build"][key], "PIN")
        check(run["build"]["runtime"] == bridge["build"]["runtime"], "RUNTIME")
    scripts = {p.name: a.digest(p.read_bytes()) for p in Path(__file__).parent.glob("v25*.py")}
    check(bridge["implementation"] == scripts["v25_bridge.py"], "IMPLEMENTATION")
    hashes = {k: digest(v) for k, v in zip(("baseline", "trace", "pairs", "bridge"), (baseline, trace, rows, bridge))}
    if hashes["pairs"] == FIRST_SHARDS:
        driver = FIRST_DRIVER
    else:
        summary = read("pairs")
        driver = summary["implementation"]
        check(driver == scripts["v25_run.py"] and summary["rows"] == rows
              and summary["build"] == bridge["build"], "UNVERIFIED_PAIRS")
    paired(rows, bridge, trace, baseline)
    result = dict(build=bridge["build"], scripts=scripts, private_sha256=hashes, sources=report["sources"],
                  method="R2 automatic installed TXT, fixed source order, paired group bootstrap PCG64 seed 0 B=2000",
                  command="python evaluation/v25_report.py PRIVATE OUT", qualification="NOT_EVALUATED",
                  historical_cells_equal=True, diagnosis=trace["stats"], context_sha256=digest(context),
                  pair_script_at_run=driver,
                  panels={})
    for key, selected in [("original", [r for r in rows if r["ordinal"] < 8]),
                          ("additional", [r for r in rows if r["ordinal"] >= 8]), ("pooled", rows)]:
        data = result["panels"][key] = {arm: compare(selected, arm) for arm in ARMS}
        data["restore"] = {arm: dict(Counter(r[arm]["restore"] for r in selected)) for arm in ("base", *ARMS)}
        for arm in ARMS:
            s = data[arm]["all/ALL"]
            print(key, arm, [(s[k]["full"], s[k]["leaking_documents"], s[k]["fp"]) for k in ("base","candidate")])
    out.mkdir(exist_ok=True)
    for name, obj in (("results", result), ("load", load), ("load-serial", serial),
                      ("recipe", recipe), ("dev", dev)):
        path = out / (name + ".json")
        if path.exists():
            check(a.decode(path.read_bytes()) == obj, "REPLAY")
        else:
            with path.open("xb") as f:
                f.write(a.encode(obj))


if __name__ == "__main__":
    main(Path(sys.argv[1]), Path(sys.argv[2]))
