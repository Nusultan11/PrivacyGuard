"""Installed V27 screens. All weights fixed before opening development or R2."""
import json
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path
from unittest.mock import patch

import v26
import v26_files
import v26_multi
from v27 import ARMS, ORG, check, corpus, decode, features, fp, inputs, sha, tokens


def load(folder, arm):
    import pycrfsuite
    path = folder / (arm+".crf")
    meta = json.loads((folder/"train.json").read_bytes())
    check(sha(path.read_bytes()) == meta["models"][arm]["sha256"], "WEIGHTS")
    model = pycrfsuite.Tagger()
    model.open(str(path))
    return model


def predict(model, text):
    ts = tokens(text)
    return list(decode(ts, model.tag(inputs(ts)))) if 0 < len(ts) <= 512 else []


def files(runtime, folder):
    model = load(folder, "joint")
    original = v26_files.code

    def propose(lines, arm, unused):
        for text, _ in lines:
            yield predict(model, text)

    def code(arm):
        return dict(original(arm), v27=sha(Path(__file__).read_bytes()),
                    weights=sha((folder/"joint.crf").read_bytes()))

    with patch.object(v26_files, "code", code), patch.object(v26, "propose", propose):
        v26_files.run(runtime, folder, ["learned"])


def dev(runtime, folder):
    from privacyguard.detection import Detector
    from privacyguard.detection_ner import packaged_model
    from privacyguard.segments import Segment
    import v25_bridge
    import annotation
    pools, meta = corpus("development")
    models = {k: load(folder, k) for k in ARMS}
    info = dict(build=fp.build(runtime), sources=meta["sources"], cells={}, code=sha(Path(__file__).read_bytes()),
                method="V24 complete lines, SHA order, first 1024 per source, then 1024 extra. No propagation.",
                command="python evaluation/v27_eval.py R P dev", qualification="NOT_EVALUATED")
    detector = Detector()
    multi = packaged_model()[1]._models[1]
    for key, pool in pools.items():
        rows = sorted((r for r in pool if not r.get("unknown")), key=lambda r: sha(r["text"].encode()))
        for start in (0, 1024):
            batch = rows[start:start+1024]
            if not batch:
                continue
            cell = info["cells"][key+"/"+str(start)] = dict(lines=len(batch), counts={}, profile=defaultdict(Counter))
            segments = [Segment(str(i), r["text"]) for i, r in enumerate(batch)]

            def detect():
                detector.prefetch(segments)
                try:
                    return [detector.detect(s) for s in segments]
                finally:
                    detector.release()

            base = detect()
            with v25_bridge.hook():
                bridge = detect()
            lines = [(s.text, [(f.start, f.end, f.entity_type) for f in hits])
                     for s, hits in zip(segments, base, strict=True)]
            extras = v26_multi.guarded(lines, "short", multi)
            for seg, row, hits, b, extra in zip(segments, batch, base, bridge, extras, strict=True):
                text = seg.text
                gold = [(0, a, z, k) for a, z, k in row["spans"] if k in (ORG, "PERSON", "LOCATION")]
                raw = {arm: predict(m, text) for arm, m in models.items()}
                arms = {"base": hits, "bridge": b, "multi": v26.resolve(seg, hits, extra),
                        "learned": v26.resolve(seg, hits, raw["joint"])}
                preds = {arm: [(0, f.start, f.end, f.entity_type) for f in fs] for arm, fs in arms.items()}
                for arm, spans in raw.items():
                    preds[arm] = [(0, a, z, ORG) for a, z in spans]
                for arm, pred in preds.items():
                    labels = {ORG} if arm in raw else {ORG, "PERSON", "LOCATION"}
                    counts = fp.score([text], [g for g in gold if g[-1] in labels], pred,
                                      [p[:3] for p in pred], [], labels)
                    stats = cell["counts"].setdefault(arm, defaultdict(Counter))
                    for k in labels:
                        c = counts[k]
                        stats[k].update({n: c.get(n, 0) for n in
                                         "gold predicted found exact full correct fp boundary miss wrong_type".split()})
                        if not c["gold"]:
                            stats[k]["negative_fp"] += c["fp"]
                    if arm == "learned":
                        stats[ORG]["other_changed"] += ([p for p in pred if p[-1] != ORG] !=
                                                        [p for p in preds["base"] if p[-1] != ORG])
                for g in gold:
                    _, a, z, k = g
                    if k != ORG:
                        continue
                    typed = [p for p in preds["base"] if p[-1] == ORG and p[1] < z and a < p[2]]
                    c = cell["profile"]["exact" if g in typed else "boundary" if typed else "no_org"]
                    value = text[a:z]
                    c.update(features(value, text))
                    c.update(n=1, words=len(value.split()), long4=len(value.split()) >= 4,
                             pieces=len(multi._tokenizer.encode(value, add_special_tokens=False).ids),
                             joint_exact=g in preds["joint"], learned_exact=g in preds["learned"])
            print(key, start, {a: s[ORG]["exact"] for a, s in cell["counts"].items()}, flush=True)
    annotation.publish_local(folder/"dev.json", annotation.encode(info))


if __name__ == "__main__":
    from confirmation import install
    runtime = Path(sys.argv[1])
    install(runtime)
    {"dev": dev, "files": files}[sys.argv[3]](runtime, Path(sys.argv[2]))
