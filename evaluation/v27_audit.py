"""Replay effective draws and measure ambiguous training signals without publishing names."""
import hashlib
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

import annotation
from v27 import ORG, check, corpus, encode, sha, tokens


def audit(folder):
    train = json.loads((folder/"train.json").read_bytes())
    pools, _ = corpus("training")
    draws = []
    stats = defaultdict(Counter)
    kinds = defaultdict(set)
    for key, rows in pools.items():
        c = stats[key]
        for r in sorted(rows, key=lambda r: sha(r["text"].encode())):
            text = r["text"]
            if r.get("unknown"):
                c["unknown"] += 1
                continue
            ts = tokens(text)
            if not 1 <= len(ts) <= 128:
                c["length"] += 1
            elif encode(ts, r["spans"], True) is None:
                c["alignment"] += 1
            elif c["selected"] < 7000:
                c["selected"] += 1
                draws.append((sha(text.encode()), key, r))
                labels = {s[2] for s in r["spans"]}
                for k in ("PERSON", "LOCATION"):
                    c[k+"_without_org"] += k in labels and ORG not in labels
                for a, b, k in r["spans"]:
                    kinds[text[a:b].casefold()].add(k)
            else:
                c["cap"] += 1
        check(c["selected"] == train["sources"][key]["counts"]["used"], "COUNT")
    draws.sort(key=lambda x: x[:2])
    for model in train["models"].values():
        order = hashlib.sha256()
        for _, key, r in draws:
            if key in model["keys"]:
                order.update(json.dumps(r, sort_keys=True).encode()+b"\n")
        check(order.hexdigest() == model["order"], "ORDER")
    dev, _ = corpus("development")
    coverage = defaultdict(Counter)
    for key, rows in dev.items():
        rows = sorted((r for r in rows if not r.get("unknown")), key=lambda r: sha(r["text"].encode()))
        for i, r in enumerate(rows[:2048]):
            c = coverage[key+"/"+str(i//1024*1024)]
            ts = tokens(r["text"])
            for a, b, k in r["spans"]:
                if k == ORG:
                    c["gold"] += 1
                    c["seen_org"] += ORG in kinds.get(r["text"][a:b].casefold(), ())
                    c["unaligned"] += encode(ts, [(a, b, k)], True) is None
    annotation.publish_local(folder/"audit.json", annotation.encode(dict(
        sources=stats, dev=coverage, distinct_org=sum(ORG in v for v in kinds.values()),
        multi_type_org=sum(ORG in v and len(v)>1 for v in kinds.values()),
        distinct_lines=len({d for d, _, _ in draws}), draws=len(draws),
        command="python evaluation/v27_audit.py P", order_verified=True)))


if __name__ == "__main__":
    audit(Path(sys.argv[1]))
