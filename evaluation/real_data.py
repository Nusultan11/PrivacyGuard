"""Reproducible quality measurement on real, licensed, human-annotated test sets.

    python evaluation/real_data.py [--cache DIR] [--output docs/quality/real-data.json]

Every dataset comes from evaluation/datasets.json with a pinned URL and SHA-256 and
must be marked `real`. Files are cached outside the repository. The output holds
aggregate counts only: no dataset text is written.
"""

import argparse
import hashlib
import io
import json
import os
import platform
import re
import subprocess
import sys
import time
import unicodedata
import urllib.request
import zipfile
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from privacyguard import __version__  # noqa: E402
from privacyguard.detection import PRESIDIO_RULES, Detector  # noqa: E402
from privacyguard.detection_context import CONTEXT_RULES  # noqa: E402
from privacyguard.detection_ner import (  # noqa: E402
    MODEL_LABELS, MODEL_SCOPE, MODEL_SHA256, NER_RULES, NerModel, model_digest,
)
from privacyguard.detection_prose import PROSE_RULES  # noqa: E402
from privacyguard.detection_rules import BASE_RULES  # noqa: E402
from privacyguard.policies import POLICY_VERSION  # noqa: E402
from privacyguard.segments import Segment  # noqa: E402
from privacyguard.storage import CloudStorage, LocalCacheManager, resolve_storage_root  # noqa: E402


def load_registry() -> dict:
    registry = json.loads((ROOT / "evaluation" / "datasets.json").read_text(encoding="utf-8"))
    for item in registry["datasets"]:
        if item.get("role") not in EVALUATION_ROLES | LEARNING_ROLES:
            raise SystemExit(f"dataset {item.get('id')} has no known role")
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


def parse_factrueval(data: bytes):
    """FactRuEval-2016 archive: one sample per document, mentions from the object layer.

    An object (Person, Org, ...) lists its spans; adjacent spans form one mention. Offsets
    are verified against the token layer, and a document with any mismatch is skipped.
    """
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        names = sorted(name for name in archive.namelist()
                       if name.endswith(".txt") and ("/devset/" in name or "/testset/" in name))
        for name in names:
            base = name[:-4]
            try:
                text = archive.read(name).decode("utf-8")
                spans_raw = archive.read(base + ".spans").decode("utf-8")
                objects_raw = archive.read(base + ".objects").decode("utf-8")
            except KeyError:
                continue
            spans, valid = {}, True
            for line in spans_raw.splitlines():
                fields = line.split("#", 1)[0].split()
                if len(fields) < 4:
                    continue
                start, length = int(fields[2]), int(fields[3])
                if not 0 <= start < start + length <= len(text) or text[start:start + length].strip() != text[start:start + length]:
                    valid = False
                spans[fields[0]] = (start, start + length)
            mentions = []
            for line in objects_raw.splitlines():
                fields = line.split("#", 1)[0].split()
                if len(fields) < 3 or any(item not in spans for item in fields[2:]):
                    valid = valid and len(fields) >= 3
                    continue
                parts = sorted(spans[item] for item in fields[2:])
                current = list(parts[0])
                for start, end in parts[1:]:
                    gap = text[current[1]:start]
                    if start <= current[1] or (len(gap) <= 3 and not any(char.isalnum() for char in gap)):
                        current[1] = max(current[1], end)
                    else:
                        mentions.append((current[0], current[1], fields[1]))
                        current = [start, end]
                mentions.append((current[0], current[1], fields[1]))
            yield (text, mentions) if valid else (text, None)


def parse_conll_archive(data: bytes):
    """Archive of tab-separated CoNLL files at its top level (Broad Twitter Corpus): one sample per tweet."""
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        names = sorted(name for name in archive.namelist() if name.count("/") == 1 and name.endswith(".conll"))
        for name in names:
            tokens = []
            for line in archive.read(name).decode("utf-8").splitlines() + [""]:
                if not line.strip():
                    if tokens:
                        yield _align(" ".join(token for token, _ in tokens), tokens)
                    tokens = []
                    continue
                token, _, label = line.rpartition("	")
                tokens.append((token, label.strip()))


PARSERS = {"uner": parse_uner, "kaznerd": parse_kaznerd, "tab": parse_tab, "factrueval": parse_factrueval,
           "conll_archive": parse_conll_archive}
EVALUATION_ROLES = frozenset({"held_out", "reported_before"})
LEARNING_ROLES = frozenset({"training", "development"})


def part_of(item: dict, text: str) -> str:
    """Role of one sample: a registered `development_share` splits a corpus by text hash."""
    share = item.get("development_share")
    if share is None:
        return item["role"]
    bucket = int(hashlib.sha256(text.encode("utf-8")).hexdigest()[:8], 16) % 100
    return "development" if bucket < share else "training"


def dataset_samples(item: dict, data: bytes, part: str | None = None):
    """Parsed (text, spans) of one registered dataset, optionally only one part of it."""
    for text, spans in PARSERS[item["format"]](data):
        if part is None or part_of(item, text) == part:
            yield text, spans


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


def normalized(text: str) -> str:
    """Comparison key for duplicates: NFKC, case-folded words only."""
    return " ".join(_words(unicodedata.normalize("NFKC", text)))


def learning_texts(registry: dict, cache, storage=None) -> set[str]:
    """Normalized training and development samples (as the model saw them: lines of long texts).

    Short sentences escape the 8-word shingle check; a test sample equal to one of these is
    excluded and counted, so a model is never scored on text it was trained or selected on.
    """
    texts = set()
    for item in registry["datasets"]:
        if item["role"] in LEARNING_ROLES:
            for text, _ in PARSERS[item["format"]](fetch(item, cache, storage=storage)):
                texts.update(normalized(line) for line in text.split("\n") if line.strip())
    return texts


# Scoring --------------------------------------------------------------------------

def evaluate(item: dict, data: bytes, detector: Detector, shingles: set[int], part: str | None = None,
             mode: str = "dataset", learned: frozenset[str] = frozenset()) -> dict:
    mapping = item["labels"]
    targets = sorted(set(mapping.values()))
    counts = {target: Counter() for target in targets}
    errors = {target: Counter() for target in targets}
    false_rules: dict[str, Counter] = defaultdict(Counter)
    samples = skipped = leaks = duplicates = characters = 0
    protection = Counter()
    started = time.perf_counter()
    for text, spans in dataset_samples(item, data, part):
        if spans is None:
            skipped += 1
            continue
        if leaked(text, shingles):
            leaks += 1
            continue
        if learned and normalized(text) in learned:
            duplicates += 1
            continue
        samples += 1
        characters += len(text)
        findings = detector.detect(Segment("eval", text), language=item["language"] if mode == "dataset" else "mixed")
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
        "language_mode": item["language"] if mode == "dataset" else "mixed", "part": part or item["role"],
        "samples": samples, "skipped_misaligned": skipped, "excluded_overlap_with_repository": leaks,
        "excluded_duplicate_of_learning_data": duplicates,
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
    for rule in sorted(BASE_RULES + CONTEXT_RULES + PROSE_RULES + PRESIDIO_RULES + NER_RULES,
                       key=lambda r: r.rule_id):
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
    parser.add_argument("--split", choices=("test", "development"), default="test",
                        help="test: held-out sets (quality evidence); development: candidate selection only")
    parser.add_argument("--ner", default="packaged",
                        help="'packaged' (the shipped model), 'none' (rules only) or a candidate spaCy model directory")
    parser.add_argument("--ner-labels", default=json.dumps(MODEL_LABELS),
                        help="JSON mapping of candidate model labels to PERSON / ORGANIZATION")
    parser.add_argument("--language-mode", choices=("dataset", "mixed"), default="dataset",
                        help="dataset: the set's language; mixed: all languages, as the application runs")
    parser.add_argument("--ner-scope", choices=("kazakh", "all"), default=None,
                        help="candidate model scope (default: the shipped MODEL_SCOPE)")
    parser.add_argument("--ner-require-upper", action="store_true", help="candidate: drop entities without capitals")
    args = parser.parse_args()
    storage_root = resolve_storage_root(args.storage_root, repo_root=ROOT)
    storage = CloudStorage(storage_root) if storage_root is not None else None
    cache_dir = args.cache if args.cache is not None else (None if storage is not None else default_cache)
    registry = load_registry()
    if args.ner == "packaged":
        detector, ner = Detector(), {"model": "packaged", "sha256": MODEL_SHA256, "scope": MODEL_SCOPE}
    elif args.ner == "none":
        detector, ner = Detector(ner_model=None), {"model": "none"}
    else:
        path = Path(args.ner)
        digest = model_digest(path)
        scope = args.ner_scope or MODEL_SCOPE
        detector = Detector(ner_model=NerModel(path, digest, labels=json.loads(args.ner_labels), scope=scope,
                                               require_upper=args.ner_require_upper))
        ner = {"model": path.name, "sha256": digest, "labels": json.loads(args.ner_labels), "scope": scope,
               "require_upper": args.ner_require_upper}
    shingles = repository_shingles()
    learned = frozenset(learning_texts(registry, cache_dir, storage)) if args.split == "test" else frozenset()
    results = []
    for item in registry["datasets"]:
        if args.only and item["id"] not in args.only:
            continue
        if args.split == "test":
            if item["role"] not in EVALUATION_ROLES:
                continue  # training and development splits never produce quality evidence
            part = None
        elif item["role"] == "development" or item.get("development_share"):
            part = "development"
        else:
            continue
        print(f"{item['id']}: evaluating", flush=True)
        result = evaluate(item, fetch(item, cache_dir, storage=storage), detector, shingles, part,
                          args.language_mode, learned)
        print(json.dumps(result["metrics"], ensure_ascii=False), flush=True)
        results.append(result)
    report = {
        "generated": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "privacyguard": __version__, "policy": POLICY_VERSION, "rule_inventory_sha256": rule_inventory(),
        "git": git_state(), "python": platform.python_version(), "platform": platform.platform(),
        "split": args.split, "ner": ner,
        "method": {
            "unit": "entity mention; overlap = any character overlap with a gold mention of the same category",
            "protected_fully": "share of gold mentions completely inside some finding of any category, i.e. hidden",
            "leakage_control": ("samples sharing any 8-word shingle with repository text are excluded; test samples "
                                "whose normalized text equals a training or development sample are excluded"),
            "training": ("statistical recognizer trained only on registered training splits "
                         "(evaluation/train_ner.py); rules and model were not changed while test numbers were produced"),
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
