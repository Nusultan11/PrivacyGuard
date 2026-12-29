"""V24 unified LOCATION-complete multilingual NER learning corpus preparation & audit (QR-01–QR-04, QR-11).

Replaces the LOCATION-less AI training releases used in V18–V23 (`ru-ai-complete-v3`,
`cuad-contracts-ai-v1`, `enron-business-ai-v1`, `cap-us-court-ai-v1`, `kk-v15-train-ai-20261222`,
`kk-v16-biz-train-ai-20261222`) with their calibrated LOCATION-annotated V24 successors
(`ru-ai-complete-v4`, `cuad-contracts-ai-v2`, `enron-business-ai-v2`, `cap-us-court-ai-v2`,
`kk-v15-train-ai-v2`, `kk-v16-biz-train-ai-v2`), while keeping every canonical human E1
training dataset, partial auxiliary dataset, and the expanded Russian development cohort
(`ru-v24-dev-e1ai-20261228`).

Usage:
    python evaluation/v24_corpus.py prepare --work <OUT_DIR_OUTSIDE_REPO> [--cache <CACHE_DIR>] [--receipt <JSON>]
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "evaluation"))

import provenance  # noqa: E402
import real_data  # noqa: E402
import train_ner  # noqa: E402
from v18_corpus import _classify_exclusions, _summarize_jsonl  # noqa: E402

V24_COMPLETE_DATASETS: tuple[str, ...] = (
    # Kazakh (LOCATION-complete human E1 + LOCATION-enriched V24 business/official E1-AI)
    "kaznerd-train",
    "kk-v15-train-ai-v2",
    "kk-v16-biz-train-ai-v2",
    # Russian (human E1 FactRuEval + LOCATION-enriched 10k-doc multi-domain E1-AI v4)
    "factrueval-2016",
    "ru-ai-complete-v4",
    # English (6 human E1 + 1 semi-manual MASC + 3 LOCATION-enriched legal/business/email E1-AI v2)
    "fewnerd-train",
    "uner-en-ewt-train",
    "btc-twitter",
    "wnut17-train",
    "tab-echr-train",
    "mapa-en-train",
    "masc-3.0.0-train",
    "cap-us-court-ai-v2",
    "cuad-contracts-ai-v2",
    "enron-business-ai-v2",
)

V24_PARTIAL_DATASETS: tuple[str, ...] = (
    "kk-legal-person-ai-v3",
    "kk-legalrag-distant-v2",
    "wikiann-kk-train",
    "wikiann-kk-validation",
    "wikiann-kk-test",
    "openlit-pushkin-a001",
    "ruslawod-09-business",
    "ruslawod-10",
    "ruslawod-11",
    "wikiann-ru-train",
    "wikiner-ru-wp3",
    "opennyai-legal-train",
)

V24_ALL_TRAINING_DATASETS: tuple[str, ...] = V24_COMPLETE_DATASETS + V24_PARTIAL_DATASETS


def _audit_location_coverage(work: Path) -> dict:
    """Verify every split's per-dataset ORG, PERSON, LOCATION, and ALL-CAPS ORG counts."""
    out = {}
    for fname in ("training.jsonl", "development.jsonl", "auxiliary.jsonl"):
        fpath = work / fname
        if not fpath.is_file():
            continue
        ds_stats: dict[str, Counter] = defaultdict(Counter)
        total_rows = 0
        with fpath.open("r", encoding="utf-8") as fh:
            for line in fh:
                if not line.strip():
                    continue
                row = json.loads(line)
                total_rows += 1
                c = ds_stats[row["dataset"]]
                c["rows"] += 1
                text = row["text"]
                for s, e, lab in row.get("spans") or ():
                    if lab == "ORGANIZATION":
                        c["org"] += 1
                        frag = text[s:e]
                        if frag.isupper() and any(ch.isalpha() for ch in frag):
                            c["allcaps_org"] += 1
                    elif lab == "PERSON":
                        c["person"] += 1
                    elif lab == "LOCATION":
                        c["location"] += 1
                if row.get("unknown"):
                    c["rows_with_unknown"] += 1
        out[fname] = {
            "total_rows": total_rows,
            "datasets": {k: dict(v) for k, v in sorted(ds_stats.items())},
        }
    return out


def cmd_prepare(args) -> int:
    work = args.work.resolve()
    if work.is_relative_to(ROOT):
        raise SystemExit("work directory must stay outside the repository")

    registry = real_data.load_registry()
    ds_meta = {d["id"]: d for d in registry["datasets"]}
    missing = [ds_id for ds_id in V24_ALL_TRAINING_DATASETS if ds_id not in ds_meta]
    if missing:
        raise SystemExit(f"missing registered datasets in datasets.json: {missing}")

    prep_receipt = train_ner.prepare(
        work,
        cache=args.cache,
        purpose="deployment",
        training_datasets=list(V24_ALL_TRAINING_DATASETS),
        positive_auxiliary_only=True,
        jsonl_only=True,
    )
    prov_record, prov_sha = provenance.require_corpus_integrity(
        work, allow_research=False, require_fresh=True,
        require_files=("training.jsonl", "development.jsonl", "auxiliary.jsonl"),
        include_partial=True,
    )

    audit = _audit_location_coverage(work)
    missing_sources = {
        name: sorted(set(declared) - audit[name]["datasets"].keys())
        for name, declared in (("training.jsonl", V24_COMPLETE_DATASETS),
                               ("auxiliary.jsonl", V24_PARTIAL_DATASETS))
    }
    zero_loc = [
        ds for ds, st in audit["training.jsonl"]["datasets"].items()
        if st.get("location", 0) == 0
    ]
    inventory = {
        "schema": "privacyguard.v24_corpus_inventory.v1",
        "purpose": "deployment",
        "corpus_provenance_sha256": prov_sha,
        "protected_fingerprint": prov_record["leakage_audit"]["protected_fingerprint"],
        "scan_version": prov_record["leakage_audit"]["scan_version"],
        "datasets_register_sha256": prov_record["leakage_audit"]["datasets_register_sha256"],
        "selected_complete_datasets": list(V24_COMPLETE_DATASETS),
        "selected_partial_datasets": list(V24_PARTIAL_DATASETS),
        "missing_selected_sources": missing_sources,
        "complete_training_datasets_missing_location": zero_loc,
        "exclusions": _classify_exclusions(registry, set(V24_ALL_TRAINING_DATASETS)),
        "splits": {
            "training": _summarize_jsonl(work / "training.jsonl", ds_meta),
            "development": _summarize_jsonl(work / "development.jsonl", ds_meta),
            "auxiliary": _summarize_jsonl(work / "auxiliary.jsonl", ds_meta),
        },
        "location_coverage_audit": audit,
        "prepare_receipt_summary": {
            "excluded_document_leakage": prep_receipt.get("excluded_document_leakage", 0),
        },
    }
    (work / "corpus-inventory.json").write_text(
        json.dumps(inventory, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n"
    )
    if args.receipt:
        args.receipt.parent.mkdir(parents=True, exist_ok=True)
        args.receipt.write_text(
            json.dumps(inventory, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n"
        )
    if any(missing_sources.values()):
        raise SystemExit(f"V24 corpus audit failed: absent selected sources: {missing_sources}")
    print(json.dumps({
        "done": "v24_corpus.prepare",
        "corpus_provenance_sha256": prov_sha,
        "training_rows": audit["training.jsonl"]["total_rows"],
        "development_rows": audit["development.jsonl"]["total_rows"],
        "auxiliary_rows": audit["auxiliary.jsonl"]["total_rows"],
        "complete_training_datasets_missing_location": zero_loc,
    }, indent=2), flush=True)
    if zero_loc:
        raise SystemExit(f"V24 corpus audit failed: complete datasets missing LOCATION: {zero_loc}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("prepare")
    p.add_argument("--work", type=Path, required=True)
    p.add_argument("--cache", type=Path, default=None)
    p.add_argument("--receipt", type=Path, default=None)
    args = parser.parse_args()
    return cmd_prepare(args)


if __name__ == "__main__":
    raise SystemExit(main())
