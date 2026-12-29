"""Prepare learning corpora and train the local spaCy name recognizer from admitted real data (QR-07).

    python evaluation/train_ner.py prepare --work DIR                  # corpora + receipt (Kaggle)
    python evaluation/train_ner.py train --work OUT --data DIR [--init MODEL] [--include-partial]  # Kaggle CPU
    python evaluation/train_ner.py package --work DIR --source MODEL --target src/privacyguard/models/ner

Run `prepare` and `train` through evaluation/kaggle_run.py: every ML computation runs on
Kaggle (QR-13). Only training and development parts of evaluation/datasets.json are learned
from; test parts are read only to remove leaked learning samples. Work folders hold dataset
text and stay outside the repository; receipts hold aggregate counts only.
`prepare` also writes JSON lines with character spans, the input of train_transformer.py.
Every corpus and trained pipeline carries a provenance record (evaluation/provenance.py);
`package` into the product's model folder requires a deployable lineage.
"""

import argparse
import gc
import json
import os
import shutil
import subprocess
import sys
import unicodedata
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "evaluation"))
sys.path.insert(0, str(ROOT / "src"))

import provenance  # noqa: E402
import real_data  # noqa: E402
from privacyguard.detection_ner import model_digest  # noqa: E402

LABELS = ("PERSON", "ORGANIZATION")  # shipped; LOCATION is trained as a contrast class and ignored
# Files spaCy needs to load the trained pipeline. Training logs and meta stay behind.
MODEL_FILES = ("config.cfg", "meta.json", "tokenizer", "vocab", "tok2vec", "ner")


def _chunks(text: str, spans: list[tuple[int, int, str]]):
    """Mask fragments of cross-line mentions. Neither fragment is an O token."""
    ordered = sorted(spans)
    idx, total = 0, len(ordered)
    start = 0
    for line in text.split("\n"):
        end = start + len(line)
        while idx < total and ordered[idx][1] <= start:
            idx += 1
        if line.strip():
            inner = []
            j = idx
            while j < total and ordered[j][0] < end:
                s, e, label = ordered[j]
                if start <= s and e <= end:
                    inner.append((s - start, e - start, label))
                elif max(s, start) < min(e, end):
                    inner.append((max(s, start) - start, min(e, end) - start, real_data.annotation.UNKNOWN))
                j += 1
            yield line, inner
        start = end + 1


def _cache() -> Path:
    return Path(os.environ.get("LOCALAPPDATA", Path.home())) / "PrivacyGuard" / "cache" / "datasets"


def _blank(char: str) -> bool:
    return char.isspace() or unicodedata.category(char) == "Cf"


def _trim(text: str, start: int, end: int) -> tuple[int, int]:
    """Blank characters never belong to a mention (the recognizers trim them the same way)."""
    while start < end and _blank(text[start]):
        start += 1
    while end > start and _blank(text[end - 1]):
        end -= 1
    return start, end


def _original_spans(aligned, kept):
    originals = {}
    for span, original in aligned:
        originals.setdefault((span.start, span.end, span.label_), original)
    return sorted(originals[span.start, span.end, span.label_] for span in kept)


def load(cache: Path) -> list:
    """Every registered dataset with its parsed samples and the part of each sample."""
    root = real_data.resolve_storage_root(None, repo_root=ROOT)
    storage = real_data.CloudStorage(root) if root is not None else None
    return real_data.registered_parts(real_data.load_registry(), cache, storage)


def test_index(loaded) -> tuple[set[int], set[str]]:
    """8-word shingles and normalized texts (whole samples and lines) of every test part, plus
    repository shingles. A short learning line equal to a test text escapes the shingle check;
    1.2.0 trained on 306 such KazNERD sentences, so both checks apply since the ML cycle after 1.2.0."""
    shingles = real_data.repository_shingles()
    keys: set[str] = set()
    for item, samples, roles in loaded:
        for (text, _), role in zip(samples, roles):
            if role in real_data.PROTECTED_ROLES:
                shingles.update(real_data._shingles(real_data._words(text)))
                keys.update(real_data.normalized(line) for line in [text, *text.split("\n")])
    keys.discard("")
    return shingles, keys


def protected_leakage_index(loaded) -> real_data.NearDuplicateIndex:
    """Multi-level near-duplicate index over every protected test/reference part."""
    index = real_data.NearDuplicateIndex()
    for item, samples, roles in loaded:
        for (text, _), role in zip(samples, roles):
            if role in real_data.PROTECTED_ROLES:
                index.add(f"{item['id']}/{role}", text)
    index.finalize()
    return index


def prepare(work: Path, cache: Path | None = None, training_budget: list[str] | None = None,
            *, purpose: str = "deployment", training_datasets: list[str] | None = None,
            positive_auxiliary_only: bool = False, jsonl_only: bool = False) -> dict:
    """Learning corpora from the training and development parts.

    Steps, each counted per dataset in the receipt (decisions: docs/quality/README.md §3):
    skip misaligned samples; trim blanks from mentions; split long texts into lines (mentions
    crossing a line break are counted and dropped); exclude lines sharing an 8-word shingle or
    a normalized text with any test part or repository text; keep one copy of a line repeated
    with the same mentions and drop a line repeated with conflicting mentions; drop development
    training lines overlapping development; keep the longest of overlapping mentions.
    Optional language limits sample training rows by text hash. Incomplete annotations are
    exported for auxiliary objectives, outside the supervised trainer inputs.
    """
    import spacy
    from spacy.tokens import DocBin
    from spacy.util import filter_spans

    if work.resolve().is_relative_to(ROOT):
        raise SystemExit("the work directory must be outside the repository")
    if purpose not in {"deployment", "research"}:
        raise SystemExit("unknown preparation purpose")
    budget = real_data.training_budget(training_budget)
    work.mkdir(parents=True, exist_ok=True)
    nlp = spacy.blank("xx")
    loaded = load(cache or _cache())
    # Every source, protected ones included, must have parsed completely: a truncated test part
    # would leave its texts out of the leakage index (fail closed; quarantined learning-only
    # sources are reported and never train).
    for item, samples, _ in loaded:
        real_data.require_complete_source(item, real_data.PARSE_COUNTS.get(item["id"], {}), len(samples), 1)
    repo_shingles = real_data.repository_shingles()
    protected_index = protected_leakage_index(loaded)
    lines: dict[str, list] = {"training": [], "development": [], "auxiliary": []}
    blocked = real_data.document_leakage(loaded)
    receipt: dict = {"datasets": {}, "excluded_document_leakage": len(blocked),
                     "purpose": purpose, "training_budget": budget, "training_datasets": training_datasets,
                     "positive_auxiliary_only": positive_auxiliary_only,
                     **({"jsonl_only": True} if jsonl_only else {})}
    if set(training_datasets or ()) - {item["id"] for item, _, _ in loaded if "training" in real_data.parts(item)}:
        raise SystemExit("training dataset selection contains no such training entry")
    families = Counter(item["release_family"] for item, _, _ in loaded if item.get("release_family")
                       and (training_datasets is None or item["id"] in training_datasets))
    if any(count > 1 for count in families.values()):
        raise SystemExit("select one release of each release family with --training-dataset: "
                         + ", ".join(sorted(name for name, count in families.items() if count > 1)))
    counters: dict[str, Counter] = {}
    for item, samples, roles in real_data.without_document_leakage(loaded, blocked):
        if not set(real_data.parts(item)) & real_data.LEARNING_ROLES:
            continue
        counts = counters[item["id"]] = Counter()
        # Auxiliary LOCATION mentions teach the model what is not a name or an organization.
        labels = {**item.get("auxiliary_labels", {}), **item["labels"]}
        coverage = item["annotation"]["coverage"]
        for (text, spans), part in zip(samples, roles):
            if part not in real_data.LEARNING_ROLES:
                continue
            if part == "training":
                if (training_datasets is not None and item["id"] not in training_datasets
                        or purpose == "deployment" and item.get("deployable_training") is not True
                        or item.get("quarantined_corrupt_source")):
                    counts["training_excluded_by_scope"] += 1
                    continue
                if coverage != "complete":
                    part = "auxiliary"
            mapped_labels = labels
            if item["format"] in real_data.annotation.DOCUMENT_FORMATS and part != "auxiliary":
                allowed_doc_labels = set(LABELS) | set(real_data.annotation.AUXILIARY_CONTRAST)
                mapped_labels = {label: mapped for label, mapped in labels.items() if mapped in allowed_doc_labels}
                if not any(mapped in LABELS for mapped in mapped_labels.values()):
                    counts[f"{part}_excluded_no_ner_labels"] += 1
                    continue
                if item["format"] == real_data.annotation.AI_FORMAT:
                    # Mask training tokens and exclude incomplete lines from development scoring.
                    mapped_labels[real_data.annotation.UNKNOWN] = real_data.annotation.UNKNOWN
            if spans is None:
                counts[f"{part}_skipped_misaligned"] += 1
                continue
            gold = []
            schema_masked = frozenset(item.get("schema_masked_labels") or ()) if part == "training" else frozenset()
            for s, e, label in spans:
                if label in mapped_labels:
                    start, end = _trim(text, s, e)
                    counts["mentions_trimmed"] += (start, end) != (s, e)
                    if start < end:
                        gold.append((start, end, mapped_labels[label]))
                elif label in schema_masked and real_data.embedded_organization(text[s:e]):
                    # An organization inside a position, venue or event: unlabelled by the source
                    # schema, labelled by the guide, so it is masked, never negative (QR-02).
                    start, end = _trim(text, s, e)
                    if start < end:
                        gold.append((start, end, real_data.annotation.UNKNOWN))
                        counts["training_schema_masked_spans"] += 1
            chunks = list(_chunks(text, gold))
            counts["mentions_crossing_lines_masked"] += sum("\n" in text[s:e] for s, e, _ in gold)
            for chunk, inner in chunks:
                if positive_auxiliary_only and part == "auxiliary" and not any(label in LABELS for *_, label in inner):
                    counts["auxiliary_excluded_without_target_mentions"] += 1
                elif real_data.leaked(chunk, repo_shingles):
                    counts[f"{part}_excluded_shingle_overlap_with_test_or_repository"] += 1
                else:
                    # Learning side (v3): any substantive shared line or shingle excludes the line.
                    near_hit = protected_index.match(chunk, check_near=True)
                    if near_hit in real_data.DUPLICATE_KINDS:
                        counts[f"{part}_excluded_normalized_duplicate_of_test"] += 1
                    elif real_data.excludes(near_hit):  # near duplicates and any unknown kind
                        counts[f"{part}_excluded_near_duplicate_of_test"] += 1
                    else:
                        if near_hit in real_data.BOILERPLATE_KINDS:
                            counts[f"{part}_boilerplate_overlap_kept"] += 1
                        lines[part].append((item, chunk, inner))
    variants: dict[str, set] = defaultdict(set)
    for part, rows in lines.items():
        for _, chunk, inner in rows:
            variants[part, real_data.normalized(chunk)].add(real_data.mention_signature(chunk, inner))
    dev_keys = {real_data.normalized(chunk) for _, chunk, _ in lines["development"]}
    dev_shingles = {shingle for _, chunk, _ in lines["development"]
                    for shingle in real_data._shingles(real_data._words(chunk))}
    dev_near_index = real_data.NearDuplicateIndex()
    for dev_item, dev_chunk, _ in lines["development"]:
        dev_near_index.add(f"{dev_item['id']}/development", dev_chunk)
    dev_near_index.finalize()
    supervised_keys = dev_keys | {real_data.normalized(chunk) for _, chunk, _ in lines["training"]}
    bins = {"training": DocBin(), "development": DocBin(), "auxiliary": DocBin()}
    for part, rows in lines.items():
        emitted: set[str] = set()
        clean: dict[str, list] = defaultdict(list)
        for item, chunk, inner in rows:
            counts = counters[item["id"]]
            # Keep uncertain development text in the leakage indexes built above.
            if part == "development" and any(label == real_data.annotation.UNKNOWN for _, _, label in inner):
                counts["development_excluded_incomplete_lines"] += 1
                continue
            key = real_data.normalized(chunk)
            if part != "development" and (
                    key in dev_keys or real_data.leaked(chunk, dev_shingles)
                    or real_data.excludes(dev_near_index.match(chunk, check_near=True))):
                counts[f"{part}_excluded_overlap_with_development"] += 1
            elif part == "auxiliary" and key in supervised_keys:
                counts["auxiliary_excluded_also_in_supervised"] += 1
            elif len(variants[part, key]) > 1:
                counts[f"{part}_dropped_repeated_with_conflicting_mentions"] += 1
            elif key in emitted:
                counts[f"{part}_dropped_repeated_copy"] += 1
            else:
                emitted.add(key)
                clean[item["id"]].append((item, chunk, inner))
        limits = real_data.allocate({name: len(kept) for name, kept in clean.items()},
                                    {name: kept[0][0]["language"] for name, kept in clean.items()},
                                    budget if part == "training" else None)
        chosen = []
        for name, kept in clean.items():
            chosen += real_data.budgeted(kept, limits[name], key=lambda row: row[1])
            counters[name][f"{part}_not_selected_over_budget"] += len(kept) - limits[name]
        with open(work / f"{part}.jsonl", "w", encoding="utf-8", newline="\n") as handle:
            for item, chunk, inner in chosen:
                counts = counters[item["id"]]
                row = {"dataset": item["id"], "language": item["language"], "text": chunk,
                       "annotation": item["annotation"]}
                if "domain" in item:
                    row["domain"] = item["domain"]
                counts[f"{part}_samples"] += 1
                if part == "auxiliary" and not inner:
                    handle.write(json.dumps({**row, "spans": inner}, ensure_ascii=False) + "\n")
                    continue
                unknown = [(s, e) for s, e, label in inner if label == real_data.annotation.UNKNOWN]
                if unknown:
                    inner = [m for m in inner if m[2] != real_data.annotation.UNKNOWN]
                doc = nlp.make_doc(chunk)
                ents = []
                for s, e, label in inner:
                    span = doc.char_span(s, e, label=label, alignment_mode="expand")
                    if span is None:
                        counts["mentions_unaligned"] += 1
                        unknown.append((s, e))
                    else:
                        ents.append((span, (s, e, label)))
                kept = filter_spans([span for span, _ in ents])
                counts["mentions_nested_dropped"] += len(ents) - len(kept)
                char_spans = _original_spans(ents, kept)
                # A discarded overlapping span can extend beyond the winner. Keep
                # only the winning positive, and withhold supervision on its tail.
                retained = set(char_spans)
                unknown.extend((s, e) for _, (s, e, label) in ents if (s, e, label) not in retained)
                if unknown:
                    row["unknown"] = [list(pair) for pair in sorted(set(unknown))]
                    counts[f"{part}_unknown_regions"] += len(row["unknown"])
                if part == "auxiliary":
                    # Partial labels: tokens outside the known mentions are missing, never negative (QR-02).
                    # Apply the same flat filter_spans output to JSONL and DocBin for training-serving consistency.
                    handle.write(json.dumps({**row, "spans": char_spans}, ensure_ascii=False) + "\n")
                    counts["auxiliary_tokens"] += len(doc)
                    if kept:
                        doc.set_ents(kept, default="missing")
                        if not jsonl_only:
                            bins[part].add(doc)
                        counts["auxiliary_spacy_docs"] += 1
                        for span in kept:
                            counts[f"auxiliary_{span.label_}"] += 1
                    continue
                if unknown:
                    masked = [doc.char_span(s, e, alignment_mode="expand") for s, e in unknown]
                    positive = {i for k in kept for i in range(k.start, k.end)}
                    missing = {i for span in masked if span is not None
                               for i in range(span.start, span.end)} - positive
                    doc.set_ents(kept, missing=[doc[i:i + 1] for i in sorted(missing)], default="outside")
                else:
                    doc.ents = kept
                if not jsonl_only:
                    bins[part].add(doc)
                # Character spans of the kept mentions on the original line (training-serving consistency).
                handle.write(json.dumps({**row, "spans": char_spans}, ensure_ascii=False) + "\n")
                counts[f"{part}_tokens"] += len(doc)
                for span in kept:
                    counts[f"{part}_{span.label_}"] += 1
    # Serializing a DocBin copies it several times: release the row and index structures first and
    # each DocBin once written, so the peak fits a 13 GB research runtime (the output is unchanged).
    del lines, variants, dev_keys, dev_shingles, dev_near_index, supervised_keys, emitted, clean, chosen
    del repo_shingles, protected_index, blocked
    loaded = [(item, None, set(roles)) for item, _, roles in loaded]  # the receipt needs only ids and roles
    gc.collect()
    suffixes = ("jsonl",) if jsonl_only else ("spacy", "jsonl")
    for part in bins:
        if not jsonl_only:
            bins[part].to_disk(work / f"{part}.spacy")
        bins[part] = None
        gc.collect()
        for suffix in suffixes:
            receipt[f"{part}_{suffix}_sha256"] = provenance.file_sha256(work / f"{part}.{suffix}")
    receipt["parse_counts"] = {name: dict(sorted(value.items())) for name, value in real_data.PARSE_COUNTS.items()}
    for item, _, _ in loaded:
        if item["id"] in counters:
            receipt["datasets"][item["id"]] = {"sha256": item["sha256"], "licence": item["licence"],
                                               "annotation": item["annotation"],
                                               "deployable_training": item.get("deployable_training"),
                                               **dict(sorted(counters[item["id"]].items()))}
            print(item["id"], receipt["datasets"][item["id"]], flush=True)
    files = {f"{part}.{suffix}": receipt[f"{part}_{suffix}_sha256"] for part in bins for suffix in suffixes}
    leakage_audit = {
        "scan_version": real_data.SCAN_VERSION,
        "datasets_register_sha256": provenance.file_sha256(ROOT / "evaluation" / "datasets.json"),
        "protected_fingerprint": provenance.protected_partitions_fingerprint(),
        "checks": [
            "exact", "normalized", "line_normalized", "shingle_8_substantive", "near_duplicate_jaccard",
            "near_duplicate_containment", "near_duplicate_short", "repository_shingles",
            "dev_vs_train_near_duplicate",
        ],
        "protected_datasets": sorted({item["id"] for item, _, roles in loaded
                                      if set(roles) & real_data.PROTECTED_ROLES}),
    }
    record = provenance.corpus_record(receipt, files, purpose=purpose, leakage_audit=leakage_audit)
    (work / provenance.FILE).write_text(json.dumps(record, indent=2, sort_keys=True) + "\n", encoding="utf-8",
                                        newline="\n")
    receipt["leakage_audit"] = leakage_audit
    receipt["provenance_sha256"] = provenance.file_sha256(work / provenance.FILE)
    (work / "prepare-receipt.json").write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8")
    return receipt


def train(work: Path, data: Path, seed: int, overrides: list[str], init: Path | None = None,
          include_partial: bool = False) -> dict:
    """spaCy training; fails closed on missing, tampered, stale, or contaminated corpus/parent provenance.

    `include_partial` adds the auxiliary corpus, whose unannotated tokens are missing values."""
    config = ROOT / "evaluation" / "ner" / "config.cfg"
    work.mkdir(parents=True, exist_ok=True)
    required = ("training.spacy", "development.spacy") + (("auxiliary.spacy",) if include_partial else ())
    try:
        corpus, _ = provenance.require_corpus_integrity(data, allow_research=True, require_fresh=True,
                                                        require_files=required)
    except provenance.ProvenanceError as exc:
        raise SystemExit(f"training blocked by leakage/provenance gate: {exc}") from None
    parent = None
    if init is not None:
        try:
            parent = provenance.require_parent_integrity(init, allow_research=True)
        except provenance.ProvenanceError as exc:
            raise SystemExit(f"continued training blocked by parent provenance gate: {exc}") from None
        config = continued_config(config, init, work / "config-continued.cfg")
    train_path = data / "training.spacy"
    if include_partial:
        train_path = work / "training-with-partial"
        train_path.mkdir(exist_ok=True)
        for name in ("training.spacy", "auxiliary.spacy"):
            shutil.copyfile(data / name, train_path / name)
    command = [
        sys.executable, "-m", "spacy", "train", str(config),
        "--output", str(work / "output"), "--paths.train", str(train_path),
        "--paths.dev", str(data / "development.spacy"), "--system.seed", str(seed), *overrides,
    ]
    subprocess.run(command, check=True)
    record = provenance.derive("continue" if init is not None else "train", source=parent, corpus=corpus,
                               include_partial=include_partial, unverified=[],
                               settings={"config_sha256": provenance.file_sha256(config), "seed": seed,
                                         "overrides": overrides})
    for name in ("model-best", "model-last"):
        if (work / "output" / name).is_dir():
            provenance.stamp(work / "output" / name, record)
    return record


def continued_config(config: Path, init: Path, target: Path) -> Path:
    """Training config that continues from an existing pipeline (packaged or a checkpoint):
    `tok2vec` and `ner` are sourced from `init` instead of being created, so their weights and
    labels are the starting point. The training recipe is otherwise unchanged."""
    lines, skip = [], False
    for line in config.read_text(encoding="utf-8").splitlines():
        if line.startswith("["):
            skip = line.startswith(("[components.tok2vec", "[components.ner"))
            if line in ("[components.tok2vec]", "[components.ner]"):
                lines += [line, f"source = {json.dumps(init.as_posix())}", ""]
                continue
        if not skip:
            lines.append(line)
    target.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    return target


def package(work: Path, target: Path, source: Path | None = None, *, data: Path | None = None) -> str:
    """Packaged pipeline with its provenance record inside (covered by the directory digest).

    The record comes from the source pipeline itself, never from the work folder, so a moved,
    renamed or copied checkpoint keeps its lineage and a modified one loses it. Packaging into
    the product's model folder requires a deployable lineage; other targets (research) do not.
    Promotion itself is decided by `provenance.py check` on the register (QR-14)."""
    source = source or work / "output" / "model-best"
    try:
        origin = provenance.load(source)
    except provenance.ProvenanceError as exc:
        origin, unverified = None, [str(exc)]
    else:
        unverified = [] if origin is not None else ["source provenance missing"]
    record = provenance.derive("package", source=origin, unverified=unverified)
    if target.resolve().is_relative_to((ROOT / "src" / "privacyguard" / "models").resolve()):
        provenance.require_deployable(record)
    if target.exists():
        shutil.rmtree(target)
    target.mkdir(parents=True)
    for name in MODEL_FILES:
        path = source / name
        if path.is_dir():
            shutil.copytree(path, target / name)
        else:
            shutil.copy2(path, target / name)
    # Training paths name the maintainer's machine; the shipped config keeps none.
    config = (target / "config.cfg").read_text(encoding="utf-8").splitlines()
    config = [f"{line.split(' = ', 1)[0]} = null" if line.startswith(("train = ", "dev = ")) else line
              for line in config]
    (target / "config.cfg").write_text("\n".join(config) + "\n", encoding="utf-8", newline="\n")
    _prune_strings(target, data or work)
    meta = json.loads((target / "meta.json").read_text(encoding="utf-8"))
    # Training metadata keeps machine paths and timings; only what spaCy needs stays.
    keep = {key: meta[key] for key in ("lang", "name", "version", "spacy_version", "pipeline", "components",
                                       "disabled", "labels", "performance") if key in meta}
    keep["name"], keep["version"] = "privacyguard_ner", "1.0.0"
    (target / "meta.json").write_text(json.dumps(keep, indent=2, sort_keys=True) + "\n", encoding="utf-8",
                                      newline="\n")
    provenance.stamp(target, record)
    return model_digest(target)


def _prune_strings(target: Path, work: Path) -> None:
    """Drop the training vocabulary from the string store; features are hashed, so output must not change.

    The full store lists every token seen in training (dataset text). Only labels and
    component strings are needed. Predictions on the development corpus are compared
    before and after; any difference stops packaging.
    """
    import spacy
    from spacy.tokens import DocBin

    full = spacy.load(target)
    texts = [doc.text for doc in DocBin().from_disk(work / "development.spacy").get_docs(full.vocab)]
    expected = [[(e.start_char, e.end_char, e.label_) for e in doc.ents] for doc in full.pipe(texts)]
    keep = sorted({*full.get_pipe("ner").labels, *full.pipe_names, "", "O"})
    (target / "vocab" / "strings.json").write_text(json.dumps(keep), encoding="utf-8", newline="\n")
    pruned = spacy.load(target)
    actual = [[(e.start_char, e.end_char, e.label_) for e in doc.ents] for doc in pruned.pipe(texts)]
    if actual != expected:
        raise SystemExit("pruned string store changes predictions; packaging stopped")
    print(f"string store pruned; {len(texts)} development texts give identical entities", flush=True)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("command", choices=("prepare", "train", "package"))
    parser.add_argument("--work", type=Path, required=True)
    parser.add_argument("--data", type=Path, default=None, help="prepared corpora (default: --work)")
    parser.add_argument("--cache", type=Path, default=None, help="dataset cache (default: LOCALAPPDATA)")
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--override", action="append", default=[],
                        help="spaCy config override, repeatable, e.g. --override=--training.max_steps=6000")
    parser.add_argument("--target", type=Path, default=ROOT / "src" / "privacyguard" / "models" / "ner")
    parser.add_argument("--source", type=Path, default=None, help="model directory to package (default: model-best)")
    parser.add_argument("--training-budget", nargs="*", default=None, metavar="LANG=N",
                        help="prepare: optional independent training limits, e.g. kk=30000")
    parser.add_argument("--training-dataset", action="append", help="prepare: restrict training to listed dataset IDs")
    parser.add_argument("--positive-auxiliary-only", action="store_true",
                        help="prepare: keep only auxiliary lines with a PERSON or ORGANIZATION label")
    parser.add_argument("--jsonl-only", action="store_true",
                        help="prepare: write JSONL only (transformer training; no spaCy DocBins, bounded memory)")
    parser.add_argument("--purpose", choices=("deployment", "research"), default="deployment",
                        help="prepare: use research-only sources only for research")
    parser.add_argument("--include-partial", action="store_true",
                        help="train: also learn from auxiliary partial labels (unannotated tokens missing)")
    parser.add_argument("--init", type=Path, default=None,
                        help="train: continue from this spaCy pipeline (evaluation/models.json lineage)")
    args = parser.parse_args()
    if args.command == "prepare":
        prepare(args.work, args.cache, args.training_budget,
                purpose=args.purpose, training_datasets=args.training_dataset,
                positive_auxiliary_only=args.positive_auxiliary_only, jsonl_only=args.jsonl_only)
    elif args.command == "train":
        train(args.work, args.data or args.work, args.seed, args.override, args.init, args.include_partial)
    else:
        print(package(args.work, args.target, args.source, data=args.data))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
