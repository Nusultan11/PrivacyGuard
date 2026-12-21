"""Compare sequential multilingual and Kazakh supervision on development only."""

import argparse
import hashlib
import json
import os
from collections import Counter
from pathlib import Path

import provenance
import train_transformer as trainer
from kk_org_fusion import ORG


ROOT = Path(__file__).resolve().parents[1]
CORPUS = "0d6d960a1128d8e42fd2746c2318482601dc90c6c3d08922d8afdfef056c09e4"
PARENTS = {
    "v6f": "414183879c5a26dcb996916a8740866c85db7952cf77dcc817256ffb78a1f692",
    "historical": "7db8a1ee66e1b31d6591e5dbdfe11a9ab721102a7707874a036590f4a1840a69",
}
SOURCE_CAPS = {
    "factrueval-2016": 300,
    "ru-ai-complete-v3": 1200,
    "uner-en-ewt-train": 500,
    "tab-echr-train": 500,
    "cuad-contracts-ai-v1": 250,
    "enron-business-ai-v1": 250,
}
KK_CAPS = {"kaznerd-train": 6000, "kk-fresh-train-consensus-v2-20261218": 3000}
DEV = {"kaznerd-valid", "kk-fresh-dev-ai-20261217"}
MODEL = "intfloat/multilingual-e5-small@6"
PARAMS = {
    **trainer.DEFAULTS, "epochs": 1, "batch_size": 16, "gradient_accumulation": 2,
    "learning_rate": 2e-5, "freeze_embeddings": True, "hard_negative_weight": 1.5,
    "objective_threshold": .70, "objective_category": ORG,
}


def key(row):
    return hashlib.sha256(row["text"].encode("utf-8")).digest()


def sample(rows, caps):
    """Balance annotated positive and negative contexts, independently by source."""
    selected = []
    for dataset, count in caps.items():
        counts = Counter()
        for row in sorted((r for r in rows if r["dataset"] == dataset), key=key):
            positive = any(category == ORG for _, _, category in row["spans"])
            quota = count // 2 if positive else count - count // 2
            if counts[positive] < quota:
                selected.append(row)
                counts[positive] += 1
        if sum(counts.values()) != count:
            raise ValueError(f"insufficient balanced complete supervision: {dataset} {dict(counts)}")
    return selected


def fit_stage(args, name, parent, rows, dev, corpus, seed):
    output = args.output / name
    # The immutable V6f PyTorch record predates the V11 reserve. Its deployed ONNX
    # sibling has a refreshed audit, but that does not refresh this training artifact.
    source = provenance.require_parent_integrity(parent, allow_research=True)
    settings = {
        "model": MODEL, "view": args.view, "seed": seed, "params": PARAMS,
        "training_rows": dict(Counter(r["dataset"] for r in rows)),
        "development_rows": dict(Counter(r["dataset"] for r in dev)),
        "training_order_sha256": hashlib.sha256(b"".join(map(key, rows))).hexdigest(),
        "development_order_sha256": hashlib.sha256(b"".join(map(key, dev))).hexdigest(),
    }
    print(name, settings, flush=True)
    stats = trainer.fit(MODEL, trainer.view_rows(rows), trainer.view_rows(dev), PARAMS, seed,
                        out=output, init_checkpoint=parent)
    record = provenance.derive("continue", source=source, corpus=corpus, base_model=MODEL.split("@")[0],
                               settings=settings, unverified=[])
    provenance.stamp(output, record)
    trainer._write(output.with_suffix(".json"), {
        **settings, "parent_sha256": provenance.weights_digest(parent),
        "weights_sha256": provenance.weights_digest(output), "result": stats,
    })
    return output


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for option in ("corpus", "output", "v6f"):
        parser.add_argument("--" + option, required=True, type=Path)
    parser.add_argument("--historical", type=Path)
    parser.add_argument("--arm", choices=("multilingual", "control", "historical"), required=True)
    parser.add_argument("--seed", type=int, default=0)
    args = parser.parse_args()
    if args.output.resolve().is_relative_to(ROOT):
        raise ValueError("run outputs must be outside the repository")
    if args.arm == "historical" and not args.historical:
        parser.error("--historical is required for the historical arm")
    os.environ["HF_HUB_OFFLINE"] = "1"
    args.output = args.output / f"{args.arm}-{args.seed}"
    args.output.mkdir(parents=True, exist_ok=False)
    args.view = trainer.VIEW = "unglue-v1"
    corpus, digest = trainer._verify_corpus(args.corpus, include_partial=True)
    if digest != CORPUS:
        raise ValueError("unexpected V12 refreshed corpus")
    for identity in ("v6f", "historical"):
        path = getattr(args, identity)
        if path and provenance.weights_digest(path) != PARENTS[identity]:
            raise ValueError(f"unexpected parent: {identity}")
    training = trainer.read(args.corpus / "training.jsonl")
    complete = [r for r in training if r["annotation"]["coverage"] == "complete"]
    # Gold/known masks are retained. Partially annotated auxiliary sources are excluded.
    target = sample(complete, KK_CAPS)
    target_keys = set(map(key, target))
    other = [r for r in complete if key(r) not in target_keys]
    dev = [r for r in trainer.read(args.corpus / "development.jsonl")
           if r["dataset"] in DEV and not r.get("unknown")]
    dev = sample(dev, {dataset: 256 for dataset in sorted(DEV)})
    parent = args.v6f
    if args.arm == "multilingual":
        parent = fit_stage(args, "source", parent, sample(other, SOURCE_CAPS), dev, corpus, args.seed)
    elif args.arm == "control":
        caps = {"kaznerd-train": 2000, "kk-fresh-train-consensus-v2-20261218": 1000}
        parent = fit_stage(args, "source", parent, sample(other, caps), dev, corpus, args.seed)
    else:
        parent = args.historical
    fit_stage(args, "target", parent, target, dev, corpus, args.seed)


if __name__ == "__main__":
    main()
