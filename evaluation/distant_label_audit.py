"""Marginal value of distantly labelled learning data (QUALITY.md §3, aggregate counts only).

    python evaluation/distant_label_audit.py --output FILE [--per-dataset 5000] [--only ID ...]

Partial (distant) labels come from patterns such as legal forms or wiki links. When the shipped
detector already hides almost every such mention, training on it mostly teaches a model to
imitate the rules; mentions the detector misses are the only new signal. For every registered
partial training entry this script samples labelled rows by text hash (blind to results),
runs the rules alone and the shipped detector, and reports which share of the distant mentions
each covers, by category. Partial labels are never treated as complete: unlabelled findings
are not counted as errors.
"""

import argparse
import hashlib
import json
import sys
import time
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "evaluation"))

import real_data  # noqa: E402
from privacyguard.detection import DetectionError, Detector  # noqa: E402
from privacyguard.policies import POLICY_VERSION  # noqa: E402
from privacyguard.segments import Segment  # noqa: E402


def audit(item: dict, data: bytes, detectors: dict, limit: int) -> dict:
    mapping = {**item.get("auxiliary_labels", {}), **item["labels"]}
    rows = []
    for text, spans in real_data.iter_samples(item, data):
        gold = [(s, e, mapping[label]) for s, e, label in spans or () if label in mapping]
        if gold:
            key = hashlib.sha256(real_data.normalized(text).encode("utf-8")).hexdigest()
            rows.append((key, text, gold))
            if len(rows) > 4 * limit:  # bounded memory: keep the smallest hashes seen so far
                rows = sorted(rows)[:limit]
    rows = sorted(rows)[:limit]
    counts = {name: Counter() for name in detectors}
    for name, detector in detectors.items():
        segments = [Segment("audit", text) for _, text, _ in rows]
        detector.prefetch(segments)
        try:
            for segment, (_, text, gold) in zip(segments, rows):
                try:
                    findings = detector.detect(segment, language=item["language"])
                except DetectionError as error:  # the application blocks such a segment (fail closed)
                    counts[name]["blocked", error.code] += 1
                    continue
                for start, end, category in gold:
                    counts[name][category, "mentions"] += 1
                    if any(f.start <= start and end <= f.end for f in findings):
                        counts[name][category, "covered"] += 1
                    elif any(f.start < end and start < f.end for f in findings):
                        counts[name][category, "partial"] += 1
        finally:
            detector.release()
    result = {"dataset": item["id"], "language": item["language"], "rows": len(rows), "by_detector": {}}
    for name, counter in counts.items():
        blocked = {code: n for (kind, code), n in counter.items() if kind == "blocked"}
        categories = sorted({category for category, _ in counter if category != "blocked"})
        result["by_detector"][name] = {
            category: {"mentions": counter[category, "mentions"], "covered": counter[category, "covered"],
                       "covered_rate": round(counter[category, "covered"] / counter[category, "mentions"], 4),
                       "covered_95ci": real_data.wilson(counter[category, "covered"], counter[category, "mentions"]),
                       "partial": counter[category, "partial"]}
            for category in categories}
        result["by_detector"][name]["blocked_rows"] = blocked
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--cache", type=Path, default=None)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--per-dataset", type=int, default=5000)
    parser.add_argument("--only", nargs="*", default=None)
    args = parser.parse_args()
    registry = real_data.load_registry()
    detectors = {"rules": Detector(ner_model=None), "shipped": Detector()}
    results = []
    for item in registry["datasets"]:
        if item["annotation"]["coverage"] != "partial" or item.get("role") != "training":
            continue
        if args.only and item["id"] not in args.only:
            continue
        started = time.perf_counter()
        result = audit(item, real_data.fetch(item, args.cache), detectors, args.per_dataset)
        result["seconds"] = round(time.perf_counter() - started, 1)
        print(json.dumps(result, ensure_ascii=False), flush=True)
        results.append(result)
    report = {"generated": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "policy": POLICY_VERSION,
              "git": real_data.git_state(), "per_dataset": args.per_dataset,
              "method": "distant mentions of hash-sampled labelled rows covered by a finding of any category",
              "results": results}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
