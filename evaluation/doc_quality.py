"""Document-level, length-stratified recognition quality evaluation (QR-04, QR-05, QR-11).

Evaluates PrivacyGuard's document-level detection, policy, repeat-propagation, and entity-linking
pipeline (`analyze_document` + `linking.link`) on admitted real-world document cohorts.

IMPORTANT SCOPE DISTINCTION:
- This module runs in `text_ir_diagnostic` mode: it constructs `DocumentIR` directly from
  registered dataset text rather than extracting original binary files, writing protected copies,
  or independently re-extracting protected outputs. Those stages are explicitly marked as
  `NOT_MEASURED` (`stages_exercised.* = false`, `extraction_failures = null`).
- For end-to-end original-file evaluation (AppContainer extraction -> detection -> protection ->
  file write -> independent re-extraction -> restoration), use `evaluation/e2e_doc_quality.py`.

Outputs aggregate counts, Wilson 95% intervals, document-length strata, repeat-protection vs
repeat-miss separation, pseudonymization identity consistency, and anonymized error class
breakdowns (no dataset text or mention surfaces ever enter committed receipts, QR-04).

Usage:
    python evaluation/doc_quality.py --datasets cuad-contracts-r2-confirm-20261214 ... --output receipt.json
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import platform
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "evaluation"))

from privacyguard import __version__  # noqa: E402
from privacyguard.detection import Detector  # noqa: E402
from privacyguard.detection_ner import (  # noqa: E402
    KAZAKH_LETTERS, KK_PERSON_MODEL_SHA256, MODEL_SHA256, ORG_MODEL_SHA256, PERSON_MODEL_SHA256,
)
from privacyguard.document_ir import (  # noqa: E402
    CoverageReport, DocumentElement, DocumentFormat, DocumentIR, InventoryItem, Locator, ValueKind,
)
from privacyguard.ingestion import analyze_document  # noqa: E402
from privacyguard.linking import link  # noqa: E402
from privacyguard.policies import POLICY_VERSION, Action, PolicyEngine, Profile  # noqa: E402
from privacyguard.segments import Segment  # noqa: E402
from privacyguard.storage import CloudStorage, resolve_storage_root  # noqa: E402

import annotation  # noqa: E402
import provenance  # noqa: E402
import real_data  # noqa: E402


SCORING_CONTRACT = "doc-quality.v2"
EVALUATION_MODE = "text_ir_diagnostic"

DEFAULT_COHORTS = (
    "cuad-contracts-r2-confirm-20261214",
    "enron-correspondence-r2-confirm-20261214",
    "cap-us-court-r2-confirm-20261214",
    "kk-adilet-r2-20261204",
    "ru-admin-reselect-20261202",
    "ru-multidomain-e1ai-heldout-20261209",
)

ALLOWED_EVAL_ROLES = frozenset({"held_out", "reported_before", "reference", "development"})

LENGTH_BUCKETS = (
    ("short_<1.5k", 0, 1500),
    ("medium_1.5k_5k", 1500, 5000),
    ("long_5k_20k", 5000, 20000),
    ("very_long_>=20k", 20000, 10**9),
)

STAGES_EXERCISED = {
    "original_file_extraction": False,
    "detection": True,
    "policy_decision": True,
    "entity_linking": True,
    "protected_file_write": False,
    "output_reextraction": False,
    "restoration": False,
}


def _length_bucket(chars: int) -> str:
    for name, low, high in LENGTH_BUCKETS:
        if low <= chars < high:
            return name
    return LENGTH_BUCKETS[-1][0]


def _evidence_class(item: dict) -> str:
    ann = item.get("annotation", {})
    if ann.get("human_verified"):
        return "E1"
    if ann.get("ai_verified"):
        return "E1-AI"
    if ann.get("self_verified"):
        return "R2"
    return "UNKNOWN"


def _active_model_digests() -> dict[str, str]:
    return {
        "ner-kk": MODEL_SHA256,
        "ner-kk-person": KK_PERSON_MODEL_SHA256,
        "ner-person": PERSON_MODEL_SHA256,
        "ner-org": ORG_MODEL_SHA256,
    }


def _model_exposure_for_dataset(ds_id: str, role: str) -> dict:
    """Inspect models.json to check whether any active production model was exposed to `ds_id`."""
    models_data = json.loads((ROOT / "evaluation" / "models.json").read_text(encoding="utf-8"))
    by_id = {m["id"]: m for m in models_data.get("models", [])}
    active_digests = set(_active_model_digests().values())
    active_models = []
    for m in models_data.get("models", []):
        if m.get("status") == "production" or any(
            a.get("sha256") in active_digests for a in m.get("artifacts", ())
        ):
            active_models.append(m)

    exposed_models: dict[str, list[str]] = {}
    part_keys = {ds_id, f"{ds_id}/{role}"}
    for m in active_models:
        # Walk parent chain to inherit ancestor exposure (QR-04, models.json policy).
        seen_chain = set()
        cur = m
        buckets: set[str] = set()
        while cur is not None and cur["id"] not in seen_chain:
            seen_chain.add(cur["id"])
            exp = cur.get("exposure", {})
            for kind in ("training", "development", "test"):
                entries = set(exp.get(kind, ()))
                if entries & part_keys or any(e.startswith(f"{ds_id}/") for e in entries):
                    buckets.add(kind)
            for h in cur.get("historical_exposure", ()):
                if h in part_keys or h.startswith(f"{ds_id}/"):
                    buckets.add("historical")
            cur = by_id.get(cur.get("parent")) if cur.get("parent") else None
        if buckets:
            exposed_models[m["id"]] = sorted(buckets)
    return {
        "active_models": sorted({m["id"] for m in active_models}),
        "exposed_models": exposed_models,
    }


def _check_dataset_admissibility(item: dict, *, part: str | None = None, allow_diagnostic_training: bool = False) -> dict:
    """Validate dataset role, completeness, provenance, and exposure before scoring (QR-03, QR-04)."""
    role = part or item["role"]
    if role == "split":
        raise SystemExit(f"{item['id']}: split dataset requires an explicit --part (e.g. reported_before or development)")
    if role not in ALLOWED_EVAL_ROLES:
        if not (allow_diagnostic_training and role == "training"):
            raise SystemExit(f"{item['id']}: role '{role}' is not admissible for evaluation (QR-03)")
    ann = item.get("annotation", {})
    if ann.get("coverage") != "complete":
        raise SystemExit(f"{item['id']}: incomplete annotation coverage '{ann.get('coverage')}' cannot be scored (QR-02)")
    if not (ann.get("human_verified") or ann.get("ai_verified") or (role == "reference" and ann.get("self_verified"))):
        raise SystemExit(f"{item['id']}: annotation verification class is not admissible for role '{role}' (QR-03)")
    if item.get("quarantined_corrupt_source"):
        raise SystemExit(f"{item['id']}: quarantined corrupt source cannot be evaluated (QR-04)")

    evidence = _evidence_class(item)
    exposure = _model_exposure_for_dataset(item["id"], role)
    disqualifications: list[str] = ["text_ir_only_not_original_file"]
    if evidence == "R2":
        disqualifications.append("r2_self_verified_diagnostic_only")
    elif evidence == "E1-AI":
        disqualifications.append("ai_verified_not_human_e1")
    if role == "reported_before" or item.get("reported_in"):
        disqualifications.append("reported_before_exposed_benchmark")
    elif role == "development":
        disqualifications.append("development_split_not_held_out")
    elif role == "training":
        disqualifications.append("training_split_diagnostic_only")
    if item.get("contaminated_for"):
        active_digests = set(_active_model_digests().values())
        if active_digests & set(item["contaminated_for"]):
            disqualifications.append("contaminated_for_active_model")
    for mid, kinds in sorted(exposure["exposed_models"].items()):
        if "training" in kinds or "historical" in kinds:
            disqualifications.append(f"active_model_trained_on_dataset:{mid}")
        elif "development" in kinds:
            disqualifications.append(f"active_model_selected_on_dataset:{mid}")
        elif "test" in kinds:
            disqualifications.append(f"active_model_previously_tested:{mid}")

    # Shared teacher disclosure for E1-AI datasets
    teachers = list(item.get("teacher_models", ()))
    if teachers:
        disqualifications.append("uses_ai_teacher_models")

    # Independent quality claim requires E1/E1-AI held_out, no training/dev exposure, no contamination,
    # AND end-to-end original file verification (this text-IR evaluator alone never grants full E2E claims).
    text_level_independent = (
        role == "held_out"
        and evidence in ("E1", "E1-AI")
        and not any(
            d.startswith(("contaminated_for_", "active_model_trained_", "active_model_selected_",
                          "active_model_previously_tested:", "reported_before_exposed_benchmark"))
            for d in disqualifications
        )
    )
    return {
        "dataset_role": role,
        "evidence_class": evidence,
        "source_family": item.get("source_family"),
        "teacher_models": teachers,
        "exposure": exposure,
        "text_level_independent_allowed": text_level_independent,
        "e2e_independent_claim_allowed": False,
        "disqualifications": disqualifications,
    }


def _build_document_ir(doc_id: str, segments: list[str]) -> DocumentIR:
    inventory = [InventoryItem(("document",), "document"), InventoryItem(("body",), "body")]
    processed = {("document",), ("body",)}
    elements = []
    for idx, text in enumerate(segments, 1):
        path = ("body", f"paragraph.{idx}")
        inventory.append(InventoryItem(path, "value"))
        processed.add(path)
        elements.append(DocumentElement(
            locator=Locator(path=path),
            kind=ValueKind.TEXT,
            segment=Segment(segment_id=f"{doc_id}:p{idx}", text=text),
        ))
    coverage = CoverageReport(tuple(inventory), frozenset(processed), ())
    return DocumentIR(doc_id, 1, DocumentFormat.TEXT, coverage, tuple(elements))


def _load_documents(item: dict, data: bytes, *, part: str | None = None) -> tuple[list[dict], dict]:
    """Load and completeness-check documents via `real_data.registered_samples` (QR-04)."""
    # Fail closed if parsed_samples does not match pinned count or source is truncated/corrupt.
    samples = real_data.registered_samples(item, data)
    role = part or item["role"]
    if item["role"] == "split":
        chosen = real_data.dataset_samples(item, data, role, with_positions=False)
    else:
        chosen = samples

    mapping = item.get("labels", {})
    docs = []
    for idx, entry in enumerate(chosen):
        if isinstance(entry, annotation.Document) or (hasattr(entry, "segments") and hasattr(entry, "mentions")):
            segments = [s.text if hasattr(s, "text") else str(s) for s in entry.segments]
            spans_by_seg: dict[int, list[tuple[int, int, str, str | None]]] = defaultdict(list)
            unknown_by_seg: dict[int, list[tuple[int, int]]] = defaultdict(list)
            for m in entry.mentions:
                if isinstance(m, (tuple, list)):
                    seg_i, s, e, cat = int(m[0]), int(m[1]), int(m[2]), str(m[3])
                    ent_id = str(m[4]) if len(m) > 4 and m[4] is not None else None
                else:
                    seg_i, s, e, cat = int(m.segment), int(m.start), int(m.end), str(m.category)
                    ent_id = getattr(m, "entity_id", None) or getattr(m, "link", None)
                mapped = mapping.get(cat, cat)
                if mapped in ("PERSON", "ORGANIZATION"):
                    spans_by_seg[seg_i].append((s, e, mapped, ent_id))
            for u in getattr(entry, "uncertain", ()):
                if isinstance(u, (tuple, list)):
                    unknown_by_seg[int(u[0])].append((int(u[1]), int(u[2])))
                else:
                    unknown_by_seg[int(u.segment)].append((int(u.start), int(u.end)))
            docs.append({
                "document_id": getattr(entry, "document_id", f"doc-{idx}"),
                "source_group": getattr(entry, "source_group", getattr(entry, "document_id", f"doc-{idx}")),
                "domain": getattr(entry, "domain", item.get("domain", "unknown")),
                "segments": segments,
                "spans_by_seg": spans_by_seg,
                "unknown_by_seg": unknown_by_seg,
                "chars": sum(len(s) for s in segments),
                "words": sum(len(s.split()) for s in segments),
            })
        elif isinstance(entry, tuple) and len(entry) == 2:
            text, raw_spans = entry
            if raw_spans is None:
                continue
            spans = []
            unknown = []
            for s, e, lbl in raw_spans:
                if lbl == annotation.UNKNOWN:
                    unknown.append((int(s), int(e)))
                else:
                    mapped = mapping.get(lbl, lbl)
                    if mapped in ("PERSON", "ORGANIZATION"):
                        spans.append((int(s), int(e), str(mapped), None))
            docs.append({
                "document_id": f"{item['id']}-{idx}",
                "source_group": f"{item['id']}-{idx}",
                "domain": item.get("domain", "unknown"),
                "segments": [text],
                "spans_by_seg": {0: spans},
                "unknown_by_seg": {0: unknown} if unknown else {},
                "chars": len(text),
                "words": len(text.split()),
            })
        elif hasattr(entry, "text") and hasattr(entry, "spans"):
            text = entry.text
            if entry.spans is None:
                continue
            spans = []
            unknown = []
            for s, e, lbl in entry.spans:
                if lbl == annotation.UNKNOWN:
                    unknown.append((int(s), int(e)))
                else:
                    mapped = mapping.get(lbl, lbl)
                    if mapped in ("PERSON", "ORGANIZATION"):
                        spans.append((int(s), int(e), str(mapped), None))
            docs.append({
                "document_id": f"{item['id']}-{idx}",
                "source_group": f"{item['id']}-{idx}",
                "domain": item.get("domain", "unknown"),
                "segments": [text],
                "spans_by_seg": {0: spans},
                "unknown_by_seg": {0: unknown} if unknown else {},
                "chars": len(text),
                "words": len(text.split()),
            })

    parse_meta = {
        "parse_verified": True,
        "pinned_parsed_samples": item.get("parsed_samples"),
        "loaded_total_samples": len(samples),
        "selected_part_documents": len(docs),
    }
    return docs, parse_meta


def _wilson_ci(successes: int, total: int, z: float = 1.959963984540054) -> list[float] | None:
    """Wilson 95% confidence interval [low, high] for a binomial proportion (QR-05)."""
    if total <= 0:
        return None
    p = max(0.0, min(1.0, successes / total))
    denom = 1.0 + z * z / total
    center = (p + z * z / (2.0 * total)) / denom
    half = (z * math.sqrt((p * (1.0 - p) + z * z / (4.0 * total)) / total)) / denom
    return [round(max(0.0, center - half), 4), round(min(1.0, center + half), 4)]


def _greedy_one_to_one_overlaps(
    truth: list[tuple[int, int]], pred: list[tuple[int, int]]
) -> tuple[int, int, int]:
    """Greedy 1-to-1 overlap matching sorted by IoU descending.

    Returns (matched_1to1, multi_pred_collisions, multi_gold_collisions).
    """
    candidates = []
    pred_hits_per_gold = [0] * len(truth)
    gold_hits_per_pred = [0] * len(pred)
    for gi, (gs, ge) in enumerate(truth):
        for pi, (ps, pe) in enumerate(pred):
            inter = min(ge, pe) - max(gs, ps)
            if inter > 0:
                pred_hits_per_gold[gi] += 1
                gold_hits_per_pred[pi] += 1
                union = max(ge, pe) - min(gs, ps)
                iou = inter / union if union > 0 else 0.0
                exact = 1 if (gs == ps and ge == pe) else 0
                candidates.append((exact, iou, inter, gi, pi))
    candidates.sort(reverse=True)
    used_g: set[int] = set()
    used_p: set[int] = set()
    matched = 0
    for _, _, _, gi, pi in candidates:
        if gi not in used_g and pi not in used_p:
            used_g.add(gi)
            used_p.add(pi)
            matched += 1
    multi_pred = sum(1 for c in pred_hits_per_gold if c > 1)
    multi_gold = sum(1 for c in gold_hits_per_pred if c > 1)
    return matched, multi_pred, multi_gold


def _safe_f1(p: float | None, r: float | None) -> float | None:
    if p is None or r is None:
        return None
    if p + r == 0:
        return 0.0
    return 2.0 * p * r / (p + r)


def _score_bucket(stats: Counter, *, extraction_measured: bool = False) -> dict:
    gold = stats["gold"]
    pred = stats["predicted"]
    found = stats["found"]
    covered = stats["covered"]
    covered_any = stats["covered_any"]
    exact = stats["exact"]
    correct = stats["correct"]
    matched_1to1 = stats["matched_1to1"]

    p = correct / pred if pred else None
    r = found / gold if gold else None
    f1 = _safe_f1(p, r)

    p1 = matched_1to1 / pred if pred else None
    r1 = matched_1to1 / gold if gold else None
    f1_1to1 = _safe_f1(p1, r1)

    ep = exact / pred if pred else None
    er = exact / gold if gold else None
    ef1 = _safe_f1(ep, er)

    docs_with_gold = stats["docs_with_gold"]
    docs_zero_leak = stats["docs_zero_leak"]
    words = stats["words"]

    repeat_groups = stats["repeat_groups"]
    repeat_all_protected = stats["repeat_all_protected"]
    repeat_all_missed = stats["repeat_all_missed"]
    repeat_inconsistent = stats["repeat_inconsistent"]

    docs_leaking = docs_with_gold - docs_zero_leak
    return {
        "documents": stats["documents"],
        "docs_with_gold": docs_with_gold,
        "docs_zero_leak": docs_zero_leak,
        "gold": gold,
        "predicted": pred,
        "precision": round(p, 4) if p is not None else None,
        "precision_ci95": _wilson_ci(correct, pred),
        "recall": round(r, 4) if r is not None else None,
        "recall_ci95": _wilson_ci(found, gold),
        "f1": round(f1, 4) if f1 is not None else None,
        "one_to_one_precision": round(p1, 4) if p1 is not None else None,
        "one_to_one_recall": round(r1, 4) if r1 is not None else None,
        "one_to_one_f1": round(f1_1to1, 4) if f1_1to1 is not None else None,
        "multi_pred_on_gold": stats["multi_pred_on_gold"],
        "multi_gold_on_pred": stats["multi_gold_on_pred"],
        "exact_precision": round(ep, 4) if ep is not None else None,
        "exact_recall": round(er, 4) if er is not None else None,
        "exact_f1": round(ef1, 4) if ef1 is not None else None,
        "protected_fully": round(covered / gold, 4) if gold else None,
        "protected_fully_ci95": _wilson_ci(covered, gold),
        "protected_any_category": round(covered_any / gold, 4) if gold else None,
        "document_leakage_rate": round(docs_leaking / docs_with_gold, 4) if docs_with_gold else None,
        "document_leakage_ci95": _wilson_ci(docs_leaking, docs_with_gold),
        "residual_mentions": gold - covered,
        "residual_mentions_any_category": gold - covered_any,
        "fp_per_1k_words": round((pred - correct) * 1000.0 / words, 2) if words else None,
        "unscored_in_unknown": stats["unscored_in_unknown"],
        "repeat_groups": repeat_groups,
        "repeat_all_protected": repeat_all_protected,
        "repeat_all_missed": repeat_all_missed,
        "repeat_inconsistent": repeat_inconsistent,
        # Honest repeat protection consistency: fraction of repeated entity groups fully protected
        # on EVERY occurrence. Never counts all-missed entities as consistent protection.
        "repeat_protection_consistency": (
            round(repeat_all_protected / repeat_groups, 4) if repeat_groups else None
        ),
        "repeat_all_missed_rate": (
            round(repeat_all_missed / repeat_groups, 4) if repeat_groups else None
        ),
        "stage_breakdown": {
            "extraction_failures": stats["extraction_failures"] if extraction_measured else None,
            "recognition_misses": gold - found,
            "boundary_under_coverage": max(0, found - covered),
            "policy_unmasked": stats["policy_unmasked"],
            "file_write_failures": None,
            "output_reextraction_failures": None,
        },
    }


def evaluate_cohort(
    item: dict,
    data: bytes,
    engine: PolicyEngine,
    *,
    part: str | None = None,
    allow_diagnostic_training: bool = False,
) -> dict:
    admissibility = _check_dataset_admissibility(
        item, part=part, allow_diagnostic_training=allow_diagnostic_training
    )
    docs, parse_meta = _load_documents(item, data, part=part)

    by_cat: dict[str, Counter] = defaultdict(Counter)
    by_len: dict[str, dict[str, Counter]] = defaultdict(lambda: defaultdict(Counter))
    errors: dict[str, Counter] = defaultdict(Counter)
    linking_stats = Counter()
    linking_by_cat: dict[str, Counter] = defaultdict(Counter)
    started = time.perf_counter()

    for doc in docs:
        ir = _build_document_ir(doc["document_id"], doc["segments"])
        analysis = analyze_document(ir, access_granted=True, profile=Profile.FINANCIAL_ANALYSIS, engine=engine)
        bucket = _length_bucket(doc["chars"])

        # Collect predicted spans, separating protected (MASK/TOKENIZE) from policy-unmasked (ALLOW).
        preds_by_seg: dict[int, list[tuple[int, int, str, str, bool]]] = defaultdict(list)
        all_protected_by_seg: dict[int, list[tuple[int, int, str]]] = defaultdict(list)
        all_linked_pairs: list[tuple[str, str]] = []
        for seg_idx, (element, (_, decision)) in enumerate(zip(ir.elements, analysis.decisions, strict=True)):
            text = element.segment.text
            for sp in decision.spans:
                f = sp.finding
                is_protected = sp.action in (Action.MASK, Action.TOKENIZE)
                if is_protected:
                    all_protected_by_seg[seg_idx].append((f.start, f.end, f.entity_type))
                if f.entity_type in ("PERSON", "ORGANIZATION"):
                    preds_by_seg[seg_idx].append((f.start, f.end, f.entity_type, f.rule_id, is_protected))
                    if is_protected:
                        all_linked_pairs.append((f.entity_type, text[f.start:f.end]))

        groups: dict[tuple[str, str], int] = {}
        if all_linked_pairs:
            groups = link(all_linked_pairs)
            linking_stats["unique_surfaces"] += len(groups)
            linking_stats["linked_entities"] += len(set(groups.values()))

        for cat in ("PERSON", "ORGANIZATION"):
            c_stat = by_cat[cat]
            l_stat = by_len[bucket][cat]
            for st in (c_stat, l_stat):
                st["documents"] += 1
                st["words"] += doc["words"]

            doc_gold = 0
            doc_covered = 0
            surface_covered: dict[str, list[bool]] = defaultdict(list)
            # Track pseudonymization identity IDs assigned to each gold entity cluster.
            cluster_assigned_ids: dict[str, set[int]] = defaultdict(set)
            cluster_protected_mentions: Counter[str] = Counter()
            # Identity errors are linking errors only when every mention was found as one well-bounded
            # finding (covers the gold mention, overlaps no other gold mention); otherwise recognition
            # boundaries (a cut, a bridge over two names, a nested part) decided the labels.
            cluster_clean_gids: dict[str, set[int]] = defaultdict(set)
            cluster_unclean: set[str] = set()
            gid_values: dict[int, set[str]] = defaultdict(set)  # normalized protected values per label

            for seg_idx, text in enumerate(doc["segments"]):
                raw_truth = [(s, e, eid) for s, e, c, eid in doc["spans_by_seg"].get(seg_idx, ()) if c == cat]
                # Deduplicate identical gold spans while preserving entity_id if present.
                truth_map: dict[tuple[int, int], str | None] = {}
                for s, e, eid in raw_truth:
                    if (s, e) not in truth_map or (truth_map[(s, e)] is None and eid is not None):
                        truth_map[(s, e)] = eid
                truth = sorted(truth_map.keys())
                truth_set = set(truth)

                unknown_spans = doc.get("unknown_by_seg", {}).get(seg_idx, ())
                uncertain_idx = real_data._SpanIndex(unknown_spans) if unknown_spans else None

                raw_preds = [(s, e, rule, is_prot) for s, e, c, rule, is_prot in preds_by_seg.get(seg_idx, ()) if c == cat]
                # Filter out predictions wholly inside UNKNOWN regions of AI releases (QR-02).
                filtered_preds = []
                unscored = 0
                for ps, pe, rule, is_prot in raw_preds:
                    if uncertain_idx is not None and uncertain_idx.covers(ps, pe):
                        unscored += 1
                        continue
                    filtered_preds.append((ps, pe, rule, is_prot))
                if unscored:
                    for st in (c_stat, l_stat):
                        st["unscored_in_unknown"] += unscored

                # Deduplicate predicted spans for scoring; track policy_unmasked separately.
                prot_pred_map: dict[tuple[int, int], str] = {}
                unmasked_spans: list[tuple[int, int]] = []
                for ps, pe, rule, is_prot in filtered_preds:
                    if is_prot:
                        prot_pred_map.setdefault((ps, pe), rule)
                    else:
                        unmasked_spans.append((ps, pe))

                pred = sorted(prot_pred_map.keys())
                pred_set = set(pred)
                pred_idx = real_data._SpanIndex(pred)
                any_prot_idx = real_data._SpanIndex((s, e) for s, e, _ in all_protected_by_seg.get(seg_idx, ()))
                unmasked_idx = real_data._SpanIndex(unmasked_spans) if unmasked_spans else None
                truth_idx = real_data._SpanIndex(truth)

                doc_gold += len(truth)
                matched_1to1, multi_pred, multi_gold = _greedy_one_to_one_overlaps(truth, pred)
                exact_hits = len(truth_set & pred_set)

                for st in (c_stat, l_stat):
                    st["gold"] += len(truth)
                    st["predicted"] += len(pred)
                    st["exact"] += exact_hits
                    st["matched_1to1"] += matched_1to1
                    st["multi_pred_on_gold"] += multi_pred
                    st["multi_gold_on_pred"] += multi_gold

                for s, e in truth:
                    overlap_hit = pred_idx.overlaps(s, e)
                    cover_hit = pred_idx.covers(s, e)
                    cover_any = any_prot_idx.covers(s, e)
                    if cover_hit:
                        doc_covered += 1
                    elif unmasked_idx is not None and unmasked_idx.covers(s, e):
                        for st in (c_stat, l_stat):
                            st["policy_unmasked"] += 1
                    for st in (c_stat, l_stat):
                        st["found"] += int(overlap_hit)
                        st["covered"] += int(cover_hit)
                        st["covered_any"] += int(cover_any)

                    surf = text[s:e].strip().casefold()
                    if len(surf) >= 3:
                        surface_covered[surf].append(cover_hit)

                    # Linking identity tracking for protected gold mentions.
                    if cover_hit:
                        eid = truth_map[(s, e)]
                        cluster_key = f"eid:{eid}" if eid else (f"surf:{surf}" if len(surf) >= 3 else None)
                        if cluster_key is not None:
                            cluster_protected_mentions[cluster_key] += 1
                            touching = [(ps, pe) for ps, pe in pred if ps < e and s < pe]
                            gold_here = [(gs, ge) for gs, ge, _ in raw_truth] + [
                                (us, ue) for us, ue, c, _ in doc["spans_by_seg"].get(seg_idx, ()) if c != cat]
                            for ps, pe in touching:
                                gid = groups.get((cat, text[ps:pe]))
                                if gid is not None:
                                    cluster_assigned_ids[cluster_key].add(gid)
                            clean = (len(touching) == 1 and touching[0][0] <= s and e <= touching[0][1]
                                     and sum(1 for gs, ge in set(gold_here)
                                             if gs < touching[0][1] and touching[0][0] < ge) == 1)
                            if clean and groups.get((cat, text[touching[0][0]:touching[0][1]])) is not None:
                                value = text[touching[0][0]:touching[0][1]]
                                cluster_clean_gids[cluster_key].add(groups[(cat, value)])
                                gid_values[groups[(cat, value)]].add(" ".join(value.casefold().split()))
                            else:
                                cluster_unclean.add(cluster_key)

                    # Anonymized error breakdown (counts only, QR-04)
                    if not cover_hit:
                        if cover_any:
                            errors[cat]["covered_by_other_category"] += 1
                        elif overlap_hit:
                            errors[cat]["partial_boundary_only"] += 1
                        else:
                            errors[cat]["complete_miss"] += 1
                            span_txt = text[s:e]
                            if span_txt.isupper() and any(ch.isalpha() for ch in span_txt):
                                errors[cat]["miss_all_caps"] += 1
                            if "." in span_txt and len(span_txt.split()) <= 3:
                                errors[cat]["miss_initial_or_abbrev"] += 1
                            if not KAZAKH_LETTERS.isdisjoint(text) and any("A" <= ch <= "Z" or "a" <= ch <= "z" for ch in span_txt):
                                errors[cat]["miss_mixed_kk_latin"] += 1
                            if len(text) > 900 and s > 600:
                                errors[cat]["miss_deep_in_long_segment"] += 1
                            if not any(ch.isupper() for ch in span_txt):
                                errors[cat]["miss_lowercase"] += 1

                for ps, pe in pred:
                    rule = prot_pred_map[(ps, pe)]
                    overlap_hit = truth_idx.overlaps(ps, pe)
                    for st in (c_stat, l_stat):
                        st["correct"] += int(overlap_hit)
                    if not overlap_hit:
                        errors[cat]["false_positive"] += 1
                        errors[cat][f"fp_rule:{rule}"] += 1
                    elif (ps, pe) not in truth_set:
                        errors[cat]["boundary_mismatch_on_hit"] += 1

            if doc_gold > 0:
                for st in (c_stat, l_stat):
                    st["docs_with_gold"] += 1
                    if doc_covered == doc_gold:
                        st["docs_zero_leak"] += 1

            for surf, hits in surface_covered.items():
                if len(hits) >= 2:
                    for st in (c_stat, l_stat):
                        st["repeat_groups"] += 1
                        if all(hits):
                            st["repeat_all_protected"] += 1
                        elif not any(hits):
                            st["repeat_all_missed"] += 1
                        else:
                            st["repeat_inconsistent"] += 1

            # Evaluate pseudonymization identity consistency for repeated protected entities in this document.
            gid_to_clusters: dict[int, set[str]] = defaultdict(set)
            for ckey, mcount in cluster_protected_mentions.items():
                assigned = cluster_assigned_ids.get(ckey, set())
                for gid in assigned:
                    gid_to_clusters[gid].add(ckey)
                if mcount >= 2 and assigned:
                    for ls in (linking_stats, linking_by_cat[cat]):
                        ls["entity_groups_evaluated"] += 1
                        ls["gold_entity_ids" if ckey.startswith("eid:") else "gold_surface_clusters"] += 1
                        if len(assigned) == 1:
                            ls["entity_groups_consistent_id"] += 1
                        else:
                            ls["entity_groups_over_split"] += 1
                            ls["over_split_boundary" if ckey in cluster_unclean else "over_split_linking"] += 1
            # Count over-merges only across distinct gold entity_ids (explicit gold coref) so
            # legitimate surface variants (e.g. "ТОО «А»" and "А") without gold entity_ids are not penalized.
            for gid, ckeys in gid_to_clusters.items():
                explicit_eids = [k for k in ckeys if k.startswith("eid:")]
                if len(explicit_eids) > 1:
                    clean_eids = sum(1 for k in explicit_eids if gid in cluster_clean_gids.get(k, ()))
                    linking_merges = max(clean_eids - 1, 0)
                    # One identical text found for different gold entities (a name split across lines,
                    # «Қазақстан Республикасы» of two ministries) gets one label by construction.
                    identical = linking_merges if len(gid_values.get(gid, ())) == 1 else 0
                    for ls in (linking_stats, linking_by_cat[cat]):
                        ls["distinct_entities_over_merged"] += len(explicit_eids) - 1
                        ls["over_merged_linking"] += linking_merges - identical
                        ls["over_merged_identical_value"] += identical
                        ls["over_merged_boundary"] += len(explicit_eids) - 1 - linking_merges

    elapsed = time.perf_counter() - started
    eval_groups = linking_stats["entity_groups_evaluated"]
    linking_summary = {
        "unique_surfaces": linking_stats["unique_surfaces"],
        "linked_entities": linking_stats["linked_entities"],
        "entity_groups_evaluated": eval_groups,
        "entity_groups_consistent_id": linking_stats["entity_groups_consistent_id"],
        "entity_groups_over_split": linking_stats["entity_groups_over_split"],
        "distinct_entities_over_merged": linking_stats["distinct_entities_over_merged"],
        "identity_consistency_rate": (
            round(linking_stats["entity_groups_consistent_id"] / eval_groups, 4) if eval_groups else None
        ),
    }

    def _rate(ls: Counter) -> dict:
        groups = ls["entity_groups_evaluated"]
        return {
            "entity_groups_evaluated": groups,
            "gold_entity_ids": ls["gold_entity_ids"],
            "gold_surface_clusters": ls["gold_surface_clusters"],
            "entity_groups_consistent_id": ls["entity_groups_consistent_id"],
            "entity_groups_over_split": ls["entity_groups_over_split"],
            "distinct_entities_over_merged": ls["distinct_entities_over_merged"],
            "over_split_linking": ls["over_split_linking"],
            "over_split_boundary": ls["over_split_boundary"],
            "over_merged_linking": ls["over_merged_linking"],
            "over_merged_boundary": ls["over_merged_boundary"],
            "over_merged_identical_value": ls["over_merged_identical_value"],
            "identity_consistency_rate": round(ls["entity_groups_consistent_id"] / groups, 4) if groups else None,
            # Consistency of the groups whose every mention was found well-bounded: the linker's own share.
            "linking_consistency_rate": (round(ls["entity_groups_consistent_id"] / (groups - ls["over_split_boundary"]), 4)
                                         if groups - ls["over_split_boundary"] else None),
            "identity_consistency_wilson95": _wilson_ci(ls["entity_groups_consistent_id"], groups),
        }

    linking_summary["by_category"] = {cat: _rate(linking_by_cat[cat]) for cat in ("PERSON", "ORGANIZATION")}

    return {
        "dataset": item["id"],
        "language": item.get("language"),
        "domain": item.get("domain"),
        "sha256": item["sha256"],
        "admissibility": admissibility,
        "parse": parse_meta,
        "stages_exercised": dict(STAGES_EXERCISED),
        "documents": len(docs),
        "total_chars": sum(d["chars"] for d in docs),
        "elapsed_seconds": round(elapsed, 2),
        "categories": {
            cat: _score_bucket(by_cat[cat], extraction_measured=False)
            for cat in ("PERSON", "ORGANIZATION")
            if by_cat[cat]["gold"] or by_cat[cat]["predicted"]
        },
        "by_length": {
            bname: {
                cat: _score_bucket(by_len[bname][cat], extraction_measured=False)
                for cat in ("PERSON", "ORGANIZATION")
                if by_len[bname][cat]["documents"]
            }
            for bname, _, _ in LENGTH_BUCKETS if bname in by_len
        },
        "error_classes": {cat: dict(sorted(errors[cat].items())) for cat in ("PERSON", "ORGANIZATION") if errors[cat]},
        "linking": linking_summary,
    }


def compare_receipts(
    current_results: list[dict],
    baseline_data: dict,
    *,
    allow_incompatible: bool = False,
) -> dict:
    """Validate baseline compatibility before computing comparative deltas."""
    reasons: list[str] = []
    b_contract = baseline_data.get("scoring_contract", "doc-quality.v1-legacy")
    if b_contract != SCORING_CONTRACT:
        reasons.append(f"scoring_contract_mismatch:{b_contract}!={SCORING_CONTRACT}")
    b_mode = baseline_data.get("evaluation_mode", "text_ir_diagnostic")
    if b_mode != EVALUATION_MODE:
        reasons.append(f"evaluation_mode_mismatch:{b_mode}!={EVALUATION_MODE}")

    baseline_map = {c["dataset"]: c for c in baseline_data.get("cohorts", ())}
    per_dataset: dict[str, dict] = {}
    for res in current_results:
        ds_id = res["dataset"]
        base_c = baseline_map.get(ds_id)
        if base_c is None:
            continue
        ds_reasons = list(reasons)
        if base_c.get("sha256") != res.get("sha256"):
            ds_reasons.append(f"dataset_sha256_mismatch:{base_c.get('sha256')}!={res.get('sha256')}")
        if base_c.get("documents") != res.get("documents"):
            ds_reasons.append(f"document_count_mismatch:{base_c.get('documents')}!={res.get('documents')}")
        for cat, m in res["categories"].items():
            bm = base_c.get("categories", {}).get(cat)
            if bm and bm.get("gold") != m.get("gold"):
                ds_reasons.append(f"gold_support_mismatch:{cat}:{bm.get('gold')}!={m.get('gold')}")

        compatible = not ds_reasons
        if not compatible and not allow_incompatible:
            per_dataset[ds_id] = {
                "compatible": False,
                "incompatible_reasons": ds_reasons,
                "deltas": None,
            }
            continue

        cat_deltas = {}
        for cat, m in res["categories"].items():
            bm = base_c.get("categories", {}).get(cat)
            if not bm:
                continue
            diff = {}
            for k in ("precision", "recall", "f1", "exact_f1", "protected_fully", "document_leakage_rate", "repeat_protection_consistency"):
                if m.get(k) is not None and bm.get(k) is not None:
                    diff[k] = round(m[k] - bm[k], 4)
            if m.get("residual_mentions") is not None and bm.get("residual_mentions") is not None:
                diff["residual_mentions"] = m["residual_mentions"] - bm["residual_mentions"]
            cat_deltas[cat] = diff
        per_dataset[ds_id] = {
            "compatible": compatible,
            "incompatible_reasons": ds_reasons,
            "deltas": cat_deltas,
        }

    return {
        "compatible": all(entry["compatible"] for entry in per_dataset.values()) if per_dataset else (not reasons),
        "baseline_scoring_contract": b_contract,
        "current_scoring_contract": SCORING_CONTRACT,
        "datasets": per_dataset,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Document-level length-stratified quality evaluation (QR-05)")
    parser.add_argument("--datasets", nargs="+", default=list(DEFAULT_COHORTS))
    parser.add_argument("--part", default=None, help="explicit split part for split datasets (e.g. reported_before)")
    parser.add_argument("--allow-diagnostic-training", action="store_true", help="allow scoring a training split as diagnostic only")
    parser.add_argument("--output", type=Path, default=None)
    parser.add_argument("--kk-org", type=Path, help="diagnostic Kazakh ORGANIZATION replacement only")
    parser.add_argument("--kk-union", action="store_true", help="retain shipped Kazakh ORGANIZATION alongside candidate")
    parser.add_argument("--kk-threshold", type=float, default=0.70)
    parser.add_argument("--compare", type=Path, default=None, help="baseline doc_quality.py JSON receipt to diff against")
    parser.add_argument("--allow-incompatible-compare", action="store_true", help="compute deltas even when baseline contract differs (still flagged incompatible)")
    args = parser.parse_args(argv)

    registry = {d["id"]: d for d in real_data.load_registry()["datasets"]}
    storage_root = resolve_storage_root(None, repo_root=ROOT)
    storage = CloudStorage(storage_root) if (storage_root and Path(storage_root).is_dir()) else None
    digests = _active_model_digests()
    if args.kk_union and not args.kk_org:
        parser.error("--kk-union requires --kk-org")
    if args.kk_org:
        from privacyguard.detection_ner import MODEL_LABELS, MODEL_SCOPE, OnnxNerModel, model_digest

        if not 0 <= args.kk_threshold <= 1:
            parser.error("invalid Kazakh threshold")
        origin = provenance.require_parent_integrity(args.kk_org, allow_research=False)
        lineage = provenance.require_deployable(origin)
        key = "ner-kk-additional" if args.kk_union else "ner-kk"
        digests[key] = model_digest(args.kk_org)
        candidate = OnnxNerModel(args.kk_org, digests[key], labels=MODEL_LABELS,
                                 scope=MODEL_SCOPE, threshold=args.kk_threshold)
        if args.kk_union:
            from privacyguard.detection_ner import RoutedNerModel, packaged_model

            person, org = packaged_model()
            lineup = person, RoutedNerModel("ORGANIZATION", (*org._models, candidate))
        else:
            lineup = real_data.packaged_lineup(
                '{"kazakh":"candidate","cyrillic":"ner-org","latin":"ner-org"}', 0.90, candidate)
        engine = PolicyEngine(Detector(ner_model=lineup))
    else:
        engine = PolicyEngine(Detector())

    results = []
    for ds_id in args.datasets:
        item = registry.get(ds_id)
        if item is None:
            raise SystemExit(f"unknown dataset: {ds_id}")
        data = real_data.fetch(item, None, storage=storage)
        res = evaluate_cohort(
            item, data, engine, part=args.part, allow_diagnostic_training=args.allow_diagnostic_training
        )
        results.append(res)
        adm = res["admissibility"]
        if args.kk_org:
            adm["text_level_independent_allowed"] = False
            adm["disqualifications"].append("candidate_diagnostic_only")
            adm["packaged_baseline_exposure"] = adm.pop("exposure")
            adm["candidate_exposure"] = lineage["exposure"]
        print(
            f"=== {ds_id} ({adm['evidence_class']}, role={adm['dataset_role']}, {res['language']}, "
            f"{res['documents']} docs, {res['elapsed_seconds']}s, text_indep={adm['text_level_independent_allowed']}) ==="
        )
        for cat, m in res["categories"].items():
            print(
                f"  {cat:12s}: P={m['precision']} R={m['recall']} F1={m['f1']} 1to1F1={m['one_to_one_f1']} "
                f"exF1={m['exact_f1']} full={m['protected_fully']} docLeak={m['document_leakage_rate']} "
                f"resid={m['residual_mentions']} fp/1k={m['fp_per_1k_words']} "
                f"repProt={m['repeat_protection_consistency']} repMiss={m['repeat_all_missed_rate']}"
            )
        lnk = res["linking"]
        print(
            f"  linking     : surfaces={lnk['unique_surfaces']} entities={lnk['linked_entities']} "
            f"evalGroups={lnk['entity_groups_evaluated']} consistent={lnk['identity_consistency_rate']} "
            f"overSplit={lnk['entity_groups_over_split']} overMerge={lnk['distinct_entities_over_merged']}"
        )

    comparison = None
    if args.compare:
        if not args.compare.is_file():
            raise SystemExit(f"baseline receipt not found: {args.compare}")
        bdata = json.loads(args.compare.read_text(encoding="utf-8"))
        comparison = compare_receipts(results, bdata, allow_incompatible=args.allow_incompatible_compare)
        comparison["baseline_file"] = args.compare.name
        if not comparison["compatible"]:
            print(f"[WARN] Baseline comparison incompatible ({args.compare.name}): see receipt vs_baseline")

    receipt = {
        "tool": "evaluation/doc_quality.py",
        "scoring_contract": SCORING_CONTRACT,
        "evaluation_mode": EVALUATION_MODE,
        "stages_exercised": dict(STAGES_EXERCISED),
        "version": __version__,
        "policy": POLICY_VERSION,
        "rule_inventory_sha256": real_data.rule_inventory(),
        "protected_partitions_fingerprint": provenance.protected_partitions_fingerprint(),
        "leakage_scan_version": provenance.LEAKAGE_POLICY["scan_version"],
        "active_model_digests": digests,
        **({"diagnostic_kk_org_threshold": args.kk_threshold} if args.kk_org else {}),
        "git": real_data.git_state(),
        "python": platform.python_version(),
        "platform": platform.platform(),
        "cohorts": results,
    }
    if comparison is not None:
        receipt["vs_baseline"] = comparison
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(receipt, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        print(f"Wrote receipt to {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
