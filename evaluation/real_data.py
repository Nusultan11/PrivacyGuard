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
from dataclasses import dataclass, field, replace
from math import sqrt
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from privacyguard import __version__  # noqa: E402
from privacyguard.detection import PRESIDIO_RULES, Detector  # noqa: E402
from privacyguard.detection_context import CONTEXT_RULES  # noqa: E402
from privacyguard.detection_ner import (  # noqa: E402
    KAZAKH_LETTERS, MODEL_LABELS, MODEL_SCOPE, MODEL_SHA256, NER_RULES, ORG_MODEL_LABELS, ORG_MODEL_SHA256, NerModel,
    model_digest,
)
from privacyguard.detection_prose import PROSE_RULES  # noqa: E402
from privacyguard.detection_rules import BASE_RULES  # noqa: E402
from privacyguard.policies import POLICY_VERSION  # noqa: E402
from privacyguard.segments import Segment  # noqa: E402
from privacyguard.storage import CloudStorage, LocalCacheManager, resolve_storage_root  # noqa: E402
import annotation  # noqa: E402


def load_registry() -> dict:
    registry = json.loads((ROOT / "evaluation" / "datasets.json").read_text(encoding="utf-8"))
    ids = set()
    for item in registry["datasets"]:
        if not annotation.slug(item.get("id")) or item["id"] in ids or item.get("format") not in PARSERS:
            raise SystemExit("dataset register contains an invalid or duplicate entry")
        ids.add(item["id"])
        if item.get("role") not in EVALUATION_ROLES | LEARNING_ROLES | {"split"}:
            raise SystemExit(f"dataset {item.get('id')} has no known role")
        split = item.get("split")
        if (item["role"] == "split") != (split is not None) or (split is not None and (
                not set(split) <= EVALUATION_ROLES | LEARNING_ROLES or sum(split.values()) != 100)):
            raise SystemExit(f"dataset {item.get('id')} has an invalid split")
        if item.get("real") is not True or not item.get("licence") or not re.fullmatch("[0-9a-f]{64}", item["sha256"]):
            raise SystemExit(f"dataset {item.get('id')} is not admissible evidence")
        if item.get("format") == annotation.FORMAT:
            check_document_entry(item)
        if item["format"] == "factrueval" and (not split or "reported_before" not in split or "held_out" in split):
            raise SystemExit("FactRuEval requires a reported_before reserve")
    check_budget(registry.get("sample_budget"))
    return registry


def check_document_entry(item):
    if (not item.get("provenance") or item.get("language") not in annotation.LANGUAGES
            or not annotation.slug(item.get("domain"))
            or not all(annotation.https(item.get(key)) for key in
                       ("url", "licence_url", "content_licence_url", "rights_review_url"))
            or item.get("public_redistribution") is not True
            or item.get("auxiliary_labels")
            or not isinstance(item.get("labels"), dict) or not item["labels"]
            or any(key != label or label not in annotation.TARGETS for key, label in item["labels"].items())
            or ("training" in parts(item) and (item.get("deployable_training") is not True or
                                                set(item["labels"]) - {"PERSON", "ORGANIZATION"}))
            or (item["language"] == "mixed" and "training" in parts(item))):
        raise SystemExit(f"dataset {item['id']} has incomplete document admission")


def check_budget(budget) -> None:
    """QUALITY.md QR-03: training quota per language; development and test each 15/70 of
    training (70/15/15); all roles together within `max_total` (at most 100,000)."""
    if not isinstance(budget, dict) or set(budget) != {"training", "development", "test", "max_total"}:
        raise SystemExit("the register sample_budget needs training, development, test and max_total")
    training = budget["training"]
    if not isinstance(training, dict) or set(training) != {"kk", "ru", "en"} or not all(
            isinstance(value, int) and value > 0 for value in training.values()):
        raise SystemExit("sample_budget.training needs a positive quota for kk, ru and en")
    held = round(sum(training.values()) * 15 / 70)
    if budget["development"] != held or budget["test"] != held:
        raise SystemExit(f"sample_budget development and test must be {held} (70/15/15 of training)")
    total = sum(training.values()) + 2 * held
    if not isinstance(budget["max_total"], int) or not total <= budget["max_total"] <= 100_000:
        raise SystemExit("sample_budget exceeds max_total or max_total exceeds 100,000")


def scaled_budget(registry: dict, quotas: list[str] | None) -> dict:
    """QR-03 controlled scaling step: the register budget with the training quota of the named
    languages raised (`["kk=30000"]`); development and test stay 15/70 of training and every
    role together within 100,000. Without quotas the register budget is returned unchanged."""
    budget = registry["sample_budget"]
    if not quotas:
        return budget
    training = dict(budget["training"])
    for quota in quotas:
        language, _, value = quota.partition("=")
        if language not in training or not value.isdigit() or int(value) < training[language]:
            raise SystemExit(f"a scaling step raises a register training quota (kk, ru, en): {quota!r}")
        training[language] = int(value)
    held = round(sum(training.values()) * 15 / 70)
    scaled = {"training": training, "development": held, "test": held, "max_total": 100_000}
    check_budget(scaled)
    return scaled


def role_budget(registry: dict, role: str):
    """Budget of one role for `allocate`: per-language quotas for training, one number otherwise."""
    return registry["sample_budget"]["training" if role == "training" else
                                     "development" if role == "development" else "test"]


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
    if cache is not None and cache.resolve().is_relative_to(ROOT):
        raise SystemExit("the dataset cache must be outside the repository")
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
        if item.get("format") == annotation.FORMAT:
            if not annotation.https(response.geturl()):
                raise SystemExit("document release requires HTTPS")
            data = response.read(annotation.MAX_BYTES + 1)
            if len(data) > annotation.MAX_BYTES:
                raise SystemExit("document release exceeds size limit")
        else:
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


@dataclass(frozen=True)
class FactRuEvalSample:
    text: str = field(repr=False)
    spans: list | None = field(repr=False)
    source_part: str

    def __iter__(self):
        yield self.text
        yield self.spans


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
            yield FactRuEvalSample(text, mentions if valid else None, name.split("/")[1])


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


def parse_conll(data: bytes):
    """One tab-separated CoNLL file (token, BIO label), blank line between samples (WNUT-17)."""
    tokens = []
    for line in data.decode("utf-8").splitlines() + [""]:
        if not line.strip():
            if tokens:
                yield _align(" ".join(token for token, _ in tokens), tokens)
            tokens = []
            continue
        token, _, label = line.rpartition("\t")
        tokens.append((token, label.strip()))


PARSERS = {"uner": parse_uner, "kaznerd": parse_kaznerd, "tab": parse_tab, "factrueval": parse_factrueval,
           "conll_archive": parse_conll_archive, "conll": parse_conll, annotation.FORMAT: annotation.release_rows}
EVALUATION_ROLES = frozenset({"held_out", "reported_before"})
LEARNING_ROLES = frozenset({"training", "development"})
# Shingles shared by more samples than this are boilerplate (greetings, court formulas); they
# still exclude leaked training samples, but they do not join samples into one split group.
GROUP_SHINGLE_LIMIT = 50


def parts(item: dict) -> tuple[str, ...]:
    """Roles of the parts of a registered dataset: its role, or the roles of its `split`."""
    return tuple(item["split"]) if item.get("split") else (item["role"],)


def partition(item: dict, samples: list) -> list[str]:
    """Part of every sample. A `split` (role shares in percent) assigns whole near-duplicate
    groups by the SHA-256 of the group's first normalized text, so related samples never
    fall into different parts. Every FactRuEval group touching the original competition
    test set is reserved for historical reporting. Near duplicates: equal normalized text, or at least half of
    the shorter sample's 8-word shingles shared. The result does not depend on sample order."""
    split = item.get("split")
    if not split:
        return [item["role"]] * len(samples)
    keys = [normalized(text) for text, _ in samples]
    parent = list(range(len(samples)))

    def find(index: int) -> int:
        while parent[index] != index:
            parent[index] = parent[parent[index]]
            index = parent[index]
        return index

    def union(first: int, second: int) -> None:
        first, second = find(first), find(second)
        if first != second:
            parent[max(first, second)] = min(first, second)

    seen: dict[str, int] = {}
    for index, key in enumerate(keys):
        union(index, seen.setdefault(key, index))
    documents = item.get("format") == annotation.FORMAT
    if documents:
        for attribute in ("source_group", "source_record", "source_sha256"):
            seen = {}
            for index, doc in enumerate(samples):
                union(index, seen.setdefault(getattr(doc, attribute), index))
    sets = [set(_shingles(key.split())) for key in keys]
    owners: dict = defaultdict(list)
    for index, shingles in enumerate(sets):
        for shingle in shingles:
            owners[shingle].append(index)
    for index, shingles in enumerate(sets):
        shared = Counter(other for shingle in shingles if len(owners[shingle]) <= GROUP_SHINGLE_LIMIT
                         for other in owners[shingle] if other != index)
        for other, count in shared.items():
            if 2 * count >= min(len(shingles), len(sets[other])):
                union(index, other)
    first: dict[int, str] = {}
    for index, key in enumerate(keys):
        if documents:
            key = samples[index].source_group
        root = find(index)
        first[root] = min(first.get(root, key), key)
    bounds, total = [], 0
    for role, share in split.items():
        total += share
        bounds.append((total, role))
    result = []
    historical = {find(i) for i, sample in enumerate(samples)
                  if isinstance(sample, FactRuEvalSample) and sample.source_part == "testset"}
    for index in range(len(samples)):
        root = find(index)
        if root in historical:
            result.append("reported_before")
            continue
        bucket = int(hashlib.sha256(first[root].encode("utf-8")).hexdigest()[:8], 16) % 100
        result.append(next(role for bound, role in bounds if bucket < bound))
    return result


def dataset_samples(item: dict, data: bytes, part: str | None = None, limit: int | None = None,
                    *, with_positions: bool = False) -> list:
    """Parsed (text, spans) of one registered dataset, optionally only one part of it and at
    most `limit` samples chosen by `budgeted`."""
    samples = registered_samples(item, data)
    chosen = [(position, sample) for position, (sample, role) in enumerate(zip(samples, partition(item, samples)))
              if part is None or role == part]
    if limit is not None:
        chosen = budgeted(chosen, limit, key=lambda entry: next(iter(entry[1])))
    return chosen if with_positions else [sample for _, sample in chosen]


def registered_samples(item, data):
    try:
        samples = list(PARSERS[item["format"]](data))
        if item["format"] == annotation.FORMAT:
            for doc in samples:
                annotation.require(doc.targets == item["labels"].keys(), "UNDECLARED_CATEGORY")
                annotation.require(doc.language == item["language"], "UNDECLARED_LANGUAGE")
                annotation.require(doc.domain == item["domain"], "UNDECLARED_DOMAIN")
        return samples
    except annotation.AnnotationError as exc:
        raise SystemExit(f"invalid document release: {exc}") from None


def registered_parts(registry, cache, storage=None):
    loaded = []
    for item in registry["datasets"]:
        samples = registered_samples(item, fetch(item, cache, storage))
        loaded.append((item, samples, partition(item, samples)))
    return loaded


def document_leakage(loaded):
    """Exclude conflicting document samples before training or scoring, even across register entries.

    Match past corpora conservatively, regardless of the recorded model exposure. Group identifiers
    link source families and revisions in the new format. Legacy samples only provide text.
    """
    if not any(item["format"] == annotation.FORMAT for item, _, _ in loaded):
        return set()
    document_keys = defaultdict(set)
    document_shingles = defaultdict(set)
    source_owners = defaultdict(set)
    identical_documents = defaultdict(list)
    blocked = set()
    for item, samples, roles in loaded:
        if item["format"] != annotation.FORMAT:
            continue
        for doc, role in zip(samples, roles):
            owner = (item["id"], role, doc.document_id)
            text, _ = doc
            identical_documents[normalized(text)].append(owner)
            for key in set(map(normalized, text.splitlines())) | {normalized(text)}:
                if key:
                    document_keys[key].add(owner)
            for key in set(_shingles(_words(text))):
                document_shingles[key].add(owner)
            for attribute in ("source_group", "source_record", "source_sha256"):
                source_owners[attribute, getattr(doc, attribute)].add(owner)
    for owners in identical_documents.values():
        # A duplicated document cannot inflate support or narrow a confidence interval.
        if len(owners) > 1:
            blocked.update(owners)
    for index in (source_owners, document_keys, document_shingles):
        for owners in index.values():
            if len({(item, role) for item, role, _ in owners}) > 1:
                blocked.update(owners)
    for item, samples, _ in loaded:
        if item["format"] == annotation.FORMAT:
            continue
        for text, _ in samples:
            for key in {normalized(text), *map(normalized, text.splitlines())}:
                blocked.update(document_keys.get(key, ()))
            for key in set(_shingles(_words(text))):
                blocked.update(document_shingles.get(key, ()))
    return blocked


def without_document_leakage(loaded, blocked):
    for item, samples, roles in loaded:
        if item["format"] != annotation.FORMAT:
            yield item, samples, roles
            continue
        kept = [(sample, role) for sample, role in zip(samples, roles) if
                (item["id"], role, sample.document_id) not in blocked]
        yield item, [sample for sample, _ in kept], [role for _, role in kept]


# Sample budget (register `sample_budget`) -------------------------------------------

def quotas(sizes: dict, budget: int) -> dict:
    """Samples per dataset part within a role budget: equal shares, each capped by the part's
    size, the unused remainder shared among the larger parts (water-filling)."""
    quota, left, waiting = {}, budget, sorted(sizes, key=lambda name: (sizes[name], name))
    while waiting:
        share, extra = divmod(left, len(waiting))
        if sizes[waiting[0]] <= share:
            name = waiting.pop(0)
            quota[name] = sizes[name]
            left -= sizes[name]
            continue
        for index, name in enumerate(waiting):
            quota[name] = share + (index < extra)
        break
    return quota


def allocate(sizes: dict, languages: dict, budget) -> dict:
    """Quotas per dataset part. An integer budget is shared equally by language first (Kazakh,
    Russian and English weigh the same however many corpora each has), unused quota passed on,
    then by part. A per-language budget (training) caps each language at its own quota and
    passes nothing to other languages, so a language short of data is reported, not hidden."""
    totals = Counter()
    for name, size in sizes.items():
        totals[languages[name]] += size
    if isinstance(budget, dict):
        shares = {language: min(size, budget[language]) for language, size in totals.items()}
    else:
        shares = quotas(dict(totals), budget)
    result = {}
    for language, share in shares.items():
        result.update(quotas({name: size for name, size in sizes.items() if languages[name] == language}, share))
    return result


def budgeted(rows: list, limit: int, key=lambda row: row) -> list:
    """At most `limit` rows: those with the smallest SHA-256 of the normalized text, so the
    choice is reproducible, independent of order, and blind to labels and results."""
    if len(rows) <= limit:
        return rows
    digest = lambda row: hashlib.sha256(normalized(key(row)).encode("utf-8")).hexdigest()
    return sorted(rows, key=digest)[:limit]


# Leakage control ----------------------------------------------------------------

def _words(text: str) -> list[str]:
    return re.findall(r"\w+", unicodedata.normalize("NFC", text).casefold())


def _shingles(words: list[str]):
    return (hash(tuple(words[index:index + 8])) for index in range(len(words) - 7))


def repository_shingles() -> set[int]:
    shingles = set()
    for folder in ("tests", "evaluation", "src"):
        for path in (ROOT / folder).rglob("*"):
            if path.suffix in {".py", ".tsv", ".jsonl", ".md", ".txt"} and path.is_file():
                shingles.update(_shingles(_words(path.read_text(encoding="utf-8", errors="ignore"))))
    return shingles


def leaked(text: str, shingles: set[int]) -> bool:
    return any(shingle in shingles for shingle in _shingles(_words(text)))


def normalized(text: str) -> str:
    """Comparison key for duplicates: NFKC, case-folded words only."""
    return " ".join(_words(unicodedata.normalize("NFKC", text)))


def _contaminated(item: dict, digests) -> bool:
    return any(digest in item.get("contaminated_for", ()) for digest in digests)


def learning_texts(registry: dict, cache, storage=None, digests=()) -> set[str]:
    """Normalized samples the evaluated model may have seen (lines of long texts, as trained).

    These are all training and development parts, and the test parts whose register entry
    lists one of the detector's model digests in `contaminated_for` (trained before the split).
    Short sentences escape the 8-word shingle check; a test sample equal to one of these is
    excluded and counted, so a model is never scored on text it was trained or selected on.
    """
    texts = set()
    for item in registry["datasets"]:
        contaminated = _contaminated(item, digests)
        learning = [part for part in parts(item) if part in LEARNING_ROLES]
        if not contaminated and not learning:
            continue
        # Only the learning parts of a split: its held_out share is test data, not seen text
        # (before 2026-11-26 the whole split was taken, which emptied every held_out share of
        # one-line samples: KazNERD and BTC).
        wanted = [None] if contaminated or not item.get("split") else learning
        data = fetch(item, cache, storage=storage)
        for part in wanted:
            for text, _ in dataset_samples(item, data, part):
                texts.update(normalized(line) for line in text.split("\n") if line.strip())
    return texts


def reference_texts(registry: dict, cache, storage=None, digests=()) -> dict[str, set[str]]:
    """Normalized test-part texts that reference models were trained on (register entries that list
    them in `contaminated_for`), per entry. Excluded from every other part, so that a candidate and
    a reference are scored on the same samples (paired comparison, QR-05)."""
    texts: dict[str, set[str]] = {}
    for item in registry["datasets"]:
        if _contaminated(item, digests):
            data = fetch(item, cache, storage=storage)
            texts[item["id"]] = {normalized(line) for part in test_parts(item)
                                 for text, _ in dataset_samples(item, data, part if item.get("split") else None)
                                 for line in text.split("\n") if line.strip()}
    return texts


def test_parts(item: dict) -> list[str]:
    """Test parts of a register entry: its role, or the test roles of its split."""
    return [role for role in parts(item) if role in EVALUATION_ROLES]


# Scoring --------------------------------------------------------------------------

def evaluate(item: dict, data: bytes, detector: Detector, shingles: set[int], part: str | None = None,
             mode: str = "dataset", learned: frozenset[str] = frozenset(), limit: int | None = None,
             per_sample: bool = False, blocked=frozenset()) -> dict:
    mapping = item["labels"]
    targets = sorted(set(mapping.values()))
    counts = {target: Counter() for target in targets}
    errors = {target: Counter() for target in targets}
    false_rules: dict[str, Counter] = defaultdict(Counter)
    samples = skipped = leaks = duplicates = characters = kazakh = 0
    protection = Counter()
    repeated = Counter()
    scored = hashlib.sha256()
    clusters = {}
    # Per scored sample and category: gold, predicted, gold found (overlap), predictions correct (overlap),
    # gold fully hidden. Counts only, for paired comparisons of systems on the same samples.
    rows: dict[str, list] = {target: [] for target in targets}
    started = time.perf_counter()
    chosen = dataset_samples(item, data, part, with_positions=True)
    eligible = [(position, sample) for position, sample in chosen if not isinstance(sample, annotation.Document) or
                (item["id"], part or item["role"], sample.document_id) not in blocked]
    excluded_documents = len(chosen) - len(eligible)
    if limit is not None:
        eligible = budgeted(eligible, limit, key=lambda entry: next(iter(entry[1])))
    for index, sample in eligible:
        text, spans = sample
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
        scored.update(f"{index}:".encode())
        key = sample.source_group if isinstance(sample, annotation.Document) else index
        row_index = clusters.setdefault(key, len(clusters))
        characters += len(text)
        kazakh += not KAZAKH_LETTERS.isdisjoint(text)  # what a Kazakh-scope model reads
        language = item["language"] if mode == "dataset" else "mixed"
        if isinstance(sample, annotation.Document):
            findings = document_findings(sample, detector, language, repeated)
        else:
            findings = detector.detect(Segment("eval", text), language=language)
        gold = [(start, end, mapping[label]) for start, end, label in spans if label in mapping]
        for target in targets:
            truth = {(s, e) for s, e, t in gold if t == target}
            predicted = {(f.start, f.end) for f in findings if f.entity_type == target}
            counts[target]["gold"] += len(truth)
            counts[target]["predicted"] += len(predicted)
            counts[target]["exact"] += len(truth & predicted)
            counts[target]["overlap_found"] += sum(1 for s, e in truth if any(ps < e and s < pe for ps, pe in predicted))
            counts[target]["overlap_correct"] += sum(1 for ps, pe in predicted if any(ps < e and s < pe for s, e in truth))
            if per_sample:
                values = [len(truth), len(predicted),
                          sum(1 for s, e in truth if any(ps < e and s < pe for ps, pe in predicted)),
                          sum(1 for ps, pe in predicted if any(ps < e and s < pe for s, e in truth)),
                          sum(1 for s, e in truth if any(f.start <= s and e <= f.end for f in findings))]
                if row_index == len(rows[target]):
                    rows[target].append(values)
                else:
                    rows[target][row_index] = [a + b for a, b in zip(rows[target][row_index], values)]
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
            "wilson_95ci": {
                "exact_precision": wilson(c["exact"], c["predicted"]),
                "exact_recall": wilson(c["exact"], c["gold"]),
                "overlap_precision": wilson(c["overlap_correct"], c["predicted"]),
                "overlap_recall": wilson(c["overlap_found"], c["gold"]),
                "protected_fully": wilson(protection[target, "covered"], c["gold"]),
            },
        }
    return {
        "dataset": item["id"], "language": item["language"], "role": item["role"], "sha256": item["sha256"],
        "language_mode": item["language"] if mode == "dataset" else "mixed", "part": part or item["role"],
        "samples": samples, "skipped_misaligned": skipped, "excluded_overlap_with_repository": leaks,
        "excluded_duplicate_of_learning_data": duplicates,
        "excluded_document_leakage": excluded_documents,
        "samples_with_kazakh_letter": kazakh, "characters": characters, "seconds": round(elapsed, 2),
        "characters_per_second": round(characters / elapsed) if elapsed else None, "metrics": metrics,
        **({"per_sample": rows, "scored_positions_sha256": scored.hexdigest(),
            "bootstrap_unit": "source_group" if item.get("format") == annotation.FORMAT else "sample"}
           if per_sample else {}),
        **({"unit": "document", "domain": item["domain"], "repeated_person": {
            "cross_segment_groups": repeated["groups"], "mentions": repeated["mentions"],
            "fully_protected_mentions": repeated["protected_mentions"],
            "fully_protected_groups": repeated["protected_groups"],
            "groups_all_protected_rate": _round(repeated["protected_groups"] / repeated["groups"])
            if repeated["groups"] else None,
        }, "source_groups": len(clusters), "status": "NOT_EVALUATED" if samples == 0 else "MEASURED"}
           if item.get("format") == annotation.FORMAT else {}),
    }


def document_findings(doc, detector, language, repeated):
    findings = []
    protected = defaultdict(list)
    local_mentions = defaultdict(list)
    for i, start, end, label, group in doc.mentions:
        if label == "PERSON":
            local_mentions[i].append((start, end, group))
    offset = 0
    for i, segment in enumerate(doc.segments):
        local = detector.detect(segment, language=language)
        for start, end, group in local_mentions[i]:
            protected[group].append((i, any(f.start <= start and end <= f.end for f in local)))
        findings.extend(replace(f, start=f.start + offset, end=f.end + offset) for f in local)
        offset += len(segment.text) + 1
    for mentions in protected.values():
        if len({i for i, _ in mentions}) > 1:
            repeated["groups"] += 1
            repeated["mentions"] += len(mentions)
            repeated["protected_mentions"] += sum(hidden for _, hidden in mentions)
            repeated["protected_groups"] += all(hidden for _, hidden in mentions)
    return findings


def wilson(successes, total):
    if not total:
        return None
    z = 1.959963984540054
    p = successes / total
    denominator = 1 + z * z / total
    center = (p + z * z / (2 * total)) / denominator
    margin = z * sqrt(p * (1 - p) / total + z * z / (4 * total * total)) / denominator
    return [_round(max(0, center - margin)), _round(min(1, center + margin))]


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
    """Commit of the measured source; a Kaggle run reads SOURCE.json written by kaggle_run.py."""
    source = ROOT / "SOURCE.json"
    if source.is_file():
        return json.loads(source.read_text(encoding="utf-8"))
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
    parser.add_argument("--ner-scope", choices=("kazakh", "cyrillic", "all"), default=None,
                        help="candidate model scope (default: the shipped MODEL_SCOPE)")
    parser.add_argument("--ner-require-upper", action="store_true", help="candidate: drop entities without capitals")
    parser.add_argument("--ner-threshold", type=float, default=None,
                        help="transformer candidate: minimum entity confidence (fixed on development data)")
    parser.add_argument("--per-sample", action="store_true",
                        help="also write per-sample counts (no text) for paired comparisons (paired_bootstrap.py)")
    parser.add_argument("--exclude-seen-by", nargs="*", default=None, metavar="SHA256",
                        help="test: also exclude texts these reference models were trained on (paired systems)")
    parser.add_argument("--training-budget", nargs="*", default=None, metavar="LANG=N",
                        help="scaling step of the candidate (QR-03): its development and test budgets follow")
    args = parser.parse_args()
    storage_root = resolve_storage_root(args.storage_root, repo_root=ROOT)
    storage = CloudStorage(storage_root) if storage_root is not None else None
    cache_dir = args.cache if args.cache is not None else (None if storage is not None else default_cache)
    registry = load_registry()
    if args.only and set(args.only) - {item["id"] for item in registry["datasets"]}:
        parser.error("--only contains unregistered datasets")
    registry["sample_budget"] = scaled_budget(registry, args.training_budget)
    if args.ner == "packaged":
        detector = Detector()
        ner = {"model": "packaged", "sha256": detector.ner_model_sha256, "scope": MODEL_SCOPE,
               "models": {MODEL_SHA256: MODEL_LABELS, ORG_MODEL_SHA256: ORG_MODEL_LABELS}}
    elif args.ner == "none":
        detector, ner = Detector(ner_model=None), {"model": "none"}
    else:
        path = Path(args.ner)
        digest = model_digest(path)
        scope = args.ner_scope or MODEL_SCOPE
        labels = json.loads(args.ner_labels)
        if (path / "model.onnx").is_file():  # transformer candidate (evaluation/train_transformer.py)
            from onnx_ner import OnnxNerModel

            model = OnnxNerModel(path, digest, labels=labels, scope=scope, threshold=args.ner_threshold)
        else:
            model = NerModel(path, digest, labels=labels, scope=scope, require_upper=args.ner_require_upper)
        detector = Detector(ner_model=model)
        ner = {"model": path.name, "sha256": digest, "labels": labels, "scope": scope,
               "require_upper": args.ner_require_upper, "threshold": args.ner_threshold}
    digests = tuple(ner["sha256"].split("+")) if ner.get("sha256") else ()
    shingles = repository_shingles()
    learned = (frozenset(learning_texts(registry, cache_dir, storage, digests)) if args.split == "test"
               else frozenset())
    references = (reference_texts(registry, cache_dir, storage, args.exclude_seen_by)
                  if args.split == "test" and args.exclude_seen_by else {})
    blocked = (document_leakage(registered_parts(registry, cache_dir, storage)) if
               any(item["format"] == annotation.FORMAT and (not args.only or item["id"] in args.only)
                   for item in registry["datasets"]) else set())
    selected, skipped_contaminated = [], []
    for item in registry["datasets"]:
        if args.only and item["id"] not in args.only:
            continue
        # Training and development parts never produce quality evidence; test parts never select.
        wanted = test_parts(item) if args.split == "test" else [r for r in parts(item) if r == "development"]
        for part in wanted:
            data = fetch(item, cache_dir, storage=storage)
            selected.append((item, part, data, len(dataset_samples(item, data, part if item.get("split") else None))))
    # Quotas depend on the data only, never on the evaluated model, so every system is scored on the same samples.
    limits = allocate({f"{item['id']}/{part}": size for item, part, _, size in selected},
                      {f"{item['id']}/{part}": item["language"] for item, part, _, _ in selected},
                      role_budget(registry, args.split))
    results = []
    for item, part, data, size in selected:
        if _contaminated(item, digests):
            skipped_contaminated.append(f"{item['id']}/{part}")
            continue
        paired = learned.union(*(texts for name, texts in references.items() if name != item["id"]))
        limit = limits[f"{item['id']}/{part}"]
        print(f"{item['id']}/{part}: evaluating {limit} of {size} samples", flush=True)
        result = evaluate(item, data, detector, shingles, part if item.get("split") else None, args.language_mode,
                          frozenset(paired), limit, per_sample=args.per_sample, blocked=blocked)
        result["part"], result["part_samples"], result["budget_samples"] = part, size, limit
        print(json.dumps(result["metrics"], ensure_ascii=False), flush=True)
        results.append(result)
    report = {
        "generated": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "privacyguard": __version__, "policy": POLICY_VERSION, "rule_inventory_sha256": rule_inventory(),
        "git": git_state(), "python": platform.python_version(), "platform": platform.platform(),
        "split": args.split, "ner": ner, "sample_budget": registry["sample_budget"],
        "excluded_seen_by": list(args.exclude_seen_by or ()),
        "method": {
            "unit": "entity mention; overlap = any character overlap with a gold mention of the same category",
            "protected_fully": "share of gold mentions completely inside some finding of any category, i.e. hidden",
            "sample_budget": (f"at most {role_budget(registry, args.split)} samples per run, equal quotas per language, then per part, "
                              "chosen by SHA-256 of the normalized text"),
            "leakage_control": ("samples sharing any 8-word shingle with repository text are excluded; test samples "
                                "whose normalized text equals a training or development sample are excluded"),
            "training": ("statistical recognizer trained only on registered training splits "
                         "(evaluation/train_ner.py); rules and model were not changed while test numbers were produced"),
        },
        "results": results, "skipped_contaminated_for_this_model": skipped_contaminated,
        "not_evaluated": registry["not_evaluated"], "excluded": registry["excluded"],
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
