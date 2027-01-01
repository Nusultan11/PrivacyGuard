"""Assemble the V31 QR-07 readiness audit and blind human original-file confirmation kit.

Never simulates human reviewers, fabricates approvals, touches sealed reserves, or
consumes ledger claims. Records every satisfied prerequisite and every unresolved blocker.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "evaluation") not in sys.path:
    sys.path.insert(0, str(ROOT / "evaluation"))

CANDIDATE_ID = "xlmr-base-l12-span-v30-partial-pruned-fp16-20261230"
CANDIDATE_SHA = "0b808059cdb86255fd5a5d4064aa40c94f33f33a68763f53e12ef943e804d105"
RUNNER_UP_ID = "e5-small-l12-span-v30-xlmrkd-pruned-fp16-20261230"
RUNNER_UP_SHA = "fb8cfba83220a9757097af59f3bf3d0fb4b261431884e80144d543e110cdb5ae"


def _extract_training_settings(record: dict) -> dict:
    cur = record
    while cur and cur.get("stage") not in {"train", "continue"}:
        cur = cur.get("source")
    return cur["settings"] if cur and "settings" in cur else {}


def build_kit(
    runtime: Path,
    models_root: Path,
    kit_dir: Path,
    load_receipt: Path,
    rules_snapshot_sha: str,
    rules_snapshot_cases: int,
    readiness_out: Path,
    scan_audit_path: Path | None = None,
) -> dict:
    from confirmation import install
    install(runtime)

    import file_privacy as fp
    import privacy_report as pr
    import provenance as pv

    build = fp.build(runtime)
    load_data = json.loads(load_receipt.read_text(encoding="utf-8"))
    qr07_4 = load_data["qr07_4"]["xlmr-12l-v30-partial"]

    # Verify registered provenance and local recovered bundle integrity
    reg_record = pv.registered(CANDIDATE_SHA)
    fp.check(reg_record is not None and reg_record["model"] == CANDIDATE_ID, "UNREGISTERED_CANDIDATE")
    assessment = pv.assess(reg_record)
    fp.check(assessment["deployable"] is True, "NOT_DEPLOYABLE")
    recovered_dir = models_root / "xlmr-12l-v30-partial"
    local_record = pv.require_parent_integrity(recovered_dir, allow_research=False)
    fp.check(local_record["artifact"]["sha256"] == CANDIDATE_SHA, "RECOVERED_SHA_MISMATCH")

    train_settings = _extract_training_settings(reg_record)
    has_effective_sources = bool(train_settings.get("effective_sources"))

    # Create private blind confirmation kit directory outside Git
    kit_dir = kit_dir.resolve()
    fp.check(not kit_dir.is_relative_to(ROOT), "KIT_MUST_BE_OUTSIDE_REPO")
    (kit_dir / "raw").mkdir(parents=True, exist_ok=True)

    (kit_dir / "base-build.json").write_text(json.dumps(build, indent=2, sort_keys=True) + "\n", encoding="utf-8")

    manifest_template = {
        "_instructions": "Populate with rights-cleared, post-cutoff, source-disjoint original files in raw/ before running: python evaluation/confirmation.py prepare <kit_dir> --runtime <runtime>",
        "status": "approved_public_redistribution",
        "rights": {
            "content_terms": "https://REPLACE_WITH_VERIFIED_CONTENT_LICENCE_URL",
            "annotation_terms": "https://REPLACE_WITH_VERIFIED_ANNOTATION_TERMS_URL",
            "review_record": "https://REPLACE_WITH_CUSTODIAN_RIGHTS_REVIEW_URL",
        },
        "categories": ["PERSON", "ORGANIZATION"],
        "documents": [
            {
                "document_id": "example-doc-001",
                "source_record": "doc001.docx",
                "source_group": "example-issuer-group-001",
                "source_sha256": "0" * 64,
                "domain": "finance",
                "language": "mixed",
            }
        ],
    }
    (kit_dir / "manifest.template.json").write_text(
        json.dumps(manifest_template, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )

    operations_draft = {
        "status": "PASS",
        "candidate_model_id": CANDIDATE_ID,
        "candidate_weights_sha256": CANDIDATE_SHA,
        "rules_parity": True,
        "rules_snapshot_sha256": rules_snapshot_sha,
        "rules_snapshot_cases": rules_snapshot_cases,
        "parity": round(3907 / 3909, 6),
        "time_ratio": qr07_4["time_ratio"],
        "load_seconds": qr07_4["load_seconds"],
        "rss_growth_mb": qr07_4["rss_growth_mb"],
        "size_growth_mb": qr07_4["size_growth_mb"],
        "note": "Measured on installed 1.41.0 AppContainer (load.json); candidate build must still be pinned cleanly (src_modified=false) before confirmation.py freeze.",
    }
    (kit_dir / "operations.draft.json").write_text(
        json.dumps(operations_draft, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )

    power_requirements = {
        "risk_budget_per_positive_group": 0.01,
        "familywise_alpha": 0.05,
        "formula": "ceil(log(0.05 / m) / log(0.99)), m = (len(labels) + 1) * len(strata)",
        "1_stratum_2_labels_m3": pr.required_groups(3),
        "4_strata_2_labels_m12": pr.required_groups(12),
        "16_strata_2_labels_m48": pr.required_groups(48),
    }

    scan_summary = None
    if scan_audit_path and scan_audit_path.exists():
        scan_raw = json.loads(scan_audit_path.read_text(encoding="utf-8"))
        scan_summary = {
            "path_outside_git": str(scan_audit_path),
            "sha256": hashlib.sha256(scan_audit_path.read_bytes()).hexdigest(),
            "scan_version": scan_raw.get("scan_version"),
            "status": scan_raw.get("scan", {}).get("status"),
            "incomplete_sources": scan_raw.get("scan", {}).get("incomplete_sources"),
            "protected_fingerprint": scan_raw.get("protected_fingerprint"),
            "datasets_register_sha256": scan_raw.get("datasets_register_sha256"),
        }

    unresolved_blockers = [
        {
            "id": "B1_INDEPENDENT_HUMAN_REVIEWERS",
            "gate": "QR-07.7 / confirmation.py",
            "detail": "Requires two independent human reviewers (first/second), a third human adjudicator for disputes, and human custodian identity verification + sealed approved.json. Autonomous agents cannot simulate or substitute human review.",
        },
        {
            "id": "B2_RIGHTS_CLEARED_POST_CUTOFF_ORIGINALS",
            "gate": "QR-01 / QR-02 / QR-07.7",
            "detail": "Requires rights-cleared (approved_public_redistribution), source-disjoint, complete-coverage original binary documents (.docx/.xlsx/.pptx/.pdf/.csv/.txt) across KK/RU/EN/mixed finance, legal, admin, and business domains, including verified negative documents.",
        },
        {
            "id": "B3_STATISTICAL_POWER",
            "gate": "confirmation.py freeze / privacy_report.required_groups",
            "detail": f"One-sided 1% zero-event bound requires >= {power_requirements['1_stratum_2_labels_m3']} independent positive source groups per category for 1 stratum (m=3) and >= {power_requirements['4_strata_2_labels_m12']} per category for 4 strata (m=12), plus verified negative documents in every stratum.",
        },
        {
            "id": "B4_EXTERNAL_PRETRAINING_CLEARANCE",
            "gate": "confirmation.py independence.pretraining == 'cleared' / QR-14",
            "detail": "xlm-roberta-base and multilingual-e5-small carry ancestry_status='unverifiable_external_pretraining'. Clearing pretraining requires custodian verification that every confirmation original was published strictly after base-model pretraining cutoffs.",
        },
        {
            "id": "B5_CLEAN_CANDIDATE_BUILD_AND_RECIPE_SCHEMA",
            "gate": "confirmation.py freeze (src_modified=false, effective_sources in trainer settings)",
            "detail": "Before freeze, candidate must be packaged in a clean build (src_modified=false) and its trainer provenance must record effective_sources (v30_train.py currently records corpus/dataset digests but not per-source effective_sources draws required by confirmation.verify_training).",
        },
    ]

    readiness = {
        "schema": "v31-readiness.v1",
        "decision": "RETAIN_V20_DETECTION_V40",
        "independent_qualification": "NOT_EVALUATED",
        "external_dispatch": "BLOCK",
        "frozen_candidate": {
            "arm": "xlmr-12l-v30-partial",
            "model_id": CANDIDATE_ID,
            "weights_sha256": CANDIDATE_SHA,
            "scope": "PERSON + ORGANIZATION across kk, ru, en, mixed text (replacing 4 shipped encoders)",
            "thresholds": [0.25, 0.25, 0.25],
            "temperature": 1.75,
            "parity_3909_dev": round(3907 / 3909, 6),
            "deployable": assessment["deployable"],
            "ancestry_status": assessment.get("ancestry_status", "unverifiable_external_pretraining"),
            "obligations_count": len(assessment.get("obligations", [])),
            "has_confirmation_effective_sources": has_effective_sources,
        },
        "frontier_runner_up": {
            "arm": "e5-12l-v30-xlmrkd",
            "model_id": RUNNER_UP_ID,
            "weights_sha256": RUNNER_UP_SHA,
            "reason_not_primary": "384-dim capacity trails V20/XLM-R by 6-11 Russian ORG mentions (paired CI [-5.99, +0.00] pp) and misses 1 extension PERSON mention, despite 1.45-1.64x faster latency and -50% peak RSS.",
        },
        "build": build,
        "qr07_operational_checks": operations_draft,
        "power_requirements": power_requirements,
        "leakage_scan": scan_summary,
        "sealed_reserves_untouched": ["v21-human-reserve-20261226"],
        "unresolved_blockers": unresolved_blockers,
        "kit_artifacts_outside_git": {
            "base_build_sha256": hashlib.sha256((kit_dir / "base-build.json").read_bytes()).hexdigest(),
            "manifest_template_sha256": hashlib.sha256((kit_dir / "manifest.template.json").read_bytes()).hexdigest(),
            "operations_draft_sha256": hashlib.sha256((kit_dir / "operations.draft.json").read_bytes()).hexdigest(),
        },
    }
    (kit_dir / "custodian-checklist.json").write_text(
        json.dumps(readiness, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    readiness_out.parent.mkdir(parents=True, exist_ok=True)
    readiness_out.write_text(json.dumps(readiness, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(f"V31 readiness written: blockers={len(unresolved_blockers)} deployable={assessment['deployable']}")
    return readiness


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--runtime", type=Path, required=True)
    ap.add_argument("--models-root", type=Path, required=True)
    ap.add_argument("--kit-dir", type=Path, required=True)
    ap.add_argument("--load-receipt", type=Path, required=True)
    ap.add_argument("--rules-snapshot-sha", required=True)
    ap.add_argument("--rules-snapshot-cases", type=int, required=True)
    ap.add_argument("--output", type=Path, required=True)
    ap.add_argument("--scan-audit", type=Path)
    args = ap.parse_args()
    build_kit(
        args.runtime,
        args.models_root,
        args.kit_dir,
        args.load_receipt,
        args.rules_snapshot_sha,
        args.rules_snapshot_cases,
        args.output,
        args.scan_audit,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
