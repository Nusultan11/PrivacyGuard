"""Blind capability check of a direct single-agent (R2) annotator on an admitted human-labelled part (QR-15).

    python evaluation/agent_validation.py sheet --dataset ID [--part ROLE] --sample N --seed SEED --out DIR
    python evaluation/agent_validation.py score --dataset ID [--part ROLE] --sample N --seed SEED \
        --annotations FILE.tsv --labels JSON --output RECEIPT.json

`sheet` writes `blind-sheet.txt` (one numbered line per sampled sentence, text only) for the agent; the
sample is the first N parsed samples ranked by a seeded SHA-256 of their normalized text, so it does not
depend on labels. `score` reads the agent's TSV (`line<TAB>CATEGORY<TAB>exact surface[<TAB>n]`: every occurrence of
the surface on that line, or only its n-th) and writes an aggregate-only receipt: exact and overlap precision,
recall and F1 with Wilson 95 % intervals per category. No text or surface enters the receipt (QR-04).
"""

import argparse
import hashlib
import json
import os
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "evaluation"))
import real_data  # noqa: E402


def sampled(dataset: str, part: str | None, size: int, seed: str, cache: Path | None, *, kk_heads=False):
    registry = real_data.load_registry()
    item = next(entry for entry in registry["datasets"] if entry["id"] == dataset)
    data = real_data.fetch(item, cache)
    samples = [s for s in real_data.dataset_samples(item, data, part) if s[1] is not None]
    if kk_heads:
        if dataset != "kaznerd-valid":
            raise ValueError("head-enriched calibration is development-only")
        samples = [s for s in samples if real_data.embedded_organization(s[0])]
    ranked = sorted(samples, key=lambda s: hashlib.sha256(f"{seed}:{real_data.normalized(s[0])}".encode()).hexdigest())
    return item, ranked[:size]


def marks(path: Path, texts: list[str]) -> list[tuple[int, int, int, str]]:
    found = []
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip() or line.startswith("#"):
            continue
        index, category, surface, *occurrence = line.split("\t")
        index, wanted = int(index), int(occurrence[0]) if occurrence else None
        text, start, hits = texts[index], 0, 0
        while (position := text.find(surface, start)) >= 0:
            hits += 1
            if wanted is None or wanted == hits:
                found.append((index, position, position + len(surface), category))
            start = position + len(surface)
        if not hits or (wanted is not None and wanted > hits):
            raise SystemExit(f"annotation line {number}: surface not found on its sheet line")
    return sorted(set(found))


def score(gold, predicted, category):
    truth = {(i, s, e) for i, s, e, c in gold if c == category}
    guess = {(i, s, e) for i, s, e, c in predicted if c == category}
    exact = len(truth & guess)
    found = sum(1 for i, s, e in truth if any(j == i and ps < e and s < pe for j, ps, pe in guess))
    correct = sum(1 for j, ps, pe in guess if any(i == j and ps < e and s < pe for i, s, e in truth))
    wider = sum(1 for j, ps, pe in guess if (j, ps, pe) not in truth and any(
        i == j and ps <= s and e <= pe for i, s, e in truth))
    narrower = sum(1 for j, ps, pe in guess if (j, ps, pe) not in truth and any(
        i == j and s <= ps and pe <= e for i, s, e in truth))

    def prf(hit_p, hit_r):
        p = hit_p / len(guess) if guess else None
        r = hit_r / len(truth) if truth else None
        return {"precision": real_data._round(p), "recall": real_data._round(r), "f1": real_data._round(real_data._f1(p, r)),
                "wilson_95ci": {"precision": real_data.wilson(hit_p, len(guess)), "recall": real_data.wilson(hit_r, len(truth))}}

    return {"gold": len(truth), "predicted": len(guess), "exact": prf(exact, exact), "overlap": prf(correct, found),
            "boundary": {"prediction_wider": wider, "prediction_narrower": narrower}}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("action", choices=("sheet", "score"))
    parser.add_argument("--dataset", required=True)
    parser.add_argument("--part")
    parser.add_argument("--sample", type=int, required=True)
    parser.add_argument("--seed", required=True)
    parser.add_argument("--kk-heads", action="store_true", help="KazNERD validation with organization cues")
    parser.add_argument("--cache", type=Path,
                        default=Path(os.environ.get("LOCALAPPDATA", Path.home())) / "PrivacyGuard" / "cache" / "datasets")
    parser.add_argument("--out", type=Path)
    parser.add_argument("--annotations", type=Path)
    parser.add_argument("--labels", help="JSON mapping of dataset labels to PERSON / ORGANIZATION")
    parser.add_argument("--annotator")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    item, rows = sampled(args.dataset, args.part, args.sample, args.seed, args.cache, kk_heads=args.kk_heads)
    texts = [text for text, _ in rows]
    if args.action == "sheet":
        args.out.mkdir(parents=True, exist_ok=True)
        with (args.out / "blind-sheet.txt").open("w", encoding="utf-8", newline="\n") as handle:
            for index, text in enumerate(texts):
                handle.write(f"{index:04d}| {text}\n")
        print(f"samples={len(texts)} characters={sum(map(len, texts))}")
        return 0
    labels = json.loads(args.labels)
    gold = [(i, s, e, labels[label]) for i, (_, spans) in enumerate(rows) for s, e, label in spans if label in labels]
    predicted = marks(args.annotations, texts)
    receipt = {
        "evidence_class": "R2 annotator capability check (blind, single agent, raw unadjusted)",
        "annotator": args.annotator, "dataset": item["id"], "part": args.part or item["role"],
        "dataset_sha256": item["sha256"], "sample": len(rows), "seed": args.seed,
        "sample_characters": sum(map(len, texts)),
        "annotations_sha256": hashlib.sha256(args.annotations.read_bytes()).hexdigest(),
        "label_mapping": labels, "script_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        "by_category": {category: score(gold, predicted, category) for category in sorted(set(labels.values()))},
        "gold_label_inventory": dict(Counter(label for _, spans in rows for _, _, label in spans)),
        "note": "Gold labels were not read before scoring; the sample is ranked by text hash only. Annotator "
                "pretraining may include this public benchmark, so the estimate may be optimistic.",
    }
    if args.kk_heads:
        receipt["selection"] = "kk-heads"
        receipt["head_pattern_sha256"] = hashlib.sha256(real_data.KK_ORGANIZATION_HEAD.pattern.encode()).hexdigest()
        receipt["note"] = ("Blind text-only head filter before seeded ranking. Enriched development sample, "
                           "not a population estimate. Prior public benchmark exposure is possible.")
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(receipt, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n")
    print(json.dumps({c: {"gold": v["gold"], "pred": v["predicted"], "overlap": v["overlap"]["f1"], "exact": v["exact"]["f1"]}
                      for c, v in receipt["by_category"].items()}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
