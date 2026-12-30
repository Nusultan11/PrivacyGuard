"""Reconcile actual draws, inspect abstentions and replay V27 with pinned weights."""
import json
import random
import sys
from collections import Counter, defaultdict
from pathlib import Path

import file_privacy as fp
import real_data
import v28 as v
from v28 import pv


def audit(root):
    v.verify()
    train, counts = v.select(True)
    dev, dev_counts = v.select(False)
    receipt = v.read(root/"train.json")
    v.require(counts == receipt["counts"], "COUNTS")
    train_hash = {v.digest(r["text"]) for r in train}
    v.require(len(train_hash) == len(train) and not any(v.digest(r["text"]) in train_hash for r in dev), "DUP")
    reg = {i["id"]: i for i in real_data.load_registry()["datasets"]}
    sources = {}
    for key in v.CORE+v.EXTRA+v.DEV:
        item = reg[key]
        real_data.check_admission(item)
        sources[key] = dict(sha256=item["sha256"], licence=item["licence"], domain=item["domain"],
                            language=item["language"], labels=item["labels"], aux=item.get("auxiliary_labels"),
                            evidence="E1" if item["annotation"]["human_verified"] else "E1-AI")
    unknown = Counter()
    with (v.DATA/"training.jsonl").open("rb") as stream:
        for row in map(json.loads, stream):
            if row["dataset"] == v.KK[2] and row.get("unknown"):
                unknown.update(rows=1, chars=len(row["text"]), regions=len(row["unknown"]),
                               uncertain=sum(b-a for a, b in row["unknown"]), known=len(row["spans"]))
                unknown.update(k for a, b, k in row["spans"])
    surfaces = defaultdict(set)
    for row in train:
        for a, b, k in row["spans"]:
            surfaces[row["text"][a:b].casefold()].add(k)
    ambiguity = defaultdict(Counter)
    for row in dev:
        for a, b, k in row["spans"]:
            types = surfaces.get(row["text"][a:b].casefold(), set())
            ambiguity[row["dataset"]].update({k: 1, k+"_seen": int(k in types),
                                               k+"_other": int(bool(types-{k}))})
    orders = {}
    hashes = [v.digest(json.dumps(r, sort_keys=True)) for r in train]
    lengths = [len(v.tokens(r["text"])) for r in train]
    for arm, keys in v.ARMS.items():
        indices = []
        for i, row in enumerate(train):
            k = row["dataset"]
            if k in keys:
                indices.extend([i]*({v.KK[1]: 2, v.KK[2]: 4}.get(k, 1)))
        random.Random(28).shuffle(indices)
        indices.sort(key=lengths.__getitem__)
        digests = []
        for epoch in range(6):
            offsets = list(range(0, len(indices), 64))
            random.Random(28+epoch).shuffle(offsets)
            digests.extend(hashes[i] for j in offsets for i in indices[j:j+64])
        meta = receipt["models"][arm]
        record = pv.require_parent_integrity(root/arm, allow_research=False)
        v.require(v.digest("".join(digests)) == meta["order"] == record["settings"]["order"] and
                  Counter(train[i]["dataset"] for i in indices) == meta["draws"], "REPLAY")
        orders[arm] = dict(rows_per_epoch=len(indices), distinct=len(set(indices)), sha256=meta["order"])
    result = dict(sources=sources, unknown_business=unknown, development=dev_counts, dev_sha256=fp.digest(dev),
                  ambiguous=sum(len(s) > 1 for s in surfaces.values()), surfaces=len(surfaces), overlap=ambiguity,
                  orders=orders, leakage=v.read(v.DATA/"prepare-receipt.json")["leakage_audit"])
    (root/"audit.json").write_text(json.dumps(result, sort_keys=True))
    print(unknown, orders["span"], result["ambiguous"], len(surfaces))


if __name__ == "__main__":
    audit(Path(sys.argv[1]))
