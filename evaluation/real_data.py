"""Reproducible quality measurement on real, licensed, human-annotated test sets.

    python evaluation/real_data.py [--cache DIR] [--output docs/quality/real-data.json]

Every dataset comes from evaluation/datasets.json with a pinned URL and SHA-256 and
must be marked `real`. Files are cached outside the repository. The output holds
aggregate counts only: no dataset text is written.
"""

import argparse
import bz2
import hashlib
import heapq
import io
import json
import os
import platform
import re
import subprocess
import sys
import tempfile
import time
import unicodedata
import urllib.request
import zipfile
from bisect import bisect_left, bisect_right
from collections import Counter, defaultdict, deque
from dataclasses import dataclass, field, replace
from functools import partial
from math import sqrt
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from privacyguard import __version__  # noqa: E402
from privacyguard.detection import PRESIDIO_RULES, Detector  # noqa: E402
from privacyguard.detection_context import CONTEXT_RULES  # noqa: E402
from privacyguard.detection_ner import (  # noqa: E402
    KAZAKH_LETTERS, MODEL_DIR, MODEL_LABELS, MODEL_SCOPE, MODEL_SHA256,
    KK_PERSON_MODEL_SHA256, PERSON_MODEL_LABELS, PERSON_MODEL_SCOPE, PERSON_MODEL_SHA256, NER_RULES,
    ORG_MODEL_LABELS, ORG_MODEL_SCOPE, ORG_MODEL_SHA256,
    NerModel, OnnxNerModel, model_digest,
)
from privacyguard.detection_prose import PROSE_RULES  # noqa: E402
from privacyguard import detection_ner as _detection_ner  # noqa: E402
from privacyguard.detection_rules import BASE_RULES  # noqa: E402
from privacyguard.policies import POLICY_VERSION  # noqa: E402
from privacyguard.segments import Segment  # noqa: E402
from privacyguard.storage import CloudStorage, LocalCacheManager, resolve_storage_root  # noqa: E402
import annotation  # noqa: E402
import provenance  # noqa: E402

# detection.v13 drops lower-case findings of the Kazakh name model; before_after.py runs this harness
# beside older detector trees, which lack the setting (they never dropped them).
MODEL_REQUIRE_UPPER = getattr(_detection_ner, "MODEL_REQUIRE_UPPER", False)


def load_registry() -> dict:
    registry = json.loads((ROOT / "evaluation" / "datasets.json").read_text(encoding="utf-8"))
    ids = set()
    for item in registry["datasets"]:
        if not annotation.slug(item.get("id")) or item["id"] in ids or item.get("format") not in PARSERS:
            raise SystemExit("dataset register contains an invalid or duplicate entry")
        ids.add(item["id"])
        if item.get("role") not in EVALUATION_ROLES | LEARNING_ROLES | REFERENCE_ROLES | {"split"}:
            raise SystemExit(f"dataset {item.get('id')} has no known role")
        check_admission(item)
    return registry


def check_admission(item):
    if "release_report" in (item.get("annotation") or {}):
        check_calibrated_release(item)
    if "reported_in" in item and (item.get("role") != "held_out" or not isinstance(item["reported_in"], str)
                                  or not re.fullmatch(r"docs/quality/[a-zA-Z0-9_/-]+\.json", item["reported_in"])):
        raise SystemExit("invalid exposure receipt")
    split = item.get("split")
    standard = {"training": 70, "development": 15, "held_out": 15}
    if (item["role"] == "split") != (split is not None) or (split is not None and (
            not isinstance(split, dict) or not set(split) <= EVALUATION_ROLES | LEARNING_ROLES
            or not all(type(value) is int and value > 0 for value in split.values())
            or sum(split.values()) != 100
            or (split != standard and not item.get("split_exception")))):
        raise SystemExit(f"dataset {item['id']} has an invalid split")
    if item["format"] == "factrueval" and (not split or "reported_before" not in split or "held_out" in split):
        raise SystemExit("FactRuEval requires a reported_before reserve")
    roles = set(parts(item))
    if (item.get("real") is not True or not item.get("licence") or not item.get("provenance")
            or not annotation.language(item.get("language"))
            or item.get("public_redistribution") is not True
            or not (private_release(item) if "private_release" in item else annotation.https(item.get("url")))
            or not annotation.https(item.get("licence_url"))
            or not isinstance(item.get("sha256"), str) or not annotation.SHA256.fullmatch(item["sha256"])
            or ("training" in roles and type(item.get("deployable_training")) is not bool)):
        raise SystemExit(f"dataset {item['id']} has incomplete source or rights admission")
    obligations = item.get("obligations", [])
    if (not isinstance(obligations, list) or not all(
            isinstance(entry, str) and re.fullmatch(r"(attribution|licence):\S.{2,300}", entry) for entry in obligations)
            or not isinstance(item.get("teacher_models", []), list)):
        raise SystemExit(f"dataset {item['id']} has malformed obligations")
    if "source_family" in item and not annotation.slug(item.get("source_family")):
        raise SystemExit(f"dataset {item['id']} has malformed source_family")
    masked = item.get("schema_masked_labels")
    if masked is not None and (
            not isinstance(masked, list) or not masked or "training" not in roles
            or item.get("language") != "kk"
            or not all(isinstance(label, str) and label.strip() for label in masked)
            or set(masked) & (set(item.get("labels", {})) | set(item.get("auxiliary_labels") or {}))):
        raise SystemExit(f"dataset {item['id']} has malformed schema_masked_labels")
    # Alternative releases of the same learning text (re-annotations, subsets) form a release
    # family: training-only, never protected, and never combined in one corpus (`train_ner.prepare`).
    if "release_family" in item and (not annotation.slug(item.get("release_family")) or roles != {"training"}):
        raise SystemExit(f"dataset {item['id']} has a malformed or non-training release_family")
    labels = item.get("annotation")
    if (not isinstance(labels, dict) or not isinstance(labels.get("method"), str) or not labels["method"].strip()
            or labels.get("coverage") not in {"complete", "partial", "unlabeled"}
            or type(labels.get("human_verified")) is not bool
            or type(labels.get("ai_verified", False)) is not bool
            or type(labels.get("self_verified", False)) is not bool
            or (roles - {"training"} - REFERENCE_ROLES and (labels["coverage"] != "complete"
                                                             or not (labels["human_verified"]
                                                                     or labels.get("ai_verified"))))
            or (roles & REFERENCE_ROLES and (labels["coverage"] != "complete" or not (
                labels["human_verified"] or labels.get("ai_verified") or labels.get("self_verified"))))
            or (labels.get("ai_verified") and (item["format"] != annotation.AI_FORMAT
                                               or not item.get("teacher_models")
                                               or not isinstance(labels.get("quality_report"), str)
                                               or labels["human_verified"]
                                               or labels.get("self_verified")))
            or (item["format"] == annotation.AI_FORMAT and not labels.get("ai_verified"))
            or (labels.get("self_verified") and (item["format"] != annotation.AGENT_FORMAT
                                                 or roles != {"reference"}
                                                 or labels["coverage"] != "complete"
                                                 or labels["human_verified"]
                                                 or labels.get("ai_verified")
                                                 or not isinstance(labels.get("annotator"), str)
                                                 or not labels["annotator"].strip()
                                                 or not isinstance(labels.get("quality_report"), str)
                                                 or not labels["quality_report"].strip()))
            or (item["format"] == annotation.AGENT_FORMAT and not labels.get("self_verified"))
            or (item["format"] == annotation.RESEARCH_FORMAT and roles != {"training"})):
        raise SystemExit(f"dataset {item['id']} has annotations unsuitable for its roles")
    if item["format"] in annotation.DOCUMENT_FORMATS:
        check_document_entry(item)


def check_document_entry(item):
    if (not item.get("provenance") or not annotation.language(item.get("language"))
            or not annotation.slug(item.get("domain"))
            or not (isinstance(item.get("domains", []), list)
                    and all(annotation.slug(value) for value in item.get("domains", [])))
            or not (private_release(item) if "private_release" in item else annotation.https(item.get("url")))
            or not all(annotation.https(item.get(key)) for key in
                       ("licence_url", "content_licence_url", "rights_review_url"))
            or item.get("public_redistribution") is not True
            or (item.get("auxiliary_labels") is not None and (
                not isinstance(item.get("auxiliary_labels"), dict)
                or any(key != label or label not in annotation.AUXILIARY_CONTRAST
                       for key, label in item["auxiliary_labels"].items())
            ))
            or not isinstance(item.get("labels"), dict) or not item["labels"]
            or any(key != label or label not in annotation.TARGETS for key, label in item["labels"].items())):
        raise SystemExit(f"dataset {item['id']} has incomplete document admission")


def check_calibrated_release(item):
    """Bind the actual AI release to its workflow, immutable teachers and calibration."""
    try:
        labels = item["annotation"]
        cal, release = (json.loads((ROOT / labels[k]).read_bytes())
                        for k in ("quality_report", "release_report"))
        summaries = list(release["releases"].values()) if "releases" in release else [release["release"]]
        teachers = {m["id"]: m for m in provenance._models()["annotation_models"]}
        fingerprint = hashlib.sha256(json.dumps(cal, ensure_ascii=False, sort_keys=True).encode()).hexdigest()
        if (cal["training_gate_passed"] is True and cal["protocol"] == release["protocol"] == "ai-annotation-v3"
                and release["language"] == item["language"] == cal.get("language", "ru" if cal.get("profile") == "russian-ft" else None)
                and release["calibration_sha256"] == fingerprint
                and any(s["sha256"] == item["sha256"] and s["documents"] == item["parsed_samples"] for s in summaries)
                and set(item["teacher_models"]) == set(cal["teachers"])
                and all(teachers[k]["revision"] == v["revision"] and teachers[k]["deployable_teacher"] is True
                        for k, v in cal["teachers"].items())):
            return
    except (OSError, KeyError, TypeError, ValueError, AttributeError):
        pass
    raise SystemExit("unverified AI release or calibration")


def private_release(item):
    """Location of a document release kept in private research storage instead of a public URL
    (QUALITY.md QR-15): its persistent-storage path, pinned by the entry's SHA-256. Such a release is
    read only on the workstation and in an authorized research runtime that received it."""
    location = item.get("private_release")
    pattern = r"[A-Za-z0-9][A-Za-z0-9._-]*(?:/[A-Za-z0-9][A-Za-z0-9._-]*)+"
    return (item.get("format") in annotation.DOCUMENT_FORMATS and "url" not in item and isinstance(location, dict)
            and location.keys() == {"storage"}
            and all(isinstance(value, str) and re.fullmatch(pattern, value) for value in location.values()))


def training_budget(limits: list[str] | None) -> dict[str, int]:
    """Optional, independent per-language training limits for one experiment."""
    budget = {}
    for limit in limits or ():
        language, _, value = limit.partition("=")
        if (not annotation.language(language) or language in budget
                or not re.fullmatch(r"[0-9]+", value) or int(value) <= 0):
            raise SystemExit("training limits require unique LANG=positive-integer entries")
        budget[language] = int(value)
    return budget


def fetch(item: dict, cache: Path | None, storage: CloudStorage | None = None) -> bytes:
    filename = f"{item['id']}-{item['sha256'][:12]}"
    expected = item["sha256"]
    if private_release(item):
        return private_fetch(item, storage)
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
        if item.get("format") in annotation.DOCUMENT_FORMATS:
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


def private_fetch(item: dict, storage: CloudStorage | None) -> bytes:
    """A private release from persistent storage or, in a research runtime, from the folder named by
    PRIVACYGUARD_PRIVATE_RELEASES that mirrors the storage layout; never downloaded."""
    location = item["private_release"]
    candidates = []
    if storage is not None:
        candidates.append(storage.root / location["storage"])
    folder = os.environ.get("PRIVACYGUARD_PRIVATE_RELEASES")
    if folder:
        candidates.append(Path(folder) / location["storage"])
    for path in candidates:
        if path.is_file():
            data = path.read_bytes()
            if len(data) > annotation.MAX_BYTES or hashlib.sha256(data).hexdigest() != item["sha256"]:
                raise SystemExit(f"checksum mismatch for {item['id']}")
            return data
    raise SystemExit(f"{item['id']} is a private release: configure persistent storage or PRIVACYGUARD_PRIVATE_RELEASES")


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


def parse_tweebank(data: bytes):
    """Tweebank-NER 4-column space-separated BIO file (token -X- -X- label), skipping -DOCSTART-."""
    tokens = []
    for line in data.decode("utf-8").splitlines() + [""]:
        stripped = line.strip()
        if not stripped:
            if tokens:
                yield _align(" ".join(token for token, _ in tokens), tokens)
            tokens = []
            continue
        parts = stripped.split()
        if parts[0] == "-DOCSTART-":
            tokens = []
            continue
        tokens.append((parts[0], parts[-1]))


def parse_redocred(data: bytes):
    """Re-DocRED document-level JSON: join sentences with spaces and map vertexSet token spans."""
    docs = json.loads(data.decode("utf-8"))
    for doc in docs:
        sents = doc.get("sents") or []
        parts: list[str] = []
        tok_offsets: list[list[tuple[int, int]]] = []
        cursor = 0
        for sent in sents:
            sent_offsets: list[tuple[int, int]] = []
            for tok in sent:
                if parts:
                    parts.append(" ")
                    cursor += 1
                start = cursor
                parts.append(tok)
                cursor += len(tok)
                sent_offsets.append((start, cursor))
            tok_offsets.append(sent_offsets)
        text = "".join(parts)
        raw_spans: list[tuple[int, int, str]] = []
        for cluster in doc.get("vertexSet") or []:
            for mention in cluster:
                sid = mention["sent_id"]
                t0, t1 = mention["pos"]
                if 0 <= sid < len(tok_offsets) and 0 <= t0 < t1 <= len(tok_offsets[sid]):
                    s = tok_offsets[sid][t0][0]
                    e = tok_offsets[sid][t1 - 1][1]
                    raw_spans.append((s, e, mention["type"]))
        # Deduplicate exact spans while preserving order
        spans = sorted(set(raw_spans))
        yield text, spans


def parse_wikiner(data: bytes):
    """Publisher WP3 sentences: whitespace-separated word|POS|IOB tokens."""
    with bz2.open(io.BytesIO(data), "rt", encoding="utf-8") as source:
        for line in source:
            tokens = []
            for cell in line.split():
                fields = cell.rsplit("|", 2)
                if (len(fields) != 3 or not fields[0]
                        or not re.fullmatch(r"O|[BI]-(?:PER|ORG|LOC|MISC)", fields[2])):
                    raise SystemExit("invalid WikiNER token or tag")
                tokens.append((fields[0], fields[2]))
            if tokens:
                yield _align(" ".join(word for word, _ in tokens), tokens)


# Acts whose subject is typically a private person (awards, pardons, citizenship, honours):
# excluded from the legislative corpus before any labeling (privacy review of RusLawOD).
PRIVATE_SUBJECT_ACT = re.compile(
    r"награжд|наград|помилов|гражданств|поощрен|благодарност|почетн|почётн|звани|медал|орден", re.IGNORECASE)
_TAG = re.compile(r"<[^>]{1,200}>")
_INITIALS = r"[А-ЯЁ]\.\s?(?:[А-ЯЁ]\.\s?)?"
_SURNAME = r"[А-ЯЁ][а-яё]+(?:-[А-ЯЁ][а-яё]+)?"
# Counts of parser decisions per format, read into audit and preparation receipts (no text).
PARSE_COUNTS: dict[str, Counter] = defaultdict(Counter)


def _signer_forms(signer: str) -> list[str]:
    """Written forms of a signer's name in a Russian act: 'Фамилия И.О.' metadata becomes
    'И.О. Фамилия', 'И.О.Фамилия', 'И.Фамилия' and the metadata form itself."""
    match = re.search(rf"({_SURNAME})\s+({_INITIALS})$|({_INITIALS})\s*({_SURNAME})$", signer.strip())
    if not match:
        return []
    surname = match.group(1) or match.group(4)
    letters = re.findall(r"[А-ЯЁ]", match.group(2) or match.group(3))
    forms = {match.group(0), f"{'.'.join(letters)}. {surname}", f"{'.'.join(letters)}.{surname}",
             f"{'. '.join(letters)}. {surname}", f"{surname} {'.'.join(letters)}.", f"{letters[0]}.{surname}",
             f"{letters[0]}. {surname}"}
    return sorted(forms, key=len, reverse=True)


def _inflected(name: str) -> str:
    """Pattern of a state body's name in any grammatical case: words longer than four letters
    keep their stem and accept up to three final letters ('Правительство Российской Федерации'
    also matches 'Правительству Российской Федерации'); short words match exactly."""
    words = []
    for word in name.split():
        if len(word) > 4 and re.fullmatch(r"[А-ЯЁа-яё]+", word):
            words.append(re.escape(word[:-2]) + r"[а-яё]{0,3}")
        else:
            words.append(re.escape(word))
    return r"[ \t\u00a0]+".join(words)  # never across a line break


_COMPANY_IN_ACT = re.compile(r'(?<!\w)(?:ПАО|ОАО|ЗАО|АО|ООО|НАО)[ \t\u00a0]+'
                             r'(?:«[^«»\r\n]{1,160}»|"[^"\r\n]{1,160}")')


def ruslawod_samples(rows, counts: Counter | None = None, *, companies=False):
    """Distant supervision from publisher metadata, projected onto the act text.

    PERSON: the signer (`signedIPS`) where one of its written forms occurs as whole words.
    ORGANIZATION: the issuing state body (`doc_author_normal_formIPS`, a collegial body, not the
    President's office) where it occurs in any grammatical case (`_inflected`). Every other token
    is unknown (partial labels, QR-02). Acts whose heading names awards, pardons, citizenship or
    honours are excluded before labeling; hyperlink markup is removed; acts without any projected
    mention are skipped."""
    counts = counts if counts is not None else Counter()
    for row in rows:
        text = row.get("textIPS")
        counts["acts"] += 1
        if not isinstance(text, str) or not text.strip():
            counts["acts_without_text"] += 1
            continue
        if PRIVATE_SUBJECT_ACT.search(row.get("headingIPS") or ""):
            counts["acts_excluded_private_subject"] += 1
            continue
        text = _TAG.sub("", text)
        targets = [(re.escape(form), "PER") for form in _signer_forms(row.get("signedIPS") or "")]
        body = (row.get("doc_author_normal_formIPS") or "").strip()
        if len(body.split()) >= 2 and not body.lower().startswith("президент"):
            targets.append((_inflected(body), "ORG"))
        spans, taken = [], set()
        for pattern, label in targets:
            for match in re.finditer(rf"(?<![\w.]){pattern}(?!\w)", text):
                positions = set(range(*match.span()))
                if not positions & taken:
                    taken |= positions
                    spans.append((match.start(), match.end(), label))
        if companies:
            for match in _COMPANY_IN_ACT.finditer(text):
                surface = match.group()
                name = re.split(r'[«"]', surface, maxsplit=1)[1][:-1].strip()
                if not any(char.isalpha() for char in name) or any(i in taken for i in range(*match.span())):
                    counts["company_candidates_rejected"] += 1
                    continue
                spans.append((*match.span(), "ORG"))
                counts["company_mentions_projected"] += 1
        if not spans:
            counts["acts_without_projected_mentions"] += 1
            continue
        counts["acts_labeled"] += 1
        counts["mentions_PER"] += sum(label == "PER" for *_, label in spans)
        counts["mentions_ORG"] += sum(label == "ORG" for *_, label in spans)
        yield text, sorted(spans)


def parse_ruslawod(data: bytes, *, companies=False):
    """One pinned RusLawOD Parquet shard (pyarrow is a research dependency, imported here only)."""
    import pyarrow.parquet

    columns = ["textIPS", "headingIPS", "signedIPS", "doc_author_normal_formIPS"]
    source = pyarrow.parquet.ParquetFile(io.BytesIO(data))
    key = "ruslawod_company" if companies else "ruslawod"
    counts = PARSE_COUNTS[key] = Counter()
    for batch in source.iter_batches(columns=columns):
        yield from ruslawod_samples(batch.to_pylist(), counts, companies=companies)


def parse_openlit(data: bytes):
    """OpenLit A001 paragraph text and human-corrected character spans."""
    counts = PARSE_COUNTS["openlit"] = Counter()
    for row in json.loads(data).values():
        text = row["text"]
        spans = [tuple(span) for span in row["entities"]]
        if not isinstance(text, str):
            raise SystemExit("invalid OpenLit text")
        if any(type(start) is not int or type(end) is not int or not 0 <= start < end <= len(text)
               or not isinstance(label, str) or not label for start, end, label in spans):
            counts["paragraphs_with_invalid_spans"] += 1
            yield text, None
            continue
        yield text, spans


_FEWNERD_TAGS = ("O", "art", "building", "event", "location", "organization", "other", "person", "product")
_WIKIANN_TAGS = ("O", "B-PER", "I-PER", "B-ORG", "I-ORG", "B-LOC", "I-LOC")


def parse_fewnerd(data: bytes):
    """Few-NERD supervised Parquet split (DFKI-SLT/few-nerd): tokens + coarse ner_tags integer ids."""
    import pyarrow.parquet

    table = pyarrow.parquet.read_table(io.BytesIO(data), columns=["tokens", "ner_tags"])
    for tokens, tags in zip(table.column("tokens").to_pylist(), table.column("ner_tags").to_pylist()):
        if not tokens:
            continue
        bio, prev = [], "O"
        for token, tag_id in zip(tokens, tags):
            name = _FEWNERD_TAGS[tag_id] if isinstance(tag_id, int) else str(tag_id)
            if name == "O":
                bio.append((token, "O"))
            else:
                bio.append((token, ("I-" if name == prev else "B-") + name))
            prev = name
        yield _align(" ".join(tokens), bio)


def parse_wikiann(data: bytes):
    """WikiANN / PAN-X Parquet split (unimelb-nlp/wikiann): tokens + BIO ner_tags integer ids."""
    import pyarrow.parquet

    table = pyarrow.parquet.read_table(io.BytesIO(data), columns=["tokens", "ner_tags"])
    for tokens, tags in zip(table.column("tokens").to_pylist(), table.column("ner_tags").to_pylist()):
        if not tokens:
            continue
        bio = [(token, _WIKIANN_TAGS[tag_id] if isinstance(tag_id, int) else str(tag_id))
               for token, tag_id in zip(tokens, tags)]
        yield _align(" ".join(tokens), bio)


def parse_wikigold(data: bytes):
    """WikiGold CoNLL-format file: whitespace-separated token and IOB1 tag, blank line between samples."""
    tokens = []
    for line in data.decode("utf-8").splitlines() + [""]:
        if not line.strip():
            if tokens:
                yield _align(" ".join(token for token, _ in tokens), tokens)
            tokens = []
            continue
        token, _, label = line.rpartition(" ")
        tokens.append((token, label.strip()))


def parse_ener_sec(data: bytes):
    """E-NER US SEC EDGAR filings (terenceau1/E-NER-Dataset): IOB1 tokens grouped by -DOCSTART- filings.
    Emits sentence samples (each joined cleanly) while preserving IOB1 entity boundaries."""
    tokens: list[tuple[str, str]] = []
    for raw_line in data.decode("utf-8", errors="strict").splitlines() + [""]:
        line = raw_line.strip()
        if line.startswith("-DOCSTART-"):
            if tokens:
                yield _align(" ".join(token for token, _ in tokens), tokens)
                tokens = []
            continue
        if not line:
            if tokens:
                yield _align(" ".join(token for token, _ in tokens), tokens)
                tokens = []
            continue
        parts_row = line.rsplit(None, 1)
        if len(parts_row) == 2:
            tokens.append((parts_row[0], parts_row[1]))


_KZ_LEGAL_COMPANY_KK = re.compile(
    r'(?:«[^«»\r\n]{2,140}»|"[^"\r\n]{2,140}")[ \t\u00a0]+(?:ЖШС|АҚ|ҚҚ|ӨК|МКК|КММ|РМҚК|ҰАҚ)\b'
    r'|(?<!\w)(?:ЖШС|АҚ|ҚҚ|ӨК|МКК|КММ|РМҚК|ҰАҚ)[ \t\u00a0]+(?:«[^«»\r\n]{2,140}»|"[^"\r\n]{2,140}")'
    r'|Қазақстан Республикасының[ \t\u00a0]+[А-ЯӘҒҚҢӨҰҮҺІа-яәғқңөұүһі\- ]{4,90}(?:министрлігі|агенттігі|комитеті|департаменті|банкі|соты|прокуратурасы|үкіметі)'
)
_KZ_LEGAL_COMPANY_RU = re.compile(
    r'(?<!\w)(?:ТОО|АО|НАО|ПАО|ООО|ОАО|ЗАО|ГКП|ГККП|РГП|РГКП|КГУ|ГУ|ОФ|ЧУ)[ \t\u00a0]+(?:«[^«»\r\n]{2,140}»|"[^"\r\n]{2,140}")'
    r'|Министерств[аоуе]\w*[ \t\u00a0]+[А-Яа-яЁё\- ,]{4,90}Республики Казахстан'
    r'|Комитет[ауе]?\w*[ \t\u00a0]+[А-Яа-яЁё\- ,]{4,90}Министерства[ \t\u00a0]+[А-Яа-яЁё\- ]{4,70}'
)


def parse_mapa(data: bytes, *, language: str = "en"):
    """MAPA EUR-Lex sensitive-entity release (joelniklaus/mapa JSONL, one split for all languages).

    Keeps the sentences of one language. ORGANISATION and ADDRESS come from the coarse layer.
    The coarse PERSON layer also covers titles, roles, professions, ages and nationalities, so
    PERSON_NAME is rebuilt from the fine-grained name tags (family, given and initial names) inside
    one coarse PERSON entity: adjacent name tokens form one personal-name span."""
    for line in data.decode("utf-8").splitlines():
        if not line.strip():
            continue
        row = json.loads(line)
        if row.get("language") != language:
            continue
        tokens, coarse, fine = row["tokens"], row["coarse_grained"], row["fine_grained"]
        if not tokens or not len(tokens) == len(coarse) == len(fine):
            PARSE_COUNTS["mapa"]["invalid_json"] += 1
            continue
        bio, previous_name = [], False
        for index, (token, tag, detail) in enumerate(zip(tokens, coarse, fine)):
            kind = tag[2:] if tag[:2] in ("B-", "I-") else None
            name = kind == "PERSON" and detail[:2] in ("B-", "I-") and "NAME" in detail[2:]
            if name:
                start = not previous_name or tag.startswith("B-")
                bio.append((token, ("B-" if start else "I-") + "PERSON_NAME"))
            elif kind in ("ORGANISATION", "ADDRESS"):
                bio.append((token, tag))
            else:
                bio.append((token, "O"))
            previous_name = name
        yield _align(" ".join(tokens), bio)


def _gzip_lines(data: bytes, counts: Counter):
    """Lines of a gzip stream. The pinned kz-legal object (SHA-256 verified, 811,879,589 bytes) ends
    without a gzip end-of-stream marker; complete lines before that point are kept and the
    truncation is counted, so a partial final record is never parsed."""
    import gzip

    with gzip.open(io.BytesIO(data), "rt", encoding="utf-8", errors="replace") as source:
        while True:
            try:
                line = source.readline()
            except EOFError:
                counts["truncated_stream"] += 1
                return
            if not line:
                return
            if not line.endswith("\n"):
                # Final line without a newline: complete only when the stream closed cleanly.
                try:
                    source.read(1)
                except EOFError:
                    counts["truncated_stream"] += 1
                    return
            yield line


def parse_kz_legal(data: bytes, *, lang: str = "kk"):
    """Kazakhstan Legal Corpus (kurumikz/kazakhstan_legal_corpus, ODC-BY 1.0): official zan.gov.kz acts.
    Distant-supervision extraction of explicit corporate and state-body organization spans (partial labels)."""
    pattern = _KZ_LEGAL_COMPANY_KK if lang == "kk" else _KZ_LEGAL_COMPANY_RU
    field_candidates = ("kk", "kaz", "kazakh", "text_kk") if lang == "kk" else ("ru", "rus", "russian", "text_ru")
    counts = PARSE_COUNTS[f"kz_legal_{lang}"] = Counter()
    for line in _gzip_lines(data, counts):
        line = line.strip()
        if not line:
            continue
        counts["records"] += 1
        try:
            row = json.loads(line)
        except ValueError:
            counts["invalid_json"] += 1
            continue
        text = ""
        for key in field_candidates:
            val = row.get(key)
            if isinstance(val, str) and val.strip():
                text = val
                break
        if not text:
            counts["missing_text"] += 1
            continue
        if PRIVATE_SUBJECT_ACT.search(text[:400]):
            counts["excluded_private_subject"] += 1
            continue
        chunks = [p.strip() for p in re.split(r"\n+|(?<=[.!?])\s+(?=[А-ЯЁӘҒҚҢӨҰҮҺІ«\"])", text) if p.strip()]
        for para in chunks:
            if not (40 <= len(para) <= 1500):
                continue
            spans, taken = [], set()
            for m in pattern.finditer(para):
                pos = set(range(*m.span()))
                if not (pos & taken):
                    taken |= pos
                    spans.append((m.start(), m.end(), "ORG"))
            if spans:
                counts["paragraphs_labeled"] += 1
                counts["mentions_ORG"] += len(spans)
                yield para, sorted(spans)


# Kazakh Legal Text Chunks (distant training trial of 2026-12-04, withdrawn because the release repeats the acts
# of kk-adilet-r2-20261204; see the acquisition candidate): deterministic distant labels from the detection.v13
# rules (organization: Kazakh state bodies and legal forms; person: initialled names and Kazakh
# patronymics). Unlabelled tokens stay unknown (partial labels, QR-02).
KK_LEGAL_DISTANT_RULES = {
    "ORG": ("prose.org.state.maslikhat.kk.v1", "prose.org.state.akimat.kk.v1", "prose.org.state.central.kk.v1",
            "prose.org.state.local.kk.v1", "prose.org.state.quoted.kk.v1", "prose.org.legal.prefix.v1",
            "prose.org.legal.suffix.v1"),
    "PER": ("prose.person.initial.cyrillic.v1", "prose.person.initials.v1", "prose.person.patronymic.v1"),
}
KK_LEGAL_CANDIDATE = "kazakh-legal-text-chunks"
KK_LEGAL_SENTENCES_PER_ACT = 40
_KK_ACT = re.compile(r"https://adilet\.zan\.kz/kaz/docs/([A-Z]\w{4,14})")
_KK_LOCAL_ACT = re.compile(r"V\d\d([A-Z]{1,3})\d{4,10}")
# A sentence ends at . ! ? ; after a lower-case letter, digit, quote or bracket and before a capital or
# quote, so initials ("А.Б. Сапаров") never split a sentence; the release lost spaces between sentences.
_KK_SENTENCE_END = re.compile(r"(?<=[a-zа-яёәғқңөұүһі0-9»\")][.!?;])\s*(?=[A-ZА-ЯЁӘҒҚҢӨҰҮҺІ«\"])")


def _kk_distant_patterns():
    import regex

    # An older detector tree (before_after.py baseline) lacks the detection.v13 rules: its labels are
    # poorer, but the sentences, and so every leakage decision, stay the same.
    by_id = {rule.rule_id: rule for rule in PROSE_RULES}
    return [(label, regex.compile(by_id[rule_id].pattern, regex.IGNORECASE | regex.VERSION0))
            for label, ids in KK_LEGAL_DISTANT_RULES.items() for rule_id in ids if rule_id in by_id]


def kk_distant_spans(text: str, patterns) -> list[tuple[int, int, str]]:
    """Longest non-overlapping rule matches (value group when present), longest first."""
    found = []
    for label, pattern in patterns:
        group = "value" if "value" in pattern.groupindex else 0
        for match in pattern.finditer(text, overlapped=True, timeout=10):
            start, end = match.span(group)
            if start < end:
                found.append((start, end, label))
    spans, taken = [], set()
    for start, end, label in sorted(found, key=lambda s: (s[0] - s[1], s[0], s[2])):
        positions = set(range(start, end))
        if not positions & taken:
            taken |= positions
            spans.append((start, end, label))
    return sorted(spans)


def kk_sentence_key(sentence: str) -> str:
    """Identity of a learning sentence in a pinned learning selection (no text in the register)."""
    return hashlib.sha256(sentence.encode("utf-8")).hexdigest()[:16]


def kk_legal_sentences(data: bytes, excluded: frozenset[str] = frozenset(), *, exclude_regions: bool = True,
                       counts: Counter | None = None, labels: bool = True,
                       excluded_sentences: frozenset[str] = frozenset(), source_order: bool = False):
    """(act code, sentence, distant spans) of the Kazakh Legal Text Chunks release in a fixed order.

    `excluded` acts are skipped; with `exclude_regions` so is every local act of a region one of them comes
    from (the 2026-12-04 trial heuristic). Acts about private subjects (awards, citizenship, pardons) are
    always skipped. Each act gives its first KK_LEGAL_SENTENCES_PER_ACT sentences in SHA-256 order, chosen
    without looking at labels, with the distant labels found in them (possibly none); a chosen sentence whose
    `kk_sentence_key` is in `excluded_sentences` is dropped without replacement, so exclusions never change
    which other sentences are chosen."""
    counts = Counter() if counts is None else counts
    reserved_regions = ({match.group(1) for record in excluded if (match := _KK_LOCAL_ACT.fullmatch(record))}
                        if exclude_regions else set())
    patterns = _kk_distant_patterns() if labels else []
    by_act = defaultdict(list)
    for row in json.loads(data.decode("utf-8")):
        by_act[row["source"]].append(row)
    for source in sorted(by_act):
        counts["acts"] += 1
        match = _KK_ACT.fullmatch(source.rstrip("/"))
        if not match:
            counts["acts_without_adilet_code"] += 1
            continue
        record = match.group(1)
        local = _KK_LOCAL_ACT.fullmatch(record)
        if record in excluded or (local and local.group(1) in reserved_regions):
            counts["acts_reserved_for_evaluation"] += 1
            continue
        rows = sorted(by_act[source], key=lambda row: row["chunk_id"])
        if KK_PRIVATE_SUBJECT.search(rows[0]["doc_id"] + "\n" + rows[0]["text"][:300]):
            counts["acts_excluded_private_subject"] += 1
            continue
        sentences = {}
        for row in rows:
            for line in row["text"].splitlines():
                for sentence in _KK_SENTENCE_END.split(line):
                    sentence = sentence.strip()
                    if 25 <= len(sentence) <= 1500:
                        sentences.setdefault(sentence, None)
        if not sentences:
            counts["acts_without_sentences"] += 1
            continue
        counts["acts_used"] += 1
        chosen = sorted(sentences, key=lambda text: hashlib.sha256(text.encode("utf-8")).hexdigest())
        chosen = chosen[:KK_LEGAL_SENTENCES_PER_ACT]
        if source_order:
            selected = set(chosen)
            chosen = [sentence for sentence in sentences if sentence in selected]
        for sentence in chosen:
            if excluded_sentences and kk_sentence_key(sentence) in excluded_sentences:
                counts["sentences_excluded_for_leakage"] += 1
                continue
            spans = kk_distant_spans(sentence, patterns) if labels else []
            counts["sentences_labelled" if spans else "sentences_unlabelled"] += 1
            counts["mentions_ORG"] += sum(label == "ORG" for *_, label in spans)
            counts["mentions_PER"] += sum(label == "PER" for *_, label in spans)
            yield record, sentence, spans


def kk_legal_exclusions() -> tuple[frozenset[str], bool, frozenset[str]]:
    """Acts and sentences the learning source never reads, and whether whole regions follow the acts: the
    cohort and reserve of kk-adilet-r2-20261204 (`reserved_records`) plus, once a cohort-disjoint learning
    selection is pinned (`learning_selection`: evaluation/kk_legal_selection.py with its SHA-256), the acts and
    sentences it excluded; without a pinned selection the 2026-12-04 region heuristic applies."""
    candidate = next(item for item in load_registry()["acquisition_candidates"] if item["id"] == KK_LEGAL_CANDIDATE)
    selection = candidate.get("learning_selection")
    excluded = set(candidate["reserved_records"])
    if not selection:
        return frozenset(excluded), True, frozenset()
    module = ROOT / "evaluation" / "kk_legal_selection.py"
    if hashlib.sha256(module.read_bytes()).hexdigest() != selection["module_sha256"]:
        raise SystemExit("the pinned Kazakh legal learning selection differs from its registered SHA-256")
    namespace: dict = {}
    exec(compile(module.read_bytes(), str(module), "exec"), namespace)  # pinned data module, no imports
    return (frozenset(excluded | set(namespace["EXCLUDED_RECORDS"])), False,
            frozenset(namespace["EXCLUDED_SENTENCES"]))


def parse_kk_legal_chunks(data: bytes):
    """Kazakh Legal Text Chunks (Arailym-tleubayeva/LegalRAG): Adilet acts in Kazakh, chunks joined in order,
    without the acts of `kk_legal_exclusions` (see `kk_legal_sentences`)."""
    excluded, regions, sentences = kk_legal_exclusions()
    counts = PARSE_COUNTS["kk_legal_chunks"] = Counter()
    for _, sentence, spans in kk_legal_sentences(data, excluded, exclude_regions=regions, counts=counts,
                                                 excluded_sentences=sentences):
        yield sentence, spans


KK_PRIVATE_SUBJECT = re.compile(r"марапат|азаматтығ|кешірім|құрметті|наград|помилов|гражданств", re.IGNORECASE)


def parse_masc(data: bytes):
    """Open American National Corpus MASC 3.0.0 GrAF XML archive (CC BY 3.0 US).

    Resolves all -ne.xml annotations through their declared dependency graph (-penn.xml -> -seg.xml)
    to exact UTF-8 character offsets in each .txt file, flattens overlapping spans (preferring
    target org/person over location, then longer spans), and chunks documents at blank lines or
    safe newline boundaries that never split an entity span.
    """
    import xml.etree.ElementTree as ET

    ns_id = "{http://www.w3.org/XML/1998/namespace}id"
    counts = PARSE_COUNTS["masc"] = Counter()
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        names = set(zf.namelist())
        ne_files = sorted(n for n in names if n.endswith("-ne.xml"))
        if not ne_files:
            raise ValueError("MASC archive contains no -ne.xml files")
        for nf in ne_files:
            base = nf[:-7]
            txt_name, seg_name = base + ".txt", base + "-seg.xml"
            if txt_name not in names or seg_name not in names:
                counts["missing_companion"] += 1
                continue
            txt = zf.read(txt_name).decode("utf-8")
            regions: dict[str, tuple[int, int]] = {}
            for el in ET.fromstring(zf.read(seg_name)).iter():
                if el.tag.endswith("region") and "anchors" in el.attrib:
                    rid = el.attrib.get(ns_id) or el.attrib.get("id")
                    parts = el.attrib["anchors"].split()
                    if rid and len(parts) == 2:
                        regions[rid] = (int(parts[0]), int(parts[1]))
            ne_root = ET.fromstring(zf.read(nf))
            node_regions: dict[str, list[tuple[int, int]]] = defaultdict(list)
            for dep_el in ne_root.iter():
                if dep_el.tag.endswith("dependsOn"):
                    dep_path = base + dep_el.attrib.get("f.id", "").replace("f.", "-") + ".xml"
                    if dep_path not in names:
                        continue
                    for el in ET.fromstring(zf.read(dep_path)).iter():
                        if el.tag.endswith("node"):
                            nid = el.attrib.get(ns_id) or el.attrib.get("id")
                            for ch in el:
                                if ch.tag.endswith("link") and "targets" in ch.attrib:
                                    for t in ch.attrib["targets"].split():
                                        if t in regions:
                                            node_regions[nid].append(regions[t])
            edges: dict[str, list[str]] = defaultdict(list)
            for el in ne_root.iter():
                if el.tag.endswith("edge"):
                    edges[el.attrib["from"]].append(el.attrib["to"])
                elif el.tag.endswith("node"):
                    nid = el.attrib.get(ns_id) or el.attrib.get("id")
                    for ch in el:
                        if ch.tag.endswith("link") and "targets" in ch.attrib:
                            for t in ch.attrib["targets"].split():
                                if t in regions:
                                    node_regions[nid].append(regions[t])
            raw_spans = []
            for el in ne_root.iter():
                if el.tag.endswith("a") and el.attrib.get("label") in ("person", "org", "location"):
                    lbl = el.attrib["label"]
                    ref = el.attrib.get("ref")
                    pts = list(node_regions.get(ref, []))
                    for nxt in edges.get(ref, []):
                        pts.extend(node_regions.get(nxt, []))
                    if not pts:
                        counts["unanchored"] += 1
                        continue
                    s, e = min(a for a, _ in pts), max(b for _, b in pts)
                    if 0 <= s < e <= len(txt):
                        while s < e and txt[s].isspace():
                            s += 1
                        while e > s and txt[e - 1].isspace():
                            e -= 1
                        if s < e:
                            raw_spans.append((s, e, lbl))
                    else:
                        counts["oob"] += 1
            # Flatten overlaps: prefer longer spans, and target org/person over location on ties.
            prio = {"org": 0, "person": 1, "location": 2}
            raw_spans.sort(key=lambda sp: (sp[0], -(sp[1] - sp[0]), prio[sp[2]]))
            spans: list[tuple[int, int, str]] = []
            last_e = -1
            for s, e, lbl in raw_spans:
                if s < last_e:
                    counts["overlaps_dropped"] += 1
                    continue
                spans.append((s, e, lbl))
                last_e = e
            breaks = [0]
            last = 0
            for m in re.finditer(r"\n\s*\n|\n", txt):
                pos = m.end()
                is_para = m.group(0).count("\n") >= 2
                if (is_para and pos - last >= 120) or (pos - last >= 600):
                    if not any(s < pos < e for s, e, _ in spans):
                        breaks.append(pos)
                        last = pos
            breaks.append(len(txt))
            for a, b in zip(breaks, breaks[1:]):
                seg = txt[a:b]
                if not seg.strip():
                    continue
                ls = len(seg) - len(seg.lstrip())
                rs = len(seg.rstrip())
                ca, cb = a + ls, a + rs
                seg_clean = txt[ca:cb]
                seg_spans = [(s - ca, e - ca, lbl) for s, e, lbl in spans if ca <= s and e <= cb]
                counts["chunks"] += 1
                yield seg_clean, seg_spans
            counts["docs"] += 1


def parse_conllu_text(data: bytes):
    """Yield unlabeled sentences from `# text = ...` lines of a CoNLL-U treebank (QR-02)."""
    for line in data.decode("utf-8").splitlines():
        if line.startswith("# text = "):
            text = line[len("# text = "):].strip()
            if text:
                yield text, []


def parse_parquet_text(data: bytes):
    """Yield unlabeled non-empty `text` documents from a Parquet release (QR-02)."""
    import pyarrow.parquet as pq

    table = pq.read_table(io.BytesIO(data), columns=["text"])
    for text in table.column("text").to_pylist():
        cleaned = (text or "").strip()
        if cleaned:
            yield cleaned, []


def parse_opennyai_spacy(data: bytes):
    """OpenNyAI Indian Legal NER spaCy DocBin (Legal-NLP-EkStep/legal_NER, Apache-2.0).

    Yields each preamble or judgment document with exact character spans. Because PETITIONER,
    RESPONDENT, and PRECEDENT mix persons with states/organizations, the registry maps only the
    unambiguous person/organization/GPE classes and treats the dataset as partial coverage."""
    import spacy
    from spacy.tokens import DocBin

    counts = PARSE_COUNTS["opennyai_spacy"] = Counter()
    nlp = spacy.blank("en")
    db = DocBin().from_bytes(data)
    for doc in db.get_docs(nlp.vocab):
        text = doc.text
        spans = [(ent.start_char, ent.end_char, ent.label_) for ent in doc.ents
                 if 0 <= ent.start_char < ent.end_char <= len(text)]
        counts["docs"] += 1
        counts["spans"] += len(spans)
        yield text, spans


PARSERS = {"uner": parse_uner, "kaznerd": parse_kaznerd, "tab": parse_tab, "factrueval": parse_factrueval,
           "conll_archive": parse_conll_archive, "conll": parse_conll, "tweebank": parse_tweebank,
           "redocred": parse_redocred, "wikiner": parse_wikiner,
           "ruslawod": parse_ruslawod, "fewnerd": parse_fewnerd, "wikiann": parse_wikiann,
           "ruslawod_company": partial(parse_ruslawod, companies=True), "openlit": parse_openlit,
           "wikigold": parse_wikigold, "ener_sec": parse_ener_sec, "mapa": parse_mapa, "masc": parse_masc,
           "conllu_text": parse_conllu_text, "parquet_text": parse_parquet_text,
           "opennyai_spacy": parse_opennyai_spacy,
           "kz_legal_kk": partial(parse_kz_legal, lang="kk"),
           "kz_legal_ru": partial(parse_kz_legal, lang="ru"),
           "kk_legal_chunks": parse_kk_legal_chunks,
           annotation.FORMAT: annotation.release_rows,
           annotation.RESEARCH_FORMAT: partial(annotation.release_rows, release_format=annotation.RESEARCH_FORMAT),
           annotation.AI_FORMAT: partial(annotation.release_rows, release_format=annotation.AI_FORMAT),
           annotation.AGENT_FORMAT: partial(annotation.release_rows, release_format=annotation.AGENT_FORMAT)}
EVALUATION_ROLES = frozenset({"held_out", "reported_before"})
LEARNING_ROLES = frozenset({"training", "development"})
# AI-verified (R1) and single-agent self-verified (R2) references (QR-15): research evidence, never E1 or qualification.
REFERENCE_ROLES = frozenset({"reference"})
# Parts whose text no learning part may contain.
PROTECTED_ROLES = EVALUATION_ROLES | REFERENCE_ROLES
# A Kazakh organization head word (ministry, committee, akimat, maslikhat, party, university,
# fund, company...) with its case and possessive endings. A span of another class that contains
# one names an organization inside it: a position («... партиясының төрағасы»), a venue or an
# event. The annotation guide labels that organization; KazNERD labels the whole span as
# POSITION, FACILITY or EVENT, so its tokens are masked, never negative (`schema_masked_labels`).
KK_ORGANIZATION_HEAD = re.compile(
    r"(?<!\w)(?:министрлі|агентті|комитет|департамент|басқарма|әкімді|мәслихат|кеңес(?!ші)|партия|ұйым"
    r"|университет|институт|академия|орталығ|орталық|қоры|қорын|қорға|банк|компания|корпорация"
    r"|қоғам(?!дық)|серіктест|мекеме|кәсіпор|аурухана|емхана|мектеб|мектеп|колледж|театр|бірлест|одағ|палата"
    r"|инспекция|прокуратура|соты|сотын|сотқа|холдинг|концерн|газет|телеарна|комиссия|парламент|сенат"
    r"|мәжіліс|үкімет|филиал|штаб|училище|лицей|гимназия|фабрика|зауыт|комбинат|клуб)\w*",
    re.IGNORECASE)


def embedded_organization(text: str) -> bool:
    return KK_ORGANIZATION_HEAD.search(text) is not None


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
    documents = item.get("format") in annotation.DOCUMENT_FORMATS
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
    """Every parsed sample of one registered entry; an incomplete parse fails closed
    (`require_complete_source`)."""
    try:
        PARSE_COUNTS.pop(item["format"], None)
        samples = list(PARSERS[item["format"]](data))
        require_complete_source(item, PARSE_COUNTS.get(item["format"], {}), len(samples), len(data))
        if item["format"] in annotation.DOCUMENT_FORMATS:
            declared = item["labels"].keys() | (item.get("auxiliary_labels") or {}).keys()
            for doc in samples:
                annotation.require(doc.targets == declared, "UNDECLARED_CATEGORY")
                annotation.require(doc.language == item["language"], "UNDECLARED_LANGUAGE")
                annotation.require(doc.domain in item.get("domains", [item["domain"]]), "UNDECLARED_DOMAIN")
                if item["annotation"]["coverage"] == "unlabeled":
                    annotation.require(not doc.mentions, "UNEXPECTED_ANNOTATION")
        return samples
    except annotation.AnnotationError as exc:
        raise SystemExit(f"invalid document release: {exc}") from None


def require_complete_source(item: dict, counts: dict, samples: int, data_len: int) -> list[str]:
    """Fail closed on a truncated, corrupt, empty or unexpectedly short parse of a registered source.

    The only tolerated incomplete source is a learning-only entry quarantined for upstream corruption
    (`quarantined_corrupt_source`): it never trains a deployable model and is never protected or
    evaluated. Its issues are returned so callers can report them."""
    issues = _source_issues(counts, samples, data_len, item.get("parsed_samples"))
    if item.get("quarantined_corrupt_source") and set(parts(item)) & PROTECTED_ROLES:
        raise SystemExit(f"{item['id']}: a quarantined corrupt source cannot hold protected parts")
    if issues and not item.get("quarantined_corrupt_source"):
        raise SystemExit(f"{item['id']}: incomplete or corrupt source ({'; '.join(issues)}): "
                         "no corpus, leakage decision or evaluation result is produced")
    return issues


def registered_parts(registry, cache, storage=None):
    loaded = []
    for item in registry["datasets"]:
        PARSE_COUNTS.pop(item["format"], None)
        data = fetch(item, cache, storage)
        samples = registered_samples(item, data)
        counts = PARSE_COUNTS.pop(item["format"], Counter())
        if counts:
            PARSE_COUNTS[item["id"]] = counts
        loaded.append((item, samples, partition(item, samples)))
    return loaded


def streamed_parts(registry, cache, storage=None):
    """`registered_parts` for `document_leakage` without materializing legacy entries: document
    releases are loaded whole, every other entry is parsed lazily when its samples are read."""
    def lazy(item):
        yield from iter_samples(item, fetch(item, cache, storage))

    for item in registry["datasets"]:
        if item["format"] in annotation.DOCUMENT_FORMATS:
            samples = registered_samples(item, fetch(item, cache, storage))
            yield item, samples, partition(item, samples)
        else:
            yield item, lazy(item), None


def document_leakage(loaded, *, entity_context: bool = True):
    """Exclude conflicting document samples before training or scoring, even across register entries.

    Match past corpora conservatively, regardless of the recorded model exposure. Group identifiers
    link source families and revisions in the new format. Legacy samples only provide text.
    Sub-document line and 8-word shingle matches use the same boilerplate-aware and length-aware
    thresholds as `ContaminationScan` and `NearDuplicateIndex`, so formulaic administrative/legal
    headers and recurring statutory clauses do not falsely block independent documents.
    """
    loaded = list(loaded)  # entries only: lazily parsed samples are read once, below
    if not any(item["format"] in annotation.DOCUMENT_FORMATS for item, _, _ in loaded):
        return set()
    # Releases of one training-only release family are one source for cross-entry collisions;
    # every other entry, and every protected part, stays its own source.
    family = {item["id"]: item.get("release_family") or item["id"] for item, _, _ in loaded}
    # A source digest equal to a registered dataset's own digest names a whole multi-document
    # source file, not one document: such documents are compared by their text below.
    dataset_digests = {item.get("sha256") for item, _, _ in loaded} - {None}
    by_digest = {item["sha256"]: item["id"] for item, _, _ in loaded if item.get("sha256")}
    origin_of: dict[tuple[str, str, str], str] = {}  # protected document -> dataset it was cut from

    def sources(owners) -> int:
        return len({(family[item], role) for item, role, _ in owners})
    doc_whole: dict[str, set[tuple[str, str, str]]] = defaultdict(set)
    doc_lines: dict[str, set[tuple[str, str, str]]] = defaultdict(set)
    doc_shingles: dict[str, set[tuple[str, str, str]]] = defaultdict(set)
    doc_word_count: dict[tuple[str, str, str], int] = {}
    # v3: lines and shingles of long non-training documents that carry an annotated mention.
    entity_lines: dict[tuple[str, str, str], set[str]] = {}
    entity_shingles: dict[tuple[str, str, str], set[str]] = {}
    doc_shingle_count: dict[tuple[str, str, str], int] = {}
    source_owners = defaultdict(set)
    identical_documents = defaultdict(list)
    blocked = set()
    for item, samples, roles in loaded:
        if item["format"] not in annotation.DOCUMENT_FORMATS:
            continue
        for doc, role in zip(samples, roles):
            owner = (item["id"], role, doc.document_id)
            if role != "training" and by_digest.get(doc.source_sha256) not in (None, item["id"]):
                origin_of[owner] = by_digest[doc.source_sha256]
            text, spans = doc
            whole = normalized(text)
            words = whole.split()
            doc_word_count[owner] = len(words)
            if entity_context and role != "training" and len(words) >= DOCUMENT_MIN_WORDS:
                entity_lines[owner], entity_shingles[owner] = entity_context_keys(text, target_spans(item, spans))
            identical_documents[whole].append(owner)
            if whole:
                doc_whole[whole].add(owner)
            for line in {normalized(ln) for ln in text.splitlines()}:
                if line and (len(words) < DOCUMENT_MIN_WORDS or len(line.split()) >= MIN_LINE_MATCH_WORDS):
                    doc_lines[line].add(owner)
            sh_set = {" ".join(words[i:i + 8]) for i in range(len(words) - 7)} if len(words) >= 8 else set()
            doc_shingle_count[owner] = len(sh_set)
            for key in sh_set:
                doc_shingles[key].add(owner)
            for attribute in ("source_group", "source_record", "source_sha256"):
                if attribute == "source_sha256" and doc.source_sha256 in dataset_digests:
                    continue
                source_owners[attribute, getattr(doc, attribute)].add(owner)
    for owners in identical_documents.values():
        # A duplicated document cannot inflate support or narrow a confidence interval. The same
        # document once in each release of one family is an alternative labelling, not a copy.
        if len(owners) > 1 and (sources(owners) > 1 or len({item for item, _, _ in owners}) < len(owners)):
            blocked.update(owners)
    for index in (source_owners, doc_whole):
        for owners in index.values():
            if sources(owners) > 1:
                blocked.update(owners)
    # Cross-release document-vs-document sub-document overlap (substantive lines & 8-shingles)
    cross_line_words: Counter[tuple[str, str, str]] = Counter()
    for line, owners in doc_lines.items():
        if len(owners) <= BOILERPLATE_SHINGLE_DF and sources(owners) > 1:
            wlen = len(line.split())
            for owner in owners:
                cross_line_words[owner] += wlen
                if len(owners) - 1 <= ENTITY_CONTEXT_MAX_DF and line in entity_lines.get(owner, ()):
                    blocked.add(owner)
                if (doc_word_count[owner] < DOCUMENT_MIN_WORDS
                        or (len(owners) <= DOCUMENT_RARE_LINE_MAX_DF and wlen >= DOCUMENT_RARE_LINE_MIN_WORDS)):
                    blocked.add(owner)
    for owner, wcount in cross_line_words.items():
        if doc_word_count[owner] >= DOCUMENT_MIN_WORDS and wcount / max(1, doc_word_count[owner]) >= DOCUMENT_LINE_OVERLAP_SHARE:
            blocked.add(owner)
    cross_sh_hits: Counter[tuple[str, str, str]] = Counter()
    for sh, owners in doc_shingles.items():
        if len(owners) <= BOILERPLATE_SHINGLE_DF and sources(owners) > 1:
            for owner in owners:
                cross_sh_hits[owner] += 1
                if doc_word_count[owner] < DOCUMENT_MIN_WORDS or (
                        len(owners) - 1 <= ENTITY_CONTEXT_MAX_DF and sh in entity_shingles.get(owner, ())):
                    blocked.add(owner)
    for owner, scount in cross_sh_hits.items():
        if doc_word_count[owner] >= DOCUMENT_MIN_WORDS and scount / max(1, doc_shingle_count[owner]) >= DOCUMENT_SHINGLE_OVERLAP_SHARE:
            blocked.add(owner)
    # Training documents matching legacy text lose only the matching lines (`train_ner.prepare`);
    # development, test, and reference documents are checked against legacy sources with
    # boilerplate-aware DF filtering consistent with ContaminationScan.
    legacy_line_df: Counter[str] = Counter()
    legacy_sh8_df: Counter[str] = Counter()
    # Matches of a protected document inside the dataset it was cut from are its own source text.
    origin_ids = set(origin_of.values())
    origin_line_df: dict[str, Counter[str]] = defaultdict(Counter)
    origin_sh8_df: dict[str, Counter[str]] = defaultdict(Counter)
    for item, samples, _ in loaded:
        if item["format"] in annotation.DOCUMENT_FORMATS:
            continue
        if item.get("quarantined_corrupt_source"):
            continue
        origin = item["id"] if item["id"] in origin_ids else None
        for text, _ in samples:
            whole = normalized(text)
            if whole in doc_whole:
                blocked.update(owner for owner in doc_whole[whole]
                               if owner[1] != "training" and origin_of.get(owner) != item["id"])
            if whole in doc_lines:
                legacy_line_df[whole] += 1
                if origin:
                    origin_line_df[whole][origin] += 1
            if "\n" in text:
                for ln in {normalized(line) for line in text.splitlines()}:
                    if ln != whole and ln in doc_lines:
                        legacy_line_df[ln] += 1
                        if origin:
                            origin_line_df[ln][origin] += 1
            words = whole.split()
            if len(words) >= 8:
                for sh in {" ".join(words[i:i + 8]) for i in range(len(words) - 7)} & doc_shingles.keys():
                    legacy_sh8_df[sh] += 1
                    if origin:
                        origin_sh8_df[sh][origin] += 1
    leg_line_words: Counter[tuple[str, str, str]] = Counter()
    for line, line_df in legacy_line_df.items():
        wlen = len(line.split())
        for owner in doc_lines[line]:
            if owner[1] == "training":
                continue
            df = line_df - origin_line_df.get(line, {}).get(origin_of.get(owner), 0)
            if 0 < df <= BOILERPLATE_SHINGLE_DF:
                leg_line_words[owner] += wlen
                if df <= ENTITY_CONTEXT_MAX_DF and line in entity_lines.get(owner, ()):
                    blocked.add(owner)
                if (doc_word_count[owner] < DOCUMENT_MIN_WORDS
                        or (df <= DOCUMENT_RARE_LINE_MAX_DF and wlen >= DOCUMENT_RARE_LINE_MIN_WORDS)):
                    blocked.add(owner)
    for owner, wcount in leg_line_words.items():
        if doc_word_count[owner] >= DOCUMENT_MIN_WORDS and wcount / max(1, doc_word_count[owner]) >= DOCUMENT_LINE_OVERLAP_SHARE:
            blocked.add(owner)
    leg_sh_hits: Counter[tuple[str, str, str]] = Counter()
    for sh, sh_df in legacy_sh8_df.items():
        for owner in doc_shingles[sh]:
            if owner[1] == "training":
                continue
            df = sh_df - origin_sh8_df.get(sh, {}).get(origin_of.get(owner), 0)
            if 0 < df <= BOILERPLATE_SHINGLE_DF:
                leg_sh_hits[owner] += 1
                if doc_word_count[owner] < DOCUMENT_MIN_WORDS or (
                        df <= ENTITY_CONTEXT_MAX_DF and sh in entity_shingles.get(owner, ())):
                    blocked.add(owner)
    for owner, scount in leg_sh_hits.items():
        if doc_word_count[owner] >= DOCUMENT_MIN_WORDS and scount / max(1, doc_shingle_count[owner]) >= DOCUMENT_SHINGLE_OVERLAP_SHARE:
            blocked.add(owner)
    return blocked


def without_document_leakage(loaded, blocked):
    for item, samples, roles in loaded:
        if item["format"] not in annotation.DOCUMENT_FORMATS:
            yield item, samples, roles
            continue
        kept = [(sample, role) for sample, role in zip(samples, roles) if
                (item["id"], role, sample.document_id) not in blocked]
        yield item, [sample for sample, _ in kept], [role for _, role in kept]


# Optional sampling limits ----------------------------------------------------------

def quotas(sizes: dict, budget: int) -> dict:
    """Samples per dataset part within a role budget: equal shares, each capped by the part's
    size, the unused remainder shared among the larger parts (water-filling)."""
    quota, left, waiting = {}, budget, deque(sorted(sizes, key=lambda name: (sizes[name], name)))
    while waiting:
        share, extra = divmod(left, len(waiting))
        if sizes[waiting[0]] <= share:
            name = waiting.popleft()
            quota[name] = sizes[name]
            left -= sizes[name]
            continue
        for index, name in enumerate(waiting):
            quota[name] = share + (index < extra)
        break
    return quota


def allocate(sizes: dict, languages: dict, budget) -> dict:
    """Optional sampling by language, then corpus. Unspecified languages keep all rows."""
    if budget is None:
        return dict(sizes)
    totals = Counter()
    for name, size in sizes.items():
        totals[languages[name]] += size
    if isinstance(budget, dict):
        shares = {language: min(size, budget.get(language, size)) for language, size in totals.items()}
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
    digest = lambda row: hashlib.sha256(normalized(key(row)).encode("utf-8")).digest()
    if limit * 10 < len(rows):
        return heapq.nsmallest(limit, rows, key=digest)
    return sorted(rows, key=digest)[:limit]


# Leakage control ----------------------------------------------------------------

def _words(text: str) -> list[str]:
    return re.findall(r"\w+", unicodedata.normalize("NFKC", text).casefold())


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


def mention_signature(text, spans):
    """Compare annotations on normalized duplicates, including repeated occurrences of a name."""
    return tuple(sorted((len(normalized(text[:start]).split()), normalized(text[start:end]), label)
                        for start, end, label in spans))


# Thresholds come from the single leakage policy (provenance.LEAKAGE_POLICY, QR-04).
_POLICY = provenance.LEAKAGE_POLICY
BOILERPLATE_SHINGLE_DF = _POLICY["boilerplate_shingle_df"]
NEAR_DUPLICATE_JACCARD = _POLICY["near_duplicate_jaccard"]
NEAR_DUPLICATE_CONTAINMENT = _POLICY["near_duplicate_containment"]
SHORT_CHAR_NGRAM_JACCARD = _POLICY["short_char_ngram_jaccard"]
MIN_LINE_MATCH_WORDS = _POLICY["min_line_match_words"]
# Long multi-paragraph legal/administrative documents share routine headers, signatures, and
# statutory phrases. Below DOCUMENT_MIN_WORDS (short/sentence samples), any single non-boilerplate
# line or 8-word shingle excludes an evaluated sample. At or above DOCUMENT_MIN_WORDS, sub-document
# exclusion of an evaluated document requires >= 20% substantive word/shingle overlap, a rare verbatim
# >= 40-word paragraph, or a substantive shared line or shingle covering an annotated mention
# (entity context, v3); whole-document exact/normalized and near-duplicate checks always apply.
# Learning text admitted into a corpus never gets the long-document relaxation (v3).
DOCUMENT_MIN_WORDS = _POLICY["document_min_words"]
DOCUMENT_LINE_OVERLAP_SHARE = _POLICY["document_line_overlap_share"]
DOCUMENT_SHINGLE_OVERLAP_SHARE = _POLICY["document_shingle_overlap_share"]
DOCUMENT_RARE_LINE_MIN_WORDS = _POLICY["document_rare_line_min_words"]
DOCUMENT_RARE_LINE_MAX_DF = _POLICY["document_rare_line_max_df"]
ENTITY_CONTEXT_MAX_DF = _POLICY["entity_context_max_df"]
FATAL_PARSE_COUNTS = frozenset({"truncated_stream", "invalid_json", "paragraphs_with_invalid_spans"})


def stable_shingles(words: list[str], k: int = 8) -> set[bytes]:
    """Deterministic 8-byte digests of k-word shingles (process-independent)."""
    if len(words) < k:
        return set()
    return {hashlib.blake2b(" ".join(words[i:i + k]).encode("utf-8"), digest_size=8).digest()
            for i in range(len(words) - k + 1)}


def char_ngrams(norm: str, n: int = 4) -> set[bytes]:
    """Deterministic character n-grams over normalized text for short near-duplicate checks."""
    if len(norm) < n:
        return set()
    return {hashlib.blake2b(norm[i:i + n].encode("utf-8"), digest_size=8).digest()
            for i in range(len(norm) - n + 1)}


def line_keys(text: str, *, min_words: int = 1) -> set[str]:
    """Normalized whole text plus every non-empty line with at least `min_words` words."""
    keys = set()
    whole = normalized(text)
    if whole and len(whole.split()) >= min_words:
        keys.add(whole)
    if "\n" in text:
        for line in text.splitlines():
            key = normalized(line)
            if key and len(key.split()) >= min_words:
                keys.add(key)
    return keys


class NearDuplicateIndex:
    """Multi-level leakage index separating exact, normalized, line (substantive vs boilerplate),
    8-word shingles (substantive vs boilerplate), and lexical near-duplicates (Jaccard / partial
    containment / short edits). Boilerplate matches never mask substantive or near-duplicate hits."""

    def __init__(self, *, boilerplate_df: int = BOILERPLATE_SHINGLE_DF, max_posting_df: int = 25):
        self.boilerplate_df = boilerplate_df
        self.max_posting_df = max_posting_df
        self.exact: dict[bytes, set[str]] = defaultdict(set)
        self.normalized: dict[str, set[str]] = defaultdict(set)
        self.line_normalized: dict[str, set[str]] = defaultdict(set)
        self.line_normalized_df: Counter[str] = Counter()
        self.shingle_8: dict[bytes, set[str]] = defaultdict(set)
        self.shingle_8_df: Counter[bytes] = Counter()
        self.shingle_5_postings: dict[bytes, list[int]] = defaultdict(list)
        self.short_char_postings: dict[bytes, list[int]] = defaultdict(list)
        self._records: list[tuple[str, frozenset[str], frozenset[bytes] | None]] = []
        self._finalized = False
        self._boilerplate_8: set[bytes] = set()
        self._boilerplate_lines: set[str] = set()

    def add(self, owner: str, text: str) -> None:
        stripped = text.strip()
        if not stripped:
            return
        self._finalized = False
        self.exact[hashlib.sha256(stripped.encode("utf-8")).digest()].add(owner)
        norm = normalized(text)
        if not norm:
            return
        self.normalized[norm].add(owner)
        words = norm.split()
        doc_lines: set[str] = set()
        if len(words) >= MIN_LINE_MATCH_WORDS:
            doc_lines.add(norm)
        if "\n" in text:
            for line in text.splitlines():
                lkey = normalized(line)
                if lkey and len(lkey.split()) >= MIN_LINE_MATCH_WORDS:
                    doc_lines.add(lkey)
        for lkey in doc_lines:
            self.line_normalized[lkey].add(owner)
            self.line_normalized_df[lkey] += 1
        if len(words) >= 8:
            for sh in stable_shingles(words, 8):
                self.shingle_8[sh].add(owner)
                self.shingle_8_df[sh] += 1
        idx = len(self._records)
        token_set = frozenset(words)
        cgrams = frozenset(char_ngrams(norm, 4)) if 4 <= len(words) <= 8 else None
        self._records.append((owner, token_set, cgrams))
        if len(words) >= 5:
            for sh in stable_shingles(words, 5):
                postings = self.shingle_5_postings[sh]
                if len(postings) <= self.max_posting_df:
                    postings.append(idx)
        if cgrams:
            # Bottom-16 MinHash signature over deterministic char 4-gram digests.
            for gram in sorted(cgrams)[:16]:
                postings = self.short_char_postings[gram]
                if len(postings) <= self.max_posting_df:
                    postings.append(idx)

    def finalize(self) -> None:
        if self._finalized:
            return
        self._boilerplate_8 = {sh for sh, df in self.shingle_8_df.items() if df > self.boilerplate_df}
        self._boilerplate_lines = {ln for ln, df in self.line_normalized_df.items() if df > self.boilerplate_df}
        for sh in [k for k, v in self.shingle_5_postings.items() if len(v) > self.max_posting_df]:
            del self.shingle_5_postings[sh]
        for gram in [k for k, v in self.short_char_postings.items() if len(v) > self.max_posting_df]:
            del self.short_char_postings[gram]
        self._finalized = True

    def match_detail(self, text: str, *, exclude_owner: str | None = None, check_near: bool = True,
                     relax_long_documents: bool = False) -> tuple[str | None, set[str], float]:
        """Return (match_kind, matched_owners, similarity_score) for the strongest match.

        By default (learning text queried against protected text, v3 `learning_side`), any
        substantive shared line or 8-word shingle is a match whatever the query length. Only an
        evaluated document may pass `relax_long_documents=True` to get the long-document share rule."""
        self.finalize()
        stripped = text.strip()
        if not stripped:
            return None, set(), 0.0

        def _other(owners: set[str]) -> set[str]:
            if exclude_owner is None:
                return set(owners)
            return {o for o in owners if o != exclude_owner}

        eh = hashlib.sha256(stripped.encode("utf-8")).digest()
        if eh in self.exact:
            hit = _other(self.exact[eh])
            if hit:
                return "exact", hit, 1.0
        norm = normalized(text)
        if not norm:
            return None, set(), 0.0
        if norm in self.normalized:
            hit = _other(self.normalized[norm])
            if hit:
                return "normalized", hit, 1.0
        words = norm.split()
        is_long_doc = relax_long_documents and len(words) >= DOCUMENT_MIN_WORDS
        boilerplate_line_hits: set[str] = set()
        boilerplate_sh8_hits: set[str] = set()

        # Sub-document line matching (whole query matching a line of a multi-line indexed doc,
        # or any line of a multi-line query matching an indexed line/doc).
        sub_line_hits: set[str] = set()
        sub_line_words = 0
        rare_long_line_hit = False
        if norm in self.line_normalized:
            hit = _other(self.line_normalized[norm])
            if hit:
                if norm in self._boilerplate_lines:
                    boilerplate_line_hits |= hit
                else:
                    sub_line_hits |= hit
                    sub_line_words += len(words)
                    if (self.line_normalized_df[norm] <= DOCUMENT_RARE_LINE_MAX_DF
                            and len(words) >= DOCUMENT_RARE_LINE_MIN_WORDS):
                        rare_long_line_hit = True
        if "\n" in text:
            for lkey in {normalized(line) for line in text.splitlines()}:
                lwords = lkey.split()
                if not lkey or lkey == norm or len(lwords) < MIN_LINE_MATCH_WORDS:
                    continue
                hit = set()
                if lkey in self.normalized:
                    hit |= _other(self.normalized[lkey])
                if lkey in self.line_normalized:
                    hit |= _other(self.line_normalized[lkey])
                if not hit:
                    continue
                if lkey in self._boilerplate_lines:
                    boilerplate_line_hits |= hit
                else:
                    sub_line_hits |= hit
                    sub_line_words += len(lwords)
                    if (self.line_normalized_df.get(lkey, 1) <= DOCUMENT_RARE_LINE_MAX_DF
                            and len(lwords) >= DOCUMENT_RARE_LINE_MIN_WORDS):
                        rare_long_line_hit = True
        if sub_line_hits:
            if not is_long_doc or rare_long_line_hit or (sub_line_words / max(1, len(words))) >= DOCUMENT_LINE_OVERLAP_SHARE:
                return "line_normalized", sub_line_hits, 1.0
            boilerplate_line_hits |= sub_line_hits

        if len(words) >= 8:
            doc_shingles = stable_shingles(words, 8)
            substantive_hits: set[str] = set()
            substantive_count = 0
            for sh in doc_shingles:
                owners = self.shingle_8.get(sh)
                if not owners:
                    continue
                hit = _other(owners)
                if not hit:
                    continue
                if sh in self._boilerplate_8:
                    boilerplate_sh8_hits |= hit
                else:
                    substantive_hits |= hit
                    substantive_count += 1
            if substantive_hits:
                if not is_long_doc or (substantive_count / max(1, len(doc_shingles))) >= DOCUMENT_SHINGLE_OVERLAP_SHARE:
                    return "shingle_8_substantive", substantive_hits, 1.0
                boilerplate_sh8_hits |= substantive_hits

        if check_near and len(words) >= 4:
            # Near-duplicate lexical verification via rare 5-word shingles (always runs even if boilerplate matched)
            candidates: Counter[int] = Counter()
            if len(words) >= 5:
                for sh in stable_shingles(words, 5):
                    for idx in self.shingle_5_postings.get(sh, ()):
                        candidates[idx] += 1
            token_set = frozenset(words)
            best_kind: str | None = None
            best_score = 0.0
            best_owners: set[str] = set()
            min_shared_shingles = 1 if len(words) <= 9 else 2
            for idx, count in candidates.items():
                if count < min_shared_shingles:
                    continue
                owner, other_tokens, _ = self._records[idx]
                if exclude_owner is not None and owner == exclude_owner:
                    continue
                inter = len(token_set & other_tokens)
                if not inter:
                    continue
                union = len(token_set | other_tokens)
                jacc = inter / union
                min_len = min(len(token_set), len(other_tokens))
                cont = inter / min_len
                if jacc >= NEAR_DUPLICATE_JACCARD and jacc >= best_score:
                    if best_kind != "near_duplicate_jaccard" or jacc > best_score:
                        best_owners = {owner}
                    else:
                        best_owners.add(owner)
                    best_kind, best_score = "near_duplicate_jaccard", jacc
                elif min_len >= 6 and cont >= NEAR_DUPLICATE_CONTAINMENT and cont > best_score:
                    best_kind, best_score = "near_duplicate_containment", cont
                    best_owners = {owner}
            if best_kind is not None:
                return best_kind, best_owners, round(best_score, 4)
            # Short sentences (4..8 words): catch 1-word typos/inflections via bottom-16 char 4-grams
            if 4 <= len(words) <= 8:
                cgrams = frozenset(char_ngrams(norm, 4))
                if cgrams:
                    c_cand: Counter[int] = Counter()
                    for gram in sorted(cgrams)[:16]:
                        for idx in self.short_char_postings.get(gram, ()):
                            c_cand[idx] += 1
                    for idx, count in c_cand.items():
                        if count < 3:
                            continue
                        owner, _, other_cgrams = self._records[idx]
                        if other_cgrams is None or (exclude_owner is not None and owner == exclude_owner):
                            continue
                        inter = len(cgrams & other_cgrams)
                        jacc = inter / len(cgrams | other_cgrams)
                        if jacc >= SHORT_CHAR_NGRAM_JACCARD:
                            best_owners.add(owner)
                            best_score = max(best_score, jacc)
                    if best_owners:
                        return "near_duplicate_short", best_owners, round(best_score, 4)
        if boilerplate_line_hits:
            return "line_normalized_boilerplate", boilerplate_line_hits, 1.0
        if boilerplate_sh8_hits:
            return "shingle_8_boilerplate", boilerplate_sh8_hits, 1.0
        return None, set(), 0.0

    def match(self, text: str, *, exclude_owner: str | None = None, check_near: bool = True,
              relax_long_documents: bool = False) -> str | None:
        kind, _, _ = self.match_detail(text, exclude_owner=exclude_owner, check_near=check_near,
                                       relax_long_documents=relax_long_documents)
        return kind


def _contaminated(item: dict, digests) -> bool:
    return any(digest in item.get("contaminated_for", ()) for digest in digests)


def learning_parts(registry: dict, digests=(), *, model_exposure: set[str] | None = None):
    """(entry, part) of every text the evaluated model may have seen: all training and development
    parts, and every part of an entry whose register record lists one of the detector's model digests
    in `contaminated_for` (trained before the split; part None = the whole entry).
    Sources quarantined for upstream corruption (`quarantined_corrupt_source: true`) are skipped
    ONLY when the evaluated model lineage has no exposure to them; if the model IS exposed to a
    quarantined corrupt source, it stays in the scan so the incomplete source fails closed."""
    exp = model_exposure or set()
    for item in registry["datasets"]:
        contaminated = _contaminated(item, digests)
        learning = [part for part in parts(item) if part in LEARNING_ROLES]
        if not contaminated and not learning:
            continue
        if item.get("quarantined_corrupt_source"):
            is_exposed = contaminated or any(
                provenance.exposed(p, item["id"], exp) for p in (*learning, "auxiliary", "training")
            )
            if not is_exposed:
                continue
        for part in ([None] if contaminated or not item.get("split") else learning):
            yield item, part


def quarantined_learning_sources(registry: dict, digests=(), *, model_exposure: set[str] | None = None) -> list[str]:
    """Quarantined corrupt training sources excluded from scanning because the evaluated lineage never saw them."""
    exp = model_exposure or set()
    skipped = []
    for item in registry["datasets"]:
        if not item.get("quarantined_corrupt_source"):
            continue
        contaminated = _contaminated(item, digests)
        learning = [part for part in parts(item) if part in LEARNING_ROLES]
        is_exposed = contaminated or any(
            provenance.exposed(p, item["id"], exp) for p in (*learning, "auxiliary", "training")
        )
        if not is_exposed:
            skipped.append(item["id"])
    return sorted(skipped)


def iter_samples(item: dict, data: bytes, part: str | None = None):
    """Stream the (text, spans) of one part. Unsplit entries (and whole entries) are parsed lazily,
    so a multi-gigabyte learning source is never materialized; a split needs every sample to
    assign its near-duplicate groups, and only small entries are split."""
    if part is not None and item.get("split"):
        yield from dataset_samples(item, data, part)
    elif item["format"] in annotation.DOCUMENT_FORMATS:
        yield from registered_samples(item, data)
    else:
        yield from PARSERS[item["format"]](data)


SCAN_VERSION = _POLICY["scan_version"]
# Decision levels, strongest first. Substantive/near-duplicate kinds exclude a sample;
# boilerplate-only kinds are reported only so formulaic headers/legal clauses do not exclude
# independent documents while never masking genuine duplicates or near duplicates.
# `entity_context` ranks after every v2 kind, so a sample decided `entity_context` is one that only
# the v3 entity-context rule excludes (before/after counts in `scan_audit`).
SCAN_KINDS = ("exact", "normalized", "line_normalized", "shingle_8_substantive", "near_duplicate_jaccard",
              "near_duplicate_containment", "near_duplicate_short", "entity_context",
              "line_normalized_boilerplate", "shingle_8_boilerplate")
DUPLICATE_KINDS = frozenset({"exact", "normalized", "line_normalized"})
NEAR_DUPLICATE_KINDS = frozenset({"shingle_8_substantive", "near_duplicate_jaccard", "near_duplicate_containment",
                                  "near_duplicate_short"})
# v3: an annotated mention of a long evaluated document lies inside a substantive shared line or
# 8-word shingle, so the learning text taught that mention in its context (partial overlap).
CONTEXT_KINDS = frozenset({"entity_context"})
BOILERPLATE_KINDS = frozenset({"line_normalized_boilerplate", "shingle_8_boilerplate"})


def excludes(kind: str | None) -> bool:
    """Whether a leakage decision excludes a sample. Fail closed: every kind except the reported-only
    boilerplate kinds excludes, including a kind this code does not know."""
    return kind is not None and kind not in BOILERPLATE_KINDS


def target_spans(item: dict, spans):
    """Mentions of the categories an entry is evaluated for (its `labels`); dates, places and other
    annotated types are standard language for the entity-context rule."""
    return [span for span in spans or () if span[2] in item.get("labels", {})]


def evaluated_sample(item: dict, sample) -> tuple[str, list]:
    """(text, evaluated-category spans) of a parsed sample or document for `ContaminationScan`."""
    text, spans = sample
    return text, target_spans(item, spans)


def registered_origins(registry: dict) -> dict[str, str]:
    """Register entry id by SHA-256: the whole-source digest of a document release names its origin."""
    return {item["sha256"]: item["id"] for item in registry["datasets"] if item.get("sha256")}


def document_origins(item: dict, sample, origins: dict[str, str]) -> frozenset[str]:
    """Registered datasets a released document was cut from (none for legacy samples). The document is
    not leakage-matched against its own origin; a model that learned from it is exposed instead."""
    if not isinstance(sample, annotation.Document):
        return frozenset()
    origin = origins.get(sample.source_sha256)
    return frozenset({origin} - {item["id"], None})


def origin_exposed_documents(item: dict, part: str, samples, origins: dict[str, str],
                             exposure: set[str]) -> set[tuple]:
    """(dataset, part, document) keys of released documents whose source dataset the evaluated
    lineage learned from (any learning or auxiliary role). Such documents are never scored for it."""
    return {(item["id"], part, sample.document_id) for sample in samples
            if any(provenance.exposed(role, origin, exposure) for origin in document_origins(item, sample, origins)
                   for role in LEARNING_ROLES | {"auxiliary"})}


def mention_surfaces(text: str, spans) -> set[str]:
    """Normalized surfaces (`normalized`) of the annotated mentions of `text`, for mention exposure."""
    surfaces = set()
    for start, end, *_ in spans or ():
        if 0 <= start < end <= len(text):
            surface = normalized(text[start:end])
            if surface:
                surfaces.add(surface)
    return surfaces


def surface_key(surface: str) -> str:
    """Content-free identity of a normalized mention surface in receipts."""
    return hashlib.sha256(surface.encode("utf-8")).hexdigest()[:20]


def mention_words(text: str, spans) -> set[int]:
    """Indices (in `normalized(text).split()`) of the words covered by annotated mentions."""
    covered: set[int] = set()
    for start, end, *_ in spans or ():
        if not 0 <= start < end <= len(text):
            continue
        first = len(normalized(text[:start]).split())
        covered.update(range(first, first + max(1, len(normalized(text[start:end]).split()))))
    return covered


def entity_context_keys(text: str, spans) -> tuple[set[str], set[str]]:
    """Normalized lines and 8-word shingles of `text` that contain an annotated mention."""
    covered = mention_words(text, spans)
    if not covered:
        return set(), set()
    words = normalized(text).split()
    shingles = {" ".join(words[i:i + 8]) for w in covered
                for i in range(max(0, w - 7), min(w, len(words) - 8) + 1)}
    lines, offset = set(), 0
    for line in text.split("\n"):
        end = offset + len(line)
        if any(start < end and offset < stop for start, stop, *_ in spans or ()):
            key = normalized(line)
            if key:
                lines.add(key)
        offset = end + 1
    return lines, shingles


def _peak_rss_mib() -> float | None:
    try:
        import resource
    except ImportError:  # Windows
        return None
    return round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024, 1)


def _source_issues(parse_counts: dict, texts: int, data_len: int, expected: int | None = None) -> list[str]:
    """Detect truncated, corrupt, unexpectedly empty or partially parsed sources (fail-closed
    independence gate). `expected` is the register's pinned `parsed_samples` of the whole entry."""
    issues = []
    for key in sorted(FATAL_PARSE_COUNTS):
        if parse_counts.get(key, 0) > 0:
            issues.append(f"{key}={parse_counts[key]}")
    if data_len > 0 and texts == 0:
        issues.append("zero_samples_from_non_empty_source")
    if expected is not None and texts != expected:
        issues.append(f"parsed_samples={texts}!={expected}")
    return issues


class ContaminationScan:
    """Leakage decisions for evaluated samples against every learning text (QR-04, D-24, D-26).

    The evaluated cohorts (thousands of samples) are indexed and each learning text streams through
    the index once, so memory grows with the evaluated samples only, never with the learning corpus.
    The levels and thresholds match `NearDuplicateIndex`: exact text, normalized text, sub-document
    lines (separated into substantive vs boilerplate by document frequency and, for long documents
    >= DOCUMENT_MIN_WORDS, substantive word share or rare >= 40-word verbatim paragraphs), 8-word
    shingles (separated into substantive vs boilerplate by DF and, for long documents, substantive
    shingle share), lexical Jaccard and containment verified on token sets, and character 4-gram
    Jaccard for sentences of 4 to 8 words.

    Decisions exist only after `complete()` with zero incomplete/corrupt sources: a scan with a
    truncated stream, corrupt JSON/spans, unexpected empty output, missing file, or exception sets
    `state = "incomplete"` and refuses to yield verified decisions.
    """

    def __init__(self, *, boilerplate_df: int = BOILERPLATE_SHINGLE_DF):
        self.boilerplate_df = boilerplate_df
        self._ids: dict[str, int] = {}
        self._words: list[int] = []
        self._sh8_total: list[int] = []
        self._tokens: list[frozenset[str]] = []
        self._cgrams: list[frozenset[bytes] | None] = []
        self._exact: dict[bytes, list[int]] = defaultdict(list)
        self._whole: dict[str, list[int]] = defaultdict(list)
        self._lines: dict[str, list[int]] = defaultdict(list)
        self._sh8: dict[str, list[int]] = defaultdict(list)
        self._sh5: dict[str, list[int]] = defaultdict(list)
        self._short: dict[bytes, list[int]] = defaultdict(list)
        self._line_df: Counter[str] = Counter()
        self._line_owners: dict[str, set[str]] = defaultdict(set)
        self._whole_line_df: Counter[str] = Counter()
        self._whole_line_owners: dict[str, set[str]] = defaultdict(set)
        self._sh8_df: Counter[str] = Counter()
        self._sh8_owners: dict[str, set[str]] = defaultdict(set)
        self._entity_lines: dict[int, set[str]] = defaultdict(set)
        self._entity_sh8: dict[int, set[str]] = defaultdict(set)
        self._hits: dict[int, dict[str, set[str]]] = defaultdict(lambda: defaultdict(set))
        self._best: dict[tuple[int, str], float] = {}
        # Mention exposure (mention-level independence): normalized surface of every evaluated mention ->
        # number of learning texts containing it as a contiguous word sequence; heads index lengths by first word.
        self._surfaces: dict[str, int] = {}
        self._surface_heads: dict[str, set[int]] = defaultdict(set)
        self.sources: list[dict] = []
        self.incomplete_sources: list[dict] = []
        self.quarantined_sources_excluded: list[str] = []
        self.learning_texts = 0
        self.seconds = 0.0
        self.state = "indexing"
        self._decisions: dict[str, tuple[str, list[str]]] | None = None
        # Origin exemption: dataset ids a document release was cut from (`document_origins`). Their
        # texts are the evaluated sample's own source, not learning exposure of it; a model that
        # learned from an origin never gets the part scored (`provenance.exposed` on the origin).
        self._exempt: dict[int, frozenset[str]] = {}
        self._exempt_ids: set[str] = set()
        self._exempt_df: dict[tuple[str, str], Counter[str]] = defaultdict(Counter)

    @staticmethod
    def key(text: str) -> str:
        """Identity of an evaluated sample: decisions depend on its text only."""
        return hashlib.sha256(text.encode("utf-8")).hexdigest()

    def add(self, text: str, spans=None, exempt=frozenset()) -> None:
        """Index one evaluated sample; its annotated `spans` mark the entity contexts of a long document,
        and `exempt` names the registered datasets it was cut from (never matched against it)."""
        if self.state != "indexing":
            raise RuntimeError("evaluated samples are added before scanning")
        key = self.key(text)
        stripped = text.strip()
        if not stripped:
            return
        norm = normalized(text)
        words = norm.split()
        for surface in mention_surfaces(text, spans):
            if surface not in self._surfaces:
                self._surfaces[surface] = 0
                self._surface_heads[surface.split(" ", 1)[0]].add(surface.count(" ") + 1)
        if key in self._ids:
            index = self._ids[key]  # the same text twice keeps only the origins both copies share
            self._exempt[index] = self._exempt.get(index, frozenset()) & frozenset(exempt)
            if spans and len(words) >= DOCUMENT_MIN_WORDS:  # same text annotated twice: union of contexts
                lines, shingles = entity_context_keys(text, spans)
                self._entity_lines[self._ids[key]] |= lines
                self._entity_sh8[self._ids[key]] |= shingles
            return
        index = self._ids[key] = len(self._words)
        if exempt:
            self._exempt[index] = frozenset(exempt)
            self._exempt_ids.update(exempt)
        if spans and len(words) >= DOCUMENT_MIN_WORDS:
            lines, shingles = entity_context_keys(text, spans)
            self._entity_lines[index] |= lines
            self._entity_sh8[index] |= shingles
        self._words.append(len(words))
        self._tokens.append(frozenset(words))
        cgrams = frozenset(char_ngrams(norm, 4)) if 4 <= len(words) <= 8 else None
        self._cgrams.append(cgrams)
        self._exact[hashlib.sha256(stripped.encode("utf-8")).digest()].append(index)
        sh8_set = {" ".join(words[i:i + 8]) for i in range(len(words) - 7)} if len(words) >= 8 else set()
        self._sh8_total.append(len(sh8_set))
        if not norm:
            return
        self._whole[norm].append(index)
        if "\n" in text:
            for line in {normalized(line) for line in text.splitlines()}:
                if line and line != norm and len(line.split()) >= MIN_LINE_MATCH_WORDS:
                    self._lines[line].append(index)
        for shingle in sh8_set:
            self._sh8[shingle].append(index)
        if len(words) >= 5:
            for shingle in {" ".join(words[i:i + 5]) for i in range(len(words) - 4)}:
                self._sh5[shingle].append(index)
        for gram in sorted(cgrams or ())[:16]:  # bottom-16 MinHash signature
            self._short[gram].append(index)

    def _mark(self, indices, kind: str, owner: str, score: float = 1.0) -> None:
        if self._exempt:
            source = owner.split("/", 1)[0]
            indices = [index for index in indices if source not in self._exempt.get(index, ())]
        for index in indices:
            if score >= self._best.get((index, kind), 0.0):
                if score > self._best.get((index, kind), 0.0):
                    self._hits[index][kind].clear()
                self._best[index, kind] = score
                self._hits[index][kind].add(owner)

    def scan(self, owner: str, text: str) -> None:
        """Compare one learning text with every evaluated sample."""
        if self.state == "indexing":
            self.state = "scanning"
        if self.state != "scanning":
            raise RuntimeError("the scan is already complete")
        stripped = text.strip()
        if not stripped:
            return
        self.learning_texts += 1
        source = owner.split("/", 1)[0]
        exempt_source = source in self._exempt_ids
        hits = self._exact.get(hashlib.sha256(stripped.encode("utf-8")).digest())
        if hits:
            self._mark(hits, "exact", owner)
        norm = normalized(text)
        if not norm:
            return
        whole_hits = self._whole.get(norm)
        if whole_hits:
            self._mark(whole_hits, "normalized", owner)
        seen_lines: set[str] = set()
        if norm in self._lines:
            seen_lines.add(norm)
        if "\n" in text:
            for line in {normalized(line) for line in text.splitlines()}:
                if not line or line == norm:
                    continue
                if line in self._lines:
                    seen_lines.add(line)
                if line in self._whole:
                    self._whole_line_df[line] += 1
                    self._whole_line_owners[line].add(owner)
                    if exempt_source:
                        self._exempt_df["whole", line][source] += 1
        for line in seen_lines:
            self._line_df[line] += 1
            self._line_owners[line].add(owner)
            if exempt_source:
                self._exempt_df["line", line][source] += 1
        words = norm.split()
        count = len(words)
        if self._surface_heads:
            found = set()
            for i, word in enumerate(words):
                lengths = self._surface_heads.get(word)
                if lengths:
                    for length in lengths:
                        if i + length <= count:
                            surface = " ".join(words[i:i + length])
                            if surface in self._surfaces:
                                found.add(surface)
            for surface in found:
                self._surfaces[surface] += 1
        if count >= 8:
            for shingle in {" ".join(words[i:i + 8]) for i in range(count - 7)} & self._sh8.keys():
                self._sh8_df[shingle] += 1
                self._sh8_owners[shingle].add(owner)
                if exempt_source:
                    self._exempt_df["sh8", shingle][source] += 1
        if count >= 5:
            candidates: Counter[int] = Counter()
            for shingle in {" ".join(words[i:i + 5]) for i in range(count - 4)} & self._sh5.keys():
                candidates.update(self._sh5[shingle])
            if candidates:
                tokens = frozenset(words)
                for index, shared in candidates.items():
                    if shared < (1 if self._words[index] <= 9 else 2):
                        continue
                    other = self._tokens[index]
                    inter = len(tokens & other)
                    jaccard = inter / len(tokens | other)
                    smaller = min(len(tokens), len(other))
                    if jaccard >= NEAR_DUPLICATE_JACCARD:
                        self._mark((index,), "near_duplicate_jaccard", owner, round(jaccard, 4))
                    elif smaller >= 6 and inter / smaller >= NEAR_DUPLICATE_CONTAINMENT:
                        self._mark((index,), "near_duplicate_containment", owner, round(inter / smaller, 4))
        if 4 <= count <= 8 and self._short:
            cgrams = frozenset(char_ngrams(norm, 4))
            shared_grams: Counter[int] = Counter()
            for gram in sorted(cgrams)[:16]:
                shared_grams.update(self._short.get(gram, ()))
            for index, shared in shared_grams.items():
                other = self._cgrams[index]
                if shared >= 3 and other is not None:
                    jaccard = len(cgrams & other) / len(cgrams | other)
                    if jaccard >= SHORT_CHAR_NGRAM_JACCARD:
                        self._mark((index,), "near_duplicate_short", owner, round(jaccard, 4))

    def scan_source(self, item: dict, part: str | None, data: bytes) -> None:
        """Stream one registered learning part; any truncation, corrupt record, or empty parse
        marks the source incomplete so the scan fails closed."""
        started = time.perf_counter()
        owner = f"{item['id']}/{part or item['role']}"
        PARSE_COUNTS.pop(item["format"], None)
        texts = 0
        for text, _ in iter_samples(item, data, part):
            self.scan(owner, text)
            texts += 1
        counts = dict(PARSE_COUNTS.pop(item["format"], {}))
        # A pinned whole-entry sample count applies when the whole entry streamed (no split part).
        expected = item.get("parsed_samples") if part is None or not item.get("split") else None
        issues = _source_issues(counts, texts, len(data), expected)
        source_entry = {"owner": owner, "sha256": item.get("sha256"), "texts": texts,
                        "parse_counts": counts, "complete": not issues, "issues": issues,
                        "seconds": round(time.perf_counter() - started, 1)}
        self.sources.append(source_entry)
        if issues:
            self.incomplete_sources.append({"owner": owner, "issues": issues})
        self.seconds += time.perf_counter() - started

    def complete(self) -> dict[str, tuple[str, list[str]]]:
        """Resolve every evaluated sample to its strongest level once all learning parts were read.
        Fails closed (state='incomplete') if any scanned source was truncated, corrupt, or empty."""
        if self.state == "complete":
            return self._decisions
        if self.incomplete_sources:
            self.state = "incomplete"
            self._decisions = None
            return {}
        # Resolve sub-document line matches (substantive vs boilerplate, length-aware for long docs)
        sub_line_words: Counter[int] = Counter()
        sub_line_owners: dict[int, set[str]] = defaultdict(set)
        rare_long_line: set[int] = set()

        def effective(index, level, key, owners, df):
            """Owners and document frequency of a match for one sample, without its own origins."""
            exempt = self._exempt.get(index)
            if not exempt:
                return owners, df
            counts = self._exempt_df.get((level, key), {})
            return ({owner for owner in owners if owner.split("/", 1)[0] not in exempt},
                    df - sum(counts.get(source, 0) for source in exempt))

        for line, line_owners in self._line_owners.items():
            wlen = len(line.split())
            for index in self._lines[line]:
                owners, df = effective(index, "line", line, line_owners, self._line_df[line])
                if not owners:
                    continue
                if df > self.boilerplate_df:
                    self._hits[index]["line_normalized_boilerplate"] |= owners
                else:
                    sub_line_words[index] += wlen
                    sub_line_owners[index] |= owners
                    if df <= DOCUMENT_RARE_LINE_MAX_DF and wlen >= DOCUMENT_RARE_LINE_MIN_WORDS:
                        rare_long_line.add(index)
                    if df <= ENTITY_CONTEXT_MAX_DF and line in self._entity_lines.get(index, ()):
                        self._hits[index]["entity_context"] |= owners
        for line, line_owners in self._whole_line_owners.items():
            wlen = len(line.split())
            for index in self._whole[line]:
                owners, df = effective(index, "whole", line, line_owners, self._whole_line_df[line])
                if not owners:
                    continue
                if df > self.boilerplate_df:
                    self._hits[index]["line_normalized_boilerplate"] |= owners
                else:
                    sub_line_words[index] += wlen
                    sub_line_owners[index] |= owners
                    if df <= DOCUMENT_RARE_LINE_MAX_DF and wlen >= DOCUMENT_RARE_LINE_MIN_WORDS:
                        rare_long_line.add(index)
        for index, owners in sub_line_owners.items():
            total_w = max(1, self._words[index])
            if (total_w < DOCUMENT_MIN_WORDS
                    or index in rare_long_line
                    or sub_line_words[index] / total_w >= DOCUMENT_LINE_OVERLAP_SHARE):
                self._hits[index]["line_normalized"] |= owners
            else:
                self._hits[index]["line_normalized_boilerplate"] |= owners
        # Resolve 8-word shingles (substantive vs boilerplate, share-aware for long docs)
        sub_sh8_count: Counter[int] = Counter()
        sub_sh8_owners: dict[int, set[str]] = defaultdict(set)
        for shingle, shingle_owners in self._sh8_owners.items():
            for index in self._sh8[shingle]:
                owners, df = effective(index, "sh8", shingle, shingle_owners, self._sh8_df[shingle])
                if not owners:
                    continue
                if df > self.boilerplate_df:
                    self._hits[index]["shingle_8_boilerplate"] |= owners
                else:
                    sub_sh8_count[index] += 1
                    sub_sh8_owners[index] |= owners
                    if df <= ENTITY_CONTEXT_MAX_DF and shingle in self._entity_sh8.get(index, ()):
                        self._hits[index]["entity_context"] |= owners
        for index, owners in sub_sh8_owners.items():
            total_w = self._words[index]
            total_sh = max(1, self._sh8_total[index])
            if (total_w < DOCUMENT_MIN_WORDS
                    or sub_sh8_count[index] / total_sh >= DOCUMENT_SHINGLE_OVERLAP_SHARE):
                self._hits[index]["shingle_8_substantive"] |= owners
            else:
                self._hits[index]["shingle_8_boilerplate"] |= owners
        decisions = {}
        for key, index in self._ids.items():
            found = self._hits.get(index)
            if found:
                kind = next(kind for kind in SCAN_KINDS if found.get(kind))
                decisions[key] = (kind, sorted(found[kind]))
        self._decisions, self.state = decisions, "complete"
        return decisions

    def decisions(self) -> dict[str, tuple[str, list[str]]]:
        if self.state == "incomplete":
            detail = ", ".join(f"{s['owner']} ({'; '.join(s['issues'])})" for s in self.incomplete_sources)
            raise SystemExit(f"the leakage scan is incomplete ({detail}): no verified evaluation result is produced")
        if self.state != "complete":
            raise SystemExit("the leakage scan did not complete: no evaluation result is produced")
        return self._decisions

    def exposed_surfaces(self) -> dict[str, int]:
        """Learning-text frequency of every evaluated mention surface (0: never seen as a contiguous
        normalized word sequence in any scanned learning text). Only after a complete scan."""
        self.decisions()
        return dict(self._surfaces)

    def receipt(self, fingerprint: str) -> dict:
        decisions = self.decisions()
        return {"version": SCAN_VERSION, "fingerprint": fingerprint, "status": "complete",
                "evaluated_samples": len(self._ids), "learning_texts": self.learning_texts,
                "sources": self.sources, "incomplete_sources": self.incomplete_sources,
                "quarantined_sources_excluded": self.quarantined_sources_excluded,
                "seconds": round(self.seconds, 1), "peak_rss_mib": _peak_rss_mib(),
                "decisions_by_kind": dict(Counter(kind for kind, _ in decisions.values())),
                "mention_surfaces": {"surfaces": len(self._surfaces),
                                     "seen_in_learning_text": sum(1 for df in self._surfaces.values() if df)},
                # Surface identities are hashes only (QR-04): sha256 of the normalized surface -> learning frequency.
                "surface_exposure": {surface_key(surface): df for surface, df in sorted(self._surfaces.items())},
                "decisions": {key: list(value) for key, value in sorted(decisions.items())}}


def scan_fingerprint(sample_keys, sources: list[tuple[str, str]], boilerplate_df: int = BOILERPLATE_SHINGLE_DF) -> str:
    """Binds cached decisions to the evaluated samples (text and annotated spans), the learning parts
    with their SHA-256, the parser and scan code, and the leakage policy; any change gives a new
    fingerprint."""
    digest = hashlib.sha256()
    digest.update(json.dumps({**provenance.LEAKAGE_POLICY, "boilerplate_shingle_df": boilerplate_df},
                             sort_keys=True).encode() + b"\n")
    for path in (Path(__file__), ROOT / "evaluation" / "annotation.py"):
        digest.update(hashlib.sha256(path.read_bytes()).digest())
    for owner, sha in sorted(sources):
        digest.update(f"{owner}\0{sha}\n".encode())
    for key in sorted(set(sample_keys)):
        digest.update(key.encode() + b"\n")
    return digest.hexdigest()


def sample_key(text: str, spans=None, exempt=frozenset()) -> str:
    """Fingerprint identity of an evaluated sample: its text, its entity-context spans and its origins."""
    identity = [text, sorted(tuple(span[:2]) for span in spans or ())] + ([sorted(exempt)] if exempt else [])
    return hashlib.sha256(json.dumps(identity, ensure_ascii=False).encode("utf-8")).hexdigest()


def _receipt_digest(receipt: dict) -> str:
    """Detect accidental cache corruption. The cache remains a trusted local research input."""
    encoded = json.dumps({k: v for k, v in receipt.items() if k != "cache_sha256"},
                         ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def _cached_receipt_valid(cached: dict, fingerprint: str) -> bool:
    """Accept a cached scan receipt only when complete, same version & fingerprint, and zero source issues."""
    if not isinstance(cached, dict):
        return False
    if (cached.get("status") != "complete" or cached.get("version") != SCAN_VERSION
            or cached.get("fingerprint") != fingerprint):
        return False
    if cached.get("incomplete_sources") != []:
        return False
    sources = cached.get("sources")
    if not isinstance(sources, list):
        return False
    for src in sources:
        if not isinstance(src, dict) or src.get("complete") is not True or src.get("issues"):
            return False
        pc = src.get("parse_counts")
        if not isinstance(pc, dict) or any(pc.get(k, 0) != 0 for k in FATAL_PARSE_COUNTS):
            return False
    decisions = cached.get("decisions")
    if not isinstance(decisions, dict) or not isinstance(cached.get("surface_exposure"), dict):
        return False
    if any(not isinstance(entry, list) or len(entry) != 2 or entry[0] not in SCAN_KINDS
           or not isinstance(entry[1], list) or not entry[1] for entry in decisions.values()):
        return False
    if dict(Counter(entry[0] for entry in decisions.values())) != cached.get("decisions_by_kind"):
        return False
    try:
        return cached.get("cache_sha256") == _receipt_digest(cached)
    except (ValueError, RecursionError):
        return False


def contamination_decisions(registry: dict, texts, cache, storage=None, digests=(), *,
                            store: Path | None = None,
                            model_exposure: set[str] | None = None) -> tuple[dict, dict]:
    """Leakage decisions of the evaluated `texts`, reused from `store` when the fingerprint matches.

    A cached receipt is accepted only when complete, bound to the same fingerprint, and free of
    incomplete/corrupt sources; it is written atomically, so a killed job leaves either no receipt
    or a whole one."""
    samples = [(sample, None, frozenset()) if isinstance(sample, str)
               else (sample[0], sample[1], frozenset(sample[2]) if len(sample) > 2 else frozenset())
               for sample in texts]
    sources = list(learning_parts(registry, digests, model_exposure=model_exposure))
    quarantined = quarantined_learning_sources(registry, digests, model_exposure=model_exposure)
    named = [(f"{item['id']}/{part or item['role']}", item.get("sha256", "unpinned")) for item, part in sources]
    # Identical bytes can have a different split, parser configuration or pinned row count.
    definitions = [(owner, hashlib.sha256(json.dumps(item, sort_keys=True).encode()).hexdigest())
                   for (owner, _), (item, _) in zip(named, sources, strict=True)]
    fingerprint = scan_fingerprint((sample_key(text, spans, exempt) for text, spans, exempt in samples), definitions)
    path = store / f"contamination-{fingerprint[:16]}.json" if store is not None else None
    if path is not None and path.is_file():
        try:
            cached = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError, RecursionError):
            cached = None
        if (_cached_receipt_valid(cached, fingerprint)
                and [(src.get("owner"), src.get("sha256") or "unpinned") for src in cached["sources"]] == named
                and cached["quarantined_sources_excluded"] == quarantined):
            decisions = {key: (kind, owners) for key, (kind, owners) in cached["decisions"].items()}
            return decisions, {**{k: v for k, v in cached.items() if k not in ("decisions", "cache_sha256")},
                               "reused": True}
    scan = ContaminationScan()
    scan.quarantined_sources_excluded = quarantined
    for text, spans, exempt in samples:
        scan.add(text, spans, exempt)
    del samples
    for item, part in sources:
        data = fetch(item, cache, storage=storage)
        scan.scan_source(item, part, data)
        del data
        print(f"leakage scan: {item['id']}/{part or item['role']} read ({scan.learning_texts} texts, "
              f"peak RSS {_peak_rss_mib()} MiB)", flush=True)
    scan.complete()
    receipt = scan.receipt(fingerprint)  # raises SystemExit if incomplete
    if path is not None:
        path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=path.parent) as staging:
            partial_path = Path(staging) / path.name
            with partial_path.open("w", encoding="utf-8", newline="\n") as handle:
                json.dump({**receipt, "cache_sha256": _receipt_digest(receipt)}, handle, ensure_ascii=False)
                handle.write("\n")
            os.replace(partial_path, path)
    return scan.decisions(), {**{k: v for k, v in receipt.items() if k != "decisions"}, "reused": False}


def scan_audit(registry: dict, cache, storage=None, only=None, *, store: Path | None = None) -> dict:
    """Model-independent leakage audit of every protected part (`--scan-only`, QR-04).

    Every test and reference part is scanned against every training and development part of the
    register (no lineage exemption), and document releases are also checked across releases and
    against legacy text. Per part the receipt counts samples, exclusions by kind, kept boilerplate
    overlap and clean samples, and the eligible count under the previous policy (v2: without the
    entity-context rule), so one run gives before and after. Aggregate counts and hashes only."""
    started = time.perf_counter()
    inventory = []
    for item in registry["datasets"]:  # every entry, quarantined ones included, parsed once
        if only and item["id"] not in only:
            continue
        data = fetch(item, cache, storage=storage)
        PARSE_COUNTS.pop(item["format"], None)
        if item.get("split"):
            samples = registered_samples(item, data)
            total, by_part = len(samples), Counter(partition(item, samples))
            del samples
        else:
            total = sum(1 for _ in PARSERS[item["format"]](data))
            by_part = Counter({item["role"]: total})
        counts = dict(PARSE_COUNTS.pop(item["format"], {}))
        inventory.append({
            "id": item["id"], "language": item["language"], "domain": item.get("domain"),
            "source_family": item.get("source_family"), "format": item["format"], "role": item["role"],
            "sha256": item["sha256"], "bytes": len(data), "annotation": {
                key: item["annotation"].get(key) for key in ("method", "coverage", "human_verified",
                                                              "ai_verified", "self_verified")},
            "parsed_samples": total, "parts": dict(sorted(by_part.items())), "parse_counts": counts,
            "issues": _source_issues(counts, total, len(data), item.get("parsed_samples")),
            "quarantined_corrupt_source": bool(item.get("quarantined_corrupt_source")),
            "deployable_training": item.get("deployable_training")})
        del data
    selected = []
    for item in registry["datasets"]:
        if only and item["id"] not in only:
            continue
        for part in parts(item):
            if part in PROTECTED_ROLES:
                data = fetch(item, cache, storage=storage)
                selected.append((item, part, dataset_samples(item, data, part if item.get("split") else None)))
    has_documents = any(item["format"] in annotation.DOCUMENT_FORMATS for item in registry["datasets"])
    blocked = document_leakage(streamed_parts(registry, cache, storage)) if has_documents else set()
    blocked_v2 = (document_leakage(streamed_parts(registry, cache, storage), entity_context=False)
                  if has_documents else set())
    origins = registered_origins(registry)
    decisions, scan = contamination_decisions(
        registry, ((*evaluated_sample(item, sample), document_origins(item, sample, origins))
                   for item, _, samples in selected for sample in samples),
        cache, storage, store=store)
    exposure = scan.pop("surface_exposure", None) or {}
    rows = {}
    for item, part, samples in selected:
        row = Counter(samples=len(samples))
        for sample in samples:
            text, spans = sample
            for start, end, label in target_spans(item, spans):
                df = exposure.get(surface_key(normalized(text[start:end])))
                row[f"mentions_{item['labels'][label]}"] += 1
                row[f"mentions_{item['labels'][label]}_unseen_surface"] += df == 0
            document = isinstance(sample, annotation.Document)
            owner = (item["id"], part, sample.document_id) if document else None
            kind = decisions.get(ContaminationScan.key(text), (None,))[0]
            if spans is None:
                row["skipped_misaligned"] += 1
                continue
            if owner in blocked:
                row["excluded_document_leakage"] += 1
            elif excludes(kind):
                row[f"excluded_{kind}"] += 1
            elif kind in BOILERPLATE_KINDS:
                row["boilerplate_overlap_kept"] += 1
            else:
                row["clean"] += 1
            v2_excluded = owner in blocked_v2 or (excludes(kind) and kind not in CONTEXT_KINDS)
            row["eligible_v2_policy"] += not v2_excluded
        row["eligible"] = row["boilerplate_overlap_kept"] + row["clean"]
        rows[f"{item['id']}/{part}"] = {"dataset": item["id"], "part": part, "language": item["language"],
                                        "format": item["format"], "sha256": item["sha256"],
                                        "evidence": evidence(item), **dict(sorted(row.items()))}
    return {"format": "privacyguard_leakage_scan_audit_v1", "scan_version": SCAN_VERSION,
            "policy": provenance.LEAKAGE_POLICY, "leakage_code_sha256": provenance.leakage_code_digest(),
            "protected_fingerprint": provenance.protected_partitions_fingerprint(registry=registry),
            "datasets_register_sha256": hashlib.sha256((ROOT / "evaluation" / "datasets.json").read_bytes()).hexdigest(),
            "source": git_state(), "inventory": inventory, "parts": rows,
            "totals": dict(sum((Counter({k: v for k, v in row.items() if isinstance(v, int)})
                                for row in rows.values()), Counter())),
            "document_leakage": {"blocked": len(blocked), "blocked_v2_policy": len(blocked_v2)},
            "scan": scan, "seconds": round(time.perf_counter() - started, 1)}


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


def replace_kazakh(candidate) -> tuple:
    """A Kazakh-scope candidate in place of the shipped Kazakh model: PERSON routed between the
    candidate and the shipped trilingual name model, every other category from the candidate."""
    from privacyguard.detection_ner import RoutedNerModel, packaged_model

    person = packaged_model()[0]._models[0]
    if person.sha256 != PERSON_MODEL_SHA256 or "PERSON" not in candidate.entities:
        raise SystemExit("--ner-replace-kazakh needs a PERSON candidate and the shipped name model")
    return tuple(RoutedNerModel(category, (candidate, person) if category == "PERSON" else (candidate,))
                 for category in sorted(candidate.entities))


def replace_person(candidate, *, kazakh_union: bool = False) -> tuple:
    """A PERSON candidate in place of the shipped PERSON route (the trilingual name model);
    ORGANIZATION stays the shipped router unchanged. With `kazakh_union` the Kazakh model's PERSON
    output (threshold 0.50, unused since detection.v18) is kept beside the candidate on Kazakh text."""
    from privacyguard.detection_ner import RoutedNerModel, packaged_model

    organization = packaged_model()[1]
    if candidate.entities != frozenset({"PERSON"}):
        raise SystemExit("--ner-replace-person needs a PERSON-only candidate")
    if not kazakh_union:
        return (candidate, organization)
    kk = OnnxNerModel(MODEL_DIR, MODEL_SHA256, labels={"PERSON": "PERSON"}, scope=MODEL_SCOPE,
                      threshold={"PERSON": 0.50})
    return (RoutedNerModel("PERSON", (candidate, kk)), organization)


def replace_organization(candidate) -> tuple:
    """An ORGANIZATION-only non-Kazakh candidate in place of the shipped multilingual organization
    model; the shipped Kazakh organization model and the PERSON route stay unchanged."""
    from privacyguard.detection_ner import RoutedNerModel, packaged_model

    person, organization = packaged_model()
    shipped = [model for model in organization._models if model.sha256 != ORG_MODEL_SHA256]
    if (candidate.entities != frozenset({"ORGANIZATION"}) or candidate.scope != ORG_MODEL_SCOPE
            or len(shipped) != len(organization._models) - 1):
        raise SystemExit("--ner-replace-organization needs a non-Kazakh ORGANIZATION-only candidate")
    return (person, RoutedNerModel("ORGANIZATION", (*shipped, candidate)))


LINEUPS = {
    # ORGANIZATION source per script: Kazakh-letter segments, other Cyrillic (Russian) segments,
    # and the remaining non-Kazakh text (Latin, Kazakh segments with Latin words).
    "shipped": {"kazakh": "ner-kk", "cyrillic": "ner-org", "latin": "ner-org"},
    "person-org": {"kazakh": "ner-kk", "cyrillic": "person", "latin": "person"},
    "person-org-all": {"kazakh": "person", "cyrillic": "person", "latin": "person"},
    "kk-person-org": {"kazakh": "kk-person", "cyrillic": "person", "latin": "person"},
}
_LINEUP_SOURCES = ("ner-kk", "ner-org", "person", "kk-person", "candidate")


def _lineup_scope(scripts: set[str]) -> str:
    if scripts == {"kazakh", "cyrillic", "latin"}:
        return "all"
    if "kazakh" in scripts:
        if scripts != {"kazakh"}:
            raise SystemExit("a lineup source reading Kazakh text reads every script or Kazakh alone")
        return "kazakh"
    return {frozenset({"cyrillic", "latin"}): "non_kazakh", frozenset({"cyrillic"}): "cyrillic_non_kazakh",
            frozenset({"latin"}): "non_kazakh_latin"}[frozenset(scripts)]


def lineup_spec(raw: str) -> dict:
    """A preset name or JSON {"kazakh"|"cyrillic"|"latin": source}; sources in _LINEUP_SOURCES."""
    spec = LINEUPS.get(raw) if not raw.strip().startswith("{") else json.loads(raw)
    if (not isinstance(spec, dict) or set(spec) != {"kazakh", "cyrillic", "latin"}
            or not set(spec.values()) <= set(_LINEUP_SOURCES)):
        raise SystemExit("--ner-lineup needs a preset or a source for kazakh, cyrillic and latin")
    return dict(spec)


def packaged_lineup(raw: str, threshold: float, candidate=None) -> tuple:
    """Research arrangements of the packaged encoders (and optionally one ORGANIZATION-only
    candidate), choosing the ORGANIZATION source per script. Every shipped encoder has a trained
    ORGANIZATION head, so `person` and `kk-person` reuse the pass that PERSON already needs (D-42).
    `threshold` applies to reused heads; ner-kk and ner-org keep their shipped thresholds and the
    candidate its own. PERSON routes stay as shipped."""
    from privacyguard.detection_ner import (KK_PERSON_MODEL_DIR, ORG_MODEL_DIR, ORG_MODEL_THRESHOLD,
                                            PERSON_MODEL_DIR, PERSON_MODEL_THRESHOLD, RoutedNerModel,
                                            _PackagedResources)

    spec = lineup_spec(raw)
    if not 0.0 <= threshold <= 1.0 or (("candidate" in spec.values()) != (candidate is not None)):
        raise SystemExit("invalid lineup threshold or candidate")
    scripts: dict[str, set[str]] = defaultdict(set)
    for script, source in spec.items():
        scripts[source].add(script)
    scopes = {source: _lineup_scope(found) for source, found in scripts.items()}
    resources = _PackagedResources()
    both = {"PERSON": "PERSON", "ORGANIZATION": "ORGANIZATION"}
    person_t = PERSON_MODEL_THRESHOLD["PERSON"]
    threads = 1 if _detection_ner.WORKERS > 1 else _detection_ner.THREADS  # as packaged_model()

    def name_model(directory, digest, scope, source):
        if source in scopes:
            return OnnxNerModel(directory, digest, labels=both, scope={"PERSON": scope, "ORGANIZATION": scopes[source]},
                                threshold={"PERSON": person_t, "ORGANIZATION": threshold}, threads=threads,
                                _resources=resources)
        return OnnxNerModel(directory, digest, labels=PERSON_MODEL_LABELS, scope=scope,
                            threshold={"PERSON": person_t}, threads=threads, _resources=resources)

    built = {"person": name_model(PERSON_MODEL_DIR, PERSON_MODEL_SHA256, PERSON_MODEL_SCOPE, "person"),
             "kk-person": name_model(KK_PERSON_MODEL_DIR, KK_PERSON_MODEL_SHA256, MODEL_SCOPE, "kk-person")}
    if "ner-kk" in scopes:
        built["ner-kk"] = OnnxNerModel(MODEL_DIR, MODEL_SHA256, labels=MODEL_LABELS, scope=scopes["ner-kk"],
                                       threshold=_detection_ner.MODEL_THRESHOLD, threads=threads, _resources=resources)
    if "ner-org" in scopes:
        built["ner-org"] = OnnxNerModel(ORG_MODEL_DIR, ORG_MODEL_SHA256, labels=ORG_MODEL_LABELS,
                                        scope=scopes["ner-org"], threshold=ORG_MODEL_THRESHOLD, threads=threads,
                                        _resources=resources)
    if candidate is not None:
        if candidate.entities != frozenset({"ORGANIZATION"}) or candidate.scope != scopes["candidate"]:
            raise SystemExit(f"the lineup candidate must be ORGANIZATION-only with scope {scopes['candidate']}")
        built["candidate"] = candidate
    organization = tuple(built[source] for source in _LINEUP_SOURCES if source in scopes)
    return (RoutedNerModel("PERSON", (built["person"], built["kk-person"])),
            RoutedNerModel("ORGANIZATION", organization))


def beside_packaged_models(candidate: NerModel, *, add_kazakh_person=False) -> tuple[NerModel, ...]:
    """Compose an added category with production, retaining legacy PERSON replacement."""
    from privacyguard.detection_ner import RoutedNerModel, packaged_model

    if add_kazakh_person:
        from onnx_ner import add_kazakh_person_model

        return add_kazakh_person_model(candidate)
    if "PERSON" in candidate.entities:
        # A PERSON candidate replaces the shipped name model; ORGANIZATION stays shipped.
        base = packaged_model()[1:]
    else:
        base = packaged_model()
    by_category: dict[str, list[NerModel]] = defaultdict(list)
    for model in (*base, candidate):
        for category in model.entities:
            by_category[category].append(model)
    return tuple(
        RoutedNerModel(category, tuple(models)) if len(models) > 1 else models[0]
        for category, models in sorted(by_category.items())
    )


def lineage(ner: str, path: Path | None = None, *, beside_packaged: bool = False,
            replace_kazakh: bool = False) -> dict:
    """Provenance of the evaluated models and the dataset parts their lineage is exposed to.

    The shipped models use their registered records; a candidate directory its embedded record
    (or a registered one by digest). Composed and replacement evaluations inherit
    all shipped models' exposure so baseline and candidate can be paired.
    Unknown lineage can be measured for research only (QR-14)."""
    models = json.loads((ROOT / "evaluation" / "models.json").read_text(encoding="utf-8"))
    if ner == "none":
        return {"known": True, "models": [], "exposure": [], "test_exposure": [],
                "deployable": None, "reasons": [], "ancestry_status": "rules_only",
                "pretraining_caveats": [], "leakage_verification_status": "not_applicable"}
    if ner == "packaged":
        ids = [model["id"] for model in models["models"] if model["status"] == "production"]
        records = [{**next(m for m in models["models"] if m["id"] == i).get("provenance", {}), "model": i} for i in ids]
    else:
        try:
            record = provenance.of_directory(path)
        except provenance.ProvenanceError as exc:
            return {"known": False, "models": [], "exposure": [], "test_exposure": [],
                    "deployable": False, "reasons": [str(exc)],
                    "ancestry_status": "unverifiable_ancestry", "pretraining_caveats": [],
                    "leakage_verification_status": "missing"}
        records = [record] if record is not None else []
        ids = [record["model"]] if record and record.get("model") else []
        if (beside_packaged or replace_kazakh) and records:
            # Include packaged models so comparison can use the same samples as production.
            for packaged_digest in (PERSON_MODEL_SHA256, KK_PERSON_MODEL_SHA256, ORG_MODEL_SHA256, MODEL_SHA256):
                pkg = provenance.registered(packaged_digest, models)
                if pkg is not None:
                    records.append(pkg)
                    if pkg.get("model") and pkg["model"] not in ids:
                        ids.append(pkg["model"])
    exposure: set[str] = set()
    test_exposure: set[str] = set()
    for model_id in ids:
        exposure |= provenance.lineage_exposure(model_id, models)
        test_exposure |= provenance.lineage_test_exposure(model_id, models)
    reasons: list[str] = []
    caveats: set[str] = set()
    ancestries: list[str] = []
    lstatuses: list[str] = []
    for record in records:
        result = provenance.assess(record, models=models)
        exposure |= set(result["exposure"]["training"]) | set(result["exposure"]["development"])
        test_exposure |= set(result["exposure"]["test"])
        reasons += result["reasons"]
        caveats.update(result["pretraining_caveats"])
        ancestries.append(result["ancestry_status"])
        lstatuses.append(result["leakage_verification_status"])
    known = bool(records)
    if not known or "unverifiable_ancestry" in ancestries:
        ancestry = "unverifiable_ancestry"
    elif "confirmed_contaminated" in ancestries:
        ancestry = "confirmed_contaminated"
    elif "unverifiable_external_pretraining" in ancestries:
        ancestry = "unverifiable_external_pretraining"
    else:
        ancestry = "verified_independent_from_scratch"
    if "stale" in lstatuses:
        lstatus = "stale"
    elif "missing" in lstatuses or not lstatuses:
        lstatus = "missing"
    elif "verified_by_receipt" in lstatuses:
        lstatus = "verified_by_receipt"
    else:
        lstatus = "fresh"
    return {"known": known, "models": ids, "exposure": sorted(exposure),
            "test_exposure": sorted(test_exposure),
            "deployable": known and not reasons,
            "reasons": sorted(set(reasons)) if known else ["provenance missing"],
            "ancestry_status": ancestry, "pretraining_caveats": sorted(caveats),
            "leakage_verification_status": lstatus}


def test_parts(item: dict) -> list[str]:
    """Test parts of a register entry: its role, or the test roles of its split."""
    return [role for role in parts(item) if role in EVALUATION_ROLES]


# Scoring --------------------------------------------------------------------------

class _SpanIndex:
    """Half-open intervals, including nested mentions. Coverage requires a single span."""

    def __init__(self, spans):
        self.starts = []
        self.ends = []
        self.characters = 0
        right = 0
        for start, end in sorted(spans):
            self.characters += max(0, end - max(start, right))
            right = max(right, end)
            self.starts.append(start)
            self.ends.append(right)

    def covers(self, start, end):
        i = bisect_right(self.starts, start)
        return i > 0 and self.ends[i - 1] >= end

    def overlaps(self, start, end):
        i = bisect_left(self.starts, end)
        return i > 0 and self.ends[i - 1] > start


def evaluate(item: dict, data: bytes, detector: Detector, shingles: set[int], part: str | None = None,
             mode: str = "dataset", learned: frozenset[str] = frozenset(), limit: int | None = None,
             per_sample: bool = False, blocked=frozenset(), *, prepared_development=None,
             contamination: dict | None = None, pipeline: str = "detector",
             surface_exposure: dict | None = None, mention_level: bool = False,
             exposed_origin=frozenset()) -> dict:
    """Score one part. `exposed_origin` holds (dataset, part, document) keys of released documents cut
    from a source the evaluated lineage learned from (`origin_exposed_documents`); they are never scored. `surface_exposure` (surface_key -> learning-text frequency from the complete
    `ContaminationScan`) splits every gold mention into `unseen` (its normalized surface never occurs in
    a scanned learning text) and `seen`. `mention_level` keeps documents that are excluded only for shared
    entity context or cross-release document leakage, so their unseen mentions can be scored; the overall
    metrics of such a run are then not independent evidence, and only `mention_exposure.unseen` is."""
    role = part or item["role"]
    if mention_level and surface_exposure is None:
        raise SystemExit("mention-level scoring requires the surface exposure of a complete leakage scan")
    if role not in EVALUATION_ROLES | REFERENCE_ROLES | {"development"}:
        raise SystemExit("scoring requires a registered development, test, or reference part")
    if item["annotation"]["coverage"] != "complete" or not (
            item["annotation"]["human_verified"] is True
            or item["annotation"].get("ai_verified") is True
            or (role in REFERENCE_ROLES and item["annotation"].get("self_verified") is True)):
        raise SystemExit("scoring requires complete human-verified or AI-verified annotations (self-verified: reference only)")
    mapping = item["labels"]
    targets = sorted(set(mapping.values()))
    counts = {target: Counter() for target in targets}
    errors = {target: Counter() for target in targets}
    false_rules: dict[str, Counter] = defaultdict(Counter)
    samples = skipped = leaks = duplicates = near_duplicates = entity_context = boilerplate_only = characters = kazakh = 0
    total_words = docs_with_gold = docs_fully_protected = clean_docs = clean_docs_modified = total_fp = 0
    unscored_findings = 0
    total_gold_all = total_covered_all = 0
    cat_docs_with_gold: Counter[str] = Counter()
    cat_docs_zero_leak: Counter[str] = Counter()
    protection = Counter()
    repeated = Counter()
    # Document releases: detection against protection, and every count per document family.
    split = Counter()
    families: dict[str, Counter] = defaultdict(Counter)
    scored = hashlib.sha256()
    clusters = {}
    # Per scored sample and category: [gold, predicted, overlap_found, overlap_correct,
    # covered, exact, doc_has_gold, doc_zero_leak]. Counts only, for paired bootstrap.
    rows: dict[str, list] = {target: [] for target in targets}
    if pipeline not in {"detector", "document"}:
        raise ValueError("pipeline is 'detector' or 'document'")
    outcome: Counter = Counter()
    engine = None
    if pipeline == "document":
        from privacyguard.policies import PolicyEngine

        engine = PolicyEngine(detector)
    covered_non_gold = non_gold_chars = 0
    started = time.perf_counter()
    if prepared_development is None:
        chosen = dataset_samples(item, data, part if role != "blind_test" else None, with_positions=True)
    else:
        if (part or item["role"]) != "development":
            raise ValueError("prepared development rows cannot supply test evidence")
        chosen = prepared_development
    key = part or item["role"]
    exposed_chosen = [entry for entry in chosen if isinstance(entry[1], annotation.Document)
                      and (item["id"], key, entry[1].document_id) in exposed_origin]
    chosen = [entry for entry in chosen if not (isinstance(entry[1], annotation.Document)
                                                and (item["id"], key, entry[1].document_id) in exposed_origin)]
    eligible = [(position, sample) for position, sample in chosen if mention_level
                or not isinstance(sample, annotation.Document)
                or (item["id"], part or item["role"], sample.document_id) not in blocked]
    excluded_documents = len(chosen) - len(eligible)
    kept_for_mentions = Counter()
    if mention_level:
        kept_for_mentions["document_leakage"] = sum(
            1 for _, sample in chosen if isinstance(sample, annotation.Document)
            and (item["id"], part or item["role"], sample.document_id) in blocked)
    exposure_counts: dict[tuple, Counter] = defaultdict(Counter)
    exposure_documents: dict[tuple, set] = defaultdict(set)
    if limit is not None:
        eligible = budgeted(eligible, limit, key=lambda entry: next(iter(entry[1])))
    ready = []
    for index, sample in eligible:
        text, spans = sample
        if spans is None:
            skipped += 1
            continue
        if leaked(text, shingles):
            leaks += 1
            continue
        if learned:
            whole = normalized(text)
            if whole in learned or ("\n" in text and any(
                    k in learned for k in line_keys(text, min_words=MIN_LINE_MATCH_WORDS))):
                duplicates += 1
                continue
        if contamination is not None:
            match_kind = contamination.get(ContaminationScan.key(text), (None,))[0]
            if match_kind in DUPLICATE_KINDS:
                duplicates += 1
                continue
            if match_kind in CONTEXT_KINDS:
                entity_context += 1
                if not mention_level:
                    continue
                kept_for_mentions["entity_context"] += 1
            elif excludes(match_kind):  # near duplicates and any kind this code does not know
                near_duplicates += 1
                continue
            if match_kind in BOILERPLATE_KINDS:
                boilerplate_only += 1
        ready.append((index, sample))
    for chunk_start in range(0, len(ready), 256):
        chunk = ready[chunk_start:chunk_start + 256]
        plain = [Segment("eval", sample[0]) for _, sample in chunk
                 if not isinstance(sample, annotation.Document) and pipeline == "detector"]
        if plain:
            detector.prefetch(plain)
        try:
            for index, sample in chunk:
                text, spans = sample
                samples += 1
                scored.update(f"{index}:".encode())
                key = sample.source_group if isinstance(sample, annotation.Document) else index
                row_index = clusters.setdefault(key, len(clusters))
                characters += len(text)
                kazakh += not KAZAKH_LETTERS.isdisjoint(text)  # what a Kazakh-scope model reads
                language = item["language"] if mode == "dataset" and item["language"] in {"kk", "ru", "en"} else "mixed"
                family = None
                if isinstance(sample, annotation.Document):
                    family = families[sample.domain]
                    if pipeline == "document":
                        detected, findings = paired_findings(sample, text, engine, detector, language, repeated, outcome)
                    else:
                        detected = findings = document_findings(sample, detector, language, repeated)
                elif pipeline == "document":
                    findings = pipeline_findings(text, engine, language, outcome)
                else:
                    findings = detector.detect(Segment("eval", text), language=language)
                gold = [(start, end, mapping[label]) for start, end, label in spans if label in mapping]
                # Uncertain regions of an AI release (UNKNOWN) are unscored: they hold no gold, and a finding
                # wholly inside one is neither correct nor a false positive (partial labels, QR-02).
                unknown = [(start, end) for start, end, label in spans if label == annotation.UNKNOWN]
                if unknown:
                    uncertain = _SpanIndex(unknown)
                    kept = [f for f in findings if not uncertain.covers(f.start, f.end)]
                    unscored_findings += len(findings) - len(kept)
                    findings = kept
                # Utility: characters hidden outside every annotated mention (of any annotated label).
                annotated = [(s, e) for s, e, _ in spans]
                hidden = [(f.start, f.end) for f in findings]
                protected = _SpanIndex(hidden)
                annotated_chars = _SpanIndex(annotated).characters
                non_gold_chars += len(text) - annotated_chars
                covered_non_gold += _SpanIndex(annotated + hidden).characters - annotated_chars
                # Repeated-entity consistency: equal surfaces of one category in one sample.
                surfaces = defaultdict(list)
                for start, end, target in gold:
                    surfaces[target, normalized(text[start:end])].append(
                        protected.covers(start, end))
                for flags in surfaces.values():
                    if len(flags) > 1:
                        outcome["repeat_groups"] += 1
                        outcome["repeat_groups_all_protected"] += all(flags)
                        outcome["repeat_groups_inconsistent"] += any(flags) and not all(flags)
                total_words += len(_words(text))
                target_findings = [f for f in findings if f.entity_type in targets]
                if gold:
                    docs_with_gold += 1
                    doc_covered = sum(protected.covers(s, e) for s, e, _ in gold)
                    total_gold_all += len(gold)
                    total_covered_all += doc_covered
                    if doc_covered == len(gold):
                        docs_fully_protected += 1
                else:
                    clean_docs += 1
                    if target_findings:
                        clean_docs_modified += 1
                if family is not None:
                    family["documents"] += 1
                    if gold:
                        family["documents_with_gold"] += 1
                        family["documents_fully_protected"] += doc_covered == len(gold)
                        raw = _SpanIndex((f.start, f.end) for f in detected)
                        not_detected = [(s, e) for s, e, _ in gold if not raw.covers(s, e)]
                        untouched = [(s, e) for s, e in not_detected if not raw.overlaps(s, e)]
                        open_after = [(s, e) for s, e, _ in gold if not protected.covers(s, e)]
                        family["documents_with_detection_miss"] += bool(not_detected)
                        family["documents_with_completely_missed_entity"] += bool(untouched)
                        split["mentions_not_fully_detected"] += len(not_detected)
                        split["mentions_completely_missed"] += len(untouched)
                        split["mentions_detected_but_left_open"] += len(set(open_after) - set(not_detected))
                        split["mentions_open_after_protection"] += len(open_after)
                for target in targets:
                    truth = {(s, e) for s, e, t in gold if t == target}
                    predicted = {(f.start, f.end) for f in findings if f.entity_type == target}
                    exact_hits = len(truth & predicted)
                    reference = _SpanIndex(truth)
                    predictions = _SpanIndex(predicted)
                    ov_found = sum(predictions.overlaps(s, e) for s, e in truth)
                    ov_correct = sum(reference.overlaps(s, e) for s, e in predicted)
                    cov_hits = sum(protected.covers(s, e) for s, e in truth)
                    protection[target, "covered"] += cov_hits
                    counts[target]["gold"] += len(truth)
                    counts[target]["predicted"] += len(predicted)
                    counts[target]["exact"] += exact_hits
                    counts[target]["overlap_found"] += ov_found
                    counts[target]["overlap_correct"] += ov_correct
                    if family is not None:
                        for name, value in (("gold", len(truth)), ("predicted", len(predicted)), ("exact", exact_hits),
                                            ("overlap_found", ov_found), ("overlap_correct", ov_correct),
                                            ("covered", cov_hits), ("documents_with_gold", bool(truth)),
                                            ("documents_zero_leak", bool(truth) and cov_hits == len(truth))):
                            family[target, name] += value
                    doc_has_gold = 1 if truth else 0
                    doc_zero_leak = 1 if (truth and cov_hits == len(truth)) else 0
                    if doc_has_gold:
                        cat_docs_with_gold[target] += 1
                        cat_docs_zero_leak[target] += doc_zero_leak
                    if per_sample:
                        values = [len(truth), len(predicted), ov_found, ov_correct, cov_hits,
                                  exact_hits, doc_has_gold, doc_zero_leak]
                        if row_index == len(rows[target]):
                            rows[target].append(values)
                        else:
                            # Resample whole source groups, but estimate the document rate.
                            prev = rows[target][row_index]
                            rows[target][row_index] = [a + b for a, b in zip(prev, values, strict=True)]
                    if surface_exposure is not None:
                        for s, e in truth:
                            df = surface_exposure.get(surface_key(normalized(text[s:e])))
                            seen = "unknown" if df is None else ("seen" if df else "unseen")
                            bucket = exposure_counts[target, seen]
                            bucket["gold"] += 1
                            bucket["exact"] += (s, e) in predicted
                            bucket["overlap_found"] += predictions.overlaps(s, e)
                            bucket["covered"] += protected.covers(s, e)
                            exposure_documents[target, seen].add(key)
                    for s, e in truth:
                        if protected.covers(s, e):
                            if not predictions.covers(s, e):
                                errors[target]["other_category"] += 1
                        elif protected.overlaps(s, e):
                            errors[target]["partial"] += 1
                        else:
                            errors[target]["missed"] += 1
                    for f in findings:
                        if f.entity_type == target and not reference.overlaps(f.start, f.end):
                            false_rules[target][f.rule_id.split(".", 1)[0]] += 1
                            total_fp += 1
        finally:
            if plain:
                detector.release()
    elapsed = time.perf_counter() - started
    metrics = {}
    for target in targets:
        c = counts[target]
        precision = c["overlap_correct"] / c["predicted"] if c["predicted"] else None
        recall = c["overlap_found"] / c["gold"] if c["gold"] else None
        exact_p = c["exact"] / c["predicted"] if c["predicted"] else None
        exact_r = c["exact"] / c["gold"] if c["gold"] else None
        residual = c["gold"] - protection[target, "covered"]
        doc_g = cat_docs_with_gold[target]
        doc_z = cat_docs_zero_leak[target]
        metrics[target] = {
            "gold": c["gold"], "predicted": c["predicted"],
            "exact": {"precision": _round(exact_p), "recall": _round(exact_r), "f1": _round(_f1(exact_p, exact_r))},
            "overlap": {"precision": _round(precision), "recall": _round(recall), "f1": _round(_f1(precision, recall))},
            "protected_fully": _round(protection[target, "covered"] / c["gold"]) if c["gold"] else None,
            "residual_mentions": residual,
            "residual_rate": _round(residual / c["gold"]) if c["gold"] else None,
            "false_negative_rate": _round(1.0 - recall) if recall is not None else None,
            "exact_false_negative_rate": _round(1.0 - exact_r) if exact_r is not None else None,
            "documents_with_gold": doc_g,
            "document_zero_leakage_rate": _round(doc_z / doc_g) if doc_g else None,
            "document_leakage_rate": _round(1.0 - doc_z / doc_g) if doc_g else None,
            "misses": dict(errors[target]),
            "false_positives_by_rule_family": dict(false_rules[target]),
            "wilson_95ci": {
                "exact_precision": wilson(c["exact"], c["predicted"]),
                "exact_recall": wilson(c["exact"], c["gold"]),
                "overlap_precision": wilson(c["overlap_correct"], c["predicted"]),
                "overlap_recall": wilson(c["overlap_found"], c["gold"]),
                "protected_fully": wilson(protection[target, "covered"], c["gold"]),
                "document_zero_leakage_rate": wilson(doc_z, doc_g),
            },
        }
    document_privacy = {
        "documents_with_gold": docs_with_gold,
        "fully_protected_documents": docs_fully_protected,
        "document_zero_leakage_rate": _round(docs_fully_protected / docs_with_gold) if docs_with_gold else None,
        "document_zero_leakage_95ci": wilson(docs_fully_protected, docs_with_gold),
        "document_leakage_rate": _round(1.0 - docs_fully_protected / docs_with_gold) if docs_with_gold else None,
        "total_gold_mentions": total_gold_all,
        "residual_confidential_mentions": total_gold_all - total_covered_all,
        "residual_mention_rate": _round((total_gold_all - total_covered_all) / total_gold_all) if total_gold_all else None,
        "clean_documents": clean_docs,
        "clean_documents_falsely_modified": clean_docs_modified,
        "clean_document_false_modification_rate": _round(clean_docs_modified / clean_docs) if clean_docs else None,
        "total_words": total_words,
        "false_positives_total": total_fp,
        "findings_inside_uncertain_regions_unscored": unscored_findings,
        "false_positive_density_per_1k_words": round(total_fp * 1000.0 / total_words, 3) if total_words else None,
        "overprotected_character_rate": _round(covered_non_gold / non_gold_chars) if non_gold_chars else None,
        "repeated_entities": {
            "groups": outcome["repeat_groups"], "all_protected": outcome["repeat_groups_all_protected"],
            "inconsistent": outcome["repeat_groups_inconsistent"],
            "all_protected_rate": _round(outcome["repeat_groups_all_protected"] / outcome["repeat_groups"])
            if outcome["repeat_groups"] else None,
            "all_protected_95ci": wilson(outcome["repeat_groups_all_protected"], outcome["repeat_groups"]),
        },
        "failure_sources": {
            "recognition_missed_or_partial": sum(errors[t]["missed"] + errors[t]["partial"] for t in targets),
            "protected_under_another_category": sum(errors[t]["other_category"] for t in targets),
            "policy_spans_left_open": outcome["spans_allowed_by_policy"],
            "elements_blocked": outcome["elements_blocked"], "documents_blocked": outcome["documents_blocked"],
            "extraction": "not applicable: annotated text enters the production text extractor in-process",
            "protection_and_verification": "not measured here: covered by tests/test_product.py and installed runs",
        },
    }
    if pipeline == "document":
        document_privacy["repeat_propagation_spans"] = outcome["spans_from_repeat_propagation"]
    mention_exposure = None
    if surface_exposure is not None:
        mention_exposure = {
            "definition": "unseen: the normalized surface of the gold mention occurs in no scanned learning text "
                          "(training, development and model-contaminated parts) as a contiguous word sequence; "
                          "seen: it occurs in at least one. Inflected forms of a seen name count as unseen. "
                          "Precision is undefined for a subset of gold mentions; Wilson intervals treat mentions "
                          "as independent although mentions cluster in documents",
            "independence": "mention_level" if mention_level else "document_level_eligible_samples_only",
            "kept_for_mention_level": {kind: count for kind, count in kept_for_mentions.items() if count},
            "by_category": {target: {seen: {
                "gold": exposure_counts[target, seen]["gold"],
                "samples": len(exposure_documents[target, seen]),
                "exact_recall": _round(exposure_counts[target, seen]["exact"] / exposure_counts[target, seen]["gold"])
                if exposure_counts[target, seen]["gold"] else None,
                "overlap_recall": _round(exposure_counts[target, seen]["overlap_found"]
                                         / exposure_counts[target, seen]["gold"])
                if exposure_counts[target, seen]["gold"] else None,
                "protected_fully": _round(exposure_counts[target, seen]["covered"] / exposure_counts[target, seen]["gold"])
                if exposure_counts[target, seen]["gold"] else None,
                "wilson_95ci": {
                    "overlap_recall": wilson(exposure_counts[target, seen]["overlap_found"],
                                             exposure_counts[target, seen]["gold"]),
                    "protected_fully": wilson(exposure_counts[target, seen]["covered"],
                                              exposure_counts[target, seen]["gold"])},
            } for seen in ("unseen", "seen") + (("unknown",) if exposure_counts[target, "unknown"]["gold"] else ())}
                for target in targets},
        }
    if families:
        document_privacy["detection_and_protection"] = {
            "definition": "detection: detector findings of any category (Detector.detect per segment); "
                          "protection: spans the scored pipeline hides; a mention is missed unless one finding "
                          "covers it completely",
            **dict(split),
            **document_rates(sum(families.values(), Counter())),
        }
        document_privacy["by_family"] = {name: {**document_rates(counter), "metrics": {
            target: family_metrics(counter, target) for target in targets}} for name, counter in sorted(families.items())}
    return {
        "dataset": item["id"], "language": item["language"], "role": item["role"], "sha256": item["sha256"],
        "language_mode": item["language"] if mode == "dataset" else "mixed", "part": part or item["role"],
        "pipeline": pipeline,
        "samples": samples, "skipped_misaligned": skipped, "excluded_overlap_with_repository": leaks,
        "excluded_duplicate_of_learning_data": duplicates,
        "excluded_near_duplicate_of_learning_data": near_duplicates,
        "excluded_entity_context_overlap": entity_context,
        "boilerplate_overlap_kept": boilerplate_only,
        "excluded_document_leakage": excluded_documents,
        "excluded_exposed_origin": len(exposed_chosen),
        "samples_with_kazakh_letter": kazakh, "characters": characters, "seconds": round(elapsed, 2),
        "characters_per_second": round(characters / elapsed) if elapsed else None, "metrics": metrics,
        "document_privacy": document_privacy,
        **({"mention_exposure": mention_exposure} if mention_exposure is not None else {}),
        **({"independence": "mention_level", "independence_note": "documents excluded only for shared entity "
            "context or cross-release document leakage are scored here; only mention_exposure.unseen is "
            "evidence independent of learning text, and no document-level independence is claimed"}
           if mention_level else {}),
        **({"per_sample": rows, "scored_positions_sha256": scored.hexdigest(),
            "document_counts": "sum_per_group",
            "bootstrap_unit": "source_group" if item.get("format") in annotation.LINKED_FORMATS else "sample"}
           if per_sample else {}),
        **({"unit": "document", "domain": item["domain"], "repeated_person": {
            "cross_segment_groups": repeated["groups"], "mentions": repeated["mentions"],
            "fully_protected_mentions": repeated["protected_mentions"],
            "fully_protected_groups": repeated["protected_groups"],
            "groups_all_protected_rate": _round(repeated["protected_groups"] / repeated["groups"])
            if repeated["groups"] else None,
        }, "source_groups": len(clusters), "status": "NOT_EVALUATED" if samples == 0 else "MEASURED"}
           if item.get("format") in annotation.LINKED_FORMATS else {}),
        "evidence": evidence(item),
    }


def evaluation_exposure(item, part, registry, exposure, test_exposure):
    """Separate a frozen allocation from eligibility after publication or shared supervision."""
    related = [entry for entry in registry["datasets"]
               if any(provenance.exposed(role, entry["id"], exposure) for role in LEARNING_ROLES)]
    teachers = set(item.get("teacher_models", ()))
    shared = teachers.intersection(t for entry in related for t in entry.get("teacher_models", ()))
    family = item.get("source_family")
    return {
        "reported_in": item.get("reported_in"),
        "previously_scored": (part == "reported_before" or "reported_in" in item
                              or provenance.exposed(part, item["id"], test_exposure)),
        "shared_teachers": sorted(shared),
        "shared_source_family": family if family and any(
            entry.get("source_family") == family for entry in related) else None,
    }


def evidence(item: dict) -> str:
    """Evidence class of a measurement on this entry (QUALITY.md §2, QR-15)."""
    if item["annotation"]["human_verified"]:
        return "E1 human-verified"
    if item["annotation"].get("self_verified"):
        return ("R2 single-agent self-verified reference: protected diagnostic and supporting "
                "local-qualification evidence, not independent human E1")
    return "E1-AI calibrated AI-verified: admissible for local-product evaluation and qualification, reported apart from human E1"


def text_document(text: str):
    """The DocumentIR the application builds for pasted text (`Workspace.analyze_text`): the
    production text extractor and wire decoder, run in-process on trusted research text."""
    from privacyguard._document_extract import Inventory
    from privacyguard._extract_text import extract_text
    from privacyguard.document_ir import DocumentFormat, decode_ir

    inventory = Inventory()
    extract_text(text.encode("utf-8"), [None], inventory)
    return decode_ir(json.loads(json.dumps(inventory.wire())), "evaluation", 1, DocumentFormat.TEXT)


def pipeline_findings(text: str, engine, language: str, outcome: Counter) -> list:
    """Findings the application protects in `text`: line elements, `analyze_document` with the
    Workspace profile (policy, structured cells, D-25 repeat propagation), spans whose action
    hides the value. A blocked element releases nothing; its count is kept apart from misses."""
    from privacyguard.ingestion import analyze_document
    from privacyguard.policies import Action, Profile

    document = text_document(text)
    analysis = analyze_document(document, access_granted=True, profile=Profile.FINANCIAL_ANALYSIS,
                                language=language, engine=engine)
    if not analysis.decisions:
        outcome["documents_blocked"] += 1
        return []
    findings = []
    for element, (_, decision) in zip(document.elements, analysis.decisions, strict=True):
        if decision.action is Action.BLOCK and decision.report is None:
            outcome["elements_blocked"] += 1
        offset = element.locator.source_range[0]
        for span in decision.spans:
            if span.action is Action.ALLOW:
                outcome["spans_allowed_by_policy"] += 1
                continue
            if span.finding.rule_id.startswith("doc.repeat"):
                outcome["spans_from_repeat_propagation"] += 1
            findings.append(replace(span.finding, start=span.finding.start + offset,
                                    end=span.finding.end + offset))
    return findings


def paired_findings(doc, text, engine, detector, language, repeated, outcome):
    """Reuse the same prefetched NER results for identical raw and application segments."""
    from privacyguard.ingestion import _CHUNK_CHARACTERS, _CHUNK_ELEMENTS

    try:
        if len(doc.segments) <= _CHUNK_ELEMENTS and len(text) <= _CHUNK_CHARACTERS:
            detector.prefetch(doc.segments)
        detected = document_findings(doc, detector, language, repeated)
        return detected, pipeline_findings(text, engine, language, outcome)
    finally:
        detector.release()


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


def document_rates(counter):
    """Document-level rates of one family (or all) with Wilson 95 % intervals."""
    gold = counter["documents_with_gold"]
    rates = {"documents": counter["documents"], "documents_with_gold": gold}
    for name in ("documents_with_detection_miss", "documents_with_completely_missed_entity"):
        rates[name] = counter[name]
        rates[name.replace("documents_with_", "") + "_document_rate"] = _round(counter[name] / gold) if gold else None
        rates[name.replace("documents_with_", "") + "_document_rate_95ci"] = wilson(counter[name], gold)
    leaked = gold - counter["documents_fully_protected"]
    rates["documents_with_open_mention"] = leaked
    rates["document_leakage_rate"] = _round(leaked / gold) if gold else None
    rates["document_leakage_rate_95ci"] = wilson(leaked, gold)
    return rates


def family_metrics(counter, target):
    c = {name: counter[target, name] for name in ("gold", "predicted", "exact", "overlap_found", "overlap_correct",
                                                   "covered", "documents_with_gold", "documents_zero_leak")}
    precision = c["overlap_correct"] / c["predicted"] if c["predicted"] else None
    recall = c["overlap_found"] / c["gold"] if c["gold"] else None
    exact_p = c["exact"] / c["predicted"] if c["predicted"] else None
    exact_r = c["exact"] / c["gold"] if c["gold"] else None
    return {
        "gold": c["gold"], "predicted": c["predicted"],
        "exact": {"precision": _round(exact_p), "recall": _round(exact_r), "f1": _round(_f1(exact_p, exact_r)),
                  "precision_95ci": wilson(c["exact"], c["predicted"]), "recall_95ci": wilson(c["exact"], c["gold"])},
        "overlap": {"precision": _round(precision), "recall": _round(recall), "f1": _round(_f1(precision, recall)),
                    "precision_95ci": wilson(c["overlap_correct"], c["predicted"]),
                    "recall_95ci": wilson(c["overlap_found"], c["gold"])},
        "protected_fully": _round(c["covered"] / c["gold"]) if c["gold"] else None,
        "protected_fully_95ci": wilson(c["covered"], c["gold"]),
        "documents_with_gold": c["documents_with_gold"],
        "document_leakage_rate": _round(1 - c["documents_zero_leak"] / c["documents_with_gold"])
        if c["documents_with_gold"] else None,
    }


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
        commit = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
        dirty = bool(subprocess.check_output(
            ["git", "status", "--porcelain", "--", "src", "evaluation", "pyproject.toml",
             "installer/requirements.lock"], cwd=ROOT, text=True).strip())
    except (OSError, subprocess.CalledProcessError):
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
    parser.add_argument("--split", choices=("test", "development", "reference"), default="test",
                        help="test: held-out/reported sets (E1 or E1-AI); development: candidate selection; "
                             "reference: AI-verified (E1-AI) or single-agent self-verified (R2) references (QR-15)")
    parser.add_argument("--ner", default="packaged",
                        help="'packaged' (the shipped model), 'none' (rules only) or a candidate spaCy/ONNX model directory")
    parser.add_argument("--ner-labels", default=json.dumps(MODEL_LABELS),
                        help="JSON mapping of candidate model labels to PERSON / ORGANIZATION")
    parser.add_argument("--language-mode", choices=("dataset", "mixed"), default="dataset",
                        help="dataset: the set's language; mixed: all languages, as the application runs")
    parser.add_argument("--ner-scope", default=None,
                        help="candidate model scope string or JSON dict per label (default: the shipped MODEL_SCOPE)")
    parser.add_argument("--ner-require-upper", action="store_true", help="candidate: drop entities without capitals")
    parser.add_argument("--ner-threshold", default=None,
                        help="transformer candidate: minimum entity confidence float or JSON dict per category")
    parser.add_argument("--ner-beside-packaged", action="store_true",
                        help="compose with shipped Kazakh models and retain shipped multilingual PERSON for category additions")
    parser.add_argument("--ner-replace-kazakh", action="store_true",
                        help="compose a Kazakh-scope candidate in place of the shipped Kazakh models, beside "
                             "the shipped non-Kazakh name model")
    parser.add_argument("--ner-replace-person", action="store_true",
                        help="a PERSON-only candidate (any scope) in place of every shipped PERSON route; "
                             "shipped ORGANIZATION models unchanged")
    parser.add_argument("--ner-replace-organization", action="store_true",
                        help="a non-Kazakh ORGANIZATION-only candidate in place of the shipped multilingual "
                             "organization model; Kazakh organization and PERSON models unchanged")
    parser.add_argument("--ner-person-kazakh-union", action="store_true",
                        help="with --ner-replace-person: keep the shipped Kazakh model's PERSON findings beside "
                             "the candidate on Kazakh text")
    parser.add_argument("--add-kazakh-person", action="store_true",
                        help="retain the production trilingual PERSON encoder beside a Kazakh PERSON candidate")
    parser.add_argument("--ner-lineup", default=None,
                        help="research arrangement of the packaged encoders: a preset of LINEUPS or JSON "
                             "{kazakh, cyrillic, latin: ORGANIZATION source}; source 'candidate' is --ner DIR")
    parser.add_argument("--lineup-threshold", type=float, default=0.90,
                        help="ORGANIZATION threshold of the reused heads in --ner-lineup")
    parser.add_argument("--per-sample", action="store_true",
                        help="also write per-sample counts (no text) for paired comparisons (paired_bootstrap.py)")
    parser.add_argument("--paired-with", nargs="*", default=None, type=Path, metavar="DIR",
                        help="also exclude every part and document the lineage of these candidate directories "
                             "(composed with the shipped models) learned from, so that a baseline is scored on "
                             "the candidate's frozen cohort (paired_bootstrap.py)")
    parser.add_argument("--exclude-seen-by", nargs="*", default=None, metavar="SHA256",
                        help="test: also exclude texts these reference models were trained on (paired systems)")
    parser.add_argument("--pipeline", choices=("detector", "document"), default="detector",
                        help="detector: Detector.detect on each sample; document: the application path (text "
                             "extractor, analyze_document with policy and repeat propagation, protected spans)")
    parser.add_argument("--contamination", type=Path, default=None,
                        help="folder for leakage scan receipts: a complete receipt with the same fingerprint is "
                             "reused, a new one is written atomically")
    parser.add_argument("--sample-limit", type=int, help="optional aggregate limit for this evaluation cohort")
    parser.add_argument("--mention-level", action="store_true",
                        help="test/reference: also score documents excluded only for shared entity context or "
                             "document leakage, and report gold mentions whose surface no learning text contains "
                             "(mention_exposure.unseen); never document-level independence")
    parser.add_argument("--require-independent", action="store_true",
                        help="fail closed if independent_qualification is False")
    parser.add_argument("--scan-only", action="store_true",
                        help="leakage audit: decisions for every protected part against every learning part, "
                             "aggregate counts only, no detector")
    args = parser.parse_args()
    if args.sample_limit is not None and args.sample_limit <= 0:
        parser.error("--sample-limit must be positive")
    storage_root = resolve_storage_root(args.storage_root, repo_root=ROOT)
    storage = CloudStorage(storage_root) if storage_root is not None else None
    cache_dir = args.cache if args.cache is not None else (None if storage is not None else default_cache)
    registry = load_registry()
    if args.only and set(args.only) - {item["id"] for item in registry["datasets"]}:
        parser.error("--only contains unregistered datasets")
    if args.scan_only:
        initial_revision = git_state()
        initial_digest = provenance.file_sha256(ROOT / "evaluation/datasets.json")
        receipt = scan_audit(registry, cache_dir, storage, args.only, store=args.contamination)
        if receipt["source"] != initial_revision or receipt["datasets_register_sha256"] != initial_digest:
            raise SystemExit("source or register changed during leakage audit")
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(receipt, ensure_ascii=False, indent=2) + "\n", encoding="utf-8",
                               newline="\n")
        print(json.dumps({part: row["eligible"] for part, row in receipt["parts"].items()}), flush=True)
        return 0
    if args.add_kazakh_person and (not args.ner_beside_packaged or args.ner in ("none", "packaged")):
        parser.error("--add-kazakh-person needs --ner-beside-packaged and a candidate")
    revision = git_state()
    registers = {name: provenance.file_sha256(ROOT / "evaluation" / name)
                 for name in ("datasets.json", "models.json")}
    lineup_candidate = None
    if args.ner_lineup:
        spec = lineup_spec(args.ner_lineup)
        if ("candidate" in spec.values()) != (args.ner != "packaged") or args.ner == "none":
            parser.error("--ner-lineup uses --ner packaged, or --ner DIR when a script's source is 'candidate'")
        if args.ner != "packaged":
            lineup_candidate = Path(args.ner)
            raw_t = (args.ner_threshold or "0.90").strip()
            lineup_threshold = json.loads(raw_t) if raw_t.startswith("{") else {"ORGANIZATION": float(raw_t)}
            scripts = {script for script, source in spec.items() if source == "candidate"}
            candidate = _detection_ner.OnnxNerModel(lineup_candidate, model_digest(lineup_candidate),
                                     labels={"ORGANIZATION": "ORGANIZATION"}, scope=_lineup_scope(scripts),
                                     threshold=lineup_threshold)
        else:
            candidate = None
        detector = Detector(ner_model=packaged_lineup(args.ner_lineup, args.lineup_threshold, candidate))
        # Every packaged model's lineage counts, so cohorts pair with the shipped detector.
        digests_used = (PERSON_MODEL_SHA256, KK_PERSON_MODEL_SHA256, MODEL_SHA256, ORG_MODEL_SHA256)
        if candidate is not None:
            digests_used += (candidate.sha256,)
        ner = {"model": "packaged" if candidate is None else lineup_candidate.name, "lineup": spec,
               "lineup_threshold": args.lineup_threshold, "sha256": "+".join(digests_used), "scope": "lineup",
               "candidate_sha256": None if candidate is None else candidate.sha256,
               "candidate_threshold": None if candidate is None else candidate._thresholds}
    elif args.ner == "packaged":
        detector = Detector()
        ner = {"model": "packaged", "sha256": detector.ner_model_sha256,
               "thresholds": {PERSON_MODEL_SHA256: _detection_ner.PERSON_MODEL_THRESHOLD,
                              KK_PERSON_MODEL_SHA256: _detection_ner.PERSON_MODEL_THRESHOLD,
                              MODEL_SHA256: _detection_ner.MODEL_THRESHOLD,
                              ORG_MODEL_SHA256: _detection_ner.ORG_MODEL_THRESHOLD},
               "scope": f"{PERSON_MODEL_SCOPE}+{MODEL_SCOPE}+{MODEL_SCOPE}+{ORG_MODEL_SCOPE}",
               "models": {PERSON_MODEL_SHA256: PERSON_MODEL_LABELS, KK_PERSON_MODEL_SHA256: PERSON_MODEL_LABELS,
                          MODEL_SHA256: MODEL_LABELS,
                          ORG_MODEL_SHA256: ORG_MODEL_LABELS}}
    elif args.ner == "none":
        detector, ner = Detector(ner_model=None), {"model": "none"}
    else:
        path = Path(args.ner)
        digest = model_digest(path)
        raw_scope = args.ner_scope or MODEL_SCOPE
        scope = json.loads(raw_scope) if raw_scope.strip().startswith("{") else raw_scope
        labels = json.loads(args.ner_labels)
        threshold = None
        if args.ner_threshold is not None:
            raw_t = args.ner_threshold.strip()
            threshold = json.loads(raw_t) if raw_t.startswith("{") else float(raw_t)
        if (path / "model.onnx").is_file():  # transformer candidate (evaluation/train_transformer.py)
            from onnx_ner import OnnxNerModel

            model = OnnxNerModel(path, digest, labels=labels, scope=scope, threshold=threshold)
        else:
            model = NerModel(path, digest, labels=labels, scope=scope, require_upper=args.ner_require_upper)
        if sum((args.ner_beside_packaged, args.ner_replace_kazakh, args.ner_replace_person,
                args.ner_replace_organization)) > 1:
            parser.error("--ner-beside-packaged, --ner-replace-kazakh, --ner-replace-person and "
                         "--ner-replace-organization exclude each other")
        if args.ner_person_kazakh_union and not args.ner_replace_person:
            parser.error("--ner-person-kazakh-union needs --ner-replace-person")
        if args.ner_replace_person:
            detector = Detector(ner_model=replace_person(model, kazakh_union=args.ner_person_kazakh_union))
        elif args.ner_replace_kazakh:
            detector = Detector(ner_model=replace_kazakh(model))
        elif args.ner_replace_organization:
            detector = Detector(ner_model=replace_organization(model))
        elif args.ner_beside_packaged:
            detector = Detector(ner_model=beside_packaged_models(model, add_kazakh_person=args.add_kazakh_person))
        else:
            detector = Detector(ner_model=model)
        # Always include ALL composed model digests so packaged-model exposure/contamination is never bypassed.
        ner = {"model": path.name, "sha256": detector.ner_model_sha256 or digest,
               "candidate_sha256": digest, "labels": labels, "scope": scope,
               "require_upper": args.ner_require_upper, "threshold": threshold,
               "beside_packaged": args.ner_beside_packaged, "replace_kazakh": args.ner_replace_kazakh,
               "add_kazakh_person": args.add_kazakh_person,
               "replace_person": args.ner_replace_person, "person_kazakh_union": args.ner_person_kazakh_union,
               "replace_organization": args.ner_replace_organization}
    digests = tuple(ner["sha256"].split("+")) if ner.get("sha256") else ()
    if args.ner_replace_kazakh:  # the replaced Kazakh model's contamination applies too (paired cohorts)
        digests = tuple(dict.fromkeys((*digests, MODEL_SHA256)))
    if args.ner_replace_organization:  # likewise the replaced organization model's (paired cohorts)
        digests = tuple(dict.fromkeys((*digests, ORG_MODEL_SHA256)))
    ner_path = Path(args.ner) if args.ner not in ("packaged", "none") else None
    if lineup_candidate is not None:
        origin = lineage(args.ner, ner_path, beside_packaged=True)
    elif (args.ner_beside_packaged or args.ner_replace_kazakh or args.ner_replace_person
            or args.ner_replace_organization):
        # A replaced route keeps the other shipped models, and the replaced model's exposure is
        # inherited so that candidate and production are scored on the same samples.
        origin = lineage(args.ner, ner_path, beside_packaged=(args.ner_beside_packaged or args.ner_replace_person
                                                              or args.ner_replace_organization),
                         replace_kazakh=args.ner_replace_kazakh)
    else:
        origin = lineage(args.ner, ner_path)
    if args.ner == "packaged" and not args.ner_lineup:
        problems = provenance.check_production()
        if problems:
            origin["deployable"] = False
            origin["reasons"] = sorted(set(origin.get("reasons", []) + problems))
    exposure = set(origin["exposure"])
    test_exp = set(origin.get("test_exposure", ()))
    paired_cohort = []
    for other in args.paired_with or ():
        # Score on the cohort of a paired candidate: its lineage (with the shipped models) is excluded too.
        other_origin = lineage(str(other), other, beside_packaged=True)
        if not other_origin["known"]:
            raise SystemExit(f"--paired-with {other.name}: unknown lineage ({other_origin['reasons']})")
        exposure |= set(other_origin["exposure"])
        test_exp.update(other_origin.get("test_exposure", ()))
        digests = tuple(dict.fromkeys((*digests, model_digest(other))))
        paired_cohort.append({"model": other.name, "sha256": model_digest(other), "models": other_origin["models"]})
    shingles = repository_shingles()
    references = (reference_texts(registry, cache_dir, storage, args.exclude_seen_by)
                  if args.split == "test" and args.exclude_seen_by else {})
    blocked = (document_leakage(streamed_parts(registry, cache_dir, storage)) if
               any(item["format"] in annotation.DOCUMENT_FORMATS for item in registry["datasets"]) else set())
    selected, skipped_contaminated, skipped_exposed = [], [], []
    origin_exposed: set[tuple] = set()
    origin_exposed_counts: dict[str, int] = {}
    origins = registered_origins(registry)
    for item in registry["datasets"]:
        if args.only and item["id"] not in args.only:
            continue
        # Training and development parts never produce quality evidence; test parts never select.
        wanted = (test_parts(item) if args.split == "test" else
                  [r for r in parts(item) if r == ("reference" if args.split == "reference" else "development")])
        for part in wanted:
            if args.split in {"test", "reference"} and provenance.exposed(part, item["id"], exposure):
                skipped_exposed.append(f"{item['id']}/{part}")  # never an independent result for this lineage
                continue
            data = fetch(item, cache_dir, storage=storage)
            samples = dataset_samples(item, data, part if item.get("split") else None)
            # A released document is exposed to every lineage that learned from the source it was cut
            # from: it is never scored for this lineage; a part with no unexposed document is skipped.
            if args.split in {"test", "reference"}:
                exposed_ids = origin_exposed_documents(item, part, samples, origins, exposure)
                if exposed_ids and len(exposed_ids) == len(samples):
                    skipped_exposed.append(f"{item['id']}/{part}")
                    continue
                if exposed_ids:
                    origin_exposed |= exposed_ids
                    origin_exposed_counts[f"{item['id']}/{part}"] = len(exposed_ids)
            selected.append((item, part, data, len(samples)))
    # Leakage decisions for every evaluated sample, from one streamed pass over the learning parts.
    contamination, scan_receipt, surface_exposure = None, None, None
    if args.mention_level and args.split not in {"test", "reference"}:
        parser.error("--mention-level applies to test and reference parts")
    if args.split in {"test", "reference"}:
        evaluated = ((*evaluated_sample(item, sample), document_origins(item, sample, origins))
                     for item, part, data, _ in selected
                     for sample in dataset_samples(item, data, part if item.get("split") else None))
        contamination, scan_receipt = contamination_decisions(registry, evaluated, cache_dir, storage, digests,
                                                              store=args.contamination, model_exposure=exposure)
        surface_exposure = scan_receipt.pop("surface_exposure", None)
        if args.mention_level and surface_exposure is None:
            raise SystemExit("the leakage scan receipt has no mention surface exposure: rerun the scan")
        print(json.dumps({k: v for k, v in scan_receipt.items() if k != "sources"}), flush=True)
    # Optional sampling depends on the frozen cohort only, never on a model's results.
    limits = allocate({f"{item['id']}/{part}": size for item, part, _, size in selected},
                      {f"{item['id']}/{part}": item["language"] for item, part, _, _ in selected},
                      args.sample_limit)
    results = []
    for item, part, data, size in selected:
        if _contaminated(item, digests):
            skipped_contaminated.append(f"{item['id']}/{part}")
            continue
        paired = frozenset().union(*(texts for name, texts in references.items() if name != item["id"]))
        limit = limits[f"{item['id']}/{part}"]
        print(f"{item['id']}/{part}: evaluating {limit} of {size} samples", flush=True)
        result = evaluate(item, data, detector, shingles, part if item.get("split") else None, args.language_mode,
                          frozenset(paired), limit, per_sample=args.per_sample, blocked=blocked,
                          contamination=contamination, pipeline=args.pipeline,
                          surface_exposure=surface_exposure, mention_level=args.mention_level,
                          exposed_origin=frozenset(origin_exposed))
        result["part"], result["part_samples"], result["budget_samples"] = part, size, limit
        result["exposure"] = evaluation_exposure(item, part, registry, exposure, test_exp)
        print(json.dumps(result["metrics"], ensure_ascii=False), flush=True)
        results.append(result)
    fresh_held_out = [
        result for result in results
        if result["part"] == "held_out" and result["samples"] > 0
        and any(m["gold"] > 0 for m in result["metrics"].values())
        and (result.get("evidence") == "E1 human-verified"
             or str(result.get("evidence", "")).startswith("E1-AI"))
        and not result["exposure"]["previously_scored"]
        and not result["exposure"]["shared_teachers"]
        and not result["exposure"]["shared_source_family"]
    ]
    if revision != git_state() or any(provenance.file_sha256(ROOT / "evaluation" / name) != digest
                                      for name, digest in registers.items()):
        raise SystemExit("source revision or registers changed during evaluation")
    independent = (
        args.split == "test"
        and (args.ner == "none" or (revision.get("src_modified") is False and bool(revision.get("commit"))))
        and not args.mention_level
        and bool(origin["known"])
        and origin.get("leakage_verification_status") in {"fresh", "verified_by_receipt", "not_applicable"}
        and origin.get("deployable") is not False
        and origin.get("ancestry_status") != "confirmed_contaminated"
        and bool(fresh_held_out)
    )
    report = {
        "generated": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "privacyguard": __version__, "policy": POLICY_VERSION, "rule_inventory_sha256": rule_inventory(),
        "git": revision, "python": platform.python_version(), "platform": platform.platform(),
        "register_sha256": registers,
        "reproduction": {
            "entrypoint": "python evaluation/real_data.py",
            "options": {key: value for key, value in vars(args).items()
                        if key not in {"storage_root", "cache", "output", "contamination", "paired_with",
                                       "ner", "save_experiment"}},
            "ner": ner["model"], "paired_with": [m["sha256"] for m in paired_cohort],
        },
        "split": args.split, "ner": ner, "sample_limit": args.sample_limit, "pipeline": args.pipeline,
        "mention_level": args.mention_level,
        "excluded_seen_by": list(args.exclude_seen_by or ()),
        "paired_with": paired_cohort,
        "method": {
            "unit": "entity mention; overlap = any character overlap with a gold mention of the same category",
            "protected_fully": "share of gold mentions completely inside some finding of any category, i.e. hidden",
            "sampling": ("all eligible samples" if args.sample_limit is None else
                         "optional limit shared by language and dataset part; selected by normalized text hash"),
            "leakage_control": ("samples sharing any 8-word shingle with repository text are excluded; every "
                                "evaluated sample is checked against every training, development and "
                                "model-contaminated text by one streamed scan (exact, normalized, line, substantive "
                                "8-word shingle, lexical and short near duplicates) and matches are excluded; "
                                "composed packaged-model exposure is always enforced"),
            "training": ("statistical recognizer trained only on registered training splits "
                         "(evaluation/train_ner.py); rules and model were not changed while test numbers were produced"),
        },
        "leakage_scan": ({k: v for k, v in scan_receipt.items()} if scan_receipt else
                         {"status": "not_applicable", "reason": "development split: selection evidence only"}),
        "results": results, "skipped_contaminated_for_this_model": skipped_contaminated,
        "lineage": {**origin, "skipped_exposed_parts": skipped_exposed,
                    "excluded_exposed_origin_documents": origin_exposed_counts,
                    "evidence_classes": sorted({r.get("evidence", "") for r in results if r.get("evidence")}),
                    "independent_datasets": [r["dataset"] for r in fresh_held_out] if independent else [],
                    "independent_qualification": independent},
        "not_evaluated": registry["not_evaluated"], "excluded": registry["excluded"],
    }
    rendered = json.dumps(report, ensure_ascii=False, indent=2) + "\n"
    if args.require_independent and args.ner == "packaged":
        problems = provenance.validate_qualification_receipt(
            report, expected_version=__version__, expected_policy=POLICY_VERSION)
        if problems:
            raise SystemExit("invalid packaged qualification: " + "; ".join(problems))
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(rendered, encoding="utf-8")
    print(f"written {args.output.relative_to(ROOT) if args.output.is_relative_to(ROOT) else args.output}")
    if args.save_experiment and storage is not None:
        storage.initialize()
        stamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
        receipt = storage.put_bytes(rendered.encode("utf-8"), "experiments", f"real-data-{stamp}.json",
                                    overwrite=True)
        print(f"archived experiment {receipt['relative']}")
    if args.require_independent and not independent:
        raise SystemExit("evaluation failed --require-independent gate: no unexposed deployable held_out evidence")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
