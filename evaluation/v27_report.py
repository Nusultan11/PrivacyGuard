"""Aggregate paired V27 evidence without exporting private records."""
import json
import sys
from collections import Counter
from pathlib import Path

import annotation
import v25_report
from v27 import ORG, check, fp, sha


def read(path):
    return json.loads(path.read_bytes())


def metrics(counts):
    def ratio(a, b):
        return round(a/b, 6) if b else None

    gold, predicted = counts["gold"], counts["predicted"]
    counts["full_rate"] = ratio(counts["full"], gold)
    for prefix in ("", "exact_"):
        p = ratio(counts["exact" if prefix else "correct"], predicted)
        r = ratio(counts["exact" if prefix else "found"], gold)
        counts[prefix+"precision"] = p
        counts[prefix+"recall"] = r
        counts[prefix+"f1"] = (ratio(2*p*r, p+r) if p and r else
                               0 if gold or predicted else None)


def summarize(folder, out):
    train = read(folder/"train.json")
    dev = read(folder/"dev.json")
    build = dev["build"]
    historical = fp.ROOT / "docs/quality/ml/v26-20261229"
    prior = read(historical/"results.json")
    registry = read(fp.ROOT/"evaluation/datasets.json")
    check(prior["sources"] == {i["id"]: i["sha256"] for i in registry["datasets"]
                               if i["id"] in fp.DIAGNOSTICS}, "SOURCES")
    check(train["code"] == sha(Path(__file__).with_name("v27.py").read_bytes()), "TRAIN")
    check(dev["code"] == sha(Path(__file__).with_name("v27_eval.py").read_bytes()), "EVAL")
    for name, model in train["models"].items():
        check(sha((folder/(name+".crf")).read_bytes()) == model["sha256"], "MODEL")
    arms = ("base", "bridge", "multi", "learned")
    rows = []
    for n in range(48):
        items = [read(folder/f"{arm}-{n:02}.json") for arm in arms]
        row = items[0]["row"].copy()
        for arm, item in zip(arms, items, strict=True):
            check(item["arm"] == arm and item["row"] == items[0]["row"] and item["build"] == build, "PAIR")
            row[arm] = item["result"]
        check(items[-1]["code"]["weights"] == train["models"]["joint"]["sha256"], "WEIGHTS")
        rows.append(row)
    check([(r["dataset"], r["ordinal"]) for r in rows] ==
          [(key, i) for key in fp.DIAGNOSTICS for i in range(16)], "PANEL")
    for arm in ("bridge", "multi"):
        check(v25_report.compare(rows, arm) == prior["panels"]["pooled"][arm], "REPLAY")
    for arm in arms[:-1]:
        check(dict(Counter(r[arm]["restore"] for r in rows)) == prior["restore"][arm], "RESTORE")
    outside = [r for r in rows if r["base"]["counts"][ORG]["full"] == r["multi"]["counts"][ORG]["full"]]
    check(len(outside) == 45, "EXCLUSION")
    result = dict(build=build, sources=prior["sources"], qualification="NOT_EVALUATED",
                  command="python evaluation/v27_report.py P O",
                  method="R2 installed TXT. V25 source-group bootstrap PCG64 seed 0 B=2000. Exclude Multi gains separately.",
                  paired_sha256=fp.digest(rows), replay=["bridge", "multi"],
                  restore={a: dict(Counter(r[a]["restore"] for r in rows)) for a in arms}, panels={})
    for name, panel in (("all", rows), ("outside", outside)):
        cells = result["panels"][name] = {}
        for arm in arms[:-1]:
            stats = v25_report.compare([dict(r, base=r[arm]) for r in panel], "learned")
            cells[arm] = {k: v for k, v in stats.items() if k.startswith("all/") or
                          (name == "all" and arm == "base" and not k.startswith("domain/"))}
    kk = [r for r in rows if r["language"] == "kk"]
    check(len(kk) == 16, "KK_PANEL")
    for n, row in enumerate(kk):
        item = read(folder/f"ends-{n:02}.json")
        check(item["arm"] == "ends" and item["build"] == build and
              all(row[k] == v for k, v in item["row"].items()) and
              item["code"]["weights"] == train["models"]["ends"]["sha256"], "KK_PAIR")
        row["ends"] = item["result"]
    result["kk_restore"] = dict(Counter(r["ends"]["restore"] for r in kk))
    result["kk_ablation"] = {}
    for name, panel in (("all", kk), ("outside", [r for r in kk if r in outside])):
        stats = v25_report.compare(panel, "ends")
        result["kk_ablation"][name] = {k: v for k, v in stats.items() if k.startswith("all/")}
    for cell in dev["cells"].values():
        for counts in cell["counts"].values():
            # LOCATION is not an admitted target on these five development sources.
            counts.pop("LOCATION", None)
            for c in counts.values():
                metrics(c)
    load = read(folder/"load.json")
    check(load["weights"] == train["models"]["joint"]["sha256"], "LOAD")
    result["scripts"] = {p.name: sha(p.read_bytes()) for p in Path(__file__).parent.glob("v27*.py")}
    out.mkdir(exist_ok=True)
    for name, data in (("train", train), ("audit", read(folder/"audit.json")), ("dev", dev),
                       ("results", result), ("load", load)):
        check(data.get("build", build) == build, "BUILD")
        path = out/(name+".json")
        if path.exists():
            check(read(path) == data, "PUBLISHED")
        else:
            with path.open("xb") as stream:
                stream.write(annotation.encode(data))


if __name__ == "__main__":
    summarize(*map(Path, sys.argv[1:]))
