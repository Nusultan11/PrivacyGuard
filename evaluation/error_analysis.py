"""Development error analysis of the whole detector (QR-13): aggregate counts only, no text.

    python evaluation/error_analysis.py --corpus DIR --output FILE [--ner none|packaged|MODEL_DIR]
        [--ner-scope kazakh|cyrillic|all] [--ner-labels JSON]  # QR-13 cloud runtime

Reads the prepared development corpus of `train_ner.py prepare` (development.jsonl, with the
auxiliary LOCATION mentions) and its training corpus (training.jsonl, for seen versus unseen
surfaces), runs the integrated detector in mixed language mode on every development line, and
counts per dataset, language and category:
- gold mentions: exact, overlap only (boundary: prediction wider, narrower or shifted), covered
  by another category (type confusion), missed; each split by seen or unseen surface in training;
- predictions without a same-category gold mention: on a gold mention of another category
  (type confusion, including LOCATION), or on no gold mention, by finding family (rules, ner);
- shape of missed mentions and line-length bins of misses.
Development parts only: never run on a test part.
"""

import argparse
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "evaluation"))
sys.path.insert(0, str(ROOT / "src"))

import real_data  # noqa: E402
from data_audit import _shape  # noqa: E402
from privacyguard.detection import Detector  # noqa: E402
from privacyguard.detection_ner import MODEL_LABELS, MODEL_SCOPE, NerModel, model_digest  # noqa: E402
from privacyguard.segments import Segment  # noqa: E402

TARGETS = ("PERSON", "ORGANIZATION")
LENGTHS = ((0, 50), (50, 150), (150, 400), (400, 10**9))
RU_SURNAME_ENDINGS = ("ского", "скому", "ской", "ским", "овых", "евых", "иных", "овому", "евому",
                      "ову", "еву", "ину", "овым", "евым", "иным", "ова", "ева", "ина", "ский",
                      "ская", "ов", "ев", "ин")


def _detector(ner: str, scope: str | None, labels: dict,
              threshold: float | dict[str, float] | None = None,
              beside_packaged: bool = False) -> tuple[Detector, dict]:
    if ner == "none":
        return Detector(ner_model=None), {"model": "none"}
    if ner == "packaged":
        return Detector(), {"model": "packaged"}
    path = Path(ner)
    digest = model_digest(path)
    if (path / "model.onnx").is_file():
        from onnx_ner import OnnxNerModel, RoutedNerModel
        from privacyguard.detection_ner import packaged_model

        model = OnnxNerModel(path, digest, labels=labels, scope=scope or MODEL_SCOPE, threshold=threshold)
        if beside_packaged:
            from privacyguard.detection_ner import MODEL_DIR, MODEL_SHA256, ORG_MODEL_DIR, ORG_MODEL_LABELS, ORG_MODEL_SHA256

            base_models = (
                NerModel(MODEL_DIR, MODEL_SHA256),
                NerModel(ORG_MODEL_DIR, ORG_MODEL_SHA256, labels=ORG_MODEL_LABELS),
            )
            by_cat: dict[str, list] = {}
            for m in (*base_models, model):
                for cat in m.entities:
                    by_cat.setdefault(cat, []).append(m)
            routed = [
                RoutedNerModel(cat, tuple(parts)) if len(parts) > 1 else parts[0]
                for cat, parts in sorted(by_cat.items())
            ]
            return Detector(ner_model=tuple(routed)), {
                "model": path.name, "sha256": digest, "scope": scope, "labels": labels,
                "threshold": threshold, "beside_packaged": True,
            }
    else:
        model = NerModel(path, digest, labels=labels, scope=scope or MODEL_SCOPE)
    return Detector(ner_model=model), {
        "model": path.name, "sha256": digest, "scope": scope, "labels": labels,
        "threshold": threshold, "beside_packaged": False,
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
        for key in (f"dataset:{row['dataset']}", f"language:{row['language']}"):
            for target in TARGETS:
                counts = groups[key][target]
                truth = [(s, e) for s, e, label in spans if label == target]
                predicted = [(f.start, f.end) for f in findings if f.entity_type == target]
                for s, e in truth:
                    normalized = real_data.normalized(text[s:e])
                    surface = "seen" if (normalized, target) in seen else "unseen"
                    counts[f"gold_{surface}"] += 1
                    touching = [(ps, pe) for ps, pe in predicted if ps < e and s < pe]
                    if (s, e) in predicted:
                        counts[f"exact_{surface}"] += 1
                    elif touching:
                        counts[f"overlap_{surface}"] += 1
                        counts[f"boundary_{_boundary((s, e), touching)}"] += 1
                    elif any(f.start <= s and e <= f.end for f in findings):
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
                    other = {label for s, e, label in spans if f.start < e and s < f.end}
                    counts[f"false_{family}_on_{'+'.join(sorted(other)) or 'nothing'}"] += 1
                counts["predicted"] += len(predicted)
    return {key: {target: dict(sorted(counts.items())) for target, counts in by_target.items()}
            for key, by_target in sorted(groups.items())}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--corpus", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--ner", default="packaged")
    parser.add_argument("--ner-scope", choices=("kazakh", "cyrillic", "cyrillic_non_kazakh", "latin", "non_kazakh", "all"), default=None)
    parser.add_argument("--include-partial", action="store_true")
    parser.add_argument("--ner-labels", default=json.dumps(MODEL_LABELS))
    parser.add_argument("--ner-threshold", default=None, help="float or JSON object of per-category thresholds")
    parser.add_argument("--ner-beside-packaged", action="store_true",
                        help="route candidate beside packaged Kazakh spaCy models")
    args = parser.parse_args()
    threshold = json.loads(args.ner_threshold) if args.ner_threshold is not None else None
    detector, ner = _detector(args.ner, args.ner_scope, json.loads(args.ner_labels),
                              threshold=threshold, beside_packaged=args.ner_beside_packaged)
    receipt = json.loads((args.corpus / "prepare-receipt.json").read_text(encoding="utf-8"))
    report = {"purpose": "Development error analysis (QR-13); aggregate counts only, no text.", "ner": ner,
              "corpus": {"training_jsonl_sha256": receipt.get("training_jsonl_sha256"),
                         "development_jsonl_sha256": receipt.get("development_jsonl_sha256")},
              "git": real_data.git_state(),
              "groups": analyze(args.corpus, detector, include_partial=args.include_partial)}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(f"written {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
