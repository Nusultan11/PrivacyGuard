"""Decision parity and fragment types on R2. Isolated in-memory document IR only."""
import sys
from collections import Counter, defaultdict
from pathlib import Path

import v26
from v25 import ORG, check, fp, panel


class Serial:
    def __init__(self, model):
        self.applies_to = model.applies_to
        self._threshold = model._threshold
        self.model = model

    def predict(self, texts):
        return [self.model.predict([t])[0] for t in texts]


def run(runtime, output):
    import annotation
    from doc_quality import _build_document_ir
    from privacyguard.ingestion import analyze_document
    from privacyguard.detection_ner import packaged_model
    build = fp.build(runtime)
    model = packaged_model()[1]._models[1]
    stats = defaultdict(Counter)
    for row, texts, gold in panel(16):
        c = stats[row["language"]]
        doc = _build_document_ir("probe", texts)
        analysis = analyze_document(doc, access_granted=True)
        check(len(analysis.decisions) == len(texts) and all(d.report for _, d in analysis.decisions), "DECISIONS")
        pred, _ = fp.spans(analysis)
        lines = [(t, [(s, e, k) for j, s, e, k in pred if j == i]) for i, t in enumerate(texts)]
        selected = [t for t, p in lines if v26.eligible(t, p, model, "short")]
        c.update(lines=len(lines), routed=len(selected), distinct=len(set(selected)),
                 chars=sum(map(len, texts)), secondary_chars=sum(map(len, set(selected))))
        batch = list(v26.propose(lines, "short", model))
        serial = list(v26.propose(lines, "short", Serial(model)))
        joint = list(v26.propose(lines, "joint", model))
        c["batch_mismatch"] += sum(a != b for a, b in zip(batch, serial, strict=True))
        c["joint_changes"] += sum(a != b for a, b in zip(batch, joint, strict=True))
        for i, ((text, hits), changes) in enumerate(zip(lines, batch, strict=True)):
            for a, b in changes:
                overlap = [(s, e) for s, e, _ in hits if a < e and s < b]
                left = min(a, min(s for s, _ in overlap))
                right = max(b, max(e for _, e in overlap))
                kind = ("multiple" if len(overlap) > 1 else
                        "contains" if (left, right) == (a, b) else "crosses")
                c[kind] += 1
                c[kind+"_exact"] += (i, left, right, ORG) in gold
                c[kind+"_lost"] += sum((i, s, e, ORG) in gold for s, e in overlap)
                c[kind+"_characters"] += right-left-sum(e-s for s, e in overlap)
        for key, mode in (("base", [[] for _ in lines]), ("short", batch)):
            result = []
            for i, ((_, decision), extra) in enumerate(zip(analysis.decisions, mode, strict=True)):
                found = v26.resolve(doc.elements[i].segment, [s.finding for s in decision.spans], extra)
                result.extend((i, f.start, f.end, f.entity_type) for f in found)
            scores = fp.score(texts, gold, result, [], [], {ORG, "PERSON"})[ORG]
            c.update({key+"_"+k: scores[k] for k in ("gold", "predicted", "exact", "fp", "found")})
        print(row["language"], row["ordinal"], flush=True)
    annotation.publish_local(output, annotation.encode(dict(build=build, cells=stats, qualification="NOT_EVALUATED",
        method="R2 in-memory paragraphs, inactive ONNX batched versus serial proposed offsets",
        command="python evaluation/v26_parity.py RUNTIME PRIVATE_OUTPUT")))


if __name__ == "__main__":
    from confirmation import install
    runtime = Path(sys.argv[1])
    install(runtime)
    run(runtime, Path(sys.argv[2]))
