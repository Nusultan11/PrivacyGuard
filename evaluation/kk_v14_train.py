"""Train fresh deployable V14 Kazakh ORGANIZATION encoder candidates (QR-07, QR-13, QR-14).

Trains fresh from `intfloat/multilingual-e5-small@6` on a freshly prepared, leakage-checked
V14 corpus combining human-labeled `kaznerd-train`, the new calibrated 3-family LLM+pipeline
`kk-v14-train-ai-20261221` release (with `uncertain` regions masked `-100`), and controlled
domain supervision. Fresh initialization avoids stale inherited provenance from pre-V11
PyTorch checkpoints and yields clean deployable artifacts.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "evaluation"))

import provenance  # noqa: E402
import train_transformer as trainer  # noqa: E402

MODEL = "intfloat/multilingual-e5-small@6"
ORG = "ORGANIZATION"
DEV_DATASETS = ("kaznerd-valid", "kk-fresh-dev-ai-20261217")

ARMS = {
    "fresh-bal": {
        "caps": {
            "kaznerd-train": 30000,
            "kk-v14-train-ai-20261221": None,
            "kk-fresh-train-consensus-v2-20261218": 12000,
        },
        "repeats": {"kk-v14-train-ai-20261221": 4},
        "params": {
            **trainer.DEFAULTS,
            "epochs": 2,
            "batch_size": 16,
            "gradient_accumulation": 2,
            "learning_rate": 4e-5,
            "o_weight": 1.0,
            "org_weight": 1.6,
            "hard_negative_weight": 1.5,
            "objective_threshold": 0.70,
            "objective_category": ORG,
        },
    },
    "fresh-highprec-full": {
        "caps": {
            "kaznerd-train": None,  # ALL 72,071 complete human rows (full negative + LOCATION prior!)
            "kk-v14-train-ai-20261221": None,
            "kk-fresh-train-consensus-v2-20261218": 12000,
        },
        "repeats": {"kk-v14-train-ai-20261221": 4},
        "params": {
            **trainer.DEFAULTS,
            "epochs": 2,
            "batch_size": 16,
            "gradient_accumulation": 2,
            "learning_rate": 4e-5,
            "o_weight": 1.30,
            "org_weight": 1.0,
            "hard_negative_weight": 2.0,
            "objective_threshold": 0.70,
            "objective_category": ORG,
        },
    },
    "fresh-clean-full": {
        "caps": {
            "kaznerd-train": None,  # ALL 72,071 complete human rows, NO noisy consensus-v2
            "kk-v14-train-ai-20261221": None,
        },
        "repeats": {"kk-v14-train-ai-20261221": 5},
        "params": {
            **trainer.DEFAULTS,
            "epochs": 2,
            "batch_size": 16,
            "gradient_accumulation": 2,
            "learning_rate": 4e-5,
            "o_weight": 1.15,
            "org_weight": 1.15,
            "hard_negative_weight": 1.8,
            "objective_threshold": 0.70,
            "objective_category": ORG,
        },
    },
}


def _key(row: dict) -> bytes:
    return hashlib.sha256(row["text"].encode("utf-8")).digest()


def _select_rows(rows: list[dict], caps: dict[str, int | None], repeats: dict[str, int]) -> list[dict]:
    selected = []
    for ds, cap in caps.items():
        pool = sorted((r for r in rows if r["dataset"] == ds), key=_key)
        if not pool:
            raise ValueError(f"no training rows found for dataset {ds}")
        if cap is None or len(pool) <= cap:
            chosen = pool
        else:
            pos = [r for r in pool if any(c == ORG for _, _, c in r["spans"])]
            neg = [r for r in pool if not any(c == ORG for _, _, c in r["spans"])]
            pos_take = min(len(pos), cap // 2)
            neg_take = min(len(neg), cap - pos_take)
            if pos_take + neg_take < cap:
                rem = cap - (pos_take + neg_take)
                if len(pos) > pos_take:
                    pos_take += min(rem, len(pos) - pos_take)
                else:
                    neg_take += min(rem, len(neg) - neg_take)
            chosen = pos[:pos_take] + neg[:neg_take]
        rep = repeats.get(ds, 1)
        for _ in range(rep):
            selected.extend(chosen)
    return selected


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--corpus", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--arm", choices=tuple(ARMS), required=True)
    parser.add_argument("--seed", type=int, default=0)
    args = parser.parse_args()
    if args.output.resolve().is_relative_to(ROOT):
        raise ValueError("run outputs must be outside the repository")

    arm_cfg = ARMS[args.arm]
    out_dir = args.output / f"{args.arm}-s{args.seed}"
    ckpt_dir = out_dir / "checkpoint"
    out_dir.mkdir(parents=True, exist_ok=True)
    trainer.VIEW = "unglue-v1"

    corpus, corpus_digest = trainer._verify_corpus(args.corpus, include_partial=False)
    training_all = trainer.read(args.corpus / "training.jsonl")
    complete = [r for r in training_all if r["annotation"]["coverage"] == "complete"]
    train_rows = _select_rows(complete, arm_cfg["caps"], arm_cfg["repeats"])

    dev_all = [r for r in trainer.read(args.corpus / "development.jsonl")
               if r["dataset"] in DEV_DATASETS and r["annotation"]["coverage"] == "complete"
               and not r.get("unknown")]
    dev_rows = _select_rows(dev_all, {d: 512 for d in DEV_DATASETS}, {})

    settings = {
        "arm": args.arm,
        "model": MODEL,
        "view": "unglue-v1",
        "seed": args.seed,
        "corpus_sha256": corpus_digest,
        "params": arm_cfg["params"],
        "training_rows": dict(Counter(r["dataset"] for r in train_rows)),
        "development_rows": dict(Counter(r["dataset"] for r in dev_rows)),
        "training_order_sha256": hashlib.sha256(b"".join(map(_key, train_rows))).hexdigest(),
    }
    print(json.dumps(settings, indent=2), flush=True)

    stats = trainer.fit(
        MODEL,
        trainer.view_rows(train_rows),
        trainer.view_rows(dev_rows),
        arm_cfg["params"],
        args.seed,
        out=ckpt_dir,
    )
    record = provenance.derive(
        "train",
        source=None,
        corpus=corpus,
        base_model=MODEL.split("@")[0],
        settings=settings,
        unverified=[],
    )
    provenance.stamp(ckpt_dir, record)
    receipt = {
        **settings,
        "weights_sha256": provenance.weights_digest(ckpt_dir),
        "result": stats,
    }
    (out_dir / "train-receipt.json").write_text(
        json.dumps(receipt, ensure_ascii=False, indent=2) + "\n", encoding="utf-8",
    )
    print("TRAIN DONE:", json.dumps({"arm": args.arm, "weights_sha256": receipt["weights_sha256"]}, indent=2), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
