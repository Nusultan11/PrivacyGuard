"""Data audit and exploratory analysis of the registered real datasets (QR-01, QR-03, QR-13).

    python evaluation/data_audit.py --output DIR [--cache DIR]     # runs on Kaggle (kaggle_run.py)
    python evaluation/data_audit.py --output DIR --corpus DIR      # prepared corpus (after train_ner.py prepare)

Two levels, kept apart so that test data never shapes preprocessing or modelling:
- integrity (every part, test parts included): sample counts, misaligned samples, invalid,
  empty, padded, line-crossing and overlapping spans, and leakage between parts (normalized
  duplicates, 8-word shingles) and with repository text;
- exploration (training and development parts only): lengths, entities per category,
  density, co-occurrence, scripts and mixed-script words, Unicode form, invisible and
  no-break characters, casing and shape of mentions, duplicates and conflicting labels,
  seen versus unseen mentions, and sequence lengths that need windowing.

Writes data-audit.json (aggregate counts only, no text, no mention surfaces) and two charts.
With --corpus, the same exploration runs on the prepared training and development corpus per
dataset and language, with the register budget, so the effect of preprocessing is measured
(post-preprocessing validation); it writes corpus-audit.json.
"""

import argparse
import json
import re
import statistics
import unicodedata
from collections import Counter, defaultdict
from pathlib import Path

import real_data
from privacyguard.detection_ner import KAZAKH_LETTERS

INVISIBLE = {"​", "‌", "‍", "⁠", "﻿", "­"}
NO_BREAK = {" ", " ", " "}
KAZAKH = KAZAKH_LETTERS
# Words longer than this need windowing in a 256-subword transformer (about 1.5 subwords per word).
WINDOW_WORDS = 160


def _script(char: str) -> str | None:
    if not char.isalpha():
        return None
    code = ord(char)
    if 0x0400 <= code <= 0x052F:
        return "cyrillic"
    if (0x0041 <= code <= 0x007A) or (0x00C0 <= code <= 0x024F):
        return "latin"
    name = unicodedata.name(char, "")
    if name.startswith("CYRILLIC"):
        return "cyrillic"
    if name.startswith("LATIN"):
        return "latin"
    return "other"


def _percentiles(values: list[int]) -> dict:
    if not values:
        return {"n": 0}
    ordered = sorted(values)
    pick = lambda q: ordered[min(len(ordered) - 1, int(q * len(ordered)))]  # noqa: E731
    return {"n": len(values), "mean": round(statistics.fmean(values), 1), "p50": pick(0.5), "p90": pick(0.9),
            "p99": pick(0.99), "max": ordered[-1]}


def _shape(surface: str) -> str:
    letters = [c for c in surface if c.isalpha()]
    if not letters:
        return "no_letters"
    words = [w for w in surface.split() if any(c.isalpha() for c in w)]
    if all(c.isupper() for c in letters):
        return "upper"
    if all(w[0].isupper() for w in words if w[0].isalpha()):
        return "title"
    if all(c.islower() for c in letters):
        return "lower"
    return "mixed"


def integrity(text: str, spans) -> Counter:
    counts = Counter()
    if not text.strip():
        counts["empty_samples"] += 1
    if spans is None:
        counts["misaligned_samples"] += 1
        return counts
    ordered = sorted(spans)
    for start, end, _ in ordered:
        if not 0 <= start < end <= len(text):
            counts["spans_out_of_bounds_or_empty"] += 1
            continue
        surface = text[start:end]
        if surface != surface.strip():
            counts["spans_padded_with_blanks"] += 1
        if "\n" in surface:
            counts["spans_crossing_line_breaks"] += 1
    active = []
    for start, end, label in sorted(ordered, key=lambda span: (span[0], -span[1], span[2])):
        if not 0 <= start < end <= len(text):
            continue
        active = [(previous_end, previous_label) for previous_end, previous_label in active if previous_end > start]
        for previous_end, previous_label in active:
            counts["spans_nested" if end <= previous_end else "spans_overlapping"] += 1
            if label != previous_label:
                counts["spans_overlapping_different_labels"] += 1
        active.append((end, label))
    return counts


def explore(item: dict, samples: list, labels: dict) -> dict:
    lengths, words, mention_words, density = [], [], [], []
    per_label, shapes, co, scripts, unicode = Counter(), defaultdict(Counter), Counter(), Counter(), Counter()
    surfaces = defaultdict(Counter)  # normalized surface -> count per label (kept in memory only)
    keys: dict[str, set] = defaultdict(set)
    long_lines = 0
    for text, spans in samples:
        if spans is None:
            continue
        lengths.append(len(text))
        count = len(real_data._words(text))
        words.append(count)
        long_lines += sum(1 for line in text.split("\n") if len(line.split()) > WINDOW_WORDS)
        present = set()
        gold = [(s, e, labels[label]) for s, e, label in spans if label in labels]
        for start, end, label in gold:
            per_label[label] += 1
            present.add(label)
            surface = text[start:end]
            mention_words.append(len(surface.split()))
            shapes[label][_shape(surface)] += 1
            if any(c.isdigit() for c in surface):
                shapes[label]["contains_digit"] += 1
            if any(len(w.rstrip(".")) == 1 and w.endswith(".") for w in surface.split()):
                shapes[label]["contains_initial"] += 1
            surfaces[real_data.normalized(surface)][label] += 1
        density.append(round(100 * len(gold) / count) if count else 0)
        co["samples_without_target_mentions"] += not present
        co["samples_with_person_and_organization"] += {"PERSON", "ORGANIZATION"} <= present
        found = {s for s in map(_script, text) if s}
        scripts["+".join(sorted(found)) or "no_letters"] += 1
        scripts["samples_with_kazakh_letter"] += not KAZAKH.isdisjoint(text)
        for word in text.split():
            word_scripts = {s for s in map(_script, word) if s}
            if {"cyrillic", "latin"} <= word_scripts:
                unicode["words_mixing_cyrillic_and_latin"] += 1
        unicode["samples_not_nfc"] += unicodedata.normalize("NFC", text) != text
        unicode["samples_with_invisible_char"] += any(c in INVISIBLE for c in text)
        unicode["samples_with_no_break_space"] += any(c in NO_BREAK for c in text)
        unicode["samples_with_control_char"] += any(unicodedata.category(c) == "Cc" and c not in "\n\t" for c in text)
        keys[real_data.normalized(text)].add(real_data.mention_signature(text, gold))
    duplicates = sum(1 for key, variants in keys.items() if key)
    return {
        "characters": _percentiles(lengths), "words": _percentiles(words), "mention_words": _percentiles(mention_words),
        "mentions_per_100_words": _percentiles(density), "mentions": dict(per_label),
        "mention_shapes": {label: dict(value) for label, value in shapes.items()}, "co_occurrence": dict(co),
        "scripts": dict(scripts), "unicode": dict(unicode), "lines_longer_than_window": long_lines,
        "distinct_normalized_samples": duplicates, "normalized_duplicate_samples": len(lengths) - duplicates,
        "duplicate_texts_with_conflicting_labels": sum(1 for v in keys.values() if len(v) > 1),
        "distinct_mentions": {label: sum(1 for c in surfaces.values() if c[label]) for label in per_label},
        "singleton_mentions": {label: sum(1 for c in surfaces.values() if c[label] == 1) for label in per_label},
        "surfaces_with_conflicting_labels": sum(1 for c in surfaces.values() if len(c) > 1),
        "_surfaces": surfaces,
    }


def corpus_audit(corpus: Path) -> dict:
    """Exploration of a prepared corpus by role, dataset and language."""
    receipt = corpus / "prepare-receipt.json"
    preparation = json.loads(receipt.read_text(encoding="utf-8")) if receipt.is_file() else {}
    labels = {label: label for label in ("PERSON", "ORGANIZATION", "LOCATION")}
    report = {"purpose": "Prepared corpus after preprocessing; aggregate counts only.",
              "training_budget": preparation.get("training_budget", preparation.get("sample_budget")), "roles": {}}
    training_surfaces: dict[str, Counter] = defaultdict(Counter)
    for role in ("training", "development", "auxiliary"):
        if role == "auxiliary" and not (corpus / "auxiliary.jsonl").is_file():
            continue
        with open(corpus / f"{role}.jsonl", encoding="utf-8") as handle:
            rows = [json.loads(line) for line in handle]
        groups: dict[str, list] = defaultdict(list)
        for row in rows:
            sample = (row["text"], [tuple(span) for span in row["spans"]])
            groups[f"dataset:{row['dataset']}"].append(sample)
            groups[f"language:{row['language']}"].append(sample)
            groups[f"domain:{row.get('domain', 'unspecified')}"].append(sample)
        entry = {"samples": len(rows), "groups": {}}
        for name, samples in sorted(groups.items()):
            stats = explore({}, samples, labels)
            surfaces = stats.pop("_surfaces")
            checks = Counter()
            for text, spans in samples:
                checks.update(integrity(text, spans))
            if role == "training" and name.startswith("language:"):
                for key, value in surfaces.items():
                    training_surfaces[key].update(value)
            elif role != "training":
                seen = Counter()
                for key, value in surfaces.items():
                    for label, count in value.items():
                        seen[label, "total"] += count
                        seen[label, "seen"] += count if training_surfaces[key][label] else 0
                stats["mentions_seen_in_training"] = {label: round(seen[label, "seen"] / seen[label, "total"], 3)
                                                      for label in {label for label, _ in seen}}
            entry["groups"][name] = {"samples": len(samples), "integrity": dict(checks), "exploration": stats}
            if role == "auxiliary":  # rows usable by a PERSON/ORGANIZATION objective, and label-gap evidence
                entry["groups"][name]["rows_with_person_or_organization"] = sum(
                    any(label in ("PERSON", "ORGANIZATION") for *_, label in spans) for _, spans in samples)
                entry["groups"][name]["partial_label_audit"] = partial_label_audit(samples)
        report["roles"][role] = entry
    return report


# Name-shaped strings: initials with a surname, or two or more capitalized words (Cyrillic or Latin).
NAME_SHAPED = re.compile(r"\b[А-ЯЁA-Z]\.\s?(?:[А-ЯЁA-Z]\.\s?)?[А-ЯЁA-Z][а-яёa-z]+|"
                         r"\b[А-ЯЁA-Z][а-яёa-z]+(?:\s+[А-ЯЁA-Z][а-яёa-z]+)+")


def partial_label_audit(samples) -> dict:
    """Annotation-quality evidence for partial labels, without text: how often a labeled line
    still contains name-shaped strings outside its mentions (not sentence-initial). A high share
    shows that unlabeled tokens are unknown rather than negative (QR-02), so they stay masked."""
    counts = Counter()
    for text, spans in samples:
        if spans is None or not spans:
            continue
        ordered = sorted(spans)
        idx, total = 0, len(ordered)
        for line_start, line in _lines_with_offsets(text):
            line_end = line_start + len(line)
            while idx < total and ordered[idx][1] <= line_start:
                idx += 1
            inside = []
            j = idx
            while j < total and ordered[j][0] < line_end:
                s, e, _ = ordered[j]
                if line_start <= s and e <= line_end:
                    inside.append((s - line_start, e - line_start))
                j += 1
            if not inside:
                continue
            counts["labeled_lines"] += 1
            counts["mentions"] += len(inside)
            outside = [m for m in NAME_SHAPED.finditer(line) if m.start() > 0
                       and not any(s < m.end() and m.start() < e for s, e in inside)]
            counts["name_shaped_outside_mentions"] += len(outside)
            counts["labeled_lines_with_name_shaped_outside"] += bool(outside)
    lines = counts["labeled_lines"] or 1
    return {**dict(counts), "share_of_labeled_lines_with_unlabeled_name_shapes":
            round(counts["labeled_lines_with_name_shaped_outside"] / lines, 3)}


def _lines_with_offsets(text: str):
    start = 0
    for line in text.split("\n"):
        yield start, line
        start += len(line) + 1


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--cache", type=Path, default=Path("/kaggle/temp/cache"))
    parser.add_argument("--corpus", type=Path, default=None, help="prepared corpus to audit instead of the register")
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    if args.corpus is not None:
        (args.output / "corpus-audit.json").write_text(
            json.dumps(corpus_audit(args.corpus), ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        return 0
    registry = real_data.load_registry()
    repository = real_data.repository_shingles()
    loaded = real_data.registered_parts(registry, args.cache)
    blocked = real_data.document_leakage(loaded)
    excluded = Counter((dataset, role) for dataset, role, _ in blocked)
    # Leakage index over every test part: normalized texts and lines, and 8-word shingles.
    test_keys, test_shingles = set(), set()
    for item, samples, roles in loaded:
        for (text, _), role in zip(samples, roles):
            if role in real_data.EVALUATION_ROLES:
                for line in [text, *text.split("\n")]:
                    test_keys.add(real_data.normalized(line))
                test_shingles.update(real_data._shingles(real_data._words(text)))
    report = {"purpose": "Integrity of every part; exploration of training and development parts only. Aggregate "
                         "counts; no text and no mention surfaces.", "datasets": []}
    training_surfaces: dict[str, Counter] = defaultdict(Counter)
    development = []
    for item, samples, roles in real_data.without_document_leakage(loaded, blocked):
        labels = {**item.get("auxiliary_labels", {}), **item["labels"]}
        entry = {"id": item["id"], "language": item["language"], "domain": item.get("domain", "unspecified"),
                 "sha256": item["sha256"], "annotation": item["annotation"], "parts": {}}
        for role in real_data.parts(item):
            chosen = [sample for sample, r in zip(samples, roles) if r == role]
            checks = Counter()
            for text, spans in chosen:
                checks.update(integrity(text, spans))
                if role in real_data.LEARNING_ROLES:
                    lines = [line for line in text.split("\n") if line.strip()]
                    checks["learning_lines"] += len(lines)
                    checks["learning_lines_equal_to_test_text"] += sum(
                        real_data.normalized(line) in test_keys for line in lines)
                    checks["learning_lines_sharing_shingle_with_test"] += sum(
                        real_data.leaked(line, test_shingles) for line in lines)
                checks["samples_sharing_shingle_with_repository"] += real_data.leaked(text, repository)
            part = {"samples": len(chosen), "integrity": dict(checks),
                    "excluded_document_leakage": excluded[item["id"], role]}
            if item["format"] == "factrueval":
                part["source_parts"] = dict(Counter(doc.source_part for doc in chosen))
            if item["format"] in real_data.annotation.DOCUMENT_FORMATS:
                part.update({"domains": dict(Counter(doc.domain for doc in chosen)),
                             "source_groups": len({doc.source_group for doc in chosen}),
                             "segments": sum(len(doc.segments) for doc in chosen)})
            if role == "training" and item["annotation"]["coverage"] == "partial":
                part["partial_label_audit"] = partial_label_audit(chosen)
            if role in real_data.LEARNING_ROLES:
                stats = explore(item, chosen, labels)
                surfaces = stats.pop("_surfaces")
                if role == "training":
                    for key, value in surfaces.items():
                        training_surfaces[key].update(value)
                else:
                    development.append((part, surfaces))
                part["exploration"] = stats
            entry["parts"][role] = part
        report["datasets"].append(entry)
        print(item["id"], {r: p["samples"] for r, p in entry["parts"].items()}, flush=True)
    # Memorization risk: share of development mentions whose surface was seen in training.
    for part, surfaces in development:
        seen = Counter()
        for key, value in surfaces.items():
            for label, count in value.items():
                seen[label, "total"] += count
                seen[label, "seen_in_training"] += count if training_surfaces[key][label] else 0
        part["exploration"]["development_mentions_seen_in_training"] = {
            label: round(seen[label, "seen_in_training"] / seen[label, "total"], 3)
            for label in {label for label, _ in seen}}
    report["parse_counts"] = {name: dict(sorted(value.items())) for name, value in real_data.PARSE_COUNTS.items()}
    (args.output / "data-audit.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n",
                                                encoding="utf-8")
    charts(report, args.output)
    return 0


def charts(report: dict, output: Path) -> None:
    """Two charts of the learning parts: mentions per category, and sample length (words)."""
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    colors = {"PERSON": "#2a78d6", "ORGANIZATION": "#eb6834", "LOCATION": "#1baf7a"}
    rows = [(f"{d['id']} / {role}", p["exploration"]) for d in report["datasets"] for role, p in d["parts"].items()
            if "exploration" in p]
    plt.rcParams.update({"font.size": 9, "axes.spines.top": False, "axes.spines.right": False,
                         "axes.edgecolor": "#52514e", "axes.labelcolor": "#0b0b0b", "text.color": "#0b0b0b"})
    figure, axis = plt.subplots(figsize=(8, 0.42 * len(rows) + 1.2), facecolor="#fcfcfb")
    axis.set_facecolor("#fcfcfb")
    left = [0] * len(rows)
    for label, color in colors.items():
        values = [stats["mentions"].get(label, 0) for _, stats in rows]
        axis.barh(range(len(rows)), values, left=left, color=color, edgecolor="#fcfcfb", linewidth=2, label=label,
                  height=0.7)
        left = [a + b for a, b in zip(left, values)]
    axis.set_yticks(range(len(rows)), [name for name, _ in rows])
    axis.invert_yaxis()
    axis.set_xlabel("Gold mentions (training and development parts)")
    axis.legend(frameon=False, loc="lower right")
    axis.grid(axis="x", color="#e4e3df", linewidth=0.8)
    axis.set_axisbelow(True)
    figure.tight_layout()
    figure.savefig(output / "data-audit-mentions.png", dpi=110)
    plt.close(figure)
    figure, axis = plt.subplots(figsize=(8, 0.42 * len(rows) + 1.2), facecolor="#fcfcfb")
    axis.set_facecolor("#fcfcfb")
    for index, (_, stats) in enumerate(rows):
        words = stats["words"]
        axis.plot([words["p50"], words["p90"]], [index, index], color="#2a78d6", linewidth=2)
        axis.plot([words["p90"], words["p99"]], [index, index], color="#86b6ef", linewidth=2)
        axis.scatter([words["p50"]], [index], color="#2a78d6", s=30, zorder=3)
    axis.set_yticks(range(len(rows)), [name for name, _ in rows])
    axis.invert_yaxis()
    axis.set_xscale("log")
    axis.set_xlabel("Words per sample: median (dot), to 90th (dark) and 99th percentile (light), log scale")
    axis.grid(axis="x", color="#e4e3df", linewidth=0.8)
    axis.set_axisbelow(True)
    figure.tight_layout()
    figure.savefig(output / "data-audit-lengths.png", dpi=110)
    plt.close(figure)


if __name__ == "__main__":
    raise SystemExit(main())
