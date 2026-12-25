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
import functools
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
PROTECTED_ROLES = frozenset({"held_out", "reported_before", "reference"})
# The one owner of the leakage-matching policy (QR-04). `real_data.py` reads its thresholds from
# here, and `protected_partitions_fingerprint` binds the whole policy plus a digest of the matching
# and parsing code, so changing a threshold, a rule or a parser invalidates every corpus audit and
# production `leakage_verification` that was made under the previous policy.
LEAKAGE_POLICY = {
    "scan_version": "contamination-scan.v3",
    "boilerplate_shingle_df": 50,
    "min_line_match_words": 4,
    "document_min_words": 100,
    "document_line_overlap_share": 0.20,
    "document_shingle_overlap_share": 0.20,
    "document_rare_line_min_words": 40,
    "document_rare_line_max_df": 2,
    "near_duplicate_jaccard": 0.75,
    "near_duplicate_containment": 0.85,
    "short_char_ngram_jaccard": 0.78,
    # v3: on a long evaluated document a rare shared line or 8-word shingle (in at most this many
    # learning texts: a related document, not a recurring formula) that covers an annotated mention
    # of an evaluated category excludes the document whatever its overlap share.
    "entity_context_overlap": True,
    "entity_context_max_df": 2,
    # v3: learning text admitted into a corpus loses any substantive shared line or 8-word shingle
    # with protected text; the long-document share relaxation applies to evaluated documents only.
    "learning_side": "strict_substantive",
}
# Definitions whose source is bound into the protected fingerprint (`leakage_code_digest`): every
# parser (`parse_*`, `_parse_*`) plus the normalization, partitioning, matching and scan code.
PARSER_PREFIXES = ("parse_", "_parse_")
LEAKAGE_CODE = {
    "real_data.py": ("_words", "normalized", "_align", "_gzip_lines", "ruslawod_samples", "partition",
                     "registered_samples", "require_complete_source", "_source_issues", "iter_samples",
                     "learning_parts", "document_leakage", "target_spans", "mention_words", "mention_surfaces",
                     "entity_context_keys",
                     "excludes",                     "stable_shingles", "char_ngrams", "NearDuplicateIndex", "ContaminationScan"),
    "annotation.py": ("release_rows",),
}


class ProvenanceError(Exception):
    """A record that is missing, malformed or does not match its artifact. Message has no content."""


def _registry() -> dict:
    return json.loads((ROOT / "evaluation" / "datasets.json").read_text(encoding="utf-8"))


def _datasets() -> dict:
    return {item["id"]: item for item in _registry()["datasets"]}


def _models() -> dict:
    return json.loads((ROOT / "evaluation" / "models.json").read_text(encoding="utf-8"))


def _item_parts(item: dict) -> set[str]:
    split = item.get("split")
    return set(split) if isinstance(split, dict) else {item.get("role", "")}


def protected_partitions_fingerprint(datasets: dict | None = None, registry: dict | None = None) -> str:
    """Deterministic SHA-256 over all protected evaluation/reference datasets and reserved cohorts.
    Any added, removed, or changed protected dataset invalidates stale corpus leakage evidence."""
    reg = registry if registry is not None else _registry()
    ds_map = datasets if datasets is not None else {item["id"]: item for item in reg["datasets"]}
    candidates = reg.get("acquisition_candidates", ())
    entries = []
    for ds_id in sorted(ds_map):
        item = ds_map[ds_id]
        roles = _item_parts(item)
        if roles & PROTECTED_ROLES:
            entries.append({
                "id": ds_id,
                "sha256": item.get("sha256"),
                "role": item.get("role"),
                "split": item.get("split"),
                "source_family": item.get("source_family"),
            })
    reserved = []
    for cand in sorted(candidates, key=lambda c: c.get("id", "")):
        if cand.get("reserve_shards"):
            reserved.append({
                "id": cand["id"],
                "reserve_shards": {k: v.get("sha256") for k, v in sorted(cand["reserve_shards"].items())},
            })
    payload = json.dumps({
        "protected": entries,
        "reserved": reserved,
        "leakage_params": LEAKAGE_POLICY,
        "leakage_code_sha256": leakage_code_digest(),
    }, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


@functools.lru_cache(maxsize=1)
def leakage_code_digest() -> str:
    """SHA-256 of the source of every function that parses protected and learning texts or decides
    leakage (`real_data.py` parsers, normalization, partitioning, indexes and scans, and the
    document-release reader). Read with `ast`, without importing the modules; edits elsewhere in
    those files leave it unchanged, and a listed definition that disappears fails closed."""
    import ast  # noqa: PLC0415

    digest = hashlib.sha256()
    for filename, names in LEAKAGE_CODE.items():
        source = (ROOT / "evaluation" / filename).read_text(encoding="utf-8")
        found = {node.name: ast.get_source_segment(source, node) for node in ast.parse(source).body
                 if isinstance(node, (ast.FunctionDef, ast.ClassDef))}
        wanted = sorted({name for name in found if name.startswith(PARSER_PREFIXES)} | set(names))
        for name in wanted:
            if name not in found:
                raise ProvenanceError(f"leakage code definition {filename}:{name} is missing")
            digest.update(f"{filename}:{name}\n".encode())
            digest.update(found[name].encode("utf-8"))
    return digest.hexdigest()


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
        digest.update(f"{relative}\0{file_sha256(path)}\n".encode())
    return digest.hexdigest()


def file_sha256(path: Path) -> str:
    with Path(path).open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


# Records ---------------------------------------------------------------------------

def corpus_record(receipt: dict, files: dict[str, str], *, purpose: str,
                  leakage_audit: dict | None = None) -> dict:
    """Record of a prepared corpus: dataset versions, rights flags and per-part counts from the
    preparation receipt, the SHA-256 of every corpus file, and bound leakage-audit evidence."""
    datasets = []
    for name, counts in sorted(receipt["datasets"].items()):
        used = {part: counts.get(f"{part}_samples", 0) for part in ("training", "development", "auxiliary")}
        if not any(used.values()):
            continue
        datasets.append({"id": name, "sha256": counts["sha256"], "deployable_training": counts["deployable_training"],
                         "parts": used})
    record = {"schema": SCHEMA, "stage": "corpus", "purpose": purpose, "files": dict(sorted(files.items())),
              "datasets": datasets}
    if leakage_audit is not None:
        record["leakage_audit"] = leakage_audit
    return record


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
    try:
        record = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None, ["unreadable corpus provenance record"]
    if not isinstance(record, dict) or record.get("schema") != SCHEMA or record.get("stage") != "corpus":
        return None, ["invalid corpus provenance schema or stage"]
    files = record.get("files")
    if not isinstance(files, dict) or not files:
        return record, ["corpus provenance has no recorded file hashes"]
    changed = [name for name, digest in files.items()
               if not (Path(data) / name).is_file() or file_sha256(Path(data) / name) != digest]
    return record, [f"corpus file {name} changed after preparation" for name in changed]


def _find_registered_model(record: dict, models: dict) -> dict | None:
    """Match a provenance record to its registered entry by model ID or artifact digest."""
    model_id = record.get("model")
    if model_id:
        found = next((m for m in models.get("models", ()) if m["id"] == model_id), None)
        if found is not None:
            return found
    art_sha = record.get("artifact", {}).get("sha256") if isinstance(record.get("artifact"), dict) else None
    if art_sha:
        for model in models.get("models", ()):
            digests = {a.get(k) for a in model.get("artifacts", ()) for k in ("digest", "sha256")}
            prov_sha = (model.get("provenance") or {}).get("artifact", {}).get("sha256")
            if prov_sha:
                digests.add(prov_sha)
            if art_sha in digests:
                return model
    return None


def _validate_corpus_entries(corpus: dict, datasets: dict, *, include_partial: bool,
                             reasons: list[str], exposure: dict[str, set[str]],
                             obligations: set[str], require_fresh_leakage: bool,
                             models: dict, inherit_fn) -> tuple[bool, str]:
    """Validate every dataset entry and leakage audit inside a corpus record.
    Returns (confirmed_contaminated, leakage_verification_status)."""
    contaminated = False
    for entry in corpus.get("datasets", ()):
        ds_id = entry.get("id", "<missing>")
        parts = entry.get("parts", {})
        if not isinstance(parts, dict):
            reasons.append(f"malformed dataset parts for {ds_id}")
            contaminated = True
            continue
        # Prohibited protected partitions must NEVER appear inside a learning corpus.
        for bad_part in ("held_out", "reported_before", "test", "reference", "blind_test"):
            if parts.get(bad_part, 0) > 0:
                reasons.append(f"prohibited protected partition {ds_id}/{bad_part} in corpus")
                contaminated = True
        has_train = parts.get("training", 0) > 0
        has_aux = parts.get("auxiliary", 0) > 0
        has_dev = parts.get("development", 0) > 0
        learned = has_train or (include_partial and has_aux)
        if has_dev:
            exposure["development"].add(f"{ds_id}/development")
        if learned:
            exposure["training"].add(f"{ds_id}/training")
        # Always verify registration, version hash, and authorized partition roles for ANY present part
        # (including development-only and auxiliary datasets, closing fail-open gaps).
        if not (has_dev or has_train or has_aux):
            continue
        item = datasets.get(ds_id)
        if item is None:
            reasons.append(f"unregistered dataset {ds_id}")
            continue
        if item["sha256"] != entry.get("sha256"):
            reasons.append(f"dataset {ds_id} version differs from the register")
        allowed_parts = _item_parts(item)
        if (has_train or has_aux) and "training" not in allowed_parts:
            reasons.append(f"prohibited non-training dataset {ds_id} used in training")
            contaminated = True
        if has_dev and "development" not in allowed_parts:
            reasons.append(f"prohibited non-development dataset {ds_id} used in development")
            contaminated = True
        if learned:
            if item.get("deployable_training") is not True:
                reasons.append(f"dataset {ds_id} is not deployable training data")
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
                inherit_fn({**record_of, "model": teacher} if record_of else None, f"teacher {teacher}")
    # Freshness check on bound leakage_audit evidence
    audit = corpus.get("leakage_audit")
    current_fp = protected_partitions_fingerprint(datasets=datasets)
    if isinstance(audit, dict) and audit.get("protected_fingerprint"):
        if audit["protected_fingerprint"] != current_fp:
            reasons.append("stale leakage verification: protected datasets changed after corpus preparation")
            return contaminated, "stale"
        return contaminated, "fresh"
    if require_fresh_leakage:
        reasons.append("missing leakage verification evidence on corpus")
    return contaminated, "missing"


# Eligibility -----------------------------------------------------------------------

def verified_scan(link: dict, datasets: dict) -> bool:
    """A matching fingerprint alone does not prove that a register-wide scan ran."""
    try:
        path = (ROOT / link["receipt"]).resolve()
        if not path.is_relative_to((ROOT / "docs/quality").resolve()):
            return False
        raw = path.read_bytes()
        if hashlib.sha256(raw).hexdigest() != link["receipt_sha256"]:
            return False
        audit = json.loads(raw)
        scan = audit["scan"]
        expected = {f"{key}/{part}": item["sha256"] for key, item in datasets.items()
                    for part in _item_parts(item) & PROTECTED_ROLES}
        inventory = audit["inventory"]
        return (
            audit["format"] == "privacyguard_leakage_scan_audit_v1"
            and audit["policy"] == LEAKAGE_POLICY
            and audit["scan_version"] == scan["version"] == link["scan_version"] == LEAKAGE_POLICY["scan_version"]
            and audit["leakage_code_sha256"] == leakage_code_digest()
            and audit["protected_fingerprint"] == link["protected_fingerprint"]
            == protected_partitions_fingerprint(datasets=datasets)
            and audit["datasets_register_sha256"] == link["datasets_register_sha256"]
            == file_sha256(ROOT / "evaluation/datasets.json")
            and scan["status"] == "complete" and scan["incomplete_sources"] == []
            and scan["learning_texts"] > 0 and scan["evaluated_samples"] > 0
            and bool(scan["sources"]) and all(s["complete"] is True and not s["issues"] for s in scan["sources"])
            and {k: v["sha256"] for k, v in audit["parts"].items()} == expected
            and len(inventory) == len(datasets)
            and {r["id"] for r in inventory} == datasets.keys()
            and all(r["sha256"] == datasets[r["id"]]["sha256"]
                    and r["parsed_samples"] == datasets[r["id"]]["parsed_samples"]
                    and (not r["issues"] or datasets[r["id"]].get("quarantined_corrupt_source") is True)
                    for r in inventory)
        )
    except (KeyError, TypeError, ValueError, OSError, AttributeError, RuntimeError):
        return False


def assess(record: dict | None, *, datasets: dict | None = None, models: dict | None = None,
           require_fresh_leakage: bool = False, _depth: int = 0) -> dict:
    """Recompute deployability, ancestry status, and full exposure from the current registers.

    Returns `deployable`, every `reason` against it, the union of dataset `obligations`,
    `exposure` (training, development, and test parts inherited through sources and teachers),
    `ancestry_status` (verified_independent_from_scratch | unverifiable_external_pretraining |
    confirmed_contaminated | unverifiable_ancestry), `pretraining_caveats`, and
    `leakage_verification_status`."""
    datasets = datasets if datasets is not None else _datasets()
    models = models if models is not None else _models()
    reasons: list[str] = []
    obligations: set[str] = set()
    pretraining_caveats: set[str] = set()
    exposure = {"training": set(), "development": set(), "test": set()}
    confirmed_contaminated = False
    unverifiable_ancestry = False
    leakage_status = "missing"
    if _depth > 32:
        return {"deployable": False, "reasons": ["lineage too deep"], "obligations": [],
                "exposure": {"training": [], "development": [], "test": []},
                "ancestry_status": "unverifiable_ancestry", "pretraining_caveats": [],
                "leakage_verification_status": "missing"}
    if not isinstance(record, dict):
        return {"deployable": False, "reasons": ["provenance missing"], "obligations": [],
                "exposure": {"training": [], "development": [], "test": []},
                "ancestry_status": "unverifiable_ancestry", "pretraining_caveats": [],
                "leakage_verification_status": "missing"}
    if record.get("schema") != SCHEMA or record.get("stage") not in STAGES:
        reasons.append("unknown provenance schema or stage")
        unverifiable_ancestry = True
    for item in record.get("unverified", ()):
        reasons.append(f"unverified: {item}")
        if "changed" in item or "contaminat" in item or "prohibited" in item:
            confirmed_contaminated = True
        else:
            unverifiable_ancestry = True
    stage = record.get("stage")

    def inherit(child: dict | None, label: str) -> None:
        nonlocal confirmed_contaminated, unverifiable_ancestry, leakage_status
        result = assess(child, datasets=datasets, models=models,
                        require_fresh_leakage=require_fresh_leakage, _depth=_depth + 1)
        reasons.extend(f"{label}: {reason}" for reason in result["reasons"])
        obligations.update(result["obligations"])
        pretraining_caveats.update(result["pretraining_caveats"])
        for part in exposure:
            exposure[part] |= set(result["exposure"][part])
        if result["ancestry_status"] == "confirmed_contaminated":
            confirmed_contaminated = True
        elif result["ancestry_status"] == "unverifiable_ancestry":
            unverifiable_ancestry = True
        if leakage_status == "missing" and result["leakage_verification_status"] != "missing":
            leakage_status = result["leakage_verification_status"]
        elif result["leakage_verification_status"] == "stale":
            leakage_status = "stale"

    if stage in TRAINED or record.get("legacy"):
        corpus = record.get("corpus")
        if not isinstance(corpus, dict):
            reasons.append("corpus provenance missing")
            unverifiable_ancestry = True
        else:
            if corpus.get("purpose") != "deployment":
                reasons.append("research-only corpus")
            contam, lstatus = _validate_corpus_entries(
                corpus, datasets, include_partial=bool(record.get("include_partial")),
                reasons=reasons, exposure=exposure, obligations=obligations,
                require_fresh_leakage=require_fresh_leakage and not record.get("legacy"),
                models=models, inherit_fn=inherit,
            )
            confirmed_contaminated = confirmed_contaminated or contam
            leakage_status = lstatus
            # Track external pretraining caveats of AI annotation teachers
            for entry in corpus.get("datasets", ()):
                parts = entry.get("parts", {})
                if parts.get("training", 0) > 0 or (record.get("include_partial") and parts.get("auxiliary", 0) > 0):
                    item = datasets.get(entry.get("id"))
                    if item:
                        for teacher in item.get("teacher_models", ()):
                            ann = next((m for m in models.get("annotation_models", ()) if m["id"] == teacher), None)
                            if ann is not None and ann.get("pretraining_disclosure") != "fully_disclosed_and_audited":
                                pretraining_caveats.add(
                                    f"teacher {teacher}: undisclosed external pretraining corpus cannot be verified contamination-free"
                                )
        if stage == "continue" or record.get("source") is not None:
            inherit(record.get("source"), "parent")
    elif stage in DERIVED:
        inherit(record.get("source"), "source")
    elif stage == "corpus":
        if record.get("purpose") != "deployment":
            reasons.append("research-only corpus")
        contam, lstatus = _validate_corpus_entries(
            record, datasets, include_partial=bool(record.get("include_partial")),
            reasons=reasons, exposure=exposure, obligations=obligations,
            require_fresh_leakage=require_fresh_leakage,
            models=models, inherit_fn=inherit,
        )
        confirmed_contaminated = confirmed_contaminated or contam
        leakage_status = lstatus
    base = record.get("base_model")
    if base is not None:
        entry = next((m for m in models.get("base_models", ()) if m["id"] == base), None)
        if entry is None:
            reasons.append(f"unregistered base model {base}")
            unverifiable_ancestry = True
        elif entry.get("deployable") is not True:
            reasons.append(f"base model {base} is not deployable")
        else:
            obligations.update(entry.get("obligations", ()))
            if entry.get("pretraining_disclosure") != "fully_disclosed_and_audited":
                pretraining_caveats.add(
                    f"base model {base}: undisclosed external pretraining corpus cannot be verified contamination-free"
                )
    reg_model = _find_registered_model(record, models)
    if reg_model is not None:
        # Walk transitive parent chain in models.json so exposure and contamination are always inherited.
        index = {m["id"]: m for m in models.get("models", ())}
        seen_ids: set[str] = set()
        cursor: dict | None = reg_model
        while cursor is not None and cursor["id"] not in seen_ids:
            seen_ids.add(cursor["id"])
            exposure["training"] |= set(cursor.get("historical_exposure", ()))
            exposure["training"] |= {p for p in cursor.get("exposure", {}).get("training", ()) if not p.startswith("(")}
            exposure["development"] |= {p for p in cursor.get("exposure", {}).get("development", ()) if not p.startswith("(")}
            exposure["test"] |= {p for p in cursor.get("exposure", {}).get("test", ()) if not p.startswith("(")}
            if cursor.get("ancestry_status") == "confirmed_contaminated":
                confirmed_contaminated = True
                reasons.append(f"registered model {cursor['id']} has confirmed training contamination")
            cursor = index.get(cursor.get("parent"))
        lv = reg_model.get("leakage_verification")
        if isinstance(lv, dict):
            valid_scan = verified_scan(lv, datasets)
            if valid_scan:
                # A fresh register-wide leakage verification receipt supersedes an older corpus fingerprint.
                if leakage_status in {"missing", "stale"}:
                    leakage_status = "verified_by_receipt"
                reasons = [r for r in reasons if "stale leakage verification" not in r]
            elif lv.get("protected_fingerprint") and leakage_status == "missing":
                leakage_status = "stale"
            if reg_model.get("status") == "production" and _depth == 0 and not valid_scan:
                reasons.append("invalid register-wide scan receipt")
    if confirmed_contaminated:
        ancestry_status = "confirmed_contaminated"
    elif unverifiable_ancestry:
        ancestry_status = "unverifiable_ancestry"
    elif pretraining_caveats:
        ancestry_status = "unverifiable_external_pretraining"
    else:
        ancestry_status = "verified_independent_from_scratch"
    return {
        "deployable": not reasons,
        "reasons": sorted(set(reasons)),
        "obligations": sorted(obligations),
        "exposure": {part: sorted(values) for part, values in exposure.items()},
        "ancestry_status": ancestry_status,
        "pretraining_caveats": sorted(pretraining_caveats),
        "leakage_verification_status": leakage_status,
    }


def require_deployable(record: dict | None) -> dict:
    result = assess(record)
    if not result["deployable"]:
        raise SystemExit("artifact is not eligible for production: " + "; ".join(result["reasons"]))
    return result


def require_corpus_integrity(data: Path, *, allow_research: bool = True, require_fresh: bool = True,
                             require_files: tuple[str, ...] = (), include_partial: bool = False,
                             datasets: dict | None = None, models: dict | None = None) -> tuple[dict, str]:
    """Fail-closed gate for every training, tuning, screening, export, and parity entry point.
    Verifies corpus provenance, file hashes, authorized partitions, and leakage-audit freshness."""
    data = Path(data)
    record, problems = corpus_of(data)
    if record is None or problems:
        raise ProvenanceError("; ".join(problems))
    for name in require_files:
        fpath = data / name
        if not fpath.is_file():
            raise ProvenanceError(f"required corpus file {name} missing")
        if name not in record.get("files", {}) or file_sha256(fpath) != record["files"][name]:
            raise ProvenanceError(f"required corpus file {name} changed or unrecorded after preparation")
    eval_record = {**record, "include_partial": True} if include_partial else record
    result = assess(eval_record, datasets=datasets, models=models, require_fresh_leakage=require_fresh)
    blocking = [r for r in result["reasons"] if not (allow_research and r == "research-only corpus")]
    if blocking:
        raise ProvenanceError("corpus failed leakage/provenance gate: " + "; ".join(blocking))
    return record, file_sha256(data / FILE)


def require_parent_integrity(directory: Path, *, allow_research: bool = True,
                             datasets: dict | None = None, models: dict | None = None) -> dict:
    """Fail-closed gate for continued training, export, quantization, and evaluation of a checkpoint."""
    record = of_directory(directory)
    if record is None:
        raise ProvenanceError("parent checkpoint provenance missing")
    result = assess(record, datasets=datasets, models=models)
    if result["ancestry_status"] == "confirmed_contaminated":
        raise ProvenanceError("parent checkpoint has confirmed contamination: " + "; ".join(result["reasons"]))
    if not allow_research and not result["deployable"]:
        raise ProvenanceError("parent checkpoint is not eligible for production: " + "; ".join(result["reasons"]))
    return record


def lineage_exposure(model_id: str, models: dict | None = None, *, include_test: bool = False) -> set[str]:
    """Dataset parts a registered model and its ancestors learned from, were selected on, or
    were historically exposed to (QR-14); a part `ID` without `/part` means the whole dataset.
    When `include_test=True`, also includes test parts previously evaluated on this lineage."""
    models = models or _models()
    index = {model["id"]: model for model in models["models"]}
    parts: set[str] = set()
    seen: set[str] = set()
    current = index.get(model_id)
    while current is not None and current["id"] not in seen:
        seen.add(current["id"])
        parts.update(current["exposure"]["training"])
        parts.update(current["exposure"]["development"])
        if include_test:
            parts.update(current["exposure"].get("test", ()))
        parts.update(current.get("historical_exposure", ()))
        if current.get("provenance"):
            result = assess({**current["provenance"], "model": current["id"]}, models=models)
            parts.update(result["exposure"]["training"])
            parts.update(result["exposure"]["development"])
            if include_test:
                parts.update(result["exposure"]["test"])
        current = index.get(current.get("parent"))
    return {part for part in parts if not part.startswith("(")}


def lineage_test_exposure(model_id: str, models: dict | None = None) -> set[str]:
    """Test parts previously scored by this registered model or any of its ancestors."""
    models = models or _models()
    index = {model["id"]: model for model in models["models"]}
    parts: set[str] = set()
    seen: set[str] = set()
    current = index.get(model_id)
    while current is not None and current["id"] not in seen:
        seen.add(current["id"])
        parts.update(current["exposure"].get("test", ()))
        if current.get("provenance"):
            result = assess({**current["provenance"], "model": current["id"]}, models=models)
            parts.update(result["exposure"]["test"])
        current = index.get(current.get("parent"))
    return {part for part in parts if not part.startswith("(")}


def exposed(part: str, dataset_id: str, exposure: set[str]) -> bool:
    if dataset_id in exposure or f"{dataset_id}/{part}" in exposure:
        return True
    # A reclassified split test share (held_out <-> reported_before) remains exposed to any lineage
    # that saw it under its previous role name.
    if part == "reported_before" and f"{dataset_id}/held_out" in exposure:
        return True
    if part == "held_out" and f"{dataset_id}/reported_before" in exposure:
        return True
    return False


def canonical_digest(payload: dict, *, exclude_keys: tuple[str, ...] = ()) -> str:
    clean = {k: v for k, v in payload.items() if k not in exclude_keys}
    raw = json.dumps(clean, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


_SHARE_ALIKE_COMPATIBLE = frozenset({"CC BY 4.0", "CC BY 3.0 US", "CC BY 3.0"})


def _licence_satisfied(artifact_licence: str | None, required: str) -> bool:
    if artifact_licence == required:
        return True
    # CC BY-SA 4.0 is one-way compatible with permissive CC BY licences.
    return artifact_licence == "CC BY-SA 4.0" and required in _SHARE_ALIKE_COMPATIBLE


def check_production(models: dict | None = None, datasets: dict | None = None) -> list[str]:
    """Problems that stop production use: every production model needs a registered record whose
    recomputed eligibility passes, bound to its repository digest, with obligations met."""
    from privacyguard import detection_ner as ner  # noqa: PLC0415

    models = _models() if models is None else models
    expected = {directory.relative_to(ROOT).as_posix(): digest for directory, digest in (
        (ner.MODEL_DIR, ner.MODEL_SHA256), (ner.ORG_MODEL_DIR, ner.ORG_MODEL_SHA256),
        (ner.PERSON_MODEL_DIR, ner.PERSON_MODEL_SHA256), (ner.KK_PERSON_MODEL_DIR, ner.KK_PERSON_MODEL_SHA256))}
    registered_paths = set()
    problems = []
    for model in models["models"]:
        if model["status"] != "production":
            continue
        record = model.get("provenance")
        result = assess({**record, "model": model["id"]} if record else None, datasets=datasets, models=models)
        problems += [f"{model['id']}: {reason}" for reason in result["reasons"]]
        if result["leakage_verification_status"] == "stale":
            problems.append(f"{model['id']}: stale leakage verification against current protected datasets")
        elif result["leakage_verification_status"] == "missing":
            problems.append(f"{model['id']}: missing leakage verification against current protected datasets")
        repository = [artifact for artifact in model["artifacts"] if artifact["location"] == "repository"]
        if not repository:
            problems.append(f"{model['id']}: missing repository artifact")
        for artifact in repository:
            path = artifact["path"]
            if path in registered_paths or path not in expected or artifact["digest"] != expected[path]:
                problems.append(f"{model['id']}: duplicate or unpinned repository artifact")
                continue
            registered_paths.add(path)
            directory = ROOT / artifact["path"]
            try:
                if ner.model_digest(directory) != artifact["digest"]:
                    problems.append(f"{model['id']}: shipped artifact differs from its registered digest")
                embedded = load(directory)
            except (ProvenanceError, OSError, ner.NerModelError):
                problems.append(f"{model['id']}: missing or invalid shipped artifact")
                continue
            bound = embedded["artifact"]["sha256"] if embedded else artifact["digest"]
            if not record or record.get("artifact", {}).get("sha256") != bound:
                problems.append(f"{model['id']}: provenance is not bound to the shipped artifact")
            if embedded is not None and record is not None and embedded != {k: v for k, v in record.items() if k != "model"}:
                problems.append(f"{model['id']}: embedded provenance differs from the register")
        notices = set(model.get("notices", ()))
        for obligation in result["obligations"]:
            if obligation.startswith("licence:") and not _licence_satisfied(
                    model.get("artifact_licence"), obligation[len("licence:"):]):
                problems.append(f"{model['id']}: derived weights must be licensed {obligation[len('licence:'):]}")
            if obligation.startswith("attribution:") and obligation not in notices:
                problems.append(f"{model['id']}: missing notice {obligation}")
    problems.extend(f"{path}: missing production registration" for path in sorted(expected.keys() - registered_paths))
    return problems


def inventory(storage_root: Path | None, models: dict | None = None, datasets: dict | None = None) -> dict:
    """Lineage inventory of every registered model and every checkpoint directory in persistent
    storage (QR-04, QR-14): embedded record verified against the files, eligibility, ancestry and
    exposure recomputed from the current registers, and Optuna journals found in storage.
    Identifiers, hashes and counts only."""
    models = models or _models()
    datasets = datasets if datasets is not None else _datasets()

    def protected_learned(result: dict) -> list[str]:
        """Learned parts that are protected: a protected part, or any part of a test-only entry."""
        found = []
        for name in set(result["exposure"]["training"]) | set(result["exposure"]["development"]):
            dataset_id, _, part = name.partition("/")
            item = datasets.get(dataset_id)
            if item and (part in PROTECTED_ROLES or not _item_parts(item) & {"training", "development"}):
                found.append(name)
        return sorted(found)

    rows = []
    for model in models["models"]:
        record = model.get("provenance")
        result = assess({**record, "model": model["id"]} if record else None, datasets=datasets, models=models)
        rows.append({
            "id": model["id"], "status": model["status"], "parent": model.get("parent"),
            "registered_ancestry_status": model.get("ancestry_status"),
            "recomputed_ancestry_status": result["ancestry_status"],
            "deployable": result["deployable"], "reasons": len(result["reasons"]),
            "learned_protected_parts": protected_learned(result),
            "test_exposure": len(result["exposure"]["test"]),
            "pretraining_caveats": len(result["pretraining_caveats"]),
            "leakage_verification_status": result["leakage_verification_status"],
            "storage_artifacts": [artifact.get("path") for artifact in model.get("artifacts", ())
                                  if artifact.get("location") == "persistent storage"]})
    checkpoints, studies = [], []
    if storage_root is not None and (Path(storage_root) / "models" / "checkpoints").is_dir():
        known = {Path(path).name: row["id"] for row in rows for path in row["storage_artifacts"] if path}
        for directory in sorted((Path(storage_root) / "models" / "checkpoints").iterdir()):
            if not directory.is_dir():
                continue
            files = [path for path in directory.rglob("*") if path.is_file()]
            entry = {"directory": directory.name, "files": len(files),
                     "bytes": sum(path.stat().st_size for path in files),
                     "registered_model": known.get(directory.name)}
            try:
                record = load(directory)
                entry["embedded_record"] = "verified" if record is not None else "absent"
            except ProvenanceError as exc:
                record, entry["embedded_record"] = None, f"invalid: {exc}"
            if record is not None:
                result = assess(record, datasets=datasets, models=models)
                entry.update({"stage": record.get("stage"), "ancestry_status": result["ancestry_status"],
                              "deployable": result["deployable"],
                              "learned_protected_parts": protected_learned(result),
                              "leakage_verification_status": result["leakage_verification_status"]})
            checkpoints.append(entry)
        for journal in sorted(Path(storage_root).rglob("optuna*.jsonl")):
            lines = journal.read_text(encoding="utf-8", errors="replace").splitlines()
            studies.append({"path": journal.relative_to(storage_root).as_posix(), "records": len(lines),
                            "sha256": file_sha256(journal)})
    return {"format": "privacyguard_lineage_inventory_v1",
            "models_register_sha256": file_sha256(ROOT / "evaluation" / "models.json"),
            "datasets_register_sha256": file_sha256(ROOT / "evaluation" / "datasets.json"),
            "protected_fingerprint": protected_partitions_fingerprint(datasets=datasets),
            "models": rows, "checkpoints": checkpoints, "optuna_journals": studies}


def validate_qualification_receipt(
    receipt: dict,
    *,
    expected_version: str | None = None,
    expected_policy: str | None = None,
    models: dict | None = None,
) -> list[str]:
    """Automated consistency check for recognition qualification receipts (QR-11, QR-14).
    Detects modified source trees, non-deployable/stale lineage, mismatched model digests or
    package/policy versions, and zero-sample cohorts that cannot support recognition claims."""
    models = _models() if models is None else models
    problems: list[str] = []
    if expected_version is not None and receipt.get("privacyguard") != expected_version:
        problems.append(f"package version mismatch: {receipt.get('privacyguard')!r} != {expected_version!r}")
    if expected_policy is not None and receipt.get("policy") != expected_policy:
        problems.append(f"policy version mismatch: {receipt.get('policy')!r} != {expected_policy!r}")
    git_info = receipt.get("git") or {}
    if git_info.get("src_modified") is not False:
        problems.append("source tree was modified during evaluation (git.src_modified != false)")
    lineage = receipt.get("lineage") or {}
    if not lineage.get("known"):
        problems.append("model lineage is unknown")
    if lineage.get("deployable") is not True:
        problems.append("evaluated model lineage is not deployable")
    if lineage.get("leakage_verification_status") not in {"fresh", "verified_by_receipt"}:
        problems.append(f"leakage verification is not fresh: {lineage.get('leakage_verification_status')!r}")
    git_commit = git_info.get("commit") or ""
    if len(git_commit) != 40 or any(c not in "0123456789abcdef" for c in git_commit):
        problems.append("missing or invalid source revision")
    ner = receipt.get("ner") or {}
    active = {m["id"]: m for m in models["models"] if m["status"] == "production"}
    expected = {art["digest"]: m.get("threshold") for m in active.values()
                for art in m["artifacts"] if art["location"] == "repository"}
    digests = (ner.get("sha256") or "").split("+")
    if (ner.get("model") != "packaged" or sorted(digests) != sorted(expected)
            or sorted(lineage.get("models", ())) != sorted(active)
            or set(ner.get("models", {})) != set(expected)):
        problems.append("packaged model digests not matched by lineage.models")
    thresholds = ner.get("thresholds", {})
    if set(thresholds) != set(expected) or any(
            value is not None and thresholds.get(key) != value for key, value in expected.items()):
        problems.append("missing or inconsistent packaged thresholds")
    for name in ("datasets.json", "models.json"):
        if receipt.get("register_sha256", {}).get(name) != file_sha256(ROOT / "evaluation" / name):
            problems.append(f"stale or missing register hash for {name}")
    scan = receipt.get("leakage_scan", {})
    if (scan.get("status") != "complete" or scan.get("incomplete_sources") != []
            or scan.get("version") != LEAKAGE_POLICY["scan_version"] or not scan.get("fingerprint")):
        problems.append("missing or incomplete leakage scan")
    if receipt.get("pipeline") != "document" or receipt.get("mention_level") is not False:
        problems.append("document-level evidence required")
    datasets = _datasets()
    eligible = set()
    measured = False
    for row in receipt.get("results", ()):
        key = row["dataset"]
        if key not in datasets or row.get("sha256") != datasets[key]["sha256"]:
            problems.append(f"{key}: dataset digest mismatch")
            continue
        support = sum(m["gold"] for m in row["metrics"].values())
        if not row["samples"]:
            if (support or row["status"] != "NOT_EVALUATED"
                    or any(m["predicted"] or m["protected_fully"] is not None
                           or any(rate is not None for rule in ("exact", "overlap") for rate in m[rule].values())
                           for m in row["metrics"].values())):
                problems.append(f"{key}: unsupported recognition claim")
            continue
        measured |= support > 0
        exposure = row.get("exposure", {})
        if (support and row["part"] == "held_out" and "held_out" in _item_parts(datasets[key])
                and not datasets[key].get("reported_in") and exposure.get("previously_scored") is False
                and exposure.get("shared_teachers") == [] and exposure.get("shared_source_family") is None
                and row["evidence"].split()[0] in {"E1", "E1-AI"}):
            eligible.add(key)
    if not measured:
        problems.append("no scored gold mentions")
    if (lineage.get("independent_qualification") is True or lineage.get("independent_datasets")) and (
            not eligible or receipt.get("split") != "test" or not lineage.get("independent_qualification")
            or set(lineage.get("independent_datasets", ())) != eligible):
        problems.append("unsupported independent qualification")
    return problems


def main() -> int:
    sys.path.insert(0, str(ROOT / "src"))
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("command", choices=("show", "check", "inventory"))
    parser.add_argument("directory", nargs="?", type=Path)
    parser.add_argument("--output", type=Path, default=None, help="inventory: receipt path")
    args = parser.parse_args()
    if args.command == "inventory":
        from privacyguard.storage import resolve_storage_root  # noqa: PLC0415

        receipt = inventory(resolve_storage_root(None, repo_root=ROOT))
        text = json.dumps(receipt, ensure_ascii=False, indent=2) + "\n"
        if args.output is None:
            print(text)
        else:
            args.output.write_text(text, encoding="utf-8", newline="\n")
        return 0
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
