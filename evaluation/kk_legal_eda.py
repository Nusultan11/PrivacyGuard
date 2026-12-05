"""Count learning-source properties without loading protected cohorts or publishing text."""

import argparse
import json
import re
import unicodedata
from collections import Counter, defaultdict
from pathlib import Path

import real_data
from heldout_cohort import kk_family

SOURCE = "kk-legalrag-distant-v2"
KK_LETTERS = frozenset("әғқңөұүһі")
RU_FUNCTION_WORDS = frozenset(("для", "который", "которого", "согласно", "соответствии", "является", "настоящего"))
INITIALS = re.compile(r"(?<!\w)(?:[А-ЯӘҒҚҢӨҰҮҺІЁ]\.\s*){1,3}(?=\S|$)")
ACRONYM = re.compile(r"(?<!\w)[А-ЯӘҒҚҢӨҰҮҺІЁ]{2,}(?!\w)")
INFLECTION = re.compile(r"\w{3,}(?:ның|нің|дың|дің|тың|тің|дағы|дегі|тағы|тегі|мен|пен|бен)\b", re.I)


def audit(item, data):
    records, use_regions, excluded_sentences = real_data.kk_legal_exclusions()
    counts = Counter()
    rows = real_data.kk_legal_sentences(data, records, exclude_regions=use_regions, counts=counts,
                                        excluded_sentences=excluded_sentences)
    acts = defaultdict(set)
    exact = Counter()
    normalized = Counter()
    families = defaultdict(Counter)
    shapes = defaultdict(Counter)
    language = Counter()
    shingles = Counter()
    repeated_surfaces = Counter()
    headings = {}
    for row in json.loads(data):
        match = real_data._KK_ACT.fullmatch(row["source"].rstrip("/"))
        if not match or match.group(1) in records:
            continue
        record = match.group(1)
        if record not in headings or row["chunk_id"] < headings[record][0]:
            headings[record] = (row["chunk_id"], kk_family(row["doc_id"], row["text"]) or "other")
    heading_families = defaultdict(Counter)
    counted_acts = set()
    for record, sentence, spans in rows:
        family = record[0]
        acts[family].add(record)
        words = real_data.normalized(sentence).split()
        exact[sentence] += 1
        normalized[" ".join(words)] += 1
        shingles.update(set(zip(*(words[index:] for index in range(8)))))
        families[family].update(sentences=1, characters=len(sentence), sentences_with_rule_span=bool(spans))
        heading_counts = heading_families[headings[record][1]]
        heading_counts.update(acts=record not in counted_acts, sentences=1, sentences_with_rule_span=bool(spans))
        counted_acts.add(record)
        letters = set(sentence.lower())
        language["kk_specific_letters" if letters & KK_LETTERS else "no_kk_specific_letters"] += 1
        language["latin_letters"] += bool(re.search(r"[A-Za-z]", sentence))
        language["russian_function_word_hint"] += not RU_FUNCTION_WORDS.isdisjoint(words)
        language["non_nfc"] += not unicodedata.is_normalized("NFC", sentence)
        for start, end, category in spans:
            surface = sentence[start:end]
            family_counts = families[family]
            family_counts[category] += 1
            heading_counts[category] += 1
            shapes[category].update(mentions=1, characters=len(surface), words=len(surface.split()),
                                    initials=bool(INITIALS.search(surface)), acronym=bool(ACRONYM.search(surface)),
                                    suffix_match=bool(INFLECTION.search(surface)), over_eight_words=len(surface.split()) > 8)
            repeated_surfaces[category, real_data.normalized(surface)] += 1
    if counts["sentences_labelled"] + counts["sentences_unlabelled"] != item["parsed_samples"]:
        raise SystemExit("The learning parser did not reproduce the registered sentence count.")
    return {
        "dataset": SOURCE,
        "source_sha256": item["sha256"],
        "parser_counts": dict(counts),
        "act_code_prefixes": {key: {"acts": len(acts[key]), **counts} for key, counts in sorted(families.items())},
        "act_heading_keyword_families": dict(sorted(heading_families.items())),
        "linguistic_signals_not_language_labels": dict(language),
        "rule_span_shapes_not_gold": dict(shapes),
        "duplicated_normalized_rows": sum(count - 1 for count in normalized.values()),
        "duplicated_exact_rows": sum(count - 1 for count in exact.values()),
        "distinct_normalized_rows": len(normalized),
        "distinct_8_word_contexts": len(shingles),
        "repeated_8_word_contexts": sum(count > 1 for count in shingles.values()),
        "rule_surface_types_seen_more_than_once": {
            label: sum(category == label and count > 1 for (category, _), count in repeated_surfaces.items())
            for label in ("PER", "ORG")
        },
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cache", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    item = next(item for item in real_data.load_registry()["datasets"] if item["id"] == SOURCE)
    report = audit(item, real_data.fetch(item, args.cache))
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8", newline="\n")


if __name__ == "__main__":
    main()
