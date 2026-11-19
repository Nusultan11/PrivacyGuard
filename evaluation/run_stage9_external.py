"""Exact-span text controls from pinned third-party corpora. Outputs aggregates only."""

import argparse
import json
from collections import Counter
from hashlib import sha256
from pathlib import Path
from statistics import mean

from privacyguard.detection import DetectionError, Detector
from privacyguard.segments import Segment

from run_stage9 import Case, metrics, scan


SOURCES = {
    "kaznerd": {
        "url": "https://raw.githubusercontent.com/IS2AI/KazNERD/bd4333d0f5952b9fafb2ef2ac2fefa0ad3c0333f/KazNERD/IOB2_test.txt",
        "sha256": "359a1f61f6a21280c6c47b4fde9a5adcd07411d62015aa6e32d940c51f163b7a",
        "license": "CC BY 4.0",
        "mapping": {"PERSON": "PERSON", "ORGANISATION": "ORGANIZATION"},
    },
    "hivetrace": {
        "url": "https://huggingface.co/datasets/hivetrace/pii-bench/resolve/cd6a18ace16daf23e79247ccf1e2b245d4054654/data/domain-00000-of-00001.parquet",
        "sha256": "7ef3574273c0fe3a987981e38e32cd2764031a82766ca5b235bfccd1f27058eb",
        "license": "Apache-2.0",
        "mapping": {"NAME": "PERSON", "ADDRESS": "ADDRESS", "EMAIL": "EMAIL_ADDRESS",
                    "EMAIL_ADDRESS": "EMAIL_ADDRESS", "PHONE_NUMBER": "PHONE_NUMBER"},
    },
    "privacybench": {
        "url": "https://huggingface.co/datasets/TonicAI/Privacy-Bench/resolve/a558605ebae33fa8251661cbdec01f27984f3bfc/human_annotations/daniel_lincoln_financial_group.jsonl",
        "sha256": "636edc46282ad825befd08d3ba8af349ff83fdca40092a04be59f94afdadd766",
        "license": "CC BY 4.0",
        "mapping": {"EMAIL_ADDRESS": "EMAIL_ADDRESS", "ORGANIZATION": "ORGANIZATION"},
    },
}


def kaznerd(raw, exclusions=None):
    mapping = SOURCES["kaznerd"]["mapping"]
    for index, block in enumerate(raw.decode("utf-8-sig").replace("\r\n", "\n").strip().split("\n\n"), 1):
        if not block.strip():
            continue
        words, ranges = [], []
        offset = 0
        previous = None
        for line in block.splitlines():
            word, tag = line.rsplit(maxsplit=1)
            category = mapping.get(tag[2:]) if tag != "O" else None
            end = offset + len(word)
            if category is not None:
                if tag.startswith("B-"):
                    ranges.append((category, offset, end))
                elif tag.startswith("I-") and previous == category:
                    ranges[-1] = (category, ranges[-1][1], end)
                else:
                    if exclusions is None:
                        raise ValueError(f"Invalid KazNERD IOB2 in sentence {index}")
                    exclusions["INVALID_GOLD_BIO"] += 1
                    break
            previous = category
            words.append(word)
            offset = end + 1
        else:
            yield Case(f"kk-{index}", " ".join(words), tuple(ranges))


def bracketed_rows(rows, name, label_key, exclusions):
    mapping = SOURCES[name]["mapping"]
    for index, (text, annotations) in enumerate(rows, 1):
        gold = []
        for item in annotations:
            category = mapping.get(item[label_key])
            if category is None:
                continue
            start, end = item["start"], item["end"]
            if not 0 <= start < end <= len(text) or text[start:end] != item["text"]:
                exclusions["INVALID_GOLD_BOUNDARY"] += 1
                break
            gold.append((category, start, end))
        else:
            if len(set(gold)) != len(gold):
                exclusions["DUPLICATE_GOLD_SPAN"] += 1
                continue
            yield Case(f"{name}-{index}", text, tuple(gold))


def mix(kk, ru):
    # Compose equal numbers of source segments without choosing by predictions.
    # Only PERSON has compatible full spans in both datasets.
    for index, (left, right) in enumerate(zip(kk, ru), 1):
        shift = len(left.text) + 1
        gold = (*left.gold, *((category, start + shift, end + shift) for category, start, end in right.gold))
        yield Case(f"mixed-{index}", f"{left.text}\n{right.text}", tuple(
            (category, start, end) for category, start, end in gold if category == "PERSON"
        ))


def evaluate(detector, language, cases, categories, exclusions):
    counts, failures = Counter(), Counter()
    for case in cases:
        expected = set(case.gold)
        try:
            predicted = {item for item in scan(detector, Segment(case.id, case.text), language)
                         if item[0] in categories}
        except DetectionError as error:
            predicted = set()
            failures[error.code] += 1
        for name, items in (("tp", expected & predicted), ("fp", predicted - expected), ("fn", expected - predicted)):
            counts.update((category, name) for category, _, _ in items)
    breakdown = {category: metrics(counts, [category]) for category in sorted(categories)}
    macro = {}
    for key in ("precision", "recall", "f1"):
        defined = [item[key] for item in breakdown.values() if item[key] is not None]
        macro[key] = mean(defined) if defined else None
    return {
        "language": language, "cases": len(cases), "negative_cases": sum(not case.gold for case in cases),
        "exclusions": exclusions, "scan_failures": failures,
        "micro": metrics(counts, categories), "macro": macro, "categories": breakdown,
    }


def load_cases(paths, sources=SOURCES):
    raw = {}
    for name, source in sources.items():
        raw[name] = paths[name].read_bytes()
        if sha256(raw[name]).hexdigest() != source["sha256"]:
            raise ValueError(f"Pinned source checksum differs: {name}")

    import duckdb

    with duckdb.connect() as connection:
        russian_path = str(paths["hivetrace"].resolve())
        connection.execute("SET allowed_paths = ?", [[russian_path]])
        connection.execute("SET enable_external_access = false")
        russian = connection.execute(
            "SELECT text, entities FROM read_parquet(?) ORDER BY id", [russian_path]
        ).fetchall()
    english = [(item["text"], item["ground_truth_spans"])
               for item in map(json.loads, raw["privacybench"].decode("utf-8").splitlines())]
    ru_exclusions, en_exclusions = Counter(), Counter()
    kk = list(kaznerd(raw["kaznerd"]))
    ru = list(bracketed_rows(russian, "hivetrace", "type", ru_exclusions))
    en = list(bracketed_rows(english, "privacybench", "label", en_exclusions))
    return duckdb.__version__, {
        "kaznerd": ("kk", kk, Counter()),
        "hivetrace": ("ru", ru, ru_exclusions),
        "privacybench": ("en", en, en_exclusions),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in SOURCES:
        parser.add_argument(f"--{name}", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    version, inputs = load_cases({name: getattr(args, name) for name in SOURCES})
    kk, ru = (inputs[name][1] for name in ("kaznerd", "hivetrace"))
    detector = Detector()
    report = {"sources": SOURCES, "duckdb": version, "scores": {}}
    inputs["composed"] = ("mixed", list(mix(kk, ru)), {})
    for name, (language, cases, exclusions) in inputs.items():
        categories = set(SOURCES[name]["mapping"].values()) if name in SOURCES else {"PERSON"}
        report["scores"][name] = evaluate(detector, language, cases, categories, exclusions)
    args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
