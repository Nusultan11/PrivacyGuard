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
import hashlib
import json
import re
import statistics
import unicodedata
from collections import Counter, defaultdict
from pathlib import Path

import heldout_cohort
import provenance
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


# Comprehensive leakage audit (exact, normalized, near-duplicate, semantic, historical corpora, RusLawOD)

RU_MONTHS = {
    "января": 1, "февраля": 2, "марта": 3, "апреля": 4, "мая": 5, "июня": 6,
    "июля": 7, "августа": 8, "сентября": 9, "октября": 10, "ноября": 11, "декабря": 12,
}
_CITED_TEXT_MONTH = re.compile(
    r"от\s+(\d{1,2})\s+(" + "|".join(RU_MONTHS) + r")\s+(\d{4})\s*(?:г(?:ода|\.)?\s*)?(?:№|No\.?|N)\s*([0-9A-Za-zА-Яа-яЁё\-/]+)",
    re.IGNORECASE,
)


def _relaxed_cited_keys(text: str) -> set[str]:
    """Act keys cited with either numeric dates (heldout_cohort._CITED) or Russian month names."""
    norm = unicodedata.normalize("NFKC", text or "")
    keys = set()
    for day, month, year, number in heldout_cohort._CITED.findall(norm):
        key = heldout_cohort.act_key(f"{day}.{month}.{year}", number.rstrip(".-/"))
        if key:
            keys.add(key)
    for day, month_name, year, number in _CITED_TEXT_MONTH.findall(norm):
        month = RU_MONTHS.get(month_name.lower())
        if month:
            key = heldout_cohort.act_key(f"{day}.{month:02d}.{year}", number.rstrip(".-/"))
            if key:
                keys.add(key)
    return keys


def _iter_eval_units(text: str, *, multiline_split: bool) -> list[str]:
    """Units to check: whole text for short/single-line samples; non-empty lines for multi-line documents."""
    if multiline_split and "\n" in text:
        lines = [line for line in text.splitlines() if line.strip()]
        return lines if lines else [text]
    return [text]


def _resolve_corpus_dir(base: Path) -> Path:
    """Locate the directory containing training.jsonl / development.jsonl inside a mounted job output."""
    if (base / "training.jsonl").is_file() or (base / "development.jsonl").is_file():
        return base
    for candidate in sorted(base.rglob("training.jsonl")):
        return candidate.parent
    raise FileNotFoundError(f"no training.jsonl under {base}")


def _audit_historical_corpora(specs: list[str], protected_index: real_data.NearDuplicateIndex,
                              repo_shingles: set[int]) -> tuple[dict, dict[str, list[tuple[str, str, str]]]]:
    """Audit actual historical prepared corpora (training/development/auxiliary JSONL) against
    the current protected index and check internal train/dev overlap. Returns (report, corpus_units_for_semantic)."""
    report = {}
    semantic_rows: dict[str, list[tuple[str, str, str]]] = {}
    for spec in specs:
        name, _, raw_path = spec.partition("=")
        if not name or not raw_path:
            raise SystemExit(f"invalid --historical-corpus {spec!r}; expected NAME=DIR")
        corpus_dir = _resolve_corpus_dir(Path(raw_path))
        prov_path = corpus_dir / provenance.FILE
        prov_sha = provenance.file_sha256(prov_path) if prov_path.is_file() else None
        prov_data = json.loads(prov_path.read_text(encoding="utf-8")) if prov_path.is_file() else None
        entry: dict = {
            "corpus_dir_name": corpus_dir.name,
            "provenance_sha256": prov_sha,
            "purpose": prov_data.get("purpose") if isinstance(prov_data, dict) else None,
            "file_sha256": {},
            "roles": {},
            "internal_train_vs_dev": {},
        }
        dev_index = real_data.NearDuplicateIndex()
        role_rows: dict[str, list[dict]] = {}
        for role in ("development", "training", "auxiliary"):
            fpath = corpus_dir / f"{role}.jsonl"
            if not fpath.is_file():
                continue
            entry["file_sha256"][f"{role}.jsonl"] = provenance.file_sha256(fpath)
            rows = []
            with fpath.open(encoding="utf-8") as handle:
                for line in handle:
                    rows.append(json.loads(line))
            role_rows[role] = rows
            if role == "development":
                for row in rows:
                    dev_index.add(f"dev:{row.get('dataset', 'unknown')}", row["text"])
        dev_index.finalize()

        sem_list: list[tuple[str, str, str]] = []
        for role, rows in role_rows.items():
            by_kind: Counter[str] = Counter()
            by_pair: dict[str, Counter[str]] = defaultdict(Counter)
            repo_hits = 0
            per_dataset_counts: Counter[str] = Counter()
            for row in rows:
                ds = row.get("dataset", "unknown")
                lang = row.get("language", "unknown")
                text = row["text"]
                per_dataset_counts[ds] += 1
                if real_data.leaked(text, repo_shingles):
                    repo_hits += 1
                kind, owners, _ = protected_index.match_detail(text, check_near=True)
                if kind is not None:
                    by_kind[kind] += 1
                    for owner in sorted(owners):
                        by_pair[f"{ds}->{owner}"][kind] += 1
                if role in ("training", "development") or (role == "auxiliary" and not ds.startswith("ruslawod-")):
                    sem_list.append((f"{role}:{ds}", lang, text))
            entry["roles"][role] = {
                "samples": len(rows),
                "by_dataset": dict(sorted(per_dataset_counts.items())),
                "repository_shingle_hits": repo_hits,
                "protected_overlap_by_kind": dict(sorted(by_kind.items())),
                "protected_overlap_by_pair": {k: dict(sorted(v.items())) for k, v in sorted(by_pair.items())},
            }
        # Internal train vs dev leakage inside historical corpus
        if "training" in role_rows and "development" in role_rows:
            internal_kinds: Counter[str] = Counter()
            internal_pairs: dict[str, Counter[str]] = defaultdict(Counter)
            for row in role_rows["training"]:
                kind, owners, _ = dev_index.match_detail(row["text"], check_near=True)
                if kind is not None:
                    internal_kinds[kind] += 1
                    for owner in sorted(owners):
                        internal_pairs[f"{row.get('dataset', 'unknown')}->{owner}"][kind] += 1
            entry["internal_train_vs_dev"] = {
                "by_kind": dict(sorted(internal_kinds.items())),
                "by_pair": {k: dict(sorted(v.items())) for k, v in sorted(internal_pairs.items())},
            }
        report[name] = entry
        semantic_rows[name] = sem_list
        print(f"historical corpus {name}: roles={ {r: d['samples'] for r, d in entry['roles'].items()} }", flush=True)
    return report, semantic_rows


def _embed_unique(texts: list[str], model_id: str, revision: str | None, *, max_length: int = 128,
                  batch_size: int = 256):
    """Encode unique strings into L2-normalized float16 embeddings on GPU (or CPU fallback)."""
    import numpy as np
    import torch
    from transformers import AutoModel, AutoTokenizer

    device = "cuda" if torch.cuda.is_available() else "cpu"
    tokenizer = AutoTokenizer.from_pretrained(model_id, revision=revision)
    model = AutoModel.from_pretrained(model_id, revision=revision)
    if device == "cuda":
        model = model.half()
    model = model.to(device).eval()

    n = len(texts)
    if n == 0:
        return np.zeros((0, model.config.hidden_size), dtype=np.float16)
    order = sorted(range(n), key=lambda i: len(texts[i]))
    out = np.empty((n, model.config.hidden_size), dtype=np.float16)
    with torch.no_grad():
        for start in range(0, n, batch_size):
            idxs = order[start:start + batch_size]
            batch_texts = ["passage: " + texts[i] for i in idxs]
            enc = tokenizer(batch_texts, padding=True, truncation=True, max_length=max_length, return_tensors="pt")
            enc = {k: v.to(device, non_blocking=True) for k, v in enc.items()}
            with torch.autocast("cuda", dtype=torch.float16, enabled=device == "cuda"):
                hidden = model(**enc).last_hidden_state
            mask = enc["attention_mask"].unsqueeze(-1).float()
            pooled = (hidden.float() * mask).sum(dim=1) / mask.sum(dim=1).clamp(min=1e-9)
            normed = torch.nn.functional.normalize(pooled, p=2, dim=-1).half().cpu().numpy()
            for pos, orig in enumerate(idxs):
                out[orig] = normed[pos]
    del model
    if device == "cuda":
        torch.cuda.empty_cache()
    return out


def _semantic_diagnostics(src_text: str, dst_text: str, src_lang: str, dst_lang: str,
                          cos: float, boilerplate_4grams: set[bytes]) -> str:
    """Classify a high-cosine semantic pair without storing any raw text."""
    w_a = real_data._words(src_text)
    w_b = real_data._words(dst_text)
    min_w = min(len(w_a), len(w_b))
    if src_lang != dst_lang and src_lang != "unknown" and dst_lang != "unknown":
        return "cross_lingual_translation_or_parallel"
    if min_w <= 8:
        # Short sentences sharing capitalized entities/numbers (e.g., short news headlines/intros)
        return "short_sentence_or_recurring_entity"
    # Check whether shared 4-grams are mostly corpus boilerplate/legal templates
    g_a = real_data.stable_shingles(w_a, 4)
    g_b = real_data.stable_shingles(w_b, 4)
    shared = g_a & g_b
    if shared:
        boiler = sum(1 for g in shared if g in boilerplate_4grams)
        if boiler / len(shared) >= 0.6:
            return "boilerplate_or_legal_template"
    if cos >= 0.94:
        return "likely_semantic_contamination"
    return "moderate_semantic_similarity"


def _gpu_top1_matches(query_emb, ref_emb, *, threshold: float = 0.90, block_q: int = 2048, block_r: int = 16384):
    """For each query vector, find best cosine match >= threshold in ref_emb (exact chunked matmul)."""
    import numpy as np
    import torch

    device = "cuda" if torch.cuda.is_available() else "cpu"
    nq, nr = query_emb.shape[0], ref_emb.shape[0]
    best_sim = np.full(nq, -1.0, dtype=np.float32)
    best_idx = np.full(nq, -1, dtype=np.int32)
    if nq == 0 or nr == 0:
        return best_sim, best_idx
    with torch.no_grad():
        for r0 in range(0, nr, block_r):
            r1 = min(nr, r0 + block_r)
            rt = torch.from_numpy(ref_emb[r0:r1]).to(device)
            if device == "cpu":
                rt = rt.float()
            for q0 in range(0, nq, block_q):
                q1 = min(nq, q0 + block_q)
                qt = torch.from_numpy(query_emb[q0:q1]).to(device)
                if device == "cpu":
                    qt = qt.float()
                sims = torch.matmul(qt, rt.T).float()
                vals, idxs = sims.max(dim=1)
                vals_np = vals.cpu().numpy()
                idxs_np = idxs.cpu().numpy() + r0
                better = (vals_np >= threshold) & (vals_np > best_sim[q0:q1])
                if np.any(better):
                    sl = slice(q0, q1)
                    cur_s = best_sim[sl]
                    cur_i = best_idx[sl]
                    cur_s[better] = vals_np[better]
                    cur_i[better] = idxs_np[better]
    if device == "cuda":
        torch.cuda.empty_cache()
    return best_sim, best_idx


def _run_semantic_audit(protected_units: list[tuple[str, str, str]],
                        learning_units: list[tuple[str, str, str]],
                        historical_units: dict[str, list[tuple[str, str, str]]],
                        model_id: str, revision: str | None) -> dict:
    """GPU semantic duplicate & translation audit across protected-vs-protected, learning-vs-protected,
    and historical-corpora-vs-protected, excluding lexical duplicates."""
    import numpy as np

    # Build boilerplate 4-gram set (DF > 50 across all units) to separate legal/formulaic templates
    gram_df: Counter[bytes] = Counter()
    for _, _, text in protected_units:
        for g in real_data.stable_shingles(real_data._words(text), 4):
            gram_df[g] += 1
    for _, _, text in learning_units:
        for g in real_data.stable_shingles(real_data._words(text), 4):
            gram_df[g] += 1
    boilerplate_4grams = {g for g, df in gram_df.items() if df > real_data.BOILERPLATE_SHINGLE_DF}

    # Global deduplication of texts by normalized key so each unique string is embedded once
    norm_to_uid: dict[str, int] = {}
    unique_texts: list[str] = []

    def register(text: str) -> int | None:
        norm = real_data.normalized(text)
        if not norm or len(norm.split()) < 3:
            return None
        uid = norm_to_uid.get(norm)
        if uid is None:
            uid = len(unique_texts)
            norm_to_uid[norm] = uid
            unique_texts.append(text)
        return uid

    prot_items: list[tuple[str, str, int]] = []
    for owner, lang, text in protected_units:
        uid = register(text)
        if uid is not None:
            prot_items.append((owner, lang, uid))
    # Deduplicate (owner, uid)
    prot_items = list(dict.fromkeys(prot_items))

    learn_items: list[tuple[str, str, int]] = []
    for owner, lang, text in learning_units:
        uid = register(text)
        if uid is not None:
            learn_items.append((owner, lang, uid))
    learn_items = list(dict.fromkeys(learn_items))

    hist_items: dict[str, list[tuple[str, str, int]]] = {}
    for name, rows in historical_units.items():
        items = []
        for owner, lang, text in rows:
            uid = register(text)
            if uid is not None:
                items.append((owner, lang, uid))
        hist_items[name] = list(dict.fromkeys(items))

    print(f"semantic audit: embedding {len(unique_texts)} unique strings with {model_id}", flush=True)
    embeddings = _embed_unique(unique_texts, model_id, revision, max_length=128, batch_size=256)
    prot_uids = np.array([uid for _, _, uid in prot_items], dtype=np.int32)
    prot_emb = embeddings[prot_uids]

    def summarize_matches(query_items: list[tuple[str, str, int]], *, same_space_cross_owner: bool = False) -> dict:
        import torch

        q_uids = np.array([uid for _, _, uid in query_items], dtype=np.int32)
        q_emb = embeddings[q_uids]
        thresholds = (0.90, 0.92, 0.94, 0.95, 0.97)
        by_threshold: Counter[str] = Counter()
        by_diag: Counter[str] = Counter()
        by_pair: dict[str, Counter[str]] = defaultdict(Counter)
        if same_space_cross_owner:
            # Cross-owner matching among protected parts: mask identical owner AND identical normalized uid
            device = "cuda" if torch.cuda.is_available() else "cpu"
            owners_arr = [o for o, _, _ in prot_items]
            owner_to_id = {o: i for i, o in enumerate(sorted(set(owners_arr)))}
            oid_t = torch.tensor([owner_to_id[o] for o in owners_arr], device=device)
            uid_t = torch.from_numpy(prot_uids).to(device)
            nq = len(prot_items)
            best_sim = np.full(nq, -1.0, dtype=np.float32)
            best_idx = np.full(nq, -1, dtype=np.int32)
            with torch.no_grad():
                for r0 in range(0, nq, 8192):
                    r1 = min(nq, r0 + 8192)
                    rt = torch.from_numpy(prot_emb[r0:r1]).to(device)
                    if device == "cpu":
                        rt = rt.float()
                    for q0 in range(0, nq, 2048):
                        q1 = min(nq, q0 + 2048)
                        qt = torch.from_numpy(prot_emb[q0:q1]).to(device)
                        if device == "cpu":
                            qt = qt.float()
                        sims = torch.matmul(qt, rt.T).float()
                        mask = (oid_t[q0:q1, None] == oid_t[None, r0:r1]) | (uid_t[q0:q1, None] == uid_t[None, r0:r1])
                        sims.masked_fill_(mask, -2.0)
                        vals, idxs = sims.max(dim=1)
                        vals_np = vals.cpu().numpy()
                        idxs_np = idxs.cpu().numpy() + r0
                        better = (vals_np >= 0.90) & (vals_np > best_sim[q0:q1])
                        if np.any(better):
                            sl = slice(q0, q1)
                            best_sim[sl][better] = vals_np[better]
                            best_idx[sl][better] = idxs_np[better]
            if device == "cuda":
                torch.cuda.empty_cache()
        else:
            best_sim, best_idx = _gpu_top1_matches(q_emb, prot_emb, threshold=0.90)

        for qi, (q_owner, q_lang, q_uid) in enumerate(query_items):
            sim = float(best_sim[qi])
            ri = int(best_idx[qi])
            if ri < 0 or sim < 0.90:
                continue
            r_owner, r_lang, r_uid = prot_items[ri]
            if q_uid == r_uid:
                continue  # exact normalized duplicate already counted lexically
            if same_space_cross_owner and q_owner == r_owner:
                continue
            for t in thresholds:
                if sim >= t:
                    by_threshold[f"cos>={t:.2f}"] += 1
            if sim >= 0.92:
                diag = _semantic_diagnostics(unique_texts[q_uid], unique_texts[r_uid],
                                             q_lang, r_lang, sim, boilerplate_4grams)
                by_diag[diag] += 1
                pair_key = f"{q_owner}->{r_owner}"
                by_pair[pair_key]["cos>=0.92"] += 1
                if sim >= 0.95:
                    by_pair[pair_key]["cos>=0.95"] += 1
                if sim >= 0.97:
                    by_pair[pair_key]["cos>=0.97"] += 1
                by_pair[pair_key][diag] += 1
        return {
            "query_units": len(query_items),
            "protected_units": len(prot_items),
            "by_threshold_excluding_normalized_dup": dict(sorted(by_threshold.items())),
            "cos>=0.92_diagnostics": dict(sorted(by_diag.items())),
            "cos>=0.92_by_pair": {k: dict(sorted(v.items())) for k, v in sorted(by_pair.items())},
        }

    result = {
        "model": model_id,
        "revision": revision,
        "unique_embedded_strings": len(unique_texts),
        "protected_vs_protected": summarize_matches(prot_items, same_space_cross_owner=True),
        "learning_vs_protected": summarize_matches(learn_items, same_space_cross_owner=False),
        "historical_corpora_vs_protected": {
            name: summarize_matches(items, same_space_cross_owner=False)
            for name, items in sorted(hist_items.items())
        },
    }
    return result


def _audit_ruslawod(shards_dir: Path, selection_path: Path, ru_other_index: real_data.NearDuplicateIndex,
                    model_id: str | None, revision: str | None) -> dict:
    """Deep independence audit of ru-admin-heldout-20261201 (120 cohort + 240 extension docs)
    against all 70,670 RusLawOD learning acts (shards 09-11) and other Russian datasets."""
    reserve_pins, learning_pins = heldout_cohort.pins()
    selection = json.loads(selection_path.read_text(encoding="utf-8"))
    cohort_ids = {row["id"]: row for row in selection["documents"]}
    ext_ids = {row["id"]: row for row in selection.get("extension", ())}
    wanted_ids = {**cohort_ids, **ext_ids}

    learning_ids: set[str] = set()
    learning_strict_keys: set[str] = set()
    learning_relaxed_keys: set[str] = set()
    learning_body_keys: set[str] = set()
    learning_shingle_df: Counter[bytes] = Counter()
    learning_line_df: Counter[str] = Counter()
    learning_doc_snippets: list[str] = []
    learning_doc_ids: list[str] = []

    print("ruslawod audit: scanning learning shards 09..11...", flush=True)
    for shard, sha in sorted(learning_pins.items()):
        for row in heldout_cohort.shard_rows(shards_dir / f"ruslawod_{shard}.parquet", sha):
            aid = row.get("pravogovruNd") or ""
            learning_ids.add(aid)
            own = heldout_cohort.act_key(row.get("docdateIPS"), row.get("docNumberIPS"))
            heading = row.get("headingIPS") or ""
            text = heldout_cohort._TAG.sub("", row.get("textIPS") or "")
            strict = heldout_cohort.cited_keys(row) | ({own} if own else set())
            relaxed = _relaxed_cited_keys(heading) | ({own} if own else set())
            learning_strict_keys |= strict
            learning_relaxed_keys |= relaxed
            learning_body_keys |= _relaxed_cited_keys(text[:4000])
            for sh in heldout_cohort.shingles(text):
                learning_shingle_df[sh] += 1
            for line in text.splitlines():
                lkey = real_data.normalized(line)
                if lkey and len(lkey.split()) >= 6:
                    learning_line_df[lkey] += 1
            snippet = (heading + "\n" + text[:1500]).strip()
            learning_doc_snippets.append(snippet)
            learning_doc_ids.append(aid)

    substantive_shingles = {sh for sh, df in learning_shingle_df.items() if df <= 10}
    boilerplate_shingles = {sh for sh, df in learning_shingle_df.items() if df > 10}
    rare_lines = {line for line, df in learning_line_df.items() if df <= 10}
    common_lines = {line for line, df in learning_line_df.items() if df > 10}

    print(f"ruslawod audit: learning acts={len(learning_doc_ids)}, substantive_shingles={len(substantive_shingles)}, "
          f"boilerplate_shingles={len(boilerplate_shingles)}", flush=True)

    found_rows: dict[str, dict] = {}
    for shard, sha in sorted(reserve_pins.items()):
        for row in heldout_cohort.shard_rows(shards_dir / f"ruslawod_{shard}.parquet", sha):
            aid = row.get("pravogovruNd")
            if aid in wanted_ids:
                found_rows[aid] = row

    def inspect_group(group_map: dict[str, dict]) -> tuple[dict, list[tuple[str, str, str]]]:
        summary: Counter[str] = Counter()
        raw_shares, sub_shares = [], []
        flagged = []
        snippets = []
        for aid, meta in sorted(group_map.items()):
            row = found_rows.get(aid)
            if row is None:
                summary["missing_from_reserve_shards"] += 1
                continue
            heading = row.get("headingIPS") or ""
            text = heldout_cohort._TAG.sub("", row.get("textIPS") or "")
            own = heldout_cohort.act_key(row.get("docdateIPS"), row.get("docNumberIPS"))
            strict_keys = heldout_cohort.cited_keys(row) | ({own} if own else set())
            relaxed_keys = _relaxed_cited_keys(heading) | ({own} if own else set())
            body_keys = _relaxed_cited_keys(text)

            same_id = aid in learning_ids
            strict_family = bool(strict_keys & learning_strict_keys)
            relaxed_family = bool(relaxed_keys & learning_relaxed_keys)
            body_cites_learning = bool(body_keys & learning_relaxed_keys)
            own_sh = heldout_cohort.shingles(text)
            raw_share = len(own_sh & learning_shingle_df.keys()) / max(1, len(own_sh))
            sub_share = len(own_sh & substantive_shingles) / max(1, len(own_sh))
            boiler_share = len(own_sh & boilerplate_shingles) / max(1, len(own_sh))
            raw_shares.append(round(raw_share, 4))
            sub_shares.append(round(sub_share, 4))

            doc_lines = [real_data.normalized(ln) for ln in text.splitlines()]
            doc_lines = [ln for ln in doc_lines if len(ln.split()) >= 6]
            rare_line_hits = sum(1 for ln in doc_lines if ln in rare_lines)
            common_line_hits = sum(1 for ln in doc_lines if ln in common_lines)
            other_kind, other_owners, _ = ru_other_index.match_detail(text, check_near=True)

            summary["documents"] += 1
            summary["same_act_id"] += int(same_id)
            summary["strict_heading_family_overlap"] += int(strict_family)
            summary["relaxed_heading_family_overlap"] += int(relaxed_family)
            summary["body_cites_learning_act"] += int(body_cites_learning)
            summary["any_raw_shingle_overlap"] += int(raw_share > 0)
            summary["any_substantive_shingle_overlap"] += int(sub_share > 0)
            summary["substantive_shingle_share>=0.10"] += int(sub_share >= 0.10)
            summary["substantive_shingle_share>=0.20"] += int(sub_share >= 0.20)
            summary["substantive_shingle_share>=0.35"] += int(sub_share >= 0.35)
            summary["rare_line_overlap_docs"] += int(rare_line_hits > 0)
            summary["common_boilerplate_line_overlap_docs"] += int(common_line_hits > 0)
            if other_kind is not None:
                summary[f"other_ru_dataset_{other_kind}"] += 1
            if same_id or strict_family or relaxed_family or sub_share >= 0.20 or rare_line_hits >= 3:
                flagged.append({
                    "pravogovruNd": aid,
                    "family": meta["family"],
                    "same_id": same_id,
                    "strict_family": strict_family,
                    "relaxed_family": relaxed_family,
                    "raw_shingle_share": round(raw_share, 4),
                    "substantive_shingle_share": round(sub_share, 4),
                    "boilerplate_shingle_share": round(boiler_share, 4),
                    "rare_line_hits": rare_line_hits,
                    "total_lines_ge6w": len(doc_lines),
                    "other_ru_match": other_kind,
                    "other_ru_owners": sorted(other_owners),
                })
            snippets.append((aid, meta["family"], (heading + "\n" + text[:1500]).strip()))
        stats = {
            "counts": dict(sorted(summary.items())),
            "raw_shingle_share_max": max(raw_shares) if raw_shares else 0.0,
            "raw_shingle_share_median": round(statistics.median(raw_shares), 4) if raw_shares else 0.0,
            "substantive_shingle_share_max": max(sub_shares) if sub_shares else 0.0,
            "substantive_shingle_share_median": round(statistics.median(sub_shares), 4) if sub_shares else 0.0,
            "flagged_public_act_ids": flagged,
        }
        return stats, snippets

    cohort_stats, cohort_snippets = inspect_group(cohort_ids)
    ext_stats, ext_snippets = inspect_group(ext_ids)

    semantic_section = None
    if model_id is not None:
        print(f"ruslawod audit: GPU semantic check over {len(learning_doc_snippets)} learning acts...", flush=True)
        learn_emb = _embed_unique(learning_doc_snippets, model_id, revision, max_length=256, batch_size=256)
        semantic_section = {}
        for label, snips in (("cohort_120", cohort_snippets), ("extension_240", ext_snippets)):
            q_emb = _embed_unique([s[2] for s in snips], model_id, revision, max_length=256, batch_size=256)
            sims, idxs = _gpu_top1_matches(q_emb, learn_emb, threshold=0.80)
            vals = [round(float(v), 4) for v in sims if v > 0]
            high = []
            for (aid, fam, _), sim, ri in zip(snips, sims, idxs):
                if float(sim) >= 0.94 and int(ri) >= 0:
                    high.append({"pravogovruNd": aid, "family": fam, "max_cosine": round(float(sim), 4),
                                 "nearest_learning_act_id": learning_doc_ids[int(ri)]})
            semantic_section[label] = {
                "documents": len(snips),
                "max_cosine": max(vals) if vals else 0.0,
                "median_cosine": round(statistics.median(vals), 4) if vals else 0.0,
                "cos>=0.90": sum(1 for v in vals if v >= 0.90),
                "cos>=0.92": sum(1 for v in vals if v >= 0.92),
                "cos>=0.94": sum(1 for v in vals if v >= 0.94),
                "cos>=0.95": sum(1 for v in vals if v >= 0.95),
                "cos>=0.97": sum(1 for v in vals if v >= 0.97),
                "high_similarity_public_act_ids": high,
            }

    return {
        "selection_sha256": provenance.file_sha256(selection_path),
        "learning_acts": len(learning_doc_ids),
        "learning_substantive_shingles_df_le_10": len(substantive_shingles),
        "learning_boilerplate_shingles_df_gt_10": len(boilerplate_shingles),
        "cohort_120": cohort_stats,
        "extension_240": ext_stats,
        "semantic_document_similarity": semantic_section,
    }


def leakage_audit(cache: Path, *, semantic_model: str | None = None, semantic_revision: str | None = None,
                  historical_corpora: list[str] = (), ruslawod_shards: Path | None = None,
                  ruslawod_selection: Path | None = None) -> dict:
    """Comprehensive cross-dataset, historical-corpus, semantic, and RusLawOD leakage audit.
    Outputs aggregate counts, hashes, and structural diagnostics only (zero raw text)."""
    registry = real_data.load_registry()
    reg_sha = provenance.file_sha256(real_data.ROOT / "evaluation" / "datasets.json")
    mod_sha = provenance.file_sha256(real_data.ROOT / "evaluation" / "models.json")
    repo_shingles = real_data.repository_shingles()
    loaded = real_data.registered_parts(registry, cache)

    protected_index = real_data.NearDuplicateIndex()
    dev_index = real_data.NearDuplicateIndex()
    ru_other_index = real_data.NearDuplicateIndex()
    protected_units: list[tuple[str, str, str]] = []
    learning_units: list[tuple[str, str, str]] = []
    label_sigs: dict[str, dict[str, set]] = defaultdict(lambda: defaultdict(set))
    inventory = []

    for item, samples, roles in loaded:
        part_counts = Counter(roles)
        inventory.append({
            "id": item["id"], "language": item["language"], "domain": item.get("domain"),
            "role": item["role"], "sha256": item["sha256"],
            "coverage": item["annotation"]["coverage"],
            "parts": dict(sorted(part_counts.items())),
        })
        labels = {**item.get("auxiliary_labels", {}), **item["labels"]}
        multiline = item["format"] in ("tab", "factrueval") or item["format"] in real_data.annotation.DOCUMENT_FORMATS
        for (text, spans), role in zip(samples, roles):
            owner = f"{item['id']}/{role}"
            if role in real_data.PROTECTED_ROLES:
                protected_index.add(owner, text)
                for u in _iter_eval_units(text, multiline_split=multiline):
                    protected_units.append((owner, item["language"], u))
            elif role == "development":
                dev_index.add(owner, text)
                for u in _iter_eval_units(text, multiline_split=multiline):
                    learning_units.append((owner, item["language"], u))
            elif role == "training":
                if not item["id"].startswith("ruslawod-"):
                    for u in _iter_eval_units(text, multiline_split=multiline):
                        learning_units.append((owner, item["language"], u))
            if item["language"] == "ru" and not item["id"].startswith("ruslawod-"):
                ru_other_index.add(owner, text)
            if spans is not None and item["annotation"]["coverage"] == "complete":
                norm = real_data.normalized(text)
                if norm:
                    gold = [(s, e, labels[l]) for s, e, l in spans if l in labels]
                    label_sigs[norm][owner].add(real_data.mention_signature(text, gold))

    protected_index.finalize()
    dev_index.finalize()
    ru_other_index.finalize()

    # Cross-dataset / cross-part lexical & near-duplicate matrix against all protected parts
    against_protected: dict[str, dict] = {}
    train_vs_dev: dict[str, dict] = {}
    for item, samples, roles in loaded:
        multiline = item["format"] in ("tab", "factrueval") or item["format"] in real_data.annotation.DOCUMENT_FORMATS
        by_role: dict[str, list[str]] = defaultdict(list)
        for (text, _), role in zip(samples, roles):
            by_role[role].append(text)
        for role, texts in sorted(by_role.items()):
            owner = f"{item['id']}/{role}"
            exclude = owner if role in real_data.PROTECTED_ROLES else None
            by_kind: Counter[str] = Counter()
            by_pair: dict[str, Counter[str]] = defaultdict(Counter)
            repo_hits = 0
            unit_count = 0
            for text in texts:
                if real_data.leaked(text, repo_shingles):
                    repo_hits += 1
                units = _iter_eval_units(text, multiline_split=multiline)
                unit_count += len(units)
                for u in units:
                    kind, owners, _ = protected_index.match_detail(u, exclude_owner=exclude, check_near=True)
                    if kind is not None:
                        by_kind[kind] += 1
                        for hit_owner in sorted(owners):
                            by_pair[hit_owner][kind] += 1
            against_protected[owner] = {
                "samples": len(texts),
                "units_checked": unit_count,
                "repository_shingle_hits": repo_hits,
                "overlap_by_kind": dict(sorted(by_kind.items())),
                "overlap_by_protected_part": {k: dict(sorted(v.items())) for k, v in sorted(by_pair.items())},
            }
            if role == "training":
                d_kind: Counter[str] = Counter()
                d_pair: dict[str, Counter[str]] = defaultdict(Counter)
                for text in texts:
                    for u in _iter_eval_units(text, multiline_split=multiline):
                        kind, owners, _ = dev_index.match_detail(u, check_near=True)
                        if kind is not None:
                            d_kind[kind] += 1
                            for hit_owner in sorted(owners):
                                d_pair[hit_owner][kind] += 1
                if d_kind:
                    train_vs_dev[owner] = {
                        "overlap_by_kind": dict(sorted(d_kind.items())),
                        "overlap_by_dev_part": {k: dict(sorted(v.items())) for k, v in sorted(d_pair.items())},
                    }
        print(f"lexical audit done: {item['id']}", flush=True)

    # Cross-owner identical normalized texts with conflicting annotations
    cross_owner_conflicts: Counter[str] = Counter()
    cross_owner_identical: Counter[str] = Counter()
    for norm, owner_map in label_sigs.items():
        if len(owner_map) < 2:
            continue
        owners = sorted(owner_map)
        for i in range(len(owners)):
            for j in range(i + 1, len(owners)):
                pair = f"{owners[i]}<->{owners[j]}"
                cross_owner_identical[pair] += 1
                if owner_map[owners[i]] != owner_map[owners[j]]:
                    cross_owner_conflicts[pair] += 1

    historical_report, historical_sem = _audit_historical_corpora(list(historical_corpora), protected_index,
                                                                  repo_shingles)
    semantic_report = None
    if semantic_model:
        semantic_report = _run_semantic_audit(protected_units, learning_units, historical_sem,
                                              semantic_model, semantic_revision)

    ruslawod_report = None
    if ruslawod_shards is not None and ruslawod_selection is not None:
        ruslawod_report = _audit_ruslawod(ruslawod_shards, ruslawod_selection, ru_other_index,
                                          semantic_model, semantic_revision)

    return {
        "purpose": "Comprehensive data leakage audit across all registered datasets, historical prepared corpora, "
                   "semantic similarity, and RusLawOD held-out selection. Aggregate counts and hashes only; zero text.",
        "datasets_register_sha256": reg_sha,
        "models_register_sha256": mod_sha,
        "inventory": inventory,
        "lexical_and_near_duplicate_vs_protected": against_protected,
        "lexical_and_near_duplicate_train_vs_dev": train_vs_dev,
        "cross_owner_identical_complete_texts": dict(sorted(cross_owner_identical.items())),
        "cross_owner_annotation_conflicts": dict(sorted(cross_owner_conflicts.items())),
        "historical_corpora": historical_report,
        "semantic_audit": semantic_report,
        "ruslawod_heldout_audit": ruslawod_report,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--cache", type=Path, default=Path("/kaggle/temp/cache"))
    parser.add_argument("--corpus", type=Path, default=None, help="prepared corpus to audit instead of the register")
    parser.add_argument("--leakage-audit", action="store_true",
                        help="run comprehensive cross-dataset, near-duplicate, semantic, and historical corpus audit")
    parser.add_argument("--semantic-model", default=None,
                        help="pinned HF embedding model for GPU semantic audit (e.g. intfloat/multilingual-e5-small)")
    parser.add_argument("--semantic-revision", default=None, help="pinned HF commit SHA for --semantic-model")
    parser.add_argument("--historical-corpus", action="append", default=[],
                        help="NAME=DIR historical prepared corpus to audit against current protected parts")
    parser.add_argument("--ruslawod-shards", type=Path, default=None,
                        help="directory containing pinned ruslawod_01..11.parquet shards")
    parser.add_argument("--ruslawod-selection", type=Path, default=None,
                        help="selection.json for ru-admin-heldout-20261201")
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    if args.leakage_audit:
        result = leakage_audit(
            args.cache,
            semantic_model=args.semantic_model,
            semantic_revision=args.semantic_revision,
            historical_corpora=args.historical_corpus,
            ruslawod_shards=args.ruslawod_shards,
            ruslawod_selection=args.ruslawod_selection,
        )
        (args.output / "leakage-audit.json").write_text(
            json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
        return 0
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
            if role in real_data.PROTECTED_ROLES:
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
