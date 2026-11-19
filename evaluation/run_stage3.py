"""Evaluate the frozen synthetic holdout using the public detector result."""

import hashlib
import json
import platform
from collections import Counter, defaultdict
from importlib.metadata import version
from math import sqrt
from pathlib import Path

from privacyguard.detection import DetectionError, Detector
from privacyguard.segments import Segment


DATA = Path(__file__).with_name("stage3-holdout.jsonl")
SHA256 = "8dbabe16ca2d1025c5c0a1fc8b0fa57457d5296c01f228a99204642102cf8aab"
GROUPS = ("kk", "ru", "en", "mixed")
CATEGORIES = (
    "ADDRESS", "COMMERCIAL_AMOUNT", "COMMERCIAL_TERMS", "DOCUMENT_NUMBER", "EMAIL_ADDRESS",
    "IBAN_CODE", "KZ_BIN", "KZ_IDENTIFIER", "KZ_IIN", "ORGANIZATION", "PERSON", "PHONE_NUMBER",
)
FORMAL = frozenset({
    "DOCUMENT_NUMBER", "EMAIL_ADDRESS", "IBAN_CODE", "KZ_BIN", "KZ_IIN", "PHONE_NUMBER",
})


def proportion(successes: int, total: int) -> str:
    if not total:
        return "N/A"
    rate = successes / total
    z = 1.96
    denominator = 1 + z**2 / total
    center = (rate + z**2 / (2 * total)) / denominator
    radius = z * sqrt(rate * (1 - rate) / total + z**2 / (4 * total**2)) / denominator
    return f"{rate:.1%} [{max(0, center - radius):.1%}, {min(1, center + radius):.1%}]"


def evaluate() -> int:
    raw = DATA.read_bytes()
    if hashlib.sha256(raw).hexdigest() != SHA256:
        print("HOLDOUT_HASH_MISMATCH")
        return 1

    detector = Detector()
    counts = defaultdict(Counter)
    cases = Counter()
    negatives = Counter()
    failures = Counter()
    for line in raw.splitlines():
        case = json.loads(line)
        language = case["language"]
        gold = Counter((span["entity"], span["start"], span["end"]) for span in case["spans"])
        predicted = Counter()
        cases[language] += 1
        negatives[language] += not gold
        try:
            findings = detector.detect(Segment(str(case["id"]), case["text"]), language=language)
            # Score the effective protected span and primary category delivered to callers.
            predicted.update((item.entity_type, item.start, item.end) for item in findings)
        except DetectionError as error:
            failures[error.code] += 1

        for label, hits in (("TP", gold & predicted), ("FP", predicted - gold), ("FN", gold - predicted)):
            for (entity, _, _), quantity in hits.items():
                keys = [(language, entity), (language, "all"), ("all", entity), ("all", "all")]
                if entity in FORMAL:
                    keys += [(language, "formal"), ("all", "formal")]
                for key in keys:
                    counts[key][label] += quantity

    packages = ("privacyguard-ai", "presidio-analyzer", "phonenumbers", "regex")
    print(platform.platform(), platform.python_version(), *(f"{pkg}={version(pkg)}" for pkg in packages))
    print("SHA-256", SHA256)
    print("Cases", dict(cases), "| Negative cases", dict(negatives), "| Scan failures", dict(failures))
    print("| Language | Category | Support | TP | FP | FN | Precision (Wilson 95%) | Recall (Wilson 95%) | F1 |")
    print("| --- | --- | ---: | ---: | ---: | ---: | --- | --- | ---: |")
    categories = sorted(set(CATEGORIES) | ({key[1] for key in counts} - {"all", "formal"}))
    for language in ("all", *GROUPS):
        for entity in ("all", "formal", *categories):
            tp, fp, fn = (counts[language, entity][key] for key in ("TP", "FP", "FN"))
            f1 = f"{2 * tp / (2 * tp + fp + fn):.1%}" if tp or fp or fn else "N/A"
            print(f"| {language} | {entity} | {tp + fn} | {tp} | {fp} | {fn} | "
                  f"{proportion(tp, tp + fp)} | {proportion(tp, tp + fn)} | {f1} |")
    return int(bool(failures))


if __name__ == "__main__":
    raise SystemExit(evaluate())
