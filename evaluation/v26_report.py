"""Recompute installed R2 comparisons without publishing per-document results."""
import sys
from collections import Counter, defaultdict
from pathlib import Path

import annotation
import v25_report
from v25 import ORG, check, fp

ARMS = ("base", "bridge", "joint", "without_names", "multi")


def read(path):
    return annotation.decode(annotation.read(path))


def main(folder, old, out):
    historical = annotation.decode((fp.ROOT / "docs/quality/ml/v25-20261229/results.json").read_bytes())
    registry = annotation.decode((fp.ROOT / "evaluation/datasets.json").read_bytes())
    check(historical["sources"] == {r["id"]: r["sha256"] for r in registry["datasets"]
                                    if r["id"] in fp.DIAGNOSTICS}, "SOURCES")
    reference = [read(old / f"pair-{n:03}.json") for n in range(1, 49)]
    bridge = read(old / "bridge.json")
    for name, obj in (("pairs", reference), ("bridge", bridge)):
        check(fp.digest(obj) == historical["private_sha256"][name], "HISTORY")
    build = read(folder / "base-00.json")["build"]
    hashes = {p.stem: fp.hashlib.sha256(p.read_bytes()).hexdigest()
              for p in Path(__file__).parent.glob("v2[56]*.py")}
    rows, records = [], []
    diagnostics = defaultdict(lambda: defaultdict(Counter))
    for n, (prior, b) in enumerate(zip(reference, bridge["rows"], strict=True)):
        identity = {k: prior[k] for k in ("dataset", "language", "domain", "ordinal", "group")}
        row = identity.copy()
        check(all(row[k] == b[k] for k in row), "HISTORY_PAIR")
        for arm in ARMS:
            item = read(folder / f"{arm}-{n:02}.json")
            check(item["row"] == identity
                  and item["arm"] == arm and item["build"] == build, "PAIR")
            check(all(hashes[k] == v for k, v in item["code"].items()), "CODE")
            records.append(item)
            row[arm] = item["result"]
            stats = diagnostics[row["language"]]
            if arm == "without_names":
                for key, counts in item["stats"].items():
                    if key in ARMS:
                        check(all(row[key]["counts"][ORG][k] == counts[k]
                                  for k in ("gold", "predicted", "correct", "exact", "fp", "found")), "SHADOW")
                    stats["local_"+key].update(counts)
            else:
                stats[arm].update(item["stats"])
        check(row["base"] == prior["base"] and row["bridge"] == b["bridge"], "REPLAY")
        for arm in ARMS[1:]:
            c = diagnostics[row["language"]]["transitions_"+arm]
            c["changed"] += row[arm] != row["base"]
            for k in ("full", "exact", "fp"):
                delta = row[arm]["counts"][ORG][k] - row["base"]["counts"][ORG][k]
                c[k+"_gain"] += max(0, delta)
                c[k+"_loss"] += max(0, -delta)
        rows.append(row)
    result = dict(build=build, scripts=hashes, sources=historical["sources"], paired_sha256=fp.digest(records),
                  method="R2 automatic installed TXT, 16 per source, source-group bootstrap PCG64 seed 0 B=2000",
                  command="python evaluation/v26_report.py PRIVATE V25_PRIVATE OUT",
                  qualification="NOT_EVALUATED", historical_rows_equal=True, diagnostics=diagnostics,
                  restore={a: dict(Counter(r[a]["restore"] for r in rows)) for a in ARMS}, panels={})
    for name, group in (("pooled", rows), ("original", [r for r in rows if r["ordinal"] < 8]),
                        ("additional", [r for r in rows if r["ordinal"] >= 8])):
        cells = result["panels"][name] = {}
        for arm in ARMS[1:]:
            data = v25_report.compare(group, arm)
            if arm == "bridge":
                check(data == historical["panels"][name][arm], "HISTORICAL_CELLS")
            cells[arm] = data if name == "pooled" else {k: v for k, v in data.items() if k.startswith("all/")}
        if name == "pooled":
            for arm in ("joint", "multi"):
                cells[arm+"_vs_bridge"] = v25_report.compare([dict(r, base=r["bridge"]) for r in rows], arm)
            cells["joint_vs_disabled"] = v25_report.compare([dict(r, base=r["without_names"]) for r in rows], "joint")
    out.mkdir(exist_ok=True)
    for name in ("results", "dev", "multi-dev", "parity", "load"):
        obj = result if name == "results" else read(folder / (name + ".json"))
        check(obj["build"] == build, "BUILD")
        path = out / (name+".json")
        if path.exists():
            check(annotation.decode(path.read_bytes()) == obj, "REPLAY")
        else:
            with path.open("xb") as stream:
                stream.write(annotation.encode(obj))


if __name__ == "__main__":
    main(*map(Path, sys.argv[1:]))
