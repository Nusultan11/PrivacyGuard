"""Exact-span evaluation on sources frozen before stage 12 scoring."""

import argparse
import csv
import io
import json
import re
from collections import Counter
from hashlib import sha256
from importlib.metadata import version
from pathlib import Path

from privacyguard.detection import Detector
from privacyguard.policies import Action, Channel, POLICY_VERSION, PolicyContext, PolicyEngine
from privacyguard.segments import Segment

from run_detection_quality import FRESH_SOURCES, common_development_fingerprints, fingerprint
from run_stage9 import Case
from run_stage9_external import SOURCES, evaluate, kaznerd, load_cases, mix


INPUTS = {
    "kk.txt": {
        "url": SOURCES["kaznerd"]["url"].replace("IOB2_test.txt", "IOB2_train.txt"),
        "sha256": "e5a80f6d4bbff499a4bf7cbf96a169feb761411151fb45abebeaae06995ff647",
        "license": "CC BY 4.0",
    },
    "red.csv": {
        "url": "https://huggingface.co/datasets/redmadrobot-rnd/pii_benchmark/resolve/f77ea831274daf980cc45c61a93c226be9d978d6/test.csv",
        "sha256": "6bf544a380a3ee5bec94b946124bea3afaecce49e734679ad0f0c0e7c12977bb",
        "license": "MIT",
    },
    "en.jsonl": {
        "url": SOURCES["privacybench"]["url"].replace("daniel_lincoln_financial_group", "megan_donovan_eli_lilly"),
        "sha256": "b556e3eb6fbf13a529e4e814ad4feffa78b641ffc734dfe3b42f242cf5bab814",
        "license": "CC BY 4.0",
    },
    "en-final.jsonl": {
        "url": SOURCES["privacybench"]["url"].replace("daniel_lincoln_financial_group", "nora_caterpillar"),
        "sha256": "e8675c0e8701adf1c85be5ca445bf5e8081d459705244cd7668db14a7598f359",
        "license": "CC BY 4.0",
    },
}
RU_MAP = {
    "PHONE": "PHONE_NUMBER", "PASSPORT": "DOCUMENT_NUMBER", "EMAIL": "EMAIL_ADDRESS", "SNILS": "RU_SNILS",
    "FIRST_NAME": "PERSON", "LAST_NAME": "PERSON", "MIDDLE_NAME": "PERSON",
}
EN_MAP = {
    "NAME_GIVEN": "PERSON", "NAME_FAMILY": "PERSON",
    "EMAIL_ADDRESS": "EMAIL_ADDRESS", "ORGANIZATION": "ORGANIZATION",
}
KK_LIMIT = 12_000
_SPACE = re.compile(r"\s*")
_ADDRESS_COMPONENTS = frozenset({"COUNTRY", "REGION", "DISTRICT", "CITY", "STREET", "HOUSE"})
_ADDRESS_GAP = re.compile(r"[\s,.;-]*")


def tokens_to_spans(text, tokens, tags):
    spans = []
    last = 0
    previous = None
    for token, tag in zip(tokens, tags, strict=True):
        start = _SPACE.match(text, last).end()
        end = start + len(token)
        if not token or text[start:end].casefold() != token.casefold():
            raise ValueError("unalignable token")
        last = end
        if tag == "O":
            previous = None
            continue
        mode, label = tag.split("-", 1)
        if mode == "B":
            spans.append((label, start, end))
        elif mode == "I" and previous == label:
            spans[-1] = label, spans[-1][1], end
        else:
            raise ValueError("invalid BIO")
        previous = label
    if text[last:].strip():
        raise ValueError("incomplete tokens")
    return spans


def comparable(text, spans, mapping):
    values = []
    for source, start, end in sorted(spans, key=lambda item: (item[1], item[2])):
        label = mapping.get(source)
        if label is None:
            continue
        if not 0 <= start < end <= len(text):
            raise ValueError("invalid boundaries")
        if (label == "PERSON" and values and values[-1][0] == label and
                (gap := text[values[-1][2]:start]) and gap.isspace()):
            values[-1] = label, values[-1][1], end
        else:
            values.append((label, start, end))
    if len(values) != len(set(values)):
        raise ValueError("duplicate annotation")
    return tuple(values)


def addresses(text, spans):
    """Join only consecutive annotated address components with street and house."""
    group = []
    for span in [*spans, ("", len(text), len(text))]:
        label, start, _ = span
        if group and (label not in _ADDRESS_COMPONENTS
                      or _ADDRESS_GAP.fullmatch(text[group[-1][2]:start]) is None):
            labels = {item[0] for item in group}
            if {"STREET", "HOUSE"} <= labels:
                yield "ADDRESS", group[0][1], group[-1][2]
            group = []
        if label in _ADDRESS_COMPONENTS:
            group.append(span)


def russian(data, exclusions):
    for index, row in enumerate(csv.DictReader(io.StringIO(data)), 1):
        if index <= 20:
            exclusions["PUBLIC_PREVIEW_EXCLUDED"] += 1
            continue
        text = row["text"]
        try:
            spans = tokens_to_spans(text, json.loads(row["tokens"]), json.loads(row["ner_tags"]))
            gold = (*comparable(text, spans, RU_MAP), *addresses(text, spans))
        except ValueError:
            exclusions["INVALID_TOKEN_ALIGNMENT"] += 1
        else:
            yield Case(f"red-{index}", text, gold)


def english(data, exclusions):
    for index, line in enumerate(data.splitlines(), 1):
        row = json.loads(line)
        text = row["text"]
        spans = []
        for item in row["ground_truth_spans"]:
            start, end = item["start"], item["end"]
            if text[start:end] != item["text"] or not 0 <= start < end <= len(text):
                exclusions["INVALID_GOLD_BOUNDARY"] += 1
                break
            spans.append((item["label"], start, end))
        else:
            try:
                gold = comparable(text, spans, EN_MAP)
            except ValueError:
                exclusions["INVALID_GOLD_BOUNDARY"] += 1
            else:
                yield Case(f"en-{index}", text, gold)


def shape(case):
    """Fingerprint text with mapped values and remaining decimal digits abstracted."""
    start = 0
    parts = []
    for label, left, right in sorted(case.gold, key=lambda item: (item[1], item[2])):
        if left < start:
            continue
        parts.extend((case.text[start:left], f" [{label}] "))
        start = right
    parts.append(case.text[start:])
    return fingerprint(re.sub(r"\d+", "0", "".join(parts)))


def disjoint(rows, seen, templates, exclusions):
    for row in rows:
        key, pattern = fingerprint(row.text), shape(row)
        if key in seen:
            exclusions["DUPLICATE_TEXT"] += 1
        elif pattern in templates:
            exclusions["DUPLICATE_MASKED_TEMPLATE"] += 1
        else:
            seen.add(key)
            templates.add(pattern)
            yield row


def protection_control(engine, language, cases):
    """Measure local protection against the mapped annotations only."""
    context = PolicyContext(channel=Channel.LOCAL, access_granted=True)
    actions = Counter()
    chars = protected = spans = covered = 0
    for row in cases:
        outcome = engine.evaluate(Segment(row.id, row.text), language=language,
                                  profile="financial_analysis", context=context)
        # Ignore unmapped labels when grouping rows, but count all masking
        # in the projection. No-gold rows need not be globally clean.
        actions[("mapped_positive" if row.gold else "without_mapped_gold", outcome.action)] += 1
        ranges = [(item.finding.start, item.finding.end) for item in outcome.spans
                  if item.action in {Action.MASK, Action.TOKENIZE}]
        chars += len(row.text)
        protected += len(row.text) if outcome.action is Action.BLOCK else sum(right - left for left, right in ranges)
        for _, start, end in row.gold:
            spans += 1
            if outcome.action is Action.BLOCK or any(left <= start and end <= right for left, right in ranges):
                covered += 1
    return {
        "actions": {f"{kind}/{action}": n for (kind, action), n in sorted(actions.items())},
        "source_chars": chars, "unavailable_chars": protected,
        "gold_spans": spans, "contained_by_one_protected_span_or_blocked": covered,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--inputs", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    raw = {}
    for filename, source in INPUTS.items():
        data = (args.inputs / filename).read_bytes()
        if sha256(data).hexdigest() != source["sha256"]:
            raise ValueError(f"Pinned source checksum differs: {filename}")
        raw[filename] = data
    seen = common_development_fingerprints()
    templates = set()
    for prefix, sources in (("sources", FRESH_SOURCES), ("excluded_sources", SOURCES)):
        _, prior = load_cases({name: args.inputs / f"{prefix}-{name}" for name in sources}, sources)
        for _, cases, _ in prior.values():
            seen.update(fingerprint(case.text) for case in cases)
            templates.update(shape(case) for case in cases)
    ru_exclusions, kk_exclusions, en_exclusions = Counter(), Counter(), Counter()
    kk_pool = sorted(kaznerd(raw["kk.txt"], kk_exclusions), key=lambda item: (fingerprint(item.text), item.id))
    kk_rows = list(disjoint(kk_pool, seen, templates, kk_exclusions))
    kk_exclusions["OUTSIDE_FIXED_SAMPLE"] = max(0, len(kk_rows) - KK_LIMIT)
    kk_rows = kk_rows[:KK_LIMIT]
    ru_rows = list(disjoint(russian(raw["red.csv"].decode("utf-8-sig"), ru_exclusions),
                            seen, templates, ru_exclusions))
    for prior_en in english(raw["en.jsonl"].decode("utf-8"), Counter()):
        seen.add(fingerprint(prior_en.text))
        templates.add(shape(prior_en))
    en_rows = list(disjoint(english(raw["en-final.jsonl"].decode("utf-8"), en_exclusions),
                           seen, templates, en_exclusions))
    detector = Detector()
    engine = PolicyEngine(detector)
    scores = {}
    for key, language, cases, categories, exclusions in (
        ("kaznerd", "kk", kk_rows, set(SOURCES["kaznerd"]["mapping"].values()), kk_exclusions),
        ("redmadrobot", "ru", ru_rows, set(RU_MAP.values()) | {"ADDRESS"}, ru_exclusions),
        ("privacybench", "en", en_rows, set(EN_MAP.values()), en_exclusions),
        ("mixed", "mixed", list(mix(kk_rows, ru_rows)), {"PERSON"}, Counter()),
    ):
        scores[key] = evaluate(detector, language, cases, categories, exclusions)
        scores[key]["local_protection_control"] = protection_control(engine, language, cases)
    phone = scores["redmadrobot"]["categories"]["PHONE_NUMBER"]
    threshold = {"precision": .98, "recall": .99}
    phone_status = "FAIL"
    if all(phone[key] is not None and phone[key] >= floor for key, floor in threshold.items()):
        phone_status = "PASS" if all(
            phone[f"{key}_wilson_95"][0] >= floor for key, floor in threshold.items()
        ) else "INSUFFICIENT_EVIDENCE"
    report = {
        "policy_version": POLICY_VERSION,
        "dependencies": {key: version(key) for key in ("duckdb", "regex", "phonenumbers")},
        "sources": INPUTS, "development_sources": [SOURCES, FRESH_SOURCES],
        "mappings": {"ru": RU_MAP, "en": EN_MAP, "kk": SOURCES["kaznerd"]["mapping"]},
        "scores": scores,
        "qualification": {
            "threshold": threshold, "phone_ru_diagnostic": phone_status,
            "KZ_IIN": "NOT_EVALUATED", "KZ_BIN": "NOT_EVALUATED",
            "KZ_DOCUMENT_NUMBER": "NOT_EVALUATED", "KZ_IBAN": "NOT_EVALUATED",
            "COMMERCIAL_AMOUNT": "NOT_EVALUATED", "COMMERCIAL_TERMS": "NOT_EVALUATED",
            "cloud": "BLOCK", "reason": "INDEPENDENT_PROFILE_EVIDENCE_INCOMPLETE",
        },
    }
    args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
