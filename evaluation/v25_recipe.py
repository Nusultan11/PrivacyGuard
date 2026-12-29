"""Retrospective V24 Arm B replay, including augmentation. Never emit a training corpus."""
import hashlib
import json
import sys
import tarfile
from collections import Counter
from pathlib import Path

import annotation
import effective_recipe
import real_data
import v24_train as v
from file_privacy import ROOT, check, DIAGNOSTICS
from privacyguard.storage import resolve_storage_root, CloudStorage
from v25 import features, ORG

PIN = "6846837ec82bc479ac31419977d4c01b791e3456cf3d16b6e2cad1748a05f663"
CAP = "cap-us-court-ai-v2"


def cap(storage):
    entries = {i["id"]: i for i in real_data.load_registry()["datasets"]}
    loaded = []
    for key, role in [(CAP, "training"), (DIAGNOSTICS[0], "reference")]:
        item = entries[key]
        check(item["role"] == role, "ROLE")
        docs = real_data.registered_samples(item, real_data.fetch(item, None, storage=storage))
        loaded.append((item, docs, [role]*len(docs)))
    a, b = [d for _, d, _ in loaded]
    blocked = real_data.document_leakage(loaded)
    return dict(train=len(a), diagnostic=len(b), blocked_train=sum(k == CAP for k, *_ in blocked),
                collisions={key: sum(getattr(d, key) in {getattr(e, key) for e in b} for d in a)
                            for key in ("source_group", "source_record", "source_sha256")},
                sources={i["id"]: i["sha256"] for i, *_ in loaded})


def replay(root):
    record = ROOT / "docs/quality/ml/v24-multilingual-20261228/train-v24-arm-b.json"
    run = json.loads(record.read_bytes())
    cfg = v.RECIPES[run["recipe"]]
    path = root / "datasets/processed/v24-unified-corpus-20261228.tar.gz"
    with path.open("rb") as f:
        check(hashlib.file_digest(f, "sha256").hexdigest() == PIN, "ARCHIVE")
    sources, train = {}, []
    with tarfile.open(path) as archive:
        receipt = json.load(archive.extractfile("prepare-receipt.json"))
        check(CAP in receipt["training_datasets"], "RECIPE")
        for part, coverage in [("training", "complete"), ("auxiliary", "partial")]:
            raw = archive.extractfile(part + ".jsonl").read()
            check(hashlib.sha256(raw).hexdigest() == receipt[part + "_jsonl_sha256"], "CORPUS")
            spec = cfg[coverage]
            pool = [r for r in map(json.loads, raw.splitlines()) if r["dataset"] in spec]
            selected = v._sample_pool(pool, spec)
            missing = set(spec) - {r["dataset"] for r in pool}
            check(missing == ({CAP} if part == "training" else set()), "UNEXPECTED_SOURCES")
            # Reconstruct the historical omission only for auditing. Never fit this subset.
            present = {k: p for k, p in spec.items() if k not in missing}
            sources.update(effective_recipe.verify(pool, selected, present, coverage))
            train.extend(selected)
            del pool, raw, selected
    shapes = {}
    for r in train:
        if r["annotation"]["coverage"] != "complete":
            continue
        counts = shapes.setdefault(r["language"], Counter())
        labels = {k for _, _, k in r["spans"]}
        counts["loc_without_org"] += "LOCATION" in labels and ORG not in labels
        counts["org_without_loc"] += ORG in labels and "LOCATION" not in labels
        counts["masked"] += bool(r.get("unknown"))
        for a, b, k in r["spans"]:
            if k == ORG:
                counts["org"] += 1
                counts.update(name for name, flag in features(r["text"][a:b], r["text"]).items() if flag)
    aug = v.trainer._uppercase_views(train, run["uppercase_prob"])
    train.extend(aug)
    order = hashlib.sha256(b"".join(map(v._row_key, train))).hexdigest()
    check(order == run["training_order_sha256"] and len(train) == run["training_rows_total"]
          and Counter(r["dataset"] for r in train) == run["training_rows_by_dataset"], "ORDER")
    return dict(archive=PIN, source_recipe=cfg, receipt=hashlib.sha256(record.read_bytes()).hexdigest(),
                order=order, draws=len(train), uppercase=Counter(r["dataset"] for r in aug),
                windows_reported=run["result"]["train_windows"], sources=sources, shapes=shapes,
                fit_reconstructed=effective_recipe.fingerprint(v.trainer.view_rows(train, run["view"])),
                cap=cap(CloudStorage(root)), qualification="NOT_EVALUATED", training=False,
                command="python evaluation/v25_recipe.py PRIVATE_OUTPUT")


if __name__ == "__main__":
    result = replay(resolve_storage_root(None, repo_root=ROOT))
    annotation.publish_local(Path(sys.argv[1]), annotation.encode(result))
    print(result["cap"], result["shapes"])
