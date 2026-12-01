"""Provenance of learning corpora and model artifacts, and deployment eligibility (QR-01, QR-07, QR-14).

    python evaluation/provenance.py show DIR       # verified record and recomputed eligibility of an artifact
    python evaluation/provenance.py check          # every production model in evaluation/models.json

A record travels inside the artifact directory as `provenance.json` and is bound to the
artifact's other files by SHA-256 (`weights_digest`), so moving, renaming or copying the
directory keeps it, and changing a file breaks it. Every stage (corpus preparation,
training, continued training, export, quantization, packaging) embeds the record of its
input, so one record holds the whole lineage: datasets and their versions, corpus hashes,
parents, teacher models (pseudo-labeled datasets) and the pretrained base model.

Eligibility is never read from a record: `assess` recomputes it from the current registers.
Missing, unverifiable, modified, unknown or research-only provenance is never deployable.
Research artifacts are trained and evaluated as before; they only cannot be promoted.
Records hold identifiers, hashes and counts, never dataset text (QR-04).
"""

import argparse
import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCHEMA = "privacyguard.provenance.v1"
FILE = "provenance.json"
TRAINED = frozenset({"train", "continue"})
DERIVED = frozenset({"export", "quantize", "fuse", "package"})
STAGES = frozenset({"corpus"}) | TRAINED | DERIVED
LEARNED_PARTS = ("training", "auxiliary")


class ProvenanceError(Exception):
    """A record that is missing, malformed or does not match its artifact. Message has no content."""


def _datasets() -> dict:
    registry = json.loads((ROOT / "evaluation" / "datasets.json").read_text(encoding="utf-8"))
    return {item["id"]: item for item in registry["datasets"]}


def _models() -> dict:
    return json.loads((ROOT / "evaluation" / "models.json").read_text(encoding="utf-8"))


def weights_digest(directory: Path) -> str:
    """SHA-256 over the relative path and SHA-256 of every file except the record itself."""
    directory = Path(directory)
    files = sorted((path for path in directory.rglob("*")
                    if path.is_file() and path.relative_to(directory).as_posix() != FILE),
                   key=lambda path: path.relative_to(directory).as_posix())
    if not files:
        raise ProvenanceError("artifact has no files")
    digest = hashlib.sha256()
    for path in files:
        relative = path.relative_to(directory).as_posix()
        digest.update(f"{relative}\0{hashlib.sha256(path.read_bytes()).hexdigest()}\n".encode())
    return digest.hexdigest()


def file_sha256(path: Path) -> str:
    with Path(path).open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


# Records ---------------------------------------------------------------------------

def corpus_record(receipt: dict, files: dict[str, str], *, purpose: str) -> dict:
    """Record of a prepared corpus: dataset versions, rights flags and per-part counts from the
    preparation receipt, and the SHA-256 of every corpus file."""
    datasets = []
    for name, counts in sorted(receipt["datasets"].items()):
        used = {part: counts.get(f"{part}_samples", 0) for part in ("training", "development", "auxiliary")}
        if not any(used.values()):
            continue
        datasets.append({"id": name, "sha256": counts["sha256"], "deployable_training": counts["deployable_training"],
                         "parts": used})
    return {"schema": SCHEMA, "stage": "corpus", "purpose": purpose, "files": dict(sorted(files.items())),
            "datasets": datasets}


def derive(stage: str, *, source: dict | None, corpus: dict | None = None, include_partial: bool = False,
           base_model: str | None = None, settings: dict | None = None, unverified: list[str] | None = None) -> dict:
    """Record of a stage. `source` is the record of the input artifact (parent checkpoint for
    continued training; trained or exported artifact for export, quantization and packaging)."""
    if stage not in STAGES - {"corpus"}:
        raise ProvenanceError("unknown stage")
    return {"schema": SCHEMA, "stage": stage, "source": source, "corpus": corpus,
            "include_partial": include_partial, "base_model": base_model, "settings": settings or {},
            "unverified": sorted(unverified or ())}


def stamp(directory: Path, record: dict) -> dict:
    """Bind a record to the artifact in `directory` and write it there."""
    directory = Path(directory)
    record = {**record, "artifact": {"sha256": weights_digest(directory)}}
    (directory / FILE).write_text(json.dumps(record, indent=2, sort_keys=True) + "\n", encoding="utf-8",
                                  newline="\n")
    return record


def load(directory: Path) -> dict | None:
    """The record of an artifact, verified against its files; None when there is none."""
    path = Path(directory) / FILE
    if not path.is_file():
        return None
    try:
        record = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise ProvenanceError("unreadable provenance record") from None
    if not isinstance(record, dict) or record.get("schema") != SCHEMA or not isinstance(record.get("artifact"), dict):
        raise ProvenanceError("unknown provenance schema")
    if record["artifact"].get("sha256") != weights_digest(directory):
        raise ProvenanceError("artifact files do not match their provenance record")
    return record


def registered(digest: str, models: dict | None = None) -> dict | None:
    """The registered record of an artifact identified by its digest (shipped models carry their
    record in evaluation/models.json; their directories predate embedded records)."""
    for model in (models or _models())["models"]:
        record = model.get("provenance")
        digests = {artifact.get(key) for artifact in model["artifacts"] for key in ("digest", "sha256")}
        if record and digest in digests:
            return {**record, "model": model["id"]}
    return None


def of_directory(directory: Path) -> dict | None:
    """Embedded record of a directory, or the registered record of its directory digest."""
    from privacyguard.detection_ner import model_digest  # noqa: PLC0415

    record = load(directory)
    return record if record is not None else registered(model_digest(Path(directory)))


def corpus_of(data: Path) -> tuple[dict | None, list[str]]:
    """Corpus record of a preparation folder and the files that no longer match it."""
    path = Path(data) / FILE
    if not path.is_file():
        return None, ["corpus provenance missing"]
    record = json.loads(path.read_text(encoding="utf-8"))
    changed = [name for name, digest in record.get("files", {}).items()
               if not (Path(data) / name).is_file() or file_sha256(Path(data) / name) != digest]
    return record, [f"corpus file {name} changed after preparation" for name in changed]


# Eligibility -----------------------------------------------------------------------

def assess(record: dict | None, *, datasets: dict | None = None, models: dict | None = None,
           _depth: int = 0) -> dict:
    """Recompute deployability of a record from the current registers.

    Returns `deployable`, every `reason` against it, the union of dataset `obligations`, and
    `exposure` (dataset parts learned or selected on, inherited through sources and teachers)."""
    datasets = datasets if datasets is not None else _datasets()
    models = models if models is not None else _models()
    reasons: list[str] = []
    obligations: set[str] = set()
    exposure = {"training": set(), "development": set()}
    if _depth > 32:
        return {"deployable": False, "reasons": ["lineage too deep"], "obligations": [],
                "exposure": {"training": [], "development": []}}
    if not isinstance(record, dict):
        return {"deployable": False, "reasons": ["provenance missing"], "obligations": [],
                "exposure": {"training": [], "development": []}}
    if record.get("schema") != SCHEMA or record.get("stage") not in STAGES:
        reasons.append("unknown provenance schema or stage")
    reasons += [f"unverified: {item}" for item in record.get("unverified", ())]
    stage = record.get("stage")

    def inherit(child: dict | None, label: str) -> None:
        result = assess(child, datasets=datasets, models=models, _depth=_depth + 1)
        reasons.extend(f"{label}: {reason}" for reason in result["reasons"])
        obligations.update(result["obligations"])
        for part in exposure:
            exposure[part] |= set(result["exposure"][part])

    if stage in TRAINED or record.get("legacy"):
        corpus = record.get("corpus")
        if not isinstance(corpus, dict):
            reasons.append("corpus provenance missing")
        else:
            if corpus.get("purpose") != "deployment":
                reasons.append("research-only corpus")
            for entry in corpus.get("datasets", ()):
                parts = entry.get("parts", {})
                learned = parts.get("training", 0) > 0 or (record.get("include_partial") and parts.get("auxiliary", 0) > 0)
                if parts.get("development", 0) > 0:
                    exposure["development"].add(f"{entry['id']}/development")
                if not learned:
                    continue
                exposure["training"].add(f"{entry['id']}/training")
                item = datasets.get(entry["id"])
                if item is None:
                    reasons.append(f"unregistered dataset {entry['id']}")
                    continue
                if item["sha256"] != entry.get("sha256"):
                    reasons.append(f"dataset {entry['id']} version differs from the register")
                if item.get("deployable_training") is not True:
                    reasons.append(f"dataset {entry['id']} is not deployable training data")
                obligations.update(item.get("obligations", ()))
                for teacher in item.get("teacher_models", ()):
                    annotator = next((m for m in models.get("annotation_models", ()) if m["id"] == teacher), None)
                    if annotator is not None:  # open-weight annotation model of an AI-verified corpus (QR-15)
                        if annotator.get("deployable_teacher") is not True:
                            reasons.append(f"teacher {teacher} output may not teach deployable weights")
                        obligations.update(annotator.get("obligations", ()))
                        continue
                    model = next((m for m in models["models"] if m["id"] == teacher), None)
                    record_of = model.get("provenance") if model else None
                    inherit({**record_of, "model": teacher} if record_of else None, f"teacher {teacher}")
        if stage == "continue" or record.get("source") is not None:
            inherit(record.get("source"), "parent")
    elif stage in DERIVED:
        inherit(record.get("source"), "source")
    elif stage == "corpus":
        if record.get("purpose") != "deployment":
            reasons.append("research-only corpus")
    base = record.get("base_model")
    if base is not None:
        entry = next((m for m in models.get("base_models", ()) if m["id"] == base), None)
        if entry is None:
            reasons.append(f"unregistered base model {base}")
        elif entry.get("deployable") is not True:
            reasons.append(f"base model {base} is not deployable")
        else:
            obligations.update(entry.get("obligations", ()))
    if record.get("model"):  # registered record: inherit the model's historical exposure
        model = next((m for m in models["models"] if m["id"] == record["model"]), {})
        exposure["training"] |= set(model.get("historical_exposure", ()))
    return {"deployable": not reasons, "reasons": sorted(set(reasons)), "obligations": sorted(obligations),
            "exposure": {part: sorted(values) for part, values in exposure.items()}}


def require_deployable(record: dict | None) -> dict:
    result = assess(record)
    if not result["deployable"]:
        raise SystemExit("artifact is not eligible for production: " + "; ".join(result["reasons"]))
    return result


def lineage_exposure(model_id: str, models: dict | None = None) -> set[str]:
    """Dataset parts a registered model and its ancestors learned from, were selected on, or
    were historically exposed to (QR-14); a part `ID` without `/part` means the whole dataset."""
    models = models or _models()
    index = {model["id"]: model for model in models["models"]}
    parts: set[str] = set()
    seen: set[str] = set()
    current = index.get(model_id)
    while current is not None and current["id"] not in seen:
        seen.add(current["id"])
        parts.update(current["exposure"]["training"])
        parts.update(current["exposure"]["development"])
        parts.update(current.get("historical_exposure", ()))
        if current.get("provenance"):
            result = assess({**current["provenance"], "model": current["id"]}, models=models)
            parts.update(result["exposure"]["training"])
            parts.update(result["exposure"]["development"])
        current = index.get(current.get("parent"))
    return {part for part in parts if not part.startswith("(")}


def exposed(part: str, dataset_id: str, exposure: set[str]) -> bool:
    return dataset_id in exposure or f"{dataset_id}/{part}" in exposure


def check_production(models: dict | None = None, datasets: dict | None = None) -> list[str]:
    """Problems that stop production use: every production model needs a registered record whose
    recomputed eligibility passes, bound to its repository digest, with obligations met."""
    from privacyguard.detection_ner import model_digest  # noqa: PLC0415

    models = models or _models()
    problems = []
    for model in models["models"]:
        if model["status"] != "production":
            continue
        record = model.get("provenance")
        result = assess({**record, "model": model["id"]} if record else None, datasets=datasets, models=models)
        problems += [f"{model['id']}: {reason}" for reason in result["reasons"]]
        repository = [artifact for artifact in model["artifacts"] if artifact["location"] == "repository"]
        for artifact in repository:
            directory = ROOT / artifact["path"]
            if not record or record.get("artifact", {}).get("sha256") not in {artifact["digest"],
                                                                             _weights_or_none(directory)}:
                problems.append(f"{model['id']}: provenance is not bound to the shipped artifact")
            if model_digest(directory) != artifact["digest"]:
                problems.append(f"{model['id']}: shipped artifact differs from its registered digest")
            try:
                embedded = load(directory)
            except ProvenanceError as exc:
                problems.append(f"{model['id']}: {exc}")
                embedded = None
            if embedded is not None and embedded != {k: v for k, v in record.items() if k != "model"}:
                problems.append(f"{model['id']}: embedded provenance differs from the register")
        notices = set(model.get("notices", ()))
        for obligation in result["obligations"]:
            if obligation.startswith("licence:") and model.get("artifact_licence") != obligation[len("licence:"):]:
                problems.append(f"{model['id']}: derived weights must be licensed {obligation[len('licence:'):]}")
            if obligation.startswith("attribution:") and obligation not in notices:
                problems.append(f"{model['id']}: missing notice {obligation}")
    return problems


def _weights_or_none(directory: Path) -> str | None:
    try:
        return weights_digest(directory)
    except ProvenanceError:
        return None


def main() -> int:
    sys.path.insert(0, str(ROOT / "src"))
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("command", choices=("show", "check"))
    parser.add_argument("directory", nargs="?", type=Path)
    args = parser.parse_args()
    if args.command == "check":
        problems = check_production()
        print("\n".join(problems) or "production provenance: PASS")
        return 1 if problems else 0
    if args.directory is None:
        parser.error("show needs an artifact directory")
    try:
        record = of_directory(args.directory)
    except ProvenanceError as exc:
        print(json.dumps({"deployable": False, "reasons": [str(exc)]}, indent=2))
        return 1
    result = assess(record)
    print(json.dumps({"record": record, "assessment": result}, indent=2))
    return 0 if result["deployable"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
