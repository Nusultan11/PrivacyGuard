"""Single-pass boundary repair probe. No seed dictionary or document state."""
import argparse
import tempfile
import time
from pathlib import Path
from unittest.mock import patch

from v25 import ORG, panel, fp, check


def bridge(text, pred, raw, threshold):
    for a, b, label, score in raw:
        if label != ORG or score < threshold or not 0 <= a < b <= len(text) or b-a > 160:
            continue
        hits = [(s, e, k) for s, e, k in pred if a < e and s < b]
        if hits and all(k == ORG for s, e, k in hits) and not any(s <= a and b <= e for s, e, k in hits):
            yield a, b


def hook():
    from privacyguard import detection as d
    from privacyguard.detection_ner import packaged_model
    original = d.Detector._detect

    def detect(self, segment, *args, **kwargs):
        findings, expected = original(self, segment, *args, **kwargs)
        pred = [(f.start, f.end, f.entity_type) for f in findings]
        text = segment.text
        if any(k == ORG for _, _, k in pred):
            for model in packaged_model()[1]._models:
                if model.applies_to(text):
                    continue
                extra = [d.Evidence(ORG, a, b, "research.bridge", .85, d.Validation.CONTEXTUAL, 1)
                         for a, b in bridge(text, pred, model.predict([text])[0], model._threshold[ORG])]
                if extra:
                    findings = d._resolve(segment.segment_id, [e for f in findings for e in f.evidence] + extra)
        return findings, expected
    return patch.object(d.Detector, "_detect", detect)


def run(runtime, folder):
    import annotation
    from privacyguard import protection
    from e2e_doc_quality import _build_sandbox
    build = fp.build(runtime)
    rows = []
    sandbox = _build_sandbox(runtime)
    with tempfile.TemporaryDirectory() as tmp, hook():
        workspace = protection.Workspace(Path(tmp) / "vault", sandbox=sandbox)
        for row, values, gold in panel(16):
            start = time.perf_counter()
            row["bridge"] = fp.measure(workspace, sandbox, "document.txt", "\n".join(values).encode(),
                                       values, gold, {ORG, "PERSON"})
            check(row["bridge"]["status"] == "MEASURED", row["bridge"]["status"])
            row["bridge_ms"] = round(1000*(time.perf_counter()-start))
            print(row["language"], row["ordinal"], row["bridge"]["counts"][ORG]["full"], flush=True)
            rows.append(row)
    check(build == fp.build(runtime), "BUILD_CHANGED")
    annotation.publish_local(folder / "bridge.json", annotation.encode(dict(
        build=build, rows=rows, implementation=annotation.digest(Path(__file__).read_bytes()))))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("runtime", type=Path)
    parser.add_argument("folder", type=Path)
    args = parser.parse_args()
    from confirmation import install
    install(args.runtime)
    run(args.runtime, args.folder)
