"""V18 unified multilingual NER learning corpus consolidation and audit (QR-01–QR-04, QR-11).

Consolidates all canonical, deployment-eligible Kazakh, Russian, and English training
datasets from `evaluation/datasets.json` into a single leakage-checked, globally
deduplicated, provenance-bound multilingual learning corpus via `train_ner.py prepare`,
and emits an aggregate-only `corpus-inventory.json` with exact statistics by language,
domain, source, annotation method, evidence class, entity category, unique segments,
tokens, entity mentions, masked unknown regions, teacher lineage, licensing obligations,
and full exclusion ledger.

Usage:
    python evaluation/v18_corpus.py prepare --work <OUT_DIR_OUTSIDE_REPO> [--cache <CACHE_DIR>] [--receipt <JSON>]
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

# Canonical deployment-eligible training dataset selection:
# - Exactly one canonical release per `release_family` (the latest calibrated/curated superset).
# - All complete human-verified (E1) and calibrated AI-verified (E1-AI) training datasets across KK/RU/EN.
# - All deployable partial-supervision datasets (preserved in `auxiliary.jsonl` with unannotated tokens
#   masked as -100, never converted into negative labels).
# - Excludes: non-deployable/quarantined (`kz-legal-corpus-*`), superseded release-family members,
#   raw unlabeled text pools (`ud-ru-taiga-train-a`, `opennet-news-ru`, `ru-wikinews-part0`),
#   withdrawn candidates, and all protected evaluation/reference/development partitions.
V18_COMPLETE_DATASETS: tuple[str, ...] = (
    # Kazakh (9 complete datasets: 1 E1 human + 8 E1-AI multi-domain/legal/business)
    "kaznerd-train",
    "kk-legal-ai-v1",
    "kk-legal-person-ai-v2",
    "kk-legal-complete-ai-v3",
    "kk-fresh-train-consensus-v2-20261218",
    "kk-v14-train-ai-20261221",
    "kk-v14-remainder-ai-20261222",
    "kk-v15-train-ai-20261222",
    "kk-v16-biz-train-ai-20261222",
    # Russian (2 complete datasets: 1 E1 human + 1 E1-AI 10k-doc multi-domain superset)
    "factrueval-2016",
    "ru-ai-complete-v3",
    # English (10 complete datasets: 6 E1 human + 1 GATE/manual + 3 E1-AI legal/business/email)
    "fewnerd-train",
    "uner-en-ewt-train",
    "btc-twitter",
    "wnut17-train",
    "tab-echr-train",
    "mapa-en-train",
    "masc-3.0.0-train",
    "cap-us-court-ai-v1",
    "cuad-contracts-ai-v1",
    "enron-business-ai-v1",
)

V18_PARTIAL_DATASETS: tuple[str, ...] = (
    # Kazakh (5 partial datasets: 1 E1-AI PERSON consensus + 4 distant)
    "kk-legal-person-ai-v3",
    "kk-legalrag-distant-v2",
    "wikiann-kk-train",
    "wikiann-kk-validation",
    "wikiann-kk-test",
    # Russian (6 partial datasets: 1 human partial + 5 distant legal/wiki)
    "openlit-pushkin-a001",
    "ruslawod-09-business",
    "ruslawod-10",
    "ruslawod-11",
    "wikiann-ru-train",
    "wikiner-ru-wp3",
    # English (1 partial dataset: Indian legal unambiguous subset)
    "opennyai-legal-train",
)

V18_ALL_TRAINING_DATASETS: tuple[str, ...] = V18_COMPLETE_DATASETS + V18_PARTIAL_DATASETS

# Quality tiers for recipe balancing & supervision ablation
QUALITY_TIER: dict[str, str] = {
    # Tier 1: Human-verified complete E1
    "kaznerd-train": "tier1_human_complete",
    "factrueval-2016": "tier1_human_complete",
    "fewnerd-train": "tier1_human_complete",
    "uner-en-ewt-train": "tier1_human_complete",
    "btc-twitter": "tier1_human_complete",
    "wnut17-train": "tier1_human_complete",
    "tab-echr-train": "tier1_human_complete",
    "mapa-en-train": "tier1_human_complete",
    # Tier 2: Calibrated multi-family E1-AI complete (and GATE+manual MASC)
    "kk-legal-ai-v1": "tier2_ai_calibrated_complete",
    "kk-legal-person-ai-v2": "tier2_ai_calibrated_complete",
    "kk-legal-complete-ai-v3": "tier2_ai_calibrated_complete",
    "kk-fresh-train-consensus-v2-20261218": "tier2_ai_calibrated_complete",
    "kk-v14-train-ai-20261221": "tier2_ai_calibrated_complete",
    "kk-v14-remainder-ai-20261222": "tier2_ai_calibrated_complete",
    "kk-v15-train-ai-20261222": "tier2_ai_calibrated_complete",
    "kk-v16-biz-train-ai-20261222": "tier2_ai_calibrated_complete",
    "ru-ai-complete-v3": "tier2_ai_calibrated_complete",
    "cap-us-court-ai-v1": "tier2_ai_calibrated_complete",
    "cuad-contracts-ai-v1": "tier2_ai_calibrated_complete",
    "enron-business-ai-v1": "tier2_ai_calibrated_complete",
    "masc-3.0.0-train": "tier2_semimanual_complete",
    # Tier 3: Partial / auxiliary supervision (unannotated tokens masked -100)
    "openlit-pushkin-a001": "tier3_partial_human",
    "kk-legal-person-ai-v3": "tier3_partial_ai",
    "opennyai-legal-train": "tier3_partial_semimanual",
    "kk-legalrag-distant-v2": "tier3_partial_distant",
    "wikiann-kk-train": "tier3_partial_distant",
    "wikiann-kk-validation": "tier3_partial_distant",
    "wikiann-kk-test": "tier3_partial_distant",
    "ruslawod-09-business": "tier3_partial_distant",
    "ruslawod-10": "tier3_partial_distant",
    "ruslawod-11": "tier3_partial_distant",
    "wikiann-ru-train": "tier3_partial_distant",
    "wikiner-ru-wp3": "tier3_partial_distant",
}


def _evidence_class(entry: dict) -> str:
    ann = entry.get("annotation") or {}
    if ann.get("human_verified") is True:
        return "E1"
    if ann.get("ai_verified") is True:
        return "E1-AI"
    if ann.get("self_verified") is True:
        return "R2"
    cov = ann.get("coverage", "unknown")
    return f"other_{cov}"


def _classify_exclusions(registry: dict, selected: set[str]) -> list[dict]:
    exclusions = []
    for entry in registry["datasets"]:
        ds_id = entry["id"]
        parts = sorted(real_data.parts(entry))
        ann = entry.get("annotation") or {}
        if ds_id in selected:
            continue
        if "training" not in parts:
            reason = f"protected_or_dev_only (roles={','.join(parts)})"
        elif entry.get("deployable_training") is not True:
            reason = "non_deployable_or_legally_restricted"
        elif entry.get("quarantined_corrupt_source"):
            reason = "quarantined_corrupt_source"
        elif ann.get("coverage") == "unlabeled":
            reason = "unlabeled_text_pool_no_ner_spans"
        elif entry.get("release_family"):
            reason = f"superseded_or_subset_in_release_family ({entry['release_family']})"
        else:
            reason = "excluded_by_selection"
        exclusions.append({
            "id": ds_id,
            "language": entry.get("language"),
            "domain": entry.get("domain"),
            "roles": parts,
            "coverage": ann.get("coverage"),
            "deployable_training": entry.get("deployable_training"),
            "release_family": entry.get("release_family"),
            "parsed_samples": entry.get("parsed_samples"),
            "reason": reason,
        })
    return exclusions


def _summarize_jsonl(path: Path, ds_meta: dict[str, dict]) -> dict:
    """Stream one prepared JSONL file and aggregate content-free exact statistics."""
    total_segments = 0
    total_tokens = 0
    total_chars = 0
    total_unknown = 0
    cat_counts: Counter[str] = Counter()

    by_language: dict[str, Counter] = defaultdict(Counter)
    by_domain: dict[str, Counter] = defaultdict(Counter)
    by_source: dict[str, Counter] = defaultdict(Counter)
    by_method: dict[str, Counter] = defaultdict(Counter)
    by_tier: dict[str, Counter] = defaultdict(Counter)

    with path.open("r", encoding="utf-8") as fh:
        for line in fh:
            if not line.strip():
                continue
            row = json.loads(line)
            ds_id = row["dataset"]
            lang = row["language"]
            meta = ds_meta.get(ds_id, {})
            domain = row.get("domain") or meta.get("domain") or "unknown"
            ann = row.get("annotation") or meta.get("annotation") or {}
            ev = _evidence_class(meta) if meta else "unknown"
            method_key = f"{ev}:{ann.get('coverage', 'unknown')}"
            tier = QUALITY_TIER.get(ds_id, "other")

            text = row["text"]
            spans = row.get("spans") or []
            unk = row.get("unknown") or []
            tok_approx = len(text.split())

            total_segments += 1
            total_tokens += tok_approx
            total_chars += len(text)
            total_unknown += len(unk)

            has_target = any(c in ("PERSON", "ORGANIZATION") for _, _, c in spans)

            for bucket in (by_language[lang], by_domain[f"{lang}:{domain}"], by_source[ds_id],
                           by_method[method_key], by_tier[tier]):
                bucket["segments"] += 1
                bucket["word_tokens"] += tok_approx
                bucket["chars"] += len(text)
                bucket["unknown_regions"] += len(unk)
                if has_target:
                    bucket["positive_target_segments"] += 1
                else:
                    bucket["negative_or_other_segments"] += 1

            for _, _, label in spans:
                cat_counts[label] += 1
                for bucket in (by_language[lang], by_domain[f"{lang}:{domain}"], by_source[ds_id],
                               by_method[method_key], by_tier[tier]):
                    bucket[f"mentions_{label}"] += 1

    return {
        "segments": total_segments,
        "word_tokens": total_tokens,
        "chars": total_chars,
        "unknown_regions": total_unknown,
        "mentions_by_category": dict(sorted(cat_counts.items())),
        "by_language": {k: dict(sorted(v.items())) for k, v in sorted(by_language.items())},
        "by_domain": {k: dict(sorted(v.items())) for k, v in sorted(by_domain.items())},
        "by_source": {k: dict(sorted(v.items())) for k, v in sorted(by_source.items())},
        "by_method": {k: dict(sorted(v.items())) for k, v in sorted(by_method.items())},
        "by_quality_tier": {k: dict(sorted(v.items())) for k, v in sorted(by_tier.items())},
    }


def build_inventory(work: Path, prepare_receipt: dict) -> dict:
    registry = real_data.load_registry()
    ds_meta = {d["id"]: d for d in registry["datasets"]}
    selected = set(V18_ALL_TRAINING_DATASETS)

    parts_summary = {}
    for part in ("training", "development", "auxiliary"):
        p = work / f"{part}.jsonl"
        parts_summary[part] = _summarize_jsonl(p, ds_meta)

    included_datasets = []
    for ds_id in V18_ALL_TRAINING_DATASETS:
        meta = ds_meta[ds_id]
        rec_ds = prepare_receipt["datasets"].get(ds_id, {})
        ann = meta.get("annotation") or {}
        included_datasets.append({
            "id": ds_id,
            "language": meta["language"],
            "domain": meta.get("domain"),
            "source_family": meta.get("source_family"),
            "release_family": meta.get("release_family"),
            "evidence_class": _evidence_class(meta),
            "quality_tier": QUALITY_TIER.get(ds_id),
            "coverage": ann.get("coverage"),
            "annotation_method": ann.get("method"),
            "quality_report": ann.get("quality_report"),
            "teacher_models": meta.get("teacher_models"),
            "licence": meta.get("licence"),
            "sha256": meta.get("sha256"),
            "raw_parsed_samples": meta.get("parsed_samples"),
            "prepared_counts": {
                k: v for k, v in rec_ds.items()
                if k not in ("sha256", "licence", "annotation", "deployable_training")
            },
        })

    return {
        "schema": "privacyguard.v18_unified_corpus_inventory.v1",
        "purpose": prepare_receipt["purpose"],
        "selected_complete_datasets": list(V18_COMPLETE_DATASETS),
        "selected_partial_datasets": list(V18_PARTIAL_DATASETS),
        "leakage_audit": prepare_receipt["leakage_audit"],
        "provenance_sha256": prepare_receipt["provenance_sha256"],
        "file_sha256": {
            "training.jsonl": prepare_receipt["training_jsonl_sha256"],
            "development.jsonl": prepare_receipt["development_jsonl_sha256"],
            "auxiliary.jsonl": prepare_receipt["auxiliary_jsonl_sha256"],
        },
        "excluded_document_leakage": prepare_receipt["excluded_document_leakage"],
        "parts": parts_summary,
        "included_datasets": included_datasets,
        "excluded_datasets": _classify_exclusions(registry, selected),
        "acquisition_candidates": [
            {"id": c.get("id"), "status": c.get("status")}
            for c in registry.get("acquisition_candidates", [])
        ],
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_prep = sub.add_parser("prepare", help="Prepare unified V18 multilingual corpus and write inventory")
    p_prep.add_argument("--work", type=Path, required=True)
    p_prep.add_argument("--cache", type=Path, default=None)
    p_prep.add_argument("--receipt", type=Path, default=None,
                        help="Optional path inside docs/quality/ to write aggregate corpus-inventory.json")

    p_inv = sub.add_parser("inventory", help="Compute inventory for an already-prepared corpus directory")
    p_inv.add_argument("--work", type=Path, required=True)
    p_inv.add_argument("--receipt", type=Path, default=None)

    args = parser.parse_args()
    if args.cmd == "prepare":
        receipt = train_ner.prepare(
            args.work,
            cache=args.cache,
            training_budget=None,
            purpose="deployment",
            training_datasets=list(V18_ALL_TRAINING_DATASETS),
            positive_auxiliary_only=True,
            jsonl_only=True,
        )
    else:
        receipt = json.loads((args.work / "prepare-receipt.json").read_text(encoding="utf-8"))

    inventory = build_inventory(args.work, receipt)
    out_text = json.dumps(inventory, ensure_ascii=False, indent=2) + "\n"
    (args.work / "corpus-inventory.json").write_text(out_text, encoding="utf-8", newline="\n")
    if args.receipt is not None:
        args.receipt.parent.mkdir(parents=True, exist_ok=True)
        args.receipt.write_text(out_text, encoding="utf-8", newline="\n")

    print("\n=== V18 UNIFIED CORPUS SUMMARY ===")
    for part in ("training", "development", "auxiliary"):
        s = inventory["parts"][part]
        print(
            f"  {part:12s}: {s['segments']:7,d} segments | {s['word_tokens']:9,d} words | "
            f"unknown={s['unknown_regions']:6,d} | mentions={s['mentions_by_category']}"
        )
        for lang, ls in s["by_language"].items():
            print(
                f"    [{lang}] segs={ls['segments']:7,d} pos={ls.get('positive_target_segments',0):6,d} "
                f"PER={ls.get('mentions_PERSON',0):6,d} ORG={ls.get('mentions_ORGANIZATION',0):6,d} "
                f"LOC={ls.get('mentions_LOCATION',0):6,d} unk={ls.get('unknown_regions',0):5,d}"
            )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
