"""Document-level, length-stratified recognition quality evaluation (QR-05, QR-11).

Evaluates PrivacyGuard's full document pipeline (`analyze_document` + `_propagate_document_repeats`
+ `linking.link`) across admitted real-world document cohorts covering Kazakh, Russian, English,
and mixed-language legal, contract, corporate correspondence, and administrative documents.

Outputs aggregate counts, Wilson 95% intervals, document-length strata, and anonymized error
class breakdowns (no dataset text or mention surfaces ever enter committed receipts, QR-04).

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
from privacyguard.detection_ner import KAZAKH_LETTERS, MAX_TOKENS  # noqa: E402
from privacyguard.document_ir import (  # noqa: E402
    CoverageReport, DocumentElement, DocumentFormat, DocumentIR, InventoryItem, Locator, ValueKind,
)
from privacyguard.ingestion import analyze_document  # noqa: E402
from privacyguard.linking import link  # noqa: E402
from privacyguard.policies import POLICY_VERSION, PolicyEngine, Profile  # noqa: E402
from privacyguard.segments import Segment  # noqa: E402
from privacyguard.storage import CloudStorage, resolve_storage_root  # noqa: E402

import real_data  # noqa: E402


DEFAULT_COHORTS = (
    "cuad-contracts-r2-confirm-20261214",
    "enron-correspondence-r2-confirm-20261214",
    "cap-us-court-r2-confirm-20261214",
    "kk-adilet-r2-20261204",
    "ru-admin-reselect-20261202",
    "ru-multidomain-e1ai-heldout-20261209",
)

LENGTH_BUCKETS = (
    ("short_<1.5k", 0, 1500),
    ("medium_1.5k_5k", 1500, 5000),
    ("long_5k_20k", 5000, 20000),
    ("very_long_>=20k", 20000, 10**9),
)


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


def _load_documents(item: dict, data: bytes) -> list[dict]:
    """Load documents using real_data.PARSERS so every registered format works identically."""
    docs = []
    parsed = list(real_data.PARSERS[item["format"]](data))
    for idx, entry in enumerate(parsed):
        if hasattr(entry, "segments") and hasattr(entry, "mentions"):
            segments = [s.text if hasattr(s, "text") else str(s) for s in entry.segments]
            spans_by_seg: dict[int, list[tuple[int, int, str]]] = defaultdict(list)
            for m in entry.mentions:
                if isinstance(m, (tuple, list)):
                    seg_i, s, e, cat = int(m[0]), int(m[1]), int(m[2]), str(m[3])
                else:
                    seg_i, s, e, cat = int(m.segment), int(m.start), int(m.end), str(m.category)
                if cat in ("PERSON", "ORGANIZATION"):
                    spans_by_seg[seg_i].append((s, e, cat))
            docs.append({
                "document_id": getattr(entry, "document_id", f"doc-{idx}"),
                "domain": getattr(entry, "domain", item.get("domain", "unknown")),
                "segments": segments,
                "spans_by_seg": spans_by_seg,
                "chars": sum(len(s) for s in segments),
                "words": sum(len(s.split()) for s in segments),
            })
        elif hasattr(entry, "text") and hasattr(entry, "spans"):
            text = entry.text
            spans = [(int(s), int(e), str(lbl)) for s, e, lbl in entry.spans if lbl in ("PERSON", "ORGANIZATION")]
            docs.append({
                "document_id": f"{item['id']}-{idx}",
                "domain": item.get("domain", "unknown"),
                "segments": [text],
                "spans_by_seg": {0: spans},
                "chars": len(text),
                "words": len(text.split()),
            })
    return docs


def _wilson_ci(successes: int, total: int, z: float = 1.959963984540054) -> list[float] | None:
    """Wilson 95% confidence interval [low, high] for a binomial proportion (QR-05)."""
    if total <= 0:
        return None
    p = successes / total
    denom = 1.0 + z * z / total
    center = (p + z * z / (2.0 * total)) / denom
    half = (z * math.sqrt((p * (1.0 - p) + z * z / (4.0 * total)) / total)) / denom
    return [round(max(0.0, center - half), 4), round(min(1.0, center + half), 4)]


def _score_bucket(stats: Counter) -> dict:
    gold = stats["gold"]
    pred = stats["predicted"]
    found = stats["found"]
    covered = stats["covered"]
    exact = stats["exact"]
    correct = stats["correct"]
    p = correct / pred if pred else None
    r = found / gold if gold else None
    f1 = (2 * p * r / (p + r)) if (p is not None and r is not None and p + r) else (0.0 if (p is not None and r is not None) else None)
    ep = exact / pred if pred else None
    er = exact / gold if gold else None
    ef1 = (2 * ep * er / (ep + er)) if (ep is not None and er is not None and ep + er) else (0.0 if (ep is not None and er is not None) else None)
    docs_with_gold = stats["docs_with_gold"]
    docs_zero_leak = stats["docs_zero_leak"]
    words = stats["words"]
    repeat_groups = stats["repeat_groups"]
    repeat_consistent = stats["repeat_consistent"]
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
        "exact_precision": round(ep, 4) if ep is not None else None,
        "exact_recall": round(er, 4) if er is not None else None,
        "exact_f1": round(ef1, 4) if ef1 is not None else None,
        "protected_fully": round(covered / gold, 4) if gold else None,
        "protected_fully_ci95": _wilson_ci(covered, gold),
        "document_leakage_rate": round(docs_leaking / docs_with_gold, 4) if docs_with_gold else None,
        "document_leakage_ci95": _wilson_ci(docs_leaking, docs_with_gold),
        "residual_mentions": gold - covered,
        "fp_per_1k_words": round((pred - correct) * 1000.0 / words, 2) if words else None,
        "repeat_groups": repeat_groups,
        "repeat_consistency": round(repeat_consistent / repeat_groups, 4) if repeat_groups else None,
        "stage_breakdown": {
            "extraction_failures": stats["extraction_failures"],
            "recognition_misses": gold - found,
            "boundary_under_coverage": found - covered,
            "policy_unmasked": stats["policy_unmasked"],
        },
    }


def evaluate_cohort(item: dict, data: bytes, engine: PolicyEngine) -> dict:
    docs = _load_documents(item, data)
    by_cat: dict[str, Counter] = defaultdict(Counter)
    by_len: dict[str, dict[str, Counter]] = defaultdict(lambda: defaultdict(Counter))
    errors: dict[str, Counter] = defaultdict(Counter)
    linking_stats = Counter()
    started = time.perf_counter()

    for doc in docs:
        ir = _build_document_ir(doc["document_id"], doc["segments"])
        analysis = analyze_document(ir, access_granted=True, profile=Profile.FINANCIAL_ANALYSIS, engine=engine)
        bucket = _length_bucket(doc["chars"])

        # Collect predicted (seg_idx, start, end, category, rule_id)
        preds_by_seg: dict[int, list[tuple[int, int, str, str]]] = defaultdict(list)
        all_linked_pairs: list[tuple[str, str]] = []
        for seg_idx, (element, (_, decision)) in enumerate(zip(ir.elements, analysis.decisions, strict=True)):
            text = element.segment.text
            for sp in decision.spans:
                f = sp.finding
                if f.entity_type in ("PERSON", "ORGANIZATION"):
                    preds_by_seg[seg_idx].append((f.start, f.end, f.entity_type, f.rule_id))
                    all_linked_pairs.append((f.entity_type, text[f.start:f.end]))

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

            for seg_idx, text in enumerate(doc["segments"]):
                truth = [(s, e) for s, e, c in doc["spans_by_seg"].get(seg_idx, ()) if c == cat]
                pred = [(s, e, rule) for s, e, c, rule in preds_by_seg.get(seg_idx, ()) if c == cat]
                doc_gold += len(truth)

                for st in (c_stat, l_stat):
                    st["gold"] += len(truth)
                    st["predicted"] += len(pred)

                truth_set = set(truth)
                for s, e in truth:
                    exact_hit = any(ps == s and pe == e for ps, pe, _ in pred)
                    overlap_hit = any(ps < e and s < pe for ps, pe, _ in pred)
                    cover_hit = any(ps <= s and e <= pe for ps, pe, _ in pred)
                    if cover_hit:
                        doc_covered += 1
                    for st in (c_stat, l_stat):
                        st["exact"] += int(exact_hit)
                        st["found"] += int(overlap_hit)
                        st["covered"] += int(cover_hit)
                    surf = text[s:e].strip().casefold()
                    if len(surf) >= 3:
                        surface_covered[surf].append(cover_hit)

                    # Anonymized error breakdown (counts only, QR-04)
                    if not cover_hit:
                        if overlap_hit:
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

                for ps, pe, rule in pred:
                    overlap_hit = any(ps < e and s < pe for s, e in truth)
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
                        if all(hits) or not any(hits):
                            st["repeat_consistent"] += 1

    elapsed = time.perf_counter() - started
    return {
        "dataset": item["id"],
        "language": item.get("language"),
        "domain": item.get("domain"),
        "evidence_class": _evidence_class(item),
        "sha256": item["sha256"],
        "documents": len(docs),
        "total_chars": sum(d["chars"] for d in docs),
        "elapsed_seconds": round(elapsed, 2),
        "categories": {cat: _score_bucket(by_cat[cat]) for cat in ("PERSON", "ORGANIZATION") if by_cat[cat]["gold"] or by_cat[cat]["predicted"]},
        "by_length": {
            bname: {cat: _score_bucket(by_len[bname][cat]) for cat in ("PERSON", "ORGANIZATION") if by_len[bname][cat]["documents"]}
            for bname, _, _ in LENGTH_BUCKETS if bname in by_len
        },
        "error_classes": {cat: dict(sorted(errors[cat].items())) for cat in ("PERSON", "ORGANIZATION") if errors[cat]},
        "linking": dict(linking_stats),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Document-level length-stratified quality evaluation (QR-05)")
    parser.add_argument("--datasets", nargs="+", default=list(DEFAULT_COHORTS))
    parser.add_argument("--output", type=Path, default=None)
    parser.add_argument("--compare", type=Path, default=None, help="baseline doc_quality.py JSON receipt to diff against")
    args = parser.parse_args()

    registry = {d["id"]: d for d in real_data.load_registry()["datasets"]}
    storage_root = resolve_storage_root(None, repo_root=ROOT)
    storage = CloudStorage(storage_root) if (storage_root and Path(storage_root).is_dir()) else None
    engine = PolicyEngine(Detector())

    baseline_map = {}
    if args.compare and args.compare.is_file():
        bdata = json.loads(args.compare.read_text(encoding="utf-8"))
        for c in bdata.get("cohorts", []):
            baseline_map[c["dataset"]] = c

    results = []
    comparisons = {}
    for ds_id in args.datasets:
        item = registry.get(ds_id)
        if item is None:
            raise SystemExit(f"unknown dataset: {ds_id}")
        data = real_data.fetch(item, None, storage=storage)
        res = evaluate_cohort(item, data, engine)
        results.append(res)
        print(f"=== {ds_id} ({res['evidence_class']}, {res['language']}, {res['documents']} docs, {res['elapsed_seconds']}s) ===")
        base_c = baseline_map.get(ds_id)
        if base_c:
            comparisons[ds_id] = {}
        for cat, m in res["categories"].items():
            delta_str = ""
            if base_c and cat in base_c.get("categories", {}):
                bm = base_c["categories"][cat]
                diff = {}
                for k in ("precision", "recall", "f1", "protected_fully", "document_leakage_rate", "repeat_consistency"):
                    if m.get(k) is not None and bm.get(k) is not None:
                        diff[k] = round(m[k] - bm[k], 4)
                if m.get("residual_mentions") is not None and bm.get("residual_mentions") is not None:
                    diff["residual_mentions"] = m["residual_mentions"] - bm["residual_mentions"]
                comparisons[ds_id][cat] = diff
                delta_str = (
                    f" | ΔF1={diff.get('f1', 0):+.4f} Δfull={diff.get('protected_fully', 0):+.4f} "
                    f"Δleak={diff.get('document_leakage_rate', 0):+.4f} Δresid={diff.get('residual_mentions', 0):+d}"
                )
            print(f"  {cat:12s}: P={m['precision']} R={m['recall']} F1={m['f1']} exF1={m['exact_f1']} full={m['protected_fully']} docLeak={m['document_leakage_rate']} resid={m['residual_mentions']} fp/1k={m['fp_per_1k_words']} repCons={m['repeat_consistency']}{delta_str}")

    receipt = {
        "tool": "evaluation/doc_quality.py",
        "version": __version__,
        "policy": POLICY_VERSION,
        "rule_inventory_sha256": real_data.rule_inventory(),
        "git": real_data.git_state(),
        "python": platform.python_version(),
        "platform": platform.platform(),
        "cohorts": results,
    }
    if comparisons:
        receipt["vs_baseline"] = {"baseline_file": str(args.compare.name), "deltas": comparisons}
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(receipt, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        print(f"Wrote receipt to {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
