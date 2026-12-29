"""Development-only typed regression on existing V24 prepared lines, no document claims."""
import argparse
import hashlib
import json
import tarfile
from collections import Counter, defaultdict
from pathlib import Path

import file_privacy as fp
import v26


def run(runtime, output):
    import annotation
    import real_data
    from privacyguard.storage import resolve_storage_root
    from privacyguard.detection import Detector
    from privacyguard.segments import Segment
    from v25_recipe import PIN
    from privacyguard.detection_ner import packaged_model
    build = fp.build(runtime)
    root = resolve_storage_root(None, repo_root=fp.ROOT)
    path = root / "datasets/processed/v24-unified-corpus-20261228.tar.gz"
    with path.open("rb") as f:
        fp.check(hashlib.file_digest(f, "sha256").hexdigest() == PIN, "ARCHIVE")
    with tarfile.open(path) as t:
        raw = t.extractfile("development.jsonl").read()
        meta = json.load(t.extractfile("prepare-receipt.json"))
        fp.check(hashlib.sha256(raw).hexdigest() == meta["development_jsonl_sha256"], "CORPUS")
    targets = {"kaznerd-valid", "ru-v24-dev-e1ai-20261228", "kk-v16-biz-dev-ai-20261222",
               "tab-echr-dev", "mapa-en-dev"}
    reg = {i["id"]: i for i in real_data.load_registry()["datasets"]}
    pools = defaultdict(list)
    for row in map(json.loads, raw.splitlines()):
        if row["dataset"] in targets and not row.get("unknown"):
            pools[row["dataset"]].append(row)
    detector = Detector()
    cells = {}
    multi = packaged_model()[1]._models[1]
    labels = {"PERSON", "ORGANIZATION"}
    for key in sorted(targets):
        item = reg[key]
        fp.check(item["role"] == "development" and item["sha256"] == meta["datasets"][key]["sha256"]
                 and item["annotation"]["coverage"] == "complete" and pools[key], "SCOPE")
        rows = sorted(pools[key], key=lambda r: hashlib.sha256(r["text"].encode()).digest())[:1024]
        for part, selected in (("replay", rows[:256]), ("next", rows[256:])):
            if not selected:
                continue
            cell = cells[key+"/"+part] = dict(lines=len(selected), language=item["language"], domain=item["domain"],
                                              sha256=item["sha256"], evidence="E1" if item["annotation"]["human_verified"]
                                              else "E1-AI", negative=0)
            segments = [Segment(str(i), r["text"]) for i, r in enumerate(selected)]
            detector.prefetch(segments)
            try:
                findings = [detector.detect(seg) for seg in segments]
            finally:
                detector.release()
            lines = [(seg.text, [(f.start, f.end, f.entity_type) for f in hits])
                     for seg, hits in zip(segments, findings, strict=True)]
            # No cross-line anchors. Isolated lines have no document identity.
            for arm in ("base", "late", "short"):
                stats = defaultdict(Counter)
                changes = ([[] for _ in lines] if arm == "base" else v26.propose(lines, arm, multi))
                for seg, row, hits, extra in zip(segments, selected, findings, changes, strict=True):
                    pred = [(0, f.start, f.end, f.entity_type) for f in v26.resolve(seg, hits, extra)]
                    gold = [(0, s, e, k) for s, e, k in row["spans"] if k in labels]
                    masks = [(i, s, e) for i, s, e, _ in pred]
                    counts = fp.score([seg.text], gold, pred, masks, [], labels)
                    if not counts[v26.ORG]["gold"]:
                        stats[v26.ORG]["negative_fp"] += counts[v26.ORG]["fp"]
                        cell["negative"] += arm == "base"
                    for k, c in counts.items():
                        stats[k].update({n: c[n] for n in ("gold", "predicted", "found", "correct", "exact", "fp", "full")})
                for c in stats.values():
                    for name, hit, denom in [("precision","correct","predicted"), ("recall","found","gold"),
                                             ("exact_precision","exact","predicted"), ("exact_recall","exact","gold")]:
                        c[name] = c[hit]/c[denom] if c[denom] else None
                    for prefix in ("", "exact_"):
                        p, r = c[prefix+"precision"] or 0, c[prefix+"recall"] or 0
                        c[prefix+"f1"] = 2*p*r/(p+r) if p+r else (0 if c["gold"] or c["predicted"] else None)
                cell[arm] = stats
            print(key, part, len(selected), [cell[k][v26.ORG]["exact"] for k in ("base","late","short")], flush=True)
    annotation.publish_local(output, annotation.encode(dict(
        build=build, archive=PIN, cells=cells, qualification="NOT_EVALUATED",
        method="V24 complete development lines by text SHA-256, isolated Detector, full means local union only",
        command="python evaluation/v26_dev.py RUNTIME PRIVATE_OUTPUT")))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("runtime", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    from confirmation import install
    install(args.runtime)
    run(args.runtime, args.output)
