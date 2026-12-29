"""Isolated TXT research harness. A new detector context per document, no gold inputs."""
import argparse
import tempfile
import time
from collections import defaultdict
from pathlib import Path
from unittest.mock import patch

import regex
from v25 import ORG, panel, fp, check


def proposals(text, pred, alternatives, anchors):
    """Extend one accepted ORG only. Refuse crossing or competing spans."""
    extended = []
    for a, b in sorted(set(alternatives), key=lambda p: (p[0]-p[1], p)):
        if not 0 <= a < b <= len(text) or b-a > 160:
            continue
        hits = [(s, e, k) for s, e, k in pred if a < e and s < b]
        if len(hits) != 1:
            continue
        s, e, k = hits[0]
        if k == ORG and a <= s < e <= b and (s, e) != (a, b) and not any(
                a < y and x < b for x, y in extended):
            extended.append((a, b))
    repeats = []
    for value in sorted(anchors, key=lambda v: (-len(v), v)):
        if not (3 <= len(value) <= 100 and (value.isupper() or len(value.split()) > 1)
                and value[0].isalnum() and value[-1].isalnum()):
            continue
        for match in regex.finditer(r"(?<!\w)" + regex.escape(value) + r"(?!\w)", text, timeout=2):
            a, b = match.span()
            if not any(a < e and s < b for s, e, *_ in [*pred, *extended, *repeats]):
                repeats.append((a, b))
    return extended, repeats


def plan(values, predictions):
    from privacyguard.detection_ner import packaged_model
    anchors = {values[i][s:e] for i, s, e, k in predictions if k == ORG}
    grouped = defaultdict(list)
    for i, s, e, k in predictions:
        grouped[values[i]].append((s, e, k))
    alternatives = defaultdict(list)
    for model in packaged_model()[1]._models:
        texts = [t for t in grouped if not model.applies_to(t) and any(k == ORG for _, _, k in grouped[t])]
        for text, raw in zip(texts, model.predict(texts), strict=True):
            alternatives[text] = [(s, e) for s, e, k, p in raw if k == ORG and p >= model._threshold[k]]
    return {t: proposals(t, set(grouped[t]), alternatives[t], anchors) for t in dict.fromkeys(values)}


def hook(mapping, repeat):
    from privacyguard import detection as d
    original = d.Detector._detect
    def detect(self, segment, *args, **kwargs):
        findings, expected = original(self, segment, *args, **kwargs)
        ext, copies = mapping[segment.text]
        extra = [d.Evidence(ORG, a, b, "research.v25", .85, d.Validation.CONTEXTUAL, 1)
                 for a, b in ext + (copies if repeat else [])]
        if extra:
            findings = d._resolve(segment.segment_id, [e for f in findings for e in f.evidence] + extra)
        return findings, expected
    return patch.object(d.Detector, "_detect", detect)


def run(runtime, folder, limit):
    import annotation
    from privacyguard import protection
    from e2e_doc_quality import _build_sandbox
    import ctypes
    build = fp.build(runtime)
    sandbox = _build_sandbox(runtime)
    rows = []
    original = fp.spans
    def capture(analysis):
        p, masks = original(analysis)
        predictions.extend(p)
        return p, masks
    with tempfile.TemporaryDirectory() as tmp:
        workspace = protection.Workspace(Path(tmp) / "vault", sandbox=sandbox)
        for row, values, gold in panel(limit):
            predictions = []
            data = "\n".join(values).encode()
            def measure():
                result = fp.measure(workspace, sandbox, "document.txt", data, values, gold, {ORG, "PERSON"})
                check(result["status"] == "MEASURED", result["status"])
                return result
            start = time.perf_counter()
            with patch.object(fp, "spans", capture):
                row["base"] = measure()
            end = time.perf_counter()
            mapping = plan(values, predictions)
            done = time.perf_counter()
            row["base_ms"] = round(1000*(end-start))
            row["plan_ms"] = round(1000*(done-end))
            for key in ("extend", "combined"):
                with hook(mapping, key == "combined"):
                    row[key] = measure()
            print(row["language"], row["ordinal"], [row[k]["counts"][ORG]["full"]
                  for k in ("base", "extend", "combined")], flush=True)
            rows.append(row)
            annotation.publish_local(folder / ("pair-%03d.json" % len(rows)), annotation.encode(row))
    counters = (ctypes.c_size_t * 10)()
    check(ctypes.windll.psapi.GetProcessMemoryInfo(ctypes.c_void_p(-1),
          ctypes.byref(counters), ctypes.sizeof(counters)), "RSS")
    check(build == fp.build(runtime), "BUILD_CHANGED")
    annotation.publish_local(folder / "pairs.json", annotation.encode(dict(
        build=build, rows=rows, peak_bytes=counters[1], implementation=annotation.digest(Path(__file__).read_bytes()))))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("runtime", type=Path)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--limit", type=int, default=16)
    args = parser.parse_args()
    from confirmation import install
    install(args.runtime)
    run(args.runtime, args.folder, args.limit)
