"""Rebuild aggregate reports from pinned paired shards. Never publish source rows."""
import json
import sys
from collections import Counter
from pathlib import Path

import file_privacy as fp
import v25_report
import v28 as v
import v28_runtime as rt
from v28 import read, require

HISTORY = fp.ROOT/"docs/quality/ml/v27-20261230"


def compare(rows, arm):
    return v25_report.compare([dict(r, base=r[arm]) for r in rows], "candidate")


def paired(root):
    prior = read(HISTORY/"results.json")
    previous = root.parent/".pg-v27-20261230"
    rows, extension = [], []
    build = read(root/"file-00.json")["build"]
    for n in range(54):
        item = read(root/f"file-{n:02}.json")
        row = item["row"].copy()
        require((row["dataset"], row["ordinal"]) == (fp.DIAGNOSTICS[n//18], n % 18), "ORDER")
        require(item["build"] == build and item["weights"] == rt.PINS["int8"], "BUILD")
        for code, sha in item["code"].items():
            require(v.pv.file_sha256(Path(__file__).with_name(code)) == sha, "CODE")
        if n % 18 < 16:
            for arm in ("base", "bridge", "multi", "learned"):
                old = read(previous/f"{arm}-{len(rows):02}.json")
                require(old["row"] == item["row"] and old["build"] == prior["build"] and old["arm"] == arm, "PAIR")
                row[arm] = old["result"]
            rows.append(row)
        else:
            extension.append(row)
        row.update(item["results"])
        require(len({row[k]["counts"]["ALL"]["gold"] for k in
                     ("base", "multi", "learned", "candidate")}) == 1, "GOLD")
    require(fp.digest([{k: x for k, x in r.items() if k != "candidate"} for r in rows]) ==
            prior["paired_sha256"], "REPLAY")
    replay = v25_report.compare(rows, "learned")
    require(all(replay[k] == x for k, x in prior["panels"]["all"]["base"].items()), "V27")
    for arm in ("bridge", "multi"):
        require(v25_report.compare(rows, arm) ==
                read(HISTORY.parent/"v26-20261229/results.json")["panels"]["pooled"][arm], "V26")
    result = dict(build=build, sources=prior["sources"], paired_sha256=fp.digest(rows+extension),
                  replay=prior["paired_sha256"], qualification="NOT_EVALUATED", panels={})
    for name, panel in (("history", rows), ("extension", extension)):
        data = result["panels"][name] = {}
        for arm in ("base", "multi", "learned"):
            data[arm] = {k: x for k, x in compare(panel, arm).items() if k.startswith("all/") or
                         (arm == "base" and not k.startswith("domain/"))}
        data["restore"] = {a: dict(Counter(r[a]["restore"] for r in panel))
                           for a in ("base", "multi", "learned", "candidate")}
    return result


def publish(root, out):
    out.mkdir(exist_ok=True)
    audit = read(root/"audit.json")
    probes = read(root/"probes.json")
    installed = read(root/"installed.json")
    require(audit["dev_sha256"] == probes["inputs"] == installed["inputs"], "DEV_ORDER")
    old = read(HISTORY/"dev.json")
    for key in v.DEV[:5]:
        for k in ("base", "multi", "learned", "crf_joint", "crf_ends", "crf_bio", "crf_news"):
            for label, stats in installed["cells"][key]["arms"][k].items():
                cells = [c["counts"][k.removeprefix("crf_")][label] for name, c in old["cells"].items()
                         if name.split("/")[0] == key]
                for field in "gold predicted found exact full correct fp boundary miss wrong_type negative_fp".split():
                    require(stats.get(field, 0) == sum(c.get(field, 0) for c in cells), "V27_DEV:"+key+k+field)
    results = paired(root)
    results["scripts"] = {p.name: v.pv.file_sha256(p) for p in Path(__file__).parent.glob("v28*.py")}
    for key in ("train", "export", "audit", "probes", "installed", "load", "results"):
        obj = results if key == "results" else read(root/(key+".json"))
        path = out/(key+".json")
        if path.exists():
            require(read(path) == obj, "EXISTS")
        else:
            path.write_bytes(json.dumps(obj, ensure_ascii=False, sort_keys=True, allow_nan=False,
                                        separators=(",", ":")).encode()+b"\n")


if __name__ == "__main__":
    publish(*map(Path, sys.argv[1:]))
