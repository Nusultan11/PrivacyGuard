"""Development error analysis of the document consistency pass (PR-12, QR-13): counts only, no text.

    python evaluation/repeat_errors.py --ner none|packaged --mode parts|inflect|surname --output FILE
        [--training-budget kk=50000] [--cache DIR]        # runs on Kaggle (kaggle_run.py)

On every development part the detector can be scored on, each finding the pass adds
(`document.repeat.v1` as primary evidence) is classified by outcome and by how it matched:
- outcome: correct (overlaps a gold mention of its category), other_<label> (overlaps only a gold
  mention of another dataset label, such as a place), nothing (no gold mention);
- matched: surface, part or stem (case form), quoted organization core;
- for parts: position of the word in its anchor (first, middle, last, only), anchor word count,
  word length bin, whether the match starts a sentence, and whether the anchor came from rules or the model.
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
from privacyguard import detection_document  # noqa: E402
from privacyguard.detection import Detector  # noqa: E402
from privacyguard.detection_document import REPEAT_RULE_ID, fold  # noqa: E402
from privacyguard.segments import Segment  # noqa: E402

TARGETS = ("PERSON", "ORGANIZATION")


def _length(word: str) -> str:
    return "3-4" if len(word) <= 4 else "5-6" if len(word) <= 6 else "7+"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--ner", choices=("none", "packaged"), default="none")
    parser.add_argument("--mode", choices=("parts", "inflect", "surname"), default="parts")
    parser.add_argument("--cache", type=Path, default=None)
    parser.add_argument("--training-budget", nargs="*", default=None)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    registry = real_data.load_registry()
    registry["sample_budget"] = real_data.scaled_budget(registry, args.training_budget)
    detector = Detector(ner_model=None) if args.ner == "none" else Detector()
    digests = tuple((detector.ner_model_sha256 or "").split("+")) if detector.ner_model_sha256 else ()
    shingles = real_data.repository_shingles()
    selected = []
    for item in registry["datasets"]:
        for part in [role for role in real_data.parts(item) if role == "development"]:
            data = real_data.fetch(item, args.cache)
            selected.append((item, part, data, len(real_data.dataset_samples(
                item, data, part if item.get("split") else None))))
    limits = real_data.allocate({f"{i['id']}/{p}": n for i, p, _, n in selected},
                                {f"{i['id']}/{p}": i["language"] for i, p, _, _ in selected},
                                real_data.role_budget(registry, "development"))
    groups: dict = defaultdict(lambda: defaultdict(Counter))
    for item, part, data, _ in selected:
        if real_data._contaminated(item, digests):
            continue
        name = f"{item['id']}/{part}"
        mapping = item["labels"]
        for text, spans in real_data.dataset_samples(item, data, part if item.get("split") else None,
                                                     limits[name]):
            if spans is None or real_data.leaked(text, shingles):
                continue
            segment = Segment("eval", text)
            findings = detector.detect(segment)
            anchors = [(f.entity_type, f.start, f.end, f.rule_id.split(".", 1)[0]) for f in findings
                       if f.entity_type in TARGETS and f.validation in detection_document.ANCHOR_VALIDATIONS]
            compiled = detection_document.anchors([(text, [(e, s, t) for e, s, t, _ in anchors])], args.mode)
            surfaces = {detection_document._surface_key(text[s:t]) for _, s, t, _ in anchors}
            positions: dict[str, list[tuple[str, int, str]]] = defaultdict(list)
            for entity, start, end, family in anchors:
                words = detection_document._NAME_PART.findall(detection_document._surface_key(text[start:end]))
                for index, word in enumerate(words):
                    where = ("only" if len(words) == 1 else "first" if index == 0
                             else "last" if index == len(words) - 1 else "middle")
                    positions[word].append((where, len(words), family))
            extended = detector.repeat(((segment, findings),), mode=args.mode)[0]
            for finding in extended:
                if finding.rule_id != REPEAT_RULE_ID or finding.entity_type not in TARGETS:
                    continue
                entity = finding.entity_type
                same = [label for s, e, label in spans if s < finding.end and finding.start < e
                        and mapping.get(label) == entity]
                other = sorted({label for s, e, label in spans if s < finding.end and finding.start < e
                                and mapping.get(label) != entity})
                outcome = "correct" if same else f"other_{other[0]}" if other else "nothing"
                key = detection_document._surface_key(text[finding.start:finding.end])
                words = detection_document._NAME_PART.findall(key)
                matched = ("surface" if key in surfaces else "part" if len(words) <= 3 and any(
                    fold(word) in {fold(p) for p in positions} for word in words) else "stem")
                counts = groups[f"dataset:{name}"][entity]
                counts[f"{outcome}"] += 1
                counts[f"{outcome}|matched:{matched}"] += 1
                previous = text[:finding.start].rstrip()
                counts[f"{outcome}|sentence_start:{not previous or previous[-1] in '.!?:;'}"] += 1
                for word in words:
                    for where, size, family in positions.get(word, ())[:1]:
                        counts[f"{outcome}|position:{where}"] += 1
                        counts[f"{outcome}|anchor_words:{min(size, 3)}"] += 1
                        counts[f"{outcome}|anchor_from:{family}"] += 1
                        counts[f"{outcome}|length:{_length(word)}"] += 1
    report = {"purpose": "Development error analysis of the document consistency pass (QR-13); aggregate counts only.",
              "ner": args.ner, "sha256": detector.ner_model_sha256, "mode": args.mode,
              "git": real_data.git_state(), "groups": {k: {e: dict(sorted(c.items())) for e, c in v.items()}
                                                         for k, v in groups.items()}}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
