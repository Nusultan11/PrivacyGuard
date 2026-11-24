"""Train the local multilingual name/organization recognizer from admitted real data (QR-07).

    python evaluation/train_ner.py prepare --work DIR     # fetch, leakage-check, convert
    python evaluation/train_ner.py train --work DIR       # spaCy training with evaluation/ner/config.cfg
    python evaluation/train_ner.py package --work DIR --target src/privacyguard/models/ner

Only datasets of evaluation/datasets.json with role `training` or `development` are read;
test splits (`held_out`, `reported_before`) are used only to remove leaked training samples.
The work directory must be outside the repository: it holds dataset text. The receipt
written by `prepare` holds aggregate counts only.
"""

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "evaluation"))
sys.path.insert(0, str(ROOT / "src"))

import real_data  # noqa: E402

LABELS = ("PERSON", "ORGANIZATION")  # shipped; LOCATION is trained as a contrast class and ignored
# Files spaCy needs to load the trained pipeline. Training logs and meta stay behind.
MODEL_FILES = ("config.cfg", "meta.json", "tokenizer", "vocab", "tok2vec", "ner")


def _chunks(text: str, spans: list[tuple[int, int, str]]):
    """Split long documents at line breaks; mentions crossing a break are dropped."""
    start = 0
    for line in text.split("\n"):
        end = start + len(line)
        if line.strip():
            inner = [(s - start, e - start, label) for s, e, label in spans if start <= s and e <= end]
            yield line, inner
        start = end + 1


def _test_shingles() -> set[int]:
    registry = real_data.load_registry()
    cache = _cache()
    shingles = real_data.repository_shingles()
    for item in registry["datasets"]:
        if item["role"] in real_data.EVALUATION_ROLES:
            for text, _ in real_data.dataset_samples(item, real_data.fetch(item, cache)):
                words = real_data._words(text)
                shingles.update(hash(tuple(words[i:i + 8])) for i in range(len(words) - 7))
    return shingles


def _cache() -> Path:
    return Path(os.environ.get("LOCALAPPDATA", Path.home())) / "PrivacyGuard" / "cache" / "datasets"


def prepare(work: Path) -> dict:
    import spacy
    from spacy.tokens import DocBin
    from spacy.util import filter_spans

    if work.resolve().is_relative_to(ROOT):
        raise SystemExit("the work directory must be outside the repository")
    work.mkdir(parents=True, exist_ok=True)
    nlp = spacy.blank("xx")
    shingles = _test_shingles()
    bins = {"training": DocBin(), "development": DocBin()}
    receipt: dict = {"datasets": {}}
    for item in real_data.load_registry()["datasets"]:
        if item["role"] not in real_data.LEARNING_ROLES:
            continue
        data = real_data.fetch(item, _cache())
        counts: Counter = Counter()
        for text, spans in real_data.PARSERS[item["format"]](data):
            if spans is None:
                counts["skipped_misaligned"] += 1
                continue
            part = real_data.part_of(item, text)
            # Auxiliary LOCATION mentions teach the model what is not a name or an organization.
            labels = {**item.get("auxiliary_labels", {}), **item["labels"]}
            gold = [(s, e, labels[label]) for s, e, label in spans if label in labels]
            for chunk, inner in _chunks(text, gold):
                if real_data.leaked(chunk, shingles):
                    counts[f"{part}_excluded_overlap_with_test_or_repository"] += 1
                    continue
                doc = nlp.make_doc(chunk)
                ents = []
                for s, e, label in inner:
                    span = doc.char_span(s, e, label=label, alignment_mode="expand")
                    if span is None:
                        counts["mentions_unaligned"] += 1
                    else:
                        ents.append(span)
                kept = filter_spans(ents)
                counts["mentions_nested_dropped"] += len(ents) - len(kept)
                doc.ents = kept
                bins[part].add(doc)
                counts[f"{part}_samples"] += 1
                counts[f"{part}_tokens"] += len(doc)
                for span in kept:
                    counts[f"{part}_{span.label_}"] += 1
        receipt["datasets"][item["id"]] = {"sha256": item["sha256"], "licence": item["licence"], **dict(counts)}
        print(item["id"], dict(counts), flush=True)
    for part, docbin in bins.items():
        docbin.to_disk(work / f"{part}.spacy")
        receipt[f"{part}_sha256"] = hashlib.sha256((work / f"{part}.spacy").read_bytes()).hexdigest()
    (work / "prepare-receipt.json").write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8")
    return receipt


def train(work: Path, seed: int) -> None:
    command = [
        sys.executable, "-m", "spacy", "train", str(ROOT / "evaluation" / "ner" / "config.cfg"),
        "--output", str(work / "output"), "--paths.train", str(work / "training.spacy"),
        "--paths.dev", str(work / "development.spacy"), "--system.seed", str(seed),
    ]
    subprocess.run(command, check=True)


def model_digest(directory: Path) -> str:
    """One SHA-256 over the relative path and SHA-256 of every file of a model directory."""
    digest = hashlib.sha256()
    files = sorted(path for path in directory.rglob("*") if path.is_file())
    for path in files:
        relative = path.relative_to(directory).as_posix()
        digest.update(f"{relative}\0{hashlib.sha256(path.read_bytes()).hexdigest()}\n".encode())
    return digest.hexdigest()


def package(work: Path, target: Path, source: Path | None = None) -> str:
    source = source or work / "output" / "model-best"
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
    _prune_strings(target, work)
    meta = json.loads((target / "meta.json").read_text(encoding="utf-8"))
    # Training metadata keeps machine paths and timings; only what spaCy needs stays.
    keep = {key: meta[key] for key in ("lang", "name", "version", "spacy_version", "pipeline", "components",
                                       "disabled", "labels", "performance") if key in meta}
    keep["name"], keep["version"] = "privacyguard_ner", "1.0.0"
    (target / "meta.json").write_text(json.dumps(keep, indent=2, sort_keys=True) + "\n", encoding="utf-8",
                                      newline="\n")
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
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--target", type=Path, default=ROOT / "src" / "privacyguard" / "models" / "ner")
    parser.add_argument("--source", type=Path, default=None, help="model directory to package (default: model-best)")
    args = parser.parse_args()
    if args.command == "prepare":
        prepare(args.work)
    elif args.command == "train":
        train(args.work, args.seed)
    else:
        print(package(args.work, args.target, args.source))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
