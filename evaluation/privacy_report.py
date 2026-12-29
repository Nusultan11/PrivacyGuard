"""Replay paired local counts. Only the derived aggregate belongs in Git."""
import argparse
import math
from collections import Counter, defaultdict
from pathlib import Path

import annotation
import paired_bootstrap
from file_privacy import check, digest

FIELDS = "gold predicted found correct full exact positive clean".split()


def required_groups(comparisons, risk=.01):
    """One-sided exact zero-event design with familywise error <= 5%."""
    check(comparisons >= 1 and 0 < risk < 1, "INVALID_DESIGN")
    return math.ceil(math.log(.05 / comparisons) / math.log1p(-risk))


def validate(c):
    allowed = set(FIELDS + ("chars boundary wrong_type miss residual partial unmasked policy_gap "
                            "repeat_values inconsistent_coverage fp").split())
    check(set(FIELDS + ["chars", "fp"]) <= c.keys() <= allowed
          and all(type(n) is int and n >= 0 for n in c.values()),
          "INVALID_COUNT")
    g = c["gold"]
    check(c["positive"] == int(g > 0) and c["clean"] == int(g > 0 and g == c["full"])
          and c["correct"] + c["fp"] == c["predicted"]
          and c["full"] + c.get("partial", 0) + c.get("unmasked", 0) <= g
          and c.get("residual", 0) <= g - c["full"]
          and c["exact"] <= min(c["found"], c["correct"])
          and c["found"] + c.get("wrong_type", 0) + c.get("miss", 0) == g
          and c["exact"] + c.get("boundary", 0) == c["found"]
          and c["correct"] <= c["predicted"], "INVALID_COUNT")


def summarize(rows, category, comparisons):
    groups = defaultdict(lambda: [Counter(), Counter()])
    totals = [Counter(), Counter()]
    harmed = helped = positives = unsafe = improved = 0
    for row in rows:
        pair = [row[arm]["counts"][category] for arm in ("rules", "shipped")]
        for i, c in enumerate(pair):
            validate(c)
            groups[row["group"]][i].update(c)
            totals[i].update(c)
        check(all(pair[0][key] == pair[1][key] for key in ("gold", "chars")), "UNPAIRED")
        harmed += pair[0]["clean"] > pair[1]["clean"]
        helped += pair[0]["clean"] < pair[1]["clean"]
    samples = [[], []]
    for a, b in groups.values():
        positives += b["positive"] > 0
        unsafe += b["positive"] > b["clean"]
        improved += a["positive"] > a["clean"] and b["positive"] == b["clean"]
        for i, counts in enumerate((a, b)):
            samples[i].append([counts[k] for k in FIELDS])
    stats = paired_bootstrap.compare(*samples, 2000, 0)
    for c in totals:
        c["leaking_documents"] = c["positive"] - c["clean"]
        c["leak_rate"] = round(c["leaking_documents"] / c["positive"], 6) if c["positive"] else None
        c["fp_per_1k_chars"] = round(1000 * c["fp"] / c["chars"], 5) if c["chars"] else None
    return dict(groups=len(groups), positive_groups=positives, unsafe_groups=unsafe, improved_groups=improved,
                required=required_groups(comparisons), newly_leaking=harmed, newly_clean=helped,
                rules=dict(totals[0]), shipped=dict(totals[1]), paired=stats)


def report(record):
    from file_privacy import DIAGNOSTICS
    import real_data
    registry = {d["id"]: d for d in real_data.load_registry()["datasets"]}
    check(record["sources"] == {k: registry[k]["sha256"] for k in DIAGNOSTICS}, "SOURCE_MISMATCH")
    rows = record["rows"]
    check(rows and len({r["id"] for r in rows}) == len(rows)
          and Counter(r["dataset"] for r in rows) == {k: record["limit"] for k in DIAGNOSTICS}, "INVALID_PANEL")
    cells = defaultdict(list)
    status = {}
    for arm in ("rules", "shipped"):
        status[arm] = dict(Counter(r[arm]["status"] for r in rows))
        status[arm + "_restore"] = dict(Counter(r[arm].get("restore", "NOT_RUN") for r in rows))
    for r in rows:
        entry = registry[r["dataset"]]
        check(r["language"] == entry["language"] and r["domain"] in entry.get("domains", [entry["domain"]])
              and r["format"] == "txt" and r["evidence"] == "R2", "INVALID_PANEL")
        for arm in ("rules", "shipped"):
            check(r[arm]["status"] in {"MEASURED", "EXTRACTION_FAILED", "ANALYSIS_FAILED", "REVIEW_FAILED",
                                      "POLICY_FAILED", "RENDER_FAILED", "EXPORT_FAILED", "VERIFY_FAILED",
                                      "VERIFIED_FAILED"} and r[arm].get("restore") in {None, "NA", "PASS", "FAILED"},
                  "INVALID_STATUS")
        if any(r[arm]["status"] != "MEASURED" for arm in ("rules", "shipped")):
            continue
        check(r["rules"]["counts"].keys() == r["shipped"]["counts"].keys() ==
              {"PERSON", "ORGANIZATION", "ALL"}, "UNPAIRED")
        for label in r["rules"]["counts"]:
            for scope in ("overall", "dataset", "language", "format", "domain"):
                value = "*" if scope == "overall" else r[scope]
                cells["/".join((r["evidence"], scope, value, label))].append(r)
    return {**{k: record[k] for k in ("build", "sources", "inventory", "method", "command", "limit")},
            "counts_sha256": digest(record),
            "analysis_sha256": annotation.digest(Path(__file__).read_bytes()),
            "bootstrap_sha256": annotation.digest(Path(paired_bootstrap.__file__).read_bytes()),
            "status": status, "documents": len(rows), "qualification": "NOT_EVALUATED",
            "bootstrap": "PCG64 seed 0, 2000 paired source-group resamples; descriptive percentile CI",
            "cells": {k: summarize(v, k.split("/")[-1], len(cells)) for k, v in sorted(cells.items())}}


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("counts", type=Path)
    parser.add_argument("receipt", type=Path)
    args = parser.parse_args()
    data = report(annotation.decode(annotation.read(args.counts)))
    if args.receipt.exists():
        check(data == annotation.decode(args.receipt.read_bytes()), "REPLAY_MISMATCH")
        print("REPRODUCED")
    else:
        with args.receipt.open("xb") as stream:
            stream.write(annotation.encode(data))
