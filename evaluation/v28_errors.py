"""Reconstruct paired changes under V27 additive resolution, not causal claims about pretraining."""
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

import v28 as v
import file_privacy as fp


def classify(gold, base, joint, learned):
    org = v.LABELS[1]
    stats = Counter()

    def overlaps(span, spans):
        a, b, _ = span
        return {s for s in spans if s[0] < b and a < s[1]}

    def negatives(pred):
        return {s for s in pred if s[2] == org and not any(t[2] == org for t in overlaps(s, gold))}

    for k in v.LABELS[:2]:
        correct = {s for s in gold if s[2] == k and s in base}
        lost = correct - learned
        stats[k+"_lost"] += len(lost)
        stats[k+"_gained"] += len({s for s in gold if s[2] == k and s in learned} - correct)
        for s in lost:
            stats[k+"_lost_crossed_by_crf"] += bool(overlaps(s, joint))
            stats[k+"_lost_to_org"] += any(x[2] == org for x in overlaps(s, learned))
    stats["removed_fp"] += len(negatives(base)-negatives(learned))
    for s in negatives(learned)-negatives(base):
        stats["added_fp"] += 1
        stats["added_raw"] += s in joint
        stats["added_negative_line"] += not any(t[2] == org for t in gold)
        other = {t[2] for t in overlaps(s, gold)}
        stats["added_person"] += "PERSON" in other
        stats["added_aux_location"] += "LOCATION" in other
        stats["added_no_recorded_overlap"] += not other
    return stats


def run(root):
    import v27_eval
    import v26
    from privacyguard.detection import Detector
    from privacyguard.segments import Segment
    v.verify()
    rows = v.select(False)[0]
    crf = v27_eval.load(root.parent/".pg-v27-20261230", "joint")
    detector = Detector()
    totals = defaultdict(Counter)
    for start in range(0, len(rows), 256):
        batch = rows[start:start+256]
        segments = [Segment(str(i), r["text"]) for i, r in enumerate(batch)]
        detector.prefetch(segments)
        try:
            for r, s in zip(batch, segments, strict=True):
                hits = detector.detect(s)
                spans = v27_eval.predict(crf, s.text)
                learned = v26.resolve(s, hits, spans)
                def typed(fs):
                    return {(f.start, f.end, f.entity_type) for f in fs}
                counts = classify(set(map(tuple, r["spans"])), typed(hits),
                                  {(a, b, "ORGANIZATION") for a, b in spans}, typed(learned))
                totals[r["dataset"]].update(counts)
                totals["v27" if r["dataset"] in v.DEV[:5] else "extension"].update(counts)
        finally:
            detector.release()
        print(start, flush=True)
    (root/"errors.json").write_text(json.dumps(dict(inputs=fp.digest(rows), counts=totals), sort_keys=True))


if __name__ == "__main__":
    from confirmation import install
    install(Path(sys.argv[2]))
    run(Path(sys.argv[1]))
