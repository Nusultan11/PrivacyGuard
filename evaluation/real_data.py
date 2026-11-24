"""Reproducible quality measurement on real, licensed, human-annotated test sets.

    python evaluation/real_data.py [--cache DIR] [--output docs/quality/real-data.json]

Every dataset comes from evaluation/datasets.json with a pinned URL and SHA-256 and
must be marked `real`. Files are cached outside the repository. The output holds
aggregate counts only: no dataset text is written.
"""

import argparse
import hashlib
import json
import os
import platform
import re
import subprocess
import sys
import time
import unicodedata
import urllib.request
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from privacyguard import __version__  # noqa: E402
from privacyguard.detection import PRESIDIO_RULES, Detector  # noqa: E402
from privacyguard.detection_context import CONTEXT_RULES  # noqa: E402
from privacyguard.detection_prose import PROSE_RULES  # noqa: E402
from privacyguard.detection_rules import BASE_RULES  # noqa: E402
from privacyguard.policies import POLICY_VERSION  # noqa: E402
from privacyguard.segments import Segment  # noqa: E402
from privacyguard.storage import CloudStorage, LocalCacheManager, resolve_storage_root  # noqa: E402


def load_registry() -> dict:
    registry = json.loads((ROOT / "evaluation" / "datasets.json").read_text(encoding="utf-8"))
    for item in registry["datasets"]:
        if item.get("real") is not True or not item.get("licence") or not re.fullmatch("[0-9a-f]{64}", item["sha256"]):
            raise SystemExit(f"dataset {item.get('id')} is not admissible evidence")
    return registry


def fetch(item: dict, cache: Path | None, storage: CloudStorage | None = None) -> bytes:
    filename = f"{item['id']}-{item['sha256'][:12]}"
    expected = item["sha256"]
    if storage is not None:
        cloud_path = storage.layout.datasets_raw / filename
        if cloud_path.is_file():
            data = cloud_path.read_bytes()
            if hashlib.sha256(data).hexdigest() == expected:
                return data
            raise SystemExit(f"checksum mismatch for {item['id']} in persistent storage")
    manager = LocalCacheManager(cache) if cache is not None else None
    if manager is not None:
        cached = manager.get(filename, expected_sha256=expected)
        if cached is not None:
            if storage is not None:
                storage.initialize()
                storage.put_bytes(cached, "datasets/raw", filename, expected_sha256=expected, overwrite=True)
                storage.record_dataset(item["id"], filename, sha256=expected, size=len(cached),
                                       licence=item.get("licence", ""), role=item.get("role", ""))
            return cached
    request = urllib.request.Request(item["url"], headers={"User-Agent": "privacyguard-evaluation"})
    with urllib.request.urlopen(request, timeout=120) as response:
        data = response.read()
    if hashlib.sha256(data).hexdigest() != expected:
        raise SystemExit(f"checksum mismatch for {item['id']}")
    if storage is not None:
        storage.initialize()
        storage.put_bytes(data, "datasets/raw", filename, expected_sha256=expected, overwrite=True)
        storage.record_dataset(item["id"], filename, sha256=expected, size=len(data),
                               licence=item.get("licence", ""), role=item.get("role", ""))
    elif manager is not None:
        manager.put(filename, data, expected_sha256=expected)
    return data


# Parsers: each yields (text, [(start, end, label)]) for one sample ----------------

def parse_uner(data: bytes):
    text, tokens = None, []
    for line in data.decode("utf-8").splitlines() + [""]:
        if line.startswith("# text = "):
            text = line[len("# text = "):]
        elif line.startswith("#"):
            continue
        elif not line.strip():
            if text is not None and tokens:
                yield _align(text, tokens)
            text, tokens = None, []
        else:
            parts = line.split("\t")
            tokens.append((parts[1], parts[2]))


def parse_kaznerd(data: bytes):
    tokens = []
    for line in data.decode("utf-8").splitlines() + [""]:
        if not line.strip():
            if tokens:
                yield _align(" ".join(token for token, _ in tokens), tokens)
            tokens = []
            continue
        token, _, label = line.rpartition(" ")
        tokens.append((token, label))


def _align(text: str, tokens):
    spans, cursor, current = [], 0, None
    for token, label in tokens:
        start = text.find(token, cursor)
        if start < 0:
            return text, None  # Misaligned sample; counted and skipped.
        end = start + len(token)
        cursor = end
        if label.startswith("B-") or (label.startswith("I-") and (current is None or current[2] != label[2:])):
            if current:
                spans.append(tuple(current))
            current = [start, end, label[2:]]
        elif label.startswith("I-"):
            current[1] = end
        else:
            if current:
                spans.append(tuple(current))
            current = None
    if current:
        spans.append(tuple(current))
    return text, spans


def parse_tab(data: bytes):
    for document in json.loads(data.decode("utf-8")):
        annotators = sorted(document["annotations"])
        if not annotators:
            continue
        mentions = document["annotations"][annotators[0]]["entity_mentions"]
        yield document["text"], [(m["start_offset"], m["end_offset"], m["entity_type"]) for m in mentions]


PARSERS = {"uner": parse_uner, "kaznerd": parse_kaznerd, "tab": parse_tab}


# Leakage control ----------------------------------------------------------------

def _words(text: str) -> list[str]:
    return re.findall(r"\w+", unicodedata.normalize("NFC", text).casefold())


def repository_shingles() -> set[int]:
    shingles = set()
    for folder in ("tests", "evaluation", "src"):
        for path in (ROOT / folder).rglob("*"):
            if path.suffix in {".py", ".tsv", ".jsonl", ".md", ".txt"} and path.is_file():
                words = _words(path.read_text(encoding="utf-8", errors="ignore"))
                shingles.update(hash(tuple(words[index:index + 8])) for index in range(len(words) - 7))
    return shingles


def leaked(text: str, shingles: set[int]) -> bool:
    words = _words(text)
    return any(hash(tuple(words[index:index + 8])) in shingles for index in range(len(words) - 7))


# Scoring --------------------------------------------------------------------------

def evaluate(item: dict, data: bytes, detector: Detector, shingles: set[int]) -> dict:
    mapping = item["labels"]
    targets = sorted(set(mapping.values()))
    counts = {target: Counter() for target in targets}
    errors = {target: Counter() for target in targets}
    false_rules: dict[str, Counter] = defaultdict(Counter)
    samples = skipped = leaks = characters = 0
    protection = Counter()
    started = time.perf_counter()
    for text, spans in PARSERS[item["format"]](data):
        if spans is None:
            skipped += 1
            continue
        if leaked(text, shingles):
            leaks += 1
            continue
        samples += 1
        characters += len(text)
        findings = detector.detect(Segment("eval", text), language=item["language"])
        gold = [(start, end, mapping[label]) for start, end, label in spans if label in mapping]
        for target in targets:
            truth = {(s, e) for s, e, t in gold if t == target}
            predicted = {(f.start, f.end) for f in findings if f.entity_type == target}
            counts[target]["gold"] += len(truth)
            counts[target]["predicted"] += len(predicted)
            counts[target]["exact"] += len(truth & predicted)
            counts[target]["overlap_found"] += sum(1 for s, e in truth if any(ps < e and s < pe for ps, pe in predicted))
            counts[target]["overlap_correct"] += sum(1 for ps, pe in predicted if any(ps < e and s < pe for s, e in truth))
            for s, e in truth:
                covering = [f for f in findings if f.start <= s and e <= f.end]
                touching = [f for f in findings if f.start < e and s < f.end]
                if covering:
                    protection[target, "covered"] += 1
                    if not any(f.entity_type == target for f in covering):
                        errors[target]["other_category"] += 1
                elif touching:
                    errors[target]["partial"] += 1
                else:
                    errors[target]["missed"] += 1
            for f in findings:
                if f.entity_type == target and not any(f.start < e and s < f.end for s, e in truth):
                    false_rules[target][f.rule_id.split(".", 1)[0]] += 1
    elapsed = time.perf_counter() - started
    metrics = {}
    for target in targets:
        c = counts[target]
        precision = c["overlap_correct"] / c["predicted"] if c["predicted"] else None
        recall = c["overlap_found"] / c["gold"] if c["gold"] else None
        exact_p = c["exact"] / c["predicted"] if c["predicted"] else None
        exact_r = c["exact"] / c["gold"] if c["gold"] else None
        metrics[target] = {
            "gold": c["gold"], "predicted": c["predicted"],
            "exact": {"precision": _round(exact_p), "recall": _round(exact_r), "f1": _round(_f1(exact_p, exact_r))},
            "overlap": {"precision": _round(precision), "recall": _round(recall), "f1": _round(_f1(precision, recall))},
            "protected_fully": _round(protection[target, "covered"] / c["gold"]) if c["gold"] else None,
            "misses": dict(errors[target]),
            "false_positives_by_rule_family": dict(false_rules[target]),
        }
    return {
        "dataset": item["id"], "language": item["language"], "role": item["role"], "sha256": item["sha256"],
        "samples": samples, "skipped_misaligned": skipped, "excluded_overlap_with_repository": leaks,
        "characters": characters, "seconds": round(elapsed, 2),
        "characters_per_second": round(characters / elapsed) if elapsed else None, "metrics": metrics,
    }


def _f1(precision, recall):
    if precision is None or recall is None or precision + recall == 0:
        return None if precision is None or recall is None else 0.0
    return 2 * precision * recall / (precision + recall)


def _round(value):
    return None if value is None else round(value, 4)


def rule_inventory() -> str:
    digest = hashlib.sha256()
    for rule in sorted(BASE_RULES + CONTEXT_RULES + PROSE_RULES + PRESIDIO_RULES, key=lambda r: r.rule_id):
        digest.update(f"{rule.rule_id}\0{rule.entity_type}\0{rule.pattern}\0{rule.priority}\n".encode())
    return digest.hexdigest()


def git_state() -> dict:
    try:
        commit = subprocess.run(["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True, text=True).stdout.strip()
        dirty = bool(subprocess.run(["git", "status", "--porcelain", "src"], cwd=ROOT, capture_output=True,
                                    text=True).stdout.strip())
    except OSError:
        commit, dirty = "", True
    return {"commit": commit, "src_modified": dirty}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    default_cache = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "PrivacyGuard" / "cache" / "datasets"
    parser.add_argument("--cache", type=Path, default=None, help="Override local cache directory")
    parser.add_argument("--storage-root", type=Path, default=None, help="Override persistent storage root")
    parser.add_argument("--save-experiment", action="store_true",
                        help="Also archive the report under experiments/ in persistent storage")
    parser.add_argument("--output", type=Path, default=ROOT / "docs" / "quality" / "real-data.json")
    parser.add_argument("--only", nargs="*", help="dataset ids")
    args = parser.parse_args()
    storage_root = resolve_storage_root(args.storage_root, repo_root=ROOT)
    storage = CloudStorage(storage_root) if storage_root is not None else None
    cache_dir = args.cache if args.cache is not None else (None if storage is not None else default_cache)
    registry = load_registry()
    detector = Detector()
    shingles = repository_shingles()
    results = []
    for item in registry["datasets"]:
        if args.only and item["id"] not in args.only:
            continue
        print(f"{item['id']}: evaluating", flush=True)
        result = evaluate(item, fetch(item, cache_dir, storage=storage), detector, shingles)
        print(json.dumps(result["metrics"], ensure_ascii=False), flush=True)
        results.append(result)
    report = {
        "generated": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "privacyguard": __version__, "policy": POLICY_VERSION, "rule_inventory_sha256": rule_inventory(),
        "git": git_state(), "python": platform.python_version(), "platform": platform.platform(),
        "method": {
            "unit": "entity mention; overlap = any character overlap with a gold mention of the same category",
            "protected_fully": "share of gold mentions completely inside some finding of any category, i.e. hidden",
            "leakage_control": "samples sharing any 8-word shingle with repository text are excluded",
            "training": "none; rules were not changed while these numbers were produced",
        },
        "results": results, "not_evaluated": registry["not_evaluated"], "excluded": registry["excluded"],
    }
    rendered = json.dumps(report, ensure_ascii=False, indent=2) + "\n"
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(rendered, encoding="utf-8")
    print(f"written {args.output.relative_to(ROOT) if args.output.is_relative_to(ROOT) else args.output}")
    if args.save_experiment and storage is not None:
        storage.initialize()
        stamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
        receipt = storage.put_bytes(rendered.encode("utf-8"), "experiments", f"real-data-{stamp}.json",
                                    overwrite=True)
        print(f"archived experiment {receipt['relative']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
