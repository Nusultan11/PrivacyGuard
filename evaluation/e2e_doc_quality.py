"""End-to-end original-file privacy protection & restoration evaluator (QR-05, QR-08, QR-09, QR-11).

Unlike `evaluation/doc_quality.py` (which evaluates detection/linking on text-constructed DocumentIR
in `text_ir_diagnostic` mode), this evaluator exercises the COMPLETE PrivacyGuard product pipeline
on actual original binary/text files (PDF, DOCX, XLSX, PPTX, CSV, TXT) through the real isolated
AppContainer/Docker worker:

    original file bytes
      -> isolated `ingest_document` (extraction + coverage inventory)
      -> `Workspace.protect_document` (detection + policy + linking + Vault + isolated write + verification)
      -> independent fresh-worker `ingest_document` on protected output bytes
      -> residual sensitive-value & label consistency verification on re-extracted protected output
      -> `Workspace.restore_document` + independent re-extraction comparison (for reversible formats)

Committed JSON receipts contain aggregate counts, hashes, timings, and failure attributions only
(never document text or sensitive values, QR-04).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import re
import sys
import tempfile
import time
import tracemalloc
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "evaluation"))

from privacyguard import __version__  # noqa: E402
from privacyguard.detection import Detector  # noqa: E402
from privacyguard.detection_ner import (  # noqa: E402
    KK_PERSON_MODEL_SHA256, MODEL_SHA256, ORG_MODEL_SHA256, PERSON_MODEL_SHA256,
)
from privacyguard.document_ir import DocumentFormat, IngestionError  # noqa: E402
from privacyguard.ingestion import WindowsSandbox, analyze_document, ingest_document  # noqa: E402
from privacyguard.policies import POLICY_VERSION, Action, PolicyEngine, Profile  # noqa: E402
from privacyguard.protection import LABEL, ProtectionError, Workspace  # noqa: E402
from privacyguard.storage import CloudStorage, resolve_storage_root  # noqa: E402

import provenance  # noqa: E402
import real_data  # noqa: E402


SCORING_CONTRACT = "e2e-original-file.v1"
EVALUATION_MODE = "e2e_original_file"

STAGES_EXERCISED = {
    "original_file_extraction": True,
    "detection": True,
    "policy_decision": True,
    "entity_linking": True,
    "protected_file_write": True,
    "output_reextraction": True,
    "restoration": True,
}

EXT_TO_FORMAT = {
    ".txt": DocumentFormat.TEXT,
    ".csv": DocumentFormat.CSV,
    ".docx": DocumentFormat.DOCX,
    ".xlsx": DocumentFormat.XLSX,
    ".pptx": DocumentFormat.PPTX,
    ".pdf": DocumentFormat.PDF,
}

REVERSIBLE_FORMATS = frozenset({
    DocumentFormat.TEXT,
    DocumentFormat.CSV,
    DocumentFormat.DOCX,
    DocumentFormat.XLSX,
    DocumentFormat.PPTX,
})

_LABEL_RE = LABEL


def _build_sandbox(explicit_runtime: Path | None = None) -> WindowsSandbox:
    runtime = explicit_runtime or (Path(os.environ["PRIVACYGUARD_RUNTIME"]) if os.environ.get("PRIVACYGUARD_RUNTIME") else None)
    if runtime is None:
        candidate = Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "PrivacyGuard" / "runtime"
        if (candidate / "python.exe").is_file():
            runtime = candidate
    if runtime is not None and runtime.is_file():
        runtime = runtime.parent
    if runtime is None or not (runtime / "python.exe").is_file():
        raise SystemExit(
            "WindowsSandbox requires an installed PrivacyGuard runtime directory "
            "(pass --runtime or set PRIVACYGUARD_RUNTIME)."
        )
    return WindowsSandbox(runtime=runtime)


def _extract_full_text(ir) -> str:
    return "\n".join(el.segment.text for el in ir.elements)


def _gold_output(gold_values, orig_low, reextracted_low, masked_counts_cf, unmasked_values_cf):
    """Surface-presence diagnostic. A surviving copy flags all equal mentions, without assigning offsets."""
    categories = defaultdict(Counter)
    masked_values_cf = set(masked_counts_cf)
    for cat, surface in gold_values:
        surf_cf = surface.strip().casefold()
        if len(surf_cf) < 2:
            continue
        g_stats = categories[cat]
        g_stats["gold_total"] += 1
        if surf_cf not in orig_low:
            g_stats["extraction_omissions"] += 1
            continue
        if reextracted_low is None:
            g_stats["output_verification_failures"] += 1
            continue
        leaked_in_output = surf_cf in reextracted_low
        if not leaked_in_output:
            g_stats["protected_verified_in_output"] += 1
        else:
            g_stats["residual_in_output"] += 1
            orig_occ = orig_low.count(surf_cf)
            out_occ = reextracted_low.count(surf_cf)
            masked_occ = masked_counts_cf.get(surf_cf, 0)
            if masked_occ > 0 and out_occ > max(0, orig_occ - masked_occ):
                g_stats["rendering_or_write_failures"] += 1
            elif masked_occ > 0:
                g_stats["repeat_detection_misses"] += 1
            elif surf_cf in unmasked_values_cf:
                g_stats["policy_unmasked"] += 1
            elif any(surf_cf in mv or mv in surf_cf for mv in masked_values_cf if len(mv) >= 3):
                g_stats["boundary_under_coverage"] += 1
            else:
                g_stats["detection_misses"] += 1
    g_stats = sum(categories.values(), Counter())
    total_g = g_stats["gold_total"]
    return {
        "by_category": {name: dict(counts) for name, counts in categories.items()},
        **dict(sorted(g_stats.items())),
        "output_protection_rate": round(g_stats["protected_verified_in_output"] / total_g, 4) if total_g else None,
        "document_leaked": (None if not total_g or g_stats["extraction_omissions"]
                            or g_stats["output_verification_failures"] else bool(g_stats["residual_in_output"])),
    }


def _evaluate_one_file(
    *,
    file_id: str,
    file_name: str,
    fmt: DocumentFormat,
    raw_bytes: bytes,
    gold_values: list[tuple[str, str]] | None,
    evidence_class: str,
    sandbox: WindowsSandbox,
    workspace: Workspace,
) -> dict:
    """Run full E2E pipeline on one original document and return anonymized per-file metrics."""
    file_sha = hashlib.sha256(raw_bytes).hexdigest()
    started = time.perf_counter()

    # 1. Isolated original-file extraction + analysis via Workspace.analyze
    t0 = time.perf_counter()
    try:
        session = workspace.analyze(file_name, raw_bytes)
    except (ProtectionError, IngestionError) as exc:
        return {
            "file_id": file_id,
            "format": fmt.value,
            "sha256": file_sha,
            "bytes": len(raw_bytes),
            "evidence_class": evidence_class,
            "status": "ANALYZE_FAILED",
            "gold_verification": (_gold_output(gold_values, "", None, {}, set())
                                  if gold_values is not None else None),
            "error_code": getattr(exc, "code", getattr(exc, "issue", type(exc).__name__)),
            "elapsed_seconds": round(time.perf_counter() - started, 3),
        }
    t_analyze = time.perf_counter() - t0
    orig_ir = session.document
    analysis = session.analysis
    orig_text = _extract_full_text(orig_ir)
    orig_low = orig_text.casefold()

    findings_count = sum(len(dec.spans) for _, dec in analysis.decisions)
    protected_spans = [
        (el.segment.text[sp.finding.start:sp.finding.end], sp.finding.entity_type, sp.action)
        for el, (_, dec) in zip(orig_ir.elements, analysis.decisions, strict=True)
        for sp in dec.spans
    ]
    masked_counts_cf = Counter(val.strip().casefold() for val, _, act in protected_spans if act in (Action.MASK, Action.TOKENIZE))
    unmasked_counts_cf = Counter(val.strip().casefold() for val, _, act in protected_spans if act is Action.ALLOW)
    unmasked_values_cf = set(unmasked_counts_cf)

    # 2. Actual file protection through Workspace.protect (Vault + isolated write + verification)
    reversible = fmt in REVERSIBLE_FORMATS and orig_ir.complete
    t2 = time.perf_counter()
    protected_bytes = None
    out_fmt = fmt
    out_name = file_name
    record_id = None
    protect_error = None
    try:
        if orig_ir.complete:
            protected = workspace.protect(session.session_id, reversible=reversible, text_only=False)
            protected_bytes = protected.content
            out_name = protected.name
            out_fmt = fmt
            record_id = protected.record_id
        else:
            # SR-05: incomplete coverage allows only verified TXT export
            protected = workspace.protect(session.session_id, reversible=False, text_only=True)
            protected_bytes = protected.content
            out_name = protected.name
            out_fmt = DocumentFormat.TEXT
            record_id = protected.record_id
    except (ProtectionError, IngestionError, Exception) as exc:
        protect_error = getattr(exc, "code", type(exc).__name__)
    t_protect = time.perf_counter() - t2

    # 3. Independent output re-extraction in a fresh isolated worker
    t3 = time.perf_counter()
    reextracted_ir = None
    reextract_error = None
    if protected_bytes is not None:
        try:
            reextracted_ir = ingest_document(protected_bytes, out_fmt, sandbox=sandbox)
        except (IngestionError, Exception) as exc:
            reextract_error = getattr(exc, "issue", type(exc).__name__)
            if hasattr(reextract_error, "value"):
                reextract_error = reextract_error.value
    t_reextract = time.perf_counter() - t3

    reextracted_text = _extract_full_text(reextracted_ir) if reextracted_ir is not None else ""
    reextracted_low = reextracted_text.casefold()
    labels_in_output = _LABEL_RE.findall(reextracted_text)

    # 4. Gold-value residual leakage & stage attribution on actual protected output
    gold_summary = None
    if gold_values is not None:
        gold_summary = _gold_output(gold_values, orig_low, reextracted_low if reextracted_ir is not None else None,
                                    masked_counts_cf, unmasked_values_cf)

    # 5. Restoration verification for reversible formats
    t4 = time.perf_counter()
    restoration_status = "NOT_APPLICABLE"
    if reversible and protected_bytes is not None and record_id is not None and protect_error is None:
        if not labels_in_output:
            restoration_status = "NOT_APPLICABLE_NO_LABELS"
        else:
            try:
                restored = workspace.restore(out_name, protected_bytes, record_id=record_id)
                restored_ir = ingest_document(restored.content, out_fmt, sandbox=sandbox)
                orig_elems = [el.segment.text for el in orig_ir.elements]
                rest_elems = [el.segment.text for el in restored_ir.elements]
                restoration_status = "EXACT_MATCH" if orig_elems == rest_elems else "MISMATCH"
            except Exception as exc:
                restoration_status = f"FAILED:{getattr(exc, 'code', type(exc).__name__)}"
    t_restore = time.perf_counter() - t4
    workspace.close(session.session_id)

    return {
        "file_id": file_id,
        "format": fmt.value,
        "output_format": out_fmt.value,
        "sha256": file_sha,
        "bytes": len(raw_bytes),
        "protected_bytes": len(protected_bytes) if protected_bytes is not None else 0,
        "evidence_class": evidence_class,
        "extraction_complete": orig_ir.complete,
        "extraction_elements": len(orig_ir.elements),
        "extraction_unsupported": sorted(str(u) for u in orig_ir.coverage.unsupported),
        "findings": findings_count,
        "labels_in_reextracted_output": len(labels_in_output),
        "protect_error": protect_error,
        "reextract_error": reextract_error,
        "restoration": restoration_status,
        "gold_verification": gold_summary,
        "timings_seconds": {
            "extract_and_analyze": round(t_analyze, 3),
            "protect": round(t_protect, 3),
            "reextract": round(t_reextract, 3),
            "restore": round(t_restore, 3),
            "total": round(time.perf_counter() - started, 3),
        },
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runtime", type=Path, default=None, help="installed PrivacyGuard runtime directory")
    parser.add_argument("--files-dir", type=Path, default=None, help="directory of original real files (PDF/DOCX/XLSX/PPTX/CSV/TXT)")
    parser.add_argument("--gold-datasets", nargs="*", default=[
        "kk-adilet-r2-20261204",
        "cuad-contracts-r2-confirm-20261214",
        "cap-us-court-r2-confirm-20261214",
    ], help="registered document cohorts to evaluate end-to-end as original UTF-8 TXT files with gold residual checks")
    parser.add_argument("--max-per-dataset", type=int, default=8, help="max documents per gold cohort for AppContainer E2E")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)

    sandbox = _build_sandbox(args.runtime)
    storage_root = resolve_storage_root(None, repo_root=ROOT)
    storage = CloudStorage(storage_root) if (storage_root and Path(storage_root).is_dir()) else None
    registry = {d["id"]: d for d in real_data.load_registry()["datasets"]}

    tracemalloc.start()
    started = time.perf_counter()
    file_results = []

    with tempfile.TemporaryDirectory(prefix="pg-e2e-eval-") as tmp:
        workspace = Workspace(Path(tmp) / "vault", sandbox=sandbox)
        try:
            # Part 1: Original multi-format files from --files-dir (PDF, DOCX, XLSX, PPTX, CSV, TXT)
            if args.files_dir and args.files_dir.is_dir():
                for path in sorted(args.files_dir.rglob("*")):
                    if not path.is_file():
                        continue
                    fmt = EXT_TO_FORMAT.get(path.suffix.lower())
                    if fmt is None:
                        continue
                    res = _evaluate_one_file(
                        file_id=f"orig:{path.relative_to(args.files_dir).as_posix()}",
                        file_name=path.name,
                        fmt=fmt,
                        raw_bytes=path.read_bytes(),
                        gold_values=None,
                        evidence_class="E3_ORIGINAL_FILE_UNLABELED",
                        sandbox=sandbox,
                        workspace=workspace,
                    )
                    file_results.append(res)
                    print(
                        f"[E2E-FILE] {res['file_id']:45s} fmt={res['format']:4s} complete={res.get('extraction_complete')} "
                        f"elems={res.get('extraction_elements', 0):5d} find={res.get('findings', 0):4d} "
                        f"labels={res.get('labels_in_reextracted_output', 0):4d} restore={res.get('restoration')} "
                        f"err={res.get('protect_error') or res.get('reextract_error') or res.get('error_code') or 'none'} "
                        f"t={res.get('timings_seconds', {}).get('total', res.get('elapsed_seconds'))}s",
                        flush=True,
                    )

            # Part 2: Complete real documents with gold annotations evaluated end-to-end as original TXT
            for ds_id in args.gold_datasets:
                item = registry[ds_id]
                data = real_data.fetch(item, None, storage=storage)
                docs = list(real_data.registered_samples(item, data))[:args.max_per_dataset]
                ann = item.get("annotation", {})
                ev_cls = "E1" if ann.get("human_verified") else ("E1-AI" if ann.get("ai_verified") else "R2")
                for idx, doc in enumerate(docs):
                    segs = [s.text if hasattr(s, "text") else str(s) for s in doc.segments]
                    raw_txt = "\n\n".join(segs).encode("utf-8")
                    gold_vals = []
                    for m in doc.mentions:
                        si, s, e, cat = int(m[0]), int(m[1]), int(m[2]), str(m[3])
                        if cat in ("PERSON", "ORGANIZATION"):
                            gold_vals.append((cat, segs[si][s:e]))
                    doc_id = getattr(doc, "document_id", str(idx))
                    res = _evaluate_one_file(
                        file_id=f"{ds_id}:{doc_id}",
                        file_name=f"{doc_id}.txt",
                        fmt=DocumentFormat.TEXT,
                        raw_bytes=raw_txt,
                        gold_values=gold_vals,
                        evidence_class=ev_cls,
                        sandbox=sandbox,
                        workspace=workspace,
                    )
                    file_results.append(res)
        finally:
            pass

    _, peak_py_bytes = tracemalloc.get_traced_memory()
    tracemalloc.stop()

    # Aggregate summary by format and gold verification
    by_format: dict[str, Counter] = defaultdict(Counter)
    gold_agg = Counter()
    cohorts = defaultdict(lambda: defaultdict(Counter))
    for r in file_results:
        f = r["format"]
        by_format[f]["files"] += 1
        by_format[f]["extraction_complete"] += int(bool(r.get("extraction_complete")))
        by_format[f]["protect_ok"] += int(r.get("protect_error") is None and r.get("status") != "ANALYZE_FAILED")
        by_format[f]["reextract_ok"] += int(r.get("reextract_error") is None and r.get("protect_error") is None
                                           and r.get("status") != "ANALYZE_FAILED")
        by_format[f]["restoration_exact"] += int(r.get("restoration") == "EXACT_MATCH")
        by_format[f]["restoration_applicable"] += int(not str(r.get("restoration", "")).startswith("NOT_APPLICABLE"))
        gv = r.get("gold_verification")
        if gv:
            cohort = r["file_id"].split(":", 1)[0]
            for category, counts in gv["by_category"].items():
                cohorts[cohort][category].update(counts)
            gold_agg["docs_with_gold"] += 1
            gold_agg["docs_zero_leak"] += int(gv["document_leaked"] is False)
            gold_agg["docs_unverified"] += int(gv["document_leaked"] is None)
            for k in (
                "gold_total", "extraction_omissions", "protected_verified_in_output",
                "residual_in_output", "detection_misses", "repeat_detection_misses",
                "boundary_under_coverage", "policy_unmasked",
                "rendering_or_write_failures", "output_verification_failures",
            ):
                gold_agg[k] += gv.get(k, 0)

    total_g = gold_agg["gold_total"]
    d_gold = gold_agg["docs_with_gold"]
    receipt = {
        "tool": "evaluation/e2e_doc_quality.py",
        "scoring_contract": SCORING_CONTRACT,
        "evaluation_mode": EVALUATION_MODE,
        "stages_exercised": dict(STAGES_EXERCISED),
        "version": __version__,
        "policy": POLICY_VERSION,
        "rule_inventory_sha256": real_data.rule_inventory(),
        "protected_partitions_fingerprint": provenance.protected_partitions_fingerprint(),
        "active_model_digests": {
            "ner-kk": MODEL_SHA256,
            "ner-kk-person": KK_PERSON_MODEL_SHA256,
            "ner-person": PERSON_MODEL_SHA256,
            "ner-org": ORG_MODEL_SHA256,
        },
        "git": real_data.git_state(),
        "python": platform.python_version(),
        "platform": platform.platform(),
        "elapsed_seconds": round(time.perf_counter() - started, 2),
        "peak_python_mib": round(peak_py_bytes / (1024 * 1024), 2),
        "summary_by_format": {k: dict(sorted(v.items())) for k, v in sorted(by_format.items())},
        "gold_by_dataset_and_category": cohorts,
        "gold_output_verification": {
            **dict(sorted(gold_agg.items())),
            "output_protection_rate": round(gold_agg["protected_verified_in_output"] / total_g, 4) if total_g else None,
            "document_leakage_rate": (round((d_gold - gold_agg["docs_zero_leak"]) / d_gold, 4)
                                      if d_gold and not gold_agg["docs_unverified"] else None),
        },
        "files": file_results,
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(receipt, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print("\n=== E2E SUMMARY BY FORMAT ===")
    print(json.dumps(receipt["summary_by_format"], indent=2))
    print("=== E2E GOLD OUTPUT VERIFICATION ===")
    print(json.dumps(receipt["gold_output_verification"], indent=2))
    print(f"Wrote E2E receipt to {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
