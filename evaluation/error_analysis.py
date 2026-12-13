"""Development error analysis of the whole detector (QR-13): aggregate counts only, no text.

    python evaluation/error_analysis.py --corpus DIR --output FILE [--ner none|packaged|MODEL_DIR]
        [--ner-scope kazakh|cyrillic|all] [--ner-labels JSON]  # QR-13 cloud runtime

Reads the prepared development corpus of `train_ner.py prepare` (development.jsonl, with the
auxiliary LOCATION mentions) and its training corpus (training.jsonl, for seen versus unseen
surfaces), runs the integrated detector in mixed language mode on every development line, and
counts per dataset, language, domain, mixed-script subset and category:
- gold mentions: exact, overlap only (boundary: prediction wider, narrower or shifted), covered
  by another category (type confusion), missed; each split by seen or unseen surface in training;
- predictions without a same-category gold mention: on a gold mention of another category
  (type confusion, including LOCATION), or on no gold mention, by finding family (rules, ner);
- organization mention shapes by boundary outcome and false prediction source;
- shape of missed mentions and line-length bins of misses.
Development parts only: never run on a test part.
"""

import argparse
import json
import platform
import re
import sys
from bisect import bisect_right
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "evaluation"))
sys.path.insert(0, str(ROOT / "src"))

import ai_annotation as ai  # noqa: E402
import annotation  # noqa: E402
import real_data  # noqa: E402
import provenance  # noqa: E402
from person_diagnostics import classify_person_shape  # noqa: E402
from data_audit import _shape  # noqa: E402
from privacyguard.detection import Detector  # noqa: E402
from privacyguard.detection_ner import MODEL_LABELS, MODEL_SCOPE, NerModel, glue_view, model_digest  # noqa: E402
from privacyguard.segments import Segment  # noqa: E402

TARGETS = ("PERSON", "ORGANIZATION")
LENGTHS = ((0, 50), (50, 150), (150, 400), (400, 10**9))
RU_SURNAME_ENDINGS = ("ского", "скому", "ской", "ским", "овых", "евых", "иных", "овому", "евому",
                      "ову", "еву", "ину", "овым", "евым", "иным", "ова", "ева", "ина", "ский",
                      "ская", "ов", "ев", "ин")
_RU_LEGAL_FORM = re.compile(
    r"(?<!\w)(?:ПАО|ОАО|ЗАО|АО|ООО|НАО|ФГУП|ФГБУ|ФГУ|ФКУ|ГУП|МУП|ГБУ|ГКУ|МБУ|АНО|НКО|ТОО|ОДО)\b", re.IGNORECASE)
_EN_LEGAL_FORM = re.compile(
    r"\b(?:Inc\.?|Ltd\.?|L\.?L\.?C\.?|L\.?L\.?P\.?|P\.?L\.?C\.?|Corp\.?|Corporation|Limited)$",
    re.IGNORECASE)
_LATIN = re.compile(r"[A-Za-z]")
_CYRILLIC = re.compile(r"[\u0400-\u04ff]")
_RU_STATE_BODY = re.compile(
    r"\b(?:министерств|правительств|федеральн\w+\s+(?:служб|агентств|собрани|орган)|"
    r"государственн\w+\s+(?:дум|комитет|инспекц|корпорац)|совет\w*\s+федерац|"
    r"верховн\w+\s+суд|конституционн\w+\s+суд|высш\w+\s+арбитражн|прокуратур|"
    r"администрац\w+\s+президент|комисси|комитет|департамент|управлени|инспекц|банк\w*\s+россии|центральн\w+\s+банк)",
    re.IGNORECASE)


def _admin_shape(text: str, category: str) -> str:
    """Content-free mention shape tailored to Russian administrative documents."""
    if category == "ORGANIZATION":
        if _RU_LEGAL_FORM.search(text) or _EN_LEGAL_FORM.search(text):
            return "legal-form-quoted" if any(c in text for c in "«»\"") else "legal-form-unquoted"
        if _RU_STATE_BODY.search(text):
            return "state-body"
    return ai.shape(text)


def _detector(ner: str, scope: str | None, labels: dict,
              threshold: float | dict[str, float] | None = None,
              beside_packaged: bool = False, replace_kazakh: bool = False) -> tuple[Detector, dict]:
    if ner == "none":
        return Detector(ner_model=None), {"model": "none"}
    if ner == "packaged":
        return Detector(), {"model": "packaged"}
    path = Path(ner)
    digest = model_digest(path)
    if (path / "model.onnx").is_file():
        from onnx_ner import OnnxNerModel

        model = OnnxNerModel(path, digest, labels=labels, scope=scope or MODEL_SCOPE, threshold=threshold)
    else:
        model = NerModel(path, digest, labels=labels, scope=scope or MODEL_SCOPE)
    if replace_kazakh:
        models = real_data.replace_kazakh(model)
    elif beside_packaged:
        models = real_data.beside_packaged_models(model)
    else:
        models = model
    return Detector(ner_model=models), {
        "model": path.name, "sha256": digest, "scope": scope, "labels": labels, "threshold": threshold,
        "beside_packaged": beside_packaged, "replace_kazakh": replace_kazakh,
    }


def _boundary(gold: tuple[int, int], predicted: list[tuple[int, int]]) -> str:
    start, end = gold
    for ps, pe in predicted:
        if ps <= start and end <= pe:
            return "prediction_wider"
        if start <= ps and pe <= end:
            return "prediction_narrower"
    return "prediction_shifted"


def analyze(corpus: Path, detector: Detector, *, include_partial=False) -> dict:
    seen = set()
    parts = ["training", "auxiliary"] if include_partial else ["training"]
    for part in parts:
        with open(corpus / f"{part}.jsonl", encoding="utf-8") as handle:
            for line in handle:
                row = json.loads(line)
                if part == "auxiliary" and row["annotation"]["coverage"] != "partial":
                    continue
                seen.update((real_data.normalized(row["text"][s:e]), label) for s, e, label in row["spans"])
    groups: dict[str, dict[str, Counter]] = defaultdict(lambda: defaultdict(Counter))
    with open(corpus / "development.jsonl", encoding="utf-8") as handle:
        rows = [json.loads(line) for line in handle]
    for row in rows:
        text, spans = row["text"], [tuple(span) for span in row["spans"]]
        findings = detector.detect(Segment("dev", text), language="mixed")
        length = next(f"{low}-{high}" if high < 10**9 else f"{low}+" for low, high in LENGTHS if low <= len(text) < high)
        keys = [f"dataset:{row['dataset']}", f"language:{row['language']}"]
        if row.get("domain"):
            keys.append(f"domain:{row['language']}:{row['domain']}")
        if _LATIN.search(text) and _CYRILLIC.search(text):
            keys.append(f"mixed-script:{row['language']}")
        if glue_view(text)[1] is not None:
            keys.append(f"unglue-trigger:{row['language']}")
        for key in keys:
            for target in TARGETS:
                counts = groups[key][target]
                truth = [(s, e) for s, e, label in spans if label == target]
                predicted = [(f.start, f.end) for f in findings if f.entity_type == target]
                for s, e in truth:
                    normalized = real_data.normalized(text[s:e])
                    surface = "seen" if (normalized, target) in seen else "unseen"
                    counts[f"gold_{surface}"] += 1
                    touching = [(ps, pe) for ps, pe in predicted if ps < e and s < pe]
                    covering = any(f.start <= s and e <= f.end for f in findings)
                    if covering:
                        counts[f"covered_{surface}"] += 1
                    if target == "PERSON":
                        shape = classify_person_shape(text[s:e])
                        counts[f"person_shape_{shape}_gold"] += 1
                        counts[f"person_shape_{shape}_covered"] += covering
                        counts[f"person_shape_{shape}_exact"] += (s, e) in predicted
                    if target == "ORGANIZATION":
                        shape = _admin_shape(text[s:e], target)
                        result = ("exact" if (s, e) in predicted else
                                  _boundary((s, e), touching) if touching else "no_overlap")
                        counts[f"organization_shape_{shape}_gold"] += 1
                        counts[f"organization_shape_{shape}_{result}"] += 1
                    if (s, e) in predicted:
                        counts[f"exact_{surface}"] += 1
                    elif touching:
                        counts[f"overlap_{surface}"] += 1
                        counts[f"boundary_{_boundary((s, e), touching)}"] += 1
                    elif covering:
                        counts[f"other_category_{surface}"] += 1
                    else:
                        counts[f"missed_{surface}"] += 1
                        counts[f"missed_shape_{_shape(text[s:e])}"] += 1
                        counts[f"missed_line_{length}"] += 1
                    if row["language"] == "ru" and target == "PERSON":
                        final_token = normalized.rsplit(maxsplit=1)[-1] if normalized else ""
                        ending = next((end for end in RU_SURNAME_ENDINGS
                                       if len(final_token) > len(end) + 1 and final_token.endswith(end)), "other")
                        counts[f"gold_final_token_ending_{ending}"] += 1
                        if not touching:
                            counts[f"missed_final_token_ending_{ending}"] += 1
                for f in findings:
                    if f.entity_type != target or any(f.start < e and s < f.end for s, e in truth):
                        continue
                    counts["predicted_false"] += 1
                    family = "ner" if f.rule_id.startswith("ner.") else "rules"
                    if target == "PERSON":
                        counts[f"person_shape_{classify_person_shape(text[f.start:f.end])}_false_{family}"] += 1
                    other = {label for s, e, label in spans if f.start < e and s < f.end}
                    counts[f"false_{family}_on_{'+'.join(sorted(other)) or 'nothing'}"] += 1
                    if target == "ORGANIZATION":
                        shape = _admin_shape(text[f.start:f.end], target)
                        counts[f"organization_shape_{shape}_false_{family}"] += 1
                counts["predicted"] += len(predicted)
    return {key: {target: dict(sorted(counts.items())) for target, counts in by_target.items()}
            for key, by_target in sorted(groups.items())}


def analyze_documents(release_path: Path, detector: Detector, *, release_format: str = annotation.AI_FORMAT,
                      records_path: Path | None = None, dataset_key: str = "cohort",
                      family_weights: dict[str, int] | None = None) -> dict:
    """Content-free error analysis on a document release (human_documents_v1 or ai_documents_v1).

    Separates detector misses, application-path protection failures (with D-25 propagation),
    boundary errors, false positives, repeated-entity behavior, per-family breakdowns, and
    (when `records_path` is provided) stratification by AI annotation provenance vs extractor
    agreement. Emits aggregate counts only (zero document text, QR-04).
    """
    from privacyguard.policies import PolicyEngine

    data = release_path.read_bytes()
    documents = annotation.release_rows(data, release_format)
    document_count = 0
    records = json.loads(records_path.read_text(encoding="utf-8")) if records_path else None
    engine = PolicyEngine(detector)

    overall: dict[str, Counter] = {t: Counter() for t in TARGETS}
    by_family: dict[str, dict[str, Counter]] = defaultdict(lambda: {t: Counter() for t in TARGETS})
    doc_stats: dict[str, Counter] = defaultdict(Counter)
    by_source: dict[str, dict[str, Counter]] = {t: defaultdict(Counter) for t in TARGETS}
    fp_by_extractor_votes: dict[str, Counter] = {t: Counter() for t in TARGETS}
    repeat_stats: dict[str, Counter] = {"detector": Counter(), "document": Counter()}

    for idx, doc in enumerate(documents):
        document_count += 1
        text, spans = doc
        fam = doc.domain
        doc_key = f"{dataset_key}|{idx}"
        # Map global offsets back to segment-local tuples for provenance lookup.
        seg_offsets = []
        pos = 0
        for seg in doc.segments:
            seg_offsets.append(pos)
            pos += len(seg.text) + 1
        local_of = {(seg_offsets[i] + s, seg_offsets[i] + e, c): (i, s, e, c)
                    for i, s, e, c, _ in doc.mentions}
        src_map = {}
        extractor_sets = []
        if records is not None:
            for row in records.get("sources", {}).get(doc_key, ()):
                src_map[(row[0], row[1], row[2], row[3])] = row[4]
            for pass_map in records.get("passes", {}).values():
                extractor_sets.append({tuple(m) for m in pass_map.get(doc_key, ())})

        rep_dummy = Counter()
        outcome = Counter()
        det_findings, pipe_findings = real_data.paired_findings(
            doc, text, engine, detector, "mixed", rep_dummy, outcome)

        gold = [(s, e, c) for s, e, c in spans if c in TARGETS]
        unknown = real_data._SpanIndex((s, e) for s, e, c in spans if c == annotation.UNKNOWN)
        pipe_findings = [f for f in pipe_findings if not unknown.covers(f.start, f.end)]
        detected = real_data._SpanIndex((f.start, f.end) for f in det_findings)
        protected = real_data._SpanIndex((f.start, f.end) for f in pipe_findings)
        det_miss = [(s, e) for s, e, _ in gold if not detected.covers(s, e)]
        det_untouched = [(s, e) for s, e in det_miss if not detected.overlaps(s, e)]
        pipe_open = [(s, e) for s, e, _ in gold if not protected.covers(s, e)]
        for bucket in ("overall", fam):
            dc = doc_stats[bucket]
            dc["documents"] += 1
            dc["documents_blocked"] += outcome["documents_blocked"]
            dc["elements_blocked"] += outcome["elements_blocked"]
            dc["repeat_propagation_spans"] += outcome["spans_from_repeat_propagation"]
            if gold:
                dc["documents_with_gold"] += 1
                dc["documents_with_detection_miss"] += bool(det_miss)
                dc["documents_with_completely_missed_entity"] += bool(det_untouched)
                dc["documents_with_open_mention"] += bool(pipe_open)
                dc["documents_fully_protected"] += not pipe_open
                dc["mentions_gold"] += len(gold)
                dc["mentions_not_fully_detected"] += len(det_miss)
                dc["mentions_completely_missed"] += len(det_untouched)
                dc["mentions_detected_but_left_open"] += len(set(pipe_open) - set(det_miss))
                dc["mentions_open_after_protection"] += len(pipe_open)
                dc["mentions_rescued_by_propagation"] += len(set(det_miss) - set(pipe_open))

        # Repeated PERSON (by entity link) & repeated ORGANIZATION (by normalized surface)
        for mode_name, index in (("detector", detected), ("document", protected)):
            rc = repeat_stats[mode_name]
            person_groups = defaultdict(list)
            org_groups = defaultdict(list)
            for i, s, e, c, ent in doc.mentions:
                gs, ge = seg_offsets[i] + s, seg_offsets[i] + e
                covered = index.covers(gs, ge)
                if c == "PERSON" and ent is not None:
                    person_groups[ent].append((i, covered))
                elif c == "ORGANIZATION":
                    org_groups[real_data.normalized(doc.segments[i].text[s:e])].append((i, covered))
            for items in person_groups.values():
                if len(items) > 1:
                    rc["person_repeated_groups"] += 1
                    rc["person_cross_segment_groups"] += len({i for i, _ in items}) > 1
                    flags = [ok for _, ok in items]
                    rc["person_groups_all_protected"] += all(flags)
                    rc["person_groups_partly_protected"] += any(flags) and not all(flags)
                    rc["person_groups_all_missed"] += not any(flags)
            for items in org_groups.values():
                if len(items) > 1:
                    rc["org_repeated_groups"] += 1
                    flags = [ok for _, ok in items]
                    rc["org_groups_all_protected"] += all(flags)
                    rc["org_groups_partly_protected"] += any(flags) and not all(flags)
                    rc["org_groups_all_missed"] += not any(flags)

        # Detailed span error analysis on the application document pipeline
        for target in TARGETS:
            truth = [(s, e) for s, e, c in gold if c == target]
            reference = real_data._SpanIndex(truth)
            pred_pipe = [f for f in pipe_findings if f.entity_type == target]
            pred_spans = {(f.start, f.end) for f in pred_pipe}
            for s, e in truth:
                surface = text[s:e]
                sh = _admin_shape(surface, target)
                touching = [(ps, pe) for ps, pe in pred_spans if ps < e and s < pe]
                covered_any = protected.covers(s, e)
                src = src_map.get(local_of.get((s, e, target)), "untracked")
                sc = by_source[target][src]
                sc["gold"] += 1
                sc["protected_fully"] += covered_any
                for counts in (overall[target], by_family[fam][target]):
                    counts["gold"] += 1
                    counts["protected_fully"] += covered_any
                    if (s, e) in pred_spans:
                        counts["exact"] += 1
                    elif touching:
                        counts["overlap_only"] += 1
                        counts[f"boundary_{_boundary((s, e), touching)}"] += 1
                    elif covered_any:
                        counts["other_category"] += 1
                    else:
                        counts["completely_missed"] += 1
                        counts[f"missed_shape_{sh}"] += 1
                if (s, e) in pred_spans:
                    sc["exact"] += 1
                elif touching:
                    sc["overlap_only"] += 1
                elif covered_any:
                    sc["other_category"] += 1
                else:
                    sc["completely_missed"] += 1

            for f in pred_pipe:
                if reference.overlaps(f.start, f.end):
                    continue
                rule_fam = f.rule_id
                other = {c for s, e, c in gold if f.start < e and s < f.end}
                sh = _admin_shape(text[f.start:f.end], target)
                for counts in (overall[target], by_family[fam][target]):
                    counts["false_positives"] += 1
                    counts[f"fp_rule_{rule_fam}"] += 1
                    counts[f"fp_on_{'+'.join(sorted(other)) or 'nothing'}"] += 1
                    counts[f"fp_shape_{sh}"] += 1
                if extractor_sets:
                    # Check whether any raw extractor pass overlapped this detector FP.
                    seg_i = bisect_right(seg_offsets, f.start) - 1
                    ls, le = f.start - seg_offsets[seg_i], f.end - seg_offsets[seg_i]
                    votes_same = sum(1 for es in extractor_sets if any(
                        m[0] == seg_i and m[1] < le and ls < m[2] and m[3] == target for m in es))
                    votes_any = sum(1 for es in extractor_sets if any(
                        m[0] == seg_i and m[1] < le and ls < m[2] for m in es))
                    fp_by_extractor_votes[target][f"same_cat_votes_{votes_same}"] += 1
                    fp_by_extractor_votes[target][f"any_cat_votes_{votes_any}"] += 1
            for counts in (overall[target], by_family[fam][target]):
                counts["predicted"] += len(pred_pipe)

    weighted = None
    if family_weights:
        total_w = sum(family_weights.get(f, 0) for f in by_family if doc_stats[f]["documents_with_gold"])
        if total_w:
            weighted = {"weights": {f: family_weights[f] for f in sorted(by_family) if f in family_weights}}
            for metric in ("documents_with_detection_miss", "documents_with_completely_missed_entity",
                           "documents_with_open_mention"):
                rate = sum((doc_stats[f][metric] / doc_stats[f]["documents_with_gold"]) * family_weights.get(f, 0)
                           for f in by_family if doc_stats[f]["documents_with_gold"]) / total_w
                weighted[metric.replace("documents_with_", "") + "_weighted_rate"] = round(rate, 4)

    return {
        "documents": document_count,
        "release_sha256": annotation.digest(data),
        "overall": {t: dict(sorted(c.items())) for t, c in overall.items()},
        "by_family": {f: {t: dict(sorted(c.items())) for t, c in cats.items()}
                      for f, cats in sorted(by_family.items())},
        "document_stats": {k: dict(sorted(c.items())) for k, c in sorted(doc_stats.items())},
        "repeated_entities": {k: dict(sorted(c.items())) for k, c in repeat_stats.items()},
        "by_annotation_source": {t: {s: dict(sorted(c.items())) for s, c in sorted(m.items())}
                                 for t, m in by_source.items()} if records is not None else None,
        "fp_extractor_agreement": {t: dict(sorted(c.items())) for t, c in fp_by_extractor_votes.items()}
        if records is not None else None,
        "population_weighted": weighted,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--corpus", type=Path, default=None)
    parser.add_argument("--release", type=Path, default=None,
                        help="document release JSONL (ai_documents_v1, agent_documents_v1, or human_documents_v1)")
    parser.add_argument("--release-format", choices=(annotation.AI_FORMAT, annotation.AGENT_FORMAT, annotation.FORMAT),
                        default=annotation.AI_FORMAT)
    parser.add_argument("--records", type=Path, default=None,
                        help="optional private annotations.records JSON for AI provenance breakdown")
    parser.add_argument("--weights", default=None,
                        help="optional JSON dict of eligible_population_by_family for weighted rates")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--ner", default="packaged")
    parser.add_argument("--ner-scope", choices=("kazakh", "cyrillic", "cyrillic_non_kazakh", "latin", "non_kazakh", "all"), default=None)
    parser.add_argument("--include-partial", action="store_true")
    parser.add_argument("--ner-labels", default=json.dumps(MODEL_LABELS))
    parser.add_argument("--ner-threshold", default=None, help="float or JSON object of per-category thresholds")
    parser.add_argument("--ner-beside-packaged", action="store_true",
                        help="retain all shipped models for candidates that do not predict PERSON")
    parser.add_argument("--ner-replace-kazakh", action="store_true",
                        help="Kazakh-scope candidate in place of the packaged Kazakh spaCy models")
    args = parser.parse_args()
    if args.ner_beside_packaged and args.ner_replace_kazakh:
        parser.error("--ner-beside-packaged and --ner-replace-kazakh exclude each other")
    if bool(args.corpus) == bool(args.release):
        parser.error("specify exactly one of --corpus or --release")
    threshold = json.loads(args.ner_threshold) if args.ner_threshold is not None else None
    detector, ner = _detector(args.ner, args.ner_scope, json.loads(args.ner_labels),
                              threshold=threshold, beside_packaged=args.ner_beside_packaged,
                              replace_kazakh=args.ner_replace_kazakh)
    if args.release is not None:
        weights = json.loads(args.weights) if args.weights else None
        report = {"purpose": "Document-release error analysis (QR-05/QR-15); aggregate counts only, no text.",
                  "ner": ner, "git": real_data.git_state(),
                  **analyze_documents(args.release, detector, release_format=args.release_format,
                                      records_path=args.records, family_weights=weights)}
    else:
        files = ["training.jsonl", "development.jsonl"]
        if args.include_partial:
            files.append("auxiliary.jsonl")
        record, digest = provenance.require_corpus_integrity(
            args.corpus, require_files=tuple(files), include_partial=args.include_partial)
        report = {"purpose": "Development error analysis (QR-13); aggregate counts only, no text.", "ner": ner,
                  "corpus": {"provenance_sha256": digest, "datasets": {d["id"]: d["sha256"] for d in record["datasets"]},
                             **{name.replace(".", "_") + "_sha256": record["files"][name] for name in files}},
                  "git": real_data.git_state(),
                  "groups": analyze(args.corpus, detector, include_partial=args.include_partial)}
    report.update(privacyguard=real_data.__version__, policy=real_data.POLICY_VERSION,
                  rule_inventory_sha256=real_data.rule_inventory(), python=platform.python_version(),
                  platform=platform.platform(), model_sha256=detector.ner_model_sha256)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(f"written {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
